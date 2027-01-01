"""Seam 3: ``catpart-export`` — the Phase 4 vertical build slice (G4, #32).

External behavior only, through the CLI entry point
(:func:`catpart.cli.main_export`, the seam the console script wraps) on
synthetic fixtures built by :mod:`fixtures_gen`: the schema-versioned
summary contract, the PLY parse-back (header, counts, index bounds,
finite coordinates), the golden geometry fixture's mesh invariants
(12 triangles, closed oriented manifold, CCW-outward winding) and the
classified error classes of every corrupted geometry variant.
"""

from __future__ import annotations

import json
import math
import struct
from pathlib import Path

import pytest

from catpart.schema import load_schema
from catpart.schema.validate import ValidationError, validate
from fixtures_gen import build_fixture

SUMMARY_SCHEMA = "export-summary-v1"


def run_export(tmp_path: Path, capsys, data: bytes, *, output: Path | None = None):
    """Write ``data`` as a .CATPart, run the export seam, return
    ``(code, captured, input_path, ply_path)``."""
    from catpart.cli import main_export

    path = tmp_path / "sample.CATPart"
    path.write_bytes(data)
    argv = [str(path)]
    if output is not None:
        argv += ["-o", str(output)]
        ply_path = output
    else:
        ply_path = path.with_suffix(".ply")
    code = main_export(argv)
    captured = capsys.readouterr()
    return code, captured, path, ply_path


def export_geometry(tmp_path: Path, capsys, variant: str = "geometry", seed: int = 7):
    """Export one geometry variant; assert success and schema validity."""
    code, captured, _, ply_path = run_export(
        tmp_path, capsys, build_fixture("part", seed=seed, variant=variant)
    )
    assert code == 0, captured.err
    summary = json.loads(captured.out)
    validate(summary, load_schema(SUMMARY_SCHEMA))
    return summary, ply_path


def parse_ply(path: Path):
    """Minimal stdlib parse-back of the binary little-endian PLY."""
    raw = path.read_bytes()
    marker = b"end_header\n"
    end = raw.index(marker) + len(marker)
    header = raw[:end].decode("ascii").splitlines()
    body = raw[end:]
    format_line = next(line for line in header if line.startswith("format "))
    n_vertices = int(
        next(line for line in header if line.startswith("element vertex")).split()[-1]
    )
    n_faces = int(
        next(line for line in header if line.startswith("element face")).split()[-1]
    )
    vertices = [
        struct.unpack("<fff", body[12 * i : 12 * i + 12]) for i in range(n_vertices)
    ]
    faces = []
    offset = 12 * n_vertices
    for _ in range(n_faces):
        count, a, b, c = struct.unpack("<Biii", body[offset : offset + 13])
        assert count == 3
        faces.append((a, b, c))
        offset += 13
    assert offset == len(body), "PLY body length mismatch"
    return format_line, vertices, faces, header


# --- golden geometry fixture: summary contract --------------------------

def test_golden_summary_contract(tmp_path: Path, capsys) -> None:
    # The 20x100x60 box: 8 pool vertices, 4 x 0x4a strips + 2 x 0x4c
    # polygons -> 12 triangles (F3/F4), a closed oriented manifold (F6)
    # with zero degenerate skips (F7) and no warnings.
    summary, _ = export_geometry(tmp_path, capsys)
    assert summary["schema_version"] == 1
    assert summary["vertex_count"] == 8
    assert summary["triangle_count"] == 12
    assert summary["bounding_box"]["min"] == [0.0, 0.0, 0.0]
    assert summary["bounding_box"]["max"] == [20.0, 100.0, 60.0]
    assert summary["store_ordinal"] == 0
    assert summary["origin_kind"] == "v5header"
    assert summary["pool_group_count"] == 1
    assert summary["facet_candidate_count"] == 6
    assert summary["facet_record_count"] == 6
    assert summary["degenerate_triangle_count"] == 0
    assert summary["mesh"] == {
        "edge_count": 18,
        "manifold": True,
        "closed": True,
        "oriented": True,
        "boundary_edge_count": 0,
    }
    assert summary["warnings"] == []


