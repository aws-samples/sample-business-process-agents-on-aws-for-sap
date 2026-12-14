# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Lessons API: the review queue of proposed lessons, and the only writer of the
lessons Memory (`lesson_queue.py`).

  GET  /lessons                          the queue of the packs the caller authors
                                         (?status= ?pack_id=)
  POST /lessons/{proposal_id}/approve    a second author: proposed to approved, and the
                                         Memory record written
  POST /lessons/{proposal_id}/reject     {"reason"}: proposed to retired (rejected)
  POST /lessons/{proposal_id}/retire     {"reason"}: the record deleted, then approved
                                         to retired

The three POSTs are one API Gateway resource, `/lessons/{proposal_id}/{action}`; any
other action is a 404.

Every route needs the author floor (`SOP_AUTHOR_GROUPS`), and an item's routes an author
of its pack (`may_author`). The approval also refuses a person who took part in a run on
the source case now, read from the case, and the item's own condition refuses its
proposer and everyone it excludes (`lesson_queue.APPROVE_CLAUSES`).

`ops.py lessons ...`, `lessons-migrate` and `knowledge-load` invoke it directly over IAM
(`dispatch` without `httpMethod`): this function's role is the only one the Memory's
resource policy lets write or delete a record, so operators go through it too.
"""

from __future__ import annotations

import logging
import os
import time

import boto3
import lesson_queue as lq
import rating_events
import registry
from api_http import HttpError, field, json_body, respond, route
from entitlement import CallerEntitlement, caller_identity

logger = logging.getLogger()
logger.setLevel(logging.INFO)

TABLE_NAME = os.environ["LESSON_PROPOSALS_TABLE"]
CASES_TABLE = os.environ["CASES_TABLE"]
MEMORY_ID = os.environ["LESSONS_MEMORY_ID"]
GUARDRAIL_ID = os.environ.get("LESSON_GUARDRAIL_ID", "")
GUARDRAIL_VERSION = os.environ.get("LESSON_GUARDRAIL_VERSION", "")

# At cold start: a function built without its pinned boto3 fails here, not per call.
lq.require_memory_sdk()

dynamodb = boto3.resource("dynamodb")
queue = dynamodb.Table(TABLE_NAME)
cases = dynamodb.Table(CASES_TABLE)
_clients: dict = {}

NOT_AN_AUTHOR = "Only a pack author reviews lessons"
#: `POST /lessons/{proposal_id}/{action}`: one resource for the three.
ACTIONS = ("approve", "reject", "retire")
NOT_THIS_PACKS_AUTHOR = "Only an author of this lesson's pack reviews it"


def _client(name: str):
    if name not in _clients:
        _clients[name] = boto3.client(name)
    return _clients[name]


def _memory():
    return _client("bedrock-agentcore")


def _now() -> int:
    return int(time.time())


def _get(proposal_id: str) -> dict | None:
    return queue.get_item(Key={"proposal_id": proposal_id}, ConsistentRead=True).get(
        "Item"
    )


def _condition_failed(error: Exception) -> bool:
    code = (getattr(error, "response", None) or {}).get("Error", {}).get("Code")
    return code == "ConditionalCheckFailedException"


def _update(**kw) -> dict | None:
    """The item after a conditional update, or None when its condition refused it."""
    try:
        return queue.update_item(**kw, ReturnValues="ALL_NEW")["Attributes"]
    except Exception as error:
        if _condition_failed(error):
            return None
        raise


# ── transitions ──


def _participants(item: dict) -> set[str]:
    """Who took part in a run on the source case, as the case says now."""
    if not item.get("source_case"):
        return set()
    case = cases.get_item(
        Key={"case_id": item["source_case"]},
        ProjectionExpression="run_initiators, action_log",
        ConsistentRead=True,
    ).get("Item")
    return rating_events.participants(case or {})


def approve(item: dict, sub: str, name: str) -> tuple[dict, bool]:
    """(the item, whether its record is written)."""
    now = _now()
    if item.get("status") == lq.APPROVED and not item.get("memory_record_id"):
        # Approved, but the record write failed: finish it. Who approved stays as it is.
        return _complete(item, now)
    if sub in _participants(item):
        raise HttpError(409, lq.PARTICIPANT)
    approved = _update(**lq.approve_update(item["proposal_id"], sub, name, now))
    if approved is None:
        current = _get(item["proposal_id"]) or {}
        raise HttpError(409, lq.approve_refusal(current, sub, name, now))
    return _complete(approved, now)


def _complete(item: dict, now: int) -> tuple[dict, bool]:
    """Write an approved item's record, then name it on the item. When the write fails
    the item stays approved with no record, which no run reads, until a repeat approve
    or `ops.py lessons reconcile` finishes it."""
    try:
        record_id = lq.write_record(_memory(), MEMORY_ID, item, now)
    except Exception:
        logger.exception("lesson record write failed for %s", item["proposal_id"])
        return item, False
    named = _update(
        Key={"proposal_id": item["proposal_id"]},
        UpdateExpression="SET memory_record_id = :r",
        ConditionExpression="#status = :approved AND attribute_not_exists(memory_record_id)",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={":r": record_id, ":approved": lq.APPROVED},
    )
    if named is None:
        current = _get(item["proposal_id"]) or {}
        if current.get("memory_record_id") == record_id:
            return current, True
        # Retired meanwhile: its item names no record, so no run reads this one, and
        # `lessons reconcile` reports it.
        raise HttpError(409, "This lesson was retired while it was approved")
    return named, True


def reject(item: dict, actor: str, actor_name: str, note: str) -> dict:
    rejected = _retire_item(item, "rejected", actor, actor_name, note, lq.PROPOSED)
    if rejected is None:
        raise HttpError(409, "Only a proposed lesson can be rejected")
    return rejected


def retire(item: dict, actor: str, actor_name: str, note: str) -> dict:
    """The record first, then the item: a failure between leaves no record to read."""
    if item.get("status") != lq.APPROVED:
        raise HttpError(409, "Only an approved lesson can be retired")
    _delete_records(item)
    retired = _retire_item(item, "retired", actor, actor_name, note, lq.APPROVED)
    if retired is None:
        raise HttpError(409, "This lesson changed while you retired it; reload it")
    return retired


def remove(item: dict, actor: str) -> dict:
    """`ops.py lessons remove`: every record deleted, and the item retired with its
    text blanked, whatever its state."""
    _delete_records(item)
    return queue.update_item(
        Key={"proposal_id": item["proposal_id"]},
        UpdateExpression=(
            "SET #status = :retired, retired_reason = :why, retired_by = :by, "
            "retired_at = :now, #text = :blank"
        ),
        ExpressionAttributeNames={"#status": "status", "#text": "text"},
        ExpressionAttributeValues={
            ":retired": lq.RETIRED,
            ":why": "removed_by_operator",
            ":by": actor,
            ":now": _now(),
            ":blank": "",
        },
        ReturnValues="ALL_NEW",
    )["Attributes"]


def _delete_records(item: dict) -> None:
    try:
        lq.delete_records(
            _memory(),
            MEMORY_ID,
            item["pack_id"],
            lq.records_of(_memory(), MEMORY_ID, item),
        )
    except Exception:
        logger.exception("lesson record delete failed for %s", item["proposal_id"])
        raise HttpError(
            503,
            "The lesson's Memory record could not be deleted; nothing changed, try again",
        ) from None


def _retire_item(
    item: dict, reason: str, actor: str, actor_name: str, note: str, was: str
) -> dict | None:
    return _update(
        Key={"proposal_id": item["proposal_id"]},
        UpdateExpression=(
            "SET #status = :retired, retired_reason = :why, retired_by = :by, "
            "retired_by_name = :name, retired_at = :now, retired_note = :note"
        ),
        ConditionExpression="#status = :was",
        ExpressionAttributeNames={"#status": "status"},
        ExpressionAttributeValues={
            ":retired": lq.RETIRED,
            ":why": reason,
            ":by": actor,
            ":name": actor_name[:256],
            ":now": _now(),
            ":note": note,
            ":was": was,
        },
    )


def _items(packs: list[str], statuses: list[str]) -> list[dict]:
    out = []
    for pack_id in packs:
        for status in statuses:
            # ponytail: every item of the pack and state, no paging; page with
            # ExclusiveStartKey on the response if a queue outgrows one call.
            kw = {
                "IndexName": "pack-status-index",
                "KeyConditionExpression": "pack_id = :p AND #status = :s",
                "ExpressionAttributeNames": {"#status": "status"},
                "ExpressionAttributeValues": {":p": pack_id, ":s": status},
            }
            while True:
                page = queue.query(**kw)
                out += page.get("Items", [])
                if not page.get("LastEvaluatedKey"):
                    break
                kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return sorted(out, key=lambda i: -int(i.get("created_at") or 0))


def _statuses(status: str | None) -> list[str]:
    if status is None:
        return list(lq.STATUSES)
    if status not in lq.STATUSES:
        raise HttpError(
            400, f"status must be one of {', '.join(lq.STATUSES)}", field="status"
        )
    return [status]


def _note(body: dict) -> str:
    note = (field(body, "reason", required=True, max_len=lq.MAX_NOTE) or "").strip()
    if not note:
        raise HttpError(400, "`reason` is required")
    return note


# ── HTTP ──


def dispatch(event, context=None):
    """API Gateway's proxy events carry `httpMethod`; a direct invoke over IAM never does."""
    if "httpMethod" not in event:
        return direct(event)
    return handler(event, context)


