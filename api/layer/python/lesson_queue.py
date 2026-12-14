# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Lessons: the review queue's items, their transitions, and their Memory records.

A pack author's comment on a thumbs-down is proposed as a lesson: an item in the
`LessonProposals` table (partition `proposal_id`, `pack-status-index` on `pack_id` and
`status`). The table holds every state. The use case's own AgentCore Memory, with no
strategy, holds approved lessons only, one record each in namespace `/lessons/<pack_id>/`,
and `get_precedent` reads them.

`status` is `proposed`, `approved` or `retired`, and `retired_reason` says why:
`rejected` (an author, or the screen), `expired`, `source_withdrawn`, `retired` (an author
or `ops.py lessons retire`) or `removed_by_operator`. A proposal expires 30 days after it
is made, a lesson 90 days after it is approved; `expires_at` is epoch seconds.

Write order, so a step that fails halfway leaves the lesson unread:

- approve writes the item first (one conditional update), then the record, then the
  record's id onto the item. A run reads a record only while its item is approved and
  names it (`read`).
- retire deletes the record first, then retires the item.

Stdlib only: the cases route, the lessons function and the agent-knowledge tool import
it, each passing its own AWS clients. The Memory calls need a newer botocore than the
Lambda runtime bundles, so the two functions that make them bundle a pinned boto3 and
check it at cold start (`require_memory_sdk`).
"""

from __future__ import annotations

import math
import re
import uuid
from datetime import UTC, datetime

PROPOSED, APPROVED, RETIRED = "proposed", "approved", "retired"
STATUSES = (PROPOSED, APPROVED, RETIRED)
REASONS = ("rejected", "expired", "source_withdrawn", "retired", "removed_by_operator")
DAY = 86400
PROPOSAL_DAYS, APPROVAL_DAYS = 30, 90
MAX_TEXT, MAX_NOTE = 5000, 500
#: `scope_vendor` for every supplier. AgentCore Memory refuses `*` as a metadata value.
ALL_SUPPLIERS = "all"
#: Lessons a run reads per `get_precedent`.
MAX_READ = 5
#: Who retires an item the screen refused.
GUARDRAIL = "guardrail"
#: `proposed_by` of a lesson copied from Aurora: its author is a display name only.
MIGRATED = "migrated:"
#: AgentCore Memory's pattern for a metadata string value (and a metadata key).
_METADATA_VALUE = re.compile(r"[a-zA-Z0-9\s._:/=+@-]{1,256}")
_NOT_METADATA = re.compile(r"[^a-zA-Z0-9\s._:/=+@-]")
PROPOSAL_ID = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
)
#: The lessons Memory's indexed keys, fixed when it is created and never removable
#: (business_operations/lessons.py builds it from this).
INDEXED_KEYS = {
    "status": "STRING",
    "process_type": "STRING",
    "scope_vendor": "STRING",
    "expires_at": "NUMBER",
    "approved_by": "STRING",
    "source_rating_id": "STRING",
    "proposal_id": "STRING",
}

#: The botocore these calls were checked against; the functions' locks pin at least it.
MIN_BOTOCORE = "1.43.123"
#: What the Memory calls here send that an older botocore refuses: (operation, the path
#: of members under its input).
SDK_NEEDS = (
    ("BatchCreateMemoryRecords", ("recordExpirySpecification",)),
    ("BatchCreateMemoryRecords", ("records", "metadata")),
    ("ListMemoryRecords", ("metadataFilters",)),
    ("RetrieveMemoryRecords", ("searchCriteria", "metadataFilters")),
)


def require_memory_sdk(session=None) -> None:
    """Raise when botocore cannot send the lessons Memory calls, so a function built
    without its pinned boto3 fails at cold start, not on each call. Lambda's own boto3
    lagged behind record metadata and expiry: it refused every write and filtered read."""
    import botocore
    import botocore.session

    try:
        model = (session or botocore.session.get_session()).get_service_model(
            "bedrock-agentcore"
        )
    except Exception as error:  # noqa: BLE001 - an unknown service is the same answer
        raise RuntimeError(f"botocore {botocore.__version__} has no AgentCore: {error}")
    missing = []
    for operation, path in SDK_NEEDS:
        try:
            shape = model.operation_model(operation).input_shape
            for part in path:
                shape = shape.members[part]
                shape = getattr(shape, "member", shape)  # a list's element
        except Exception:  # noqa: BLE001 - an absent operation or member
            missing.append(f"{operation} {'.'.join(path)}")
    if missing:
        raise RuntimeError(
            f"botocore {botocore.__version__} cannot send {', '.join(missing)}; the "
            f"lessons Memory needs botocore {MIN_BOTOCORE} or newer, which the function "
            "bundles from its requirements.txt"
        )


REFUSED = "The lesson screen refused this comment, so it was not proposed as a lesson"
UNSCREENED = (
    "The lesson screen could not be reached, so the comment was not proposed as a "
    "lesson; rate again with it later"
)
UNSTORABLE = (
    "The case's process type or supplier number has characters a lesson cannot be "
    "stored under, so the comment was not proposed as a lesson"
)
PARTICIPANT = (
    "You took part in a run on the case this lesson came from, so another author must "
    "approve it"
)

#: Each clause refuses one approver on its own; a test removes each in turn.
APPROVE_CLAUSES = (
    "#status = :proposed",
    "expires_at > :now",
    "proposed_by <> :me",
    "NOT contains(excluded_approvers, :me)",
    "proposed_by <> :me_migrated",
)


def new_id() -> str:
    return str(uuid.uuid4())


def derived_id(*parts: str) -> str:
    """The same id for the same input, so a load or a migration that runs again
    writes nothing twice."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "lesson:" + "/".join(parts)))


