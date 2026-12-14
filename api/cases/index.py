# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Cases API: the case list and detail, a rating, an operator's reply, an enqueue.

  GET  /cases                      one page of a view of the cases the caller may see
                                   (?view= ?q= ?exception_type= ?pack_id= ?sort= ?order=
                                   ?limit= ?next_token=; `case_query.py`)
  GET  /cases?key=<pack_id>:<json> the case with this natural key
  GET  /cases/counts               how many cases per view, pack and status
                                   (?q= ?exception_type= ?pack_id=), and with
                                   ?by=exception_type each view by exception type
  GET  /cases/summary              what closed since ?since=, per outcome, currency
                                   and day (?pack_id=)
  GET  /cases/{case_id}            one case, whole
  PUT  /cases/{case_id}/rating     rate the resolution (one current rating per rater), and
                                   propose a pack author's thumbs-down comment as a lesson
  GET  /cases/{case_id}/ratings    every rating event, overridden ones included
  POST /cases/{case_id}/reply      an operator's reply, or a choice that writes nothing, for
                                   the agent; a write is decided on its proposal (410)
  POST /cases/enqueue              queue a case for the agent

Every route is floored by the caller's pack entitlement (`entitlement.py`). `?pack_id=`,
`?view=` and `?key=` narrow a result inside that floor; they never widen it.

The list is a page, not the table, and each item is cut to what a list shows: the
latest trace (the briefing reads its proposed write and citation) and the live run's
header. The view, search, filter and order are applied here, over the
`pack-status-updated-index`, which projects only what they read, so the app never
loads every case to sort it. `GET /cases/{id}` still returns a case whole.
"""

import json
import logging
import os
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal

import boto3
import case_query
import decision_options
import emergency_stop
import lesson_queue
import rating_events
import registry
from api_http import HttpError, field, json_body, respond, route
from botocore.exceptions import ClientError
from case_key import CaseKeyError, derive_case_id, to_case_key
from case_status import (
    DECIDER_VIEWS,
    PARKED_ON_PERSON_STATUSES,
    SETTLED_STATUSES,
    VIEWS,
)
from contracts import CASE_STATUSES
from ddb_paginate import paginate
from entitlement import (
    AWAITS_DECISION,
    CASE_AWAITS_DECISION,
    CASE_FORBIDDEN,
    CASE_MISSING,
    CASE_NOT_A_CASE_WORKER,
    CallerEntitlement,
    caller_identity,
    case_pack_verdict,
)

logger = logging.getLogger()
logger.setLevel(logging.INFO)

dynamodb = boto3.resource("dynamodb")
TABLE_NAME = os.environ["TABLE_NAME"]
table = dynamodb.Table(TABLE_NAME)
#: Append-only: one item per rating, never deleted (`rating_events.py`).
RATING_EVENTS_TABLE = os.environ.get("RATING_EVENTS_TABLE", "")
#: The lesson review queue and its prompt-attack screen; empty with `knowledge.lessons`
#: off, and then a rating proposes no lesson.
LESSON_PROPOSALS_TABLE = os.environ.get("LESSON_PROPOSALS_TABLE", "")
LESSON_GUARDRAIL_ID = os.environ.get("LESSON_GUARDRAIL_ID", "")
LESSON_GUARDRAIL_VERSION = os.environ.get("LESSON_GUARDRAIL_VERSION", "")
_bedrock = None
sqs = boto3.client("sqs")
#: Empty until the agent queue is deployed; the reply and enqueue routes then 503.
AGENT_QUEUE_URL = os.environ.get("AGENT_QUEUE_URL", "")

#: Rejected with 413 rather than truncated: a rationale cut mid-sentence reaches the
#: agent while the operator believes it was sent whole.
_MAX_REPLY_CHARS = 5000
_MAX_KEY_FIELDS = 16
#: The live run's header, without its segments and prompt, which can be large.
_LIVE_RUN_FIELDS = ("run_id", "trigger", "started_at", "updated_at")

_FORBIDDEN = {"error": "Not entitled to this pack"}
_NOT_AN_APPROVER = {"error": "Not entitled to decide on this case"}
_NOT_A_CASE_WORKER = {
    "error": "Only this pack's case workers may start the agent on its cases"
}
_VALID_DECISIONS = ("approved", "denied", "replied")
#: A write is approved or denied on the proposal the agent paused it on, by the kit's routes
#: with this use case's rules (`api/proposals/`, `run_hooks.py`), never on the case's log.
_ON_ITS_PROPOSAL = (
    "A write is approved or denied on its proposal: "
    "POST /proposals/{proposal_id}/approve or /deny"
)
_ON_ITS_CARD = (
    "The agent waits on a decision on its proposed SAP change: approve or deny the "
    "proposal on its card. A reply now would cancel that change."
)


NOT_ENTITLED = "not_entitled"
NOT_AN_APPROVER = "not_an_approver"


class Settled(Exception):
    """The case is missing, already decided, or changed since the caller read it."""


def authorize(caller, pack_id: object, decision: str) -> str | None:
    """None if `caller` may answer a case of `pack_id`, else why not: a reply resumes a run
    whose writes under the pack's limit go through, so it takes the pack's
    `approve_groups`. Two refusals, because a clerk who may read the case should be told
    to find an approver, not that they cannot see a pack they plainly can."""
    if not caller.may_see(pack_id):
        return NOT_ENTITLED
    if not caller.may_approve(pack_id):
        return NOT_AN_APPROVER
    return None


def record_reply(
    case_id: str,
    *,
    decision: str,
    actor: str,
    actor_display: str,
    case: dict,
    option: dict | None = None,
    option_set: str | None = None,
) -> dict:
    """Append the reply to the case's action log before it is queued; the entry written.

    One conditional update, so a reply to a case that settled, or had a run since it was
    read (`cost_summary.invocation_count`, which every trace save increments), raises
    `Settled` rather than racing it. With `option` (a choice out of the set `option_set`),
    the case must still offer that set and be parked on a person; without one, its run must
    not have paused on a proposal since (`open_proposal_id`).
    """
    entry = {
        "action": f"human_{decision}",
        "timestamp": datetime.now(UTC).isoformat(),
        "actor": actor,
        "actor_display": actor_display,
        "source": "console",
        **({"option": option["id"], "option_label": option["label"]} if option else {}),
    }
    settled = sorted(SETTLED_STATUSES)
    values: dict = {":empty": [], ":entry": [entry]}
    values |= {f":s{i}": s for i, s in enumerate(settled)}
    runs = (case.get("cost_summary") or {}).get("invocation_count")
    if runs is not None:
        unchanged = "cost_summary.invocation_count = :n"
        values[":n"] = runs
    else:
        unchanged = "attribute_not_exists(cost_summary.invocation_count)"
    condition = (
        "attribute_exists(case_id) AND NOT (#s IN ("
        + ", ".join(f":s{i}" for i in range(len(settled)))
        + f")) AND {unchanged}"
    )
    if option is None:
        condition += " AND attribute_not_exists(open_proposal_id)"
    else:
        parked = sorted(PARKED_ON_PERSON_STATUSES)
        values[":set"] = option_set
        values |= {f":p{i}": s for i, s in enumerate(parked)}
        condition += (
            " AND decision_options.set_id = :set AND #s IN ("
            + ", ".join(f":p{i}" for i in range(len(parked)))
            + ")"
        )
    try:
        table.update_item(
            Key={"case_id": case_id},
            UpdateExpression=(
                "SET action_log = list_append(if_not_exists(action_log, :empty), :entry)"
            ),
            ConditionExpression=condition,
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues=values,
        )
    except ClientError as error:
        if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
            raise Settled(case_id) from error
        raise
    return entry


def _summary(item: dict) -> dict:
    """A case as a list shows it: the latest trace only, the live run's header only."""
    item = {k: v for k, v in item.items() if k not in ("action_log",)}
    traces = item.get("agent_traces")
    if isinstance(traces, list) and traces:
        item["agent_traces"] = [
            max(traces, key=lambda t: str((t or {}).get("timestamp") or ""))
        ]
        item["traces_count"] = len(traces)
    live = item.get("live_run")
    if isinstance(live, dict):
        item["live_run"] = {k: live[k] for k in _LIVE_RUN_FIELDS if k in live}
    return item


