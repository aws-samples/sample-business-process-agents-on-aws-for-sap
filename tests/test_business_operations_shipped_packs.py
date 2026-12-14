# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The packs this repository ships, under packs/. The rest of the suite runs on the
frozen copy in fixtures/packs/ (conftest.py), so a pack renamed, reworded, replaced or
deleted can fail only these tests, and each failure says what to edit.

Each shipped pack validates as the synth validates it, its SOPs pass owner-author-sop's
lint, and its eval cases carry unique ids. platform.example.yaml names exactly the SAP
writes the shipped packs call.
"""

from __future__ import annotations

import importlib.util
import json

import pytest
import yaml
from bo_sap_helper import UC
from business_operations import names, validate_packs
from sap_layer import names as sap_names
from test_business_operations_packs import _known

from sap_kit import names as core_names

SHIPPED = UC / "packs"
PACK_IDS = sorted(p.parent.name for p in SHIPPED.glob("[!_]*/pack.json"))

_spec = importlib.util.spec_from_file_location(
    "shipped_lint_sop", UC / "skills" / "owner-author-sop" / "lint_sop.py"
)
lint_sop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint_sop)


@pytest.mark.parametrize("pack_id", PACK_IDS)
def test_a_shipped_pack_validates_lints_and_has_unique_eval_ids(pack_id):
    errors = [e for e in validate_packs.validate(_known(), SHIPPED) if pack_id in e]
    assert errors == [], f"packs/{pack_id} would fail the synth"
    pack = json.loads((SHIPPED / pack_id / "pack.json").read_text())
    for sop in sorted((SHIPPED / pack_id / "sops").glob("*.txt")):
        found = lint_sop.problems(sop.read_text(encoding="utf-8"), sop.name, pack)
        assert found == [], f"packs/{pack_id}/sops/{sop.name}: lint_sop.py fails it"
    evals = SHIPPED / pack_id / "evals.json"
    if evals.is_file():
        ids = [c["test_id"] for c in json.loads(evals.read_text())]
        assert ids and len(ids) == len(set(ids)), (
            f"{evals}: empty, or a test_id repeats"
        )


def _shipped_writes() -> dict[str, set[str]]:
    """{system: write operations} the shipped packs' gateway_tools call."""
    by_tool = {t: op for op, t in sap_names.WRITE_TOOLS.items()}
    used: dict[str, set[str]] = {}
    for pack_id in PACK_IDS:
        pack = json.loads((SHIPPED / pack_id / "pack.json").read_text())
        for tool in pack["gateway_tools"]:
            target, _, bare = tool.partition(core_names.TOOL_SEPARATOR)
            if target.startswith(sap_names.TARGET_PREFIX) and bare in by_tool:
                system = target.removeprefix(sap_names.TARGET_PREFIX)
                used.setdefault(system, set()).add(by_tool[bare])
    return used


def test_the_example_names_exactly_the_writes_the_shipped_packs_use():
    """No `write: "*"` in shipped config: the example and the fixtures that copy it name
    each system's write operations, and the example's are the ones the packs call."""
    configs = [
        UC / "platform.example.yaml",
        *(UC / "fixtures" / "contract").glob("*.yaml"),
    ]
    for path in configs:
        row = (
            ((yaml.safe_load(path.read_text()).get("layers") or {}).get("sap") or {})
            .get("access", {})
            .get(names.NAME)
        )
        if row is not None:
            assert row.get("write", {}) != "*", (
                f"{path.name}: name each write operation"
            )
    row = yaml.safe_load((UC / "platform.example.yaml").read_text())["layers"]["sap"]
    write = row["access"][names.NAME].get("write") or {}
    used = _shipped_writes()
    assert {s: set(ops) for s, ops in write.items()} == used, (
        f"edit platform.example.yaml: layers.sap.access.{names.NAME}.write must name "
        f"exactly the SAP writes the shipped packs' gateway_tools call, "
        f"{ {s: sorted(ops) for s, ops in used.items()} }"
    )