def namespace(pack_id: str) -> str:
    """The pack's namespace, with the one leading and one trailing `/` that
    BatchDeleteMemoryRecords insists on; every Memory call uses this form."""
    return f"/lessons/{pack_id}/"


def legacy_namespace(pack_id: str) -> str:
    """The form records were first written under, which delete refuses; only
    `delete_records` tries it, for those records."""
    return f"lessons/{pack_id}"


def scope_of(supplier: object) -> str:
    return str(supplier or "").strip() or ALL_SUPPLIERS


def storable(value: object) -> bool:
    """Whether Memory takes `value` as a metadata string, which a filter must match."""
    return isinstance(value, str) and bool(_METADATA_VALUE.fullmatch(value))


def metadata_text(value: object) -> str:
    """A value that only describes a record, made storable (`#` in a rating id is not)."""
    return _NOT_METADATA.sub("/", str(value))[:256] or "-"


def screen(client, guardrail_id: str, version: str, text: str) -> dict:
    """The prompt-attack screen's verdict on `text`: `{"action": "NONE"}`, or
    `{"action": "GUARDRAIL_INTERVENED", "filters": [...]}`. Raises when the guardrail
    cannot be asked, and the caller then proposes nothing."""
    if not guardrail_id:
        raise RuntimeError("this deployment has no lesson guardrail")
    resp = client.apply_guardrail(
        guardrailIdentifier=guardrail_id,
        guardrailVersion=version,
        source="INPUT",
        content=[{"text": {"text": text}}],
    )
    if resp.get("action") != "GUARDRAIL_INTERVENED":
        return {"action": "NONE"}
    filters = sorted(
        {
            str(f.get("type"))
            for a in resp.get("assessments") or []
            for f in (a.get("contentPolicy") or {}).get("filters") or []
            if f.get("action") == "BLOCKED"
        }
    )
    return {"action": "GUARDRAIL_INTERVENED", "filters": filters}


def proposal(
    *,
    proposal_id: str,
    pack_id: str,
    process_type: str,
    scope_vendor: str,
    text: str,
    screened: dict,
    proposed_by: str,
    proposed_by_name: str,
    excluded: set[str],
    now: int,
    source_rating_id: str | None = None,
    source_case: str | None = None,
) -> dict:
    """A new queue item. `excluded` is who took part in a run on the source case; the
    proposer is always added. A text the screen refused is stored retired, never
    proposed, so no author can approve it."""
    item = {
        "proposal_id": proposal_id,
        "pack_id": pack_id,
        "process_type": process_type,
        "scope_vendor": scope_vendor,
        "text": text[:MAX_TEXT],
        "screen": screened,
        "proposed_by": proposed_by,
        "proposed_by_name": proposed_by_name[:256],
        "excluded_approvers": {str(s) for s in excluded if s} | {proposed_by},
        "status": PROPOSED,
        "created_at": now,
        "expires_at": now + PROPOSAL_DAYS * DAY,
    }
    if source_rating_id:
        item["source_rating_id"] = source_rating_id
    if source_case:
        item["source_case"] = source_case
    if screened.get("action") == "GUARDRAIL_INTERVENED":
        item |= {
            "status": RETIRED,
            "retired_reason": "rejected",
            "retired_by": GUARDRAIL,
            "retired_at": now,
        }
    return item


