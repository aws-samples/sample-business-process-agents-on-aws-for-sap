# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The exemplar document: past resolutions of a process type, as structure only.

`pipeline/exemplar_builder.py` writes it and `skill_router` reads it into the system
prompt. An example holds a case id, the ordered tool names, the disposition, the SOP
version and a segment count, each checked against a closed pattern. No text that a run
read or wrote goes in: not a tool result, not a thought, not a document. A field planted
in SAP, a person's reply or the model's own reasoning therefore has nowhere to land.

Both sides check the same patterns. The builder drops what fails; the reader refuses the
whole file, because a file that fails came from something other than the builder (or
from the builder's old free-text format, which this replaces at the same key).

Stdlib only: the API layer links this file, and the pipeline Lambdas import it there.
"""

from __future__ import annotations

import json
import re

FORMAT = 2
MAX_TOOLS = 40

# `<target>___<tool>` or a bare tool name, each part at most 64 characters.
TOOL_NAME = re.compile(r"^[A-Za-z0-9_-]{1,64}(___[A-Za-z0-9_-]{1,64})?$")
# A pack's snake_case label, or `<op>[:<entity>]` read off the last SAP write.
DISPOSITION = re.compile(r"^[a-z][a-z0-9_]{0,63}(:[A-Za-z0-9_]{1,64})?$")
SOP_VERSION = re.compile(r"^[A-Za-z0-9._-]{1,32}$")
CASE_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
#: The build's manifest in the same bucket: the cases it picked and the ratings it counted.
MANIFEST = re.compile(r"^builds/[0-9]{8}T[0-9]{6}Z\.json$")

_KEYS = ("case_id", "tools", "disposition", "sop_version", "segments")


def tool_names(names: list[str]) -> list[str]:
    """The names that match `TOOL_NAME`, in order, at most `MAX_TOOLS` of them."""
    return [n for n in names if isinstance(n, str) and TOOL_NAME.match(n)][:MAX_TOOLS]


def valid(example: object) -> bool:
    """Whether one example has exactly the five fields, each in its pattern."""
    if not isinstance(example, dict) or set(example) != set(_KEYS):
        return False
    tools, segments = example["tools"], example["segments"]
    return (
        isinstance(example["case_id"], str)
        and bool(CASE_ID.match(example["case_id"]))
        and isinstance(tools, list)
        and len(tools) <= MAX_TOOLS
        and tool_names(tools) == tools
        and isinstance(example["disposition"], str)
        and bool(DISPOSITION.match(example["disposition"]))
        and isinstance(example["sop_version"], str)
        and bool(SOP_VERSION.match(example["sop_version"]))
        and type(segments) is int
        and 0 <= segments <= 100_000
    )


def document(
    process_type: str, examples: list[dict], generated: str, manifest: str | None = None
) -> str:
    """The file the builder writes. Refuses an example that `parse` would refuse.

    `manifest` names the build's manifest (`builds/<build time>.json`). `parse` returns
    the examples only, so it never reaches a prompt.
    """
    if not all(valid(e) for e in examples):
        raise ValueError("an exemplar field is outside its pattern")
    if manifest is not None and not MANIFEST.match(manifest):
        raise ValueError("the manifest key is outside its pattern")
    doc = {
        "format": FORMAT,
        "process_type": process_type,
        "generated": generated,
        "examples": [{k: e[k] for k in _KEYS} for e in examples],
    }
    if manifest is not None:
        doc["manifest"] = manifest
    return json.dumps(doc, indent=1)


def parse(text: str, process_type: str) -> list[dict] | None:
    """The examples in a file, or None when any part of it is not this format."""
    try:
        doc = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        return None
    examples = doc.get("examples")
    if doc.get("process_type") != process_type or not isinstance(examples, list):
        return None
    if not examples or not all(valid(e) for e in examples):
        return None
    return [{k: e[k] for k in _KEYS} for e in examples]
