"""The dyn-985 outcome file covers what dyn-984 left and backs what it says."""

import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/triage"))

import build_dyn985_format_claims as build
import scan_dyn985_format_claims as scan

EARLIER = [{"page": "a.md", "claim_id": "X-1", "outcome": "not-checked"}]


def _row(outcome: str) -> dict:
    return {"page": "a.md", "claim_id": "X-1", "rates": "X-1", "bar_measure": "m", "outcome": outcome}


def test_a_claim_without_a_row_is_reported():
    assert build.problems([], [], EARLIER)


def test_meets_bar_needs_the_named_measure_at_the_bar():
    rate = {"claim": "X-1", "measure": "m", "of": "100"}
    assert build.problems([_row("meets-bar")], [{**rate, "passed": "97"}], EARLIER)
    assert not build.problems([_row("meets-bar")], [{**rate, "passed": "98"}], EARLIER)


def test_a_ts8_value_is_a_filetime_with_the_low_word_first():
    ticks = scan._filetime(struct.pack(">II", 0x44A61E30, 0x01DC9E72))
    assert ticks == 0x01DC9E7244A61E30
    assert scan._year(ticks) == 2026
