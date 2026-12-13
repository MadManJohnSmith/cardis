"""Pins for the dyn-764 recount of dyn-747, from committed CSVs only.

The script is re-run into a tmp file and byte-compared with the
committed checks CSV; the figures dyn-747 published (124 checks,
[563, 579], causal 6/23/2/2, anchored 10/34/3/2, zero overlaps in
18 pairs) are pinned. No corpus payload is read and no corpus run
is executed.
"""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/recount_dyn747_from_idmaps_dyn764_via_bitmask_tally.py"
CHECKS = ROOT / "docs/evidence/data/dyn-764-dyn747-recount-checks.csv"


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


def test_all_checks_match_and_interval_is_pinned() -> None:
    rows = _rows()
    assert len(rows) == 124
    by_description = {row["description"]: row for row in rows}
    assert (
        by_description["reconciliation interval (dyn-747 claimed)"]["observed"]
        == "[563, 579]"
    )
    assert (
        by_description["causal total baseline plus gains (dyn-747 claimed)"]["observed"]
        == "563"
    )
    assert (
        by_description["anchored total baseline plus gains (dyn-747 claimed)"][
            "observed"
        ]
        == "579"
    )
    assert by_description["baseline exact_ok (dyn-747 claimed)"]["observed"] == "530"


def test_ticket_gains_and_zero_overlaps() -> None:
    rows = _rows()
    for ticket, causal, anchored in (
        ("dyn126", "6", "10"),
        ("dyn128p2", "23", "34"),
        ("dyn131p2", "2", "3"),
        ("dyn134p2", "2", "2"),
    ):
        for description, wanted in (
            ("causal gained (dyn-747 claimed)", causal),
            ("anchored gained (dyn-747 claimed)", anchored),
        ):
            hits = [
                row
                for row in rows
                if row["category"] == f"{ticket}_join_dyn747"
                and row["description"] == description
            ]
            assert len(hits) == 1
            assert hits[0]["observed"] == wanted
    overlaps = [row for row in rows if row["category"].startswith("overlap_")]
    assert len(overlaps) == 18
    assert all(row["observed"] == "0" for row in overlaps)
