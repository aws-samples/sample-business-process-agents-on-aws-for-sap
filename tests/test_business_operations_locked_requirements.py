# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The functions bundled with pip (sap_kit.functions.code_with_wheels) install a lock.

Each `requirements.txt` beside a `requirements.in` is compiled from it with hashes for
every package, dependencies included, so pip installs exactly the files the lock names
whatever index the deploying host uses. Recompile after editing a `requirements.in`:

    uv pip compile <dir>/requirements.in --generate-hashes \\
      --python-platform aarch64-manylinux2014 --python-version 3.13 \\
      --only-binary :all: --no-header -o <dir>/requirements.txt
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

UC = Path(__file__).resolve().parents[1]
LOCKS = sorted(
    p.parent for p in (*UC.glob("*/requirements.in"), *UC.glob("api/*/requirements.in"))
)
REQUIREMENT = re.compile(r"^([A-Za-z0-9_.-]+)(\[[^\]]*\])?==\S+")


def _pins(text: str) -> dict[str, list[str]]:
    """Each pinned requirement's name and its hash lines."""
    pins: dict[str, list[str]] = {}
    name = None
    for line in text.splitlines():
        if m := REQUIREMENT.match(line):
            name = m.group(1).lower()
            pins[name] = []
        elif name and "--hash=sha256:" in line:
            pins[name].append(line)
    return pins


def test_the_bundled_functions_have_locks():
    assert {p.name for p in LOCKS} >= {
        "api_authorizer",
        "pipeline",
        "lessons",
        "agent_knowledge",
    }


@pytest.mark.parametrize("folder", LOCKS, ids=lambda p: p.name)
def test_every_package_in_a_lock_is_pinned_with_hashes(folder):
    pins = _pins((folder / "requirements.txt").read_text())
    assert pins, "the lock pins nothing"
    assert not [n for n, hashes in pins.items() if not hashes]
    # The direct pins are in the lock at the same version.
    for line in (folder / "requirements.in").read_text().splitlines():
        if m := REQUIREMENT.match(line):
            assert m.group(1).lower() in pins, line
            version = line.split("==", 1)[1].split()[0]
            lock = (folder / "requirements.txt").read_text()
            assert f"{m.group(1).lower()}=={version}" in lock.lower(), line
