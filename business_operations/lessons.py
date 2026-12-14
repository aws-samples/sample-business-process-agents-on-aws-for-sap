# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Lessons: a thumbs-down comment, screened, approved by a second author, read from Memory.

Behind `knowledge.lessons` (on). The queue table, `LessonProposals`, is the data layer's
(data.py), so it is there either way. With lessons on this adds:

- `LessonGuardrail`: the `PROMPT_ATTACK` filter at `HIGH` input strength. The rating route
  and `LessonsFunction` screen every proposed text with it, failing closed.
- `LessonsMemory`: this use case's own AgentCore Memory, not the platform's shared one
  (sharing rule 3, and its indexed keys would be every use case's budget). No strategy,
  so no model extracts or rewrites a record: a model must not decide what is learned.
  Its indexed keys are fixed at creation and can never be removed
  (`lesson_queue.INDEXED_KEYS`).
- `LessonsFunction`: `GET /lessons` and the approve, reject and retire routes, and the
  verbs `ops.py` invokes over IAM. It is the only role that may write or delete a record:
  IAM grants the actions to it alone, and the Memory's resource policy denies them to
  every other principal.
- The cases function's grants to propose a lesson in the rating transaction.

The agent reads approved lessons through `get_precedent` (knowledge.py), with
`RetrieveMemoryRecords` and a cross-check against the queue.
"""

from __future__ import annotations

import sys
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_apigateway as apigw
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_bedrockagentcore as agentcore
from aws_cdk import aws_iam as iam
from aws_cdk import aws_ssm as ssm

from business_operations import names
from business_operations.api import Api
from business_operations.config import BusinessOperationsConfig
from business_operations.data import Data
from infra_utils.guardrail_policy import published_version
from infra_utils.use_case_context import UseCaseContext
from sap_kit.functions import code_with_wheels, uc_function

UC = Path(__file__).resolve().parents[1]
_LAYER = str(UC / "api" / "layer" / "python")
if _LAYER not in sys.path:
    sys.path.insert(0, _LAYER)
import lesson_queue

NAME = names.NAME
#: Memory refuses fewer; there are no events, only batch-created records.
EVENT_EXPIRY_DAYS = 3
#: Only `LessonsFunction` may call these on the Memory. BatchUpdate and the single
#: delete are denied too, though nothing here calls them.
RECORD_WRITES = (
    "bedrock-agentcore:BatchCreateMemoryRecords",
    "bedrock-agentcore:BatchUpdateMemoryRecords",
    "bedrock-agentcore:BatchDeleteMemoryRecords",
    "bedrock-agentcore:DeleteMemoryRecord",
)
#: BatchCreate's dependent action when it sets `recordExpirySpecification` (the service
#: authorization reference); the create fails without it. A permission-only action, so a
#: Memory resource policy refuses to name it ("Policy has invalid action"). It acts only
#: through BatchCreate or BatchUpdate, which RECORD_WRITES denies to every other role.
RECORD_EXPIRY = "bedrock-agentcore:UpdateMemoryRecordExpirySpecification"


def create(
    stack: cdk.Stack,
    ctx: UseCaseContext,
    config: BusinessOperationsConfig,
    data: Data,
    api: Api,
) -> None:
    if not config.knowledge.lessons:
        return
    guardrail = bedrock.CfnGuardrail(
        stack,
        "LessonGuardrail",
        name=names.guardrail_name(ctx.project, ctx.environment, "lesson"),
        description=f"{NAME}: instructions hidden in a proposed lesson",
        blocked_input_messaging="Blocked by the lesson guardrail.",
        blocked_outputs_messaging="Blocked by the lesson guardrail.",
        content_policy_config=bedrock.CfnGuardrail.ContentPolicyConfigProperty(
            filters_config=[
                bedrock.CfnGuardrail.ContentFilterConfigProperty(
                    type="PROMPT_ATTACK", input_strength="HIGH", output_strength="NONE"
                )
            ]
        ),
    )
    screen_env = {
        "LESSON_GUARDRAIL_ID": guardrail.attr_guardrail_id,
        "LESSON_GUARDRAIL_VERSION": published_version(guardrail).attr_version,
    }
    screen = iam.PolicyStatement(
        actions=["bedrock:ApplyGuardrail"], resources=[guardrail.attr_guardrail_arn]
    )

    memory = agentcore.CfnMemory(
        stack,
        "LessonsMemory",
        name=names.memory_name(ctx.project, ctx.environment),
        description=f"{NAME}: approved lessons, written only by the lessons function",
        event_expiry_duration=EVENT_EXPIRY_DAYS,
        memory_strategies=[],
        indexed_keys=[
            agentcore.CfnMemory.IndexedKeyProperty(key=k, type=t)
            for k, t in lesson_queue.INDEXED_KEYS.items()
        ],
        encryption_key_arn=data.key_arn,
    )
    if ctx.production:
        memory.apply_removal_policy(cdk.RemovalPolicy.RETAIN)

    fn = uc_function(
        stack,
        "LessonsFunction",
        ctx,
        # Its pinned boto3: the runtime's cannot send the Memory record calls.
        code_with_wheels(UC / "api" / "lessons"),
        handler="index.dispatch",
        layers=[api.layer],
        timeout=60,
        environment={
            **api.env,
            **screen_env,
            "LESSON_PROPOSALS_TABLE": data.lesson_proposals.table_name,
            "CASES_TABLE": data.cases.table_name,
            "LESSONS_MEMORY_ID": memory.attr_memory_id,
        },
    )
    data.grant(fn, data.registry)  # the entitlement map and the process types
    # No DeleteItem: an item is retired, never deleted.
    data.lesson_proposals.grant(
        fn,
        "dynamodb:GetItem",
        "dynamodb:PutItem",
        "dynamodb:UpdateItem",
        "dynamodb:Query",
        "dynamodb:Scan",
    )
    data.grant_cases(fn, "GetItem")  # the source case's participants
    data.grant_key(fn, ("dynamodb", "s3", "bedrock-agentcore"))
    fn.add_to_role_policy(screen)
    fn.add_to_role_policy(
        iam.PolicyStatement(
            actions=[
                "bedrock-agentcore:BatchCreateMemoryRecords",
                RECORD_EXPIRY,
                "bedrock-agentcore:BatchDeleteMemoryRecords",
                "bedrock-agentcore:ListMemoryRecords",
            ],
            resources=[memory.attr_memory_arn],
        )
    )
    # An explicit deny beats any grant: a wildcard grant elsewhere still meets it.
    agentcore.CfnResourcePolicy(
        stack,
        "LessonsMemoryPolicy",
        resource_arn=memory.attr_memory_arn,
        policy=stack.to_json_string(
            {
                "Version": "2012-10-17",
                "Statement": [
                    {
                        "Sid": "OnlyTheLessonsFunctionWritesRecords",
                        "Effect": "Deny",
                        "Principal": "*",
                        "Action": list(RECORD_WRITES),
                        "Resource": memory.attr_memory_arn,
                        "Condition": {
                            "ArnNotEquals": {"aws:PrincipalArn": fn.role.role_arn}
                        },
                    }
                ],
            }
        ),
    )

    # The rating route proposes a lesson in its rating transaction.
    cases = api.functions["cases"]
    for k, v in {
        **screen_env,
        "LESSON_PROPOSALS_TABLE": data.lesson_proposals.table_name,
    }.items():
        cases.add_environment(k, v)
    data.lesson_proposals.grant(
        cases, "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"
    )
    cases.add_to_role_policy(
        iam.PolicyStatement(
            actions=["dynamodb:TransactWriteItems"],
            resources=[data.lesson_proposals.table_arn],
        )
    )
    cases.add_to_role_policy(screen)

    # One `{action}` resource for approve, reject and retire, and one invoke permission
    # for the function's routes: the main stack is close to CloudFormation's 500
    # resources (tests/test_business_operations_stack_size.py). The handler refuses
    # any other action.
    integration = apigw.LambdaIntegration(
        fn, allow_test_invoke=False, scope_permission_to_method=False
    )
    authed = {
        "authorizer": api.authorizer,
        "authorization_type": api.authorization_type,
    }
    lessons_r = api.rest_api.root.add_resource("lessons")
    lessons_r.add_method("GET", integration, **authed)
    lessons_r.add_resource("{proposal_id}").add_resource("{action}").add_method(
        "POST", integration, **authed
    )
    api.functions["lessons"] = fn

    for key, value in {
        # `ops.py lessons ...` invokes it over IAM; the knowledge stack's tool reads
        # the Memory.
        "lessons-function": fn.function_name,
        "lessons-memory-id": memory.attr_memory_id,
    }.items():
        ssm.StringParameter(
            stack,
            f"Out-{key}",
            parameter_name=f"{ctx.ssm_prefix}/use-cases/{NAME}/{key}",
            string_value=value,
        )
