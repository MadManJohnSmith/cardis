"""CI-safe checks for the dyn-826 SRF-06 store surface census (N-304, #830)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/dyn826_srf06_revolution_store.py"
DATA = ROOT / "docs/evidence/data"


def _run(*arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _rows(name):
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _claims():
    return {row["claim"]: row for row in _rows("dyn-826-srf06-claims.csv")}


def test_check_accepts_committed_family():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_only_0xd3_references_a_curve_and_carries_a_frame():
    kinds = {row["kind"]: row for row in _rows("dyn-826-srf06-kinds.csv")}
    flagged = {kind for kind, row in kinds.items() if int(row["curve_axis_records"])}
    framed = {kind for kind in flagged if int(kinds[kind]["frame_records"])}
    assert framed == {"0xd3"}
    assert "0xd2" in flagged  # the extrusion: a curve and one direction, no frame


def test_d3_claims_stay_candidate_below_thirty_records():
    claims = _claims()
    for claim_id in ("DYN826_d3_layout", "DYN826_d3_meridian"):
        row = claims[claim_id]
        assert int(row["observations"]) < 30
        assert row["label"] == "candidate"


def test_presence_is_dev_only():
    claims = _claims()
    assert int(claims["DYN826_srf06_presence_dev"]["observations"]) <= 1381
    files = _rows("dyn-826-srf06-files.csv")
    assert len(files) == int(claims["DYN826_files_read"]["passes"])