def _read_partition(
    pack_id: str,
    status: str,
    query: case_query.Query,
    party: str | None,
) -> case_query.Partition:
    """One pack and status from the query's index, from the cursor on.

    Reads stop at `limit` matches or the read budget; the frontier is then the sort
    value of the last entry read, so entries sharing it are read again rather than
    skipped (the index orders them only by that value). The time order reads
    `pack-status-updated-index`, the amount order `pack-status-amount-index`.
    """
    index, attribute = case_query.index_for(query)
    names = {"#p": "pack_id", "#s": "status"}
    values: dict = {":p": pack_id, ":s": status}
    condition = "#p = :p AND #s = :s"
    if query.after:
        condition += " AND #k >= :k" if query.asc else " AND #k <= :k"
        names["#k"] = attribute
        values[":k"] = (
            Decimal(query.after[0]) if query.sort == "amount" else query.after[0]
        )
    entries: list[tuple[tuple, dict]] = []
    read, start = 0, None
    while True:
        response = table.query(
            IndexName=index,
            KeyConditionExpression=condition,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
            ScanIndexForward=query.asc,
            Limit=min(max(query.limit, 100), case_query.READ_BUDGET),
            **({"ExclusiveStartKey": start} if start else {}),
        )
        last = None
        for item in response.get("Items", []):
            read += 1
            key = case_query.sort_key(item, query)
            last = key
            if case_query.beyond(key, query.after, query) and case_query.matches(
                item, query, party
            ):
                entries.append((key, item))
        start = response.get("LastEvaluatedKey")
        if not start:
            return case_query.Partition(entries, None, read)
        if last is None:
            continue
        frontier = (last[0], "") if query.asc else (last[0], "~")
        # Never stop at the cursor's own value: the next page would start here again.
        progressed = case_query.beyond(frontier, query.after, query)
        if progressed and (
            len(entries) >= query.limit or read >= case_query.READ_BUDGET
        ):
            return case_query.Partition(entries, frontier, read)


