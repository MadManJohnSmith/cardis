"""CI-safe pin for the dyn-792 independent recount of dyn-757.

Regenerates the recount checks into a tmp file and compares
byte-for-byte with the committed checks CSV. The recount reads only
the committed dyn-168 CSV; dyn-757's expected column is the sole
transcribed input.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn792_dyn757_palmdown_independent.py"
DATA = ROOT / "docs" / "evidence" / "data"
CHECKS = DATA / "dyn-792-dyn757-recount-checks.csv"
DYN168 = DATA / "dyn-168-palmdown-downstream.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_regeneration_matches_committed_checks(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert out.read_text(encoding="utf-8") == CHECKS.read_text(encoding="utf-8")


def test_every_check_matches() -> None:
    rows = _rows(CHECKS)
    assert len(rows) == 91
    assert all(r["result"] == "MATCH" for r in rows)


def test_dyn168_headline_figures_recounted() -> None:
    rows = _rows(DYN168)
    assert len(rows) == 42
    by = {(r["stage"], r["metric"]): r["value"] for r in rows}
    assert by[("pool-decoder", "pool_vertices")] == "93522"
    assert by[("pool-decoder", "pool_groups")] == "3"
    assert by[("mixedwrite-absorption", "distinct_pool_vertices")] == "93518"
    assert "missing=1" in by[("mixedwrite-absorption", "rep0")]
    assert "elem=64538" in by[("mixedwrite-absorption", "rep0")]
    assert "distinct=64539" in by[("mixedwrite-absorption", "rep0")]
    assert "pool_walk_indices=[64404]" in by[("mixedwrite-absorption", "rep0_missing_vertex")]
    assert by[("mesh", "l2_failed_check")] == "empty-mesh"
