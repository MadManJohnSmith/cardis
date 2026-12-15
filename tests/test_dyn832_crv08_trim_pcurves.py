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


def test_presence_rests_on_the_cross_edge_null_not_the_swap_sanity_check():
    claims = _claims()
    null = claims["DYN832_trim_null_cross_edge"]
    assert null["label"] == "negative"
    assert int(null["observations"]) >= 30
    assert int(null["passes"]) / int(null["observations"]) <= 0.02
    assert "DYN832_trim_control_swapped" not in claims
    assert claims["DYN832_sanity_swapped_ends"]["statement"].startswith("sanity check")
    for claim_id in (
        "DYN832_crv08_presence_dev",
        "DYN832_crv08_presence_l2pass_dev",
        "DYN832_crv08_presence_plane_plane_dev",
    ):
        assert claims[claim_id]["label"] == "confirmed"
        assert "DYN832_trim_null_cross_edge" in claims[claim_id]["note"]
        assert "swap" not in claims[claim_id]["note"]


def test_presence_counts_only_independent_pairs():
    files = _rows("dyn-832-crv08-files.csv")
    claims = _claims()
    strict = sum(1 for row in files if int(row["verified_edges"]))
    loose = sum(1 for row in files if int(row["verified_edges_nondup"]))
    assert int(claims["DYN832_crv08_presence_dev"]["passes"]) == strict <= loose
    pairs = _rows("dyn-832-crv08-pairs.csv")
    for law in ("DYN832_trim_pair_law", "DYN832_trim_pair_plane_plane"):
        assert claims[law]["scope"] == "dev parts, independent pairs"
    independent = sum(int(r["pairs"]) for r in pairs if r["independence"] == "independent")
    assert int(claims["DYN832_trim_pair_law"]["observations"]) == independent
    duplicates = [r for r in pairs if r["independence"] == "duplicate-form"]
    assert all(int(r["swap_open_pairs"]) == 0 for r in duplicates)


def test_only_plane_plane_meets_the_bar():
    claims = _claims()
    assert claims["DYN832_trim_pair_plane_plane"]["label"] == "confirmed"
    for claim_id in ("DYN832_trim_pair_law", "DYN832_trim_pair_96_96"):
        assert claims[claim_id]["label"] == "candidate"


def test_near_equal_trims_are_a_committed_sensitivity_floor():
    files = _rows("dyn-832-crv08-files.csv")
    claims = _claims()
    near = claims["DYN832_pairs_independent_near_trim"]
    assert int(near["observations"]) == int(claims["DYN832_trim_pair_law"]["observations"])
    assert int(near["passes"]) == sum(int(r["independent_near_trim"]) for r in files)
    apart = claims["DYN832_crv08_presence_trim_apart_dev"]
    assert int(apart["passes"]) == sum(1 for r in files if int(r["verified_edges_trim_apart"]))
    assert int(apart["passes"]) <= int(claims["DYN832_crv08_presence_dev"]["passes"])
