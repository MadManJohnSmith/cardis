"""CI-safe checks for the dyn-853 SRF-08 store B-spline census (N-301, #827)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

from catpart.fitness import l3

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/census_srf08_store_bsplines.py"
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
    return {row["claim"]: row for row in _rows("br7-srf08-claims.csv")}


def _a5_prefixes():
    return ("a5_two_lane", "a5_patch", "a5_compact")


def test_check_accepts_committed_family():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_presence_is_dev_only_and_recomputed_from_files():
    claims = _claims()
    files = _rows("br7-srf08-files.csv")
    read = [row for row in files if row["status"] == "ok"]
    l2 = [row for row in read if row["l2_status"] == "pass"]
    assert len(files) <= 1381
    assert len(read) == int(claims["BR7_files_read"]["passes"])

    def has_any(row, prefixes):
        return any(int(row[f"{prefix}_evaluable"]) > 0 for prefix in prefixes)

    a5 = sum(1 for row in read if has_any(row, _a5_prefixes()))
    e5 = sum(1 for row in read if has_any(row, ("e5",)))
    any_family = sum(1 for row in read if has_any(row, (*_a5_prefixes(), "e5")))
    assert int(claims["BR7_srf08_a5_evaluable_dev"]["passes"]) == a5
    assert int(claims["BR7_srf08_a5_evaluable_dev"]["observations"]) == len(read)
    assert int(claims["BR7_srf08_e5_evaluable_dev"]["passes"]) == e5
    assert int(claims["BR7_srf08_any_evaluable_dev"]["passes"]) == any_family
    assert int(claims["BR7_srf08_any_evaluable_l2pass_dev"]["passes"]) == sum(
        1 for row in l2 if has_any(row, (*_a5_prefixes(), "e5"))
    )
    assert int(claims["BR7_srf08_a5_evaluable_l2pass_dev"]["observations"]) == len(l2)


def test_stage_counts_are_monotone_and_families_are_disjoint():
    files = _rows("br7-srf08-files.csv")
    for row in files:
        for prefix in (*_a5_prefixes(), "a5_unparsed", "e5"):
            stages = [
                int(row[f"{prefix}_{stage}"])
                for stage in ("frames", "decoded", "plausible", "evaluable")
            ]
            assert stages == sorted(stages, reverse=True), (row["sha256"], prefix, stages)
    a5_parts = {
        row["sha256"]
        for row in files
        if any(int(row[f"{prefix}_evaluable"]) > 0 for prefix in _a5_prefixes())
    }
    e5_parts = {row["sha256"] for row in files if int(row["e5_evaluable"]) > 0}
    assert a5_parts.isdisjoint(e5_parts)


def test_laws_meet_the_bar_and_presence_claims_are_consistent():
    claims = _claims()
    for claim_id in (
        "BR7_a5_head_decode",
        "BR7_a5_net_plausible",
        "BR7_a5_assess_evaluable",
        "BR7_e5_head_decode",
        "BR7_e5_net_plausible",
        "BR7_e5_assess_evaluable",
    ):
        row = claims[claim_id]
        assert row["label"] == "confirmed"
        assert int(row["observations"]) >= 30
        assert int(row["passes"]) / int(row["observations"]) >= 0.98
    for claim_id in (
        "BR7_srf08_a5_evaluable_dev",
        "BR7_srf08_a5_evaluable_l2pass_dev",
        "BR7_srf08_e5_evaluable_dev",
        "BR7_srf08_e5_evaluable_l2pass_dev",
        "BR7_srf08_any_evaluable_dev",
        "BR7_srf08_any_evaluable_l2pass_dev",
    ):
        assert claims[claim_id]["label"] == "confirmed"
        assert "ADR-0005" in claims[claim_id]["note"]


def test_issue_reading_and_union_claims_are_distinct():
    claims = _claims()
    a5 = claims["BR7_srf08_a5_evaluable_dev"]
    union = claims["BR7_srf08_any_evaluable_dev"]
    assert "parse_surface_head" in a5["statement"]
    assert "assess()" in a5["statement"]
    assert "a5 03 34" in union["statement"] and "E5 0x00e7" in union["statement"]
    assert int(a5["passes"]) < int(union["passes"])


def test_proposed_registry_row_validates_without_changing_history():
    rows = list(l3.RESOLUTION_REGISTRY)
    index = next(i for i, row in enumerate(rows) if row.construct_id == "SRF-08")
    rows[index] = l3.Resolution(
        construct_id="SRF-08",
        outcome=l3.DECODED,
        evidence="docs/evidence/data/br7-srf08-claims.csv",
        claim_id="BR7_srf08_any_evaluable_dev",
        claim_label="confirmed",
        owner="N-301",
        note="a5 03 34 and E5 0x00e7 B-spline surface heads: Dev presence census",
    )
    score = l3.score_l3(ROOT, tuple(rows))
    assert score.resolved == 23
    assert score.by_outcome[l3.DECODED] == 15
    row = next(row for row in score.constructs if row.construct_id == "SRF-08")
    assert row.outcome == l3.DECODED
    assert row.citation["label"] == "confirmed"
    assert row.citation["observations"] == "1381"
