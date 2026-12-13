"""dyn-768: independent recount of dyn-741's 24-check verdict.

Regenerates the checks CSV into a tmp file and compares it byte-for-byte
with the committed one; the dyn-741 script is neither read nor reused.
Only the committed dyn-140 seams CSV under ``docs/evidence/data`` is
read; no corpus payload is opened.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "triage" / "recount_dyn741_kind23_seams_dyn768.py"
CHECKS = ROOT / "docs" / "evidence" / "data" / "dyn-768-dyn741-recount-checks.csv"


def _rows() -> list[dict[str, str]]:
    with CHECKS.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_dyn768_recount_reproduces_dyn741_24_of_24(tmp_path: Path) -> None:
    out = tmp_path / "checks.csv"
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr
    assert "checks=24 matches=24 mismatches=0" in proc.stdout
    assert out.read_bytes() == CHECKS.read_bytes()


def test_every_check_matches_and_kind23_anchors_are_pinned() -> None:
    rows = _rows()
    assert len(rows) == 24
    assert [row["check_id"] for row in rows] == [f"C{i:04d}" for i in range(1, 25)]
    assert Counter(row["result"] for row in rows) == {"MATCH": 24}
    assert all(row["observed"] == row["expected"] for row in rows)
    assert Counter(row["category"] for row in rows) == {"kind 2": 12, "kind 3": 12}
    by_id = {row["check_id"]: row["observed"] for row in rows}
    assert by_id["C0002"] == "652"
    assert by_id["C0006"] == "546"
    assert by_id["C0007"] == "0"
    assert by_id["C0011"] == "torus-path-kind2"
    assert by_id["C0014"] == "321"
    assert by_id["C0018"] == "271"
    assert by_id["C0019"] == "0"
    assert by_id["C0023"] == "corner-patch-kind3"
    assert by_id["C0012"] == "UNPROVEN-UNREFUTED"
    assert by_id["C0024"] == "UNPROVEN-UNREFUTED"
