"""CI-safe checks for the dyn-855 dyn-168 waiver census (N-231, #814)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py"
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-18-dyn-855-n231-dyn168-waiver-palmdown5motors2.md"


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


def test_check_accepts_committed_outputs():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_frame_is_the_dyn129_l2_fail_frame():
    frames = _rows("dyn-855-n231-dyn168-waiver-palmdown5motors2-frame.csv")
    with (DATA / "dyn-129-census.csv").open(newline="", encoding="utf-8") as handle:
        dyn129 = [row for row in csv.DictReader(handle) if row["l2_status"] == "fail"]
    dyn129.sort(key=lambda row: row["sha256"])
    assert len(frames) == len(dyn129) == 101
    assert [row["sha256"] for row in frames] == [row["sha256"] for row in dyn129]
    assert sum(1 for row in frames if row["kind"] == "part") == 95
    assert sum(1 for row in frames if row["kind"] != "part") == 6


def test_palm_row_documents_negative():
    palm = _rows("dyn-855-n231-dyn168-waiver-palmdown5motors2-palm.csv")
    assert len(palm) == 1
    assert palm[0]["score_failed_check"] == "degenerate-triangles"
    assert palm[0]["pool_vertices_unabsorbed_surplus"] == "1"
    assert palm[0]["seam_area_mesh_manifold"] == "True"
    assert palm[0]["edgeguard_seam_area_refused"] == "0"


def test_overedges_are_ten_four_use_edges():
    overedges = _rows("dyn-855-n231-dyn168-waiver-palmdown5motors2-overedges.csv")
    assert len(overedges) == 10
    assert all(row["uses"] == "4" for row in overedges)
    assert len({(row["edge_u"], row["edge_v"]) for row in overedges}) == 10


def test_claims_are_recomputed_from_csvs():
    frames = _rows("dyn-855-n231-dyn168-waiver-palmdown5motors2-frame.csv")
    overedges = _rows("dyn-855-n231-dyn168-waiver-palmdown5motors2-overedges.csv")
    claims = {row["claim"]: row for row in _rows("dyn-855-n231-dyn168-waiver-palmdown5motors2-claims.csv")}
    assert int(claims["DYN855_frame_rows"]["passes"]) == len(frames)
    assert int(claims["DYN855_frame_parts"]["passes"]) == 95
    assert int(claims["DYN855_palm_over_edges"]["passes"]) == len(overedges)
    assert claims["DYN855_palm_l2_status"]["label"] == "negative"
    assert claims["DYN855_dropdeg_over_edges"]["label"] == "negative"


def test_note_sources_and_markers():
    text = NOTE.read_text(encoding="utf-8")
    for name in (
        "dyn-855-n231-dyn168-waiver-palmdown5motors2-frame.csv",
        "dyn-855-n231-dyn168-waiver-palmdown5motors2-palm.csv",
        "dyn-855-n231-dyn168-waiver-palmdown5motors2-overedges.csv",
        "dyn-855-n231-dyn168-waiver-palmdown5motors2-claims.csv",
    ):
        assert f"docs/evidence/data/{name}" in text
    assert "<!-- dyn-855:result-table:begin" in text
    assert "<!-- dyn-855:result-table:end -->" in text
