# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""business-operations agent: the run channel a run publishes on.

The publisher is the kit's (`sap_kit/run_events.py`, linked as `agent/utils/run_events.py`),
tested in `sap_kit/tests/test_run_events.py`. This use case's own part is the channel: a case
run on its pack's channel, a run off a case on its session's.
"""

import importlib
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
UC = REPO / "use-cases" / "business-operations"
AGENT = UC / "agent"

# A minted id (`derive_case_id`): the channel is built only for a well-formed one.
CASE = "ap-h37o74x6dlu3fbr56paby7uppn"
SESSION = "0b6f3c1e-2a4d-4e8f-9c71-5d2e8a9b0c13"


def _agent_utils(*names):
    """Import agent/utils modules without leaving `utils` bound in sys.modules.

    The agent imports its helpers as the package `utils`, and scripts/ has a
    `utils` module of its own that other tests import, so the binding is held
    only for the import.
    """

    def ours():
        return [k for k in sys.modules if k == "utils" or k.startswith("utils.")]

    held = {k: sys.modules.pop(k) for k in ours()}
    sys.path.insert(0, str(AGENT))
    try:
        return [importlib.import_module(f"utils.{n}") for n in names]
    finally:
        sys.path.remove(str(AGENT))
        for k in ours():
            del sys.modules[k]
        sys.modules.update(held)


case_key, run_events = _agent_utils("case_key", "run_events")


def test_the_agent_publishes_with_the_kits_module():
    link = AGENT / "utils" / "run_events.py"
    assert link.is_symlink()
    assert link.resolve() == (REPO / "sap_kit" / "run_events.py").resolve()


def test_a_case_run_is_on_its_packs_channel():
    # The pack's short id is the middle segment: the subscribe check scopes by it.
    assert case_key.run_channel(CASE) == f"/runs/ap/{CASE}"
    assert case_key.run_channel(CASE, SESSION) == f"/runs/ap/{CASE}"


def test_a_run_off_a_case_is_on_its_sessions_channel():
    assert case_key.run_channel("", SESSION) == f"/runs/{SESSION}"
    assert case_key.run_channel("", "") == ""


@pytest.mark.parametrize(
    "session_id",
    [
        f"ap/{CASE}",  # would be the case's own channel
        "browser-session-0000000000000000000000x",  # long enough, not a UUID
        SESSION.upper(),  # a UUID the app never mints, and the subscribe check refuses
        f"{SESSION}/x",
        f" {SESSION}",
    ],
)
def test_no_channel_for_a_session_key_that_is_not_a_uuid(session_id):
    assert case_key.run_channel("", session_id) == ""


def test_the_envelope_names_the_case_as_its_key(monkeypatch):
    monkeypatch.setenv(
        "RUN_EVENTS_HTTP_DOMAIN", "abc123.appsync-api.us-east-1.amazonaws.com"
    )
    monkeypatch.delenv("RUN_EVENTS_NAMESPACE", raising=False)
    sent = []
    monkeypatch.setattr(
        run_events,
        "sigv4_publisher",
        lambda **_: lambda channel, events: sent.append((channel, events)),
    )

    publisher = run_events.publisher(case_key.run_channel(CASE), "run-1")
    publisher.publish({"type": "RUN_STARTED"})
    publisher.close(wait=True)

    ((channel, events),) = sent
    assert channel == f"/runs/ap/{CASE}"
    assert json.loads(events[0]) == {
        "key": CASE,
        "runId": "run-1",
        "seq": 1,
        "event": {"type": "RUN_STARTED"},
    }


@pytest.mark.parametrize(
    "case_id", ["not a case id", f"{CASE}/extra", f"ap/{CASE}", CASE.upper()]
)
def test_no_channel_for_a_case_id_that_is_not_one(monkeypatch, case_id):
    monkeypatch.setenv(
        "RUN_EVENTS_HTTP_DOMAIN", "abc123.appsync-api.us-east-1.amazonaws.com"
    )
    assert case_key.run_channel(case_id) == ""
    assert case_key.run_channel(case_id, SESSION) == ""
    assert run_events.publisher(case_key.run_channel(case_id), "run-1") is None
