"""Durable checks for the dyn-777 recount of dyn-768 (kind2/kind3 seams).

The corpus-free assertions are: the committed checklist carries no mismatch,
and ``--check`` re-derives it from the seams CSV byte-for-byte.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/recount_dyn768_kind23_seams_dyn777.py"
CHECKS = ROOT / "docs/evidence/data/dyn-777-dyn768-recount-checks.csv"


def _run(*arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_committed_checklist_has_no_mismatch() -> None:
    with CHECKS.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 24
    assert {row["result"] for row in rows} == {"MATCH"}
    assert all(row["expected"] == row["observed"] for row in rows)


def test_check_mode_is_idempotent() -> None:
    result = _run("--check")
    assert result.returncode == 0, result.stderr
    assert "checks=24 matches=24 mismatches=0" in result.stdout


def test_altered_prior_is_rejected(tmp_path: Path) -> None:
    tampered = tmp_path / "altered-prior.csv"
    tampered.write_text(
        CHECKS.read_text(encoding="utf-8").replace(
            "C0002,kind 2,seams,652,652,MATCH", "C0002,kind 2,seams,652,651,MATCH"
        ),
        encoding="utf-8",
    )
    result = _run("--prior", str(tampered), "--out", str(tmp_path / "out.csv"))
    assert result.returncode != 0
    assert not (tmp_path / "out.csv").exists()