def test_golden_ply_parse_back(tmp_path: Path, capsys) -> None:
    summary, ply_path = export_geometry(tmp_path, capsys)
    format_line, vertices, faces, header = parse_ply(ply_path)
    assert format_line == "format binary_little_endian 1.0"
    assert header[0] == "ply"
    assert header[-1] == "end_header"
    assert len(vertices) == summary["vertex_count"] == 8
    assert len(faces) == summary["triangle_count"] == 12
    for x, y, z in vertices:
        assert all(math.isfinite(v) for v in (x, y, z))
    for a, b, c in faces:
        for index in (a, b, c):
            assert 0 <= index < len(vertices)


def test_golden_closed_manifold_edge_histogram(tmp_path: Path, capsys) -> None:
    # 12 box edges (once per adjacent face) + 6 face diagonals (once per
    # direction within the face): every undirected edge exactly twice,
    # each directed edge once — the F6 closed-solid invariants.
    _, vertices, faces, _ = parse_ply(export_geometry(tmp_path, capsys)[1])
    assert len(vertices) == 8
    undirected: dict[tuple[int, int], int] = {}
    directed: dict[tuple[int, int], int] = {}
    for a, b, c in faces:
        for e in ((a, b), (b, c), (c, a)):
            key = tuple(sorted(e))
            undirected[key] = undirected.get(key, 0) + 1
            directed[e] = directed.get(e, 0) + 1
    assert len(undirected) == 18
    assert set(undirected.values()) == {2}
    assert all(directed[(a, b)] == directed[(b, a)] for (a, b) in directed)


def test_golden_winding_ccw_outward(tmp_path: Path, capsys) -> None:
    # Winding law F5 preserved: the box is convex, so every triangle's
    # normal must point away from the solid's centroid (CCW seen from
    # outside = the OBJ/PLY convention).
    _, vertices, faces, _ = parse_ply(export_geometry(tmp_path, capsys)[1])
    centroid = [sum(v[i] for v in vertices) / len(vertices) for i in range(3)]

    def sub(a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

    def cross(a, b):
        return (
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0],
        )

    for a, b, c in faces:
        normal = cross(sub(vertices[b], vertices[a]), sub(vertices[c], vertices[a]))
        face_center = [
            (vertices[a][i] + vertices[b][i] + vertices[c][i]) / 3 for i in range(3)
        ]
        outward = sub(face_center, centroid)
        assert sum(normal[i] * outward[i] for i in range(3)) > 0.0


def test_export_is_deterministic(tmp_path: Path, capsys) -> None:
    # Same (kind, seed, variant) -> byte-identical PLY and summary.
    summary_a, ply_a = export_geometry(tmp_path, capsys, seed=11)
    summary_b, ply_b = export_geometry(tmp_path, capsys, seed=11)
    assert ply_a.read_bytes() == ply_b.read_bytes()
    assert json.dumps(summary_a, sort_keys=True) == json.dumps(summary_b, sort_keys=True)


def test_default_output_path_next_to_input(tmp_path: Path, capsys) -> None:
    code, captured, path, ply_path = run_export(
        tmp_path, capsys, build_fixture("part", seed=3, variant="geometry")
    )
    assert code == 0, captured.err
    assert ply_path == path.with_suffix(".ply")
    assert ply_path.is_file()


def test_output_flag_overrides_path(tmp_path: Path, capsys) -> None:
    out = tmp_path / "elsewhere.ply"
    code, captured, path, ply_path = run_export(
        tmp_path,
        capsys,
        build_fixture("part", seed=3, variant="geometry"),
        output=out,
    )
    assert code == 0, captured.err
    assert ply_path == out and out.is_file()
    assert not path.with_suffix(".ply").exists()


# --- open-shell valid variant: the warnings machinery -------------------