def _fetch(case_ids: list[str]) -> dict[str, dict]:
    """The whole cases for one page, by id; at most 100 keys per call."""
    found: dict[str, dict] = {}
    for i in range(0, len(case_ids), 100):
        request = {
            TABLE_NAME: {"Keys": [{"case_id": c} for c in case_ids[i : i + 100]]}
        }
        while request:
            response = dynamodb.batch_get_item(RequestItems=request)
            for item in response.get("Responses", {}).get(TABLE_NAME, []):
                found[item["case_id"]] = item
            request = response.get("UnprocessedKeys") or None
    return found


def _pack_fields(pack_id: str) -> tuple[str | None, str | None]:
    return case_query.list_fields((registry.packs().get(pack_id) or {}).get("fields"))


def _list(packs: list[str], query: case_query.Query, event: dict) -> dict:
    """One page of the view across `packs`, in the query's order, through the query
    index, then the page's cases read whole and cut to what a list shows."""
    # Never none but for a view in DECIDER_VIEWS, which may narrow to no pack.
    if query.sort == "amount" and len(packs) > 1:
        raise HttpError(400, "sort=amount needs exactly one pack_id", field="sort")
    partitions = []
    for pack_id in packs:
        party = _pack_fields(pack_id)[1]
        for status in case_query.view_statuses(query.view):
            partitions.append(_read_partition(pack_id, status, query, party))
    entries, cursor = case_query.page(partitions, query)
    whole = _fetch([e["case_id"] for e in entries])
    items = [
        _summary(whole[e["case_id"]])
        for e in entries
        if e["case_id"] in whole and whole[e["case_id"]].get("pack_id") in packs
    ]
    return respond(
        200,
        {
            "items": items,
            "next_token": case_query.encode_token(query, cursor) if cursor else None,
            "view": query.view,
            "sort": query.sort,
            "order": query.order,
        },
        event,
    )


def _counts(
    packs: list[str], query: case_query.Query, event: dict, *, deciding: list[str]
) -> dict:
    """`{views, counts}` under the query's filters, and with `by=exception_type`
    `exception_types`, each view by exception type under every filter but
    `exception_type` (a facet counts what each choice would show).

    One query per pack and status on the query index. With no filter and no breakdown,
    DynamoDB counts (`Select=COUNT`); otherwise the entries come back, projected to what
    the match and the breakdown read, and are counted here. The read units are the same
    either way. A status with none is omitted from `counts`, a type with none from
    `exception_types`. A view in `DECIDER_VIEWS` sums only the `deciding` packs.
    """
    read = query.filtered or query.by_exception
    names = {"#p": "pack_id", "#s": "status"}
    projection: dict = {}
    if read:
        wanted = ["exception_type", "process_type"]
        if query.q:
            wanted += ["case_id", "document_number", "attributes"]
        names |= {f"#a{i}": a for i, a in enumerate(wanted)}
        projection = {
            "ProjectionExpression": ", ".join(f"#a{i}" for i in range(len(wanted)))
        }
    facet_query = case_query.Query(q=query.q, pack_ids=query.pack_ids)
    # ponytail: sequential, packs x statuses round trips; fan out if a deployment's
    # pack count makes the heartbeat slow.
    counts: dict[str, dict[str, int]] = {}
    by_status: dict[tuple[str, str], dict[str, int]] = {}
    for pack_id in packs:
        party = _pack_fields(pack_id)[1]
        per: dict[str, int] = {}
        for status in CASE_STATUSES:
            n, start = 0, None
            types = by_status.setdefault((pack_id, status), {})
            while True:
                page = table.query(
                    IndexName=case_query.INDEX,
                    KeyConditionExpression="#p = :p AND #s = :s",
                    ExpressionAttributeNames=names,
                    ExpressionAttributeValues={":p": pack_id, ":s": status},
                    **(projection if read else {"Select": "COUNT"}),
                    **({"ExclusiveStartKey": start} if start else {}),
                )
                if read:
                    for item in page.get("Items", []):
                        n += case_query.matches(item, query, party)
                        if query.by_exception and case_query.matches(
                            item, facet_query, party
                        ):
                            kind = case_query.exception_of(item) or "unknown"
                            types[kind] = types.get(kind, 0) + 1
                else:
                    n += page.get("Count", 0)
                start = page.get("LastEvaluatedKey")
                if not start:
                    break
            if n:
                per[status] = n
        counts[pack_id] = per

    def scope(view: str) -> list[str]:
        return deciding if view in DECIDER_VIEWS else packs

    views = {
        view: sum(
            counts[p].get(s, 0)
            for p in scope(view)
            for s in case_query.view_statuses(view)
        )
        for view in VIEWS
    }
    body: dict = {"views": views, "counts": counts}
    if query.by_exception:
        body["exception_types"] = {}
        for view in VIEWS:
            merged: dict[str, int] = {}
            for p in scope(view):
                for status in case_query.view_statuses(view):
                    for kind, n in by_status.get((p, status), {}).items():
                        merged[kind] = merged.get(kind, 0) + n
            body["exception_types"][view] = dict(sorted(merged.items()))
    return respond(200, body, event)


