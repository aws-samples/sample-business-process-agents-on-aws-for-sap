# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""A case's ratings: who may not rate it, which ratings count, and the rating event.

Every rating is an event in the `RatingEvents` table (partition `case_id`, sort
`rating_id`), written by `PUT /cases/{case_id}/rating` and never deleted. The case keeps
`ratings.<sub>` as the current view, one entry per rater, with the `rating_id` of the
event behind it. A newer rating from the same rater marks the older event `valid: false`.

A participant may not rate: anyone in the case's `run_initiators` (every run's
`initiator`, kept beside the traces so the trace cap never evicts one) or the `actor` of
a `human_*` entry in its `action_log` (an approval, a denial, a reply or a chosen option).
The rating route refuses one; the exemplar builder leaves one out again, so a person who
rates first and starts a run later stops counting.

A rating counts only when its rater held a role in the pack when they rated: author,
approver or case worker. Anyone who may see the pack may still rate, and is recorded.

Stdlib only: the cases route, the exemplar builder and `ops.py ratings-migrate` import it.
"""

from __future__ import annotations

import uuid

ROLES = ("author", "approver", "case_worker")
PARTICIPANT_REFUSAL = (
    "You took part in a run on this case, so someone else must rate it"
)
MAX_RATIONALE = 5000


def participants(case: dict) -> set[str]:
    """The subjects who started, approved or answered a run on this case."""
    found = {str(s) for s in case.get("run_initiators") or () if s}
    for entry in case.get("action_log") or []:
        if (
            isinstance(entry, dict)
            and str(entry.get("action", "")).startswith("human_")
            and entry.get("actor")
        ):
            found.add(str(entry["actor"]))
    return found


def roles_of(entry: dict) -> dict[str, bool]:
    """The rater's roles when they rated. An entry from before rating history has only
    `author`, which the route set beside a comment; the other roles count as none."""
    roles = entry.get("roles")
    if not isinstance(roles, dict):
        roles = {"author": entry.get("author") is True}
    return {r: roles.get(r) is True for r in ROLES}


def eligible_ratings(case: dict) -> dict[str, dict]:
    """The case's current ratings that count: a rater with a role, who is no participant."""
    excluded = participants(case)
    return {
        sub: entry
        for sub, entry in sorted((case.get("ratings") or {}).items())
        if isinstance(entry, dict)
        and sub not in excluded
        and any(roles_of(entry).values())
    }


def new_rating_id(created_at: str) -> str:
    """Time-ordered, so a case's events sort oldest to newest by key."""
    return f"{created_at}#{uuid.uuid4()}"


def event(
    *,
    rating_id: str,
    case_id: str,
    pack_id: str,
    sub: str,
    name: str,
    value: str,
    rationale: str | None,
    roles: dict[str, bool],
    created_at: str,
    overrides: str | None = None,
    migrated: bool = False,
    proposal_id: str | None = None,
) -> dict:
    """One `RatingEvents` item."""
    item: dict = {
        "rating_id": rating_id,
        "case_id": case_id,
        "pack_id": pack_id,
        "value": value,
        "source": {"type": "HUMAN", "id": sub, "name": name},
        "roles": {r: roles.get(r) is True for r in ROLES},
        "created_at": created_at,
        "valid": True,
    }
    if rationale:
        item["rationale"] = rationale[:MAX_RATIONALE]
    if overrides:
        item["overrides"] = overrides
    if migrated:
        item["migrated"] = True
    if proposal_id:
        item["proposal_id"] = proposal_id
    return item


def migrated_event(case_id: str, pack_id: str, sub: str, entry: dict) -> dict:
    """The event for an entry written before rating history. Its id is derived from the
    entry, so `ratings-migrate` and the rating route write the same one."""
    at = str(entry.get("at") or "")
    digest = uuid.uuid5(uuid.NAMESPACE_URL, f"rating:{case_id}/{sub}/{at}")
    return event(
        rating_id=f"{at}#{digest}",
        case_id=case_id,
        pack_id=pack_id,
        sub=sub,
        name=str(entry.get("name") or sub),
        value=str(entry.get("rating") or ""),
        rationale=entry.get("comment")
        if isinstance(entry.get("comment"), str)
        else None,
        roles=roles_of(entry),
        created_at=at,
        migrated=True,
    )
