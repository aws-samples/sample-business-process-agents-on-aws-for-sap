# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""business-operations: the agent runtime, its tool filter, and the invoker's run grant."""

from __future__ import annotations

import ast
import importlib.util
import json
import sys
from pathlib import Path

import pytest

from infra_utils.use_case_context import UseCaseContext

REPO = Path(__file__).resolve().parents[3]
UC = REPO / "use-cases" / "business-operations"
sys.path.insert(0, str(UC))
sys.path.insert(0, str(REPO))

from business_operations import config as uc_config
from business_operations import names
from business_operations import runtime as uc_runtime
from sap_layer import names as sap_names

from sap_kit import names as kit_names


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


topology = _load("bo_mcp_topology", UC / "agent/utils/mcp_topology.py")
CASE = names.tool_name(names.CASE_TARGET, "get_case_state")
WRITE = names.tool_name(names.CASE_TARGET, "update_case_state")


# ── The tool filter: full, target-prefixed names, own targets only ──


def test_the_prefixes_are_the_use_cases_and_the_sap_layers():
    assert names.CASE_TARGET.startswith(topology.TARGET_PREFIXES)
    assert topology.TARGET_PREFIXES == (f"{names.NAME}-", sap_names.TARGET_PREFIX)


def test_another_tenants_same_named_tool_is_never_held():
    assert topology.permitted(CASE, None)
    assert not topology.permitted("other-use-case___get_case_state", None)
    assert not topology.permitted("other-use-case___get_case_state", ["get_case_state"])
    assert not topology.permitted("get_case_state", None)


def test_a_pack_allowlist_matches_full_names_only():
    assert topology.permitted(CASE, [CASE])
    assert not topology.permitted(WRITE, [CASE])
    # A bare name in a pack's list grants nothing on the shared Gateway.
    assert not topology.permitted(CASE, ["get_case_state"])


def test_an_empty_allowlist_grants_nothing():
    assert not topology.permitted(CASE, [])


# ── Enterprise documents: the knowledge layer's tools, by full name ──

KB = "kb-policies___Retrieve"


def test_a_knowledge_tool_is_held_by_its_full_name_in_every_run():
    held = frozenset({KB})
    for allowed in (None, [], [CASE]):
        assert topology.permitted(KB, allowed, knowledge_tools=held)
        assert topology.permitted(KB, allowed, read_only=True, knowledge_tools=held)
    # Another base, another tenant's: no prefix admits them.
    assert not topology.permitted("kb-contracts___Retrieve", None, knowledge_tools=held)
    assert not topology.permitted(KB, None)


def test_the_filter_reads_the_knowledge_tools_from_the_runtime(monkeypatch):
    def permits(name, allowed):
        (permit,) = topology.build_tool_filters(allowed)["allowed"]
        tool = type("_T", (), {"mcp_tool": type("_S", (), {"name": name})()})()
        return permit(tool)

    monkeypatch.delenv("KNOWLEDGE_TOOLS", raising=False)
    assert not permits(KB, [CASE])
    monkeypatch.setenv("KNOWLEDGE_TOOLS", KB)
    assert permits(KB, [CASE]) and permits(KB, None)
    assert not permits("kb-contracts___Retrieve", None)
    monkeypatch.setenv("KNOWLEDGE_TOOLS", "")
    assert not permits(KB, None)


@pytest.mark.parametrize(
    "stray",
    [
        "sap-s4___odata_create",
        f"{names.CASE_TARGET}___update_case_state",
        "other-use-case___Retrieve",
        "kb-policies___Delete",
        "kb-___Retrieve",
        "Retrieve",
    ],
)
def test_a_knowledge_tools_entry_that_is_no_retrieve_is_dropped(
    stray, monkeypatch, caplog
):
    # Every run holds KNOWLEDGE_TOOLS whatever its pack lists, a rehearsal included, so a
    # stray entry must not hand a run a write or another target's tool.
    monkeypatch.setenv("KNOWLEDGE_TOOLS", f"{KB},{stray}")
    assert topology.knowledge_tools() == frozenset({KB})
    assert stray in caplog.text
    (permit,) = topology.build_tool_filters([CASE], read_only=True)["allowed"]
    tool = type("_T", (), {"mcp_tool": type("_S", (), {"name": stray})()})()
    assert not permit(tool)
    # Even handed one directly, the early allow admits only a Retrieve.
    held = frozenset({stray})
    assert not topology.permitted(stray, [], read_only=True, knowledge_tools=held)


# ── Two SAP systems: the same tool names on two targets ──

S4, ECC = sap_names.sap_target("s4"), sap_names.sap_target("ecc")


