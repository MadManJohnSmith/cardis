"""Pins for the dyn-783 recount of dyn-770, from committed CSVs only.

The script is re-run into a tmp file and byte-compared with the
committed checks CSV; the headline figures dyn-770 published (109
checks, 48 documented negatives, ceiling 1333/1381 at 96.5 %, 53
remaining open) are pinned. No corpus payload is read and no corpus
run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (
    ROOT / "scripts/triage/recount_dyn783_dyn770_from_census_manifest.py"
)
CHECKS = ROOT / "docs/evidence/data/dyn-783-dyn770-recount-checks.csv"


def _rows() -> list[dict[str, str]]:
    with CHECKS.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert {row["result"] for row in rows} == {"MATCH"}
    return rows


def test_regeneration_matches_committed_csv(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out.read_text(encoding="utf-8") == CHECKS.read_text(encoding="utf-8")


def test_all_checks_match_and_headline_is_pinned() -> None:
    rows = _rows()
    assert len(rows) == 109
    by_description = {row["description"]: row for row in rows}
    assert (
        by_description["documented negatives are reference plus stubs"]["observed"]
        == "48"
    )
    assert (
        by_description["honest L2 ceiling"]["observed"] == "1333/1381"
    )
    assert (
        by_description["honest L2 ceiling percent"]["observed"] == "96.5"
    )
    assert by_description["remaining open"]["observed"] == "53"
    assert (
        by_description["dispositions"]["observed"] == "39+25+21+10+2+6"
    )


def test_expected_column_is_the_dyn770_target() -> None:
    # In a MATCH row the published target and the recount agree; pinning
    # both columns catches a target silently retyped in the script.
    for row in _rows():
        assert row["expected"] == row["observed"], row["check_id"]


def test_check_mode_passes() -> None:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.strip() == "109/109 MATCH"
