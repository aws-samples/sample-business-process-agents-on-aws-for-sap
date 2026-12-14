# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The business-operations run checks (its interceptor check) and its Cedar statements.

run_checks.decide is pure, so its table is tested directly; check() is tested with its
reads stubbed. The Cedar statements are synthesized against a stand-in target.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import sys
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[3]
UC = REPO / "use-cases" / "business-operations"
sys.path.insert(0, str(UC))

import business_operations_check as check_module
from bo_sap_helper import PACKS as FIXTURE_PACKS
from business_operations import cedar, names, policies
from business_operations_check import run_checks
from sap_layer import names as sap_names

from sap_kit import proposal, run_grant

CASE = names.CASE_TARGET
SAP = sap_names.sap_target("s4")
NOW = 1_000
NONCE = "the-invokers-nonce"


def _grant(**kw) -> run_checks.Grant:
    return run_checks.Grant(
        **{
            "run_id": "run-1",
            "client_id": "agent",
            "case_id": "case-1",
            "packs": None,
            "expires_at": NOW + 60,
            "secret_sha256": hashlib.sha256(NONCE.encode()).hexdigest(),
            **kw,
        }
    )


KEY = {"SupplierInvoice": "5100004416", "FiscalYear": "2026"}
CASE_DOCUMENT_CHECK = {"SupplierInvoice": "SupplierInvoice", "FiscalYear": "FiscalYear"}
DEFAULT_CASE = run_checks.Case("ap", "10", "USD", KEY)


def _lookups(
    grant=None,
    *,
    limit=None,
    case=DEFAULT_CASE,
    pack="ap",
    pt=None,
    document_check=CASE_DOCUMENT_CHECK,
    amount_field=None,
    systems=None,
    spend=lambda grant: True,
):
    def case_document_check(p):
        if isinstance(document_check, Exception):
            raise document_check
        return document_check

    return run_checks.Lookups(
        grant=lambda run_id: grant,
        limit=lambda p: limit,
        any_limit_declared=lambda: limit is not None,
        case=lambda c: case,
        case_pack=lambda c: pack,
        process_type_pack=lambda t: pt,
        case_document_check=case_document_check,
        amount_field=lambda p: amount_field,
        # None: a pack that names no system, which limits nothing.
        pack_system=lambda p: (systems or {}).get(p),
        spend=spend,
    )


def _no_read(*_):
    raise AssertionError("read on a call decided without it")


NO_READS = run_checks.Lookups(*[_no_read] * 8)


def decide(
    tool,
    *,
    args=None,
    client="agent",
    run_id="run-1",
    secret=NONCE,
    lookups=None,
    app=None,
    sap_callers=("agent", "mcp"),
    agent_callers=(),
    knowledge_callers=(),
):
    return run_checks.decide(
        tool=tool,
        arguments={"case_id": "case-1"} if args is None else args,
        client_id=lambda: client,
        run_id=run_id,
        grant_secret=secret,
        app_id=lambda: client if app is None else app,
        sap_callers=lambda: frozenset(sap_callers),
        agent_callers=lambda: frozenset(agent_callers),
        knowledge_callers=lambda: frozenset(knowledge_callers),
        now=NOW,
        lookups=lookups or _lookups(_grant()),
    )


# ── What is gated at all, decided with no reads ──


@pytest.mark.parametrize(
    "tool",
    [
        f"{SAP}___odata_read",
        f"{SAP}___get_metadata",
        f"{names.KNOWLEDGE_TARGET}___search_sap_api_docs",
        # A SAP write tool name on a target that is not a SAP target is not a SAP write.
        f"{CASE}___odata_create",
    ],
)
def test_ungated_tools_pass_without_a_read(tool):
    assert decide(tool, run_id=None, lookups=NO_READS) is None


def test_odata_delete_is_the_sap_layers_to_refuse():
    # The SAP layer's check refuses it for every caller; the run checks do not gate it.
    assert decide(f"{SAP}___odata_delete", lookups=NO_READS) is None


def test_another_use_cases_sap_calls_pass_untouched():
    # The SAP layer already held that caller to its own use case's claim.
    for name in ("odata_update", "odata_create"):
        assert (
            decide(f"{SAP}___{name}", app="other-app", run_id=None, lookups=NO_READS)
            is None
        )
    # A person's token: the run grant names the person, the claim names the app client.
    assert (
        decide(f"{SAP}___odata_update", client="user:1", app="agent", run_id=None)
        == run_checks.NO_RUN
    )


def test_the_constants_the_check_copies_match_names():
    # The check is bundled into the interceptor alone, so it cannot import names.
    assert run_checks.SAP_TARGET_PREFIX == sap_names.TARGET_PREFIX
    assert run_checks.LEGACY_SAP_TARGET_PREFIX == sap_names.LEGACY_TARGET_PREFIX


def test_a_write_on_the_old_target_name_is_gated_while_it_is_renamed():
    tool = f"{run_checks.LEGACY_SAP_TARGET_PREFIX}s4___odata_update"
    assert decide(tool, run_id=None) == run_checks.NO_RUN
    assert run_checks.SAP_WRITE_TOOLS == frozenset(sap_names.SAP_WRITE_TOOLS)


# ── The run grant ──


@pytest.mark.parametrize(
    "tool",
    [
        f"{SAP}___odata_create",
        f"{CASE}___update_case_state",
        f"{CASE}___get_case_state",
    ],
)
def test_no_run_header_is_refused(tool):
    assert decide(tool, run_id=None) == run_checks.NO_RUN


@pytest.mark.parametrize(
    "grant",
    [None, _grant(client_id="someone-else"), _grant(expires_at=NOW)],
    ids=["absent", "other-client", "expired"],
)
def test_a_grant_must_exist_be_this_clients_and_be_live(grant):
    assert (
        decide(f"{CASE}___update_case_state", lookups=_lookups(grant))
        == run_checks.NO_RUN
    )


def test_a_valid_grant_passes_a_case_tool():
    assert decide(f"{CASE}___update_case_state") is None


@pytest.mark.parametrize(
    "secret,grant",
    [
        (None, _grant(client_id="user:1")),
        ("guessed", _grant(client_id="user:1")),
        # A grant the invoker wrote no secret for matches nothing, not everything.
        ("", _grant(client_id="user:1", secret_sha256="")),
        (NONCE, _grant(client_id="user:1", secret_sha256="")),
    ],
    ids=["run-id-only", "wrong-secret", "both-empty", "grant-without-one"],
)
def test_the_run_id_alone_does_not_use_a_grant(secret, grant):
    # Under direct mode with on-behalf-of SAP the person's own token is the grant's
    # caller key, and POST /runs hands them the run id: only the secret stops them.
    for tool in (f"{CASE}___update_case_state", f"{SAP}___odata_update"):
        # app: the app client, which the SAP claim names.
        assert (
            decide(
                tool,
                client="user:1",
                app="agent",
                secret=secret,
                lookups=_lookups(grant),
            )
            == run_checks.NO_RUN
        )
    # The same grant with its secret passes.
    ok = _lookups(_grant(client_id="user:1"))
    assert decide(f"{CASE}___update_case_state", client="user:1", lookups=ok) is None


# ── Rehearsal ──


@pytest.mark.parametrize(
    "tool",
    [
        f"{SAP}___odata_function_import",
        f"{SAP}___odata_update",
        f"{CASE}___update_case_state",
        f"{names.NOTIFICATION_TARGET}___send_notification",
    ],
)
def test_a_rehearsal_cannot_leave_a_mark(tool):
    lookups = _lookups(_grant(rehearsal=True))
    assert decide(tool, lookups=lookups) == run_checks.REHEARSAL


def test_a_rehearsal_refuses_a_marking_tool_no_other_set_gates(monkeypatch):
    # Listing a tool in READ_ONLY_DENIED_TOOLS is enough: it need not also name a case.
    monkeypatch.setattr(
        run_checks,
        "READ_ONLY_DENIED_TOOLS",
        run_checks.READ_ONLY_DENIED_TOOLS | {"post_memo"},
    )
    tool = f"{names.NOTIFICATION_TARGET}___post_memo"
    assert (
        decide(tool, lookups=_lookups(_grant(rehearsal=True))) == run_checks.REHEARSAL
    )
    assert decide(tool, args={}) is None
    assert decide(tool, run_id=None) == run_checks.NO_RUN


