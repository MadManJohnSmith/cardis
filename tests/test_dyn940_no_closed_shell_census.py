"""The classes of the dyn-940 census (issue #838)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "dyn940", ROOT / "scripts/triage/build_dyn940_no_closed_shell_census.py"
)
dyn940 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(dyn940)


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
    assert dyn940.classify(vertices, store, lumps) == expected


def test_committed_outputs_match_the_per_part_csv():
    assert dyn940.main(["--check"]) == 0