@route
def handler(event: dict) -> dict:
    caller = CallerEntitlement.resolve(event)
    if not caller.clears_author_floor():
        return respond(403, {"error": NOT_AN_AUTHOR}, event)
    name, sub = caller_identity(event)
    if not sub:
        return respond(401, {"error": "Authenticated operator is required"}, event)
    name = name or sub
    method, resource = event.get("httpMethod"), event.get("resource") or ""
    if method == "GET" and resource == "/lessons":
        return _list_route(event, caller, sub, name)

    params = event.get("pathParameters") or {}
    proposal_id, action = params.get("proposal_id") or "", params.get("action")
    if method != "POST" or action not in ACTIONS:
        return respond(404, {"error": "Not found"}, event)
    if not lq.PROPOSAL_ID.fullmatch(proposal_id):
        raise HttpError(400, "Invalid proposal_id")
    item = _get(proposal_id)
    if not item:
        return respond(404, {"error": "Lesson not found"}, event)
    if not caller.may_author(item.get("pack_id")):
        return respond(403, {"error": NOT_THIS_PACKS_AUTHOR}, event)
    now = _now()
    if action == "approve":
        done, written = approve(item, sub, name)
        return respond(
            200 if written else 202,
            {"lesson": lq.shown(done, sub, now, name), "written": written},
            event,
        )
    if action == "reject":
        done = reject(item, sub, name, _note(json_body(event)))
        return respond(200, {"lesson": lq.shown(done, sub, now, name)}, event)
    done = retire(item, sub, name, _note(json_body(event)))
    return respond(200, {"lesson": lq.shown(done, sub, now, name)}, event)