def test_the_layer_names_a_systems_target_the_way_the_agent_reads_it():
    assert S4 == f"{topology.SAP_TARGET_PREFIX}s4"


def test_two_systems_route_by_the_packs_sap_system():
    tools = [CASE] + [
        names.tool_name(t, n) for t in (S4, ECC) for n in ("odata_read", "odata_update")
    ]
    # Each pack lists its own system's tools; a pack naming both still gets one.
    loaded = [t for t in tools if topology.permitted(t, tools, sap_system="s4")]
    assert loaded == [CASE, f"{S4}___odata_read", f"{S4}___odata_update"]
    assert topology.bare_names(loaded) == {
        CASE: "get_case_state",
        f"{S4}___odata_read": "odata_read",
        f"{S4}___odata_update": "odata_update",
    }
    # With no sap_system both systems load, and a name both serve keeps its target.
    loaded = [t for t in tools if topology.permitted(t, tools)]
    assert topology.bare_names(loaded) == {CASE: "get_case_state"}
    # A discovery run holds no write, and the reads stay apart.
    loaded = [t for t in tools if topology.permitted(t, None)]
    assert loaded == [CASE, f"{S4}___odata_read", f"{ECC}___odata_read"]
    assert topology.bare_names(loaded) == {CASE: "get_case_state"}


def test_a_bare_name_never_replaces_a_tool_registered_under_it():
    with pytest.raises(ValueError, match="would replace"):
        topology.bare_names(["calculator", "sap-s4___calculator"])


def test_denied_and_read_only_tools():
    sop = f"{names.NAME}-sop-management___put_sop"
    assert not topology.permitted(sop, None)
    assert not topology.permitted(sop, [sop])
    assert topology.permitted(WRITE, [WRITE])
    assert not topology.permitted(WRITE, [WRITE], read_only=True)
    assert topology.permitted(CASE, [CASE], read_only=True)


def test_audit_headers_carry_the_run_id_the_run_checks_look_up():
    headers = topology.audit_headers(
        {"correlation_id": "run-1", "initiator": "sub-1", "trigger": ""}
    )
    assert headers == {"x-audit-correlation-id": "run-1", "x-audit-initiator": "sub-1"}
    assert topology.audit_headers(None) == {}


# ── The platform prompt ──

# Its [[tools: …]] blocks are tested with skill_router, in agent/tests/test_skill_router.py.


def test_the_platform_prompt_names_no_one_packs_entities():
    # Every pack reads the shared prompt; a pack's own names go in its base_prompt.txt.
    prompt = (UC / "packs/_platform_prompt.txt").read_text()
    for name in ("finance_ops", "A_SupplierInvoice", "PaymentBlockingReason"):
        assert name not in prompt, name


# ── Models, guardrail and config ──


def _ctx(allowed=(), model_id=""):
    return UseCaseContext(
        "p", "dev", None, model_id=model_id, allowed_models=tuple(allowed)
    )


def test_tiers_default_and_follow_agents_model_id():
    cfg = uc_config.load({})
    assert uc_runtime.model_ids(_ctx(), cfg) == {
        "sonnet": "us.anthropic.claude-sonnet-5-5",
        "haiku": "us.anthropic.claude-haiku-5-5",
        "opus": "us.anthropic.claude-opus-5-5",
    }
    assert uc_runtime.model_ids(_ctx(model_id="m-1"), cfg)["sonnet"] == "m-1"
    # An allowlist without Haiku or Opus: neither tier is served, so a pack naming one
    # fails synth rather than running, and billing, on the sonnet model.
    assert uc_runtime.model_ids(_ctx(["m-1"], "m-1"), cfg) == {"sonnet": "m-1"}
    # Mapping the tier to an allowed model is the operator's explicit choice.
    explicit = uc_config.load({"runtime": {"haiku_model_id": "m-1"}})
    assert uc_runtime.model_ids(_ctx(["m-1"], "m-1"), explicit)["haiku"] == "m-1"
    allowed = ["m-1", "us.anthropic.claude-opus-5-5"]
    assert uc_runtime.model_ids(_ctx(allowed, "m-1"), cfg)["opus"] == allowed[1]


def test_the_default_models_follow_the_regions_geography():
    # A us. profile is invalid from eu-central-1: the first case would fail at its
    # first model call, after design, doctor and verify all passed.
    cfg = uc_config.load({})
    # apac. serves no current model, and Sydney's are au.: global. outside the US and EU.
    for region, geo in (("eu-central-1", "eu"), ("ap-southeast-2", "global")):
        ctx = UseCaseContext("p", "dev", None, region=region)
        assert {
            m.split(".", 1)[0] for m in uc_runtime.model_ids(ctx, cfg).values()
        } == {geo}
    # A Region the platform's table does not map gets the global profile.
    ctx = UseCaseContext("p", "dev", None, region="ca-central-1")
    assert (
        uc_runtime.model_ids(ctx, cfg)["haiku"] == "global.anthropic.claude-haiku-5-5"
    )


