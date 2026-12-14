# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""business-operations REST API: who gets in, the reply route's approval gate, the case list.

The handlers run in-process against fake DynamoDB and SQS clients; the stack is
synthesized in-process from the contract fixtures.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path
from unittest import mock

import bo_sap_helper
import boto3
import pytest
from botocore.exceptions import ClientError

REPO = Path(__file__).resolve().parents[3]
UC = REPO / "use-cases" / "business-operations"
LAYER = UC / "api" / "layer" / "python"
FIXTURES = REPO / "use-cases" / "business-operations" / "fixtures" / "contract"
sys.path.insert(0, str(LAYER))

CONSOLE = "console-client"
USERS, ADMINS = "business-operations-users", "business-operations-admins"
CASE = "ap-" + "a" * 26
SAP_SYSTEM = {
    "system_role": "sandbox",
    "base_url": "https://sap.example.com/sap/opu/odata/sap/",
    "secret_name": "business-operations/sap/s4",
}


def _event(method="GET", resource="/cases", groups=(USERS,), aud=CONSOLE, **extra):
    claims = {"aud": aud, "sub": "sub-1", "email": "op@example.com"}
    claims["cognito:groups"] = "[" + " ".join(groups) + "]"
    return {
        "httpMethod": method,
        "resource": resource,
        "path": resource,
        "headers": {},
        "requestContext": {"authorizer": {"claims": claims}, "requestId": "r1"},
        **extra,
    }


# ── entitlement.admit and the pack gates ──


@pytest.fixture
def gate_env(monkeypatch):
    monkeypatch.setenv("API_ALLOWED_CLIENTS", CONSOLE)
    monkeypatch.setenv("USERS_GROUP", USERS)
    monkeypatch.setenv("ADMINS_GROUP", ADMINS)
    import entitlement

    return entitlement


def test_admit_refuses_another_client_on_the_shared_pool(gate_env):
    assert (
        gate_env.admit(_event(aud="platform-web-client")) == gate_env.FORBIDDEN_CLIENT
    )
    # No client claim at all is a refusal too, not a pass.
    event = _event()
    del event["requestContext"]["authorizer"]["claims"]["aud"]
    assert gate_env.admit(event) == gate_env.FORBIDDEN_CLIENT


def test_admit_needs_the_base_group(gate_env):
    assert gate_env.admit(_event(groups=())) == gate_env.NOT_A_USER
    assert gate_env.admit(_event(groups=("other-tenant-users",))) == gate_env.NOT_A_USER
    assert gate_env.admit(_event()) is None


def test_admit_refuses_everyone_when_the_group_is_unset(gate_env, monkeypatch):
    monkeypatch.delenv("USERS_GROUP")
    assert gate_env.admit(_event()) == gate_env.NOT_A_USER


@pytest.mark.parametrize(
    "method,resource,needs_admin",
    [
        ("PUT", "/deployment/trigger-mode", True),
        ("GET", "/deployment/trigger-mode", False),
        ("PUT", "/packs/{pack_id}/trigger-mode", True),
        ("GET", "/packs/{pack_id}/trigger-mode", False),
        ("GET", "/cases", False),
        ("POST", "/cases/{case_id}/reply", False),
        ("PUT", "/config", False),
    ],
)
def test_admit_gates_admin_routes(gate_env, method, resource, needs_admin):
    user = gate_env.admit(_event(method, resource))
    admin = gate_env.admit(_event(method, resource, groups=(USERS, ADMINS)))
    assert admin is None
    assert user == (gate_env.NOT_AN_ADMIN if needs_admin else None)