def _list_route(event: dict, caller: CallerEntitlement, sub: str, name: str) -> dict:
    qs = event.get("queryStringParameters") or {}
    authored = sorted(p for p in caller.visible_packs if caller.may_author(p))
    pack_id = qs.get("pack_id")
    if pack_id is not None and pack_id not in authored:
        return respond(403, {"error": NOT_THIS_PACKS_AUTHOR}, event)
    packs = [pack_id] if pack_id else authored
    if not packs:
        return respond(403, {"error": NOT_AN_AUTHOR}, event)
    now = _now()
    items = _items(packs, _statuses(qs.get("status")))
    return respond(
        200,
        {"packs": packs, "items": [lq.shown(i, sub, now, name) for i in items]},
        event,
    )


# ── direct invoke, for ops.py ──


def direct(event: dict) -> dict:
    """`{"action": ..., "actor": <the operator's STS identity>, ...}`. The actor is what
    the operator's tool says; CloudTrail names the IAM principal that invoked."""
    actor = "ops:" + (str(event.get("actor") or "").strip()[:200] or "unknown")
    action = event.get("action")
    try:
        if action == "list":
            packs = [event["pack_id"]] if event.get("pack_id") else _queue_packs()
            items = _items(packs, _statuses(event.get("status")))
            return {"ok": True, "items": [lq.shown(i, now=_now()) for i in items]}
        if action in ("retire", "remove"):
            proposal_id = str(event.get("proposal_id") or "")
            if not lq.PROPOSAL_ID.fullmatch(proposal_id):
                return {"ok": False, "error": "Invalid proposal_id"}
            item = _get(proposal_id)
            if not item and action == "remove" and event.get("pack_id"):
                # A record with no item (`reconcile` reports it): its records only.
                _delete_records(
                    {"proposal_id": proposal_id, "pack_id": event["pack_id"]}
                )
                return {"ok": True, "lesson": None}
            if not item:
                return {"ok": False, "error": "Lesson not found"}
            if action == "remove":
                return {"ok": True, "lesson": lq.shown(remove(item, actor))}
            note = str(event.get("reason") or "").strip()[: lq.MAX_NOTE]
            if not note:
                return {"ok": False, "error": "a reason is required"}
            return {"ok": True, "lesson": lq.shown(retire(item, actor, actor, note))}
        if action == "reconcile":
            return {"ok": True, **reconcile(actor)}
        if action == "load":
            return {"ok": True, **load(event.get("lessons") or [], actor)}
        if action == "migrate":
            return {"ok": True, **migrate(event.get("rows") or [])}
    except HttpError as error:
        return {"ok": False, "error": error.body["error"]}
    return {"ok": False, "error": f"unknown action {action!r}"}