def _lookup_by_key(raw: str, event: dict) -> dict:
    """`?key=<pack_id>:<json>`: the case whose natural key is exactly this one.

    The id is a digest of the pack and the key, so it is derived, not searched for.
    A list, empty when there is no such case, so the shape a search returned stays.
    """
    pack_id, _, raw_key = raw.partition(":")
    if not pack_id or not raw_key:
        raise HttpError(400, "key must be <pack_id>:<json object of key fields>")
    try:
        key = json.loads(raw_key)
    except json.JSONDecodeError:
        raise HttpError(400, "key is not valid JSON") from None
    if (
        not isinstance(key, dict)
        or not key
        or len(key) > _MAX_KEY_FIELDS
        or not all(isinstance(v, str) for v in key.values())
    ):
        raise HttpError(
            400, f"key must be 1-{_MAX_KEY_FIELDS} field names to string values"
        )
    short_id = ((registry.packs().get(pack_id) or {}).get("source") or {}).get(
        "short_id"
    )
    if not short_id:
        return respond(200, [], event)  # a pack with no source mints no case
    try:
        case_id = derive_case_id(pack_id, short_id, key)
    except CaseKeyError as error:
        raise HttpError(400, str(error)) from None
    item = table.get_item(Key={"case_id": case_id}).get("Item")
    found = item and item.get("pack_id") == pack_id
    return respond(200, [_summary(item)] if found else [], event)


def _case_pack_gate(
    case_key: dict, caller: CallerEntitlement, event: dict, *, drive: bool = False
):
    # A drive starts a turn, which may not supersede a proposal its caller cannot decide.
    verdict = case_pack_verdict(table, case_key, caller, drive=drive, turn=drive)
    if verdict == CASE_MISSING:
        return respond(404, {"error": "Case not found"}, event)
    if verdict == CASE_FORBIDDEN:
        return respond(403, _FORBIDDEN, event)
    if verdict == CASE_NOT_A_CASE_WORKER:
        return respond(403, _NOT_A_CASE_WORKER, event)
    if verdict == CASE_AWAITS_DECISION:
        return respond(409, {"error": AWAITS_DECISION}, event)
    return None


def _dedup_id(event: dict) -> str:
    """One HTTP request is one intended submission. The queue dedupes on content
    otherwise, which would drop a second identical reply inside five minutes."""
    return (event.get("requestContext") or {}).get("requestId") or str(uuid.uuid4())


def _enqueue(event: dict, caller: CallerEntitlement) -> dict:
    """Put a case on the agent queue for an operator-initiated run."""
    if not AGENT_QUEUE_URL:
        return respond(503, {"error": "Agent queue not configured"}, event)
    try:
        case_key = to_case_key(field(json_body(event), "case_id"))
    except CaseKeyError:
        raise HttpError(400, "Invalid case_id") from None
    gate = _case_pack_gate(case_key, caller, event, drive=True)
    if gate:
        return gate
    if stop := emergency_stop.standing():
        return respond(409, emergency_stop.refusal_body(stop), event)
    case_id = case_key["case_id"]
    sqs.send_message(
        QueueUrl=AGENT_QUEUE_URL,
        MessageBody=json.dumps(
            {
                "case_id": case_id,
                "trigger": "manual",
                "subject": caller_identity(event).subject,
            }
        ),
        MessageGroupId=case_id,
        MessageDeduplicationId=_dedup_id(event),
    )
    logger.info("Enqueued manual run for case=%s", case_id)
    return respond(200, {"enqueued": True, "case_id": case_id}, event)