def test_a_tier_outside_the_allowlist_fails_the_synth():
    cfg = uc_config.load({"runtime": {"haiku_model_id": "h-1"}})
    assert uc_runtime.model_ids(_ctx(["m-1", "h-1"], "m-1"), cfg)
    with pytest.raises(ValueError, match="haiku=h-2"):
        uc_runtime.model_ids(
            _ctx(["m-1"], "m-1"), uc_config.load({"runtime": {"haiku_model_id": "h-2"}})
        )
    with pytest.raises(ValueError, match="opus=o-1"):
        uc_runtime.model_ids(
            _ctx(["m-1"], "m-1"), uc_config.load({"runtime": {"opus_model_id": "o-1"}})
        )


def test_the_tier_set_is_one_set():
    """The schema's two tier enums, the runtime's env map and the agent's MODEL_TIERS."""
    schema = json.loads((UC / "packs" / "pack.schema.json").read_text())
    props = schema["properties"]
    enums = [
        props["model_tier"]["enum"],
        props["verifier"]["properties"]["model_tier"]["enum"],
    ]
    assert all(set(e) == set(uc_runtime.TIER_ENV) for e in enums), enums
    # The agent reads each variable the runtime sets (an AST read, not its formatting).
    tree = ast.parse((UC / "agent" / "basic_agent.py").read_text())
    read = {
        node.slice.value if isinstance(node, ast.Subscript) else node.args[0].value
        for node in ast.walk(tree)
        if (
            isinstance(node, ast.Subscript)
            and ast.unparse(node.value) == "os.environ"
            and isinstance(node.slice, ast.Constant)
        )
        or (
            isinstance(node, ast.Call)
            and ast.unparse(node.func) == "os.environ.get"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        )
    }
    assert set(uc_runtime.TIER_ENV.values()) <= read


def test_the_agent_guardrail_keeps_the_production_floor():
    from infra_utils.guardrail_policy import floor_violations

    policy = uc_runtime.guardrail_policy()
    assert floor_violations(policy) == []
    entities = {
        e["Type"]
        for e in policy["SensitiveInformationPolicyConfig"]["PiiEntitiesConfig"]
    }
    # Supplier names and remit-to addresses are the work.
    assert not entities & {"NAME", "ADDRESS"}


def test_max_tokens_has_a_floor():
    assert uc_config.load({}).runtime.max_tokens == 8192
    with pytest.raises(ValueError):
        uc_config.load({"runtime": {"max_tokens": 10}})


def test_knowledge_flags_name_the_unserved_tools():
    # get_precedent serves lessons without Aurora.
    assert uc_runtime.unserved_tools(uc_config.load({})) == [
        "search_sap_api_docs",
        "check_vendor_risk",
        "Retrieve",
    ]
    assert "get_precedent" in uc_runtime.unserved_tools(
        uc_config.load({"knowledge": {"lessons": False}})
    )
    on = uc_config.load(
        {
            "knowledge": {
                "api_docs_search": True,
                "agent_knowledge": {"enabled": True},
                "enterprise_documents": ["policies"],
            }
        }
    )
    assert uc_runtime.unserved_tools(on) == []
    off = uc_config.load({"knowledge": {"sop_search": False}})
    assert uc_runtime.unserved_tools(off)[0] == "search_sap_sops"


def test_new_names_match_the_botocore_models():
    import botocore.session

    session = botocore.session.get_session()
    provider = (
        session.get_service_model("bedrock-agentcore-control")
        .operation_model("CreateOauth2CredentialProvider")
        .input_shape.members["name"]
        .metadata
    )
    api = (
        session.get_service_model("appsync")
        .operation_model("CreateApi")
        .input_shape.members["name"]
        .metadata
    )
    assert (provider["max"], provider["pattern"]) == (
        kit_names.CREDENTIAL_PROVIDER_NAME_MAX,
        kit_names.CREDENTIAL_PROVIDER_NAME.pattern,
    )
    assert (api["max"], api["pattern"]) == (
        names.EVENT_API_NAME_MAX,
        names.EVENT_API_NAME.pattern,
    )
    assert (
        names.run_events_api_name("acme-dev")
        == "acme-dev-business-operations-run-events"
    )
    assert len(names.run_events_api_name("p" * 40)) == names.EVENT_API_NAME_MAX


