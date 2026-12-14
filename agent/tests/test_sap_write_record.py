# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""A run records on its case that it started a SAP write, before the write, and makes
no write it could not record: the invoker parks a redelivered case carrying the record
instead of running it again (`invoker/index.py` `_write_started`).

Driven through a real Strands Agent, because what matters, that the tool never runs
after a failed record, belongs to Strands' event loop and not to the hook.
"""

from unittest import mock

from strands import Agent, tool
from strands.hooks import BeforeToolCallEvent
from strands.models.model import Model
from utils import approvals, case_persistence, hooks


class _StubModel(Model):
    """Asks for one `odata_update` and one `odata_read`, then answers with text."""

    def __init__(self):
        self.calls = 0

    def get_config(self):
        return {}

    def update_config(self, **k):
        pass

    async def structured_output(self, *a, **k):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kw):
        self.calls += 1
        yield {"messageStart": {"role": "assistant"}}
        if self.calls > 1:
            yield {"contentBlockStart": {"start": {}}}
            yield {"contentBlockDelta": {"delta": {"text": "Done."}}}
            yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "end_turn"}}
        else:
            for name in ("sap___odata_update", "odata_read"):
                use = {"toolUseId": f"tu-{name}", "name": name, "input": {}}
                yield {"contentBlockStart": {"start": {"toolUse": use}}}
                yield {"contentBlockDelta": {"delta": {"toolUse": {"input": "{}"}}}}
                yield {"contentBlockStop": {}}
            yield {"messageStop": {"stopReason": "tool_use"}}


def _run(monkeypatch, update_item):
    table = mock.MagicMock()
    table.update_item.side_effect = update_item
    monkeypatch.setattr(
        case_persistence, "_cases_table", lambda case_id: (table, {"case_id": case_id})
    )
    called = []

    @tool(name="sap___odata_update")
    def odata_update() -> str:
        """Write SAP."""
        called.append("write")
        return "ok"

    @tool
    def odata_read() -> str:
        """Read SAP."""
        called.append("read")
        return "ok"

    agent = Agent(
        model=_StubModel(), tools=[odata_update, odata_read], callback_handler=None
    )
    agent.hooks.add_callback(
        BeforeToolCallEvent, hooks.SapWriteHook("ap-case", "run-1").before_tool
    )
    agent("go")
    return table, called


def test_a_sap_write_is_recorded_on_the_case_before_it_runs(monkeypatch):
    table, called = _run(monkeypatch, None)
    assert sorted(called) == ["read", "write"]
    [record] = table.update_item.call_args_list
    assert record.kwargs["ExpressionAttributeNames"] == {"#w": "sap_write_started"}
    written = record.kwargs["ExpressionAttributeValues"][":w"]
    assert (written["run_id"], written["tool"]) == ("run-1", "odata_update")
    assert record.kwargs["ConditionExpression"] == "attribute_exists(case_id)"


def test_a_write_that_cannot_be_recorded_is_not_made(monkeypatch):
    table, called = _run(monkeypatch, RuntimeError("throttled"))
    # The read runs; the write does not.
    assert called == ["read"]
    assert table.update_item.call_count == 1


def _gated(monkeypatch, gate):
    """The run with an approval gate registered before the hook, as basic_agent does."""
    table = mock.MagicMock()
    monkeypatch.setattr(
        case_persistence, "_cases_table", lambda case_id: (table, {"case_id": case_id})
    )
    called = []

    @tool(name="sap___odata_update")
    def odata_update() -> str:
        """Write SAP."""
        called.append("write")
        return "ok"

    @tool
    def odata_read() -> str:
        """Read SAP."""
        return "ok"

    agent = Agent(
        model=_StubModel(), tools=[odata_update, odata_read], callback_handler=None
    )
    agent.hooks.add_callback(BeforeToolCallEvent, gate)
    agent.hooks.add_callback(
        BeforeToolCallEvent, hooks.SapWriteHook("ap-case", "run-1").before_tool
    )
    return agent, table, called


def _write_gate():
    def gate(event):
        if event.tool_use["name"] != "sap___odata_update":
            return
        if event.interrupt(approvals.INTERRUPT, reason={}) != "approved":
            event.cancel_tool = "The person did not approve this write."

    return gate


def test_a_write_the_approval_hook_pauses_is_not_recorded(monkeypatch):
    # B9: the redelivery was parked as "started a SAP write" when none had been made.
    agent, table, called = _gated(monkeypatch, _write_gate())
    (pending,) = agent("go").interrupts
    assert not table.update_item.called and called == []
    # Cancelled on the resume: still nothing goes to the Gateway, so nothing is recorded.
    answer = {"interruptResponse": {"interruptId": pending.id, "response": "cancelled"}}
    agent([answer])
    assert not table.update_item.called and called == []


def test_a_write_the_approval_hook_lets_through_is_recorded(monkeypatch):
    agent, table, called = _gated(monkeypatch, _write_gate())
    (pending,) = agent("go").interrupts
    agent([{"interruptResponse": {"interruptId": pending.id, "response": "approved"}}])
    assert called == ["write"]
    [record] = table.update_item.call_args_list
    assert record.kwargs["ExpressionAttributeValues"][":w"]["tool"] == "odata_update"


def test_the_hook_runs_after_the_approval_gate():
    from pathlib import Path

    source = (Path(hooks.__file__).parents[1] / "basic_agent.py").read_text()
    assert source.index("approvals.register_hooks(registry)") < source.index(
        "registry.add_callback(BeforeToolCallEvent, write_hook.before_tool)"
    )
