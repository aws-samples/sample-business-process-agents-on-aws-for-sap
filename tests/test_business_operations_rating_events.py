# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""business-operations rating history: the rating route's transaction, the participant
refusal, the history route and `ops.py ratings-migrate`.

The route runs in-process against an in-memory DynamoDB that evaluates the condition and
update expressions the route sends (only the forms it sends), so each condition is
checked by a test that fails when the condition is removed.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import ClassVar

import boto3
import pytest

REPO = Path(__file__).resolve().parents[3]
UC = REPO / "use-cases" / "business-operations"
LAYER = UC / "api" / "layer" / "python"
sys.path.insert(0, str(LAYER))

CONSOLE = "console-client"
USERS = "business-operations-users"
AUTHORS, AP_AUTHORS = "authors", "ap-authors"
APPROVERS, WORKERS = "ap-approvers", "case-workers"
CASE = "ap-" + "b" * 26
PACKS = {"ap": {"author_groups": [AP_AUTHORS], "approve_groups": [APPROVERS]}}

_MISSING = object()


class Canceled(Exception):
    def __init__(self, reasons):
        super().__init__("TransactionCanceledException")
        self.response = {"CancellationReasons": reasons}


class _Exceptions:
    TransactionCanceledException = Canceled
    ConditionalCheckFailedException = type("ConditionalCheckFailed", (Exception,), {})


def _path(expr: str, names: dict) -> list[str]:
    return [names.get(p, p) for p in expr.strip().split(".")]


def _get(item: dict, path: list[str]):
    node = item
    for part in path:
        if not isinstance(node, dict) or part not in node:
            return _MISSING
        node = node[part]
    return node


def _holds(condition: str | None, item: dict, names: dict, values: dict) -> bool:
    for atom in (condition or "").split(" AND ") if condition else []:
        atom = atom.strip()
        if m := re.fullmatch(r"attribute_exists\((.+)\)", atom):
            ok = _get(item, _path(m[1], names)) is not _MISSING
        elif m := re.fullmatch(r"attribute_not_exists\((.+)\)", atom):
            ok = _get(item, _path(m[1], names)) is _MISSING
        elif m := re.fullmatch(r"(\S+) = (:\w+)", atom):
            ok = _get(item, _path(m[1], names)) == values[m[2]]
        else:
            raise AssertionError(f"the fake does not know {atom!r}")
        if not ok:
            return False
    return True


def _apply(update: str, item: dict, names: dict, values: dict) -> None:
    assert update.startswith("SET "), update
    for clause in update[4:].split(", "):
        target, value = (x.strip() for x in clause.split(" = "))
        path = _path(target, names)
        parent = _get(item, path[:-1]) if len(path) > 1 else item
        if not isinstance(parent, dict):
            raise TypeError(f"ValidationException: no map at {path[:-1]}")
        parent[path[-1]] = copy.deepcopy(values[value])


class FakeDynamo:
    """Two tables, keyed as the stack keys them; TransactWriteItems all or nothing."""

    KEYS: ClassVar[dict] = {"cases": ("case_id",), "events": ("case_id", "rating_id")}

    def __init__(self):
        self.data = {name: {} for name in self.KEYS}
        self.transactions: list[list[dict]] = []
        outer = self

        class Client:
            exceptions = _Exceptions

            def transact_write_items(self, TransactItems):
                outer.transact(TransactItems)

        self.meta = type("M", (), {"client": Client()})()

    def key(self, table: str, key_or_item: dict) -> tuple:
        return tuple(key_or_item[k] for k in self.KEYS[table])

    def put(self, table: str, item: dict) -> None:
        self.data[table][self.key(table, item)] = copy.deepcopy(item)

    def item(self, table: str, **key) -> dict | None:
        return self.data[table].get(self.key(table, key))

    def transact(self, items: list[dict]) -> None:
        self.transactions.append(items)
        staged, reasons, failed = [], [], False
        for op in items:
            ((kind, spec),) = op.items()
            table = spec["TableName"]
            key = self.key(table, spec.get("Key") or spec["Item"])
            current = self.data[table].get(key)
            names = spec.get("ExpressionAttributeNames", {})
            values = spec.get("ExpressionAttributeValues", {})
            ok = _holds(spec.get("ConditionExpression"), current or {}, names, values)
            reason = {"Code": "None"}
            if not ok:
                failed = True
                reason = {"Code": "ConditionalCheckFailed"}
                if current and spec.get("ReturnValuesOnConditionCheckFailure"):
                    reason["Item"] = copy.deepcopy(current)
            reasons.append(reason)
            staged.append((kind, table, key, spec, current))
        if failed:
            raise Canceled(reasons)
        for kind, table, key, spec, current in staged:
            if kind == "Put":
                self.data[table][key] = copy.deepcopy(spec["Item"])
            else:
                new = copy.deepcopy(current or dict(spec["Key"]))
                _apply(
                    spec["UpdateExpression"],
                    new,
                    spec.get("ExpressionAttributeNames", {}),
                    spec.get("ExpressionAttributeValues", {}),
                )
                self.data[table][key] = new

    def Table(self, name: str):
        outer = self

        class T:
            def get_item(self, Key, **_):
                found = outer.data[name].get(outer.key(name, Key))
                return {"Item": copy.deepcopy(found)} if found else {}

            def query(self, ExpressionAttributeValues, ScanIndexForward=True, **_):
                case_id = ExpressionAttributeValues[":c"]
                rows = sorted(
                    (v for k, v in outer.data[name].items() if k[0] == case_id),
                    key=lambda r: r["rating_id"],
                    reverse=not ScanIndexForward,
                )
                return {"Items": copy.deepcopy(rows)}

            def scan(self, **_):
                return {"Items": copy.deepcopy(list(outer.data[name].values()))}

        t = T()
        t.name = name
        return t


