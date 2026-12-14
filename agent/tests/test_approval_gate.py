# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""utils/approval_gate.py: a write goes unattended until a refusal says it needs people;
the same call again pauses on the kit's interrupt, by its Gateway name."""

from __future__ import annotations

import json
import types

import pytest
import strands
from strands.hooks import AfterToolCallEvent
from strands.models import Model
from strands.session.file_session_manager import FileSessionManager
from utils import approval_gate, approvals

FULL = "sap-s4___odata_function_import"
BARE = "odata_function_import"
ALLOWED = {
    "API_SUPPLIERINVOICE_PROCESS_SRV": {
        "Release": {
            "ops": ["function_import"],
            "key": [],
            "fields": ["SupplierInvoice", "FiscalYear"],
        }
    }
}
RELEASE = {
    "service_name": "API_SUPPLIERINVOICE_PROCESS_SRV",
    "function_name": "Release",
    "parameters": {"SupplierInvoice": "5100000001", "FiscalYear": "2026"},
}
RUN = {
    "run_id": "r-1",
    "session_id": "s-1",
    "channel": "/runs/c",
    "person": "starter",
    "subject": {"kind": "case", "id": "ap-1"},
}


class _Table:
    def __init__(self):
        self.items = {}

    def put_item(self, Item, ConditionExpression=None):
        self.items.setdefault(Item["proposal_id"], Item)


@pytest.fixture
def table(monkeypatch):
    fake = _Table()
    monkeypatch.setenv("PROPOSALS_TABLE", "Proposals")
    monkeypatch.setenv("APPROVALS_ALLOWED", json.dumps(ALLOWED))
    resource = types.SimpleNamespace(Table=lambda _name: fake)
    import boto3

    monkeypatch.setattr(boto3, "resource", lambda _service: resource)
    return fake


def _agent(tmp_path, args, answers):
    """An Agent offered the write by its bare name, whose model makes the call and makes it
    once more after a refusal; the tool answers `answers` in turn."""
    calls = []

    @strands.tool(name=BARE)
    def write(service_name: str, function_name: str, parameters: dict) -> dict:
        """A SAP write."""
        calls.append(parameters)
        text = answers.pop(0)
        status = "error" if approval_gate.APPROVAL_NEEDED in text else "success"
        return {"status": status, "content": [{"text": text}]}

    class Scripted(Model):
        def update_config(self, **kwargs): ...
        def get_config(self):
            return {}

        async def structured_output(self, *a, **k):
            raise NotImplementedError

        async def stream(self, messages, tool_specs=None, system_prompt=None, **kw):
            said = json.dumps(messages)
            uses = sum("toolUse" in b for m in messages for b in m["content"])
            again = approval_gate.APPROVAL_NEEDED in said and uses < 2
            yield {"messageStart": {"role": "assistant"}}
            if uses == 0 or again:
                start = {"toolUse": {"toolUseId": f"t-{uses + 1}", "name": BARE}}
                yield {"contentBlockStart": {"start": start}}
                yield {
                    "contentBlockDelta": {
                        "delta": {"toolUse": {"input": json.dumps(args)}}
                    }
                }
                yield {"contentBlockStop": {}}
                yield {"messageStop": {"stopReason": "tool_use"}}
            else:
                yield {"contentBlockDelta": {"delta": {"text": "done"}}}
                yield {"contentBlockStop": {}}
                yield {"messageStop": {"stopReason": "end_turn"}}

    hook, needs = approval_gate.approval_hook(
        run=RUN, client=None, registered=[FULL], renames={FULL: BARE}
    )

    class Provider:
        def register_hooks(self, registry, **_kw):
            hook.register_hooks(registry)
            registry.add_callback(AfterToolCallEvent, needs.after)

    agent = strands.Agent(
        model=Scripted(),
        tools=[write],
        hooks=[Provider()],
        callback_handler=None,
        session_manager=FileSessionManager(session_id="s-1", storage_dir=str(tmp_path)),
    )
    return agent, calls


def test_a_write_the_check_admits_goes_unattended(tmp_path, table):
    agent, calls = _agent(tmp_path, RELEASE, ['{"success": true}'])
    assert agent("release it").stop_reason == "end_turn"
    assert calls == [RELEASE["parameters"]] and table.items == {}


def test_a_write_that_needs_people_pauses_when_made_again(tmp_path, table):
    refused = (
        f"refused by the run checks: over the limit. {approval_gate.APPROVAL_NEEDED}"
    )
    agent, calls = _agent(tmp_path, RELEASE, [refused])
    result = agent("release it")
    assert result.stop_reason == "interrupt"
    assert calls == [RELEASE["parameters"]]  # the second call never ran
    (item,) = table.items.values()
    assert item["target"] == "sap-s4" and item["tool_use_id"] == "t-2"
    assert item["proposal_id"] == approvals.proposal_id_for("t-2")
    assert item["person"] == "starter" and item["subject"] == RUN["subject"]


def test_a_write_outside_the_allowlist_is_never_unattended(tmp_path, table):
    park = {**RELEASE, "function_name": "Park"}
    agent, calls = _agent(tmp_path, park, ['{"success": true}'])
    agent("park it")
    assert calls == [] and table.items == {}


def test_no_proposals_table_leaves_the_check_to_decide(monkeypatch):
    monkeypatch.delenv("PROPOSALS_TABLE", raising=False)
    assert approval_gate.approval_hook(
        run=RUN, client=None, registered=[FULL], renames={}
    ) == (None, None)


def _input(**fields):
    from ag_ui.core import RunAgentInput

    return RunAgentInput.model_validate(
        {
            "threadId": "s-1",
            "runId": "r-2",
            "messages": [{"id": "m-1", "role": "user", "content": "next"}],
            "tools": [],
            "context": [],
            "state": None,
            **fields,
        }
    )


def test_a_new_turn_over_a_paused_write_cancels_it_first(tmp_path, table):
    import asyncio

    from ag_ui_strands import StrandsAgent

    refused = f"over the limit. {approval_gate.APPROVAL_NEEDED}"
    agent, _ = _agent(tmp_path, RELEASE, [refused])
    (pending,) = agent("release it").interrupts
    adapter = StrandsAgent(agent=strands.Agent(callback_handler=None), name="probe")
    adapter._agents_by_thread["s-1"] = agent
    cancel, given = asyncio.run(approval_gate.thread_inputs(adapter, _input(), None))
    assert [(e.interrupt_id, e.status) for e in cancel.resume] == [
        (pending.id, "cancelled")
    ]
    assert given.messages[0].content == "next"


def test_the_threads_agent_is_built_once_before_the_run(tmp_path):
    import asyncio

    from ag_ui_strands import StrandsAgent

    adapter = StrandsAgent(agent=strands.Agent(callback_handler=None), name="probe")
    cancel, _ = asyncio.run(approval_gate.thread_inputs(adapter, _input(), None))
    assert cancel is None and "s-1" in adapter._agents_by_thread


@pytest.mark.parametrize(
    "name, kit",
    [("approvals.py", "agent/approvals.py"), ("proposal.py", "proposal.py")],
)
def test_the_approvals_modules_are_the_kits(name, kit):
    from pathlib import Path

    utils = Path(approval_gate.__file__).parent
    repo = Path(__file__).resolve().parents[4]
    assert (utils / name).is_symlink()
    assert (utils / name).resolve() == (repo / "sap_kit" / kit).resolve()
