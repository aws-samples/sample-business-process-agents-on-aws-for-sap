# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""business-operations: the kit's proposals and approvals routes, as this stack builds them.

The Proposals table and who may write it, `GET /proposals/{id}` and its approve and deny
routes on the app's API, the approvals function's environment, the runtime's one put,
and `allowed.py`, the writes a proposal may make.
"""

from __future__ import annotations

import importlib.util
import json
import runpy
import sys
from pathlib import Path
from unittest import mock

import bo_sap_helper
import pytest
from app_synth import synth_app
from test_business_operations_api import CONSOLE, UC, USERS, _event

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from sap_kit.agent.approvals import PROPOSAL_ATTRIBUTES

PROPOSALS_OUT = "/use-cases/business-operations/proposals-table"
ALLOWED = runpy.run_path(str(UC / "business_operations_check" / "allowed.py"))[
    "ALLOWED"
]
RUNTIME = "agentcore-workshop-dev-uc-business-operations-runtime"


def _resources(template: dict, kind: str) -> dict[str, dict]:
    return {
        k: r["Properties"]
        for k, r in template["Resources"].items()
        if r["Type"] == kind
    }


@pytest.fixture(scope="module")
def main() -> dict:
    return bo_sap_helper.template(None, "business-operations.yaml")


def _proposals_table(template: dict) -> dict:
    (table,) = [
        p
        for p in _resources(template, "AWS::DynamoDB::Table").values()
        if p["KeySchema"] == [{"AttributeName": "proposal_id", "KeyType": "HASH"}]
        and any(
            i["IndexName"] == "subject-index"
            for i in p.get("GlobalSecondaryIndexes", [])
        )
    ]
    return table


def _function(template: dict, handler_dir: str) -> tuple[str, dict]:
    (found,) = [
        (k, p)
        for k, p in _resources(template, "AWS::Lambda::Function").items()
        if k.startswith(handler_dir)
    ]
    return found


def _deny(policy: dict, sid: str) -> dict:
    (statement,) = [s for s in policy["Statement"] if s.get("Sid") == sid]
    assert statement["Effect"] == "Deny" and statement["Principal"] == {"AWS": "*"}
    return statement


def test_the_proposals_table_is_indexed_by_subject_and_published(main):
    table = _proposals_table(main)
    (index,) = table["GlobalSecondaryIndexes"]
    assert index["KeySchema"] == [
        {"AttributeName": "subject_key", "KeyType": "HASH"},
        {"AttributeName": "created_at", "KeyType": "RANGE"},
    ]
    assert index["Projection"] == {"ProjectionType": "KEYS_ONLY"}
    assert table["PointInTimeRecoverySpecification"] == {
        "PointInTimeRecoveryEnabled": True
    }
    names = [p["Name"] for p in _resources(main, "AWS::SSM::Parameter").values()]
    assert any(PROPOSALS_OUT in json.dumps(n) for n in names)


def test_only_the_agent_puts_and_only_the_approvals_and_the_invoker_decide(main):
    policy = _proposals_table(main)["ResourcePolicy"]["PolicyDocument"]
    put = _deny(policy, "OnlyTheAgentPutsProposals")
    assert put["Action"] == "dynamodb:PutItem"
    agent = json.dumps(put["Condition"]["ArnNotEquals"]["aws:PrincipalArn"])
    assert "-business-operations-runtime-role" in agent
    decide = _deny(policy, "OnlyTheApprovalsAndTheInvokerDecideProposals")
    assert {"dynamodb:UpdateItem", "dynamodb:DeleteItem"} <= set(decide["Action"])
    assert "dynamodb:PutItem" not in decide["Action"]
    roles = {
        r["Fn::GetAtt"][0]
        for r in decide["Condition"]["ArnNotEquals"]["aws:PrincipalArn"]
    }
    assert len(roles) == 2
    assert any("AgentInvoker" in r for r in roles)
    assert any("ProposalsFunction" in r for r in roles)


def _env(template: dict) -> dict:
    _, fn = _function(template, "ProposalsFunction")
    return fn["Environment"]["Variables"]


def test_the_approvals_function_decides_with_the_kits_rules(main):
    env = _env(main)
    assert env["USE_CASE"] == "business-operations"
    assert env["APPROVALS_REQUIRED"] == "1"
    assert env["RUN_HOOKS"] == "run_hooks"
    assert json.loads(env["APPROVALS_ALLOWED"]) == ALLOWED
    assert env["EMERGENCY_STOP_PARAMETER"].endswith(
        "/use-cases/business-operations/autonomy/emergency-stop"
    )
    assert "Ref" in json.dumps(env["INVOKER_FUNCTION_NAME"])
    assert "Ref" in json.dumps(env["PROPOSALS_TABLE"])


def test_self_approval_is_allowed_in_a_workshop_and_refused_in_production(main):
    assert _env(main)["SELF_APPROVAL"] == "true"
    prod = bo_sap_helper.template(None, "business-operations-production.yaml")
    assert _env(prod)["SELF_APPROVAL"] == "false"


def test_the_approvals_function_may_resume_the_invoker_and_decide_proposals(main):
    key, _ = _function(main, "ProposalsFunction")
    actions = [
        a
        for k, p in _resources(main, "AWS::IAM::Policy").items()
        if k.startswith("ProposalsFunction")
        for s in p["PolicyDocument"]["Statement"]
        for a in (s["Action"] if isinstance(s["Action"], list) else [s["Action"]])
    ]
    assert "lambda:InvokeFunction" in actions
    assert {"dynamodb:GetItem", "dynamodb:Query", "dynamodb:UpdateItem"} <= set(actions)
    assert "dynamodb:PutItem" not in actions and "dynamodb:DeleteItem" not in actions
    assert key


def test_the_approvals_function_reads_the_case_and_its_limits_and_writes_neither(main):
    # run_hooks reads the case a proposal names and the pack's dual limit overrides.
    env = _env(main)
    assert "Ref" in json.dumps(env["TABLE_NAME"]) and "Ref" in json.dumps(
        env["CONFIG_TABLE"]
    )
    statements = [
        s
        for k, p in _resources(main, "AWS::IAM::Policy").items()
        if k.startswith("ProposalsFunction")
        for s in p["PolicyDocument"]["Statement"]
    ]

    def actions_on(table_env):
        ref = json.dumps(env[table_env]["Ref"])
        return {
            a
            for s in statements
            if ref in json.dumps(s["Resource"])
            for a in (s["Action"] if isinstance(s["Action"], list) else [s["Action"]])
        }

    assert actions_on("TABLE_NAME") == {"dynamodb:GetItem"}
    config = actions_on("CONFIG_TABLE")
    assert "dynamodb:GetItem" in config
    assert not config & {
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:DeleteItem",
    }


def test_the_proposal_routes_are_on_the_app_api_behind_its_authorizer(main):
    resources = _resources(main, "AWS::ApiGateway::Resource")
    parts = {k: p["PathPart"] for k, p in resources.items()}
    (top,) = [k for k, p in resources.items() if p["PathPart"] == "proposals"]
    one = [
        k
        for k, p in resources.items()
        if p["PathPart"] == "{proposal_id}" and p["ParentId"] == {"Ref": top}
    ]
    assert len(one) == 1
    methods = [
        (m["HttpMethod"], parts.get(m["ResourceId"].get("Ref")))
        for m in _resources(main, "AWS::ApiGateway::Method").values()
        if m["HttpMethod"] != "OPTIONS"
        and (
            m["ResourceId"].get("Ref") == one[0]
            or resources.get(m["ResourceId"].get("Ref"), {}).get("ParentId")
            == {"Ref": one[0]}
        )
    ]
    assert sorted(methods) == [
        ("GET", "{proposal_id}"),
        ("POST", "approve"),
        ("POST", "deny"),
    ]
    for m in _resources(main, "AWS::ApiGateway::Method").values():
        if m["ResourceId"].get("Ref") == one[0] and m["HttpMethod"] == "GET":
            assert m["AuthorizationType"] == "COGNITO_USER_POOLS"
            assert "AuthorizerId" in m


def test_the_runtime_puts_only_a_new_proposals_attributes():
    result, out = synth_app(
        REPO
        / "use-cases/business-operations/fixtures/contract/business-operations.yaml"
    )
    assert result.returncode == 0, result.stderr[-2000:]
    template = json.loads((out / f"{RUNTIME}.template.json").read_text())
    puts = [
        s
        for k, p in _resources(template, "AWS::IAM::Policy").items()
        if k.startswith("RuntimeRole")
        for s in p["PolicyDocument"]["Statement"]
        if s["Action"] == "dynamodb:PutItem"
    ]
    (put,) = puts
    assert put["Condition"]["ForAllValues:StringEquals"]["dynamodb:Attributes"] == (
        list(PROPOSAL_ATTRIBUTES)
    )
    assert put["Condition"]["ForAllValues:StringLike"]["dynamodb:LeadingKeys"] == [
        "proposal-*"
    ]
    (runtime,) = _resources(template, "AWS::BedrockAgentCore::Runtime").values()
    env = runtime["EnvironmentVariables"]
    assert json.loads(env["APPROVALS_ALLOWED"]) == ALLOWED
    assert "PROPOSALS_TABLE" in env


# ── allowed.py ──


def test_every_function_import_a_shipped_pack_makes_is_allowed():
    for pack in (UC / "packs").glob("*/pack.json"):
        spec = json.loads(pack.read_text())
        for service in (spec.get("sap_service") or {}).get("services") or []:
            for name, fi in (service.get("function_imports") or {}).items():
                rule = ALLOWED[service["service"]][name]
                assert rule["ops"] == ["function_import"] and rule["key"] == []
                assert sorted(rule["fields"]) == sorted(p["name"] for p in fi["params"])


def test_no_generic_entity_write_is_allowed():
    ops = {
        op
        for entities in ALLOWED.values()
        for r in entities.values()
        for op in r["ops"]
    }
    assert ops == {"function_import"}


# ── api/proposals/index.py ──


@pytest.fixture
def handler(monkeypatch):
    for k, v in {
        "API_ALLOWED_CLIENTS": CONSOLE,
        "USERS_GROUP": USERS,
        "USE_CASE": "business-operations",
        "PROPOSALS_TABLE": "proposals",
        "INVOKER_FUNCTION_NAME": "invoker",
    }.items():
        monkeypatch.setenv(k, v)
    with mock.patch("boto3.client"), mock.patch("boto3.resource"):
        spec = importlib.util.spec_from_file_location(
            "bo_api_proposals", UC / "api" / "proposals" / "index.py"
        )
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    import registry

    monkeypatch.setattr(registry, "refresh_for_request", lambda: None)
    mod.calls = []

    def answer(*args):
        mod.calls.append(args)
        return 409, {"error": "you started this run; someone else approves it"}

    monkeypatch.setattr(mod.approvals_api, "answer", answer)
    return mod


def _approve(handler, groups=(USERS,), body='{"option_id": "apply", "digest": "d"}'):
    event = _event(
        "POST",
        "/proposals/{proposal_id}/approve",
        groups=groups,
        body=body,
        pathParameters={"proposal_id": "proposal-1"},
    )
    response = handler.handler(event, None)
    return response["statusCode"], json.loads(response["body"])


def test_a_caller_outside_the_users_group_reaches_no_proposal(handler):
    status, _ = _approve(handler, groups=("someone-else",))
    assert status == 403 and handler.calls == []


def test_the_kits_answer_is_sent_with_its_status(handler):
    status, body = _approve(handler)
    assert status == 409 and "someone else approves" in body["error"]
    ((resource, method, proposal_id, body_in, token, bearer),) = handler.calls
    assert bearer is None  # FORWARD_USER_TOKEN unset
    assert (resource, method, proposal_id) == (
        "/proposals/{proposal_id}/approve",
        "POST",
        "proposal-1",
    )
    assert body_in == {"option_id": "apply", "digest": "d"}
    assert token["sub"] == "sub-1"


@pytest.mark.parametrize("method", ["GET", "POST", "DELETE"])
def test_the_kits_stop_is_never_served_here(handler, method):
    """The stop stays the admins' (`/deployment/stop`), with its sweep and alert: the
    kit's own `/stop` would let any user pull or clear it."""
    response = handler.handler(
        _event(method, "/stop", body='{"reason": "r"}' if method != "GET" else None),
        None,
    )
    assert response["statusCode"] == 404 and handler.calls == []


def test_the_app_api_has_no_kit_stop_route(main):
    resources = _resources(main, "AWS::ApiGateway::Resource")
    # `/deployment/stop` and a run's own stop; never `/stop` on the root, the kit's.
    stops = [r for r in resources.values() if r["PathPart"] == "stop"]
    assert stops and all("Ref" in r["ParentId"] for r in stops)


def test_a_body_that_is_not_json_is_refused_before_the_store(handler):
    status, _ = _approve(handler, body="{")
    assert status == 400 and handler.calls == []


@pytest.mark.parametrize(
    "name", ["approvals_api.py", "approval_store.py", "webapp_api.py", "proposal.py"]
)
def test_the_approvals_modules_are_the_kits(name):
    link = UC / "api" / "layer" / "python" / name
    kit = REPO / "sap_kit" / ("runs/" if name != "proposal.py" else "") / name
    assert link.is_symlink() and link.resolve() == kit.resolve()