def _scan() -> list[dict]:
    kw: dict = {}
    out = []
    while True:
        page = queue.scan(**kw)
        out += page.get("Items", [])
        if not page.get("LastEvaluatedKey"):
            return out
        kw["ExclusiveStartKey"] = page["LastEvaluatedKey"]


def _queue_packs() -> list[str]:
    return sorted({str(i.get("pack_id")) for i in _scan()})


def reconcile(actor: str) -> dict:
    """Finish approved items with no record, retire expired items (and delete their
    records), and report every record whose item is not approved or names another one."""
    now = _now()
    items = {i["proposal_id"]: i for i in _scan()}
    completed, expired, failed = [], [], []
    for pid, item in sorted(items.items()):
        status = item.get("status")
        if (
            status in (lq.PROPOSED, lq.APPROVED)
            and int(item.get("expires_at") or 0) <= now
        ):
            try:
                if status == lq.APPROVED:
                    _delete_records(item)
                done = _retire_item(item, "expired", actor, actor, "", status)
            except HttpError as error:
                failed.append(f"{pid}: {error.body['error']}")
                continue
            if done:
                items[pid] = done
                expired.append(pid)
        elif status == lq.APPROVED and not item.get("memory_record_id"):
            try:
                done, written = _complete(item, now)
            except HttpError as error:
                failed.append(f"{pid}: {error.body['error']}")
                continue
            items[pid] = done
            if written:
                completed.append(pid)
            else:
                failed.append(f"{pid}: the Memory record write failed")
    orphans = []
    packs = sorted(
        set(registry.packs()) | {str(i.get("pack_id")) for i in items.values()}
    )
    for pack_id in packs:
        token = None
        while True:
            out = _memory().list_memory_records(
                memoryId=MEMORY_ID,
                namespace=lq.namespace(pack_id),
                maxResults=100,
                **({"nextToken": token} if token else {}),
            )
            for r in out.get("memoryRecordSummaries") or []:
                pid = lq.proposal_of(r)
                item = items.get(pid) or {}
                if not (
                    item.get("status") == lq.APPROVED
                    and item.get("memory_record_id") == r["memoryRecordId"]
                ):
                    orphans.append(
                        {
                            "record_id": r["memoryRecordId"],
                            "proposal_id": pid,
                            "pack_id": pack_id,
                        }
                    )
            token = out.get("nextToken")
            if not token:
                break
    return {
        "completed": completed,
        "expired": expired,
        "orphans": orphans,
        "failed": failed,
    }


def _create(item: dict) -> bool:
    """Put a new item; False when one with its id exists (a load or migration again)."""
    try:
        queue.put_item(
            Item=item, ConditionExpression="attribute_not_exists(proposal_id)"
        )
        return True
    except Exception as error:
        if _condition_failed(error):
            return False
        raise