def test_a_rehearsal_still_reads_its_case():
    lookups = _lookups(_grant(rehearsal=True))
    assert decide(f"{CASE}___get_case_state", lookups=lookups) is None


# ── A question ──


@pytest.mark.parametrize(
    "tool",
    [
        f"{SAP}___odata_function_import",
        f"{SAP}___odata_update",
        f"{SAP}___odata_create",
        f"{CASE}___update_case_state",
        f"{names.NOTIFICATION_TARGET}___send_notification",
    ],
)
def test_a_question_cannot_leave_a_mark_even_on_its_own_case(tool):
    # The grant names the case, as a Process run's would: only `ask` refuses.
    lookups = _lookups(_grant(ask=True))
    assert decide(tool, lookups=lookups) == run_checks.ASKING
    assert "Process" in run_checks.ASKING and "decision" in run_checks.ASKING


def test_a_question_still_reads_its_case_and_sap():
    lookups = _lookups(_grant(ask=True))
    assert decide(f"{CASE}___get_case_state", lookups=lookups) is None
    assert decide(f"{SAP}___odata_read", lookups=lookups) is None


def test_an_approval_does_not_lift_a_questions_refusal():
    # A resume after a decision never carries `ask`; were one to, the approved write is
    # still refused.
    lookups = _lookups(_approved_grant(ask=True))
    assert (
        decide(f"{SAP}___odata_function_import", lookups=lookups) == run_checks.ASKING
    )


# ── The amount gate ──


# The write the E2E run's human approved, as the invoker puts it on the grant.
RELEASE = {
    "op": "function_import",
    "service": "API_SUPPLIERINVOICE_PROCESS_SRV",
    "entity": "Release",
    "fields": {
        "SupplierInvoice": "'5100004416'",
        "FiscalYear": "'2026'",
        "DiscountDaysHaveToBeShifted": "false",
    },
}
RELEASE_CALL = {
    "service_name": "API_SUPPLIERINVOICE_PROCESS_SRV",
    "function_name": "Release",
    "parameters": dict(RELEASE["fields"]),
    "method": "POST",
}


RELEASE_DIGEST = proposal.call_digest(
    "odata_function_import", RELEASE_CALL, key_names=[]
)


def _approved_grant(**kw) -> run_checks.Grant:
    """A grant the invoker minted on resuming the approved Release."""
    return _grant(**{"digest": RELEASE_DIGEST, "target": SAP, **kw})


def _approved(**kw):
    return decide(
        kw.get("tool", f"{SAP}___odata_function_import"),
        args=kw.get("args", RELEASE_CALL),
        lookups=_lookups(
            kw.get("grant") or _approved_grant(),
            limit=Decimal(5),
            spend=kw.get("spend", lambda grant: True),
        ),
    )


def _write(**kw):
    return decide(f"{SAP}___odata_function_import", args=RELEASE_CALL, **kw)


def test_amount_over_the_limit_is_refused_without_approval():
    over = _lookups(_grant(), limit=Decimal(5))
    reason = _write(lookups=over)
    assert "over the 5 USD" in reason
    # The model is told to make the call again; the agent then pauses it for people.
    assert reason.endswith(run_checks.APPROVAL_NEEDED)
    # A digest with no target, or a target with no digest, lifts nothing.
    for half in (_grant(digest=RELEASE_DIGEST), _grant(target=SAP)):
        assert "over the 5 USD" in _approved(grant=half)


def test_an_approval_lifts_the_gate_for_the_approved_write_only():
    spent = []
    assert _approved(spend=lambda grant: spent.append(grant.run_id) or True) is None
    assert spent == ["run-1"]  # marked as it goes through
    # The agent's hook never proposes a call the kit's proposal cannot describe, so
    # parameters sent as a JSON string, or a boolean, are never the approved write.
    as_text = {**RELEASE_CALL, "parameters": json.dumps(RELEASE["fields"])}
    assert "not the write people approved" in _approved(args=as_text)
    flag = {**RELEASE["fields"], "DiscountDaysHaveToBeShifted": False}
    assert "not the write people approved" in _approved(
        args={**RELEASE_CALL, "parameters": flag}
    )


def test_an_approval_for_one_method_is_not_spent_by_another():
    # The digest binds the function import's method: approved as a POST, the same call
    # as a GET (or naming no method) is another write.
    for method in ("GET", None):
        call = {**RELEASE_CALL, "method": method}
        assert "not the write people approved" in _approved(args=call)


def test_an_approved_write_goes_through_once():
    # Spent: a replay, a retry or a second call with the same grant falls to the gate.
    reason = _approved(grant=_approved_grant(spent=True))
    assert "not the write people approved" in reason
    # Two calls racing: the one whose mark fails is refused, whatever the gate says.
    assert _approved(spend=lambda grant: False) == run_checks.SPENT
    raced = _lookups(_approved_grant(), limit=None, spend=lambda grant: False)
    assert _write(lookups=raced) == run_checks.SPENT


def test_a_mark_that_cannot_be_written_refuses():
    def unwritable(grant):
        raise RuntimeError("throttled")

    with pytest.raises(RuntimeError):
        _approved(spend=unwritable)


def test_an_approval_pins_its_sap_system():
    other = sap_names.sap_target("ecc")
    reason = _approved(grant=_approved_grant(target=other))
    assert "not the write people approved" in reason


_NOT_APPROVED = "not the write people approved"
_OTHER_DOCUMENT = "only its own case's document"


@pytest.mark.parametrize(
    "args,expected",
    [
        (
            {
                **RELEASE_CALL,
                "parameters": {
                    **RELEASE["fields"],
                    "DiscountDaysHaveToBeShifted": "true",
                },
            },
            _NOT_APPROVED,
        ),
        (
            {**RELEASE_CALL, "parameters": {**RELEASE["fields"], "Extra": "x"}},
            _NOT_APPROVED,
        ),
        ({**RELEASE_CALL, "function_name": "Post"}, _NOT_APPROVED),
        ({**RELEASE_CALL, "service_name": "API_OTHER_SRV"}, _NOT_APPROVED),
        (
            {**RELEASE_CALL, "parameters": {**RELEASE["fields"], "to_Item": [{}]}},
            _NOT_APPROVED,
        ),
        # The case document check refuses these first: they are not this case's document at all.
        (
            {
                **RELEASE_CALL,
                "parameters": {**RELEASE["fields"], "SupplierInvoice": "'1'"},
            },
            _OTHER_DOCUMENT,
        ),
        (
            {**RELEASE_CALL, "parameters": {"SupplierInvoice": "'5100004416'"}},
            "names no FiscalYear",
        ),
        ({**RELEASE_CALL, "parameters": "not json"}, "names no"),
    ],
    ids=[
        "other-value",
        "extra-field",
        "other-function",
        "other-service",
        "nested",
        "other-document",
        "missing-field",
        "unparseable",
    ],
)
def test_a_write_other_than_the_approved_one_is_refused_over_the_limit(args, expected):
    assert expected in _approved(args=args)


def test_an_approval_does_not_carry_across_ops():
    update = {
        "service_name": "API_SUPPLIERINVOICE_PROCESS_SRV",
        "entity_set": "Release",
        "identifier_fields": {},
        "payload": dict(RELEASE["fields"]),
    }
    reason = _approved(tool=f"{SAP}___odata_update", args=update)
    assert "not the write people approved" in reason


def test_an_approval_does_not_carry_to_another_record():
    def update(key):
        return {
            "service_name": "API_SUPPLIERINVOICE_PROCESS_SRV",
            "entity_set": "A_SupplierInvoice",
            "identifier_fields": {"SupplierInvoice": key, "FiscalYear": "2026"},
            "payload": {"PaymentBlockingReason": ""},
        }

    digest = proposal.call_digest(
        "odata_update",
        update("5100004416"),
        key_names=["SupplierInvoice", "FiscalYear"],
    )
    grant = _grant(digest=digest, target=SAP)
    call = f"{SAP}___odata_update"
    lookups = _lookups(grant, limit=Decimal(5))
    assert decide(call, args=update("5100004416"), lookups=lookups) is None
    # The case document check names another record first; with a looser check the
    # digest still binds the key.
    loose = _lookups(
        grant, limit=Decimal(5), document_check={"FiscalYear": "FiscalYear"}
    )
    reason = decide(call, args=update("5100009999"), lookups=loose)
    assert "not the write people approved" in reason


