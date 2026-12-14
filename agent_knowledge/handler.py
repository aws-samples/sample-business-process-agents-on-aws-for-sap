# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""
Agent Knowledge Gateway Tool Lambda

Read-only evidence for the agent:
  get_precedent      — what happened on comparable cases, with case_id + sop_version
  check_vendor_risk  — vendor relationship paths up to 3 hops

Evidence, never instructions: the SOP decides, these tools report. There is no
write tool, so the agent cannot author its own precedent mid-case. Precedents and vendor
edges are Aurora rows, from the exemplar builder and the operator's `knowledge-load`, and
are served only with agent knowledge on. Lessons are approved records in the lessons
Memory, served with `knowledge.lessons` on, each checked against its queue item
(`lesson_queue.read`); without Aurora this function serves `get_precedent` for them alone.
"""

import json
import logging
import os
import time

import boto3
import queries

logger = logging.getLogger()
logger.setLevel(logging.INFO)

# Empty without agent knowledge: no precedent, no vendor risk.
CLUSTER_ARN = os.environ.get("CLUSTER_ARN", "")
SECRET_ARN = os.environ.get("SECRET_ARN", "")
DATABASE_NAME = os.environ.get("DATABASE_NAME", "")
# Empty with lessons off.
LESSONS_MEMORY_ID = os.environ.get("LESSONS_MEMORY_ID", "")
LESSON_PROPOSALS_TABLE = os.environ.get("LESSON_PROPOSALS_TABLE", "")

_data_client = None
_clients: dict = {}

if LESSONS_MEMORY_ID:
    import lesson_queue

    # At cold start: without its pinned boto3 every lesson read would fail quietly.
    lesson_queue.require_memory_sdk()


def _data():
    global _data_client
    if _data_client is None:
        _data_client = boto3.client("rds-data")
    return _data_client


def _query(sql: str, params: dict) -> list[dict]:
    """Run one read. Named parameters only — agent input never enters SQL text."""
    # 5 tries 4 s apart fits a resume inside the function's 30 s timeout.
    resp = queries.execute(
        _data(),
        attempts=5,
        wait=4,
        resourceArn=CLUSTER_ARN,
        secretArn=SECRET_ARN,
        database=DATABASE_NAME,
        sql=sql,
        parameters=[
            {"name": k, "value": {"stringValue": str(v)}} for k, v in params.items()
        ],
        formatRecordsAs="JSON",
    )
    return json.loads(resp.get("formattedRecords") or "[]")


def _get_precedent(event: dict) -> dict:
    process_type = event.get("process_type")
    if not process_type:
        return {"error": "process_type is required"}

    supplier_number = event.get("supplier_number") or ""
    band = queries.amount_band(event.get("amount") or 0)
    params = {
        "process_type": process_type,
        "supplier_number": supplier_number,
        "amount_band": band,
    }

    precedents = (
        queries.shape_precedent(_query(queries.PRECEDENT_SQL, params))
        if CLUSTER_ARN
        else []
    )
    lessons = _lessons(process_type, supplier_number)

    return {
        "precedents": precedents,
        "lessons": lessons,
        "amount_band": band,
        "note": (
            "Evidence only. The SOP governs the disposition — cite case_id and "
            "sop_version if a precedent informs your reasoning."
        ),
    }


def _client(name: str):
    if name not in _clients:
        _clients[name] = (
            boto3.resource("dynamodb") if name == "dynamodb" else boto3.client(name)
        )
    return _clients[name]


def _queue_items(proposal_ids: list[str]) -> dict[str, dict]:
    """The queue items of these proposals. One that is not returned counts as not
    approved, so its record is not read."""
    if not proposal_ids:
        return {}
    out = _client("dynamodb").batch_get_item(
        RequestItems={
            LESSON_PROPOSALS_TABLE: {
                "Keys": [{"proposal_id": p} for p in proposal_ids],
                "ConsistentRead": True,
            }
        }
    )
    return {
        i["proposal_id"]: i
        for i in out.get("Responses", {}).get(LESSON_PROPOSALS_TABLE, [])
    }


def _lessons(process_type: str, supplier_number: str) -> list[dict]:
    """Approved lessons for this process type and supplier. The pack, and so the
    namespace, comes from the registry, never from the model. Lessons off, or an
    unknown process type, read none; so does a Memory or queue that cannot be reached,
    which only stops teaching."""
    if not LESSONS_MEMORY_ID:
        return []
    import lesson_queue
    import registry

    try:
        registry.refresh_for_request()
        pack_id = registry.process_type_pack_map().get(process_type)
        if not pack_id:
            return []
        return lesson_queue.read(
            _client("bedrock-agentcore"),
            LESSONS_MEMORY_ID,
            _queue_items,
            pack_id=pack_id,
            process_type=process_type,
            supplier=supplier_number,
            now=int(time.time()),
        )
    except Exception:
        logger.exception("lesson read failed")
        return []


def _check_vendor_risk(event: dict) -> dict:
    if not CLUSTER_ARN:
        return {"error": "check_vendor_risk needs agent knowledge, which is off"}
    supplier_number = event.get("supplier_number")
    if not supplier_number:
        return {"error": "supplier_number is required"}

    rows = queries.shape_vendor_risk(
        _query(queries.VENDOR_RISK_SQL, {"supplier_number": supplier_number})
    )
    return {
        "checked": supplier_number,
        "related_vendors": rows,
        "max_depth": queries.MAX_DEPTH,
        "note": (
            "Each entry carries the traversal path — cite the chain rather than "
            "asserting a relationship. An empty list means no recorded edges, "
            "not an absence of risk."
        ),
    }


def handler(event, context):
    # The Gateway sets the tool name; a plain invoke has none. This turns away a
    # mistaken direct call only: the Gateway role's invoke grant is the control.
    try:
        full = context.client_context.custom["bedrockAgentCoreToolName"]
    except (AttributeError, KeyError, TypeError):
        return {"error": "No tool name: call this through the AgentCore Gateway"}
    tool = full.split("___", 1)[-1]
    logger.info("tool=%s args=%s", tool, json.dumps(sorted(event)))
    try:
        if tool == "get_precedent":
            result = _get_precedent(event)
        elif tool == "check_vendor_risk":
            result = _check_vendor_risk(event)
        else:
            return {"error": f"Unknown tool: {tool}"}
        if "error" in result:
            return result
        return {"content": [{"type": "text", "text": json.dumps(result)}]}
    except Exception as e:  # a tool error, not a Lambda failure
        logger.exception("agent knowledge lookup failed")
        return {"error": f"Agent knowledge lookup failed: {type(e).__name__}"}