def approve_update(proposal_id: str, sub: str, name: str, now: int) -> dict:
    """`update_item` arguments for an approval. DynamoDB refuses it unless the item is
    proposed and unexpired, and the caller is neither its proposer, nor someone it
    excludes, nor (for a migrated lesson) its author by display name."""
    return {
        "Key": {"proposal_id": proposal_id},
        "UpdateExpression": (
            "SET #status = :approved, approved_by = :me, approved_by_name = :name, "
            "approved_at = :now, expires_at = :expires"
        ),
        "ConditionExpression": " AND ".join(APPROVE_CLAUSES),
        "ExpressionAttributeNames": {"#status": "status"},
        "ExpressionAttributeValues": {
            ":proposed": PROPOSED,
            ":approved": APPROVED,
            ":now": now,
            ":me": sub,
            ":me_migrated": MIGRATED + name,
            ":name": name[:256],
            ":expires": now + APPROVAL_DAYS * DAY,
        },
    }


def approve_refusal(item: dict, sub: str, name: str, now: int) -> str:
    """Why an approval was refused, read off the item as it now is."""
    status = item.get("status")
    if status != PROPOSED:
        return f"This lesson is {status or 'gone'}, so it cannot be approved"
    if int(item.get("expires_at") or 0) <= now:
        return "This proposal expired unreviewed, so it cannot be approved"
    if item.get("proposed_by") == sub:
        return "You proposed this lesson, so another author must approve it"
    if item.get("proposed_by") == MIGRATED + name:
        return (
            "This lesson came from your own comment, so another author must approve it"
        )
    if sub in (item.get("excluded_approvers") or ()):
        return PARTICIPANT
    return "This lesson changed while you approved it; reload it and try again"


def record(item: dict) -> dict:
    """The Memory record of an approved item. Its metadata is what `read` filters on and
    what ties it back to the item."""
    metadata = {
        "status": {"stringValue": APPROVED},
        "process_type": {"stringValue": item["process_type"]},
        "scope_vendor": {"stringValue": item["scope_vendor"]},
        "expires_at": {"numberValue": int(item["expires_at"])},
        "approved_by": {"stringValue": metadata_text(item["approved_by"])},
        "proposal_id": {"stringValue": item["proposal_id"]},
    }
    if item.get("source_rating_id"):
        metadata["source_rating_id"] = {
            "stringValue": metadata_text(item["source_rating_id"])
        }
    return {
        "requestIdentifier": item["proposal_id"],
        "namespaces": [namespace(item["pack_id"])],
        "content": {"text": item["text"]},
        "timestamp": datetime.fromtimestamp(int(item["approved_at"]), UTC),
        "metadata": metadata,
    }


class MemoryWriteFailed(Exception):
    pass


def write_record(memory, memory_id: str, item: dict, now: int) -> str:
    """Create the item's record and return its id. No `memoryStrategyId`, so no model
    extracts or rewrites it. `clientToken` is the proposal id, so a repeat returns the
    same record. The record expiry only cleans up: it is a whole number of days, at
    least 31, so the `expires_at` filter is what ends a lesson on time."""
    days = max(31, math.ceil((int(item["expires_at"]) - now) / DAY))
    out = memory.batch_create_memory_records(
        memoryId=memory_id,
        records=[record(item)],
        clientToken=item["proposal_id"],
        recordExpirySpecification={"recordExpiryDurationDays": days},
    )
    done = out.get("successfulRecords") or []
    if not done:
        failed = (out.get("failedRecords") or [{}])[0]
        raise MemoryWriteFailed(str(failed.get("errorMessage") or "no record created"))
    return str(done[0]["memoryRecordId"])


def _equals(key: str, value: str) -> dict:
    return {
        "left": {"metadataKey": key},
        "operator": "EQUALS_TO",
        "right": {"metadataValue": {"stringValue": value}},
    }


def records_of(memory, memory_id: str, item: dict) -> list[str]:
    """Every record of this item: the one it names, and any its id tags, such as one an
    approval wrote after the item was retired."""
    found = {item["memory_record_id"]} if item.get("memory_record_id") else set()
    token = None
    while True:
        out = memory.list_memory_records(
            memoryId=memory_id,
            namespace=namespace(item["pack_id"]),
            metadataFilters=[_equals("proposal_id", item["proposal_id"])],
            maxResults=100,
            **({"nextToken": token} if token else {}),
        )
        found |= {r["memoryRecordId"] for r in out.get("memoryRecordSummaries") or []}
        token = out.get("nextToken")
        if not token:
            return sorted(found)


def _gone(failure: dict) -> bool:
    return (
        failure.get("errorCode") == 404
        or "not found" in str(failure.get("errorMessage") or "").lower()
    )