@pytest.mark.parametrize(
    "case,expected",
    [
        (None, "could not be read"),
        (run_checks.Case("ap", "", "USD", KEY), "no readable amount"),
        (run_checks.Case("ap", "NaN", "USD", KEY), "no readable amount"),
        (run_checks.Case("ap", "1", "EUR", KEY), "cannot be compared"),
        (run_checks.Case("ap", "1", "", KEY), "cannot be compared"),
        (run_checks.Case("ap", "5", "USD", KEY), None),
    ],
)
def test_amount_gate_refuses_on_doubt(case, expected):
    reason = _write(lookups=_lookups(_grant(), limit=Decimal(5), case=case))
    assert reason is None if expected is None else expected in reason


def test_the_amount_gate_compares_in_the_packs_limit_currency():
    eur_limits = {
        **_lookups(_grant(), limit=Decimal(5)).__dict__,
        "limit_currency": lambda p: "EUR",
    }
    for case, expected in (
        (run_checks.Case("ap", "5", "EUR", KEY), None),
        (run_checks.Case("ap", "6", "EUR", KEY), "over the 5 EUR"),
        (run_checks.Case("ap", "1", "USD", KEY), "approval limit is in EUR"),
    ):
        lookups = run_checks.Lookups(**{**eur_limits, "case": lambda c, k=case: k})
        reason = _write(lookups=lookups)
        assert reason is None if expected is None else expected in reason
    # Another currency is not a dead end: retried, the call waits for people's approval.
    assert reason.endswith(run_checks.APPROVAL_NEEDED)


def test_a_pushed_case_amount_never_lifts_the_limit():
    pushed = run_checks.Case("ap", "1", "USD", KEY, pushed=True)
    reason = _write(lookups=_lookups(_grant(), limit=Decimal(5), case=pushed))
    assert "records a sender pushed" in reason
    assert reason.endswith(run_checks.APPROVAL_NEEDED)
    # The approved write still goes through: people read the document, and the
    # proposal asked as many of them as a pushed case needs.
    approved = _approved_grant()
    assert _write(lookups=_lookups(approved, limit=Decimal(5), case=pushed)) is None
    # A pack with no limit has no amount gate to lift.
    assert _write(lookups=_lookups(_grant(), limit=None, case=pushed)) is None


def test_no_limit_declared_anywhere_passes_a_sap_write():
    assert _write() is None


# ── The write is on the case's own document ──


@pytest.mark.parametrize(
    "parameters,expected",
    [
        (
            {"SupplierInvoice": "'5100004417'", "FiscalYear": "'2026'"},
            "SupplierInvoice 5100004417",
        ),
        (
            {"SupplierInvoice": "'5100004416'", "FiscalYear": "'2025'"},
            "FiscalYear 2025",
        ),
        ({"FiscalYear": "'2026'"}, "names no SupplierInvoice"),
    ],
    ids=["other-invoice", "other-year", "unnamed"],
)
def test_a_write_on_another_document_is_refused(parameters, expected):
    reason = decide(
        f"{SAP}___odata_function_import",
        args={**RELEASE_CALL, "parameters": parameters},
    )
    assert expected in reason
    if "names no" not in reason:
        assert "only its own case's document" in reason


def test_a_checked_value_matches_as_sap_compares_it():
    # Quotes, leading zeros and a JSON string are the same document.
    as_text = json.dumps({"SupplierInvoice": "'05100004416'", "FiscalYear": 2026})
    assert _write() is None
    assert (
        decide(
            f"{SAP}___odata_function_import",
            args={**RELEASE_CALL, "parameters": as_text},
        )
        is None
    )


def test_every_copy_of_a_checked_field_must_match():
    update = {
        "service_name": "API_SUPPLIERINVOICE_PROCESS_SRV",
        "entity_set": "A_SupplierInvoice",
        "identifier_fields": {"SupplierInvoice": "5100004416", "FiscalYear": "2026"},
        "payload": {"SupplierInvoice": "5100009999", "PaymentBlockingReason": ""},
    }
    assert "SupplierInvoice 5100009999" in decide(f"{SAP}___odata_update", args=update)
    update["payload"] = {"PaymentBlockingReason": ""}
    assert decide(f"{SAP}___odata_update", args=update) is None


@pytest.mark.parametrize(
    "lookups,expected",
    [
        (_lookups(_grant(), document_check=None), "declares no case_document_check"),
        (_lookups(_grant(), document_check={}), "declares no case_document_check"),
        (_lookups(_grant(), document_check=ValueError("x")), "is unreadable"),
        (_lookups(_grant(case_id=None)), "names no case"),
        (_lookups(_grant(), case=None), "could not be read"),
        (
            _lookups(
                _grant(), case=run_checks.Case("ap", "1", "USD", {"FiscalYear": "2026"})
            ),
            "has no SupplierInvoice",
        ),
    ],
    ids=[
        "undeclared",
        "empty",
        "unreadable",
        "no-case",
        "unreadable-case",
        "keyless-case",
    ],
)
def test_a_write_the_case_document_check_cannot_match_is_refused(lookups, expected):
    assert expected in _write(lookups=lookups)


def test_a_rule_form_case_document_check_covers_only_the_writes_it_names():
    invoice = "API_SUPPLIERINVOICE_PROCESS_SRV"
    rules = [
        {"service": invoice, "entities": ["Release"], "params": CASE_DOCUMENT_CHECK},
        # A second document of the same case, keyed by one field only.
        {
            "service": "API_OTHER_SRV",
            "params": {"FiscalYear": "FiscalYear"},
            "amount_field": "Amount",
        },
    ]
    lookups = _lookups(_grant(), document_check=rules)
    assert _write(lookups=lookups) is None
    post = {**RELEASE_CALL, "function_name": "Post"}
    reason = decide(f"{SAP}___odata_function_import", args=post, lookups=lookups)
    assert "no case_document_check rule" in reason and "Post" in reason
    other = {
        "service_name": "API_OTHER_SRV",
        "entity_set": "A_Other",
        "identifier_fields": {"FiscalYear": "2026"},
        "payload": {"Status": "X"},
    }
    # The rule's amount_field holds its creates and updates, and only its.
    assert "names no Amount" in decide(
        f"{SAP}___odata_update", args=other, lookups=lookups
    )
    other["payload"] = {"Status": "X", "Amount": "5"}
    assert decide(f"{SAP}___odata_update", args=other, lookups=lookups) is None
    # A rule that maps nothing ties a write to nothing, so it is refused.
    empty = _lookups(_grant(), document_check=[{"service": invoice, "params": {}}])
    assert "checks no parameter" in _write(lookups=empty)


def test_an_approval_does_not_lift_the_case_document_check():
    grant = _approved_grant()
    other = run_checks.Case("ap", "1", "USD", {**KEY, "SupplierInvoice": "1"})
    reason = _write(lookups=_lookups(grant, limit=Decimal(5), case=other))
    assert "only its own case's document" in reason


# ── Pack scope ──


def test_a_case_outside_the_grants_packs_is_refused():
    lookups = _lookups(_grant(packs=frozenset({"ar"})), pack="ap")
    assert "not in a use case" in decide(f"{CASE}___get_case_state", lookups=lookups)
    inside = _lookups(_grant(packs=frozenset({"ap"})), pack="ap")
    assert decide(f"{CASE}___get_case_state", lookups=inside) is None


def test_a_process_type_outside_the_grants_packs_is_refused():
    tool = f"{names.AGENT_KNOWLEDGE_TARGET}___get_precedent"
    lookups = _lookups(_grant(packs=frozenset({"ap"})), pt=None)
    assert "process type" in decide(tool, args={"process_type": "x"}, lookups=lookups)


