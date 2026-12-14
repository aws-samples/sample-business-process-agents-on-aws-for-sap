# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0

"""Judges' SDK setup: `deploy.sh usecase run business-operations evals-setup`.

Installs the judges' SDK (`requirements-evals.txt` beside this file) into the
interpreter running it, when that one lacks it: this verb is the one step that makes
`evals-run` able to judge. The custom judge is the stack's
(`business_operations/evaluations.py`), deployed with the seeder.
"""

import argparse
import importlib.util
import subprocess  # nosec B404 - installs a pinned requirements file, no shell
import sys
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent / "requirements-evals.txt"


def ensure_toolkit() -> None:
    """Install the judges' SDK into this interpreter when it lacks it."""
    if importlib.util.find_spec("bedrock_agentcore"):
        return
    pip = [sys.executable, "-m", "pip", "install", "-q", "-r", str(REQUIREMENTS)]
    if not importlib.util.find_spec("pip"):  # a uv-made venv has no pip
        pip = ["uv", "pip", "install", "-q", "--python", sys.executable]
        pip += ["-r", str(REQUIREMENTS)]
    print(f"Installing the judges' SDK: {' '.join(pip)}")
    subprocess.run(pip, check=True)  # nosec B603 - fixed argv, pinned file


def main(argv: list[str] | None = None) -> int:
    argparse.ArgumentParser(prog="evals-setup").parse_args(argv)
    ensure_toolkit()
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
