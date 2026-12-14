# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""business-operations: its rules on the kit's proposal routes (`api/layer/python/run_hooks.py`).

The kit's approvals API (`sap_kit/runs/approvals_api.py`) asks `on_view` before it shows a
proposal, `on_deny` before a denial, `on_approve` before each approval and
`approvals_required` for the count. Each reads the case the proposal names. A reason refuses,
and a raise refuses with 503. These are the refusals the app's reply route and the ticket route made on a
case's `action_log` before decisions moved onto proposals.
"""

from __future__ import annotations

import json
from decimal import Decimal

import entitlement
import pytest
import registry
import run_hooks
from test_business_operations_api import CASE, USERS

AP_MGR = "business-operations-ap-mgr"
MAP = {"ap": {"approve_groups": [AP_MGR]}, "other": {"groups": ["other-team"]}}
PROPOSAL = {
    "proposal_id": "proposal-1",
    "subject": {"kind": "case", "id": CASE},
    "person": "starter",
}


class Cases:
    def __init__(self, item=None, fail=False):
        self.item, self.fail, self.reads = item, fail, []

    def get_item(self, **kw):
        self.reads.append(kw)
        if self.fail:
            raise RuntimeError("throttled")
        return {"Item": self.item} if self.item else {}


def _case(**extra):
    return {
        "case_id": CASE,
        "pack_id": "ap",
        "status": "processing",
        "attributes": {"amount": "1000", "currency": "USD"},
        **extra,
    }


@pytest.fixture
def hooks(monkeypatch):
    monkeypatch.setenv("ENTITLEMENT_MAP", json.dumps(MAP))
    monkeypatch.setattr(registry, "refresh_for_request", lambda: None)
    monkeypatch.setattr(run_hooks, "dual_limit", lambda pack: None)

    def use(item=None, fail=False):
        cases = Cases(item, fail)
        monkeypatch.setattr(run_hooks, "_cases_table", lambda: cases)
        return cases

    return use


def _person(*groups, sub="sub-1", **extra):
    return {"sub": sub, "groups": sorted({USERS, *groups}), **extra}


def test_an_approval_needs_the_packs_approve_groups(hooks):
    hooks(_case())
    clerk = _person(option_id="apply")
    assert run_hooks.on_approve(PROPOSAL, clerk) == run_hooks.NOT_AN_APPROVER
    assert run_hooks.on_approve(PROPOSAL, _person(AP_MGR, option_id="apply")) is None


@pytest.mark.parametrize("hook", ["on_approve", "on_deny"])
def test_a_decision_on_a_pack_the_caller_may_not_see_says_nothing_of_it(hooks, hook):
    hooks(_case(pack_id="other"))
    assert getattr(run_hooks, hook)(PROPOSAL, _person(AP_MGR)) == run_hooks.FORBIDDEN


def test_a_denial_takes_the_approvers_too(hooks):
    hooks(_case())
    assert run_hooks.on_deny(PROPOSAL, _person()) == run_hooks.NOT_AN_APPROVER
    assert run_hooks.on_deny(PROPOSAL, _person(AP_MGR)) is None


def test_a_reader_of_another_pack_cannot_read_its_proposal(hooks):
    hooks(_case(pack_id="other"))
    assert run_hooks.on_view(PROPOSAL, _person(AP_MGR)) == run_hooks.FORBIDDEN
    assert run_hooks.on_view(PROPOSAL, _person("other-team")) is None
    # Seeing is enough to read it; deciding takes the approve groups.
    hooks(_case())
    assert run_hooks.on_view(PROPOSAL, _person()) is None


@pytest.mark.parametrize("status", ["complete", "sap_updated"])
@pytest.mark.parametrize("hook", ["on_approve", "on_deny"])
def test_a_decision_on_a_settled_case_is_refused(hooks, hook, status):
    hooks(_case(status=status))
    assert getattr(run_hooks, hook)(PROPOSAL, _person(AP_MGR)) == run_hooks.SETTLED


@pytest.mark.parametrize("hook", ["on_approve", "on_deny", "on_view"])
@pytest.mark.parametrize(
    "subject",
    [None, {"kind": "session", "id": "s-1"}, {"kind": "case", "id": "not a case id"}],
)
def test_a_proposal_that_names_no_case_is_refused(hooks, hook, subject):
    cases = hooks(_case())
    proposal = {**PROPOSAL, "subject": subject}
    assert getattr(run_hooks, hook)(proposal, _person(AP_MGR)) == run_hooks.NO_CASE
    assert not cases.reads


@pytest.mark.parametrize("hook", ["on_approve", "on_deny", "on_view"])
def test_a_missing_case_is_refused(hooks, hook):
    hooks(None)
    assert getattr(run_hooks, hook)(PROPOSAL, _person(AP_MGR)) == run_hooks.NO_SUCH_CASE


@pytest.mark.parametrize(
    "hook", ["on_approve", "on_deny", "on_view", "approvals_required"]
)
def test_an_unreadable_case_raises_so_the_kit_refuses(hooks, hook):
    hooks(fail=True)
    args = (PROPOSAL,) if hook == "approvals_required" else (PROPOSAL, _person(AP_MGR))
    with pytest.raises(RuntimeError):
        getattr(run_hooks, hook)(*args)


def test_the_case_is_read_consistently_by_its_key(hooks):
    cases = hooks(_case())
    run_hooks.on_approve(PROPOSAL, _person(AP_MGR))
    (read,) = cases.reads
    assert read["Key"] == {"case_id": CASE} and read["ConsistentRead"] is True


def test_an_unreadable_entitlement_map_raises(hooks, monkeypatch):
    hooks(_case())
    monkeypatch.setenv("ENTITLEMENT_MAP", "{")
    with pytest.raises(registry.RegistryUnavailable):
        run_hooks.on_approve(PROPOSAL, _person(AP_MGR))


# ── how many people decide: approvals_required ──


@pytest.mark.parametrize(
    ("limit", "attributes", "origin", "required"),
    [
        (None, {"amount": "1000", "currency": "USD"}, None, 1),
        (Decimal(5000), {"amount": "1000", "currency": "USD"}, None, 1),
        (Decimal(500), {"amount": "1000", "currency": "USD"}, None, 2),
        # In doubt it takes two: another currency, no readable amount, a pushed case.
        (Decimal(5000), {"amount": "1000", "currency": "EUR"}, None, 2),
        (Decimal(5000), {"amount": "n/a", "currency": "USD"}, None, 2),
        (Decimal(5000), {}, None, 2),
        (Decimal(500), {"amount": "1", "currency": "USD"}, "sap-push", 2),
    ],
)
def test_a_write_over_the_dual_limit_takes_two_approvers(
    hooks, monkeypatch, limit, attributes, origin, required
):
    hooks(_case(attributes=attributes, **({"origin": origin} if origin else {})))
    monkeypatch.setattr(run_hooks, "dual_limit", lambda pack: limit)
    assert run_hooks.approvals_required(PROPOSAL) == required


@pytest.mark.parametrize(
    ("currency", "pack_currency", "required"),
    [("EUR", "EUR", 1), ("USD", "EUR", 2), ("EUR", "USD", 2)],
)
def test_the_count_compares_in_the_packs_limit_currency(
    hooks, monkeypatch, currency, pack_currency, required
):
    hooks(_case(attributes={"amount": "1000", "currency": currency}))
    monkeypatch.setattr(run_hooks, "dual_limit", lambda pack: Decimal(5000))
    monkeypatch.setattr(registry, "limit_currency", lambda pack: pack_currency)
    assert run_hooks.approvals_required(PROPOSAL) == required


def test_a_case_in_another_currency_than_the_packs_needs_a_second_approver():
    eur = {"amount": "1", "currency": "EUR"}
    assert run_hooks.needs_second_approver(500, eur)
    assert not run_hooks.needs_second_approver(500, eur, currency="EUR")
    usd = {"amount": "1", "currency": "USD"}
    assert run_hooks.needs_second_approver(500, usd, currency="EUR")


def test_the_count_reads_the_cases_own_pack(hooks, monkeypatch):
    hooks(_case(pack_id="other"))
    seen = []
    monkeypatch.setattr(run_hooks, "dual_limit", lambda pack: seen.append(pack))
    assert run_hooks.approvals_required(PROPOSAL) == 1 and seen == ["other"]


@pytest.mark.parametrize("missing", [None, "subject"])
def test_the_count_for_no_case_raises(hooks, missing):
    hooks(None)
    proposal = {**PROPOSAL, "subject": None} if missing else PROPOSAL
    with pytest.raises(LookupError):
        run_hooks.approvals_required(proposal)


def test_an_unreadable_dual_limit_raises(hooks, monkeypatch):
    hooks(_case())

    def unreadable(pack):
        raise ValueError("DUAL_APPROVAL_LIMIT_USD is not a number")

    monkeypatch.setattr(run_hooks, "dual_limit", unreadable)
    with pytest.raises(ValueError):
        run_hooks.approvals_required(PROPOSAL)


def test_the_hooks_are_those_the_kit_asks_for():
    import importlib.util
    from pathlib import Path

    kit = Path(__file__).resolve().parents[3] / "sap_kit" / "runs" / "approvals_api.py"
    source = kit.read_text()
    for name in ("on_approve", "on_deny", "on_view", "approvals_required"):
        assert f'"{name}"' in source, name
        assert callable(getattr(run_hooks, name))
    assert importlib.util.find_spec("entitlement") is not None
    assert entitlement.CallerEntitlement
