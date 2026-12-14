# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""Docs links into the platform name the platform release CI tests against.

This repository installs into a platform checkout, so a link to a platform page is absolute
(it must work on GitHub too). Every such link uses the ref that .github/workflows/ci.yml pins
as PLATFORM_REF, so bumping the platform means bumping both together.
"""

import re
from pathlib import Path

USE_CASE = Path(__file__).resolve().parents[1]
PLATFORM = (
    "https://github.com/aws-samples/sample-agentcore-enterprise-platform-on-aws-for-sap"
)
LINK = re.compile(re.escape(PLATFORM) + r"/(?:blob|raw|tree)/([^/)\s]+)/")


def _pinned_ref() -> str:
    ci = (USE_CASE / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    return re.search(r"^\s*PLATFORM_REF:\s*(\S+)", ci, re.MULTILINE).group(1)


def test_every_platform_link_uses_the_ci_platform_ref():
    ref = _pinned_ref()
    stray = [
        f"{path.relative_to(USE_CASE)}: {found}"
        for path in USE_CASE.rglob("*.md")
        if "node_modules" not in path.parts
        for found in LINK.findall(path.read_text(encoding="utf-8"))
        if found != ref
    ]
    assert not stray, f"platform links not on PLATFORM_REF {ref}: {stray}"


def test_no_relative_link_leaves_this_repository():
    """A relative link out of the folder works in a platform checkout but 404s on GitHub."""
    out = []
    for path in USE_CASE.rglob("*.md"):
        if "node_modules" in path.parts:
            continue
        for target in re.findall(r"\]\(([^)#\s]+)", path.read_text(encoding="utf-8")):
            if re.match(r"^[a-z]+:", target):
                continue
            resolved = (path.parent / target).resolve()
            if not resolved.is_relative_to(USE_CASE):
                out.append(f"{path.relative_to(USE_CASE)}: {target}")
    assert not out, out
