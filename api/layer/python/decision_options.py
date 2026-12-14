# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The outcomes a person may choose between when the agent stops for a decision.

The agent records them with `update_case_state` (`case_management/handler.py`). An option
makes no write: the person's choice comes back to the run as a reply, the agent then makes
that outcome's write, and a write that needs people waits on its own proposal
(`sap_kit/agent/approvals.py`), decided on `/proposals/{id}`. So no choice here can approve
a write.

Everything here is pure: the case tool narrows what the model sent, and the reply route
picks an option out of what the case holds.
"""

from __future__ import annotations

import hashlib
import json
import re

MIN_OPTIONS, MAX_OPTIONS = 2, 6
MAX_LABEL, MAX_EFFECT = 80, 240
_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class OptionsError(ValueError):
    """The options the model sent are not a set a person can choose from."""


def valid_id(value: object) -> bool:
    return isinstance(value, str) and bool(_ID.match(value))


def _text(value: object, name: str, limit: int, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise OptionsError(f"{where}: {name} is required")
    value = value.strip()
    if len(value) > limit or _CONTROL.search(value):
        raise OptionsError(
            f"{where}: {name} must be one line of at most {limit} characters"
        )
    return value


def narrow(raw: object) -> list[dict]:
    """The model's options, checked and narrowed, in its order. Raises OptionsError."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise OptionsError("decision_options must be a list") from None
    if not isinstance(raw, list) or not MIN_OPTIONS <= len(raw) <= MAX_OPTIONS:
        raise OptionsError(
            f"decision_options must list {MIN_OPTIONS}-{MAX_OPTIONS} options"
        )
    options, ids = [], set()
    for i, option in enumerate(raw):
        where = f"decision_options[{i}]"
        if not isinstance(option, dict):
            raise OptionsError(f"{where} must be an object")
        if "write" in option:
            raise OptionsError(
                f"{where}: an option makes no write. Offer the outcomes; once the person "
                "picks one, make its write, which waits for approval when it needs one"
            )
        unknown = set(option) - {"id", "label", "effect"}
        if unknown:
            raise OptionsError(f"{where}: unknown keys {sorted(unknown)}")
        if not valid_id(option.get("id")) or option["id"] in ids:
            raise OptionsError(
                f"{where}: id must be a distinct snake_case identifier of at most 40"
            )
        ids.add(option["id"])
        options.append(
            {
                "id": option["id"],
                "label": _text(option.get("label"), "label", MAX_LABEL, where),
                "effect": _text(option.get("effect"), "effect", MAX_EFFECT, where),
            }
        )
    return options


def set_id(options: list[dict]) -> str:
    return hashlib.sha256(
        json.dumps(options, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()[:16]


def offered(case: dict) -> dict | None:
    """The case's option set as stored, or None when it offers none."""
    block = case.get("decision_options")
    if (
        isinstance(block, dict)
        and isinstance(block.get("set_id"), str)
        and isinstance(block.get("options"), list)
        and block["options"]
    ):
        return block
    return None


def choose(block: dict, option_id: str) -> dict | None:
    """The option with this id in the set, or None."""
    return next(
        (
            o
            for o in block["options"]
            if isinstance(o, dict) and o.get("id") == option_id
        ),
        None,
    )
