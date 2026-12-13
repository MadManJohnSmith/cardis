"""CI-safe checks for the N-306 33 38 conic-type CSV family (#832)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/n306_conic_type_field.py"
DATA = ROOT / "docs/evidence/data"


def _run(*arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def _claims():
    with (DATA / "n306-conic-claims.csv").open(newline="", encoding="utf-8") as handle:
        return {row["claim"]: row for row in csv.DictReader(handle)}


def test_check_accepts_committed_family():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_no_conic_type_field_is_claimed():
    claims = _claims()
    assert claims["N306_conic_type_field"]["label"] == "negative"
    assert int(claims["N306_conic_type_field"]["passes"]) == 0
    # The torus reading is an interpretation, never a decoded law.
    assert claims["N306_torus_reading"]["label"] == "inference"


def test_confirmed_claims_meet_the_bar():
    for row in _claims().values():
        if row["label"] == "confirmed":
            assert int(row["passes"]) / int(row["observations"]) >= 0.98, row["claim"]
