"""Verification suite for the multi-format browser export dialog & serializers.

Exercises the Node-compatible ES module test suite `tests/test_viewer_export.mjs`
under Node 18+ to verify:
- Binary STL, Wavefront OBJ, Binary glTF 2.0 (.glb), and JSON glTF 2.0 (.gltf) output.
- Single-part, multi-body (bodiesComponents), and assembly export collection.
- Entire model vs Visible only filtering and zero-triangle guards.
- Shared geometry buffer deduplication, per-instance node names, native CATIA
  placement transforms (pre-explode), and native per-triangle CATIA colors (COLOR_0).
- Exclusion of unresolved and undecodable assembly instances.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_TEST_SCRIPT = REPO_ROOT / "tests" / "test_viewer_export.mjs"


def test_viewer_export_node_suite() -> None:
    """Run the Node.js ES module test suite for browser multi-format export."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js runtime not found on PATH")

    assert NODE_TEST_SCRIPT.is_file(), f"Test script missing: {NODE_TEST_SCRIPT}"

    proc = subprocess.run(
        [node, str(NODE_TEST_SCRIPT)],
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
