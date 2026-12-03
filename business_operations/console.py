# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The operator console, hosted by `sap_kit.console`.

The hosting (private S3 behind CloudFront, the CSP, the cross-stack wiring) is shared
in `../../sap_kit/console.py`. What is this use case's own is here: the run-event
channel's origins in the CSP, the folders the SPA build reads, and the rest of
`aws-exports.json`, which `frontend/src/lib/config.ts` reads.

- `ConsoleStack` deploys first and publishes the console URL, which the main stack
  reads for the console client's callback URL and the APIs' CORS origin.
- `publish_config` runs in the runtime stack, which deploys last: the file names the
  run-event channel that stack creates.
"""

from __future__ import annotations

from pathlib import Path

import aws_cdk as cdk
from constructs import Construct

from business_operations import names
from infra_utils.use_case_context import UseCaseContext
from sap_kit import console as kit
from sap_kit.console import CONFIG_FILE, INDEX_FILE  # noqa: F401 — the tests read them

UC_DIR = Path(__file__).resolve().parents[1]
NAME = names.NAME
# The SPA compiles the run-client's TypeScript through a path alias.
SOURCES = (UC_DIR / "frontend", UC_DIR / "packages")
# The run-events channel (AppSync Events).
RUN_EVENTS_CONNECT = (
    "https://*.appsync-api.{region}.amazonaws.com",
    "wss://*.appsync-realtime-api.{region}.amazonaws.com",
)


def csp(region: str, auth_domain_url: str) -> str:
    """The console's Content-Security-Policy (`sap_kit.console.csp`)."""
    return kit.csp(region, auth_domain_url, RUN_EVENTS_CONNECT)


class ConsoleStack(kit.ConsoleStack):
    def __init__(self, scope: Construct, id: str, *, ctx: UseCaseContext, **kw):
        super().__init__(
            scope,
            id,
            ctx=ctx,
            name=NAME,
            root=UC_DIR,
            sources=SOURCES,
            connect=RUN_EVENTS_CONNECT,
            **kw,
        )


def console_url(stack: cdk.Stack, ctx: UseCaseContext) -> str:
    """The console's URL, from the console stack's SSM output."""
    return kit.console_url(stack, ctx, NAME)


def exports(
    *,
    issuer_url: str,
    client_id: str,
    url: str,
    region: str,
    api_url: str,
    ticketing: bool,
    admins_group: str,
    run_events: tuple[str, str] | None = None,
    api_scope: str | None = None,
    dashboard_url: str | None = None,
    features: dict[str, bool] | None = None,
    brand: dict[str, str] | None = None,
) -> dict:
    """The SPA's runtime configuration (frontend/src/lib/config.ts reads it).

    `run_events` is the channel's (http, realtime) domains. Without both the console
    opens no channel, and a run renders only once its trace lands on the case.
    `api_scope` (direct mode): the platform app's delegated scope; the console then
    sends its access token, not its id token, to the API and the channel.
    `dashboard_url` is the use case's CloudWatch dashboard; the rail links it, and
    AgentCore's agent observability view, for admins.
    `features` is `console.features` from the config, every flag present, so the console
    never supplies a default of its own; `brand` is `console.brand`, both strings, for the
    same reason, and its `monogram` when one is set.
    """
    return {
        **kit.sign_in(
            issuer_url=issuer_url, client_id=client_id, url=url, api_scope=api_scope
        ),
        "awsRegion": region,
        "apiUrl": api_url,
        # /tickets is on the console API, so this flag is all the console needs.
        "ticketingEnabled": ticketing,
        "adminsGroup": admins_group,
        "features": dict(features or {}),
        "brand": dict(brand or {}),
        **({"dashboardUrl": dashboard_url} if dashboard_url else {}),
        "agentObservabilityUrl": f"https://{region}.console.aws.amazon.com/cloudwatch/home"
        f"?region={region}#gen-ai-observability/agent-core",
        **(
            {
                "runEventsHttpDomain": run_events[0],
                "runEventsRealtimeDomain": run_events[1],
            }
            if run_events
            else {}
        ),
    }


def publish_config(
    stack: cdk.Stack,
    ctx: UseCaseContext,
    *,
    client_id: str,
    api_url: str,
    ticketing: bool,
    admins_group: str,
    run_events: tuple[str, str] | None = None,
    api_scope: str | None = None,
    dashboard_url: str | None = None,
    features: dict[str, bool] | None = None,
    brand: dict[str, str] | None = None,
) -> None:
    """Write aws-exports.json into the console bucket.

    The runtime stack calls this, not the main stack: it deploys last, and the run-event
    channel the file names is its own.
    """
    config = exports(
        issuer_url=ctx.ssm_value(stack, "auth/issuer-url"),
        client_id=client_id,
        url=console_url(stack, ctx),
        region=stack.region,
        api_url=api_url,
        ticketing=ticketing,
        admins_group=admins_group,
        run_events=run_events,
        api_scope=api_scope,
        dashboard_url=dashboard_url,
        features=features,
        brand=brand,
    )
    kit.publish_config(stack, ctx, name=NAME, config=config)