@route
def handler(event: dict) -> dict:
    method = event.get("httpMethod", "")
    path = event.get("path", "")
    params = event.get("pathParameters") or {}
    logger.info("Request: %s %s", method, path)

    case_key = None
    if params.get("case_id"):
        try:
            case_key = to_case_key(params["case_id"])
        except CaseKeyError:
            raise HttpError(400, "Invalid case_id") from None

    caller = CallerEntitlement.resolve(event)

    if method == "POST" and path.endswith("/enqueue"):
        return _enqueue(event, caller)
    if method == "PUT" and case_key and path.endswith("/rating"):
        return _case_pack_gate(case_key, caller, event) or _save_rating(
            case_key, event, caller
        )
    if method == "GET" and case_key and path.endswith("/ratings"):
        return _case_pack_gate(case_key, caller, event) or _rating_history(
            case_key, event
        )
    if method == "POST" and case_key and path.endswith("/reply"):
        return _reply(case_key, event, caller)

    if case_key:
        item = table.get_item(Key=case_key, ConsistentRead=True).get("Item")
        if not item:
            return respond(404, {"error": "Case not found"}, event)
        if not caller.may_see(item.get("pack_id")):
            return respond(403, _FORBIDDEN, event)
        return respond(200, item, event)

    qs = event.get("queryStringParameters") or {}
    if qs.get("key"):
        if set(case_query.params(event)) != {"key"}:
            raise HttpError(400, "key takes no other parameter", field="key")
        pack_id = qs["key"].partition(":")[0]
        if pack_id and not caller.may_see(pack_id):
            return respond(403, _FORBIDDEN, event)
        return _lookup_by_key(qs["key"], event)
    if path.endswith("/summary"):
        return _summary_route(caller, event)
    counting = path.endswith("/counts")
    try:
        raw = case_query.params(event)
        query = (case_query.parse_counts if counting else case_query.parse_list)(raw)
    except case_query.QueryError as error:
        raise HttpError(400, str(error), field=error.param) from None
    # An unentitled pack_id is refused: [] would claim the pack is empty.
    if any(not caller.may_see(p) for p in query.pack_ids):
        return respond(403, _FORBIDDEN, event)
    packs = list(query.pack_ids) or sorted(caller.visible_packs)
    if not packs:
        return respond(403, _FORBIDDEN, event)
    # The packs whose cases this caller may decide, by the gate the decision routes use.
    deciding = [p for p in packs if authorize(caller, p, "replied") is None]
    if counting:
        return _counts(packs, query, event, deciding=deciding)
    if query.view in DECIDER_VIEWS:
        packs = deciding
    return _list(packs, query, event)


def _save_rating(case_key: dict, event: dict, caller: CallerEntitlement) -> dict:
    """One rater's rating of a case. Ratings rank which cases become precedent.

    Appended as an event to `RatingEvents`, and kept as the current view under
    `ratings.<sub>`, so a second reviewer adds a vote and the same rater rating again
    overrides their own, which stays in the history. One transaction, every part
    conditional: the new event (never an existing id), the rater's previous event
    marked `valid: false` (only while it is valid), and the case's entry (only while it
    still names that previous event), so two saves by one rater cannot both win. The
    rater comes from the authorizer's claims, never from the body.

    A participant in a run on the case is refused (`rating_events.participants`). The
    roles recorded are the rater's in the pack now; only a rating with one counts
    toward the case's score (`rating_events.eligible_ratings`).

    `author` on the entry marks a pack author's comment. Only such a comment on a
    thumbs-down is proposed as a lesson (`_propose`), in the same transaction: a lesson
    is text later runs read, so it takes the same groups as writing a SOP, then a second
    author's approval (`api/lessons/index.py`). A newer rating from the same rater
    withdraws the lesson its previous one proposed (`_withdraw`).
    """
    body = json_body(event)
    rating = field(body, "rating")
    if rating not in ("positive", "negative"):
        raise HttpError(400, "rating must be 'positive' or 'negative'")
    name, sub = caller_identity(event)
    if not sub:
        return respond(401, {"error": "Authenticated operator is required"}, event)
    case = table.get_item(
        Key=case_key,
        ProjectionExpression=(
            "pack_id, process_type, #a, ratings, run_initiators, action_log"
        ),
        ExpressionAttributeNames={"#a": "attributes"},
        ConsistentRead=True,
    ).get("Item")
    if not case:
        return respond(404, {"error": "Case not found"}, event)
    if sub in rating_events.participants(case):
        return respond(409, {"error": rating_events.PARTICIPANT_REFUSAL}, event)
    pack_id = str(case.get("pack_id") or "")
    roles = {
        "author": caller.clears_author_floor() and caller.may_author(pack_id),
        "approver": authorize(caller, pack_id, "approved") is None,
        "case_worker": caller.may_process(pack_id),
    }
    comment = (field(body, "comment") or "")[: rating_events.MAX_RATIONALE]
    now = datetime.now(UTC).isoformat()
    rating_id = rating_events.new_rating_id(now)
    entry: dict = {
        "rating": rating,
        "name": name or sub,
        "at": now,
        "rating_id": rating_id,
        "roles": roles,
    }
    if comment:
        entry["comment"] = comment
        if roles["author"]:
            entry["author"] = True

    case_id = case_key["case_id"]
    ratings = case.get("ratings")
    previous = (ratings or {}).get(sub)
    previous = previous if isinstance(previous, dict) else None
    writes: list[dict] = []
    lesson = None
    if rating == "negative" and comment and roles["author"] and LESSON_PROPOSALS_TABLE:
        lesson, put = _propose(
            case, case_id, pack_id, sub, name or sub, comment, rating_id
        )
        if put:
            writes.append(put)
            entry["proposal_id"] = lesson["proposal_id"]
    if previous and previous.get("proposal_id") and LESSON_PROPOSALS_TABLE:
        withdraw = _withdraw(previous["proposal_id"], sub)
        if withdraw:
            writes.append(withdraw)
    overrides = previous.get("rating_id") if previous else None
    if previous and not overrides:
        # Rated before rating history and not migrated yet: record that rating too,
        # overridden by this one, so the history loses nothing.
        legacy = rating_events.migrated_event(case_id, pack_id, sub, previous)
        legacy |= {"valid": False, "invalidated_at": now}
        overrides = legacy["rating_id"]
        writes.append(_put_event(legacy))
    writes.append(
        _put_event(
            rating_events.event(
                rating_id=rating_id,
                case_id=case_id,
                pack_id=pack_id,
                sub=sub,
                name=name or sub,
                value=rating,
                rationale=comment or None,
                roles=roles,
                created_at=now,
                overrides=overrides,
                proposal_id=entry.get("proposal_id"),
            )
        )
    )
    if previous and previous.get("rating_id"):
        writes.append(
            {
                "Update": {
                    "TableName": RATING_EVENTS_TABLE,
                    "Key": {"case_id": case_id, "rating_id": previous["rating_id"]},
                    "UpdateExpression": "SET #v = :f, #i = :now",
                    "ConditionExpression": "#v = :t",
                    "ExpressionAttributeNames": {"#v": "valid", "#i": "invalidated_at"},
                    "ExpressionAttributeValues": {":f": False, ":t": True, ":now": now},
                }
            }
        )
    # Last: a refusal of this one, with no item, is the 404 below.
    writes.append(_case_view_update(case_key, sub, entry, ratings, previous))
    client = dynamodb.meta.client
    try:
        client.transact_write_items(TransactItems=writes)
    except client.exceptions.TransactionCanceledException as error:
        reason = (error.response.get("CancellationReasons") or [{}])[-1]
        if reason.get("Code") == "ConditionalCheckFailed" and not reason.get("Item"):
            return respond(404, {"error": "Case not found"}, event)
        return respond(
            409,
            {"error": "This case's ratings changed while you rated it; try again"},
            event,
        )
    return respond(
        200,
        {
            "saved": True,
            "rating": rating,
            "rating_id": rating_id,
            "rater": {"sub": sub, **entry},
            **({"lesson": lesson} if lesson else {}),
        },
        event,
    )


