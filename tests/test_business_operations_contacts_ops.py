# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""`ops.py contacts`: scripted setup writes the rows the console's routes write, in the
deployment's namespace or a pack's, and refuses a bad pair before writing any."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

UC = Path(__file__).resolve().parents[3] / "use-cases" / "business-operations"


def _ops():
    if str(UC) not in sys.path:
        sys.path.insert(0, str(UC))
    spec = importlib.util.spec_from_file_location("bo_ops_contacts", UC / "ops.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Table:
    def __init__(self):
        self.rows: dict[tuple[str, str], dict] = {}

    def put_item(self, Item):
        self.rows[(Item["namespace"], Item["config_key"])] = Item

    def delete_item(self, Key):
        self.rows.pop((Key["namespace"], Key["config_key"]), None)

    def query(self, KeyConditionExpression):
        namespace = KeyConditionExpression.get_expression()["values"][1]
        return {"Items": [r for (ns, _k), r in self.rows.items() if ns == namespace]}


def _run(table, *args):
    return _ops().contacts_with(table, list(args), lambda: "arn:aws:iam::1:user/op")


def test_set_writes_the_deployments_rows_and_a_packs_own(capsys):
    table = _Table()
    assert _run(table, "set", "ap_team=ap@example.com", "tax_team=tax@example.com") == 0
    assert _run(table, "set", "ap_team=fin@example.com", "--pack", "finance_ops") == 0
    assert table.rows[("contact", "ap_team")]["value"] == "ap@example.com"
    assert table.rows[("contact", "ap_team")]["updated_by"] == "arn:aws:iam::1:user/op"
    assert table.rows[("contact#finance_ops", "ap_team")]["value"] == "fin@example.com"
    capsys.readouterr()
    assert _run(table, "get", "--pack", "finance_ops") == 0
    assert "ap_team = fin@example.com" in capsys.readouterr().out
    # `-` unsets one.
    assert _run(table, "set", "tax_team=-") == 0
    assert ("contact", "tax_team") not in table.rows


def test_a_bad_pair_writes_nothing():
    table = _Table()
    for pair in ("AP_TEAM=a@example.com", "ap_team=not-an-email", "ap_team"):
        assert _run(table, "set", "warehouse=w@example.com", pair) == 2, pair
    assert table.rows == {}
    assert _run(table, "set", "ap_team=a@example.com", "--pack", "Bad-Id") == 2
    assert _run(table, "nope") == 2
