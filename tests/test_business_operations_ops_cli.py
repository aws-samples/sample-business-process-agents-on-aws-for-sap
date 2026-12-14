# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""ops.py's front door (business_operations/ops_cli.py): every verb has a usage, `--help`
runs nothing, a typo is refused before the verb runs, and a failure is one FAIL line."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

UC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UC))

import ops


@pytest.fixture
def offline(monkeypatch):
    """No AWS and no terminal: an AWS call raises and a prompt fails."""
    monkeypatch.setitem(sys.modules, "boto3", None)
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    monkeypatch.delenv("NON_INTERACTIVE", raising=False)
    monkeypatch.delenv("OPS_TRACEBACK", raising=False)


def test_every_verb_has_a_usage_and_every_usage_a_verb():
    assert set(ops.USAGES) == set(ops.VERBS)


@pytest.mark.parametrize("verb", sorted(ops.VERBS))
def test_help_prints_the_usage_and_runs_nothing(verb, offline, capsys):
    for argv in ([verb, "--help"], [verb, "x", "-h"], ["help", verb]):
        assert ops.main(argv) == 0, argv
        out, err = capsys.readouterr()
        assert verb in out and not err, argv


def test_no_verb_lists_them_and_a_near_miss_is_named(offline, capsys):
    assert ops.main([]) == 2
    assert "trigger-mode" in capsys.readouterr().err
    assert ops.main(["--help"]) == 0
    assert "trigger-mode" in capsys.readouterr().out
    assert ops.main(["sed", "finance"]) == 2
    assert "did you mean seed?" in capsys.readouterr().err


def test_an_option_the_usage_does_not_name_is_refused_before_the_verb(
    offline, monkeypatch, capsys
):
    ran = []
    monkeypatch.setitem(ops.VERBS, "add-user", lambda args: ran.append(args) or 0)
    assert ops.main(["add-user", "a@example.com", "--admn"]) == 2
    assert "add-user takes no option --admn; did you mean --admin?" in (
        capsys.readouterr().err
    )
    assert ops.main(["add-user", "a@example.com", "--admin", "--yes"]) == 0
    assert ran == [["a@example.com", "--admin", "--yes"]]
    # bundle's grammar is its own usage, including the short -o.
    monkeypatch.setitem(ops.VERBS, "bundle", lambda args: 0)
    assert ops.main(["bundle", "export", "finance", "-o", "f.json", "--json"]) == 0
    assert ops.main(["bundle", "export", "finance", "--out", "f.json"]) == 2


@pytest.mark.parametrize("verb", ["status", "kb-sync", "mcp-config"])
def test_a_verb_that_takes_nothing_refuses_an_argument(verb, offline):
    assert ops.main([verb, "extra"]) == 2


def test_a_failure_is_one_fail_line_not_a_traceback(offline, capsys):
    assert ops.main(["status"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("FAIL: status: ") and "Traceback" not in err


def test_run_bare_it_refuses_rather_than_pick_a_deployment(
    offline, monkeypatch, capsys
):
    monkeypatch.delenv("PROJECT_NAME", raising=False)
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    env = ("PROJECT_NAME", "ENVIRONMENT")
    assert ops.main(["status"], needs_env=env) == 2
    assert "deploy.sh usecase run" in capsys.readouterr().err
    # types needs no deployment.
    monkeypatch.setitem(ops.VERBS, "types", lambda args: 0)
    assert ops.main(["types"], needs_env=env) == 0
