# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""A tripwire on the ag-ui-strands pin, and the adapter behaviour the runtime relies on.

Four things in this codebase are correct only because of adapter behaviour that is
not part of any documented contract:

1. `aguiReducer.applyMessagesSnapshot` ASSIGNS assistant content rather than
   appending it, and every MESSAGES_SNAPSHOT carries the whole accumulated message
   list. That is safe only because the adapter issues a fresh message id after each
   snapshot splice. An adapter that reused an id would silently truncate assistant
   text to the latest fragment — no error, just missing output.
2. `basic_agent` constructs `StrandsAgent` AFTER `_create_agent`, because the adapter
   captures the tool registry at init and `_create_agent` is what strips the
   `target___` prefix from SAP tool names. Reversing the order exposes prefixed
   names that no longer match the names SOPs reference.
3. A run the turn limit or the run budget stops (`agent.cancel()`) ends in
   RUN_FINISHED, which `basic_agent` rewrites to the limit's code; and the token
   ceiling ends in a STRANDS_ERROR whose message `_sanitized_run_error` reads.
4. The per-thread agent keeps the template's tool executor and conversation window.

Each is driven here through the installed adapter with a stub model, so a re-cut
wheel or a moved pin fails on the behaviour, not on a string in its source.

Since 0.4 the adapter publishes Strands interrupts and accepts a resume. This runtime
raises none: `SAP_AUTH_INTERRUPT` defaults off and `HumanInTheLoop` is not wired, and
`basic_agent` reads any RUN_FINISHED as complete. Wiring approvals through interrupts
starts there.

