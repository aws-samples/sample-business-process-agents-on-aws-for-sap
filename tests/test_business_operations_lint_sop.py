# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""owner-author-sop's lint: the same symbol rule as the write path, hard failures for
what the router and the run checks need, and only a warning for the headings.

The shipped SOPs are linted in test_business_operations_shipped_packs.py."""

import importlib.util
import json
import sys
from pathlib import Path

UC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UC / "api" / "layer" / "python"))
import pack_tiers

_spec = importlib.util.spec_from_file_location(
    "lint_sop", UC / "skills" / "owner-author-sop" / "lint_sop.py"
)
lint_sop = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(lint_sop)

RULE = "=" * 20
PACK = {
    "pack_id": "p",
    "constants": {"LIMIT_PCT": 5},
    "process_type_to_sop": {"t": "p/t.txt"},
}


def _sop(
    *heads: str, body: str = "1.1  The agent MUST stop above {{LIMIT_PCT}}%."
) -> str:
    sections = "\n".join(f"{RULE}\n{h}\n{RULE}\n{body}\n" for h in heads)
    return f"A PROCEDURE\nVersion 1.0\n\n{sections}\n"


def test_symbol_rule_matches_the_write_path():
    assert lint_sop.SYMBOL_RE.pattern == pack_tiers.SYMBOL_RE.pattern


def test_a_sop_with_a_version_a_must_and_declared_symbols_passes(tmp_path):
    sop = tmp_path / "t.txt"
    sop.write_text(_sop("OVERVIEW", "STEP 1: CHECK"))
    pack = tmp_path / "pack.json"
    pack.write_text(json.dumps(PACK))
    # Its own headings are advice, never a failure.
    assert lint_sop.main([str(sop), "--pack-json", str(pack)]) == 0
    assert lint_sop.advice(sop.read_text())
    assert lint_sop.advice(_sop(*lint_sop.SECTIONS)) == []


def test_no_version_no_must_and_an_undeclared_symbol_fail():
    text = _sop("PURPOSE", body="The agent stops above {{NOT_A_CONSTANT}}.")
    found = lint_sop.problems(text.replace("Version 1.0", ""), "t.txt", PACK)
    assert len(found) == 3
    assert any("Version" in f for f in found)
    assert any("NOT_A_CONSTANT" in f for f in found)


def test_an_unmapped_sop_fails():
    assert lint_sop.problems(_sop("PURPOSE"), "other.txt", PACK)