def _propose(
    case: dict,
    case_id: str,
    pack_id: str,
    sub: str,
    name: str,
    text: str,
    rating_id: str,
) -> tuple[dict, dict | None]:
    """`(what the response says, the queue Put or None)` for an author's thumbs-down
    comment. Screened for prompt attacks first, failing closed: a screen that cannot be
    asked proposes nothing, and the rating still saves. A refused text is stored
    retired by the screen, so it is on record and no author can approve it."""
    process_type = str(case.get("process_type") or "")
    scope = lesson_queue.scope_of((case.get("attributes") or {}).get("supplier_number"))
    if not (lesson_queue.storable(process_type) and lesson_queue.storable(scope)):
        return {"status": "not_proposed", "reason": lesson_queue.UNSTORABLE}, None
    global _bedrock
    try:
        _bedrock = _bedrock or boto3.client("bedrock-runtime")
        screened = lesson_queue.screen(
            _bedrock, LESSON_GUARDRAIL_ID, LESSON_GUARDRAIL_VERSION, text
        )
    except Exception:
        logger.exception("lesson screen unreachable")
        return {"status": "not_proposed", "reason": lesson_queue.UNSCREENED}, None
    item = lesson_queue.proposal(
        proposal_id=lesson_queue.new_id(),
        pack_id=pack_id,
        process_type=process_type,
        scope_vendor=scope,
        text=text,
        screened=screened,
        proposed_by=sub,
        proposed_by_name=name,
        excluded=rating_events.participants(case),
        now=int(time.time()),
        source_rating_id=rating_id,
        source_case=case_id,
    )
    said = {"status": "proposed", "proposal_id": item["proposal_id"]}
    if item["status"] != lesson_queue.PROPOSED:
        said = {**said, "status": "refused", "reason": lesson_queue.REFUSED}
    put = {
        "Put": {
            "TableName": LESSON_PROPOSALS_TABLE,
            "Item": item,
            "ConditionExpression": "attribute_not_exists(proposal_id)",
        }
    }
    return said, put


