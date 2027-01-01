"""The classes of the dyn-941 census (issue #838)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "dyn941", ROOT / "scripts/triage/build_dyn941_no_closed_shell_census.py"
)
dyn941 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dyn941)


@pytest.mark.parametrize(
    ("vertices", "store", "lumps", "expected"),
    [
        (0, "e5", 0, "no-mesh-no-solid"),
        (40, "framed", 0, "surfaces-only"),
        (0, "e5", 2, "stored-solid"),
        (40, "none", 0, "unknown-no-store"),
    ],
)
def test_classify(vertices, store, lumps, expected):
    assert dyn941.classify(vertices, store, lumps) == expected


def test_committed_outputs_match_the_per_part_csv():
    assert dyn941.main(["--check"]) == 0
