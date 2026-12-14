# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Which Gateway tools a run holds, and the audit headers every Gateway call carries.

The Gateway is shared by every use case on the platform, so a tool is matched by its
full, target-prefixed name (`business-operations-case-management___get_case_state`),
never by the bare tool name another tenant's target may also use. A run only ever sees
this use case's own targets and the SAP layer's, where the layer holds it to its claim,
and the knowledge layer's tools the runtime names by full name in `KNOWLEDGE_TOOLS`.

Pure stdlib so the unit suite can import it (basic_agent.py pulls in strands and mcp):
`create_gateway_client` imports the kit's Gateway client (`utils/gateway.py`, linked from
`sap_kit/agent/gateway.py`) only when it is called.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger(__name__)

#: Every target of this use case starts with one: its own, and the SAP layer's
#: (business_operations/names.py, layers/sap/lib/sap_layer/names.py).
TARGET_PREFIXES = ("business-operations-", "sap-")
TOOL_SEPARATOR = "___"
#: The SAP layer's targets, one per system: `sap-<system>`.
SAP_TARGET_PREFIX = "sap-"
#: The knowledge layer's targets, `kb-<base>`, and the one tool a run may hold there.
KNOWLEDGE_TARGET_PREFIX = "kb-"
KNOWLEDGE_TOOL = "Retrieve"

# The bare tool names the agent must never hold, on any of our targets: the
# SOP management tools, which read, rewrite and delete SOPs across every pack. No target
# here serves them (SOP writes go through `/packs/{pack_id}/sops`); the denial stays so
# a target that
# ever does is never the agent's. A routed run passes its pack's `gateway_tools` as an
# allowlist, but a discovery run passes None, so this is the only thing that would
# withhold them there.
_AGENT_DENIED_TOOLS = frozenset(
    {"list_sops", "get_sop", "put_sop", "delete_sop", "sync_sops"}
)

#: The tools that change a document in SAP. Reused by `write_gate.py`, so a fifth one
#: cannot be withheld from a read-only run while the write guards ignore it.
#: `odata_delete` is here too although the SAP layer refuses it for every caller.
SAP_WRITE_TOOLS = frozenset(
    {"odata_create", "odata_update", "odata_delete", "odata_function_import"}
)

# Every tool that leaves a mark outside the run, withheld from a read-only run (a
# rehearsal, or a conversation turn), so the model is never offered them. The boundary
# is the run grant's `rehearsal` or `ask`, on which the run checks refuse the same tools
# (business_operations_check/run_checks.py).
_READ_ONLY_DENIED_TOOLS = SAP_WRITE_TOOLS | {
    "update_case_state",
    "send_notification",
}

# A discovery run (no routed pack) reads: it has no case to write for, so no SAP write
# and no notification.
_DISCOVERY_DENIED_TOOLS = SAP_WRITE_TOOLS | {"send_notification"}


#: The run grant's secret arrives from the invoker on this header (the runtime allowlists
#: it in business_operations/runtime.py) and goes to the Gateway on the next one, which
#: the run checks read and no target's header allowlist names. It is not an audit header: it
#: never reaches a target, the prompt, the trace or Memory.
RUNTIME_GRANT_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Custom-Run-Grant"
GATEWAY_GRANT_HEADER = "x-business-operations-run-grant"


def audit_headers(audit_context: dict | None) -> dict[str, str]:
    """The `x-audit-*` headers. The run checks refuse a gated call without the correlation id,
    which names the run grant the invoker wrote."""
    ctx = audit_context or {}
    return {
        f"x-audit-{name}": ctx[key]
        for name, key in (
            ("correlation-id", "correlation_id"),
            ("initiator", "initiator"),
            ("trigger", "trigger"),
        )
        if ctx.get(key)
    }


def permitted(
    full_name: str,
    allowed_tools: list[str] | None,
    read_only: bool = False,
    sap_system: str | None = None,
    knowledge_tools: frozenset[str] = frozenset(),
) -> bool:
    """Whether a run may hold the Gateway tool `full_name` (`<target>___<tool>`).

    A pack that names its `sap_system` holds that system's SAP tools and no other's.
    `knowledge_tools`, the knowledge layer's reads this deployment claims, every run
    holds, whatever its pack lists: they are matched by full name, so another base
    stays hidden.
    """
    if full_name in knowledge_tools and is_knowledge_read(full_name):
        return True
    target, sep, tool = full_name.partition(TOOL_SEPARATOR)
    if not sep or not target.startswith(TARGET_PREFIXES):
        return False
    if (
        sap_system
        and target.startswith(SAP_TARGET_PREFIX)
        and target != f"{SAP_TARGET_PREFIX}{sap_system}"
    ):
        return False
    denied = _AGENT_DENIED_TOOLS | (
        _READ_ONLY_DENIED_TOOLS if read_only else frozenset()
    )
    if allowed_tools is None:
        denied |= _DISCOVERY_DENIED_TOOLS
    if tool in denied:
        return False
    return allowed_tools is None or full_name in set(allowed_tools)