def _screen(text: str) -> dict:
    return lq.screen(_client("bedrock-runtime"), GUARDRAIL_ID, GUARDRAIL_VERSION, text)


def load(rows: list[dict], actor: str) -> dict:
    """`knowledge-load`'s lessons: each proposed for review, never approved. A row names
    its pack, and its process type must be one that pack owns."""
    owners = registry.process_type_pack_map()
    created, skipped, refused, failed = [], [], [], []
    now = _now()
    for i, row in enumerate(rows):
        pack_id, process_type = (
            str(row.get("pack_id") or ""),
            str(row.get("process_type") or ""),
        )
        text = str(row.get("lesson") or "").strip()
        scope = lq.scope_of(row.get("scope_vendor"))
        if not text:
            failed.append(f"lessons[{i}]: the lesson is blank")
            continue
        if owners.get(process_type) != pack_id:
            failed.append(
                f"lessons[{i}]: pack {pack_id!r} owns no process type {process_type!r}"
            )
            continue
        if not (lq.storable(process_type) and lq.storable(scope)):
            failed.append(f"lessons[{i}]: {lq.UNSTORABLE}")
            continue
        try:
            screened = _screen(text)
        except Exception:
            logger.exception("lesson screen unreachable")
            failed.append(f"lessons[{i}]: {lq.UNSCREENED}")
            continue
        item = lq.proposal(
            proposal_id=lq.derived_id("load", pack_id, process_type, scope, text),
            pack_id=pack_id,
            process_type=process_type,
            scope_vendor=scope,
            text=text,
            screened=screened,
            proposed_by=actor,
            proposed_by_name=str(row.get("authored_by") or actor),
            excluded=set(),
            now=now,
        )
        if not _create(item):
            skipped.append(item["proposal_id"])
        elif item["status"] == lq.RETIRED:
            refused.append(item["proposal_id"])
        else:
            created.append(item["proposal_id"])
    return {
        "created": created,
        "skipped": skipped,
        "refused": refused,
        "failed": failed,
    }


def migrate(rows: list[dict]) -> dict:
    """`lessons-migrate`: each Aurora lesson row a proposed item, never approved. Its
    author was stored as a display name only, so `proposed_by` is `migrated:<name>`
    (the approval refuses a caller with that display name), and the source case's
    participants are excluded where the case still exists. A row whose process type no
    pack owns is listed, for removal."""
    owners = registry.process_type_pack_map()
    created, skipped, refused, unplaced, failed = [], [], [], [], []
    now = _now()
    for row in rows:
        lesson_id = str(row.get("lesson_id") or "")
        process_type = str(row.get("process_type") or "")
        pack_id = owners.get(process_type)
        text = str(row.get("lesson") or "").strip()
        scope = lq.scope_of(row.get("scope_vendor"))
        if not pack_id or not text:
            unplaced.append(lesson_id)
            continue
        if not (lq.storable(process_type) and lq.storable(scope)):
            failed.append(f"{lesson_id}: {lq.UNSTORABLE}")
            continue
        try:
            screened = _screen(text)
        except Exception:
            logger.exception("lesson screen unreachable")
            failed.append(f"{lesson_id}: {lq.UNSCREENED}")
            continue
        authored_by = str(row.get("authored_by") or "unknown")
        source_case = str(row.get("source_case") or "") or None
        item = lq.proposal(
            proposal_id=lq.derived_id("migrate", lesson_id),
            pack_id=pack_id,
            process_type=process_type,
            scope_vendor=scope,
            text=text,
            screened=screened,
            proposed_by=lq.MIGRATED + authored_by,
            proposed_by_name=authored_by,
            excluded=_participants({"source_case": source_case}),
            now=now,
            source_case=source_case,
        )
        if not _create(item):
            skipped.append(lesson_id)
        elif item["status"] == lq.RETIRED:
            refused.append(lesson_id)
        else:
            created.append(lesson_id)
    return {
        "created": created,
        "skipped": skipped,
        "refused": refused,
        "unplaced": unplaced,
        "failed": failed,
    }
