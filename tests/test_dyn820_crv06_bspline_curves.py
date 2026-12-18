"""CI-safe checks for the dyn-820 CRV-06 store-curve census (N-302, #828)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/dyn820_crv06_bspline_curves.py"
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
    return {row["claim"]: row for row in _rows("dyn-820-crv06-claims.csv")}


def test_check_accepts_committed_family():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_the_issue_kinds_are_all_censused():
    kinds = {row["kind"] for row in _rows("dyn-820-crv06-kinds.csv")}
    assert {"33 32", "33 33", "33 36", "33 37", "33 38"} <= kinds
    assert {"0x96", "0x97", "0xa0"} <= kinds


def test_no_33_3x_record_and_no_line_or_arc_pcurve_carries_a_knot_lane():
    claims = _claims()
    for claim_id in ("DYN820_c33_knot_lane", "DYN820_96_97_knot_lane"):
        row = claims[claim_id]
        assert int(row["observations"]) > 0
        assert int(row["passes"]) == 0
        assert row["label"] == "negative"


def test_a_confirmed_claim_meets_the_bar():
    for row in _claims().values():
        if row["label"] != "confirmed" or "presence" in row["claim"] or row["claim"] == "DYN820_files_read":
            continue
        assert int(row["observations"]) >= 30
        assert int(row["passes"]) / int(row["observations"]) >= 0.98


def test_crv06_presence_counts_only_3d_curve_layouts():
    claims = _claims()
    files = _rows("dyn-820-crv06-files.csv")
    present = [r for r in files if int(r["n_0x82_layout"]) or int(r["n_0x78_layout"])]
    assert int(claims["DYN820_crv06_presence_dev"]["passes"]) == len(present)
    # held-out parts are never in the population: the Dev part count only
    assert int(claims["DYN820_crv06_presence_dev"]["observations"]) <= 1381
