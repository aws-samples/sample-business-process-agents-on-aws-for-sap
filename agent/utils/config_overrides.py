# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""Resolves the {{CONTACT_*}} / {{SYMBOL}} values SOPs cite: the contacts this stack
sets, and the operator overrides that win over a pack's limits.

Every path that hands SOP text to the model resolves here: the agent's
skill_router (prompt assembly), the `load_sop` Gateway tool (mid-case reload) and
`search_sap_sops` (knowledge search). If they held separate copies of the contact
directory, the override read or the placeholder rules, the prompt could state one
tolerance and a reloaded or searched SOP another, or hand the model a raw
`{{CONTACT_*}}` to copy into a notification. The agent image bundles this file and the
API layer symlinks it, so every Lambda reads the one copy.

Each value has one home, by kind (`kind`). A **rule** constant (a tolerance, an
escalation age) is the pack's alone: its value is pack content, versioned, and moves with
the pack's bundles, so no stack overrides it. A **contact** is the stack's alone, a row in
the config table: the pack's own (`contact#<pack_id>`), else the deployment's (`contact`),
else unset. A **limit** (`LIMIT_SYMBOLS`) is both: the pack carries the ceiling, and this
stack's override may only lower it.

A limit override layers over the pack's value, so an absent table, an empty table or a
failed read all mean "no override" and resolve the pack's value. A contact has no default
to fall back to, so a failed read raises (`contacts`): a run that retries beats one held
for a contact that is set.
"""

import logging
import os
import re
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

logger = logging.getLogger(__name__)

_CONTACT_NS = "contact"
_PACK_CONTACT_NS_PREFIX = "contact#"
_CONSTANT_NS_PREFIX = "constant#"
#: A contact key as the table stores it: `{{CONTACT_AP_TEAM}}` is `ap_team`.
CONTACT_KEY_RE = re.compile(r"[a-z][a-z0-9_]*")
#: A contact's address. Loose on the local part and strict on the shape: it rejects
#: typos, it is not an RFC 5322 parser.
CONTACT_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(\.[^@\s.]+)+$")

# One pattern for both symbol families: a contact placeholder is just a symbol
# whose name starts with CONTACT_. Two patterns drifted once — the narrower one
# excluded digits, so {{CONTACT_TIER1_OWNER}} resolved on the load_sop path and
# reached the model verbatim in the injected prompt.
_PLACEHOLDER_RE = re.compile(r"\{\{([A-Z][A-Z0-9_]*)\}\}")

#: The constants a stack may override, and only downwards: the pack's value is the
#: ceiling on what the agent writes to SAP without a human (`pack_tiers.LIMIT_SYMBOLS`,
#: which the API layer holds; a test keeps the two equal).
LIMIT_SYMBOLS = frozenset({"AUTO_WRITE_LIMIT_USD", "DUAL_APPROVAL_LIMIT_USD"})

RULE, LIMIT, CONTACT = "rule", "limit", "contact"

_table = None
#: `(pack_id, symbol)` rule overrides already logged, so a stale row warns once per
#: process rather than on every case.
_ignored: set = set()


def kind(symbol: str) -> str:
    """`contact`, `limit` or `rule`: which of the three homes the symbol's value has."""
    if symbol.startswith("CONTACT_"):
        return CONTACT
    return LIMIT if symbol in LIMIT_SYMBOLS else RULE


def _get_table():
    """None when CONFIG_TABLE is unset — local dev and pre-P3 deployments."""
    global _table
    if _table is None:
        name = os.environ.get("CONFIG_TABLE")
        if not name:
            return None
        _table = boto3.resource("dynamodb").Table(name)
    return _table


def _query(namespace: str, strict: bool = False) -> dict:
    """{config_key: value} for one namespace, or {} if anything goes wrong, unless
    `strict`, which raises instead.

    Deliberately not cached: an operator who saves a tolerance or a contact expects the
    next case to use it, and the agent container outlives any sane TTL. One Query per
    case resolution is cheaper than a config edit that appears to do nothing.
    """
    table = _get_table()
    if table is None:
        return {}
    try:
        items = table.query(KeyConditionExpression=Key("namespace").eq(namespace)).get(
            "Items", []
        )
    except Exception as e:
        if strict:
            raise
        # Falling back to the pack's value is the safe direction: the SOP still
        # names a real threshold, just not the lowered one.
        logger.warning(f"Config override read failed for {namespace!r}: {e}")
        return {}
    return {i["config_key"]: i["value"] for i in items if "value" in i}


def pack_contact_namespace(pack_id: str) -> str:
    return _PACK_CONTACT_NS_PREFIX + pack_id


def contact_rows(pack_id: str = "") -> tuple[dict, dict]:
    """`(deployment, pack)`: this stack's contact rows, `{key: address}` as stored.
    Raises when the table cannot be read."""
    deployment = _query(_CONTACT_NS, strict=True)
    pack = _query(pack_contact_namespace(pack_id), strict=True) if pack_id else {}
    return deployment, pack


def contacts(pack_id: str = "") -> dict:
    """{CONTACT_<KEY>: address}: the deployment's contacts, the pack's own over them.
    Keyed to match the placeholder, not the table. Raises when the table cannot be
    read: with no default behind it, an empty answer would hold every case."""
    deployment, pack = contact_rows(pack_id)
    return {f"CONTACT_{k.upper()}": v for k, v in {**deployment, **pack}.items()}


