# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Who may write the Proposals table, and the invoker a decision resumes.

The table is `Data.proposals`, the routes `GET /proposals/{id}` and `POST .../approve|deny`
on the app's API (api.py, `ProposalsFunction`, the kit's `approvals_api.answer` behind
this API's authorizer). The kit builds the same for a starter app
(`sap_kit/approvals.py`, approvals_routes); this use case has its own API, so it attaches
the same two policies here:

- `OnlyTheAgentPutsProposals`: only the agent runtime's role puts a proposal, and its own
  grant admits only an item of PROPOSAL_ATTRIBUTES (runtime.py, the kit's `grant_agent`).
- `OnlyTheApprovalsAndTheInvokerDecideProposals`: only the approvals route and the invoker
  update or delete one, so no other principal in the account changes a decision.
"""

from __future__ import annotations

import aws_cdk as cdk
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as _lambda

from business_operations import names
from business_operations.api import Api
from business_operations.data import Data
from infra_utils.use_case_context import UseCaseContext
from sap_kit.approvals import agent_role_name


def attach(
    stack: cdk.Stack,
    ctx: UseCaseContext,
    data: Data,
    api: Api,
    invoker: _lambda.Function,
) -> None:
    approvals = api.functions["proposals"]
    approvals.add_environment("INVOKER_FUNCTION_NAME", invoker.function_name)
    invoker.grant_invoke(approvals)
    # A decision resumes the run its proposal paused: the invoker reads the proposal,
    # finds the newest on its subject, and spends the approval or closes the others.
    invoker.add_environment("PROPOSALS_TABLE", data.proposals.table_name)
    data.proposals.grant(
        invoker, "dynamodb:GetItem", "dynamodb:Query", "dynamodb:UpdateItem"
    )
    # The runtime stack deploys after this one, so its role is named, not referenced.
    agent = (
        f"arn:{cdk.Aws.PARTITION}:iam::{cdk.Aws.ACCOUNT_ID}:role/"
        f"{agent_role_name(ctx, names.NAME)}"
    )
    data.proposals.add_to_resource_policy(
        iam.PolicyStatement(
            sid="OnlyTheAgentPutsProposals",
            effect=iam.Effect.DENY,
            principals=[iam.AnyPrincipal()],
            actions=["dynamodb:PutItem"],
            resources=["*"],
            conditions={"ArnNotEquals": {"aws:PrincipalArn": agent}},
        )
    )
    data.proposals.add_to_resource_policy(
        iam.PolicyStatement(
            sid="OnlyTheApprovalsAndTheInvokerDecideProposals",
            effect=iam.Effect.DENY,
            principals=[iam.AnyPrincipal()],
            actions=[
                "dynamodb:UpdateItem",
                "dynamodb:DeleteItem",
                "dynamodb:BatchWriteItem",
                "dynamodb:PartiQLInsert",
                "dynamodb:PartiQLUpdate",
                "dynamodb:PartiQLDelete",
            ],
            resources=["*"],
            conditions={
                "ArnNotEquals": {
                    "aws:PrincipalArn": [invoker.role.role_arn, approvals.role.role_arn]
                }
            },
        )
    )
