"""Regression tests for WASM-decoupled flat assembly boot and parallel mesh pack prefetching."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_TEST_SCRIPT = REPO_ROOT / "tests" / "test_flat_assembly_boot.mjs"


def test_flat_assembly_boot_node_suite() -> None:
    """Run the Node.js ES module test suite for flat assembly boot and pack prefetching."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js runtime not found on PATH")

    assert NODE_TEST_SCRIPT.is_file(), f"Test script missing: {NODE_TEST_SCRIPT}"

    proc = subprocess.run(
        [node, "--test", str(NODE_TEST_SCRIPT)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )

    assert proc.returncode == 0, (
        f"Node test suite failed with exit code {proc.returncode}:\n"
        f"STDOUT:\n{proc.stdout}\n"
        f"STDERR:\n{proc.stderr}"
    )