def _withdraw(proposal_id: str, sub: str) -> dict | None:
    """The queue update for the lesson the rater's previous rating proposed, or None.

    A proposed one retires (`source_withdrawn`). An approved one is only flagged
    `source_withdrawn`: runs keep reading it until an author retires it. Conditioned on
    the state read, so a review in between fails the save with a 409.
    """
    item = (
        dynamodb.Table(LESSON_PROPOSALS_TABLE)
        .get_item(Key={"proposal_id": proposal_id}, ConsistentRead=True)
        .get("Item")
    )
    status = (item or {}).get("status")
    if status == lesson_queue.PROPOSED:
        expression = "SET #s = :retired, retired_reason = :why, retired_by = :me, retired_at = :now"
        values = {
            ":retired": lesson_queue.RETIRED,
            ":why": "source_withdrawn",
            ":me": sub,
            ":now": int(time.time()),
        }
    elif status == lesson_queue.APPROVED:
        expression, values = "SET source_withdrawn = :t", {":t": True}
    else:
        return None
    return {
        "Update": {
            "TableName": LESSON_PROPOSALS_TABLE,
            "Key": {"proposal_id": proposal_id},
            "UpdateExpression": expression,
            "ConditionExpression": "#s = :was",
            "ExpressionAttributeNames": {"#s": "status"},
            "ExpressionAttributeValues": {**values, ":was": status},
        }
    }


def _put_event(item: dict) -> dict:
    return {
        "Put": {
            "TableName": RATING_EVENTS_TABLE,
            "Item": item,
            "ConditionExpression": "attribute_not_exists(rating_id)",
        }
    }


def _case_view_update(
    case_key: dict, sub: str, entry: dict, ratings: object, previous: dict | None
) -> dict:
    """The case's `ratings.<sub>`, conditioned on the entry as it was read.

    A case with no `ratings` yet takes the whole map, and only while it still has none:
    a nested SET needs the map to exist, and one transaction writes one item once.
    """
    if not isinstance(ratings, dict):
        expression = "SET #r = :map"
        condition = "attribute_exists(case_id) AND attribute_not_exists(#r)"
        names = {"#r": "ratings"}
        values: dict = {":map": {sub: entry}}
    else:
        expression = "SET #r.#me = :entry"
        names = {"#r": "ratings", "#me": sub, "#id": "rating_id"}
        values = {":entry": entry}
        if previous and previous.get("rating_id"):
            condition = "attribute_exists(case_id) AND #r.#me.#id = :previous"
            values[":previous"] = previous["rating_id"]
        else:
            condition = (
                "attribute_exists(case_id) AND attribute_exists(#r)"
                " AND attribute_not_exists(#r.#me.#id)"
            )
    return {
        "Update": {
            "TableName": TABLE_NAME,
            "Key": case_key,
            "UpdateExpression": expression,
            "ConditionExpression": condition,
            "ExpressionAttributeNames": names,
            "ExpressionAttributeValues": values,
            # Present on a refusal only when the case exists: missing is a 404.
            "ReturnValuesOnConditionCheckFailure": "ALL_OLD",
        }
    }


def _rating_history(case_key: dict, event: dict) -> dict:
    """`GET /cases/{case_id}/ratings`: every event, valid and overridden, newest first."""
    items = paginate(
        dynamodb.Table(RATING_EVENTS_TABLE).query,
        KeyConditionExpression="case_id = :c",
        ExpressionAttributeValues={":c": case_key["case_id"]},
        ScanIndexForward=False,
    )
    return respond(200, {"items": items}, event)


def _summary_route(caller: CallerEntitlement, event: dict) -> dict:
    """`GET /cases/summary`: what closed since `since`, per outcome, currency and day.

    One query per pack and done status on the query index from `since`; it reads each
    closed case's index entry in the window and no case whole.
    """
    now = datetime.now(UTC)
    try:
        query = case_query.parse_summary(case_query.params(event), now)
    except case_query.QueryError as error:
        raise HttpError(400, str(error), field=error.param) from None
    if any(not caller.may_see(p) for p in query.pack_ids):
        return respond(403, _FORBIDDEN, event)
    packs = list(query.pack_ids) or sorted(caller.visible_packs)
    if not packs:
        return respond(403, _FORBIDDEN, event)
    entries: list[tuple[dict, dict | None]] = []
    for pack_id in packs:
        fields = (registry.packs().get(pack_id) or {}).get("fields")
        for status in case_query.view_statuses("done"):
            start = None
            while True:
                page = table.query(
                    IndexName=case_query.INDEX,
                    KeyConditionExpression="#p = :p AND #s = :s AND #u >= :u",
                    ExpressionAttributeNames={
                        "#p": "pack_id",
                        "#s": "status",
                        "#u": "updated_at",
                    },
                    ExpressionAttributeValues={
                        ":p": pack_id,
                        ":s": status,
                        ":u": query.since.isoformat(),
                    },
                    **({"ExclusiveStartKey": start} if start else {}),
                )
                entries += [(item, fields) for item in page.get("Items", [])]
                start = page.get("LastEvaluatedKey")
                if not start:
                    break
    return respond(
        200,
        {
            "since": query.since.isoformat(),
            "until": now.isoformat(),
            "packs": packs,
            **case_query.summarize(entries, query.since, now),
        },
        event,
    )


