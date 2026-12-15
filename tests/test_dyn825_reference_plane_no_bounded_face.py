"""dyn-825 (#807, N-201): the 44 reference-plane-only parts, re-derived from the census.

The builder reads committed CSVs only (no corpus); the test rebuilds the
CSV and the note's tables and compares them with the committed files.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "build_dyn825", ROOT / "scripts/triage/build_dyn825_reference_plane_no_bounded_face.py"
)
assert _spec and _spec.loader
dyn825 = importlib.util.module_from_spec(_spec)
sys.modules["build_dyn825"] = dyn825
_spec.loader.exec_module(dyn825)


def test_csv_and_note_rederive_from_the_census() -> None:
    rows = dyn825.build()
    assert dyn825.CSV.read_text(encoding="utf-8") == dyn825.render_csv(rows)
    note = dyn825.NOTE.read_text(encoding="utf-8")
    assert note == dyn825.splice(note, dyn825.render_table(rows))


def test_every_row_is_a_documented_negative_or_flagged() -> None:
    for row in dyn825.build():
        zeros = all(row[k] == "0" for k in ("faces_bounded", "faces_mixed", "faces_unresolved"))
        if row["outcome"] == dyn825.NEGATIVE:
            assert zeros, row["sha256"][:12]
        else:
            assert row["outcome"] in (dyn825.UNRESOLVED, dyn825.REOPENED), row["sha256"][:12]
        assert row["reopen_criterion"], row["sha256"][:12]


def test_outcome_rules() -> None:
    base = {k: "0" for k in dyn825.COUNTERS} | {"faces": "3", "faces_unbounded": "3"}
    assert dyn825.outcome(base) == dyn825.NEGATIVE
    assert dyn825.outcome(base | {"faces_unresolved": "1"}) == dyn825.UNRESOLVED
    assert dyn825.outcome(base | {"faces": "0", "faces_unbounded": "0"}) == dyn825.UNRESOLVED
    assert dyn825.outcome(base | {"faces_bounded": "1"}) == dyn825.REOPENED
    assert dyn825.outcome(base | {"faces_mixed": "1"}) == dyn825.REOPENED
    assert dyn825.outcome(base | {"ab_loop_frames": "1"}) == dyn825.REOPENED
    assert dyn825.outcome(base | {"fbb_longest_run": "3"}) == dyn825.REOPENED