def is_knowledge_read(full_name: str) -> bool:
    """`kb-<base>___Retrieve`: a read, so it holds in a rehearsal or an ask turn too."""
    target, sep, tool = full_name.partition(TOOL_SEPARATOR)
    return (
        bool(sep)
        and target.startswith(KNOWLEDGE_TARGET_PREFIX)
        and target != KNOWLEDGE_TARGET_PREFIX
        and tool == KNOWLEDGE_TOOL
    )


def knowledge_tools() -> frozenset[str]:
    """`KNOWLEDGE_TOOLS`, set by the runtime stack (business_operations/runtime.py): the
    knowledge layer's reads every run holds. Only `kb-<base>___Retrieve` names count, so
    a stray entry cannot hand a run another target's tool, a write among them."""
    names = {t.strip() for t in os.environ.get("KNOWLEDGE_TOOLS", "").split(",")}
    names.discard("")
    ignored = sorted(n for n in names if not is_knowledge_read(n))
    if ignored:
        logger.warning(
            "KNOWLEDGE_TOOLS: ignoring %s, not kb-<base>___Retrieve", ignored
        )
    return frozenset(names - set(ignored))


def bare_names(registered: list[str]) -> dict[str, str]:
    """`{full name: bare name}` for the Gateway tools the model sees by their bare name,
    which is what SOP text names.

    A name only one target serves is made bare. A name several serve keeps its target:
    every SAP system serves the same tools, and a run with no `sap_system` (a discovery
    run over two systems) is offered both. Raises when a bare name would replace a tool
    already registered under it.
    """
    by_bare: dict[str, list[str]] = {}
    for name in registered:
        _target, sep, bare = name.partition(TOOL_SEPARATOR)
        if sep:
            by_bare.setdefault(bare, []).append(name)
    for bare, full in by_bare.items():
        if bare in registered:
            raise ValueError(
                f"Gateway tool {full[0]!r} would replace the tool {bare!r}"
            )
    return {full[0]: bare for bare, full in by_bare.items() if len(full) == 1}


def build_tool_filters(
    allowed_tools: list[str] | None,
    read_only: bool = False,
    sap_system: str | None = None,
) -> dict:
    """Strands `tool_filters`: the pack's allowlist of full names, minus what is denied.

    `allowed_tools=None` means no pack was routed: every tool on this use case's own
    targets, minus the denylist, the SAP writes and send_notification, rather than
    nothing.
    """
    # An empty list grants nothing; only None (no pack routed) means the denylists alone.
    allowed = None if allowed_tools is None else list(allowed_tools)
    knowledge = knowledge_tools()

    def permit(tool) -> bool:
        return permitted(tool.mcp_tool.name, allowed, read_only, sap_system, knowledge)

    return {"allowed": [permit]}


def create_gateway_client(
    allowed_tools: list[str] | None = None,
    audit_context: dict | None = None,
    read_only: bool = False,
    bearer: str | None = None,
    sap_system: str | None = None,
    run_grant: str | None = None,
):
    """The kit's Gateway client, holding the tools `build_tool_filters` permits and sending
    the audit headers and the run grant's secret on every call.

    `bearer`: a person's verified token (identity.forwarded_user_token) to call the Gateway
    with instead of the vault's machine token. `sap_system`: the pack's, whose SAP tools are
    the only SAP tools the run holds. `run_grant`: the secret of the run's grant, which the
    run checks require beside the run id.
    """
    from .gateway import gateway_client

    (permit,) = build_tool_filters(
        allowed_tools, read_only=read_only, sap_system=sap_system
    )["allowed"]
    logger.info(
        "Gateway tool filter: %s%s",
        allowed_tools or "discovery (own targets, no SAP writes)",
        ", read only" if read_only else "",
    )
    return gateway_client(
        permit,
        headers={**audit_headers(audit_context), GATEWAY_GRANT_HEADER: run_grant or ""},
        bearer=bearer,
    )
