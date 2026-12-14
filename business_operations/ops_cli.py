# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""The step every `ops.py` verb goes through before it runs.

Each verb parses its own arguments. Before that, `main`:

- prints the verb's usage for `<verb> --help`, and runs nothing;
- refuses a verb or an option the usage does not name, and suggests the nearest one, so a
  typo never reaches a prompt or an AWS call;
- turns an exception into one `FAIL:` line, as `verify.py` does (`OPS_TRACEBACK=1` shows
  the traceback instead).

A verb's usage is its block in the `ops.py` docstring: the line indented four spaces that
starts with the verb, and the lines indented deeper below it. That text is the one place
a verb's options are written down, so the help and the check cannot disagree.
"""

from __future__ import annotations

import difflib
import os
import re
import sys
import textwrap
from collections.abc import Callable, Iterable

HELP = ("-h", "--help", "help")
_OPTION = re.compile(r"(?<![\w-])--?[a-z][a-z-]*")
_LOOKS_LIKE_OPTION = re.compile(r"--?[a-zA-Z]")


def usages(doc: str) -> dict[str, str]:
    """Each verb's usage block in an `ops.py` docstring, dedented."""
    blocks: dict[str, list[str]] = {}
    verb = None
    for line in doc.splitlines():
        if line.startswith("    ") and not line.startswith("     "):
            verb = line.split()[0]
            blocks[verb] = [line]
        elif verb and line.startswith("     "):
            blocks[verb].append(line)
        else:
            verb = None
    return {v: textwrap.dedent("\n".join(lines)) for v, lines in blocks.items()}


def unknown_options(args: Iterable[str], usage: str) -> list[str]:
    """The arguments that look like an option and that `usage` does not name."""
    known = set(_OPTION.findall(usage))
    return [a for a in args if _LOOKS_LIKE_OPTION.match(a) and a not in known]


def _nearest(word: str, choices: Iterable[str]) -> str:
    close = difflib.get_close_matches(word, list(choices), n=1)
    return f"; did you mean {close[0]}?" if close else ""


def main(
    verbs: dict[str, Callable[[list[str]], int]],
    usage: dict[str, str],
    argv: list[str],
    overview: str,
    needs_env: Iterable[str] = (),
    offline: Iterable[str] = (),
) -> int:
    """Run `argv[0]` from `verbs` with `argv[1:]`: 0 ok, 1 failure, 2 usage.

    `needs_env` names the variables a verb other than those in `offline` refuses to run
    without: the deployment `deploy.sh` exports, which a bare `python ops.py` lacks.
    """
    if argv[:1] == ["help"] and len(argv) == 2:
        argv = [argv[1], "--help"]
    if not argv or argv[0] in HELP:
        print(overview, file=sys.stdout if argv else sys.stderr)
        return 0 if argv else 2
    verb, args = argv[0], argv[1:]
    if verb not in verbs:
        print(
            f"FAIL: no verb {verb!r}{_nearest(verb, verbs)}\nverbs: {', '.join(verbs)}",
            file=sys.stderr,
        )
        return 2
    text = usage[verb]
    if any(a in HELP[:2] for a in args):
        print(text)
        return 0
    if bad := unknown_options(args, text):
        known = _OPTION.findall(text)
        print(
            f"FAIL: {verb} takes no option {bad[0]}{_nearest(bad[0], known)}\n{text}",
            file=sys.stderr,
        )
        return 2
    missing = [k for k in needs_env if not os.environ.get(k)]
    if missing and verb not in offline:
        print(
            f"FAIL: {' and '.join(missing)} unset, so {verb} would pick a deployment by "
            "default. Run it through the dispatcher, which sets them from "
            "platform.yaml: ./scripts/deploy.sh usecase run <use case> "
            f"{verb} ...",
            file=sys.stderr,
        )
        return 2
    try:
        return verbs[verb](args)
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    except Exception as e:
        if os.environ.get("OPS_TRACEBACK"):
            raise
        print(
            f"FAIL: {verb}: {type(e).__name__}: {e} (OPS_TRACEBACK=1 shows where)",
            file=sys.stderr,
        )
        return 1
