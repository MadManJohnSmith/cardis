"""dyn-828 (#913, N-641): the extended-record area census, re-derived from its CSVs.

The corpus run is not repeated here (CI has no corpus): the test checks that
the committed note's tables are exactly what the committed CSVs give, that
the CSVs agree with each other, and the census's geometric tests on synthetic
meshes.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "dyn828_census", ROOT / "scripts/triage/dyn828_extended_area_census.py"
)
assert _spec and _spec.loader
dyn828 = importlib.util.module_from_spec(_spec)
sys.modules["dyn828_census"] = dyn828
_spec.loader.exec_module(dyn828)


def test_note_tables_rederive_from_the_csvs() -> None:
    parts = dyn828.read_csv(dyn828.PARTS_CSV)
    buckets = dyn828.read_csv(dyn828.PART_BUCKETS_CSV)
    note = dyn828.NOTE.read_text(encoding="utf-8")
    assert note == dyn828.splice(note, dyn828.render_tables(parts, buckets))


def test_csvs_are_consistent() -> None:
    parts = dyn828.read_csv(dyn828.PARTS_CSV)
    buckets = dyn828.read_csv(dyn828.PART_BUCKETS_CSV)
    assert parts and buckets
    assert dyn828.consistency(parts, buckets) == []


def test_the_candidate_never_takes_an_l2_pass_away() -> None:
    for row in dyn828.read_csv(dyn828.PARTS_CSV):
        if row["l2_before"] == dyn828.L2_PASS:
            assert row["l2_after"] == dyn828.L2_PASS, row["sha12"]
        if row["guard"] == "reverted-open":
            assert row["candidate_triangles"] == "0", row["sha12"]


def test_bucket_names() -> None:
    assert dyn828.bucket_name(0x47, "esc", 2) == "0x47-esc-w2"
    for row in dyn828.read_csv(dyn828.PART_BUCKETS_CSV):
        marker, form, width = row["bucket"].split("-")
        assert int(marker, 16) in dyn828.EXTENDED_MARKERS
        assert form in dyn828.FORMS
        assert width in ("w1", "w2", "w3")


def test_cover_selftest() -> None:
    pytest.importorskip("numpy")
    assert dyn828.selftest() == 0
