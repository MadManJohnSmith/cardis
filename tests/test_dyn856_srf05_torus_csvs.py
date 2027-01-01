"""CI-safe checks for the dyn-856 SRF-05 0xcc torus CSV family (#829)."""

from __future__ import annotations

import csv
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py"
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
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_every_dev_part_has_a_file_row():
    files = _rows("dyn-856-srf05-files.csv")
    assert len(files) == 1381
    assert len({row["sha256"] for row in files}) == len(files)


def test_file_totals_are_the_record_rows():
    records = _rows("dyn-856-srf05-records.csv")
    files = _rows("dyn-856-srf05-files.csv")
    by_file = {}
    for row in records:
        by_file.setdefault(row["sha256"], []).append(row)
    for row in files:
        group = by_file.get(row["sha256"], [])
        assert int(row["n_0xcc"]) == len(group), row["sha256"]
        assert int(row["n_exact"]) == sum(1 for entry in group if entry["status"] == "exact")


def test_measured_record_exact_rate():
    records = _rows("dyn-856-srf05-records.csv")
    measured = [row for row in records if int(row["points"])]
    exact = [row for row in measured if int(row["points_exact"]) == int(row["points"])]
    assert measured, "the sweep found no measured record"
    assert len(exact) / len(measured) >= 0.99


def test_controls_are_negative():
    control = {row["control"]: row for row in _rows("dyn-856-srf05-control.csv") if row["control"] != "class"}
    assert int(control["mismatch"]["decoded"]) > 0
    assert int(control["mismatch"]["points"]) > 0
    assert int(control["mismatch"]["exact"]) / int(control["mismatch"]["points"]) <= 0.01
    for row in _rows("dyn-856-srf05-control.csv"):
        if row["control"] == "class":
            assert int(row["decoded"]) == 0, row["key"]



def test_confirmed_claims_meet_the_bar():
    for row in _rows("dyn-856-srf05-claims.csv"):
        if row["label"] == "confirmed":
            assert int(row["observations"]) >= 30, row["claim"]
            assert int(row["passes"]) / int(row["observations"]) >= 0.98, row["claim"]


def _script_module():
    spec = importlib.util.spec_from_file_location("dyn856_srf05", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (lambda lines: [line for line in lines if not line.startswith("DYN856_record_exact,")], "missing row"),
        (lambda lines: lines + [line for line in lines if line.startswith("DYN856_record_exact,")], "2 rows"),
    ],
    ids=["missing", "duplicate"],
)
def test_check_rejects_a_missing_or_duplicate_claim_row(tmp_path, monkeypatch, capsys, damage, message):
    module = _script_module()
    lines = (DATA / "dyn-856-srf05-claims.csv").read_text(encoding="utf-8").splitlines(keepends=True)
    damaged = tmp_path / "claims.csv"
    damaged.write_text("".join(damage(lines)), encoding="utf-8")
    monkeypatch.setattr(module, "CLAIMS_CSV", damaged)
    assert module.check() == 1
    assert f"claim DYN856_record_exact: {message}" in capsys.readouterr().err