# ── Two copies of the case-id codec: the agent image and the API layer ──


# ── The invoker's run grant ──


@pytest.fixture
def invoker(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "us-west-2")
    monkeypatch.setenv("RUNTIME_ARN_PARAMETER", "/p/e/runtimes/business-operations/arn")
    monkeypatch.setenv("AGENT_CLIENT_ID", "agent-client")
    monkeypatch.syspath_prepend(str(UC / "api/layer/python"))
    return _load("bo_invoker", UC / "invoker/index.py")


def test_the_grant_names_the_agents_gateway_client(invoker):
    item = invoker._grant_item(
        {"case_id": "", "visible_packs": ["b", "a", "a"]},
        "run-1",
        attended=True,
        now=1000,
        secret_sha256="h",
    )
    assert item == {
        "run_id": "run-1",
        "client_id": "agent-client",
        "secret_sha256": "h",
        "expires_at": 1000 + invoker._GRANT_TTL_SECONDS,
        "packs": ["a", "b"],
    }
    # Outlives the function, so a run never loses its grant mid-flight.
    assert invoker._GRANT_TTL_SECONDS > invoker._FUNCTION_TIMEOUT_SECONDS


def test_the_invokers_timeout_is_the_functions(invoker):
    from business_operations.invoker import TIMEOUT_SECONDS

    assert invoker._FUNCTION_TIMEOUT_SECONDS == TIMEOUT_SECONDS


def test_a_grant_without_the_agent_client_is_refused(invoker, monkeypatch):
    monkeypatch.setattr(invoker, "AGENT_CLIENT_ID", "")
    monkeypatch.setattr(invoker, "RUN_GRANTS_TABLE", "grants")
    with pytest.raises(RuntimeError, match="AGENT_CLIENT_ID"):
        invoker._write_grant({}, "run-1", attended=True)


# ── Synthesized: who may call the runtime, and what it may touch ──


def test_the_runtime_admits_only_the_delegating_client():
    from app_synth import synth_app

    result, out = synth_app(
        REPO
        / "use-cases/business-operations/fixtures/contract/business-operations.yaml"
    )
    assert result.returncode == 0, result.stderr[-2000:]
    template = json.loads(
        (
            out / "agentcore-workshop-dev-uc-business-operations-runtime.template.json"
        ).read_text()
    )
    resources = template["Resources"].values()
    runtime = next(
        r["Properties"]
        for r in resources
        if r["Type"] == "AWS::BedrockAgentCore::Runtime"
    )
    clients = runtime["AuthorizerConfiguration"]["CustomJWTAuthorizer"][
        "AllowedClients"
    ]
    # The delegated-identity header is trusted only because this list is one client.
    assert clients == [
        "{{resolve:ssm:/agentcore-workshop/dev/use-cases/business-operations/delegating-client-id}}"
    ]
    assert runtime["RequestHeaderConfiguration"]["RequestHeaderAllowlist"] == [
        "Authorization",
        uc_runtime.DELEGATED_IDENTITY_HEADER,
        uc_runtime.RUN_GRANT_HEADER,
    ]
    env = runtime["EnvironmentVariables"]
    assert env["RUNTIME_DELEGATING_CLIENTS"] == clients[0]
    assert env["GATEWAY_SCOPES"] == uc_runtime.GATEWAY_SCOPES
    assert env["UNSERVED_TOOLS"] == "search_sap_api_docs,check_vendor_risk,Retrieve"
    assert env["KNOWLEDGE_TOOLS"] == ""
    assert env["UNIFIED_TRACES_DESTINATION_ENABLED"] == "false"
    assert "OTEL_SEMCONV_STABILITY_OPT_IN" not in env  # content on outside production
    events = [r for r in resources if r["Type"] == "AWS::AppSync::Api"]
    assert len(events) == 1
    auth = events[0]["Properties"]["EventConfig"]
    assert [p["AuthType"] for p in auth["DefaultPublishAuthModes"]] == ["AWS_IAM"]
    assert [p["AuthType"] for p in auth["DefaultSubscribeAuthModes"]] == [
        "AMAZON_COGNITO_USER_POOLS"
    ]
    # Cognito proves a sign-in to the app, nothing more: every subscribe is held to the
    # users group and the channel's pack by the direct Lambda handler.
    (namespace,) = [
        r for r in resources if r["Type"] == "AWS::AppSync::ChannelNamespace"
    ]
    on_subscribe = namespace["Properties"]["HandlerConfigs"]["OnSubscribe"]
    assert on_subscribe["Behavior"] == "DIRECT"
    assert on_subscribe["Integration"]["LambdaConfig"] == {
        "InvokeType": "REQUEST_RESPONSE"
    }
    assert "OnPublish" not in namespace["Properties"]["HandlerConfigs"]
    (fn,) = [
        r["Properties"]
        for r in resources
        if r["Type"] == "AWS::Lambda::Function"
        and "USERS_GROUP" in json.dumps(r["Properties"].get("Environment"))
    ]
    assert fn["Environment"]["Variables"]["USERS_GROUP"] == "business-operations-users"
    # The kit's check, with this use case's pack hook, in the function that already stood:
    # the same logical ids, so a deploy updates the function in place and the namespace's
    # handler never changes (the threat model's BO-07).
    assert fn["Handler"] == "run_subscribe.handler"
    assert fn["Environment"]["Variables"]["RUN_HOOKS"] == "run_hooks"
    assert fn["Environment"]["Variables"]["CONSOLE_CLIENT_ID"]
    assert "GROUP_CLAIMS" not in fn["Environment"]["Variables"]
    # The logical ids as they synthesized at e588165, before the swap. A construct moved
    # under another scope would get new ids, and CloudFormation would replace the function
    # and its data source instead of updating the function.
    ids = template["Resources"]
    (fn_id,) = [i for i, r in ids.items() if r.get("Properties") is fn]
    (source_id,) = [
        i for i, r in ids.items() if r["Type"] == "AWS::AppSync::DataSource"
    ]
    (logs_id,) = [
        i
        for i, r in ids.items()
        if r["Type"] == "AWS::Logs::LogGroup" and "RunEventsAuth" in i
    ]
    assert (fn_id, source_id, logs_id) == (
        "RunEventsAuth560A84BC",
        "RunEventsRunEventsAuthSourceE6E97647",
        "RunEventsAuthLogs3E7A059E",
    )


