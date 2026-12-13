"""CI-safe pins for the dyn-728 recount of dyn-617's recount of dyn-524.

The checks CSV is regenerated into a tmp file and compared byte-for-byte with
the committed one, then the key anchors are pinned: every check MATCH, the
honest L2 ceiling 1333/1381, 48 documented negatives and 53 remaining open
failures. Only committed CSVs under ``docs/evidence/data`` and ``manifests``
are read; no corpus payload is opened and no corpus run is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts" / "triage"
          / "recount_dyn617_from_census_dyn728.py")
CHECKS = (ROOT / "docs" / "evidence" / "data"
          / "dyn-728-dyn617-recount-checks.csv")


def _rows() -> list[dict[str, str]]:
    with CHECKS.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _by_description() -> dict[str, dict[str, str]]:
    return {row["description"]: row for row in _rows()}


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


def test_every_check_matches_and_ceiling_is_pinned() -> None:
    rows = _by_description()
    assert len(rows) == 97
    assert {row["result"] for row in rows.values()} == {"MATCH"}
    assert rows["honest L2 ceiling"]["observed"] == "1333/1381"
    assert rows["documented negatives"]["observed"] == "48"
    assert rows["remaining open"]["observed"] == "53"


def test_join_category_is_the_full_dyn617_set() -> None:
    rows = _rows()
    joins = [row for row in rows if row["category"] == "dyn617_join"]
    assert len(joins) == 31
    assert {row["result"] for row in joins} == {"MATCH"}


def test_dispositions_causes_and_reference_join_are_pinned() -> None:
    rows = _by_description()
    assert rows["dispositions"]["observed"] == "39+25+21+10+2+6"
    assert rows["L2 causes"]["observed"] == "72+19+10"
    assert rows["joined reference dispositions"]["observed"] == "39+5"
