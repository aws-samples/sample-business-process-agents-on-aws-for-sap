# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Proposals API: the kit's approvals routes, behind this API's authorizer.

    GET  /proposals/{proposal_id}           the proposal as stored, its status and approvals
    POST /proposals/{proposal_id}/approve   {option_id, digest}
    POST /proposals/{proposal_id}/deny

`entitlement.admit` runs first (`api_http.route`): the app client, a member of the
users group. Then `approvals_api.answer` (sap_kit/runs/approvals_api.py, linked into the
layer) decides with the caller's verified claims: the stop, the allowlist, self-approval
(SELF_APPROVAL, off in production), the approvers already recorded, and this use case's own
rules in `run_hooks.py` (`on_approve`, `approvals_required`). The last approval, or a denial,
starts the invoker with the proposal's id alone.
"""

import approvals_api
from api_http import json_body, respond, route
from entitlement import caller_claims
from webapp_api import forwarded_bearer


@route
def handler(event):
    # Only the proposals: the kit's `/stop` lets any user pull or clear the stop, and this
    # use case's stop is the admins' `/deployment/stop`, with its sweep and alert.
    if not str(event.get("resource") or "").startswith("/proposals/"):
        return respond(404, {"error": "no such route"}, event)
    method = event.get("httpMethod", "")
    body = json_body(event) if method == "POST" else {}
    status, answer = approvals_api.answer(
        event.get("resource"),
        method,
        (event.get("pathParameters") or {}).get("proposal_id"),
        body,
        caller_claims(event),
        forwarded_bearer(event),
    )
    return respond(status, answer, event)
