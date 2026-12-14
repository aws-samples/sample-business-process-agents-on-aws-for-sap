# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""On a platform without sap_kit.agent_stack, the use case says which platform it needs."""

import subprocess
import sys
from pathlib import Path

UC = Path(__file__).resolve().parents[1]


def test_an_older_platform_is_named_not_an_import_error():
    # Hide sap_kit.agent_stack as a v0.2.1 platform would, then import the use case.
    code = (
        "import importlib.util, sys;"
        "real = importlib.util.find_spec;"
        "importlib.util.find_spec = lambda n, *a: None if n == 'sap_kit.agent_stack' else real(n, *a);"
        f"sys.path.insert(0, {str(UC)!r});"
        "import business_operations"
    )
    run = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert run.returncode != 0
    assert "needs platform v0.3.0 or later" in run.stderr
    assert "Traceback" not in run.stderr
