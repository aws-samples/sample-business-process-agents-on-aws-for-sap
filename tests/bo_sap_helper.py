# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The business-operations tests' shared helpers: the use case's stack, and its
config for tests that still write a `sap:` block.

Since the SAP layer, the operator writes the systems under `layers.sap` instead, with
an `access` row for the use case; `load` does that move for a test and returns the
use case's config with the layer's view, as stack.py builds it. `stack` and `template`
build the stack once per fixture and settings for the whole session.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import sys
from dataclasses import replace
from pathlib import Path

import aws_cdk as cdk
from aws_cdk.assertions import Template

from infra_utils.platform_config import load_platform_config
from infra_utils.use_case_context import UseCaseContext

REPO = Path(__file__).resolve().parents[3]
for _path in (
    REPO / "layers" / "sap" / "lib",
    REPO / "use-cases" / "business-operations",
):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from business_operations import config as uc_config
from sap_layer import access

NAME = "business-operations"
UC = REPO / "use-cases" / NAME
#: The frozen pack tree the suite runs on (conftest.py points PACKS_DIR at it), and its pack.
PACKS = Path(__file__).resolve().parent / "fixtures" / "packs"
PACK_ID = "finance_ops"


@functools.cache
def pack_file(name: str, pack_id: str = PACK_ID) -> str:
    """One file of a fixture pack, read when a test asks for it, never at import."""
    return (PACKS / pack_id / name).read_text(encoding="utf-8")


def pack(pack_id: str = PACK_ID) -> dict:
    """A fixture pack's pack.json, a fresh copy each call."""
    return json.loads(pack_file("pack.json", pack_id))


def layer_block(sap: dict) -> dict:
    """`layers.sap` for an old `sap:` block: every read and write, and every system
    with a URL and a secret called directly, but an obo one without `unattended`.
    An `ingest` list there becomes the access row's."""
    sap = dict(sap)
    ingest = sap.pop("ingest", [])
    direct = [
        s
        for s, c in sap.get("systems", {}).items()
        if (c.get("flow", "basic") != "obo" or c.get("unattended"))
        and c.get("base_url")
        and c.get("secret_name")
    ]
    return {
        **sap,
        "access": {
            NAME: {
                "read": "*",
                "write": "*",
                "bypass_gateway": direct,
                "ingest": ingest,
            }
        },
    }


def load(
    ctx: UseCaseContext, settings: dict | None
) -> tuple[UseCaseContext, uc_config.BusinessOperationsConfig]:
    """ctx, with an old `sap:` block moved into its platform, and the use case's config."""
    settings = dict(settings or {})
    sap = settings.pop("sap", None)
    platform = ctx.platform
    if sap is not None or "sap" not in platform.layers:
        layers = {**platform.layers, "sap": layer_block(sap or {})}
        ctx = replace(ctx, platform=platform.model_copy(update={"layers": layers}))
    view = access.SapAccess(ctx, NAME)
    return ctx, uc_config.load(
        settings, sap=view.config.model_copy(update={"systems": view.systems})
    )


def config(settings: dict | None) -> uc_config.BusinessOperationsConfig:
    """The use case's config without a ctx: an old `sap:` block becomes its layer view."""
    from sap_layer.config import load as load_layer

    settings = dict(settings or {})
    sap = settings.pop("sap", None)
    view = load_layer(layer_block(sap)) if sap is not None else None
    return uc_config.load(settings, sap=view)


# ── The use case's stack, one synth per configuration ──


@functools.cache
def stack_module():
    """stack.py, loaded once."""
    spec = importlib.util.spec_from_file_location("bo_stack", UC / "stack.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def build(
    settings: dict | None = None, fixture: str = "business-operations.yaml"
) -> cdk.Stack:
    """A new stack, for a test that patches something the build reads; the others
    take the shared one from `stack`."""
    platform = load_platform_config(UC / "fixtures" / "contract" / fixture)
    ctx = UseCaseContext(
        project="p",
        environment="dev",
        platform=platform,
        production=platform.deployment.mode == "production",
    )
    ctx, config = load(ctx, settings)
    return stack_module().BusinessOperationsStack(
        cdk.App(),
        "p-dev-uc-business-operations",
        ctx=ctx,
        config=config,
        env=cdk.Environment(account="111111111111", region="us-east-1"),
    )


@functools.cache
def _stack(fixture: str, settings: str) -> cdk.Stack:
    return build(json.loads(settings), fixture)


@functools.cache
def _template(fixture: str, settings: str) -> dict:
    return Template.from_stack(_stack(fixture, settings)).to_json()


def stack(
    settings: dict | None = None, fixture: str = "business-operations.yaml"
) -> cdk.Stack:
    """The stack for a contract fixture and the use case's settings, built once per
    session. Callers read it and never change it."""
    return _stack(fixture, json.dumps(settings or {}, sort_keys=True))


def template(
    settings: dict | None = None, fixture: str = "business-operations.yaml"
) -> dict:
    """`stack`'s synthesized template, shared the same way."""
    return _template(fixture, json.dumps(settings or {}, sort_keys=True))