def constant_overrides(pack_id: str) -> dict:
    """{SYMBOL: value} for one pack's write limits. Values are Decimal from DynamoDB.

    Only `LIMIT_SYMBOLS`: a rule constant's value is the pack's, so a row overriding
    one (left from a release that took them) is ignored, and logged once.
    """
    if not pack_id:
        return {}
    rows = _query(_CONSTANT_NS_PREFIX + pack_id)
    for symbol in sorted(set(rows) - LIMIT_SYMBOLS):
        if (pack_id, symbol) not in _ignored:
            _ignored.add((pack_id, symbol))
            logger.warning(
                f"Ignoring the stack override of rule constant {symbol} for {pack_id}: "
                "its value is the pack's. Set it in the pack and delete the row."
            )
    return {k: v for k, v in rows.items() if k in LIMIT_SYMBOLS}


def _plain(value):
    """A DynamoDB Decimal as the JSON int or float it was written as."""
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def effective_constants(declared: dict, overrides: dict, origin: str = "pack") -> dict:
    """`{SYMBOL: {"value", "kind", "source"}}` for a pack's declared constants.

    `origin` names the pack's value (`pack v7`). A limit override applies only while it
    is below the pack's ceiling, so a later version that lowers the ceiling is never
    widened by an older override; a rule constant takes no override at all.
    """
    rows = {}
    for symbol, ceiling in declared.items():
        row = {"value": _plain(ceiling), "kind": kind(symbol), "source": origin}
        lower = overrides.get(symbol) if row["kind"] == LIMIT else None
        try:
            lowered = lower is not None and Decimal(str(lower)) < Decimal(str(ceiling))
        except ArithmeticError:  # not a number: the ceiling holds
            lowered = False
        if lowered:
            row.update(
                value=_plain(lower),
                source=f"stack override (lowered from {_plain(ceiling)})",
            )
        rows[symbol] = row
    return rows


def effective_contacts(deployment: dict, pack: dict, cited=()) -> dict:
    """`{CONTACT_<KEY>: {"value", "kind", "source"}}` from the deployment's rows, the
    pack's rows and the keys its SOPs `cite`, all keyed as stored (`ap_team`). `source`
    is `pack`, `deployment` or None for a cited contact nobody set."""

    def row(key: str) -> dict:
        if key in pack:
            return {"value": pack[key], "kind": CONTACT, "source": "pack"}
        if key in deployment:
            return {"value": deployment[key], "kind": CONTACT, "source": "deployment"}
        return {"value": None, "kind": CONTACT, "source": None}

    return {
        f"CONTACT_{key.upper()}": row(key)
        for key in sorted({*deployment, *pack, *cited})
    }


def unset_contacts(text: str) -> list[str]:
    """The `CONTACT_*` placeholders still in `text` after `substitute`: the contacts a
    case would need that nobody set."""
    return sorted(
        {s for s in _PLACEHOLDER_RE.findall(text) if s.startswith("CONTACT_")}
    )


def resolved_constants(declared: dict, overrides: dict) -> dict:
    """`{SYMBOL: value}`: a pack's declared constants with this stack's limit
    `overrides` (`constant_overrides`) applied. What every reader of the numbers uses."""
    return {
        s: row["value"] for s, row in effective_constants(declared, overrides).items()
    }


def effective_values(declared: dict, pack_id: str, origin: str, cited=()) -> dict:
    """Every symbol a pack's SOPs can cite, read live: its constants and its contacts
    (those set, and the `cited` keys), each with its value, kind and source."""
    return {
        **effective_contacts(*contact_rows(pack_id), cited),
        **effective_constants(declared, constant_overrides(pack_id), origin),
    }


def substitute(text: str, contacts: dict, constants: dict, pack_id: str = "") -> str:
    """Resolve every {{SYMBOL}} in `text`: a contact from `contacts`, a limit override
    while it is lower than the pack's value, and a rule as the pack has it.

    Args:
        text: SOP or prompt text.
        contacts: `contacts(pack_id)`, keyed `CONTACT_<KEY>`.
        constants: the owning pack's declared `constants` block.
        pack_id: whose constant namespace to read overrides from. Empty means
            the constants are already resolved.

    A symbol neither map declares is left verbatim: a silently-blank threshold
    would have the agent compare against nothing and report the comparison as
    done, where a visible `{{...}}` is an obvious defect.

    A symbol declared with no value counts as undeclared for the same reason:
    substituting `None` would put the literal string "None" in front of the model as
    an address to email.
    """
    # Keyed on the declared symbols only: an override for a symbol this pack never
    # declared cannot introduce one, and only a limit takes an override at all.
    constants = resolved_constants(constants, constant_overrides(pack_id))

    def _resolved(source: dict, symbol: str):
        """The rendered value, or None if `source` carries no usable one.

        Not a falsiness check: a threshold of 0 is a real tolerance and must
        substitute, where an unset contact must not.
        """
        if symbol not in source:
            return None
        value = source[symbol]
        if value is None:
            return None
        rendered = str(value)
        return rendered if rendered.strip() else None

    def _replace(match):
        symbol = match.group(1)
        for source in (contacts, constants):
            rendered = _resolved(source, symbol)
            if rendered is not None:
                return rendered
        return match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, text)