def _chosen_option(
    case: dict, option_id: str | None
) -> tuple[dict | None, dict | None]:
    """`(option, set)`: the option a person chose out of the set the case offers, or
    `(None, set)` for a reply, which authorises nothing."""
    offered = decision_options.offered(case)
    if option_id is None:
        return None, offered
    if not offered:
        raise HttpError(409, "This case offers no options; reply instead")
    option = decision_options.choose(offered, option_id)
    if option is None or case.get("status") not in PARKED_ON_PERSON_STATUSES:
        raise HttpError(
            409,
            "That option is not one the case offers now",
            options=[o.get("id") for o in offered["options"]],
        )
    return option, offered


def _reply(case_key: dict, event: dict, caller: CallerEntitlement) -> dict:
    """Record an operator's reply, or a choice that makes no write, then queue it.

    Every reply takes `may_approve` (`authorize`): each resumes a run the run checks let
    write under the pack's limit. It is written to the case's action log before it is
    queued (`record_reply`), conditioned on the case not having settled. An approval
    or a denial, or a choice of an option with a write, answers 410: a write is decided on
    its proposal, so no approval is recorded here. A reply to a case whose run paused on a
    proposal answers 409: its turn would cancel the paused write before the agent read it
    (`agent/utils/approval_gate.py`), so the person decides that write on its card. A choice
    of an option still goes, since choosing one declines the write.
    """
    if not AGENT_QUEUE_URL:
        return respond(503, {"error": "Agent queue not configured"}, event)
    # Before anything is recorded: a decision resumes a run, and none starts while an
    # emergency stop stands. The person decides again once it is cleared.
    if stop := emergency_stop.standing():
        return respond(409, emergency_stop.refusal_body(stop), event)
    body = json_body(event)
    message = field(body, "message")
    if not message or not message.strip():
        raise HttpError(400, "message is required")
    if len(message) > _MAX_REPLY_CHARS:
        raise HttpError(413, f"message must be {_MAX_REPLY_CHARS} characters or fewer")
    option_id = field(body, "option")
    if option_id is not None and (
        not decision_options.valid_id(option_id) or "decision" in body
    ):
        raise HttpError(
            400, "option must be an option id, and replaces decision", field="option"
        )
    decision = field(body, "decision") or "replied"
    if decision not in _VALID_DECISIONS:
        raise HttpError(400, "decision must be 'approved', 'denied', or 'replied'")
    if decision != "replied":
        raise HttpError(410, _ON_ITS_PROPOSAL)

    item = table.get_item(
        Key=case_key,
        ProjectionExpression=(
            "pack_id, agent_traces, cost_summary, #a, action_log, #s, decision_options, "
            "open_proposal_id"
        ),
        ExpressionAttributeNames={"#a": "attributes", "#s": "status"},
        ConsistentRead=True,
    ).get("Item")
    if not item:
        return respond(404, {"error": "Case not found"}, event)
    pack_id = item.get("pack_id")
    # Before the options are read: a refusal must not name what the case offers.
    refusal = authorize(caller, pack_id, decision)
    if refusal == NOT_AN_APPROVER:
        logger.warning("refused approval on %s (pack %s)", case_key, pack_id)
        return respond(403, _NOT_AN_APPROVER, event)
    if refusal:
        return respond(403, _FORBIDDEN, event)
    if option_id is None and item.get("open_proposal_id"):
        raise HttpError(409, _ON_ITS_CARD, proposal_id=item["open_proposal_id"])
    option, offered = _chosen_option(item, option_id)
    # An option stored before options lost their writes approves nothing here either.
    if option is not None and option.get("write"):
        raise HttpError(410, _ON_ITS_PROPOSAL)
    if option is not None:
        decision = "chose"

    sender, subject = caller_identity(event)
    if not sender or not subject:
        return respond(401, {"error": "Authenticated operator is required"}, event)

    case_id = case_key["case_id"]
    try:
        record_reply(
            case_id,
            decision=decision,
            actor=subject,
            actor_display=sender,
            case=item,
            option=option,
            option_set=offered["set_id"] if offered else None,
        )
    except Settled:
        raise HttpError(
            409, "The case is already decided, or changed since it was read"
        ) from None
    payload = {
        "source": "console",
        "case_id": case_id,
        "sender": sender,
        # Verbatim: the entitled operator is the principal, as on their own `/runs`
        # prompt. The regex filter stays on SAP push, where the text
        # is someone else's; the guardrail's prompt-attack filter covers both.
        "message": message,
        "decision": decision,
        **(
            {"option": {"id": option["id"], "label": option["label"]}} if option else {}
        ),
    }
    sqs.send_message(
        QueueUrl=AGENT_QUEUE_URL,
        MessageBody=json.dumps(
            {
                "case_id": case_id,
                "trigger": "console-action",
                "payload": payload,
                "subject": subject,
            }
        ),
        MessageGroupId=case_id,
        MessageDeduplicationId=_dedup_id(event),
    )
    logger.info("Enqueued %s from the app for case=%s", decision, case_id)
    return respond(200, {"enqueued": True, "case_id": case_id}, event)