def test_every_pack_gate_is_declare_to_allow(gate_env):
    caller = gate_env.CallerEntitlement(
        frozenset({USERS}),
        {"open": {}, "ap": {"groups": ["business-operations-ap"]}},
    )
    assert caller.may_see("open") and caller.may_approve("open")
    assert not caller.may_see("ap")
    # A pack the registry does not know is refused, whatever else is declared.
    assert not caller.may_see("unpublished")
    assert caller.visible_packs == {"open"}
    # Each write gate keys on its own entry, with no deployment-wide switch.
    only_approve = gate_env.CallerEntitlement(
        frozenset({USERS}), {"ap": {"approve_groups": ["business-operations-ap-mgr"]}}
    )
    assert only_approve.may_see("ap") and not only_approve.may_approve("ap")


# ── handlers against fake AWS ──


class _Conditional(Exception):
    pass


class _Canceled(Exception):
    def __init__(self, reasons):
        super().__init__("TransactionCanceledException")
        self.response = {"CancellationReasons": reasons}


class FakeTable:
    def __init__(self, items=None, pages=None):
        self.items = dict(items or {})
        self.pages = list(pages or [])
        self.queries: list[dict] = []
        self.updates: list[dict] = []
        self.transactions: list[list[dict]] = []
        self.refuse_updates = False
        self.cancel_transactions: list[dict] | None = None
        table = self

        class Client:
            exceptions = type(
                "E",
                (),
                {
                    "ConditionalCheckFailedException": _Conditional,
                    "TransactionCanceledException": _Canceled,
                },
            )

            def transact_write_items(self, TransactItems):
                table.transactions.append(TransactItems)
                if table.cancel_transactions is not None:
                    raise _Canceled(table.cancel_transactions)

        self.meta = type("M", (), {"client": Client()})

    def get_item(self, Key, **_):
        item = self.items.get(next(iter(Key.values())))
        return {"Item": dict(item)} if item else {}

    def query(self, **kw):
        self.queries.append(kw)
        return self.pages.pop(0) if self.pages else {"Items": []}

    def scan(self, **kw):
        raise AssertionError("no route scans the cases table")

    def update_item(self, **kw):
        self.updates.append(kw)
        if self.refuse_updates:
            raise ClientError(
                {"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem"
            )
        return {"Attributes": {**self.items.get(next(iter(kw["Key"].values())), {})}}

    def put_item(self, **kw):
        self.items[kw["Item"]["case_id"]] = kw["Item"]


class FakeSqs:
    def __init__(self):
        self.sent: list[dict] = []

    def send_message(self, **kw):
        self.sent.append(kw)


def _load(name: str, monkeypatch, tables: dict, sqs: FakeSqs, env: dict):
    monkeypatch.setenv("API_ALLOWED_CLIENTS", CONSOLE)
    monkeypatch.setenv("USERS_GROUP", USERS)
    monkeypatch.setenv("ADMINS_GROUP", ADMINS)
    monkeypatch.setenv("AGENT_QUEUE_URL", "https://sqs.example/q.fifo")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    resource = type(
        "R",
        (),
        {
            "Table": lambda self, n: tables[n],
            "batch_get_item": lambda self, RequestItems: {"Responses": {}},
            "meta": next(iter(tables.values())).meta,
        },
    )()
    monkeypatch.setattr(boto3, "resource", lambda *a, **k: resource)
    monkeypatch.setattr(boto3, "client", lambda *a, **k: sqs)
    spec = importlib.util.spec_from_file_location(
        f"bo_api_{name}", UC / "api" / name / "index.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _proposal_trace(ts: str, field: str) -> dict:
    return {
        "trace_id": ts,
        "timestamp": ts,
        "segments": [
            {
                "evidence": {
                    "kind": "notification",
                    "proposed_write": {"fields": [{"name": field, "proposed": "1"}]},
                }
            }
        ],
    }


# A pack that declares only approve_groups, and no `groups`: may_approve must still
# be checked for it.
_APPROVERS_ONLY = {"ap": {"approve_groups": ["business-operations-ap-approvers"]}}


def _cases(monkeypatch, entitlement_map, items=None, pages=None):
    table = FakeTable(items, pages)
    sqs = FakeSqs()
    mod = _load(
        "cases",
        monkeypatch,
        {"cases": table},
        sqs,
        {"TABLE_NAME": "cases", "ENTITLEMENT_MAP": json.dumps(entitlement_map)},
    )
    return mod, table, sqs


def _reply(mod, decision="approved", groups=(USERS,)):
    event = _event(
        "POST",
        "/cases/{case_id}/reply",
        groups=groups,
        pathParameters={"case_id": CASE},
        body=json.dumps({"message": "ok", "decision": decision}),
    )
    event["path"] = f"/cases/{CASE}/reply"
    return mod.handler(event, None)


def test_one_approval_gate_serves_the_reply_route(monkeypatch, gate_env):
    mod, _table, _sqs = _cases(monkeypatch, _APPROVERS_ONLY)
    clerk = gate_env.CallerEntitlement(
        frozenset({USERS}), {"ap": {"approve_groups": ["business-operations-ap-mgr"]}}
    )
    # Every reply resumes a run the run checks let write under the limit, so a reader
    # records none of them.
    for decision in ("approved", "denied", "replied", "chose"):
        assert mod.authorize(clerk, "ap", decision) == mod.NOT_AN_APPROVER
    assert mod.authorize(clerk, "other", "replied") == mod.NOT_ENTITLED
    source = (UC / "api/cases/index.py").read_text()
    assert "authorize(" in source and source.count("may_approve(") == 1


def test_a_reply_checks_the_approver_when_no_pack_declares_groups(monkeypatch):
    mod, table, sqs = _cases(
        monkeypatch,
        _APPROVERS_ONLY,
        items={CASE: {"case_id": CASE, "pack_id": "ap", "agent_traces": []}},
    )
    assert _reply(mod, "replied")["statusCode"] == 403
    assert not sqs.sent and not table.updates
    response = _reply(
        mod, "replied", groups=(USERS, "business-operations-ap-approvers")
    )
    assert response["statusCode"] == 200, response["body"]
    entry = table.updates[0]["ExpressionAttributeValues"][":entry"][0]
    assert entry["actor"] == "sub-1" and entry["source"] == "console"
    assert len(sqs.sent) == 1


@pytest.mark.parametrize("decision", ["approved", "denied"])
def test_an_app_approval_or_denial_answers_410_and_records_nothing(
    monkeypatch, decision
):
    # A write is decided on its proposal (`api/proposals/`), never on the case's log, so
    # no approval recorded here can lift the run checks' gate.
    traces = [_proposal_trace("t1", "Old"), _proposal_trace("t2", "Amount")]
    mod, table, sqs = _cases(
        monkeypatch,
        {"ap": {}},
        items={CASE: {"case_id": CASE, "pack_id": "ap", "agent_traces": traces}},
    )
    response = _reply(mod, decision)
    assert response["statusCode"] == 410
    assert "/proposals/{proposal_id}/approve" in json.loads(response["body"])["error"]
    assert not table.updates and not sqs.sent


def test_a_decision_on_a_case_that_never_ran_requires_it_still_never_ran(monkeypatch):
    mod, table, _sqs = _cases(
        monkeypatch, {"ap": {}}, items={CASE: {"case_id": CASE, "pack_id": "ap"}}
    )
    assert _reply(mod, "replied")["statusCode"] == 200
    condition = table.updates[0]["ConditionExpression"]
    assert "attribute_not_exists(cost_summary.invocation_count)" in condition


def test_a_decision_on_a_settled_or_changed_case_is_refused_and_not_queued(
    monkeypatch,
):
    mod, table, sqs = _cases(
        monkeypatch, {"ap": {}}, items={CASE: {"case_id": CASE, "pack_id": "ap"}}
    )
    table.refuse_updates = True
    assert _reply(mod, "replied")["statusCode"] == 409
    assert not sqs.sent


def test_a_rating_records_the_rater(monkeypatch):
    mod, table, _sqs = _cases(
        monkeypatch, {"ap": {}}, items={CASE: {"case_id": CASE, "pack_id": "ap"}}
    )
    event = _event(
        "PUT",
        "/cases/{case_id}/rating",
        pathParameters={"case_id": CASE},
        body=json.dumps({"rating": "positive"}),
    )
    event["path"] = f"/cases/{CASE}/rating"
    # A body naming another rater is not believed: the rater is the token's.
    event["body"] = json.dumps({"rating": "positive", "sub": "sub-2", "name": "x"})
    response = mod.handler(event, None)
    assert response["statusCode"] == 200
    # One transaction: the event, then the case's view, which a first rating creates.
    (put, view) = table.transactions[0]
    assert put["Put"]["Item"]["source"] == {
        "type": "HUMAN",
        "id": "sub-1",
        "name": "op@example.com",
    }
    assert view["Update"]["UpdateExpression"] == "SET #r = :map"
    entry = view["Update"]["ExpressionAttributeValues"][":map"]["sub-1"]
    assert entry["rating"] == "positive" and entry["name"] == "op@example.com"
    assert entry["rating_id"] == put["Put"]["Item"]["rating_id"]
    assert json.loads(response["body"])["rater"]["sub"] == "sub-1"


@pytest.mark.parametrize(
    "groups,pack,comment,author",
    [
        # The floor and the pack's own author_groups: what writing a SOP takes.
        ((USERS, "authors", "ap-author"), {"author_groups": ["ap-author"]}, "x", True),
        ((USERS, "ap-author"), {"author_groups": ["ap-author"]}, "x", False),
        ((USERS, "authors"), {"author_groups": ["ap-author"]}, "x", False),
        # No comment, no lesson to mark.
        (
            (USERS, "authors", "ap-author"),
            {"author_groups": ["ap-author"]},
            None,
            False,
        ),
    ],
)
def test_a_rating_marks_a_pack_author_so_only_their_comment_becomes_a_lesson(
    monkeypatch, groups, pack, comment, author
):
    mod, table, _sqs = _cases(
        monkeypatch, {"ap": pack}, items={CASE: {"case_id": CASE, "pack_id": "ap"}}
    )
    monkeypatch.setenv("SOP_AUTHOR_GROUPS", "authors")
    body = {"rating": "negative", **({"comment": comment} if comment else {})}
    event = _event(
        "PUT",
        "/cases/{case_id}/rating",
        groups=groups,
        pathParameters={"case_id": CASE},
        body=json.dumps({**body, "author": True}),  # the body is never believed
    )
    event["path"] = f"/cases/{CASE}/rating"
    assert mod.handler(event, None)["statusCode"] == 200
    view = table.transactions[0][-1]["Update"]["ExpressionAttributeValues"][":map"]
    assert view["sub-1"].get("author", False) is author


def test_a_rating_on_a_missing_case_creates_nothing(monkeypatch):
    mod, table, _sqs = _cases(
        monkeypatch, {"ap": {}}, items={CASE: {"case_id": CASE, "pack_id": "ap"}}
    )

    # Deleted between the read and the write: the case's condition fails with no item.
    table.cancel_transactions = [
        {"Code": "None"},
        {"Code": "ConditionalCheckFailed"},
    ]
    event = _event(
        "PUT",
        "/cases/{case_id}/rating",
        pathParameters={"case_id": CASE},
        body=json.dumps({"rating": "negative"}),
    )
    event["path"] = f"/cases/{CASE}/rating"
    assert mod.handler(event, None)["statusCode"] == 404
    view = table.transactions[0][-1]["Update"]
    assert view["ConditionExpression"].startswith("attribute_exists(case_id)")


def test_every_handler_goes_through_the_shared_route():
    # `api_http.route` admits first and answers every failure with CORS; its own
    # behaviour is tested in test_business_operations_api_http.py.
    for handler in (UC / "api").glob("*/index.py"):
        text = handler.read_text()
        if handler.parent.name == "people":
            # Not an HTTP handler: the people Gateway's target, which answers each
            # tool only by calling one of the routed handlers below.
            assert "def handler(event, context):" in text
            assert "_route(tool.handler).handler(" in text
            continue
        assert re.search(r"^@route(\(.*\))?\ndef handler\(", text, re.MULTILINE), (
            handler
        )


# ── the stack ──


def _stack(fixture: str, settings: dict | None = None) -> dict:
    return bo_sap_helper.template(settings, fixture)


def _of(template: dict, kind: str) -> list[dict]:
    return [r for r in template["Resources"].values() if r["Type"] == kind]


def test_no_api_claims_the_account_cloudwatch_role_unless_told_to():
    assert not _of(_stack("business-operations.yaml"), "AWS::ApiGateway::Account")
    claimed = _stack(
        "business-operations.yaml", {"api": {"set_account_cloudwatch_role": True}}
    )
    assert len(_of(claimed, "AWS::ApiGateway::Account")) == 1


def test_waf_follows_production_and_fronts_every_api():
    assert not _of(_stack("business-operations.yaml"), "AWS::WAFv2::WebACL")
    prod = _stack(
        "business-operations-production.yaml", {"api": {"erp_events_endpoint": True}}
    )
    assert len(_of(prod, "AWS::WAFv2::WebACL")) == 1
    # The app's API and /erp-events.
    assert len(_of(prod, "AWS::WAFv2::WebACLAssociation")) == 2


def test_app_client_lists_only_the_brokered_idp():
    prod = _stack("business-operations-production.yaml")
    console = next(
        c["Properties"]
        for c in _of(prod, "AWS::Cognito::UserPoolClient")
        if c["Properties"]["ClientName"].endswith("-console")
    )
    assert console["SupportedIdentityProviders"] != ["COGNITO"]
    assert console["ExplicitAuthFlows"] == ["ALLOW_REFRESH_TOKEN_AUTH"]


def test_every_app_route_has_the_cognito_authorizer_and_ingest_has_none():
    t = _stack("business-operations.yaml", {"api": {"erp_events_endpoint": True}})
    methods = [m["Properties"] for m in _of(t, "AWS::ApiGateway::Method")]
    open_methods = [
        m for m in methods if m["AuthorizationType"] != "COGNITO_USER_POOLS"
    ]
    # Besides /erp-events, only the CORS preflights, which never reach a Lambda.
    assert [m["HttpMethod"] for m in open_methods if m["HttpMethod"] != "OPTIONS"] == [
        "POST"
    ]
    preflights = [m for m in open_methods if m["HttpMethod"] == "OPTIONS"]
    assert preflights and all(m["Integration"]["Type"] == "MOCK" for m in preflights)
    # One per authorized resource, so a browser can preflight every path.
    authed = {json.dumps(m["ResourceId"]) for m in methods if m not in open_methods}
    assert authed <= {json.dumps(m["ResourceId"]) for m in preflights}


def _paths(template: dict) -> set[str]:
    return {
        r["Properties"]["PathPart"] for r in _of(template, "AWS::ApiGateway::Resource")
    }


def test_the_app_api_mounts_no_ticket_routes():
    t = _stack("business-operations.yaml", {})
    assert len(_of(t, "AWS::ApiGateway::RestApi")) == 1
    assert "tickets" not in _paths(t)
    assert not [o for o in t.get("Outputs", {}) if "Ticket" in o]
    assert "TICKETS_TABLE" not in json.dumps(t)


def test_add_user_grants_the_base_group_and_only_known_extras():
    sys.path.insert(0, str(UC))
    from ops import groups_for

    assert groups_for([]) == [USERS]
    # An admin is in no pack's groups otherwise, and /cases is a 403 for them.
    from business_operations import packs

    assert groups_for(["--admin", "--author", "--admin"]) == [
        USERS,
        ADMINS,
        *packs.checkout_groups(),
        "business-operations-authors",
    ]
    assert groups_for(["--limit-owner"]) == [USERS, "business-operations-limit-owners"]
    assert groups_for(["--case-worker"]) == [USERS, "business-operations-case-workers"]
    assert groups_for(["--root"]) is None
    # A pack's own groups, and only this use case's: the pool is shared.
    assert groups_for(["--groups", "business-operations-ap-manager, "]) == [
        USERS,
        "business-operations-ap-manager",
    ]
    for bad in (["--groups"], ["--groups", "admins"], ["--groups", ""]):
        assert groups_for(bad) is None, bad


def test_add_user_create_makes_the_user_it_cannot_find(monkeypatch):
    sys.path.insert(0, str(UC))
    import ops

    idp, ssm = mock.MagicMock(), mock.MagicMock()
    ssm.get_parameter.side_effect = lambda Name: {
        "Parameter": {"Value": "cognito" if Name.endswith("/mode") else "pool-1"}
    }
    idp.list_users.return_value = {"Users": []}
    idp.admin_create_user.return_value = {"User": {"Username": "u-1"}}
    monkeypatch.setattr(
        "boto3.client", lambda name, **_: {"ssm": ssm, "cognito-idp": idp}[name]
    )
    assert ops.add_user(["a@example.com"]) == 1  # no --create: never made up
    idp.admin_create_user.assert_not_called()
    assert ops.add_user(["a@example.com", "--create", "--admin"]) == 0
    assert idp.admin_create_user.call_args.kwargs["Username"] == "a@example.com"
    added = [c.kwargs["GroupName"] for c in idp.admin_add_user_to_group.call_args_list]
    from business_operations import packs

    assert added == [USERS, ADMINS, *packs.checkout_groups()]


def _mounted_routes(template: dict) -> set[tuple[str, str]]:
    resources = {
        k: r["Properties"]
        for k, r in template["Resources"].items()
        if r["Type"] == "AWS::ApiGateway::Resource"
    }

    def path(ref: dict) -> str:
        if "Ref" not in ref:  # Fn::GetAtt RootResourceId
            return ""
        props = resources[ref["Ref"]]
        return f"{path(props['ParentId'])}/{props['PathPart']}"

    return {
        (m["HttpMethod"].lower(), path(m["ResourceId"]) or "/")
        for m in (r["Properties"] for r in _of(template, "AWS::ApiGateway::Method"))
        if m["HttpMethod"] != "OPTIONS"
    }


def test_openapi_documents_exactly_the_mounted_routes():
    import yaml

    spec = yaml.safe_load((UC / "openapi.yaml").read_text())
    documented = {
        (method, p)
        for p, ops in spec["paths"].items()
        for method in ops
        if method in {"get", "put", "post", "patch", "delete"}
    }
    # Every optional route on, so each documented one is mounted somewhere.
    mounted = _mounted_routes(
        _stack(
            "business-operations.yaml",
            {
                "api": {"erp_events_endpoint": True},
                "test_data": {"enabled": True},
                "sap": {"systems": {"s4": SAP_SYSTEM}},
            },
        )
    )
    assert documented == mounted


def _openapi():
    import yaml

    return yaml.safe_load((UC / "openapi.yaml").read_text())


def test_every_request_side_array_in_the_contract_is_capped():
    """The premise of the contract's CKV_OPENAPI_21 suppression in `.ash.yaml`: an
    uncapped array a client can post is the rule's threat; a response array is not."""
    spec = _openapi()
    schemas = spec["components"]["schemas"]
    uncapped = []

    def walk(node, where, seen, defs=schemas):
        if isinstance(node, dict):
            ref = node.get("$ref", "")
            if ref:
                file, _, pointer = ref.partition("#")
                if (
                    file
                ):  # a schema file of its own, such as types/pack-spec.schema.json
                    doc = json.loads((UC / file).read_text())
                    walk(doc, f"{where}/{file}", seen, doc.get("definitions", {}))
                    return
                name = pointer.rsplit("/", 1)[-1]
                if name not in seen:
                    walk(defs[name], f"{where}/{name}", seen | {name}, defs)
                return
            if node.get("type") == "array" and "maxItems" not in node:
                uncapped.append(where)
            for key, value in node.items():
                walk(value, f"{where}/{key}", seen, defs)
        elif isinstance(node, list):
            for value in node:
                walk(value, where, seen, defs)

    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            if isinstance(op, dict):
                for part in ("requestBody", "parameters"):
                    walk(op.get(part), f"{method} {path} {part}", frozenset())
    assert uncapped == []


def test_only_the_push_route_opts_out_of_the_authorizer():
    """The premise of the contract's CKV_OPENAPI_5 suppression in `.ash.yaml`."""
    public = {
        (method, path)
        for path, ops in _openapi()["paths"].items()
        for method, op in ops.items()
        if isinstance(op, dict) and op.get("security") == []
    }
    assert public == {("post", "/erp-events")}


def test_the_seeder_is_refused_under_production():
    with pytest.raises(ValueError, match="test_data.enabled is refused"):
        _stack("business-operations-production.yaml", {"test_data": {"enabled": True}})


def test_admin_email_is_refused_under_production():
    with pytest.raises(ValueError, match="admin_email is refused"):
        _stack(
            "business-operations-production.yaml", {"admin_email": "admin@example.com"}
        )


@pytest.mark.parametrize(
    "old, new",
    [
        ("push_ingest", "erp_events_endpoint"),
        ("cloudwatch_role", "set_account_cloudwatch_role"),
    ],
)
def test_api_keys_have_no_old_name(old, new):
    from business_operations import config as uc_config

    assert getattr(uc_config.load({"api": {new: True}}).api, new) is True
    with pytest.raises(ValueError, match=old):
        uc_config.load({"api": {old: True}})


# ── a second approver above the pack's dual-approval limit ──


def test_a_dual_limit_below_the_auto_limit_is_refused():
    import pack_tiers

    errors = pack_tiers.constant_errors(
        {"AUTO_WRITE_LIMIT_USD": 1000, "DUAL_APPROVAL_LIMIT_USD": 500}
    )
    assert any("DUAL_APPROVAL_LIMIT_USD" in e for e in errors)
    assert not pack_tiers.constant_errors(
        {"AUTO_WRITE_LIMIT_USD": 1000, "DUAL_APPROVAL_LIMIT_USD": 5000}
    )


def test_a_dual_limit_without_an_auto_limit_is_refused():
    # The run checks gate unapproved writes on the auto limit: without one, a dual limit
    # would read as a control while letting any unapproved write through.
    import pack_tiers

    errors = pack_tiers.constant_errors({"DUAL_APPROVAL_LIMIT_USD": 5000})
    assert any("needs AUTO_WRITE_LIMIT_USD" in e for e in errors)
    assert not pack_tiers.constant_errors({"AUTO_WRITE_LIMIT_USD": 1000})


def test_add_user_warns_when_the_user_reaches_no_pack(monkeypatch, capsys):
    # Seen live: --author --case-worker made a user who could load nothing, silently.
    sys.path.insert(0, str(UC))
    import ops
    from business_operations import packs

    idp, ssm = mock.MagicMock(), mock.MagicMock()
    ssm.get_parameter.side_effect = lambda Name: {
        "Parameter": {"Value": "cognito" if Name.endswith("/mode") else "pool-1"}
    }
    idp.list_users.return_value = {"Users": [{"Username": "u-1"}]}
    idp.admin_list_groups_for_user.return_value = {"Groups": []}
    monkeypatch.setattr(
        "boto3.client", lambda name, **_: {"ssm": ssm, "cognito-idp": idp}[name]
    )
    assert ops.add_user(["a@example.com", "--author", "--case-worker"]) == 0
    assert "WARN: u-1 is in no pack's group" in capsys.readouterr().out
    group = packs.checkout_groups()[0]
    idp.admin_list_groups_for_user.return_value = {"Groups": [{"GroupName": group}]}
    assert ops.add_user(["a@example.com", "--author"]) == 0
    assert "WARN" not in capsys.readouterr().out