def test_a_sop_search_outside_the_grants_packs_is_refused():
    tool = f"{names.KNOWLEDGE_TARGET}___search_sap_sops"
    assert decide(tool, run_id=None) == run_checks.NO_RUN
    lookups = _lookups(_grant(packs=frozenset({"ap"})))
    assert "pack 'ar'" in decide(tool, args={"pack_id": "ar"}, lookups=lookups)
    assert decide(tool, args={"pack_id": "ap"}, lookups=lookups) is None
    assert decide(tool, args={"pack_id": "ar"}) is None  # a grant naming no packs


def test_load_sop_is_held_to_the_grants_packs():
    tool = f"{names.SOPS_TARGET}___load_sop"
    assert decide(tool, run_id=None) == run_checks.NO_RUN
    inside = _lookups(_grant(packs=frozenset({"ap"})), pt="ap")
    assert decide(tool, args={"process_type": "x"}, lookups=inside) is None
    outside = _lookups(_grant(packs=frozenset({"ar"})), pt="ap")
    assert "process type 'x'" in decide(
        tool, args={"process_type": "x"}, lookups=outside
    )


# ── check(): the reads ──


def _bearer(client_id: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"client_id": client_id}).encode())
    return f"Bearer h.{payload.decode().rstrip('=')}.s"


@pytest.fixture
def reads(monkeypatch):
    monkeypatch.setattr(check_module, "_config", lambda: {"sap_callers": ["agent"]})
    grants = {}
    monkeypatch.setattr(
        check_module,
        "_LOOKUPS",
        run_checks.Lookups(
            grant=grants.get,
            limit=lambda p: None,
            any_limit_declared=lambda: False,
            case=lambda c: None,
            case_pack=lambda c: None,
            process_type_pack=lambda t: None,
            case_document_check=lambda p: None,
        ),
    )
    return grants


def test_check_reads_the_client_and_run_from_the_headers(reads):
    body = {"params": {"name": f"{CASE}___update_case_state", "arguments": {}}}
    refused = check_module.check(body, {"Authorization": _bearer("agent")})
    assert (
        refused.startswith(run_checks.NO_RUN)
        and "retrying will not change it" in refused
    )
    reads["run-1"] = _grant(expires_at=2**40)
    headers = {"Authorization": _bearer("agent"), "X-Audit-Correlation-Id": "run-1"}
    assert check_module.check(body, headers).startswith(run_checks.NO_RUN)
    headers["X-Business-Operations-Run-Grant"] = NONCE
    assert check_module.check(body, headers) is None


def test_check_names_the_run_it_saw_and_nothing_else(reads, caplog):
    """The interceptor's verdict line names no run; this line, same invocation, does."""
    body = {"params": {"name": f"{CASE}___update_case_state", "arguments": {}}}
    headers = {"Authorization": _bearer("agent"), "X-Audit-Correlation-Id": "run-1"}
    with caplog.at_level("INFO"):
        check_module.check(body, {**headers, "X-Business-Operations-Run-Grant": NONCE})
        check_module.check(body, {"Authorization": _bearer("agent")})
    # A refusal adds the alarm's marker, which names nothing: no run, client or tool.
    markers = {check_module.REFUSED_BY_AGENT, check_module.REFUSED_BY_OTHER}
    lines = [r.getMessage() for r in caplog.records]
    assert [m for m in lines if m not in markers] == [
        'interceptor run {"run_id": "run-1"}'
    ]


def test_check_raises_on_a_malformed_token(reads):
    # The interceptor turns a raise into a refusal for this use case's targets.
    reads["run-1"] = _grant(expires_at=2**40)
    body = {"params": {"name": f"{CASE}___get_case_state"}}
    headers = {"Authorization": "Bearer not-a-jwt", "X-Audit-Correlation-Id": "run-1"}
    with pytest.raises(IndexError):
        check_module.check(body, headers)


# How GetParameterHistory names a stack deploy's write (layers/sap/tests/test_sap_layer.py).
CFN_EXEC_ROLE = (
    "arn:aws:iam::111111111111:role/cdk-hnb659fds-cfn-exec-role-111111111111-us-west-2"
)
CLOUDFORMATION = (
    "arn:aws:sts::111111111111:assumed-role/"
    "cdk-hnb659fds-cfn-exec-role-111111111111-us-west-2/AWSCloudFormation"
)
RUN_CHECKS = "/p/e/use-cases/business-operations/run-checks"


class _History:
    """get_parameter_history for the run checks parameter: a list of (writer, value)
    versions, oldest first, served one per page; or the error it raises."""

    def __init__(self, versions):
        self.versions = versions
        self.calls = 0

    def get_parameter_history(self, Name, MaxResults, NextToken=None):
        assert Name == RUN_CHECKS
        self.calls += 1
        if isinstance(self.versions, Exception):
            raise self.versions
        i = int(NextToken or 0)
        writer, value = self.versions[i]
        page = {
            "Parameters": [
                {
                    "Version": i + 1,
                    "Value": json.dumps(value),
                    "LastModifiedUser": writer,
                }
            ]
        }
        if i + 1 < len(self.versions):
            page["NextToken"] = str(i + 1)
        return page


@pytest.fixture
def history(monkeypatch):
    monkeypatch.setenv("SSM_PREFIX", "/p/e")
    monkeypatch.setenv("CFN_EXEC_ROLE_ARN", CFN_EXEC_ROLE)
    monkeypatch.setattr(check_module, "_settings", None)
    ssm = _History([(CLOUDFORMATION, {"sap_callers": ["agent"]})])
    monkeypatch.setattr(check_module, "_client", lambda service: ssm)
    return ssm


def _sap_write() -> str | None:
    body = {"params": {"name": f"{SAP}___odata_update", "arguments": {}}}
    return check_module.check(body, {"Authorization": _bearer("agent")})


def test_settings_cloudformation_wrote_are_trusted(history):
    assert check_module._config() == {"sap_callers": ["agent"]}
    # The settings name this caller, so its write meets the run checks: settings that name
    # no stop parameter refuse it as a stop standing.
    assert _sap_write().startswith(run_checks.STOPPED)


def test_settings_written_after_cloudformation_refuse_every_gated_call(
    history, monkeypatch
):
    # `sap_callers: []` would let this use case's SAP writes skip the grant. The SAP
    # claim still names this app, so the write is held: the stop read needs the settings,
    # which raise, with or without a run.
    history.versions.append(
        ("arn:aws:sts::111111111111:assumed-role/Admin/someone", {"sap_callers": []})
    )
    monkeypatch.setattr(check_module, "_claim_callers", lambda: frozenset({"agent"}))
    with pytest.raises(check_module.trusted.Untrusted, match="last written by"):
        _sap_write()
    body = {"params": {"name": f"{SAP}___odata_update", "arguments": {}}}
    headers = {"Authorization": _bearer("agent"), check_module.RUN_ID_HEADER: "run-1"}
    with pytest.raises(check_module.trusted.Untrusted, match="last written by"):
        check_module.check(body, headers)


def test_untrusted_settings_refuse_only_this_use_cases_apps(history, monkeypatch):
    # Tenancy rule 3: this check also runs for other use cases' sap- calls, so tampered
    # settings must not stop theirs. Which apps are ours comes from the SAP claim.
    history.versions.append(
        ("arn:aws:sts::111111111111:assumed-role/Admin/someone", {"sap_callers": []})
    )
    monkeypatch.setattr(check_module, "_claim_callers", lambda: frozenset({"agent"}))
    body = {"params": {"name": f"{SAP}___odata_create", "arguments": {}}}
    assert check_module.check(body, {"Authorization": _bearer("other-app")}) is None
    with pytest.raises(check_module.trusted.Untrusted):
        check_module.check(
            body,
            {"Authorization": _bearer("agent"), check_module.RUN_ID_HEADER: "run-1"},
        )


def test_unreadable_settings_history_refuses(history):
    history.versions = RuntimeError("AccessDeniedException")
    with pytest.raises(RuntimeError):
        _sap_write()


