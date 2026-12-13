"""CI-safe checks for the N-254 edge p-curve census CSV family (#824)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/n254_edge_pcurve_census.py"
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


def test_census_covers_the_three_kinds_and_0x96_is_most_frequent():
    summary = {row["record_class"]: row for row in _rows("n254-edge-pcurve-summary.csv")}
    assert sorted(summary) == ["0x96", "0x97", "0xa0"]
    counts = {name: int(row["records"]) for name, row in summary.items()}
    assert max(counts, key=counts.get) == "0x96"


def test_unit_direction_law_meets_the_confirmed_bar():
    claims = {row["claim"]: row for row in _rows("n254-pcurve96-claims.csv")}
    unit = claims["N254_96_unit_direction"]
    assert unit["label"] == "confirmed"
    assert int(unit["passes"]) / int(unit["observations"]) >= 0.98
    # A pair claim is never called confirmed below the bar or on few pairs.
    for row in claims.values():
        if row["claim"].startswith("N254_96_pair_") and row["label"] == "confirmed":
            assert int(row["observations"]) >= 30
            assert int(row["passes"]) / int(row["observations"]) >= 0.98