@pytest.fixture
def ddb():
    db = FakeDynamo()
    db.put("cases", {"case_id": CASE, "pack_id": "ap", "status": "complete"})
    return db


@pytest.fixture
def route(ddb, monkeypatch):
    monkeypatch.setenv("API_ALLOWED_CLIENTS", CONSOLE)
    monkeypatch.setenv("USERS_GROUP", USERS)
    monkeypatch.setenv("SOP_AUTHOR_GROUPS", AUTHORS)
    monkeypatch.setenv("CASE_WORKER_GROUPS", WORKERS)
    monkeypatch.setenv("TABLE_NAME", "cases")
    monkeypatch.setenv("RATING_EVENTS_TABLE", "events")
    monkeypatch.setenv("ENTITLEMENT_MAP", json.dumps(PACKS))
    monkeypatch.setattr(boto3, "resource", lambda *a, **k: ddb)
    monkeypatch.setattr(boto3, "client", lambda *a, **k: object())
    spec = importlib.util.spec_from_file_location(
        "bo_api_cases_ratings", UC / "api" / "cases" / "index.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _rate(route, rating, sub="sub-1", groups=(USERS, WORKERS), comment=None):
    claims = {
        "aud": CONSOLE,
        "sub": sub,
        "email": f"{sub}@example.com",
        "cognito:groups": "[" + " ".join(groups) + "]",
    }
    body = {"rating": rating, **({"comment": comment} if comment else {})}
    event = {
        "httpMethod": "PUT",
        "resource": "/cases/{case_id}/rating",
        "path": f"/cases/{CASE}/rating",
        "headers": {},
        "pathParameters": {"case_id": CASE},
        "body": json.dumps(body),
        "requestContext": {"authorizer": {"claims": claims}, "requestId": "r"},
    }
    response = route.handler(event, None)
    return response["statusCode"], json.loads(response["body"])


def _history(route, sub="sub-9"):
    claims = {"aud": CONSOLE, "sub": sub, "cognito:groups": f"[{USERS}]"}
    event = {
        "httpMethod": "GET",
        "resource": "/cases/{case_id}/ratings",
        "path": f"/cases/{CASE}/ratings",
        "headers": {},
        "pathParameters": {"case_id": CASE},
        "requestContext": {"authorizer": {"claims": claims}, "requestId": "r"},
    }
    response = route.handler(event, None)
    return response["statusCode"], json.loads(response["body"])


def _events(ddb) -> list[dict]:
    return sorted(ddb.data["events"].values(), key=lambda e: e["rating_id"])


# ── the transaction ──


def test_a_first_rating_appends_an_event_and_sets_the_case_view(route, ddb):
    status, body = _rate(route, "positive", comment="Right call on the IBAN.")
    assert status == 200, body
    (event,) = _events(ddb)
    assert event["rating_id"] == body["rating_id"]
    assert event["value"] == "positive" and event["valid"] is True
    assert event["rationale"] == "Right call on the IBAN."
    assert event["source"] == {
        "type": "HUMAN",
        "id": "sub-1",
        "name": "sub-1@example.com",
    }
    assert event["pack_id"] == "ap" and "overrides" not in event
    entry = ddb.item("cases", case_id=CASE)["ratings"]["sub-1"]
    assert (
        entry["rating_id"] == event["rating_id"]
        and entry["comment"] == event["rationale"]
    )


def test_an_override_marks_the_old_event_invalid_and_keeps_it(route, ddb):
    _, first = _rate(route, "positive")
    _, second = _rate(route, "negative", comment="Wrong vendor")
    old, new = _events(ddb)
    assert (
        old["rating_id"] == first["rating_id"]
        and new["rating_id"] == second["rating_id"]
    )
    assert (
        old["valid"] is False and old["invalidated_at"] and old["value"] == "positive"
    )
    assert new["valid"] is True and new["overrides"] == old["rating_id"]
    view = ddb.item("cases", case_id=CASE)["ratings"]
    assert view["sub-1"]["rating_id"] == new["rating_id"]
    # A second rater adds a view entry beside the first, and an event of their own.
    assert _rate(route, "positive", sub="sub-2")[0] == 200
    assert set(ddb.item("cases", case_id=CASE)["ratings"]) == {"sub-1", "sub-2"}
    assert len(_events(ddb)) == 3


def test_the_history_route_returns_every_event_newest_first(route, ddb):
    _rate(route, "positive")
    _rate(route, "negative")
    status, body = _history(route)
    assert status == 200
    assert [e["value"] for e in body["items"]] == ["negative", "positive"]
    assert [e["valid"] for e in body["items"]] == [True, False]


def test_a_save_that_read_a_stale_entry_is_refused(route, ddb):
    # Two saves by one rater both read the same entry; the first wins, the second must not.
    _rate(route, "positive")
    stale = copy.deepcopy(ddb.item("cases", case_id=CASE))
    _rate(route, "negative")
    ddb_get = route.table.get_item
    route.table.get_item = lambda **kw: {"Item": copy.deepcopy(stale)}
    status, body = _rate(route, "negative", comment="late")
    route.table.get_item = ddb_get
    assert status == 409, body
    assert len(_events(ddb)) == 2  # nothing of the refused save was written


def test_the_case_view_refuses_a_stale_read_even_if_the_event_check_were_gone(
    route, ddb
):
    # The case entry's own condition, on its own: a save that read no entry may not
    # replace one that appeared meanwhile.
    _rate(route, "positive", sub="sub-2")
    before = copy.deepcopy(ddb.item("cases", case_id=CASE))
    _rate(route, "positive")
    route.table.get_item = lambda **kw: {"Item": copy.deepcopy(before)}
    assert _rate(route, "negative")[0] == 409


def test_an_override_needs_the_previous_event_still_valid(route, ddb):
    # The event's own condition: an event already overridden is never overridden again.
    _, first = _rate(route, "positive")
    ddb.item("events", case_id=CASE, rating_id=first["rating_id"])["valid"] = False
    assert _rate(route, "negative")[0] == 409
    assert len(_events(ddb)) == 1


def test_an_override_needs_the_case_to_still_name_the_event_read(route, ddb):
    # The case entry's own condition: both events valid, the entry naming the newer one,
    # and a save that read the older one.
    _, first = _rate(route, "positive")
    stale = copy.deepcopy(ddb.item("cases", case_id=CASE))
    _, second = _rate(route, "negative")
    ddb.item("events", case_id=CASE, rating_id=first["rating_id"])["valid"] = True
    route.table.get_item = lambda **kw: {"Item": copy.deepcopy(stale)}
    assert _rate(route, "negative", comment="late")[0] == 409
    assert (
        ddb.item("cases", case_id=CASE)["ratings"]["sub-1"]["rating_id"]
        == (second["rating_id"])
    )


def test_a_first_rater_cannot_replace_a_map_that_appeared_meanwhile(route, ddb):
    unrated = copy.deepcopy(ddb.item("cases", case_id=CASE))
    _rate(route, "positive", sub="sub-2")
    route.table.get_item = lambda **kw: {"Item": copy.deepcopy(unrated)}
    assert _rate(route, "negative")[0] == 409
    assert set(ddb.item("cases", case_id=CASE)["ratings"]) == {"sub-2"}


def test_an_event_id_is_never_written_twice(route, ddb, monkeypatch):
    _, first = _rate(route, "positive", sub="sub-2")
    monkeypatch.setattr(
        route.rating_events, "new_rating_id", lambda now: first["rating_id"]
    )
    assert _rate(route, "negative")[0] == 409
    assert (
        ddb.item("events", case_id=CASE, rating_id=first["rating_id"])["value"]
        == "positive"
    )


def test_a_rating_on_a_missing_case_writes_nothing(route, ddb):
    ddb.data["cases"].clear()
    assert _rate(route, "positive")[0] == 404
    assert not ddb.transactions


def test_a_case_deleted_between_read_and_write_is_a_404(route, ddb):
    real = ddb.item("cases", case_id=CASE)
    route.table.get_item = lambda **kw: {"Item": copy.deepcopy(real)}
    ddb.data["cases"].clear()
    assert _rate(route, "positive")[0] == 404
    assert not ddb.data["events"]


def test_an_entry_from_before_rating_history_is_recorded_when_overridden(route, ddb):
    ddb.put(
        "cases",
        {
            "case_id": CASE,
            "pack_id": "ap",
            "ratings": {
                "sub-1": {
                    "rating": "positive",
                    "name": "x",
                    "at": "2026-11-01T00:00:00",
                }
            },
        },
    )
    assert _rate(route, "negative")[0] == 200
    legacy, new = _events(ddb)
    assert legacy["migrated"] is True and legacy["valid"] is False
    assert legacy["created_at"] == "2026-11-01T00:00:00"
    assert new["overrides"] == legacy["rating_id"]


def test_the_api_never_deletes_an_event_or_changes_its_value(route, ddb):
    _rate(route, "positive")
    _rate(route, "negative")
    for items in ddb.transactions:
        for op in items:
            assert set(op) <= {"Put", "Update"}
            spec = op.get("Update")
            if spec and spec["TableName"] == "events":
                assert spec["UpdateExpression"] == "SET #v = :f, #i = :now"
    source = (UC / "api" / "cases" / "index.py").read_text()
    assert "delete_item" not in source and '"Delete"' not in source


# ── roles and participants ──


@pytest.mark.parametrize(
    "groups,roles",
    [
        ((USERS,), {"author": False, "approver": False, "case_worker": False}),
        ((USERS, WORKERS), {"author": False, "approver": False, "case_worker": True}),
        ((USERS, APPROVERS), {"author": False, "approver": True, "case_worker": False}),
        (
            (USERS, AUTHORS, AP_AUTHORS),
            {"author": True, "approver": False, "case_worker": False},
        ),
        # The pack's author grant without the floor is not an author.
        (
            (USERS, AP_AUTHORS),
            {"author": False, "approver": False, "case_worker": False},
        ),
    ],
)
def test_the_event_records_the_raters_roles_from_the_token(route, ddb, groups, roles):
    assert _rate(route, "positive", groups=groups)[0] == 200
    (event,) = _events(ddb)
    assert event["roles"] == roles
    assert ddb.item("cases", case_id=CASE)["ratings"]["sub-1"]["roles"] == roles


def test_an_authors_comment_is_still_marked_for_the_lesson_builder(route, ddb):
    _rate(route, "negative", groups=(USERS, AUTHORS, AP_AUTHORS), comment="Check bank")
    assert ddb.item("cases", case_id=CASE)["ratings"]["sub-1"]["author"] is True
    _rate(route, "negative", sub="sub-2", comment="a reader's note")
    assert "author" not in ddb.item("cases", case_id=CASE)["ratings"]["sub-2"]


@pytest.mark.parametrize(
    "case",
    [
        {"run_initiators": {"sub-1", "machine-client"}},
        {"action_log": [{"action": "human_approved", "actor": "sub-1"}]},
        {"action_log": [{"action": "human_replied", "actor": "sub-1"}]},
    ],
    ids=["initiator", "approver", "replied"],
)
def test_a_participant_is_refused_and_someone_else_is_not(route, ddb, case):
    ddb.put("cases", {"case_id": CASE, "pack_id": "ap", **case})
    status, body = _rate(route, "positive")
    assert status == 409
    assert (
        body["error"]
        == "You took part in a run on this case, so someone else must rate it"
    )
    assert not ddb.data["events"]
    # Another person, on the same case, rates.
    assert _rate(route, "positive", sub="sub-2")[0] == 200


def test_an_agent_entry_naming_the_rater_does_not_make_a_participant(route, ddb):
    # `human_` is the approval routes' own; the model's entries are `agent_` or plain.
    log = [{"action": "agent_human_approved", "actor": "sub-1"}, {"action": "update"}]
    ddb.put("cases", {"case_id": CASE, "pack_id": "ap", "action_log": log})
    assert _rate(route, "positive")[0] == 200


def test_eligible_ratings_drop_participants_and_raters_without_a_role():
    import rating_events

    role = {"author": False, "approver": False, "case_worker": True}
    case = {
        "run_initiators": {"starter"},
        "action_log": [{"action": "human_approved", "actor": "approver"}],
        "ratings": {
            "starter": {"rating": "positive", "roles": role},
            "approver": {"rating": "positive", "roles": role},
            "reader": {"rating": "positive", "roles": {}},
            "worker": {"rating": "positive", "roles": role},
            # From before rating history: only `author` is known.
            "old-author": {"rating": "negative", "author": True},
            "old-reader": {"rating": "negative"},
        },
    }
    assert set(rating_events.eligible_ratings(case)) == {"worker", "old-author"}


# ── the trace keeps every initiator ──


def test_the_trace_append_adds_the_initiator_to_the_set():
    # Loaded without binding `utils`, which scripts/utils.py also claims in a shared worker.
    from test_business_operations_agent_live_run import case_persistence

    assert ", run_initiators :initiator" in case_persistence.trace_append_expression(
        False, True
    )
    assert "run_initiators" not in case_persistence.trace_append_expression(False)
    source = (UC / "agent" / "utils" / "case_persistence.py").read_text()
    assert 'initiated = {":initiator": {initiator}} if initiator else {}' in source


def test_the_model_cannot_write_run_initiators():
    from pack_compose import RESERVED_ATTRIBUTE_NAMES

    assert "run_initiators" in RESERVED_ATTRIBUTE_NAMES
    text = (UC / "case_management" / "handler.py").read_text()
    writable = re.search(r"WRITABLE = frozenset\(\{(.*?)\}\)", text, re.DOTALL)[1]
    assert "run_initiators" not in writable


def test_a_set_renders_as_a_sorted_list():
    import api_http

    assert json.loads(api_http.respond(200, {"s": {"b", "a"}}, {})["body"]) == {
        "s": ["a", "b"]
    }


# ── ops.py ratings-migrate ──


def _ops():
    if str(UC) not in sys.path:
        sys.path.insert(0, str(UC))
    spec = importlib.util.spec_from_file_location("bo_ops_ratings", UC / "ops.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_migrate_converts_each_old_entry_once(ddb, route, capsys):
    old = {
        "sub-1": {
            "rating": "negative",
            "name": "a",
            "at": "2026-11-01T00:00:00",
            "comment": "c",
            "author": True,
        },
        "sub-2": {"rating": "positive", "name": "b", "at": "2026-11-02T00:00:00"},
    }
    ddb.put("cases", {"case_id": CASE, "pack_id": "ap", "ratings": copy.deepcopy(old)})
    ops = _ops()
    cases = ddb.Table("cases")
    assert ops.ratings_migrate_with(cases, ddb.meta.client, "events") == 0
    assert "OK: 2 rating(s)" in capsys.readouterr().out
    events = _events(ddb)
    assert [e["migrated"] for e in events] == [True, True]
    assert events[0]["roles"] == {
        "author": True,
        "approver": False,
        "case_worker": False,
    }
    assert (
        events[0]["rationale"] == "c"
        and events[0]["created_at"] == "2026-11-01T00:00:00"
    )
    view = ddb.item("cases", case_id=CASE)["ratings"]
    assert {view[s]["rating_id"] for s in view} == {e["rating_id"] for e in events}
    # Idempotent: a second run converts nothing and writes nothing.
    writes = len(ddb.transactions)
    assert ops.ratings_migrate_with(cases, ddb.meta.client, "events") == 0
    assert "OK: 0 rating(s)" in capsys.readouterr().out
    assert len(ddb.transactions) == writes and len(_events(ddb)) == 2
    # A rating after the migration overrides the migrated event like any other.
    assert _rate(route, "positive")[0] == 200
    assert (
        ddb.item("events", case_id=CASE, rating_id=events[0]["rating_id"])["valid"]
        is False
    )


def test_migrate_leaves_an_entry_that_changed_meanwhile(ddb, capsys):
    entry = {"rating": "positive", "name": "b", "at": "2026-11-02T00:00:00"}
    ddb.put("cases", {"case_id": CASE, "pack_id": "ap", "ratings": {"sub-2": entry}})
    ops = _ops()
    cases = ddb.Table("cases")
    stale = copy.deepcopy(ddb.item("cases", case_id=CASE))
    ddb.item("cases", case_id=CASE)["ratings"]["sub-2"]["at"] = "2026-11-03T00:00:00"
    cases.scan = lambda **kw: {"Items": [stale]}
    assert ops.ratings_migrate_with(cases, ddb.meta.client, "events") == 0
    assert "left to the rating route" in capsys.readouterr().out
    assert not ddb.data["events"]


def test_ratings_migrate_is_an_ops_verb():
    assert "ratings-migrate" in _ops().VERBS
