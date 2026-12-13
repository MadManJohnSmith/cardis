"""CI-safe checks for the N-501 TR-1700 product -> failure join (#882)."""

from __future__ import annotations

import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/triage/n501_tr1700_product_failure.py"
DATA = ROOT / "docs/evidence/data"

MISSING_EXPORT_FACES = 420_361  # dyn-144 / issue83-wave6-summary.csv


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


def test_check_accepts_committed_csvs():
    result = _run("--check")
    assert result.returncode == 0, result.stderr


def test_selftest_passes():
    result = _run("--selftest")
    assert result.returncode == 0, result.stderr


def test_one_row_per_oracle_product_and_faces_reconcile():
    products = _rows("n501-tr1700-product-failure.csv")
    join = _rows("catia-step-oracle-join.csv")
    assert len(products) == len(join)
    assert sum(int(r["oracle_faces"]) for r in products) == sum(int(r["n_faces"]) for r in join)
    total = next(r for r in _rows("n501-tr1700-product-failure-steps.csv")
                 if r["step_file"] == "TOTAL")
    assert int(total["missing_export_faces"]) == MISSING_EXPORT_FACES
    classes = ("faces_refused_part", "faces_exported_part", "faces_status_unknown",
               "faces_no_catpart")
    assert sum(int(total[c]) for c in classes) == int(total["oracle_faces"])


def test_refused_products_never_exceed_missing_export_per_step():
    for row in _rows("n501-tr1700-product-failure-steps.csv"):
        missing = int(row["missing_export_faces"])
        assert int(row["faces_refused_part"]) + int(row["faces_no_catpart"]) <= missing


def test_attributed_share_is_reported_against_the_done_when_bar():
    causes = {(r["attribution"], r["cause"]): r
              for r in _rows("n501-tr1700-product-failure-causes.csv")}
    attributed = int(causes[("part_and_cause", "ALL")]["oracle_faces"])
    remaining = int(causes[("remaining", "")]["oracle_faces"])
    assert attributed + remaining == MISSING_EXPORT_FACES
    met = attributed / MISSING_EXPORT_FACES >= 0.90
    assert causes[("part_and_cause", "ALL")]["basis"].endswith("not met" if not met else "met")


def test_no_tr1700_part_is_a_dev_frame_part():
    # TR-1700 CATParts are a separate snapshot, not Dev corpus files: the
    # committed TR-1700 hashes are absent from the manifest and the frames.
    products = _rows("n501-tr1700-product-failure.csv")
    assert not any(r["dev_sha256"] or r["n401_primary_cause"] or r["dyn125_primary_cause"]
                   for r in products)
    known = {r["catpart_sha256"] for r in _rows("tr1700-multibody-source-parts.csv")}
    manifest = {line.split(",", 1)[0]
                for line in (ROOT / "manifests/corpus-manifest.csv").read_text().splitlines()}
    assert known and not known & manifest


def test_reachable_bound_adds_every_unknown_product_to_the_attributed_faces():
    causes = {(r["attribution"], r["cause"]): r
              for r in _rows("n501-tr1700-product-failure-causes.csv")}
    attributed = int(causes[("part_and_cause", "ALL")]["oracle_faces"])
    unknown = int(causes[("part_status_unknown", "")]["oracle_faces"])
    bound = causes[("reachable_bound", "")]
    assert int(bound["oracle_faces"]) == attributed + unknown
    reachable = (attributed + unknown) / MISSING_EXPORT_FACES >= 0.90
    assert bound["basis"].endswith("reachable" if reachable else "not reachable")


def test_paired_mismatch_stems_are_never_refused_stems():
    refused = {r["catpart_stem"] for r in _rows("tr1700-pareto-blockers-parts.csv")}
    paired = {r["catpart_stem"] for r in _rows("tr1700-pareto-blockers-mismatches.csv")}
    assert paired and not paired & refused


def test_every_catpart_stem_has_its_snapshot_hash():
    for row in _rows("n501-tr1700-product-failure.csv"):
        stems = [s for s in row["catpart_stem"].split(";") if s]
        hashes = [h for h in row["catpart_sha256"].split(";") if h]
        assert len(hashes) == len(stems)
        assert all(len(h) == 64 for h in hashes)
