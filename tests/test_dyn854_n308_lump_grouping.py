"""CI-safe checks for the dyn-854 TOP-02 lump-grouping census (N-308, #834)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/build_dyn854_n308_lump_grouping.py"
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-17-dyn-854-n308-top02-lump-grouping.md"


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
    return {row["claim"]: row for row in _rows("dyn-854-n308-claims.csv")}


def test_check_accepts_committed_outputs():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_frame_is_the_dyn125_multi_solid_dev_frame():
    parts = _rows("dyn-854-n308-parts.csv")
    with (DATA / "dyn-125-dev-parts.csv").open(newline="", encoding="utf-8") as handle:
        dyn125 = [
            row
            for row in csv.DictReader(handle)
            if row.get("closed_shells") and int(row["closed_shells"]) >= 2
        ]
    assert len(parts) == len(dyn125) == 149
    assert {row["sha256"] for row in parts} == {row["sha256"] for row in dyn125}
    assert all(int(row["dyn125_closed_shells"]) >= 2 for row in parts)
    assert all(
        int(row["closed_shell_components"])
        == int(row["closed_solids"]) + int(row["void_shells"])
        for row in parts
    )


def test_claims_are_recomputed_from_part_rows():
    parts = _rows("dyn-854-n308-parts.csv")
    multiref = _rows("dyn-854-n308-multiref.csv")
    kinds = _rows("dyn-854-n308-kinds.csv")
    claims = _claims()
    e5_parts = [row for row in parts if row["e5_index"] == "yes"]

    assert int(claims["DYN854_parts_read"]["passes"]) == len(parts)
    assert int(claims["DYN854_dyn125_solids_reproduced"]["passes"]) == sum(
        1 for row in parts if row["closed_solids"] == row["dyn125_closed_shells"]
    )
    assert int(claims["DYN854_e5_index_parts"]["passes"]) == len(e5_parts)
    assert int(claims["DYN854_e5_records_refs_parsed"]["observations"]) == sum(
        int(row["e5_records"]) for row in parts
    )
    assert int(claims["DYN854_e5_records_refs_parsed"]["passes"]) == sum(
        int(row["e5_records_refs_parsed"]) for row in parts
    )
    assert int(claims["DYN854_e5_multi_body_records"]["passes"]) == sum(
        int(row["e5_multi_body_records"]) for row in parts
    ) == len(multiref)
    assert int(claims["DYN854_facet_multi_shell_records"]["passes"]) == sum(
        int(row["facet_record_multi_shell"]) for row in parts
    ) == 0
    assert int(claims["DYN854_record_kinds_once_per_solids"]["observations"]) == len(kinds)
    assert int(claims["DYN854_record_kinds_once_per_solids"]["passes"]) == 0
    assert int(claims["DYN854_record_kinds_once_per_shell_components"]["passes"]) == 0
    assert int(claims["DYN854_record_kinds_referencing_shell_ids"]["passes"]) == 0
    assert all(row["references_shell_ids"] == "no" for row in kinds)
    for claim_id in (
        "DYN854_e5_multi_body_records",
        "DYN854_facet_multi_shell_records",
        "DYN854_record_kinds_once_per_solids",
        "DYN854_record_kinds_once_per_shell_components",
        "DYN854_record_kinds_referencing_shell_ids",
    ):
        assert claims[claim_id]["label"] == "negative"


def test_multiref_rows_name_two_or_more_bodies():
    multiref = _rows("dyn-854-n308-multiref.csv")
    parts = {row["sha256"]: row for row in _rows("dyn-854-n308-parts.csv")}
    for row in multiref:
        assert row["sha256"] in parts
        assert int(row["body_ref_count"]) >= 2
        assert int(row["body_ref_count"]) <= int(row["ref_count"])
        assert len(row["target_bodies"].split(";")) == int(row["body_ref_count"])
        assert int(row["distinct_decoded_shells"]) <= int(row["decoded_shell_targets"])
        assert int(row["decoded_shell_targets"]) <= int(row["body_ref_count"])
        assert row["record_class_hex"] in {"0x01", "0xf4"}


def test_negative_note_records_checked_kinds_and_sources():
    text = NOTE.read_text(encoding="utf-8")
    for name in (
        "dyn-854-n308-parts.csv",
        "dyn-854-n308-kinds.csv",
        "dyn-854-n308-multiref.csv",
        "dyn-854-n308-claims.csv",
    ):
        assert f"docs/evidence/data/{name}" in text
    assert "<!-- dyn-854:result-table:begin" in text
    assert "<!-- dyn-854:result-table:end -->" in text