When the pin moves, re-run these and update VERIFIED_VERSION.
"""

import asyncio
import re
from pathlib import Path

import pytest

VERIFIED_VERSION = "1.2.0"

_REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


def _pinned(package: str) -> str | None:
    for line in _REQUIREMENTS.read_text().splitlines():
        match = re.fullmatch(rf"{re.escape(package)}==([\w.]+)", line.strip())
        if match:
            return match.group(1)
    return None


def test_ag_ui_strands_is_pinned_to_the_verified_version():
    pinned = _pinned("ag-ui-strands")

    assert pinned is not None, "ag-ui-strands must stay pinned, not floating"
    assert pinned == VERIFIED_VERSION, (
        f"ag-ui-strands moved {VERIFIED_VERSION} -> {pinned}. Re-run this file against "
        f"the new version and update VERIFIED_VERSION."
    )


def test_the_protocol_package_is_pinned_too():
    # The reducer switches on AG-UI event type names, so the event vocabulary is a
    # contract as much as the adapter's behaviour is.
    assert _pinned("ag-ui-protocol") is not None, "ag-ui-protocol must stay pinned"


def _run(script: list, max_turns: int = 15):
    """One run through the real adapter: (events, MCP calls, turns hook, adapter).

    `script` is one `(text, tool name or None, stop reason)` per model call. The
    template is built the way `_create_agent` builds it: a Gateway tool under its
    `target___` name, renamed bare before the adapter is constructed.
    """
    pytest.importorskip("ag_ui_strands")
    from ag_ui.core import RunAgentInput, UserMessage
    from ag_ui_strands import StrandsAgent, StrandsAgentConfig
    from mcp.types import Tool as MCPTool
    from strands import Agent, ModelRetryStrategy
    from strands.hooks import BeforeInvocationEvent, BeforeModelCallEvent, HookProvider
    from strands.models.model import Model
    from strands.tools.mcp.mcp_agent_tool import MCPAgentTool
    from utils.conversation import MemorySafeSlidingWindow
    from utils.hooks import MaxTurnsHook
    from utils.mcp_topology import bare_names
    from utils.tool_order import CaseWriteOrderedExecutor

    class _Model(Model):
        def get_config(self):
            return {}

        def update_config(self, **kwargs):
            pass

        async def structured_output(self, *args, **kwargs):
            raise NotImplementedError

        async def stream(self, messages, tool_specs=None, system_prompt=None, **kw):
            text, tool_name, stop = script.pop(0)
            yield {"messageStart": {"role": "assistant"}}
            if text:
                yield {"contentBlockStart": {"start": {}}}
                yield {"contentBlockDelta": {"delta": {"text": text}}}
                yield {"contentBlockStop": {}}
            if tool_name:
                tool_use = {"toolUseId": "tu-1", "name": tool_name}
                yield {"contentBlockStart": {"start": {"toolUse": tool_use}}}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": "{}"}}}}
                yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": stop}}

    calls: list[str] = []

    class _Gateway:
        async def call_tool_async(self, *, tool_use_id, name, arguments, **kwargs):
            calls.append(name)
            return {
                "toolUseId": tool_use_id,
                "status": "success",
                "content": [{"text": "ok"}],
            }

    spec = MCPTool(name="sap___get_invoice", inputSchema={"type": "object"})
    template = Agent(
        model=_Model(),
        tools=[MCPAgentTool(spec, _Gateway())],
        callback_handler=None,
        retry_strategy=ModelRetryStrategy(max_attempts=4, initial_delay=2),
        tool_executor=CaseWriteOrderedExecutor(),
        conversation_manager=MemorySafeSlidingWindow(
            window_size=120, should_truncate_results=True
        ),
    )
    registry = template.tool_registry.registry
    for old, new in bare_names(list(registry)).items():
        tool = registry.pop(old)
        tool._agent_tool_name = new
        registry[new] = tool

    turns = MaxTurnsHook(max_turns)

    class _Hooks(HookProvider):
        def register_hooks(self, registry, **kwargs):
            registry.add_callback(BeforeInvocationEvent, turns.reset)
            registry.add_callback(BeforeModelCallEvent, turns.check)

    adapter = StrandsAgent(
        agent=template,
        name="SAPExceptionAgent",
        description="test",
        config=StrandsAgentConfig(
            session_manager_provider=lambda _: None,
            emit_messages_snapshot=True,
            replay_history_into_strands=False,
        ),
        hooks=[_Hooks()],
    )
    run_input = RunAgentInput(
        thread_id="thread-1",
        run_id="run-1",
        state={},
        messages=[UserMessage(id="u-1", role="user", content="go")],
        tools=[],
        context=[],
        forwarded_props={},
    )

    async def _collect():
        return [
            event.model_dump(mode="json", by_alias=True, exclude_none=True)
            async for event in adapter.run(run_input)
        ]

    return asyncio.run(_collect()), calls, turns, adapter


_CHECK_THEN_ANSWER = [
    ("Checking.", "get_invoice", "tool_use"),
    ("Done.", None, "end_turn"),
]


def test_renamed_tools_run_and_each_text_splice_gets_its_own_message_id():
    """Behaviours 1 and 2: the model's bare name runs the Gateway tool under its full
    name, and the two assistant texts land in two snapshot messages."""
    events, calls, _, _ = _run(list(_CHECK_THEN_ANSWER))

    assert calls == ["sap___get_invoice"]
    starts = [e for e in events if e["type"] == "TOOL_CALL_START"]
    assert [e["toolCallName"] for e in starts] == ["get_invoice"]

    snapshot = [e for e in events if e["type"] == "MESSAGES_SNAPSHOT"][-1]
    assistant = [m for m in snapshot["messages"] if m["role"] == "assistant"]
    ids = [m["id"] for m in assistant]
    assert len(ids) == len(set(ids)), "an assistant message id was reused"
    assert [m.get("content") for m in assistant if m.get("content")] == [
        "Checking.",
        "Done.",
    ]
    assert events[-1]["type"] == "RUN_FINISHED"


def test_the_thread_agent_keeps_the_templates_executor_and_window():
    """Behaviour 4: both are forwarded to the per-thread clone."""
    from utils.conversation import MemorySafeSlidingWindow
    from utils.tool_order import CaseWriteOrderedExecutor

    _, _, _, adapter = _run(list(_CHECK_THEN_ANSWER))
    thread_agent = adapter._agents_by_thread["thread-1"]

    assert isinstance(thread_agent.tool_executor, CaseWriteOrderedExecutor)
    window = thread_agent.conversation_manager
    assert isinstance(window, MemorySafeSlidingWindow)
    assert window.window_size == 120


def test_a_cancelled_run_finishes_so_the_route_can_name_the_limit():
    """Behaviour 3: `basic_agent` rewrites only a RUN_FINISHED to MAX_TURNS_REACHED.
    A RUN_ERROR here would be sanitized to AGENT_INTERNAL_ERROR and filed a failure."""
    events, _, turns, _ = _run(list(_CHECK_THEN_ANSWER), max_turns=1)

    assert turns.cancelled
    assert events[-1]["type"] == "RUN_FINISHED"


def test_the_token_ceiling_arrives_as_the_error_the_sanitizer_recognises():
    """Behaviour 3: `_sanitized_run_error` mints MAX_TOKENS_REACHED from this code and
    message prefix only."""
    events, _, _, _ = _run([("Partial", None, "max_tokens")])

    assert events[-1]["type"] == "RUN_ERROR"
    assert events[-1]["code"] == "STRANDS_ERROR"
    assert events[-1]["message"].startswith(
        "Model stopped generating due to maximum token limit."
    )
