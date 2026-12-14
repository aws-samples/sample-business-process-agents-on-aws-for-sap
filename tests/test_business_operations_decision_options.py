# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Decision options: the agent offers outcomes and a person picks one. No option makes a
write: the agent makes the chosen outcome's write, and a write that needs people waits on
its own proposal.

Each link is tested where it lives: the case tool that records the set, the reply route
that picks from it, the invoker, whose grant names no write for an option chosen on the
case, and the prompt the resumed run reads.
"""

from __future__ import annotations

import json

import pytest
from test_business_operations_api import (
    CASE,
    USERS,
    _cases,
    _event,
)
from test_business_operations_api_invoker import invoker  # noqa: F401 - fixture
from test_business_operations_data import CASE_ID, handler  # noqa: F401 - fixture

RELEASE = {
    "op": "function_import",
    "service": "API_SUPPLIERINVOICE_PROCESS_SRV",
    "entity": "Release",
    "key": "5100004416/2026",
    "fields": [
        {"name": "SupplierInvoice", "proposed": "'5100004416'"},
        {"name": "FiscalYear", "proposed": "'2026'"},
    ],
}
SHORT_PAY = {
    "op": "update",
    "service": "API_SUPPLIERINVOICE_PROCESS_SRV",
    "entity": "A_SupplierInvoice",
    "fields": [{"name": "InvoiceGrossAmount", "proposed": "950.00", "current": "1000"}],
}
RAW = [
    {"id": "release", "label": "Release", "effect": "Pays on the due date."},
    {"id": "short_pay", "label": "Short pay", "effect": "Pays 950."},
    {"id": "reject", "label": "Reject", "effect": "Closes; SAP unchanged."},
]
APPROVERS = {"ap": {"approve_groups": ["ap-approvers"]}}
APPROVED_AT = "2026-11-03T08:58:22+00:00"
NOW = 1793696302 + 60  # a minute after APPROVED_AT


def _options():
    import decision_options

    options = decision_options.narrow(RAW)
    return {
        "set_id": decision_options.set_id(options),
        "recorded_at": "t",
        "options": options,
    }


# ── the set the agent records ──


def test_a_set_is_narrowed_and_keeps_its_order():
    import decision_options

    options = decision_options.narrow(json.dumps(RAW))
    assert options == RAW


@pytest.mark.parametrize(
    "raw",
    [
        RAW[:1],  # one option is not a choice
        RAW * 3,  # more than six
        [RAW[0], {**RAW[1], "id": "release"}],  # the same id twice
        [RAW[0], {**RAW[1], "id": "Short Pay"}],
        [RAW[0], {**RAW[1], "label": ""}],
        [RAW[0], {**RAW[1], "label": "x" * 81}],
        [RAW[0], {**RAW[1], "effect": "two\nlines"}],
        [RAW[0], {**RAW[1], "colour": "red"}],
        # An option makes no write, whatever it carries.
        [RAW[0], {**RAW[1], "write": SHORT_PAY}],
        [RAW[0], {**RAW[1], "write": RELEASE}],
        [RAW[0], {**RAW[1], "write": None}],
        "not json",
    ],
)
def test_a_set_a_person_could_not_choose_from_is_refused_whole(raw):
    import decision_options

    with pytest.raises(decision_options.OptionsError):
        decision_options.narrow(raw)


def test_an_option_with_a_write_is_told_to_make_the_write_instead():
    import decision_options

    with pytest.raises(decision_options.OptionsError, match="makes no write"):
        decision_options.narrow([RAW[0], {**RAW[1], "write": SHORT_PAY}])


def test_the_case_tool_records_a_set_only_as_it_parks_the_case(handler):  # noqa: F811
    reply = handler._update_case(
        {
            "case_id": CASE_ID,
            "updates": json.dumps(
                {"status": "awaiting_human_input", "decision_options": RAW}
            ),
            "action": "asked",
        }
    )
    assert "error" not in reply, reply
    call = handler._table.calls[-1]
    names = call["ExpressionAttributeNames"]
    stored = next(
        call["ExpressionAttributeValues"][k.replace("#", ":")]
        for k, v in names.items()
        if v == "decision_options"
    )
    assert stored["set_id"] == _options()["set_id"] and stored["recorded_at"]
    assert [o["id"] for o in stored["options"]] == ["release", "short_pay", "reject"]
    assert "decision_options" not in call["UpdateExpression"].split("REMOVE")[-1]


@pytest.mark.parametrize("status", ["complete", "manual_review_required", None])
def test_a_set_beside_any_other_status_is_refused_whole(handler, status):  # noqa: F811
    updates = {"decision_options": RAW, **({"status": status} if status else {})}
    reply = handler._update_case(
        {"case_id": CASE_ID, "updates": json.dumps(updates), "action": "a"}
    )
    assert "awaiting_human_input" in reply["error"]
    assert not handler._table.calls


def test_a_bad_set_writes_nothing(handler):  # noqa: F811
    updates = {"status": "awaiting_human_input", "decision_options": RAW[:1]}
    reply = handler._update_case(
        {"case_id": CASE_ID, "updates": json.dumps(updates), "action": "a"}
    )
    assert "2-6" in reply["error"] and not handler._table.calls


@pytest.mark.parametrize("status", ["awaiting_human_input", "complete"])
def test_a_status_written_without_a_set_removes_the_last_one(handler, status):  # noqa: F811
    handler._update_case(
        {"case_id": CASE_ID, "updates": json.dumps({"status": status}), "action": "a"}
    )
    assert (
        "decision_options"
        in handler._table.calls[-1]["UpdateExpression"].split("REMOVE")[1]
    )


def test_a_note_without_a_status_leaves_the_set(handler):  # noqa: F811
    handler._update_case(
        {"case_id": CASE_ID, "updates": json.dumps({"title": "x"}), "action": "a"}
    )
    assert "decision_options" not in handler._table.calls[-1]["UpdateExpression"]


def test_the_tool_spec_tells_the_agent_about_the_set():
    from test_business_operations_data import _stack, _update_tool_text

    text = _update_tool_text(_stack())
    assert "decision_options" in text and "awaiting_human_input" in text


# ── choosing, on the app's reply route ──


def _case(status="awaiting_human_input", options=True):
    return {
        "case_id": CASE,
        "pack_id": "ap",
        "status": status,
        "agent_traces": [],
        "cost_summary": {"invocation_count": 3},
        **({"decision_options": _options()} if options else {}),
    }


def _reply(monkeypatch, body, case=None, groups=(USERS, "ap-approvers")):
    mod, table, sqs = _cases(monkeypatch, APPROVERS, items={CASE: case or _case()})
    event = _event(
        "POST",
        "/cases/{case_id}/reply",
        groups=groups,
        pathParameters={"case_id": CASE},
        body=json.dumps(body),
    )
    event["path"] = f"/cases/{CASE}/reply"
    response = mod.handler(event, None)
    return response["statusCode"], json.loads(response["body"]), table, sqs


def test_an_option_stored_with_a_write_is_decided_on_its_proposal(monkeypatch):
    # A set recorded before options lost their writes: the write is approved on the
    # proposal the agent pauses it on, never on the case's log, so the app's choice
    # records nothing and queues nothing.
    case = _case()
    case["decision_options"]["options"][1]["write"] = SHORT_PAY
    status, body, table, sqs = _reply(
        monkeypatch, {"option": "short_pay", "message": "ok"}, case
    )
    assert status == 410 and "/proposals/{proposal_id}" in body["error"]
    assert not table.updates and not sqs.sent


def test_an_option_still_goes_while_the_run_waits_on_its_proposal(monkeypatch):
    # Choosing an option declines the paused write; only a plain reply is refused then.
    case = {**_case(), "open_proposal_id": "proposal-1"}
    status, _, table, sqs = _reply(
        monkeypatch, {"option": "short_pay", "message": "ok"}, case
    )
    assert status == 200 and sqs.sent
    assert "open_proposal_id" not in table.updates[0]["ConditionExpression"]


@pytest.mark.parametrize("option", ["release", "short_pay", "reject"])
def test_choosing_an_option_approves_no_write(monkeypatch, option):
    status, _, table, sqs = _reply(monkeypatch, {"option": option, "message": "ok"})
    assert status == 200
    entry = table.updates[0]["ExpressionAttributeValues"][":entry"][0]
    assert entry["action"] == "human_chose" and entry["option"] == option
    assert entry["source"] == "console"
    assert "approved_write" not in entry and "option_write" not in entry
    payload = json.loads(sqs.sent[0]["MessageBody"])["payload"]
    assert payload["decision"] == "chose" and "approved_write" not in payload


@pytest.mark.parametrize(
    "body,case,code,field",
    [
        ({"option": "Release", "message": "m"}, None, 400, "option"),
        (
            {"option": "release", "decision": "approved", "message": "m"},
            None,
            400,
            "option",
        ),
        ({"decision": "approved", "message": "m"}, None, 410, None),
        ({"decision": "denied", "message": "m"}, None, 410, None),
        ({"option": "release", "message": "m"}, _case(options=False), 409, None),
        ({"option": "pay_twice", "message": "m"}, None, 409, None),
        ({"option": "release", "message": "m"}, _case(status="processing"), 409, None),
    ],
)
def test_a_bare_unknown_or_stale_choice_records_nothing(
    monkeypatch, body, case, code, field
):
    status, answer, table, sqs = _reply(monkeypatch, body, case)
    assert status == code, answer
    assert answer.get("field") == field
    assert not table.updates and not sqs.sent
    if code == 409 and case is None:
        assert answer["options"] == ["release", "short_pay", "reject"]


def test_a_reply_on_a_case_with_options_still_authorises_nothing(monkeypatch):
    status, _, table, _sqs = _reply(
        monkeypatch, {"decision": "replied", "message": "?"}
    )
    assert status == 200
    entry = table.updates[0]["ExpressionAttributeValues"][":entry"][0]
    assert entry["action"] == "human_replied" and "approved_write" not in entry


def test_a_reply_on_a_case_without_options_keeps_no_set_condition(monkeypatch):
    status, _, table, _ = _reply(
        monkeypatch, {"decision": "replied", "message": "ok"}, _case(options=False)
    )
    assert status == 200
    condition = table.updates[0]["ConditionExpression"]
    assert "decision_options" not in condition


def test_a_caller_who_may_not_decide_learns_nothing_of_the_options(monkeypatch):
    status, answer, table, _ = _reply(
        monkeypatch, {"option": "pay_twice", "message": "m"}, groups=(USERS,)
    )
    assert status == 403 and "options" not in answer and not table.updates


def test_a_set_changed_since_the_read_is_a_409(monkeypatch):
    mod, table, sqs = _cases(monkeypatch, APPROVERS, items={CASE: _case()})
    table.refuse_updates = True
    event = _event(
        "POST",
        "/cases/{case_id}/reply",
        groups=(USERS, "ap-approvers"),
        pathParameters={"case_id": CASE},
        body=json.dumps({"option": "reject", "message": "m"}),
    )
    event["path"] = f"/cases/{CASE}/reply"
    response = mod.handler(event, None)
    assert response["statusCode"] == 409 and not sqs.sent


# ── the grant, and the run checks ──


def _approval(write, **kw):
    # As an older release's decision route recorded it, digest and all.
    return {
        "action": "human_approved",
        "timestamp": APPROVED_AT,
        "actor": "sub-1",
        "source": "console",
        "option": "short_pay",
        "option_label": "Short pay",
        "option_write": write,
        "approved_write": "a" * 64,
        **kw,
    }


def _grant(invoker, action_log, traces=()):  # noqa: F811
    table = invoker.dynamodb.Table.return_value
    table.get_item.side_effect = None
    table.get_item.return_value = {
        "Item": {
            "pack_id": "ap",
            "action_log": action_log,
            "agent_traces": list(traces),
        }
    }
    claim = {
        "case_id": CASE,
        "trigger": "console-action",
        "payload": {"decision": "approved"},
    }
    return invoker._grant_item(claim, "r", attended=False, now=NOW)


def test_an_option_chosen_on_the_case_lifts_no_gate(invoker):  # noqa: F811
    # A write is decided on its proposal (the kit's approvals routes), whose resume
    # names its digest on the grant; an older release's record of an option names none.
    for write in (RELEASE, SHORT_PAY):
        item = _grant(invoker, [_approval(write)])
        assert "digest" not in item and "target" not in item


def test_a_run_starting_removes_the_last_set(invoker):  # noqa: F811
    table = invoker.dynamodb.Table.return_value
    invoker._update_status(table, {"case_id": CASE}, "processing", "manual")
    assert (
        "REMOVE status_reason, decision_options"
        in (table.update_item.call_args.kwargs["UpdateExpression"])
    )
    invoker._update_status(table, {"case_id": CASE}, "complete", "manual")
    assert (
        "decision_options" not in table.update_item.call_args.kwargs["UpdateExpression"]
    )
