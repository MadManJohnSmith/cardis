"""CI-safe checks for the N-221 display-stream census CSV family (#811)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/n221_display_stream_census.py"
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
    assert result.returncode == 0, result.stdout + result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stdout + result.stderr


def test_sixteen_parts_and_no_display_block_over_1kb():
    parts = _rows("n221-display-parts.csv")
    assert len(parts) == 16
    blocks = [row for row in _rows("n221-display-containers.csv") if row["source"] == "block"]
    display = [row for row in blocks if row["display_name"] == "1"]
    assert display, "the note reports two CATCGRCont hits"
    assert all(int(row["region_size"]) <= 1024 for row in display)
    assert not any(row["rare_over_1kb"] == "1" for row in blocks)