def test_open_shell_variant_exports_with_warnings(tmp_path: Path, capsys) -> None:
    # 5 of 6 faces (G3 F6's sheet-like open shells are legitimate clean
    # stores) plus one well-formed 0x41 record with a degenerate loop:
    # 10 triangles, boundary edges, and three warning classes — errors
    # stay reserved for genuinely unexportable stores.
    summary, _ = export_geometry(tmp_path, capsys, variant="geometry-open-shell")
    assert summary["vertex_count"] == 8
    assert summary["triangle_count"] == 10
    assert summary["degenerate_triangle_count"] == 1
    assert summary["mesh"]["manifold"] is True
    assert summary["mesh"]["closed"] is False
    assert summary["mesh"]["boundary_edge_count"] == 4
    classes = [w["class"] for w in summary["warnings"]]
    assert classes == [
        "degenerate-triangles-skipped",
        "open-shell",
        "unresolved-facet-family",
    ]
    unresolved = summary["warnings"][2]
    assert "0x41=1" in unresolved["detail"]


# --- corrupted geometry variants: classified error classes --------------

@pytest.mark.parametrize(
    ("variant", "error_class"),
    [
        ("geometry-bad-nested-magic", "missing-geometry-store"),
        ("geometry-truncated-pool", "malformed-pool-group"),
        ("geometry-out-of-range-refs", "undecoded-variant"),
        ("geometry-nan-coords", "malformed-pool-vertex"),
        ("geometry-missing-facet-payload", "undecoded-variant"),
        ("geometry-composite-index-space", "undecoded-variant"),
        ("geometry-empty-body", "empty-geometry-store"),
    ],
)
def test_corrupted_variants_classified(
    tmp_path: Path, capsys, variant: str, error_class: str
) -> None:
    code, captured, _, ply_path = run_export(
        tmp_path, capsys, build_fixture("part", seed=5, variant=variant)
    )
    assert code == 1
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["error_class"] == error_class
    assert error["detail"]
    assert not ply_path.exists(), "no partial PLY on failure"


def test_undecoded_variants_name_the_open_question(tmp_path: Path, capsys) -> None:
    # The refs-beyond-pool class cites G3's open item 2 in the detail
    # (the ticket's "no guessing" rule).  The composite-space class
    # cites its own gap since the stage-2c integration (#34,
    # 2026-11-11): this fixture's edge group carries no list node, so
    # the failure names the missing N1 node — the law decodes composite
    # stores that DO carry one.
    for variant, marker in (
        ("geometry-composite-index-space", "token-bearing list node"),
        ("geometry-out-of-range-refs", "open question"),
    ):
        code, captured, _, _ = run_export(
            tmp_path, capsys, build_fixture("part", seed=5, variant=variant)
        )
        assert code == 1
        error = json.loads(captured.err)
        assert error["error_class"] == "undecoded-variant"
        assert marker in error["detail"]


def test_plain_fixture_has_no_geometry_store(tmp_path: Path, capsys) -> None:
    # The A2 fixtures carry no CATStdCont block: nothing to export.
    code, captured, _, ply_path = run_export(
        tmp_path, capsys, build_fixture("part", seed=1)
    )
    assert code == 1
    assert json.loads(captured.err)["error_class"] == "missing-geometry-store"
    assert not ply_path.exists()


def test_missing_file_is_unreadable(tmp_path: Path, capsys) -> None:
    from catpart.cli import main_export

    code = main_export([str(tmp_path / "absent.CATPart")])
    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.err)["error_class"] == "unreadable-file"


# --- schema is the authority --------------------------------------------

def test_summary_schema_rejects_mutations(tmp_path: Path, capsys) -> None:
    summary, _ = export_geometry(tmp_path, capsys)
    schema = load_schema(SUMMARY_SCHEMA)
    with pytest.raises(ValidationError):
        validate({**summary, "schema_version": 0}, schema)
    with pytest.raises(ValidationError):
        validate({**summary, "triangle_count": "12"}, schema)
    with pytest.raises(ValidationError):
        validate(
            {**summary, "warnings": [{"class": "bogus", "detail": "x"}]}, schema
        )


# --- fixture generator contract ------------------------------------------

