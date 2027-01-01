"""The reported, NON-GATING L2 coverage field (#78, plan N-642).

Pinned contracts:

- the metric is the reference-free proxy of
  ``scripts/triage/measure_viewer_fidelity.py`` (emitted area over the
  squared pool-envelope diagonal, used-vertex fraction), read back from the
  exporter's own PLY, with closed forms on the golden box fixture and the
  same numbers as the triage script;
- the runner attaches it to every exported part's ``l2`` record and
  aggregates the L2-pass parts per split, and the report still validates;
- it never gates: runs whose coverage rises, falls or cannot be measured
  get the same scalars, ``accepted`` and ``no_regret`` against the same
  baseline, and the history row carries no coverage at all;
- :func:`paired_delta` compares two reports part by part over the parts
  that pass in both.

Corpus-free: synthetic fixtures only.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from catpart.fitness.coverage import (
    PlyFormatError,
    measure_mesh,
    measure_ply,
    paired_delta,
    read_export_ply,
    split_block,
)
from catpart.fitness.runner import run_fitness
from catpart.geometry import build_export, ply
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_fixture
from test_fitness_runner import write_mini_corpus

REPO_ROOT = Path(__file__).resolve().parents[1]
REPORT_SCHEMA = load_schema("fitness-report-v0")

#: fixtures_gen's golden box: 20 x 100 x 60 mm (G2 worked example).
BOX_AREA = 2 * (20 * 100 + 20 * 60 + 100 * 60)
BOX_DIAG2 = 20 * 20 + 100 * 100 + 60 * 60


def write_ply(path: Path, pool, triangles) -> None:
    with path.open("wb") as fh:
        ply.write_binary_little_endian_ply(fh, pool, triangles)


# --- the metric ---------------------------------------------------------------


def test_measure_mesh_closed_form_with_an_unused_vertex() -> None:
    # A 3 x 4 right triangle (area 6) plus one unused pool vertex that
    # still sets the envelope: diag^2 = 3^2 + 4^2 + 12^2 = 169.
    pool = [(0.0, 0.0, 0.0), (3.0, 0.0, 0.0), (0.0, 4.0, 0.0), (0.0, 0.0, 12.0)]
    record = measure_mesh(pool, [(0, 1, 2)])
    assert record == {
        "area_mm2": 6.0,
        "bbox_diag_mm": 13.0,
        "area_density": round(6.0 / 169.0, 6),
        "pool_vertices": 4,
        "used_vertices": 3,
        "used_vertex_fraction": 0.75,
    }


def test_zero_denominators_are_null_not_zero() -> None:
    assert measure_mesh([], [])["area_density"] is None
    assert measure_mesh([], [])["used_vertex_fraction"] is None
    point = measure_mesh([(1.0, 1.0, 1.0)], [])
    assert point["area_density"] is None and point["used_vertex_fraction"] == 0.0


def test_ply_round_trip_and_foreign_layouts(tmp_path: Path) -> None:
    pool = [(0.0, 0.0, 0.0), (1.5, 0.0, 0.0), (0.0, 2.5, 0.0)]
    path = tmp_path / "mesh.ply"
    write_ply(path, pool, [(0, 1, 2)])
    assert read_export_ply(path) == (pool, [(0, 1, 2)])

    foreign = tmp_path / "ascii.ply"
    foreign.write_bytes(b"ply\nformat ascii 1.0\nelement vertex 0\nend_header\n")
    with pytest.raises(PlyFormatError):
        read_export_ply(foreign)
    truncated = tmp_path / "short.ply"
    truncated.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(PlyFormatError):
        read_export_ply(truncated)
    # The runner-facing reader turns every unreadable file into None.
    assert measure_ply(foreign) is None
    assert measure_ply(truncated) is None
    assert measure_ply(tmp_path / "missing.ply") is None


def test_golden_box_matches_closed_form_and_the_triage_script(tmp_path: Path) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=0, variant="geometry"))
    build_export(part, tmp_path / "box.ply")
    record = measure_ply(tmp_path / "box.ply")
    assert record["area_mm2"] == pytest.approx(BOX_AREA)
    assert record["bbox_diag_mm"] ** 2 == pytest.approx(BOX_DIAG2)
    assert record["area_density"] == pytest.approx(BOX_AREA / BOX_DIAG2, abs=1e-6)
    assert record["used_vertex_fraction"] == 1.0

    # Same numbers as the triage script the field starts from.
    script = REPO_ROOT / "scripts" / "triage" / "measure_viewer_fidelity.py"
    spec = importlib.util.spec_from_file_location("measure_viewer_fidelity", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    triage = module.measure_path(part)
    assert triage["exported_area_mm2"] == record["area_mm2"]
    assert triage["area_density"] == record["area_density"]
    assert triage["used_vertex_fraction"] == record["used_vertex_fraction"]
    assert triage["bbox_diag_mm"] == record["bbox_diag_mm"]


# --- aggregation and the paired delta -------------------------------------------


def cov(area: float, density: float, fraction: float = 1.0) -> dict:
    return {
        "area_mm2": area,
        "bbox_diag_mm": 1.0,
        "area_density": density,
        "pool_vertices": 4,
        "used_vertices": 4,
        "used_vertex_fraction": fraction,
    }


def test_split_block_counts_pass_parts_only() -> None:
    records = [
        {"status": "pass", "coverage": cov(10.0, 0.5, 1.0)},
        {"status": "pass", "coverage": cov(2.0, 0.1, 0.5)},
        {"status": "pass", "coverage": None},  # PLY unreadable
        {"status": "fail", "coverage": cov(99.0, 9.0)},  # gate failure: not aggregated
        {"status": "unavailable", "coverage": None},
    ]
    assert split_block(records) == {
        "parts": 2,
        "unmeasured": 1,
        "area_mm2_sum": 12.0,
        "area_density_sum": 0.6,
        "area_density_median": 0.3,
        "used_vertex_fraction_median": 0.75,
    }


def test_paired_delta_ignores_population_changes() -> None:
    def row(sha: str, status: str, coverage: dict | None) -> dict:
        return {"sha256": sha, "l2": {"status": status, "coverage": coverage}}

    base = [
        row("a", "pass", cov(10.0, 0.25)),
        row("b", "pass", cov(10.0, 0.25)),
        row("c", "fail", None),
    ]
    new = [
        row("a", "pass", cov(14.0, 0.35)),  # gained surface
        row("b", "pass", cov(9.0, 0.20)),  # lost surface
        row("c", "pass", cov(500.0, 0.9)),  # newly passing: not paired
    ]
    assert paired_delta(base, new) == {
        "paired_parts": 2,
        "gained": 1,
        "lost": 1,
        "area_density_delta": 0.05,
        "area_mm2_delta": 3.0,
    }


# --- the runner: reported on every exported part, never gated ---------------------


def run(tmp_path: Path) -> tuple[dict, dict]:
    row = run_fitness(tmp_path / "manifests" / "corpus-manifest.csv", include_exact_step=False)
    report = json.loads((tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8"))
    return row, report


def test_runner_reports_the_field_through_the_real_export_seam(
    tmp_path: Path,
) -> None:
    from test_fitness_l2 import write_fixture_files
    from test_fitness_runner import manifest_row, write_manifest

    files = {
        "geo-dev": ("dev", build_fixture("part", seed=11, variant="geometry")),
        "geo-ho": ("held-out", build_fixture("part", seed=12, variant="geometry")),
    }
    write_fixture_files(tmp_path, files)
    write_manifest(tmp_path, [manifest_row(n, s, d) for n, (s, d) in files.items()])
    _row, report = run(tmp_path)
    validate(report, REPORT_SCHEMA)

    for record in report["files"]:
        coverage = record["l2"]["coverage"]
        assert record["l2"]["status"] == "pass"
        assert coverage["area_mm2"] == pytest.approx(BOX_AREA)
        assert coverage["area_density"] == pytest.approx(BOX_AREA / BOX_DIAG2, abs=1e-6)
    block = report["splits"]["dev"]["l2"]["coverage"]
    assert block["parts"] == 1 and block["unmeasured"] == 0
    assert block["area_density_sum"] == pytest.approx(BOX_AREA / BOX_DIAG2, abs=1e-6)


def fake_seam(scale: float | None):
    """An all-pass decode seam returning a one-triangle mesh of area
    ``scale``**2 / 2 inside a fixed 0..10 envelope (``None``: no mesh)."""
    from test_fitness_l2 import pass_summary

    def fake(_path, _data, *, with_faces=False):
        if scale is not None:
            pool = [(0.0, 0.0, 0.0), (scale, 0.0, 0.0), (0.0, scale, 0.0), (10.0, 10.0, 10.0)]
            return pass_summary(), pool, [(0, 1, 2)], None
        return pass_summary(), None, None, None

    return fake


@pytest.mark.parametrize("second", [8.0, 1.0, None], ids=["rises", "falls", "unmeasured"])
def test_coverage_never_gates(tmp_path: Path, build_catpart, monkeypatch, second) -> None:
    # Same baseline, same L1/L2 outcomes; only the coverage of the second
    # run differs. Every verdict must equal the one of the unmeasured
    # control, so no gate can be reading the field.
    def two_runs(root: Path, second_scale: float | None) -> tuple[dict, dict]:
        write_mini_corpus(root, build_catpart)
        monkeypatch.setattr("catpart.fitness.runner._decode_part_buffer", fake_seam(4.0))
        run(root)
        monkeypatch.setattr("catpart.fitness.runner._decode_part_buffer", fake_seam(second_scale))
        return run(root)

    row, report = two_runs(tmp_path / "variant", second)
    control_row, _ = two_runs(tmp_path / "control", None)

    for key in ("accepted", "no_regret", "scalars"):
        assert row[key] == control_row[key]
    assert "coverage" not in json.dumps(row)  # the history row never carries it
    validate(report, REPORT_SCHEMA)
    block = report["splits"]["dev"]["l2"]["coverage"]
    if second is None:
        assert block["parts"] == 0 and block["area_density_sum"] is None
    else:
        assert block["parts"] == report["splits"]["dev"]["l2"]["pass"]
        assert block["area_mm2_sum"] == pytest.approx(block["parts"] * second**2 / 2)


def test_failed_export_has_a_null_field(tmp_path: Path, build_catpart, monkeypatch) -> None:
    from catpart.geometry.errors import ExportError

    def failing(_path, _data, *, with_faces=False):
        raise ExportError("missing-geometry-store", "no store")

    write_mini_corpus(tmp_path, build_catpart)
    monkeypatch.setattr("catpart.fitness.runner._decode_part_buffer", failing)
    _row, report = run(tmp_path)
    parts = [record for record in report["files"] if record["l2"] is not None]
    assert parts and all(record["l2"]["coverage"] is None for record in parts)
    validate(report, REPORT_SCHEMA)


def test_report_head_mentions_no_coverage_outside_l2(tmp_path: Path, build_catpart, monkeypatch) -> None:
    write_mini_corpus(tmp_path, build_catpart)
    monkeypatch.setattr("catpart.fitness.runner._decode_part_buffer", fake_seam(4.0))
    row, report = run(tmp_path)
    head = {key: value for key, value in report.items() if key not in ("splits", "files")}
    assert "coverage" not in json.dumps(head)
    assert "coverage" not in json.dumps(row["scalars"])