def test_settings_are_kept_for_the_ttl_and_a_refusal_is_not(history, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(check_module.time, "monotonic", lambda: clock[0])
    good = history.versions[0]
    assert check_module._config() == {"sap_callers": ["agent"]}
    clock[0] += check_module.SETTINGS_TTL_SECONDS - 1
    assert check_module._config() and history.calls == 1  # within the TTL: no read
    history.versions.append(("arn:aws:iam::111111111111:user/x", {"sap_callers": []}))
    clock[0] += 1
    with pytest.raises(check_module.trusted.Untrusted):
        check_module._config()  # expired: the tampered version is seen at once
    history.versions.append(good)  # CloudFormation writes it again
    assert check_module._config() == {"sap_callers": ["agent"]}  # refusal not kept


@pytest.mark.parametrize(
    ("name", "target"),
    [
        # The SAP layer's own writer check.
        ("trusted.py", "layers/sap/sap_check/trusted.py"),
        # The run-grant mechanics the SAP use cases share.
        ("run_grant.py", "sap_kit/run_grant.py"),
        # The emergency stop's reader, the one every other path uses.
        ("emergency_stop.py", "sap_kit/emergency_stop.py"),
        # The approved write's digest, the one the agent's proposal and the invoker use.
        ("proposal.py", "sap_kit/proposal.py"),
    ],
)
def test_the_check_links_its_shared_modules(name, target):
    # Linked, not copied, and the interceptor bundle carries the file, not the link.
    from stacks.gateway_stack import GatewayStack

    link = UC / "business_operations_check" / name
    target = REPO / target
    assert link.is_symlink() and not Path(link.readlink()).is_absolute()
    assert link.resolve() == target.resolve()
    staged = Path(
        GatewayStack._bundle_extensions(
            "tools/egress_interceptor",
            [{"path": "use-cases/business-operations/business_operations_check"}],
        )
    )
    try:
        bundled = staged / "extensions" / "business_operations_check" / name
        assert not bundled.is_symlink()
        assert bundled.read_text() == target.read_text()
    finally:
        shutil.rmtree(staged)


@pytest.mark.parametrize("override, limit", [("60", 60), ("250", 100)])
def test_a_limit_override_only_lowers_the_packs_ceiling(monkeypatch, override, limit):
    # 250 over a ceiling of 100: a row left from before a version lowered the ceiling,
    # which must not widen what the agent writes without a human.
    class Table:
        def get_item(self, Key):
            assert Key == {
                "namespace": "constant#ap",
                "config_key": run_checks.LIMIT_SYMBOL,
            }
            return {"Item": {"value": override}}

    monkeypatch.setattr(
        check_module,
        "_packs",
        lambda: {"ap": {"pack": {"constants": {run_checks.LIMIT_SYMBOL: 100}}}},
    )
    monkeypatch.setattr(check_module, "_table", lambda key: Table())
    assert check_module._limit("ap") == Decimal(limit)
    assert check_module._limit("other") is None


def test_the_grant_carries_rehearsal_only_when_it_says_true(monkeypatch):
    items = {
        "r": {"run_id": "r", "client_id": "a", "expires_at": 1, "rehearsal": True},
        "s": {"run_id": "s", "client_id": "a", "expires_at": 1, "rehearsal": "yes"},
        "q": {"run_id": "q", "client_id": "a", "expires_at": 1, "ask": True},
        "t": {"run_id": "t", "client_id": "a", "expires_at": 1, "ask": "true"},
    }

    class Table:
        def get_item(self, Key, ConsistentRead):
            return {"Item": items[Key["run_id"]]}

    monkeypatch.setattr(check_module, "_table", lambda key: Table())
    assert check_module._grant("r").rehearsal is True
    assert check_module._grant("s").rehearsal is False
    assert check_module._grant("q").ask is True
    assert check_module._grant("t").ask is False
    assert check_module._grant("r").ask is False


def test_the_grant_carries_its_approved_write_and_the_check_spends_it(monkeypatch):
    row = {"run_id": "r", "client_id": "a", "expires_at": 1, "secret_sha256": "h"}
    items = {
        "r": {**row, "digest": "d", "target": SAP},
        "s": {**row, "digest": "d", "target": SAP, "spent_at": 5},
        "n": row,
    }
    updates = []

    class Table:
        def get_item(self, Key, ConsistentRead):
            return {"Item": items[Key["run_id"]]}

        def update_item(self, **kwargs):
            updates.append(kwargs)

    monkeypatch.setattr(check_module, "_table", lambda key: Table())
    grant = check_module._grant("r")
    assert (grant.digest, grant.target, grant.spent) == ("d", SAP, False)
    assert check_module._grant("s").spent is True
    assert check_module._grant("n").digest == "" and not check_module._grant("n").spent
    assert check_module._LOOKUPS.spend is check_module._spend
    assert check_module._spend(grant) is True
    (call,) = updates
    # A mark, never a delete: the grant still admits the run's reads.
    assert call["UpdateExpression"] == "SET spent_at = :t"
    assert call["ExpressionAttributeValues"][":d"] == "d"


def test_the_case_is_read_with_its_key(monkeypatch):
    class Table:
        def get_item(self, Key, ProjectionExpression, ExpressionAttributeNames):
            assert "#k" in ProjectionExpression
            assert ExpressionAttributeNames["#k"] == "key"
            return {
                "Item": {
                    "pack_id": "ap",
                    "key": KEY,
                    "attributes": {"amount": "12.5", "currency": "USD"},
                }
            }

    monkeypatch.setattr(check_module, "_table", lambda key: Table())
    assert check_module._case("c") == run_checks.Case("ap", "12.5", "USD", KEY)


def test_case_document_check_is_read_from_the_registry_and_refuses_on_doubt(
    monkeypatch,
):
    packs = {
        "ap": {"pack": {"case_document_check": CASE_DOCUMENT_CHECK}},
        "none": {"pack": {}},
        "bad": {"pack": {"case_document_check": {"SupplierInvoice": 1}}},
        "rules": {"pack": {"case_document_check": [{"service": "S", "params": {}}]}},
        "bad_rule": {"pack": {"case_document_check": [{"params": {}}]}},
    }
    monkeypatch.setattr(check_module, "_packs", lambda: packs)
    assert check_module._case_document_check("ap") == CASE_DOCUMENT_CHECK
    assert check_module._case_document_check("none") is None
    assert check_module._case_document_check("rules") == [
        {"service": "S", "params": {}}
    ]
    for bad in ("bad", "bad_rule"):
        with pytest.raises(ValueError):
            check_module._case_document_check(bad)


def test_finance_ops_checks_its_writes_against_the_case_key():
    pack = json.loads((FIXTURE_PACKS / "finance_ops" / "pack.json").read_text())
    key_fields = {k.get("name", k["field"]) for k in pack["source"]["key"]}
    assert pack["case_document_check"] == CASE_DOCUMENT_CHECK
    assert set(pack["case_document_check"].values()) <= key_fields


def test_the_registry_is_kept_for_the_ttl_and_a_failed_read_is_not(monkeypatch):
    bodies = [
        {"packs": {}},
        RuntimeError("throttled"),
        {"packs": {"ap": {}}},
        {"packs": {"ap": {}, "ar": {}}},
    ]

    class S3:
        def get_object(self, Bucket, Key, **_):
            body = bodies.pop(0)
            if isinstance(body, Exception):
                raise body
            return {"Body": SimpleNamespace(read=lambda: json.dumps(body).encode())}

    clock = [100.0]
    monkeypatch.setattr(check_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(check_module, "_client", lambda service: S3())
    monkeypatch.setattr(check_module, "_config", lambda: {"registry_bucket": "reg"})
    monkeypatch.setattr(check_module, "_registry", None)
    ttl = check_module.REGISTRY_TTL_SECONDS

    assert check_module._packs() == {}  # an empty registry is a real answer
    clock[0] += ttl - 1
    assert check_module._packs() == {}  # still within the TTL: no read
    clock[0] += 1
    with pytest.raises(RuntimeError):
        check_module._packs()  # expired, and the read fails: refused, not "empty"
    assert set(check_module._packs()) == {"ap"}  # the failure was not kept
    clock[0] += ttl
    assert set(check_module._packs()) == {"ap", "ar"}  # a later publish is seen
    assert bodies == []


def test_an_incomplete_pack_routes_no_process_type(monkeypatch):
    """So does an entry with no flag at all: a registry.json from before it was named."""
    packs = {
        "old": {"pack": {"process_type_to_sop": {"w": "s"}}},
        "draft": {
            "pack": {"process_type_to_sop": {"x": "s"}},
            "source": {"entity": "<AWAITING_SURVEY: q>"},
            "incomplete": True,
        },
        "ap": {"pack": {"process_type_to_sop": {"y": "s"}}, "incomplete": False},
    }
    monkeypatch.setattr(check_module, "_packs", lambda: packs)
    assert check_module._process_type_pack("x") is None
    assert check_module._process_type_pack("w") is None
    assert check_module._process_type_pack("y") == "ap"


def test_a_process_type_two_complete_packs_claim_routes_nowhere(monkeypatch):
    """A tie is refused rather than given to whichever pack the dict yields first; an
    incomplete claimant never takes a complete pack's type."""
    packs = {
        "ap": {
            "pack": {"process_type_to_sop": {"y": "s", "z": "s"}},
            "incomplete": False,
        },
        "rogue": {"pack": {"process_type_to_sop": {"y": "s"}}, "incomplete": False},
        "draft": {
            "pack": {"process_type_to_sop": {"z": "s"}},
            "source": {"entity": "<AWAITING_SURVEY>"},
            "incomplete": True,
        },
    }
    monkeypatch.setattr(check_module, "_packs", lambda: packs)
    assert check_module._process_type_pack("y") is None
    assert check_module._process_type_pack("z") == "ap"


# ── The tools a browser-created pack gets ──


def test_a_created_pack_gets_no_notification_and_no_sap_write():
    tools = names.created_pack_tools("s4")
    assert not [t for t in tools if t.endswith("___send_notification")]
    assert not [
        t
        for t in tools
        if t.split("___")[1] in (*sap_names.SAP_WRITE_TOOLS, "odata_delete")
    ]
    assert all(
        t.startswith((f"{names.NAME}-", sap_names.TARGET_PREFIX)) and "___" in t
        for t in tools
    )
    assert f"{SAP}___odata_read" in tools
    assert not [
        t for t in names.created_pack_tools() if t.startswith(sap_names.TARGET_PREFIX)
    ]


# ── Cedar statements ──


def test_every_statement_names_a_valid_target_prefixed_action():
    ids = [s.id for s in policies.STATEMENTS]
    assert len(ids) == len(set(ids))
    for s in policies.STATEMENTS:
        assert f'AgentCore::Action::"{s.action}"' in s.text
        assert s.action.startswith(f"{names.NAME}-")
        names.policy_name("agentcore-workshop", "dev", s.id)


def test_every_permit_names_a_scope():
    for s in policies.STATEMENTS:
        if s.text.startswith("permit"):
            assert 'principal.getTag("scope") == "uc-business-operations/' in s.text


def test_scoped_permit_text_is_unchanged():
    # The deployed read_cases and write_cases policies carry exactly this text;
    # any change is an update to a live policy.
    assert cedar.scoped_permit("t___x", "read", "arn:g") == (
        "permit(\n  principal is AgentCore::OAuthUser,\n"
        '  action == AgentCore::Action::"t___x",\n'
        '  resource == AgentCore::Gateway::"arn:g"\n)\nwhen {\n'
        '  principal.hasTag("scope") &&\n'
        '  (principal.getTag("scope") == "uc-business-operations/read" ||\n'
        '   principal.getTag("scope") like "uc-business-operations/read *" ||\n'
        '   principal.getTag("scope") like "* uc-business-operations/read" ||\n'
        '   principal.getTag("scope") like "* uc-business-operations/read *")\n'
        "};"
    )


def _synth_policies(targets: list[str], **kw) -> dict:
    import aws_cdk as cdk
    from aws_cdk import aws_bedrockagentcore as agentcore

    app = cdk.App()
    stack = cdk.Stack(
        app, "uc", env=cdk.Environment(account="111111111111", region="us-east-1")
    )
    attached = {
        t: agentcore.CfnGatewayTarget(
            stack,
            f"T{i}",
            name=t,
            gateway_identifier="g",
            target_configuration={"mcp": {}},
        )
        for i, t in enumerate(targets)
    }
    policies.create(
        stack,
        targets=attached,
        engine_id="e",
        gateway_arn="arn:g",
        project="p",
        environment="e",
        prefix="p-e",
        **kw,
    )
    return app.synth().get_stack_by_name("uc").template


def _of(template: dict, type_: str) -> dict:
    return {k: r for k, r in template["Resources"].items() if r["Type"] == type_}


def test_only_statements_on_attached_targets_are_created_one_at_a_time():
    template = _synth_policies([CASE])
    created = _of(template, "AWS::BedrockAgentCore::Policy")
    assert sorted(created) == ["Policyreadcases", "Policywritecases"]
    assert "Policyreadcases" in created["Policywritecases"]["DependsOn"]
    assert not _of(template, "AWS::IAM::Policy")


def test_mail_needs_write_and_cedar_copies_no_lambda_check():
    """One write permit, at any priority. The recipient allowlist and the PII check are
    the notification Lambda's, in every mode, so Cedar holds no forbid and grants the
    shared Gateway role nothing."""
    template = _synth_policies([names.NOTIFICATION_TARGET])
    created = _of(template, "AWS::BedrockAgentCore::Policy")
    assert sorted(created) == ["Policynotifications"]
    text = created["Policynotifications"]["Properties"]["Definition"]["Cedar"][
        "Statement"
    ]
    assert text.startswith("permit(") and "priority" not in text
    assert '== "uc-business-operations/write"' in text
    assert not any(s.text.startswith("forbid") for s in policies.STATEMENTS)
    assert not _of(template, "AWS::IAM::Policy")


def test_the_prompt_says_what_the_run_checks_do_about_odata_delete():
    prompt = (UC / "packs" / "_platform_prompt.txt").read_text()
    assert (
        "the Gateway refuses `odata_delete` for every caller, in every Cedar mode"
        in prompt
    )
    sys.path.insert(0, str(REPO / "layers" / "sap"))
    from sap_check import decide as layer

    reason = layer.decide(
        tool=f"{SAP}___odata_delete",
        settings=dict,
        claims=list,
        caller=lambda: "",
    )
    assert reason.startswith("odata_delete is not available")


def test_an_expired_registry_is_revalidated_on_its_etag(monkeypatch):
    from botocore.exceptions import ClientError

    calls = []

    class S3:
        def get_object(self, **kw):
            calls.append(kw)
            if kw.get("IfNoneMatch") == '"v1"':
                raise ClientError(
                    {
                        "Error": {"Code": "304"},
                        "ResponseMetadata": {"HTTPStatusCode": 304},
                    },
                    "GetObject",
                )
            body = json.dumps({"packs": {"ap": {}}}).encode()
            return {"Body": SimpleNamespace(read=lambda: body), "ETag": '"v1"'}

    clock = [100.0]
    monkeypatch.setattr(check_module.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(check_module, "_client", lambda service: S3())
    monkeypatch.setattr(check_module, "_config", lambda: {"registry_bucket": "reg"})
    monkeypatch.setattr(check_module, "_registry", None)
    assert set(check_module._packs()) == {"ap"}
    clock[0] += check_module.REGISTRY_TTL_SECONDS
    assert set(check_module._packs()) == {"ap"}
    assert [c.get("IfNoneMatch") for c in calls] == [None, '"v1"']
    clock[0] += check_module.REGISTRY_TTL_SECONDS - 1
    check_module._packs()
    assert len(calls) == 2, "a 304 restarts the TTL"


# ── The amount the write carries ──

UPDATE = f"{SAP}___odata_update"


def _update(amount, **kw):
    args = {
        "service_name": "API_SUPPLIERINVOICE_SRV",
        "entity_set": "A_SupplierInvoice",
        "identifier_fields": dict(KEY),
        "payload": {} if amount is None else {"InvoiceGrossAmount": amount},
    }
    lookups = _lookups(
        _grant(),
        limit=kw.pop("limit", Decimal(100)),
        case=kw.pop("case", run_checks.Case("ap", "50", "USD", KEY)),
        amount_field=kw.pop("field", "InvoiceGrossAmount"),
    )
    return decide(UPDATE, args=args, lookups=lookups, **kw)


def test_a_write_amount_within_the_case_and_the_limit_passes():
    assert _update("50") is None
    assert _update("'49.99'") is None
    assert _update(-50) is None  # a payable's sign is not its size


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        ("50.01", "more than case"),
        ("1e9", "more than case"),
        ("abc", "not a number"),
        ("NaN", "not a number"),
        ("Infinity", "not a number"),
        (None, "names no InvoiceGrossAmount"),
    ],
)
def test_a_write_amount_over_the_case_or_unreadable_is_refused(amount, expected):
    assert expected in _update(amount)


def test_a_write_amount_over_the_limit_is_refused_even_when_the_case_is_not_small():
    # The case row is 5 USD under a 1000 limit, but a write of 6 posts more than the case.
    assert "more than case" in _update("6", case=run_checks.Case("ap", "5", "USD", KEY))
    reason = _update(
        "150", case=run_checks.Case("ap", "150", "USD", KEY), limit=Decimal(100)
    )
    assert "over the 100 USD" in reason
    assert reason.endswith(run_checks.APPROVAL_NEEDED)


def test_a_write_amount_is_checked_with_no_limit_declared_anywhere():
    # No pack declares a limit: the old gate is skipped, this one still refuses.
    assert "more than case" in _update("51", limit=None)


def test_a_pack_without_the_field_behaves_as_before():
    assert _update("999999", field=None) is None
    assert _update(None, field=None) is None


def test_a_function_import_need_not_carry_the_amount_but_one_that_does_is_checked():
    lookups = _lookups(_grant(), limit=Decimal(100), amount_field="InvoiceGrossAmount")
    assert (
        decide(f"{SAP}___odata_function_import", args=RELEASE_CALL, lookups=lookups)
        is None
    )
    dear = {
        **RELEASE_CALL,
        "parameters": {**RELEASE["fields"], "InvoiceGrossAmount": "11"},
    }
    assert "more than case" in decide(
        f"{SAP}___odata_function_import", args=dear, lookups=lookups
    )


def test_an_approved_write_lifts_the_payload_amount_check_too():
    # Same rule as the case-row gate: the exact approved write is people's call.
    call = {
        **RELEASE_CALL,
        "parameters": {**RELEASE["fields"], "InvoiceGrossAmount": "900"},
    }
    digest = proposal.call_digest("odata_function_import", call, key_names=[])
    lookups = _lookups(
        _grant(digest=digest, target=SAP),
        limit=Decimal(100),
        amount_field="InvoiceGrossAmount",
    )
    assert decide(f"{SAP}___odata_function_import", args=call, lookups=lookups) is None


def test_an_unreadable_amount_field_declaration_refuses():
    lookups = _lookups(_grant())
    broken = run_checks.Lookups(
        **{
            **lookups.__dict__,
            "amount_field": lambda p: (_ for _ in ()).throw(ValueError("x")),
        }
    )
    assert "write_amount_field" in decide(
        f"{SAP}___odata_function_import", args=RELEASE_CALL, lookups=broken
    )


# ── SAP reads by the agent's client ──

READ = f"{SAP}___odata_read"


def _read(*, packs=None, systems=None, **kw):
    kw.setdefault("agent_callers", ("agent",))
    lookups = _lookups(_grant(packs=packs), systems=systems)
    return decide(READ, lookups=kw.pop("lookups", lookups), **kw)


def test_an_agent_read_needs_a_live_grant():
    assert _read(run_id=None, lookups=NO_READS) == run_checks.NO_RUN
    assert _read(secret="wrong") == run_checks.NO_RUN
    assert _read(client="other", app="agent") == run_checks.NO_RUN
    assert _read() is None


def test_an_agent_read_of_every_sap_read_tool_is_gated_but_delete_is_the_layers():
    for tool in ("odata_read", "odata_count", "get_metadata"):
        assert (
            decide(
                f"{SAP}___{tool}",
                run_id=None,
                agent_callers=("agent",),
                lookups=NO_READS,
            )
            == run_checks.NO_RUN
        )
    assert (
        decide(f"{SAP}___odata_delete", agent_callers=("agent",), lookups=NO_READS)
        is None
    )


def test_a_rehearsal_may_read():
    lookups = _lookups(_grant(rehearsal=True))
    assert decide(READ, agent_callers=("agent",), lookups=lookups) is None


def test_other_callers_reads_stay_as_they_were():
    # The operator's reader is a SAP caller but not the agent; another use case's
    # client is neither. Neither needs a grant, and neither touches a lookup.
    assert (
        decide(
            READ,
            app="mcp",
            client="mcp",
            run_id=None,
            agent_callers=("agent",),
            lookups=NO_READS,
        )
        is None
    )
    assert (
        decide(
            READ,
            app="other-app",
            run_id=None,
            agent_callers=("agent",),
            lookups=NO_READS,
        )
        is None
    )


def test_a_grant_with_packs_reads_only_their_sap_system():
    systems = {"ap": "s4"}
    assert _read(packs=frozenset({"ap"}), systems=systems) is None
    refused = _read(packs=frozenset({"ap"}), systems={"ap": "ecc"})
    assert "'s4'" in refused
    # A pack that names no system reads the only one there is.
    assert _read(packs=frozenset({"ap"}), systems={"ap": None}) is None
    two = {"ap": "ecc", "ar": "s4"}
    assert _read(packs=frozenset({"ap", "ar"}), systems=two) is None


def test_a_grant_with_packs_writes_only_their_sap_system():
    # The agent's tool filter routes by the pack's system; the run checks hold it too, so a
    # live grant on one pack cannot post to another system.
    grant = _grant(packs=frozenset({"ap"}))
    refused = _write(lookups=_lookups(grant, limit=Decimal(100), systems={"ap": "ecc"}))
    assert refused == "this run's packs do not use the SAP system 's4'"
    assert (
        _write(lookups=_lookups(grant, limit=Decimal(100), systems={"ap": "s4"}))
        is None
    )


def test_a_discovery_grant_reads_any_system_with_the_live_grant():
    assert _read(packs=frozenset()) is None
    assert _read(packs=None) is None


def test_an_unknown_pack_on_a_grant_refuses_the_read():
    def unknown(pack):
        raise ValueError(pack)

    lookups = _lookups(_grant(packs=frozenset({"ghost"})))
    lookups = run_checks.Lookups(**{**lookups.__dict__, "pack_system": unknown})
    assert "could not be read" in decide(
        READ, agent_callers=("agent",), lookups=lookups
    )


def test_check_reads_agent_callers_only_for_this_use_cases_own_callers(
    monkeypatch, reads
):
    monkeypatch.setattr(
        check_module, "_config", lambda: {"sap_callers": ["agent", "mcp"]}
    )
    body = {"params": {"name": READ, "arguments": {}}}
    # Another use case's client never reads `agent_callers`, which an older parameter
    # lacks, so its reads are untouched.
    assert check_module.check(body, {"Authorization": _bearer("other")}) is None
    # This use case's own callers do, and a parameter without it refuses (fail closed).
    for caller in ("mcp", "agent"):
        with pytest.raises(KeyError):
            check_module.check(body, {"Authorization": _bearer(caller)})
    monkeypatch.setattr(
        check_module,
        "_config",
        lambda: {"sap_callers": ["agent", "mcp"], "agent_callers": ["agent"]},
    )
    assert check_module.check(body, {"Authorization": _bearer("mcp")}) is None
    assert check_module.check(body, {"Authorization": _bearer("agent")}).startswith(
        run_checks.NO_RUN
    )


def test_business_operations_follows_the_header_convention():
    assert check_module.RUN_ID_HEADER == run_grant.RUN_ID_HEADER
    assert check_module.GRANT_HEADER == run_grant.grant_header("business-operations")


def test_another_use_cases_tool_of_the_same_name_is_not_gated():
    # The interceptor hands the check only these prefixes; the check holds to them too.
    assert run_checks.TARGET_PREFIX == f"{names.NAME}-"
    assert run_checks.SAP_TARGET_PREFIX == sap_names.TARGET_PREFIX
    assert run_checks.gated(f"{CASE}___update_case_state")
    assert not run_checks.gated("another-use-case___update_case_state")
    assert decide("another-use-case___update_case_state", run_id=None) is None


# ── Knowledge-layer reads by the agent's callers ──

KB = "kb-policies___Retrieve"
KB_ARGS = {"retrievalQuery": {"text": "payment terms"}}


def _kb(**kw):
    kw.setdefault("knowledge_callers", ("agent",))
    kw.setdefault("args", KB_ARGS)
    return decide(KB, **kw)


def test_the_knowledge_prefix_is_the_layers():
    from business_operations import gateway_run_checks

    assert run_checks.KNOWLEDGE_TARGET_PREFIX == gateway_run_checks.KNOWLEDGE_PREFIX
    layer_names = REPO / "layers/knowledge/lib/knowledge_layer/names.py"
    assert f'TARGET_PREFIX = "{run_checks.KNOWLEDGE_TARGET_PREFIX}"' in (
        layer_names.read_text()
    )


def test_an_agent_knowledge_read_needs_a_live_grant():
    assert _kb(run_id=None, lookups=NO_READS) == run_checks.NO_RUN
    assert _kb(secret="wrong") == run_checks.NO_RUN
    assert _kb(client="other", app="agent") == run_checks.NO_RUN
    assert _kb() is None
    # In every pack: a grant on one pack reads, and nothing about the pack is read.
    only_ap = _lookups(_grant(packs=frozenset({"ap"})))
    only_ap = run_checks.Lookups(**{**only_ap.__dict__, "pack_system": _no_read})
    assert _kb(lookups=only_ap) is None


def test_a_person_token_reads_documents_only_inside_its_run():
    # Direct mode with a person's token forwarded: the app client is one of the agent's
    # callers, so a signed-in person calling Retrieve from outside a run is refused.
    person = {"client": "user:oid-1", "app": "console-app"}
    callers = ("writer", "console-app")
    assert (
        _kb(**person, run_id=None, knowledge_callers=callers, lookups=NO_READS)
        == run_checks.NO_RUN
    )
    theirs = _lookups(_grant(client_id="user:oid-1"))
    assert _kb(**person, knowledge_callers=callers, lookups=theirs) is None
    # Another person's run grant is not theirs.
    other = _lookups(_grant(client_id="user:oid-2"))
    assert _kb(**person, knowledge_callers=callers, lookups=other) == run_checks.NO_RUN


@pytest.mark.parametrize("kind", ["rehearsal", "ask"])
def test_a_rehearsal_or_an_ask_turn_may_read_documents(kind):
    assert _kb(lookups=_lookups(_grant(**{kind: True}))) is None


def test_other_callers_knowledge_reads_pass_untouched():
    # Another use case's app, or the operator's reader: the knowledge layer's check
    # holds them to their own claim, and this check reads nothing for them.
    for app in ("other-app", "mcp"):
        assert _kb(app=app, client=app, run_id=None, lookups=NO_READS) is None


def test_knowledge_callers_are_read_only_for_kb_targets():
    def boom():
        raise AssertionError("knowledge_callers read")

    for tool in (READ, f"{CASE}___update_case_state", "another___Retrieve"):
        run_checks.decide(
            tool=tool,
            arguments={"case_id": "case-1"},
            client_id=lambda: "agent",
            run_id="run-1",
            grant_secret=NONCE,
            app_id=lambda: "agent",
            sap_callers=lambda: frozenset({"agent"}),
            agent_callers=lambda: frozenset({"agent"}),
            knowledge_callers=boom,
            now=NOW,
            lookups=_lookups(_grant()),
        )


def _kb_call(caller: str, **headers) -> str | None:
    body = {"params": {"name": KB, "arguments": KB_ARGS}}
    return check_module.check(body, {"Authorization": _bearer(caller), **headers})


def test_check_holds_the_agents_kb_reads_to_a_run(monkeypatch, reads):
    monkeypatch.setattr(
        check_module,
        "_config",
        lambda: {"sap_callers": ["agent", "mcp"], "agent_callers": ["agent"]},
    )
    assert _kb_call("other") is None
    assert _kb_call("mcp") is None
    assert _kb_call("agent").startswith(run_checks.NO_RUN)
    reads["run-1"] = _grant(expires_at=2**40)
    assert (
        _kb_call(
            "agent",
            **{check_module.RUN_ID_HEADER: "run-1", check_module.GRANT_HEADER: NONCE},
        )
        is None
    )


def test_untrusted_settings_refuse_only_this_use_cases_kb_calls(history, monkeypatch):
    # The check runs for every tenant's kb- calls: which apps are ours then comes from
    # this use case's knowledge claim, so another use case's reads go on.
    history.versions.append(
        ("arn:aws:sts::111111111111:assumed-role/Admin/someone", {"agent_callers": []})
    )
    asked = []

    def claim_callers(parameter=check_module.CLAIM_PARAMETER):
        asked.append(parameter)
        return frozenset({"agent"})

    monkeypatch.setattr(check_module, "_claim_callers", claim_callers)
    assert _kb_call("other-app") is None
    assert asked == [check_module.KNOWLEDGE_CLAIM_PARAMETER]
    assert _kb_call("agent").startswith(run_checks.NO_RUN)
    with pytest.raises(check_module.trusted.Untrusted):
        _kb_call("agent", **{check_module.RUN_ID_HEADER: "run-1"})


# ── The emergency stop, read by the check itself ──


def _stopped(lookups, stands=True):
    return run_checks.Lookups(**{**lookups.__dict__, "stopped": lambda: stands})


def test_an_approved_write_is_refused_while_the_stop_stands():
    grant = _approved_grant()
    lookups = _lookups(grant, limit=Decimal(5))
    call = f"{SAP}___odata_function_import"
    assert decide(call, args=RELEASE_CALL, lookups=lookups) is None
    assert (
        decide(call, args=RELEASE_CALL, lookups=_stopped(lookups)) == run_checks.STOPPED
    )


def test_the_stop_refuses_before_any_grant_is_read():
    stopped = run_checks.Lookups(**{**NO_READS.__dict__, "stopped": lambda: True})
    assert decide(f"{SAP}___odata_update", lookups=stopped) == run_checks.STOPPED


def test_the_stop_leaves_reads_and_other_use_cases_writes_alone():
    lookups = _stopped(_lookups(_grant()))
    assert decide(f"{SAP}___odata_read", args={}, lookups=lookups) is None
    other = decide(f"{SAP}___odata_update", app="other-app", lookups=lookups)
    assert other is None


@pytest.mark.parametrize(
    "settings,values,broken,stands",
    [
        ({}, {}, False, True),  # no stop named: stands
        ({"stop_parameter": "/p/stop"}, {}, False, False),  # never pulled
        ({"stop_parameter": "/p/stop"}, {"/p/stop": '{"stands": true}'}, False, True),
        ({"stop_parameter": "/p/stop"}, {"/p/stop": '{"stands": false}'}, False, False),
        ({"stop_parameter": "/p/stop"}, {"/p/stop": "not json"}, False, True),
        ({"stop_parameter": "/p/stop"}, {}, True, True),  # unreadable: stands
    ],
)
def test_the_check_reads_the_stop_fail_closed(
    monkeypatch, settings, values, broken, stands
):
    class SSM:
        def get_parameter(self, Name):
            if broken:
                raise RuntimeError("AccessDenied")
            if Name not in values:
                error = Exception("not found")
                error.response = {"Error": {"Code": "ParameterNotFound"}}
                raise error
            return {"Parameter": {"Value": values[Name]}}

    monkeypatch.setattr(check_module, "_config", lambda: settings)
    monkeypatch.setattr(check_module, "_client", lambda service: SSM())
    assert check_module._stopped() is stands
    assert check_module._LOOKUPS.stopped is check_module._stopped


def test_a_currency_the_limit_is_not_in_asks_people():
    euro = run_checks.Case("ap", "1", "EUR", KEY)
    reason = _write(lookups=_lookups(_grant(), limit=Decimal(5), case=euro))
    assert "cannot be compared" in reason
    assert reason.endswith(run_checks.APPROVAL_NEEDED)


def test_the_agent_recognises_the_checks_approval_sentence():
    """The agent asks people for a write the check refused with this sentence
    (agent/utils/approval_gate.py), so its copy there must be the same."""
    gate = (
        REPO / "use-cases/business-operations/agent/utils/approval_gate.py"
    ).read_text()
    assert f'APPROVAL_NEEDED = "{run_checks.APPROVAL_NEEDED}"' in gate
