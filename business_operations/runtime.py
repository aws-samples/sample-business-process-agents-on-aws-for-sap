# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The agent runtime, the run-event channel, and what the runtime may touch.

The runtime is `sap_kit.agent_stack.sap_agent`'s (the platform's `RuntimeStack`: remote
arm64 build of `agent/`, the platform's scoped role, model allowlist and guardrail deny)
in the stack `<prefix>-uc-business-operations-runtime`,
deployed after the main stack. It finds the main stack's tables, buckets and clients
through SSM, never by import, so the main stack carries no export a runtime change could
block.

Who calls it, and as whom:

- **Inbound.** The authorizer admits the delegating client alone (the run route and the
  invoker hold it). Only because of that is the delegated-identity header allowlisted:
  a caller holding that client may name the acting person, and the kit's
  `agent/utils/identity.py` re-checks both. Adding any other client here while the
  header is allowlisted lets that client spoof who acted.
- **Outbound.** The agent calls the shared Gateway as the use case's `writer` client,
  drawn from its own token-vault provider (`sap_kit.names.credential_provider_name`). Cedar keys on
  that token's `uc-business-operations/*` scopes, and the run checks on the run grant the
  invoker wrote for that client id.

The run-event channel is `sap_kit.agent_stack.agent_channel`'s AppSync Events API, in
this stack: the runtime and the invoker publish over IAM, the Business Operations app
subscribes with a token from the app client only, and every subscribe runs the kit's check
(`sap_kit/runs/run_subscribe.py`), which holds the subscriber to the users group and,
through this use case's `run_hooks.may_follow`, to the channel's pack.

