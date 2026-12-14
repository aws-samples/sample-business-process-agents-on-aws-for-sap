# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""A thread paused on an interrupt resumes into a message list Amazon Bedrock takes.

The B9 run: a write paused on people's approval, a reply then started a new turn, and the
cancel that turn runs first failed with "The number of toolResult blocks at messages.2.content
exceeds the number of toolUse blocks of previous turn". The restore filter
(`filter_restored_tool_context`, the real SDK function here) dropped the paused toolUse, and
the resume appended its toolResult. An approval's resume takes the same path.

Each test pauses a real Strands agent, restores a new one from the same session through the
filter, resumes it, and checks every list the model is sent as Amazon Bedrock does.
"""

from __future__ import annotations

import itertools
import json

import pytest
import strands
from bedrock_agentcore.memory.integrations.strands.session_manager import (
    AgentCoreMemorySessionManager,
)
from strands.hooks import BeforeToolCallEvent
from strands.models import Model
from strands.session.file_session_manager import FileSessionManager
from utils.conversation import (
    EARLIER_TURN,
    restore_paused_call,
    sanitize_restored_messages,
    with_paused_call,
)

WRITE = "odata_function_import"


def bedrock_valid(messages: list[dict]) -> None:
    """Raise as the Amazon Bedrock Converse API does on the shapes the B9 run hit."""
    assert messages and messages[0]["role"] == "user", "must start with a user turn"
    for prev, message in itertools.pairwise(messages):
        assert prev["role"] != message["role"], "roles must alternate"
    for i, message in enumerate(messages):
        results = {
            b["toolResult"]["toolUseId"]
            for b in message["content"]
            if "toolResult" in b
        }
        if not results:
            continue
        uses = {
            b["toolUse"]["toolUseId"]
            for b in messages[i - 1]["content"]
            if "toolUse" in b
        }
        assert results <= uses, (
            f"The number of toolResult blocks at messages.{i}.content exceeds the "
            "number of toolUse blocks of previous turn"
        )


class Scripted(Model):
    """Says `say` (if anything) and calls the write; then, given its result, ends."""

    def __init__(self, say: str):
        self.say, self.seen = say, []

    def update_config(self, **kwargs): ...

    def get_config(self):
        return {}

    async def structured_output(self, *a, **k):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kw):
        bedrock_valid(messages)
        self.seen.append(json.loads(json.dumps(messages)))
        answered = any("toolResult" in b for m in messages for b in m["content"])
        yield {"messageStart": {"role": "assistant"}}
        if not answered:
            if self.say:
                yield {"contentBlockDelta": {"delta": {"text": self.say}}}
                yield {"contentBlockStop": {}}
            start = {"toolUse": {"toolUseId": "t-1", "name": WRITE}}
            yield {"contentBlockStart": {"start": start}}
            yield {"contentBlockDelta": {"delta": {"toolUse": {"input": "{}"}}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}
        else:
            yield {"contentBlockDelta": {"delta": {"text": "done"}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}


class Filtered(FileSessionManager):
    """Restores as MemorySafeSessionManager does over AgentCore Memory: tool blocks dropped
    by the SDK's own filter, the list repaired, the paused call put back."""

    def list_messages(self, *args, **kwargs):
        restored = super().list_messages(*args, **kwargs)
        filtered = AgentCoreMemorySessionManager._filter_restored_tool_context(
            None, restored
        )
        return sanitize_restored_messages(filtered)

    def initialize(self, agent, **kwargs):
        super().initialize(agent, **kwargs)
        restore_paused_call(agent)


def _agent(tmp_path, model, manager=FileSessionManager):
    calls = []

    @strands.tool(name=WRITE)
    def write() -> str:
        """A SAP write."""
        calls.append(1)
        return "written"

    class Gate:
        """Pauses the write for people, as the kit's ApprovalHook does."""

        def register_hooks(self, registry, **_kw):
            registry.add_callback(BeforeToolCallEvent, self.gate)

        def gate(self, event):
            answer = event.interrupt("approval", reason={"proposal": "p-1"})
            if answer != "approved":
                event.cancel_tool = "The person did not approve this write."

    agent = strands.Agent(
        model=model,
        tools=[write],
        hooks=[Gate()],
        callback_handler=None,
        session_manager=manager(session_id="s-1", storage_dir=str(tmp_path)),
    )
    return agent, calls


@pytest.mark.parametrize("say", ["Releasing the block.", ""], ids=["text", "no-text"])
@pytest.mark.parametrize("answer", ["approved", "cancelled"])
def test_a_restored_paused_thread_resumes_into_a_valid_conversation(
    tmp_path, say, answer
):
    paused, _ = _agent(tmp_path, Scripted(say))
    (interrupt,) = paused("release invoice 5100004846").interrupts

    model = Scripted(say)
    restored, calls = _agent(tmp_path, model, Filtered)
    result = restored(
        [{"interruptResponse": {"interruptId": interrupt.id, "response": answer}}]
    )

    assert result.stop_reason == "end_turn"
    assert calls == ([1] if answer == "approved" else [])
    (sent,) = model.seen  # validated by the model, as Amazon Bedrock would
    if not say:
        assert sent[0]["content"] == [{"text": EARLIER_TURN}]


def test_without_the_repair_the_restore_is_the_b9_failure(tmp_path):
    paused, _ = _agent(tmp_path, Scripted("Releasing the block."))
    (interrupt,) = paused("release it").interrupts

    class Unrepaired(Filtered):
        def initialize(self, agent, **kwargs):
            FileSessionManager.initialize(self, agent, **kwargs)

    restored, _ = _agent(tmp_path, Scripted(""), Unrepaired)
    with pytest.raises(Exception, match="exceeds the number of toolUse blocks"):
        restored(
            [{"interruptResponse": {"interruptId": interrupt.id, "response": "x"}}]
        )


def test_a_thread_with_nothing_paused_is_left_as_restored():
    messages = [{"role": "user", "content": [{"text": "hi"}]}]
    assert with_paused_call(messages, None) is messages
    idle = type("S", (), {"activated": False, "pending_tool_execution": None})()
    assert with_paused_call(messages, idle) is messages