def _delete(memory, memory_id: str, space: str, record_ids: list[str]) -> dict:
    """{record id: failure} for the records one delete call did not delete."""
    out = memory.batch_delete_memory_records(
        memoryId=memory_id,
        records=[{"memoryRecordId": r, "namespace": space} for r in record_ids],
    )
    return {str(f.get("memoryRecordId")): f for f in out.get("failedRecords") or []}


def delete_records(memory, memory_id: str, pack_id: str, record_ids: list[str]):
    """Delete these records by id. A record already gone counts as deleted. Raises.

    Records written before the namespace was normalized are under `lessons/<pack_id>`.
    One the normalized namespace does not delete is tried again under that form, and
    counts as deleted when either call deleted it or reported it gone.
    """
    if not record_ids:
        return
    first = _delete(memory, memory_id, namespace(pack_id), record_ids)
    if not first:
        return
    try:
        second = _delete(memory, memory_id, legacy_namespace(pack_id), list(first))
    except Exception:  # noqa: BLE001 - the old form refused as a whole
        second = first
    real = [
        f
        for r, f in first.items()
        if r in second and not _gone(f) and not _gone(second[r])
    ]
    if real:
        raise MemoryWriteFailed(str(real[0].get("errorMessage") or real[0]))


def filters(process_type: str, scope: str, now: int) -> list[dict]:
    """The four AND filters: approved, this process type, this scope, unexpired."""
    return [
        _equals("status", APPROVED),
        _equals("process_type", process_type),
        _equals("scope_vendor", scope),
        {
            "left": {"metadataKey": "expires_at"},
            "operator": "GREATER_THAN",
            "right": {"metadataValue": {"numberValue": now}},
        },
    ]


def proposal_of(summary: dict) -> str | None:
    value = ((summary.get("metadata") or {}).get("proposal_id") or {}).get(
        "stringValue"
    )
    return value if isinstance(value, str) else None


def read(
    memory,
    memory_id: str,
    get_items,
    *,
    pack_id: str,
    process_type: str,
    supplier: object,
    now: int,
) -> list[dict]:
    """The approved lessons a run on this process type and supplier reads: at most
    `MAX_READ`, the supplier's own first, then those for every supplier.

    Filters are AND only, so Memory is asked twice. Then each record's queue item is
    read (`get_items(proposal_ids) -> {proposal_id: item}`), and a record is kept only
    while its item is approved, unexpired, names that record and matches the query, so
    a record written outside the lessons function, or left behind by a retire that
    stopped halfway, is never read. The text is the item's, not the record's.
    """
    supplier = str(supplier or "").strip()
    scopes = (
        [supplier] if supplier != ALL_SUPPLIERS and storable(supplier) else []
    ) + [ALL_SUPPLIERS]
    found: list[dict] = []
    for scope in scopes:
        out = memory.retrieve_memory_records(
            memoryId=memory_id,
            namespace=namespace(pack_id),
            searchCriteria={
                "searchQuery": f"{process_type} lessons",
                "topK": MAX_READ,
                "metadataFilters": filters(process_type, scope, now),
            },
        )
        seen = {r["memoryRecordId"] for r in found}
        found += [
            r
            for r in out.get("memoryRecordSummaries") or []
            if r.get("memoryRecordId") not in seen
        ]
    found = found[:MAX_READ]
    items = get_items(sorted({p for r in found if (p := proposal_of(r))}))
    lessons = []
    for r in found:
        item = items.get(proposal_of(r)) or {}
        if (
            item.get("status") == APPROVED
            and item.get("memory_record_id") == r["memoryRecordId"]
            and int(item.get("expires_at") or 0) > now
            and item.get("pack_id") == pack_id
            and item.get("process_type") == process_type
            and item.get("scope_vendor") in scopes
        ):
            lessons.append(
                {
                    "lesson_id": item["proposal_id"],
                    "lesson": item["text"],
                    "scope_vendor": item["scope_vendor"],
                }
            )
    return lessons


def shown(
    item: dict, sub: str | None = None, now: int | None = None, name: str = ""
) -> dict:
    """An item as the API returns it: without `excluded_approvers`, which names the
    run's participants, and with `expired`, `mine` and `may_approve` worked out for the
    caller (the approval still checks again, with the case)."""
    out = {k: v for k, v in item.items() if k != "excluded_approvers"}
    if now is not None:
        expired = int(item.get("expires_at") or 0) <= now
        out["expired"] = expired
        if sub is not None:
            out["mine"] = item.get("proposed_by") == sub
            out["may_approve"] = (
                item.get("status") == PROPOSED
                and not expired
                and item.get("proposed_by") not in (sub, MIGRATED + name)
                and sub not in (item.get("excluded_approvers") or ())
            )
    return out
