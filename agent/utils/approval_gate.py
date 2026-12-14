# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Which SAP writes wait for people: the kit's ApprovalHook, with this use case's rule.

A write the Gateway check admits without people (under the pack's auto-write limit, its guards
passed) goes unattended. A write the check or a write guard refuses as needing people says
APPROVAL_NEEDED; `Needs` records that write's digest, and the same call made again is one the
hook pauses on the kit's interrupt: the proposal is stored, the run ends, and people decide it
on `/proposals/{id}`. The check decides every write either way, so a write this module
misjudges is refused there, never made.

`thread_inputs` serves a thread paused on such a write: a resume cancels every other open
wait, and a new turn cancels them all first (`approvals.completing_resume`,
`cancelling_input`).
"""

from __future__ import annotations

import json
import os

from . import approvals, proposal

#: The sentence the check (business_operations_check/run_checks.py) and the write guards end
#: a refusal with when a person may approve the write; a test keeps the two copies equal.
APPROVAL_NEEDED = "This write needs a person's approval: make the same call again and it waits for one"


def _text(result) -> str:
    return " ".join(
        c.get("text", "")
        for c in (result or {}).get("content") or []
        if isinstance(c, dict)
    )


class Needs:
    """The digests of this invocation's writes that a refusal said need people.

    ponytail: per invocation; a run that ends between the refusal and the retry is refused
    once more on its next try, which records it again.
    """

    def __init__(self, allowed: dict, aliases: dict[str, str]):
        self._allowed, self._aliases = allowed, aliases
        self.digests: set[str] = set()

    def unattended(self, _target: str, write: dict) -> bool:
        return proposal.digest(write) not in self.digests

    def after(self, event) -> None:
        use = event.tool_use
        if APPROVAL_NEEDED not in _text(event.result):
            return
        _target, _, bare = self._aliases.get(use["name"], use["name"]).partition("___")
        args = use.get("input") if isinstance(use.get("input"), dict) else {}
        entity = args.get(
            "function_name" if bare == "odata_function_import" else "entity_set"
        )
        rule = (self._allowed.get(args.get("service_name")) or {}).get(entity) or {}
        digest = proposal.call_digest(bare, args, key_names=rule.get("key"))
        if digest:
            self.digests.add(digest)


def approval_hook(
    *, run: dict, client, registered: list[str], renames: dict[str, str]
) -> tuple[approvals.ApprovalHook | None, Needs | None]:
    """The run's ApprovalHook and its `Needs`, or (None, None) when no Proposals table is
    configured; the Gateway check then decides every write alone, as it does anyway.

    `registered` is the tool names as the Gateway serves them, `renames` the bare names the
    model sees them by (mcp_topology.bare_names).
    """
    table = os.environ.get("PROPOSALS_TABLE")
    if not table:
        print("[APPROVALS] no PROPOSALS_TABLE: no write can wait for people")
        return None, None
    import boto3

    allowed = json.loads(os.environ.get("APPROVALS_ALLOWED") or "{}")
    aliases = {bare: full for full, bare in renames.items()}
    needs = Needs(allowed, aliases)
    hook = approvals.ApprovalHook(
        run=run,
        table=boto3.resource("dynamodb").Table(table),
        targets={
            name.partition("___")[0]
            for name in registered
            if name.startswith("sap-") and "___" in name
        },
        allowed=allowed,
        call=approvals.mcp_call(client),
        unattended=needs.unattended,
        aliases=aliases,
    )
    return hook, needs


async def thread_inputs(adapter, input_data, session_manager):
    """`(cancel, input_data)` for the adapter's run on this thread: the input with any other
    open wait cancelled on a resume, and on a new turn over a paused thread the input that
    cancels its waits first (None when nothing waits).

    The thread's agent is built here, as the adapter would on its run, so its paused
    interrupts are read from the session before the run starts.
    """
    thread_id = input_data.thread_id or "default"
    agent = adapter._agents_by_thread.get(thread_id)
    if agent is None:
        # ag_ui_strands' override point for building a thread's agent.
        agent = await adapter._build_thread_agent(input_data, session_manager)
        adapter._agents_by_thread[thread_id] = agent
    input_data = approvals.completing_resume(agent, input_data)
    return approvals.cancelling_input(agent, input_data), input_data