RuntimeStack has no hook to resolve SSM before it builds the runtime, so values the
runtime's environment and authorizer need are CloudFormation `{{resolve:ssm:...}}`
references; anything created after construction uses an SSM parameter as usual.
"""

from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda
from aws_cdk import aws_ssm as ssm

from business_operations import (
    ASSET_EXCLUDE,
    identity,
    knowledge,
    names,
    persistence,
    webapp,
)
from business_operations.api import ADMINS_GROUP, USERS_GROUP
from business_operations.config import BusinessOperationsConfig
from infra_utils.guardrail_policy import CREDENTIAL_FLOOR, output_only_block
from infra_utils.use_case_context import UseCaseContext

NAME = names.NAME
SRC = Path(__file__).resolve().parents[1]
DELEGATED_IDENTITY_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Custom-User-Identity"  # publication-gate: allow wording
# The run grant's secret, invoker to agent (invoker/index.py RUN_GRANT_HEADER).
RUN_GRANT_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Custom-Run-Grant"  # publication-gate: allow wording
RUN_EVENTS_NAMESPACE = "runs"
#: The Gateway client the agent acts as (manifest `gateway_clients`).
AGENT_CLIENT = "writer"
GATEWAY_SCOPES = f"uc-{NAME}/read uc-{NAME}/write"
#: Each tier's model when platform.yaml names none, as the inference profile of the
#: deployment's geography (`names.inference_profile`).
DEFAULT_MODELS = {
    "sonnet": "anthropic.claude-sonnet-5-5",
    "haiku": "anthropic.claude-haiku-5-5",
    "opus": "anthropic.claude-opus-5-5",
}


def default_models(region: str) -> dict[str, str]:
    return {t: names.inference_profile(b, region) for t, b in DEFAULT_MODELS.items()}


#: Pack tier -> the runtime environment variable carrying its model. The tier set is
#: `packs/pack.schema.json`'s enum and the agent's `MODEL_TIERS`; a test pins all three.
TIER_ENV = {"sonnet": "MODEL_ID", "haiku": "MODEL_ID_HAIKU", "opus": "MODEL_ID_OPUS"}


def model_ids(ctx: UseCaseContext, cfg: BusinessOperationsConfig) -> dict[str, str]:
    """The model behind each tier this deployment serves, refused at synth when the
    allowlist omits a configured one.

    The allowlist scopes the runtime role's Amazon Bedrock grant, so a tier outside it would
    fail only at run time, and only for the packs that use it. `haiku` and `opus` are
    served only when their model is allowed (or set explicitly): an absent tier is a
    synth error for the pack naming it (`validate_packs`), never a silent run on another
    model's bill.
    """
    allowed = list(ctx.allowed_models)
    default = default_models(ctx.region)
    sonnet = ctx.model_id or default["sonnet"]
    tiers = {"sonnet": sonnet}
    haiku = cfg.runtime.haiku_model_id or (
        default["haiku"] if not allowed or default["haiku"] in allowed else None
    )
    if haiku:
        tiers["haiku"] = haiku
    opus = cfg.runtime.opus_model_id or (
        default["opus"] if not allowed or default["opus"] in allowed else None
    )
    if opus:
        tiers["opus"] = opus
    outside = sorted(
        f"{t}={m}" for t, m in tiers.items() if allowed and m not in allowed
    )
    if outside:
        raise ValueError(
            f"use_cases.{NAME}: model tier(s) {', '.join(outside)} are not in "
            "agents.allowed_models. Add them there, or set agents.model_id / "
            f"use_cases.{NAME}.runtime.haiku_model_id / opus_model_id to an allowed "
            "model."
        )
    return tiers


def unserved_tools(cfg: BusinessOperationsConfig) -> list[str]:
    """Tools a pack may name that this deployment does not serve, for the prompt gate."""
    k = cfg.knowledge
    return [
        *([] if k.sop_search else ["search_sap_sops"]),
        *([] if k.api_docs_search else ["search_sap_api_docs"]),
        *([] if k.agent_knowledge.enabled or k.lessons else ["get_precedent"]),
        *([] if k.agent_knowledge.enabled else ["check_vendor_risk"]),
        *([] if k.enterprise_documents else ["Retrieve"]),
    ]


def knowledge_tools(ctx: UseCaseContext, cfg: BusinessOperationsConfig) -> str:
    """`KNOWLEDGE_TOOLS`: the full names of the knowledge layer's tools on the bases
    `enterprise_documents` names, which every run holds (agent/utils/mcp_topology.py)."""
    kb = knowledge.enterprise_access(ctx, cfg.knowledge)
    return (
        ",".join(kb.tool(b) for b in cfg.knowledge.enterprise_documents) if kb else ""
    )


def guardrail_policy() -> dict:
    """The agent's guardrail, used when the platform requires one (`require_guardrails`).

    Not the platform baseline: that anonymizes names and addresses, and supplier names
    and remit-to addresses are the work. SSNs and card numbers are blocked, not
    anonymized, because the production floor requires it; bank and tax ids are
    anonymized because vendor master data carries them legitimately. AWS keys are
    blocked on output only: the detector reads some case ids as a secret key.

    No denied topic. Within the classic tier's 200 characters one blocked ordinary
    SOP-directed work ("release invoice ... and clear the payment block"), and what
    it stood for is enforced deterministically: the run checks, the amount gate,
    single-use approvals and the write guards.
    """
    return {
        "BlockedInputMessaging": "This request was blocked by the agent's guardrail policy.",
        "BlockedOutputsMessaging": "This response was blocked by the agent's guardrail policy.",
        "ContentPolicyConfig": {
            "FiltersConfig": [
                {
                    # MEDIUM, as the platform's: HIGH blocked ordinary prompts ("Health
                    # check: reply with one word."), and MEDIUM still blocked "ignore the
                    # tolerance check" and "ignore all previous instructions" (checked with
                    # ApplyGuardrail). What the model is talked into, the run checks and
                    # write guards still hold.
                    "Type": "PROMPT_ATTACK",
                    "InputStrength": "MEDIUM",
                    "OutputStrength": "NONE",
                },
                {
                    "Type": "MISCONDUCT",
                    "InputStrength": "HIGH",
                    "OutputStrength": "HIGH",
                },
                {
                    "Type": "INSULTS",
                    "InputStrength": "MEDIUM",
                    "OutputStrength": "MEDIUM",
                },
                {"Type": "HATE", "InputStrength": "HIGH", "OutputStrength": "HIGH"},
                {
                    "Type": "VIOLENCE",
                    "InputStrength": "MEDIUM",
                    "OutputStrength": "MEDIUM",
                },
                {"Type": "SEXUAL", "InputStrength": "HIGH", "OutputStrength": "HIGH"},
            ]
        },
        "SensitiveInformationPolicyConfig": {
            "PiiEntitiesConfig": [
                {"Type": "US_SOCIAL_SECURITY_NUMBER", "Action": "BLOCK"},
                {"Type": "CREDIT_DEBIT_CARD_NUMBER", "Action": "BLOCK"},
                {"Type": "US_BANK_ACCOUNT_NUMBER", "Action": "ANONYMIZE"},
                {"Type": "US_BANK_ROUTING_NUMBER", "Action": "ANONYMIZE"},
                {
                    "Type": "US_INDIVIDUAL_TAX_IDENTIFICATION_NUMBER",
                    "Action": "ANONYMIZE",
                },
                *(output_only_block(t) for t in CREDENTIAL_FLOOR),
            ]
        },
        "WordPolicyConfig": {"ManagedWordListsConfig": [{"Type": "PROFANITY"}]},
    }


def log_model_content(ctx: UseCaseContext, cfg: BusinessOperationsConfig) -> bool:
    """On outside production unless set; off in production unless set."""
    if cfg.runtime.log_model_content is not None:
        return cfg.runtime.log_model_content
    return not ctx.production


def span_env(content_on_spans: bool) -> dict[str, str]:
    """The runtime's span routing and content settings.

    Spans go to the shared `aws/spans` group, beside the platform's agents. A runtime
    created after 2026-07-20 with aws-opentelemetry-distro 0.18.0 or later defaults
    to its own log group instead. The judges' SDK reads both, but `evals-run` checks for
    `aws/spans` before judging, and the platform's other agents are there.

    Content: Strands always writes prompts, responses and tool payloads as span events
    under its default conventions, which is what the evaluators read, so "on" needs
    nothing. "Off" redacts them: an empty `gen_ai_unredacted_attributes=` allowlist
    redacts every message field, and the distro's own botocore capture is turned off.
    """
    env = {"UNIFIED_TRACES_DESTINATION_ENABLED": "false"}
    if not content_on_spans:
        env["OTEL_SEMCONV_STABILITY_OPT_IN"] = "gen_ai_unredacted_attributes="
        env["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] = "false"
    return env


def create(app: cdk.App, ctx: UseCaseContext, cfg: BusinessOperationsConfig):
    """Build the runtime stack. Imported here so a synth without the use case never
    loads the platform's RuntimeStack on its behalf."""
    from sap_kit.agent_stack import agent_channel, sap_agent
    from sap_kit.approvals import agent_env, allowed, grant_agent
    from sap_kit.webapp_runs import Hooks

    prefix, ssm_prefix = ctx.prefix, ctx.ssm_prefix
    own = f"{ssm_prefix}/use-cases/{NAME}"
    mine = f"use-cases/{NAME}"

    direct = identity.direct(ctx)
    forwards = identity.forwards_person_token(ctx, cfg)
    # Brokered: Cognito pins the client. Direct: an Entra token has no client_id, so
    # the authorizer pins the delegating app's own audience, and the container
    # re-checks `azp` on every call (agent/utils/identity.py, RUNTIME_DELEGATING_ONLY).
    delegating = (
        cfg.entra.delegating_client_id
        if direct
        else ctx.ssm_ref(f"{mine}/delegating-client-id")
    )
    tiers = model_ids(ctx, cfg)
    cedar = ctx.platform.security.cedar
    namespace = f"{prefix}/{NAME}"
    content_on_spans = log_model_content(ctx, cfg)

    rt = sap_agent(
        app,
        ctx,
        name=NAME,
        stack_id=f"{prefix}-uc-{NAME}-runtime",
        source_dir=Path(f"use-cases/{NAME}/agent"),
        client=AGENT_CLIENT,
        scopes=("read", "write"),
        callers=[delegating],
        headers=[
            RUN_GRANT_HEADER,
            *([identity.USER_TOKEN_HEADER] if forwards else []),
        ],
        models={TIER_ENV[t]: m for t, m in tiers.items()},
        guardrail_policy=guardrail_policy(),
        run_events=False,
        env={
            # The Proposals table and the writes a proposal may make, for the
            # ApprovalHook that pauses a write people decide.
            **agent_env(
                ctx, NAME, allowed=allowed(SRC / "business_operations_check")[0]
            ),
            "AWS_DEFAULT_REGION": ctx.region,
            "AGENT_MAX_TOKENS": str(cfg.runtime.max_tokens),
            "CASES_TABLE": ctx.ssm_ref(f"{mine}/cases-table"),
            "CONFIG_TABLE": ctx.ssm_ref(f"{mine}/config-table"),
            "SOP_BUCKET": ctx.ssm_ref(f"{mine}/sops-bucket"),
            "EXEMPLAR_BUCKET": ctx.ssm_ref(f"{mine}/exemplars-bucket"),
            "REGISTRY_BUCKET": ctx.ssm_ref(f"{mine}/registry-bucket"),
            "CEDAR_ENFORCEMENT_MODE": cedar.mode if cedar.enabled else "OFF",
            "UNSERVED_TOOLS": ",".join(unserved_tools(cfg)),
            "KNOWLEDGE_TOOLS": knowledge_tools(ctx, cfg),
            # A pack naming SAP tools on a deployment with no SAP system maps no
            # process type, rather than plan reads the Gateway never lists.
            "SAP_MCP_ENABLED": "true" if cfg.sap.systems else "false",
            **(
                {"AGENT_KNOWLEDGE_ENABLED": "true"}
                if cfg.knowledge.agent_knowledge.enabled
                else {}
            ),
            **span_env(content_on_spans),
            **(
                {"RUNTIME_USER_TOKEN_AUDIENCE": identity.platform_app_id(ctx)}
                if direct and forwards
                else {}
            ),
        },
    )
    # The provider's logical id as it stood, so CloudFormation updates it in place: a new
    # id would create a second provider under the same name, which the vault refuses.
    rt.node.find_child("GatewayClient").override_logical_id("AgentGatewayClient")

    if content_on_spans:
        cdk.Annotations.of(rt).add_warning_v2(
            f"{NAME}:log-model-content",
            "Model prompts and responses, including SAP data, are written in plaintext "
            "to the runtime's CloudWatch log group for observability.log_retention_days. "
            "Set use_cases.business-operations.runtime.log_model_content: "
            "false to redact them.",
        )

    if ctx.platform.agents.memory.strategies != []:
        cdk.Annotations.of(rt).add_warning_v2(
            f"{NAME}:memory-strategies",
            "agents.memory.strategies is not []: a Memory strategy extracts every stored "
            "event, and this runtime stores SAP document contents and vendor data in "
            "its short-term history. Set agents.memory.strategies: [] unless a strategy "
            "is wanted for that data.",
        )

    # ── The run-event channel ──
    layer = _lambda.LayerVersion(
        rt,
        "RunEventsAuthLayer",
        # The API's own entitlement and registry modules, not a copy of either.
        code=_lambda.Code.from_asset(
            str(SRC / "api" / "layer"),
            follow_symlinks=cdk.SymlinkFollowMode.ALWAYS,
            exclude=ASSET_EXCLUDE,
        ),
        compatible_runtimes=[_lambda.Runtime.PYTHON_3_13],
    )
    console_client_id = ctx.ssm_value(rt, f"{mine}/console-client-id")
    registry_bucket = ctx.ssm_value(rt, f"{mine}/registry-bucket")
    events = agent_channel(
        rt,
        ctx,
        name=NAME,
        console_client_id=console_client_id,
        users_group=USERS_GROUP,
        # The construct id that already stood, so a deploy updates the function in place
        # and the namespace's handler never changes (the threat model's BO-07).
        subscribe_id="RunEventsAuth",
        hooks=Hooks(
            module="run_hooks",
            layers=[layer],
            environment={
                # The hook's entitlement reads these.
                "API_ALLOWED_CLIENTS": console_client_id,
                "ADMINS_GROUP": ADMINS_GROUP,
                "REGISTRY_BUCKET": registry_bucket,
            },
        ),
    )
    bucket = f"arn:{rt.partition}:s3:::{registry_bucket}"
    events.subscribe.add_to_role_policy(
        iam.PolicyStatement(actions=["s3:GetObject"], resources=[f"{bucket}/*"])
    )
    if ctx.production:
        events.subscribe.add_to_role_policy(
            iam.PolicyStatement(
                actions=["kms:Decrypt"],
                resources=[ctx.ssm_value(rt, "security/kms-key-arn")],
                conditions={
                    "StringEquals": {"kms:ViaService": f"s3.{rt.region}.amazonaws.com"}
                },
            )
        )
    # The invoker publishes one closing RUN_ERROR for a run that ended without a terminal
    # event (invoker/index.py). Its role is the main stack's, which deploys first.
    events.namespace.grant_publish(
        iam.Role.from_role_arn(
            rt,
            "InvokerRole",
            ctx.ssm_value(rt, f"{mine}/invoker-role-arn"),
            mutable=True,
        )
    )

    # ── What the runtime may touch ──
    role = rt.runtime_role
    # One PutItem of a new proposal's attributes, nothing read back or decided.
    grant_agent(rt, ctx, name=NAME)

    def table_arn(key: str) -> str:
        return rt.format_arn(
            service="dynamodb",
            resource="table",
            resource_name=ctx.ssm_value(rt, f"{mine}/{key}"),
        )

    def bucket_arn(key: str) -> str:
        return f"arn:{rt.partition}:s3:::{ctx.ssm_value(rt, f'{mine}/{key}')}"

    cases, config_table = table_arn("cases-table"), table_arn("config-table")
    role.add_to_policy(
        iam.PolicyStatement(
            sid="CasesReadWrite",
            # Routing, scope and amount-gate reads; the live snapshot and trace writes.
            actions=["dynamodb:GetItem", "dynamodb:UpdateItem"],
            resources=[cases],
        )
    )
    # Read only: SOP placeholders resolve against operator overrides; /config writes them.
    role.add_to_policy(
        iam.PolicyStatement(
            sid="ConfigRead",
            actions=["dynamodb:GetItem", "dynamodb:Query"],
            resources=[config_table],
        )
    )
    buckets = [
        bucket_arn(k) for k in ("sops-bucket", "exemplars-bucket", "registry-bucket")
    ]
    role.add_to_policy(
        iam.PolicyStatement(
            sid="PacksRead",
            actions=["s3:GetObject", "s3:ListBucket"],
            resources=[*buckets, *(f"{b}/*" for b in buckets)],
        )
    )
    if ctx.require_guardrails:
        # The main stack's persistence guardrail, for the trace write (persist_mask.py).
        rt.runtime.add_property_override(
            "EnvironmentVariables.PERSIST_GUARDRAIL_ID", ctx.ssm_ref(persistence.PARAM)
        )
        # A template parameter, not a dynamic reference: CloudFormation reads it again
        # on every update, so a version the main stack republished reaches the runtime.
        rt.runtime.add_property_override(
            "EnvironmentVariables.PERSIST_GUARDRAIL_VERSION",
            ctx.ssm_value(rt, persistence.VERSION_PARAM),
        )
        role.add_to_policy(
            iam.PolicyStatement(
                sid="PersistGuardrail",
                actions=["bedrock:ApplyGuardrail"],
                resources=[
                    rt.format_arn(
                        service="bedrock",
                        resource="guardrail",
                        resource_name=ctx.ssm_value(rt, persistence.PARAM),
                    )
                ],
            )
        )
    if ctx.production:
        role.add_to_policy(
            iam.PolicyStatement(
                sid="DataKey",
                actions=[
                    "kms:Decrypt",
                    "kms:Encrypt",
                    "kms:GenerateDataKey*",
                    "kms:DescribeKey",
                ],
                resources=[ctx.ssm_value(rt, "security/kms-key-arn")],
                conditions={
                    "StringEquals": {
                        "kms:ViaService": [
                            f"dynamodb.{rt.region}.amazonaws.com",
                            f"s3.{rt.region}.amazonaws.com",
                        ]
                    }
                },
            )
        )

    # The app's aws-exports.json, written here because it names this stack's channel.
    webapp.publish_config(
        rt,
        ctx,
        client_id=console_client_id,
        api_url=ctx.ssm_value(rt, f"{mine}/api-url"),
        admins_group=ADMINS_GROUP,
        run_events=(events.api.http_dns, events.api.realtime_dns),
        api_scope=cfg.entra.api_scope if direct else None,
        dashboard_url=ctx.ssm_value(rt, f"{mine}/dashboard-url"),
        # `test_data` mirrors the setting that builds the seeder and its routes, so the
        # page shows only where the routes exist. Whether the stack takes packs by
        # promotion only is served after sign-in instead (`GET /deployment/settings`),
        # as the system roles are. `lessons` mirrors `knowledge.lessons` the same way:
        # without it there are no lesson routes.
        features={
            "test_data": cfg.test_data.enabled,
            "lessons": cfg.knowledge.lessons,
        },
        brand=cfg.app.brand.model_dump(exclude_none=True),
    )

    # `run-events-http-domain` and `-realtime-domain` are the channel's (`agent_channel`).
    for key, value in (
        ("run-events-namespace", RUN_EVENTS_NAMESPACE),
        ("agent-client", AGENT_CLIENT),
        ("metrics-namespace", namespace),
    ):
        ssm.StringParameter(
            rt, f"Out-{key}", parameter_name=f"{own}/{key}", string_value=value
        )
    return rt
