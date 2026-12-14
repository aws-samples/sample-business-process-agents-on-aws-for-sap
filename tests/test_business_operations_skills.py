# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The skills this use case and sap_kit ship, and what makes a clone find them.

Each skill is `use-cases/business-operations/skills/<name>/SKILL.md`, or for one
that is not business-operations', `sap_kit/skills/<name>/SKILL.md`. In the platform checkout,
`.claude/skills/<name>`, `.agents/skills/<name>` and `.kiro/skills/<name>` are symlinks to it: the
platform commits those for sap_kit's skills, and `usecase add` or
`check_repository_structure.py --fix` creates them for this repository's. A skill is a
procedure an agent runs as written, so every command it names must exist.
"""

from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
UC = ROOT / "use-cases" / "business-operations"
SKILLS = sorted(
    p.parent for d in (UC, ROOT / "sap_kit") for p in (d / "skills").glob("*/SKILL.md")
)
DISCOVERY = (
    ROOT / ".claude" / "skills",
    ROOT / ".agents" / "skills",
    ROOT / ".kiro" / "skills",
)

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
_CODE = re.compile(r"```.*?```|`[^`\n]+`", re.DOTALL)
_LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")


def _verbs(ops: Path) -> set[str]:
    for node in ast.parse(ops.read_text()).body:
        if (
            isinstance(node, ast.Assign)
            and getattr(node.targets[0], "id", "") == "VERBS"
        ):
            return {k.value for k in node.value.keys}
    raise AssertionError(f"no VERBS in {ops}")


def _deploy_actions() -> set[str]:
    """The actions the comment at the top of deploy.sh documents (the root AGENTS.md)."""
    text = (ROOT / "scripts/deploy.sh").read_text()
    return set(re.findall(r"^#\s+\./deploy\.sh ([a-z][a-z-]*)", text, re.MULTILINE))


def _frontmatter(text: str) -> dict[str, str]:
    match = _FRONTMATTER.match(text)
    assert match, "SKILL.md must open with --- frontmatter ---"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


def test_there_are_skills():
    assert SKILLS, "use-cases/business-operations/skills/ holds no SKILL.md"


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_frontmatter_names_the_directory(skill):
    fields = _frontmatter((skill / "SKILL.md").read_text(encoding="utf-8"))
    assert fields.get("name") == skill.name
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", skill.name) and len(skill.name) <= 64
    assert 0 < len(fields.get("description", "")) <= 1024


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_each_tool_discovers_the_skill(skill):
    for root in DISCOVERY:
        link = root / skill.name
        assert link.is_symlink(), (
            f"{link.relative_to(ROOT)} must be a symlink to {skill}"
        )
        assert link.resolve() == skill.resolve()
        assert not Path(link.readlink()).is_absolute(), "a link that ships is relative"


def test_every_discovery_link_into_this_use_case_is_relative_and_resolves():
    """Other use cases and tools own the rest of these directories, so only a link into
    this use case is checked: a dead one is a skill removed without its links."""
    for root in DISCOVERY:
        for entry in sorted(root.iterdir()) if root.is_dir() else ():
            if not entry.is_symlink():
                continue
            target = Path(os.readlink(entry))
            if not Path(os.path.normpath(entry.parent / target)).is_relative_to(UC):
                continue
            where = entry.relative_to(ROOT)
            assert not target.is_absolute(), f"{where}: a link that ships is relative"
            assert entry.resolve().is_dir(), f"{where}: dead link to {target}"


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_every_command_a_skill_names_exists(skill):
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    code = " ".join(_CODE.findall(text))
    uc_verbs, sap_verbs, actions = (
        _verbs(UC / "ops.py"),
        _verbs(ROOT / "layers/sap/ops.py"),
        _deploy_actions(),
    )
    named = set(re.findall(r"\bops (?!\()([a-z][a-z-]*)", code))
    named |= set(re.findall(r"usecase run business-operations ([a-z][a-z-]*)", code))
    assert named <= uc_verbs, f"no such ops.py verb: {sorted(named - uc_verbs)}"
    named = set(re.findall(r"layer run sap ([a-z][a-z-]*)", code))
    assert named <= sap_verbs, f"no such SAP layer verb: {sorted(named - sap_verbs)}"
    named = set(re.findall(r"deploy\.sh ([a-z][a-z-]*)", code))
    assert named <= actions, f"no such deploy.sh action: {sorted(named - actions)}"


@pytest.mark.parametrize("skill", SKILLS, ids=lambda p: p.name)
def test_every_relative_link_resolves(skill):
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    for target in _LINK.findall(_CODE.sub("", text)):
        if "://" in target or target.startswith("mailto:"):
            continue
        assert (skill / target).resolve().exists(), f"{skill.name}: dead link {target}"
