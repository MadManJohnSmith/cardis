"""CI-safe checks for the N-251 0xcc torus CSV family (#821)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/n251_torus_0xcc.py"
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


def test_check_accepts_committed_family():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_seam_rows_are_the_dyn276_kind2_test_set():
    seams = _rows("n251-torus-kind2-seams.csv")
    source = [row for row in _rows("dyn-276-f1-kind23-seams.csv") if row["kind"] == "2"]
    assert len(seams) == len(source) == 652


def test_confirmed_claims_meet_the_bar():
    for row in _rows("n251-torus-claims.csv"):
        if row["label"] == "confirmed":
            assert int(row["observations"]) >= 30, row["claim"]
            assert int(row["passes"]) / int(row["observations"]) >= 0.98, row["claim"]


def test_issue_bar_verdict_matches_the_counts():
    claims = {row["claim"]: row for row in _rows("n251-torus-claims.csv")}
    for claim in ("N251_kind2_evaluable_independent", "N251_kind2_evaluable_all"):
        row = claims[claim]
        met = int(row["passes"]) / int(row["observations"]) >= 0.95
        assert ("NOT met" not in row["note"]) == met, claim