def test_geometry_fixture_seed_determinism() -> None:
    assert build_fixture("part", seed=9, variant="geometry") == build_fixture(
        "part", seed=9, variant="geometry"
    )
    assert build_fixture("part", seed=9, variant="geometry") != build_fixture(
        "part", seed=10, variant="geometry"
    )


def test_geometry_variants_classify_clean_through_fitness(
    tmp_path: Path,
) -> None:
    # Cross-ticket seam: the geometry-bearing files are genuine CATIA V5
    # containers — the fitness classifier (A2/#14) reads them clean.
    from catpart.fitness.runner import _classify_file

    for variant in ("geometry", "geometry-open-shell"):
        path = tmp_path / f"{variant}.CATPart"
        path.write_bytes(build_fixture("part", seed=4, variant=variant))
        classification, error, output = _classify_file(path)
        assert classification == "clean", (variant, error)
        assert output is not None and output["kind"] == "part"


def test_summary_and_warning_helpers_preserve_key_order_and_wording() -> None:
    from types import SimpleNamespace

    from catpart.geometry import export as exp
    from catpart.geometry import mesh

    triangles = [(0, 1, 2)]
    stats = mesh.mesh_stats(triangles)
    warnings: list[dict] = []
    grid_scan = SimpleNamespace(
        has_candidates=True,
        shaped=2,
        refused=2,
        relaxed=1,
        refusals=(("fold", 2),),
    )
    exp._append_grid_refused_warning(warnings, grid_scan, carriers_fallback=False)
    exp._append_grid_refused_warning(warnings, grid_scan, carriers_fallback=True)
    exp._append_open_shell_warning(warnings, stats.boundary_edges, "open sheet reason")
    exp._append_open_shell_warning(
        warnings,
        stats.boundary_edges,
        "(record-set suffix)",
        prefix="record set 1: ",
        separator=" ",
    )
    exp._append_unused_vertices_warning(warnings, [], 5, "pool vertices")
    exp._append_unused_vertices_warning(warnings, triangles, 5, "pool vertices")
    exp._append_unused_vertices_warning(
        warnings, triangles, 5, "local points", prefix="record set 1: "
    )

    assert warnings == [
        {
            "class": exp.WARN_GRID_REFUSED,
            "detail": (
                "2 grid candidate(s) refused (fold=2); their bytes were not emitted; "
                "1 of them recovered by the station-collapse/zero-area-skip relaxation (#59)"
            ),
        },
        {
            "class": exp.WARN_GRID_REFUSED,
            "detail": (
                "2 of 2 structured grid candidate(s) refused (fold=2); no triangle was "
                "emitted and their points are displayed as carriers "
                "(docs/evidence/2026-11-19-no-surface-fallback.md)"
            ),
        },
        {
            "class": exp.WARN_OPEN_SHELL,
            "detail": "3 boundary edges: open sheet reason",
        },
        {
            "class": exp.WARN_OPEN_SHELL,
            "detail": "record set 1: 3 boundary edges (record-set suffix)",
        },
        {
            "class": exp.WARN_UNUSED_VERTICES,
            "detail": "2 of 5 pool vertices are not referenced by any exported triangle",
        },
        {
            "class": exp.WARN_UNUSED_VERTICES,
            "detail": "record set 1: 2 of 5 local points are not referenced by any exported triangle",
        },
    ]

    summary = exp._build_summary(
        vertex_count=5,
        triangle_count=1,
        bounding_box=([0.0, 0.0, 0.0], [1.0, 1.0, 0.0]),
        warnings=warnings,
        mesh_stats=stats,
        composite={"stage": "identity"},
        store_recovery=None,
    )
    assert list(summary.keys()) == [
        "schema_version",
        "vertex_count",
        "triangle_count",
        "bounding_box",
        "warnings",
        "store_ordinal",
        "origin_kind",
        "pool_group_count",
        "facet_candidate_count",
        "facet_record_count",
        "degenerate_triangle_count",
        "mesh",
        "composite",
    ]
    assert summary["mesh"] == exp._mesh_block(stats)


# --- batch directory discovery and parallel export -----------------------

