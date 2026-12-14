# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Business Operations' run hooks, for the app kit's run channel (`RUN_HOOKS=run_hooks`).

The kit's subscribe check (`sap_kit/runs/run_subscribe.py`) holds every subscriber to the
API's floor, the users group, and to the channel grammar. Then it asks `may_follow` about
`/runs/<short_id>/<case_id>` and `/runs/<short_id>/*`. `<short_id>` is a pack's, the
prefix every one of its case ids carries, so a subscriber names the pack in the path.

The kit's approvals API (`sap_kit/runs/approvals_api.py`, served by `api/proposals/`) asks
`on_view`, `on_deny` and `on_approve` about the case a proposal names, and
`approvals_required` how many people decide it. A reason refuses; a raise (an unreadable
case, registry or limit) refuses with 503, so nothing is decided on a guess.
"""

from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation

import entitlement
import registry
from case_key import to_case_key, try_normalize_case_id
from case_status import SETTLED_STATUSES

NO_CASE = "this proposal names no case"
NO_SUCH_CASE = "the case this proposal names is not found"
FORBIDDEN = "Not entitled to this pack"
NOT_AN_APPROVER = "Not entitled to decide on this case"
SETTLED = "The case is already decided"
#: Above this amount a write needs two different approvers. A pack constant, absent by
#: default; where declared, an override may lower it but never raise it.
DUAL_LIMIT_SYMBOL = "DUAL_APPROVAL_LIMIT_USD"

_cases = None


def _pack_for(short_id: str) -> str | None:
    for pack_id, entry in registry.packs().items():
        if short_id and (entry.get("source") or {}).get("short_id") == short_id:
            return pack_id
    return None


def may_follow(claims: dict, prefix: str, subject_id: str) -> bool:
    """Whether this caller may follow the pack whose short id is `prefix`.

    A case filed under another pack's short id is refused. An unreadable registry raises,
    and the kit's check refuses on a raise, so the subscription fails rather than opens.
    """
    if subject_id != "*" and not subject_id.startswith(f"{prefix}-"):
        return False
    registry.refresh_for_request()
    pack_id = _pack_for(prefix)
    caller = {"requestContext": {"authorizer": {"claims": claims}}}
    return bool(
        pack_id and entitlement.CallerEntitlement.resolve(caller).may_see(pack_id)
    )


def _cases_table():
    global _cases
    if _cases is None:
        import boto3

        _cases = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    return _cases


def _case(proposal: dict) -> dict | str:
    """The case `proposal` names, or why there is none; raises when it cannot be read."""
    subject = proposal.get("subject") or {}
    case_id = subject.get("kind") == "case" and try_normalize_case_id(subject.get("id"))
    if not case_id:
        return NO_CASE
    item = (
        _cases_table()
        .get_item(
            Key=to_case_key(case_id),
            ProjectionExpression="pack_id, #s, #a, origin",
            ExpressionAttributeNames={"#s": "status", "#a": "attributes"},
            ConsistentRead=True,
        )
        .get("Item")
    )
    return item or NO_SUCH_CASE


def _refusal(proposal: dict, person: dict, *, deciding: bool) -> str | None:
    case = _case(proposal)
    if isinstance(case, str):
        return case
    registry.refresh_for_request()
    caller = entitlement.CallerEntitlement(
        frozenset(person.get("groups") or ()), entitlement.load_map()
    )
    pack_id = case.get("pack_id")
    if not caller.may_see(pack_id):
        return FORBIDDEN
    if not deciding:
        return None
    # Every decision takes the approve groups, as it did on the case's action log.
    if not caller.may_approve(pack_id):
        return NOT_AN_APPROVER
    if case.get("status") in SETTLED_STATUSES:
        return SETTLED
    return None


def on_view(proposal: dict, viewer: dict) -> str | None:
    """A proposal is read by whoever may see its case's pack."""
    return _refusal(proposal, viewer, deciding=False)


def on_deny(proposal: dict, decider: dict) -> str | None:
    return _refusal(proposal, decider, deciding=True)


def on_approve(proposal: dict, approver: dict) -> str | None:
    """The case exists and is not settled, and the approver may see and approve its pack.
    The kit refuses the run's starter in production (SELF_APPROVAL) and an approver who
    approved already."""
    return _refusal(proposal, approver, deciding=True)


def approvals_required(proposal: dict) -> int:
    """Two above the pack's dual-approval limit, and in doubt (another currency, no
    readable amount, a pushed case); else one."""
    case = _case(proposal)
    if isinstance(case, str):
        raise LookupError(case)  # noqa: TRY004 - no case, not a wrong type
    two = needs_second_approver(
        dual_limit(case.get("pack_id")),
        case.get("attributes"),
        pushed=case.get("origin") == "sap-push",
        currency=registry.limit_currency(str(case.get("pack_id"))),
    )
    return 2 if two else 1


def needs_second_approver(
    dual_limit: object,
    attributes: object,
    pushed: bool = False,
    currency: str = "USD",
) -> bool:
    """Whether a write on a case with these `attributes` needs a second person.

    In doubt it does: a declared limit that cannot be read, an amount that cannot be,
    a currency other than the limit's (`currency`, the pack's `limit_currency`), or a
    case a sender pushed, whose amount is the sender's word (the run checks count it
    the same way).
    """
    if dual_limit is None:
        return False
    if pushed:
        return True
    attributes = attributes if isinstance(attributes, dict) else {}
    try:
        limit = Decimal(str(dual_limit))
        amount = Decimal(str(attributes.get("amount")))
    except (InvalidOperation, TypeError):
        return True
    if not (limit.is_finite() and amount.is_finite()):
        return True
    return str(attributes.get("currency") or "") != currency or amount > limit


def dual_limit(pack_id: object):
    """The pack's DUAL_APPROVAL_LIMIT_USD with any override applied, or None when the pack
    declares none (one approval decides any write)."""
    import config_overrides

    declared = ((registry.packs().get(str(pack_id)) or {}).get("pack") or {}).get(
        "constants"
    ) or {}
    if DUAL_LIMIT_SYMBOL not in declared:
        return None
    return config_overrides.resolved_constants(
        declared, config_overrides.constant_overrides(str(pack_id))
    )[DUAL_LIMIT_SYMBOL]