def test_the_invoker_may_publish_on_the_run_namespace_only():
    from app_synth import synth_app

    result, out = synth_app(
        REPO
        / "use-cases/business-operations/fixtures/contract/business-operations.yaml"
    )
    assert result.returncode == 0, result.stderr[-2000:]
    stack = "agentcore-workshop-dev-uc-business-operations"
    main = json.loads((out / f"{stack}.template.json").read_text())["Resources"]
    runtime = json.loads((out / f"{stack}-runtime.template.json").read_text())
    own = "/agentcore-workshop/dev/use-cases/business-operations"
    # The invoker finds the Events API's domain in SSM: its stack deploys after this one.
    (invoker,) = [
        r["Properties"]
        for r in main.values()
        if r["Type"] == "AWS::Lambda::Function"
        and "RUN_EVENTS_DOMAIN_PARAMETER"
        in json.dumps(r["Properties"].get("Environment"))
    ]
    env = invoker["Environment"]["Variables"]
    assert env["RUN_EVENTS_DOMAIN_PARAMETER"] == f"{own}/run-events-http-domain"
    assert "run-events-http-domain" in json.dumps(
        [r for r in main.values() if r["Type"] == "AWS::IAM::Policy"]
    )
    (out_role,) = [
        r["Properties"]
        for r in main.values()
        if r["Type"] == "AWS::SSM::Parameter"
        and r["Properties"]["Name"] == f"{own}/invoker-role-arn"
    ]
    assert out_role["Value"] == {
        "Fn::GetAtt": [invoker["Role"]["Fn::GetAtt"][0], "Arn"]
    }
    # The runtime stack attaches the grant to that role, on the namespace's ARN alone.
    (role_parameter,) = [
        i
        for i, p in runtime["Parameters"].items()
        if p.get("Default") == f"{own}/invoker-role-arn"
    ]
    (policy,) = [
        r["Properties"]
        for r in runtime["Resources"].values()
        if r["Type"] == "AWS::IAM::Policy"
        and role_parameter in json.dumps(r["Properties"]["Roles"])
    ]
    (events_id,) = [
        i for i, r in runtime["Resources"].items() if r["Type"] == "AWS::AppSync::Api"
    ]
    assert policy["PolicyDocument"]["Statement"] == [
        {
            "Action": "appsync:EventPublish",
            "Effect": "Allow",
            "Resource": {
                "Fn::Join": [
                    "",
                    [
                        "arn:",
                        {"Ref": "AWS::Partition"},
                        ":appsync:us-east-1:111111111111:apis/",
                        {"Fn::GetAtt": [events_id, "ApiId"]},
                        "/channelNamespace/runs",
                    ],
                ]
            },
        }
    ]