def test_single_file_with_output_dir_emits_one_object(tmp_path: Path, capsys) -> None:
    from catpart.cli import main_export

    src = tmp_path / "part.CATPart"
    src.write_bytes(build_fixture("part", seed=1, variant="geometry"))
    out = tmp_path / "out"
    assert main_export([str(src), "--output-dir", str(out)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert isinstance(summary, dict)
    assert (out / "part.ply").is_file()


def test_batch_multi_file_export_beside_inputs(tmp_path: Path, capsys) -> None:
    from catpart.cli import main_export

    part_b = tmp_path / "b.CATPart"
    part_a = tmp_path / "a.CATPart"
    part_b.write_bytes(build_fixture("part", seed=1, variant="geometry"))
    part_a.write_bytes(build_fixture("part", seed=2, variant="geometry"))

    code = main_export([str(part_b), str(part_a)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert [r["path"] for r in records] == [str(part_b), str(part_a)]
    schema = load_schema(SUMMARY_SCHEMA)
    for entry, src in zip(records, (part_b, part_a), strict=True):
        expected_ply = src.with_suffix(".ply")
        assert entry["output_path"] == str(expected_ply)
        assert entry["format"] == "ply"
        assert expected_ply.is_file()
        validate(entry, schema)
        assert entry["triangle_count"] == 12


def test_batch_directory_discovery_non_recursive_and_case_insensitive(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    root = tmp_path / "cad"
    nested = root / "sub"
    nested.mkdir(parents=True)

    top_part_lower = root / "first.catpart"
    top_part_upper = root / "second.CATPART"
    top_product = root / "third.CATPRODUCT"
    ignored_txt = root / "notes.txt"
    nested_part = nested / "deep.CATPart"

    top_part_lower.write_bytes(build_fixture("part", seed=3, variant="geometry"))
    top_part_upper.write_bytes(build_fixture("part", seed=4, variant="geometry"))
    top_product.write_bytes(build_fixture("product", seed=4))
    ignored_txt.write_text("not a cad file")
    nested_part.write_bytes(build_fixture("part", seed=5, variant="geometry"))

    code = main_export([str(root)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert "skipped 1 .CATProduct" in captured.err
    assert "cardis assembly" in captured.err

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert [r["path"] for r in records] == [
        str(top_part_lower),
        str(top_part_upper),
    ]
    assert top_part_lower.with_suffix(".ply").is_file()
    assert top_part_upper.with_suffix(".ply").is_file()
    assert not top_product.with_suffix(".ply").exists()
    assert not nested_part.with_suffix(".ply").exists()


def test_batch_directory_recursive_and_out_dir_layout(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    root = tmp_path / "input"
    nested = root / "a" / "b"
    nested.mkdir(parents=True)
    out_dir = tmp_path / "exported" / "meshes"

    p1 = root / "root.CATPart"
    p2 = nested / "leaf.catpart"
    p1.write_bytes(build_fixture("part", seed=6, variant="geometry"))
    p2.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    code = main_export([str(root), "-r", "--out-dir", str(out_dir)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 2

    expected_p1 = out_dir / "root.ply"
    expected_p2 = out_dir / "a" / "b" / "leaf.ply"
    assert expected_p1.is_file()
    assert expected_p2.is_file()
    assert not p1.with_suffix(".ply").exists()
    assert not p2.with_suffix(".ply").exists()

    by_input = {r["path"]: r for r in records}
    assert by_input[str(p1)]["output_path"] == str(expected_p1)
    assert by_input[str(p2)]["output_path"] == str(expected_p2)


def test_batch_parallel_jobs_2(tmp_path: Path, capsys) -> None:
    from catpart.cli import main_export

    root = tmp_path / "parallel"
    root.mkdir()
    out_dir = tmp_path / "parallel_out"

    inputs = []
    for idx in range(4):
        p = root / f"part_{idx}.CATPart"
        p.write_bytes(build_fixture("part", seed=10 + idx, variant="geometry"))
        inputs.append(p)

    code = main_export([str(root), "--out-dir", str(out_dir), "--jobs", "2"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 4
    assert [r["path"] for r in records] == [str(p) for p in inputs]
    for p in inputs:
        ply_path = out_dir / p.with_suffix(".ply").name
        assert ply_path.is_file()
        _, vertices, faces, _ = parse_ply(ply_path)
        assert len(vertices) == 8
        assert len(faces) == 12


def test_batch_partial_failure_exits_1_and_reports_all(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    good = tmp_path / "good.CATPart"
    bad = tmp_path / "bad.CATPart"
    good.write_bytes(build_fixture("part", seed=8, variant="geometry"))
    bad.write_bytes(build_fixture("part", seed=8))  # no CATStdCont store

    code = main_export([str(good), str(bad), "-j", "2"])
    captured = capsys.readouterr()
    assert code == 1

    records = json.loads(captured.out)
    assert [r["path"] for r in records] == [str(good)]
    assert good.with_suffix(".ply").is_file()
    assert not bad.with_suffix(".ply").exists()

    err_lines = [json.loads(line) for line in captured.err.strip().splitlines()]
    assert len(err_lines) == 1
    assert err_lines[0]["path"] == str(bad)
    assert err_lines[0]["error_class"] == "missing-geometry-store"
    assert err_lines[0]["detail"]


def test_batch_empty_directory_exits_1_with_error(tmp_path: Path, capsys) -> None:
    from catpart.cli import main_export

    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    (empty_dir / "readme.txt").write_text("no cad files here")

    code = main_export([str(empty_dir)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["error_class"] == "no-input-files"
    assert "no matching" in error["detail"].lower()


def test_batch_duplicate_basenames_under_out_dir_rejected(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    dir_a = tmp_path / "dir_a"
    dir_b = tmp_path / "dir_b"
    dir_a.mkdir()
    dir_b.mkdir()
    p_a = dir_a / "same.CATPart"
    p_b = dir_b / "same.CATPart"
    p_a.write_bytes(build_fixture("part", seed=1, variant="geometry"))
    p_b.write_bytes(build_fixture("part", seed=2, variant="geometry"))
    out_dir = tmp_path / "out"

    with pytest.raises(SystemExit) as exc_info:
        main_export([str(p_a), str(p_b), "--out-dir", str(out_dir)])
    assert exc_info.value.code == 2
    assert "collision" in capsys.readouterr().err.lower()
    assert not out_dir.exists()


@pytest.mark.parametrize(
    "argv_builder",
    [
        lambda p1, p2, d, out: [str(p1), str(p2), "-o", str(out / "x.ply")],
        lambda p1, p2, d, out: [str(d), "-o", str(out / "x.ply")],
        lambda p1, p2, d, out: [str(p1), "--out-dir", str(out), "-o", str(out / "x.ply")],
        lambda p1, p2, d, out: [str(p1), "-r", "-o", str(out / "x.ply")],
        lambda p1, p2, d, out: [str(p1), "-j", "2", "-o", str(out / "x.ply")],
        lambda p1, p2, d, out: [str(p1), "--jobs", "0"],
        lambda p1, p2, d, out: [str(p1), "--jobs", "-1"],
    ],
)
def test_batch_invalid_flag_combinations_exit_2(
    tmp_path: Path, argv_builder
) -> None:
    from catpart.cli import main_export

    d = tmp_path / "folder"
    d.mkdir()
    p1 = tmp_path / "one.CATPart"
    p2 = tmp_path / "two.CATPart"
    p1.write_bytes(build_fixture("part", seed=1, variant="geometry"))
    p2.write_bytes(build_fixture("part", seed=2, variant="geometry"))
    out = tmp_path / "out"

    with pytest.raises(SystemExit) as exc_info:
        main_export(argv_builder(p1, p2, d, out))
    assert exc_info.value.code == 2


def test_scan_pool_groups_truncated_eof_wrapper_skips_safely() -> None:
    from catpart.geometry.pool import FULL_WRAP, POOL_SUBKIND, scan_pool_groups

    data = FULL_WRAP + POOL_SUBKIND
    groups, kinds = scan_pool_groups(data, 0, len(data))
    assert groups == []
    assert kinds == [POOL_SUBKIND]

    # Oversized body_hi clamps to len(data) without raising IndexError.
    groups, kinds = scan_pool_groups(data, 0, len(data) + 64)
    assert groups == []
    assert kinds == [POOL_SUBKIND]


def test_export_truncated_catprtcont_pool_wrapper_returns_classified_error(
    tmp_path: Path, capsys
) -> None:
    payload = (
        b"V5_CFV2\x00"
        + b"\x00" * 24
        + b"\x34\x12CATStorageProperty"
        + b"CATUnicodeString\xa0\x02\x00\x00\x00\x00\x34"
        + bytes([len(b"CATPrtCont")])
        + b"CATPrtCont"
        + b"\x01\x01\x01\x02\x01\x00"
        + b"\x10\x24\x04\xff\xff\x00\x00\x00\x01\x06"
    )
    assert len(payload) == 102

    code, captured, _, ply_path = run_export(tmp_path, capsys, payload)
    assert code == 1
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["error_class"] == "missing-geometry-store"
    assert not ply_path.exists()


def test_single_file_jobs_1_emits_single_object(tmp_path: Path, capsys) -> None:
    from catpart.cli import main_export

    src = tmp_path / "one.CATPart"
    src.write_bytes(build_fixture("part", seed=1, variant="geometry"))

    code_default = main_export([str(src)])
    out_default = capsys.readouterr()
    assert code_default == 0, out_default.err

    code_j1 = main_export([str(src), "-j", "1"])
    out_j1 = capsys.readouterr()
    assert code_j1 == 0, out_j1.err
    assert out_j1.err == ""

    summary = json.loads(out_j1.out)
    assert isinstance(summary, dict)
    validate(summary, load_schema(SUMMARY_SCHEMA))
    assert summary == json.loads(out_default.out)


def test_single_file_jobs_1_accepts_output_flag(tmp_path: Path, capsys) -> None:
    from catpart.cli import main_export

    src = tmp_path / "one.CATPart"
    src.write_bytes(build_fixture("part", seed=2, variant="geometry"))
    out = tmp_path / "custom.ply"

    code = main_export([str(src), "-j", "1", "-o", str(out)])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    assert out.is_file()
    assert not src.with_suffix(".ply").exists()

    summary = json.loads(captured.out)
    assert isinstance(summary, dict)
    validate(summary, load_schema(SUMMARY_SCHEMA))
    assert summary["triangle_count"] == 12


def test_single_file_jobs_2_with_output_mentions_jobs_gt_1(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    src = tmp_path / "one.CATPart"
    src.write_bytes(build_fixture("part", seed=3, variant="geometry"))
    out = tmp_path / "out.ply"

    with pytest.raises(SystemExit) as exc_info:
        main_export([str(src), "-j", "2", "-o", str(out)])
    assert exc_info.value.code == 2
    assert "--jobs > 1" in capsys.readouterr().err


def test_batch_progress_flag_streams_stderr_lines_for_ok_and_error(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    good = tmp_path / "good.CATPart"
    bad = tmp_path / "bad.CATPart"
    good.write_bytes(build_fixture("part", seed=4, variant="geometry"))
    bad.write_bytes(build_fixture("part", seed=4))  # no CATStdCont store

    code = main_export([str(good), str(bad), "--progress"])
    captured = capsys.readouterr()
    assert code == 1

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert [r["path"] for r in records] == [str(good)]

    err_lines = captured.err.strip().splitlines()
    assert err_lines[0] == "[1/2] ok good.CATPart"
    assert err_lines[1] == "[2/2] error bad.CATPart"
    err_json = json.loads(err_lines[2])
    assert err_json["path"] == str(bad)
    assert err_json["error_class"] == "missing-geometry-store"


def test_batch_tty_enables_progress_and_quiet_suppresses_it(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    import sys

    from catpart.cli import main_export

    good = tmp_path / "good.CATPart"
    bad = tmp_path / "bad.CATPart"
    good.write_bytes(build_fixture("part", seed=5, variant="geometry"))
    bad.write_bytes(build_fixture("part", seed=5))  # no CATStdCont store

    monkeypatch.setattr(sys.stderr, "isatty", lambda: True)

    # TTY emits progress lines automatically.
    code_tty = main_export([str(good), str(bad)])
    captured_tty = capsys.readouterr()
    assert code_tty == 1
    tty_lines = captured_tty.err.strip().splitlines()
    assert tty_lines[0] == "[1/2] ok good.CATPart"
    assert tty_lines[1] == "[2/2] error bad.CATPart"
    assert json.loads(tty_lines[2])["error_class"] == "missing-geometry-store"

    # -q / --quiet suppresses progress lines even with TTY and --progress,
    # while keeping machine-readable error JSON lines on stderr.
    code_quiet = main_export([str(good), str(bad), "--progress", "-q"])
    captured_quiet = capsys.readouterr()
    assert code_quiet == 1
    quiet_lines = captured_quiet.err.strip().splitlines()
    assert len(quiet_lines) == 1
    err_json = json.loads(quiet_lines[0])
    assert err_json["path"] == str(bad)
    assert err_json["error_class"] == "missing-geometry-store"


def test_batch_parallel_out_of_order_completion_preserves_input_order(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    import concurrent.futures

    from catpart.cli import main_export

    p_a = tmp_path / "a.CATPart"
    p_b = tmp_path / "b.CATPart"
    p_c = tmp_path / "c.CATPart"
    p_a.write_bytes(build_fixture("part", seed=11, variant="geometry"))
    p_b.write_bytes(build_fixture("part", seed=12, variant="geometry"))
    p_c.write_bytes(build_fixture("part", seed=13, variant="geometry"))

    def reversed_as_completed(fs):
        ordered = list(fs)
        for fut in reversed(ordered):
            fut.result()
            yield fut

    monkeypatch.setattr(concurrent.futures, "as_completed", reversed_as_completed)

    code = main_export([str(p_a), str(p_b), str(p_c), "-j", "2", "--progress"])
    captured = capsys.readouterr()
    assert code == 0

    # Progress lines reflect completion order (reversed: c, b, a).
    assert captured.err.strip().splitlines() == [
        "[1/3] ok c.CATPart",
        "[2/3] ok b.CATPart",
        "[3/3] ok a.CATPart",
    ]

    # Stdout JSON array preserves deterministic input order (a, b, c).
    records = json.loads(captured.out)
    assert [r["path"] for r in records] == [str(p_a), str(p_b), str(p_c)]


def test_batch_summary_flag_prints_concise_text_summary(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    good_a = tmp_path / "a.CATPart"
    good_b = tmp_path / "b.CATPart"
    bad = tmp_path / "bad.CATPart"
    good_a.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    good_b.write_bytes(build_fixture("part", seed=8, variant="geometry-open-shell"))
    bad.write_bytes(build_fixture("part", seed=9))  # no CATStdCont store

    code = main_export([str(good_a), str(good_b), str(bad), "--summary"])
    captured = capsys.readouterr()
    assert code == 1

    out_line = captured.out.strip()
    assert "\n" not in out_line
    assert "2/3 files" in out_line
    assert "1 failed" in out_line
    assert "22 triangles" in out_line
    assert out_line.endswith("s")
    with pytest.raises(json.JSONDecodeError):
        json.loads(out_line)

    # Error JSON line is still emitted on stderr.
    err_json = json.loads(captured.err.strip())
    assert err_json["path"] == str(bad)
    assert err_json["error_class"] == "missing-geometry-store"


def test_single_file_summary_flag_prints_concise_text_summary(
    tmp_path: Path, capsys
) -> None:
    from catpart.cli import main_export

    src = tmp_path / "one.CATPart"
    src.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    code = main_export([str(src), "-j", "1", "--summary"])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""

    out_line = captured.out.strip()
    assert "1/1 file" in out_line
    assert "0 failed" in out_line
    assert "12 triangles" in out_line
    assert out_line.endswith("s")
    with pytest.raises(json.JSONDecodeError):
        json.loads(out_line)
