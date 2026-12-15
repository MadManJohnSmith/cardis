"""CI-safe checks for the dyn-832 CRV-08 trim p-curve census (N-307, #833)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/dyn832_crv08_trim_pcurves.py"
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
    return {row["claim"]: row for row in _rows("dyn-832-crv08-claims.csv")}


def test_check_accepts_committed_family():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_presence_is_a_dev_floor_under_the_pcurve_ceiling():
    claims = _claims()
    presence = claims["DYN832_crv08_presence_dev"]
    ceiling = claims["DYN832_pcurve_files_dev"]
    wider = claims["DYN832_crv08_evaluated_presence_dev"]
    assert int(presence["observations"]) == len(_rows("dyn-832-crv08-files.csv")) <= 1381
    assert int(presence["passes"]) <= int(wider["passes"]) <= int(ceiling["passes"])


def test_presence_is_confirmed_only_with_a_negative_control():
    claims = _claims()
    control = claims["DYN832_trim_control_swapped"]
    assert control["label"] == "negative"
    assert int(control["passes"]) == 0
    for claim_id in ("DYN832_crv08_presence_dev", "DYN832_crv08_presence_l2pass_dev"):
        assert claims[claim_id]["label"] == "confirmed"


def test_only_plane_plane_meets_the_bar():
    claims = _claims()
    assert claims["DYN832_trim_pair_plane_plane"]["label"] == "confirmed"
    for claim_id in ("DYN832_trim_pair_law", "DYN832_trim_pair_96_96"):
        assert claims[claim_id]["label"] == "candidate"
