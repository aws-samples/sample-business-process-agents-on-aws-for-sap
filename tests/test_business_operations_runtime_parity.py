# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The runtime stack keeps every resource's logical id and physical name across the move
onto sap_kit's agent factory, so a deploy updates each in place: a new logical id is a
replacement, and a replaced runtime gets a new ARN."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

UC = Path(__file__).resolve().parents[1]
GOLDEN = json.loads((UC / "tests/fixtures/runtime-logical-ids.json").read_text())
#: Resources the move adds on purpose, by logical id: the `run-events-api-id` parameter that
#: webapp_runs.run_events writes. Nothing may be removed or renamed.
ADDED = {"OutruneventsapiidA841A39F": "AWS::SSM::Parameter"}


@pytest.mark.parametrize("fixture", sorted(GOLDEN))
def test_the_runtime_stack_keeps_its_logical_ids(fixture):
    from app_synth import synth_app

    result, out = synth_app(UC / f"fixtures/contract/{fixture}.yaml")
    assert result.returncode == 0, result.stderr[-2000:]
    want = GOLDEN[fixture]
    t = json.loads((out / f"{want['stack']}.template.json").read_text())
    have = {i: r["Type"] for i, r in t["Resources"].items()}
    missing = {i: ty for i, ty in want["resources"].items() if have.get(i) != ty}
    assert not missing, f"replaced or removed: {missing}"
    extra = {i: ty for i, ty in have.items() if i not in want["resources"]}
    assert extra == ADDED, f"unexpected new resources: {extra}"
    for i, name in want["names"].items():
        props = t["Resources"][i]["Properties"]
        assert name in (props.get("AgentRuntimeName"), props.get("Name")), i
