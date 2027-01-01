"""Tests for split non-solid refusals and midpoint seam bridging."""

from __future__ import annotations

import dataclasses
import importlib.util
import math
import sys
from pathlib import Path

from catpart.brep.boundary_weld import SNAP_MAX_TOL_MM, midpoint_bridge_clusters
from catpart.brep.exact_types import ExactStepExport, FaceGroup
from catpart.brep.shell_closure import close_shells

REPO_ROOT = Path(__file__).resolve().parents[1]
EMITTER_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_emitter.py"
VALIDATOR_SCRIPT = REPO_ROOT / "scripts" / "triage" / "exact_step_validate.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


ese = _load("exact_step_emitter_split_test", EMITTER_SCRIPT)
esv = _load("exact_step_validate_split_test", VALIDATOR_SCRIPT)

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _part_file(tmp_path: Path) -> Path:
    path = tmp_path / "dummy.CATPart"
    path.write_bytes(b"V5_CFV2\x00" + b"\x00" * 64)
    return path


def _open_box_mesh(
    origin: Point = (0.0, 0.0, 0.0),
    size: Point = (10.0, 10.0, 10.0),
    *,
    face_id_offset: int = 0,
    component_id: int = 0,
) -> tuple[list[Point], list[FaceGroup]]:
    """A 5-sided open box missing its top (+Z) face."""
    vertices, _, groups = ese._box_geometry(
        origin, size, face_id_offset=face_id_offset, component_id=component_id
    )
    return list(vertices), list(groups[:-1])


def _flat_sheet_mesh(
    z: float = 25.0,
    *,
    face_id: int = 100,
    component_id: int = 1,
    vertex_offset: int = 0,
) -> tuple[list[Point], FaceGroup]:
    pts: list[Point] = [
        (0.0, 0.0, z),
        (4.0, 0.0, z),
        (4.0, 4.0, z),
        (0.0, 4.0, z),
    ]
    tris = (
        (vertex_offset, vertex_offset + 1, vertex_offset + 2),
        (vertex_offset, vertex_offset + 2, vertex_offset + 3),
    )
    return pts, FaceGroup(
        face_id=face_id,
        component_id=component_id,
        triangles=tris,
        provenance="record",
    )


def _cracked_box(gap_mm: float = 2e-3) -> tuple[list[Point], list[FaceGroup]]:
    """A unit box (10x10x10) split into two open halves separated by ``gap_mm`` along X=5."""
    half = gap_mm / 2.0
    # Left half: x in [0, 5 - half], missing x = 5 - half face (open boundary at x = 5 - half).
    left_pts, _, left_groups = ese._box_geometry(
        (0.0, 0.0, 0.0), (5.0 - half, 10.0, 10.0), face_id_offset=0, component_id=0
    )
    # Right half: x in [5 + half, 10], missing x = 5 + half face (open boundary at x = 5 + half).
    right_pts, _, right_groups = ese._box_geometry(
        (5.0 + half, 0.0, 0.0), (5.0 - half, 10.0, 10.0), face_id_offset=10, component_id=1
    )

    def _is_x_plane(pts, group, x_val):
        return all(
            abs(pts[v][0] - x_val) < 1e-9 for tri in group.triangles for v in tri
        )

    kept_left = [g for g in left_groups if not _is_x_plane(left_pts, g, 5.0 - half)]
    kept_right = [g for g in right_groups if not _is_x_plane(right_pts, g, 5.0 + half)]
    offset = len(left_pts)
    vertices = list(left_pts) + list(right_pts)
    groups = kept_left + [
        dataclasses.replace(
            g,
            triangles=tuple(
                (a + offset, b + offset, c + offset) for a, b, c in g.triangles
            ),
        )
        for g in kept_right
    ]
    return vertices, groups


# ---------------------------------------------------------------------------
# Non-solid refusal split + closure diagnostics + fallbacks
# ---------------------------------------------------------------------------


def test_empty_mesh_with_no_surface_display_refuses_distinctly_after_fallbacks(
    tmp_path: Path, monkeypatch
) -> None:
    summary = {"warnings": [{"class": "no-surface-display", "detail": "no surface"}]}
    monkeypatch.setattr(ese, "export_mesh_with_faces", lambda _d: (summary, [], [], []))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _d: ())
    monkeypatch.setattr(ese, "read_records", lambda _d: [object()])
    fallback_calls: list[str] = []

    def fake_stored(*_args, **_kwargs):
        fallback_calls.append("stored")
        return ese._refusal("no-stored-solid")

    def fake_framed(*_args, **_kwargs):
        fallback_calls.append("framed")
        return ese._refusal("no-framed-solid")

    monkeypatch.setattr(ese, "stored_solid_step", fake_stored)
    monkeypatch.setattr(ese, "framed_solid_step", fake_framed)

    export, vertices, triangles = ese.emit_exact_step(_part_file(tmp_path))

    assert fallback_calls == ["stored", "framed"]
    assert export.refusal == "empty-mesh-no-surface"
    assert export.metadata["stored_solids"] == "no-stored-solid"
    assert export.metadata["framed_solids"] == "no-framed-solid"
    assert export.metadata["closure_diagnostics"] == {
        "open_components": 0,
        "flat_components": 0,
        "closed_components": 0,
        "planar_loops": 0,
        "non_planar_loops": 0,
    }
    assert vertices == [] and triangles == []


def test_empty_mesh_preserves_stored_solid_fallback_when_fallback_succeeds(
    tmp_path: Path, monkeypatch
) -> None:
    summary = {"warnings": [{"class": "no-surface-display", "detail": "no surface"}]}
    monkeypatch.setattr(ese, "export_mesh_with_faces", lambda _d: (summary, [], [], []))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _d: ())
    monkeypatch.setattr(ese, "read_records", lambda _d: [object()])

    ok_export = ExactStepExport(
        step_text="ISO-10303-21;END-ISO-10303-21;",
        faces=(),
        shell_count=1,
        chord_vol_tol_rel=1e-6,
        refusal=None,
        metadata={},
    )
    monkeypatch.setattr(ese, "stored_solid_step", lambda *_a, **_k: ok_export)

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal is None
    assert export.metadata["road"] == "stored_solids"
    assert export.metadata["first_refusal"] == "empty-mesh-no-surface"


def test_empty_mesh_without_no_surface_display_stays_no_closed_shell(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(ese, "export_mesh_with_faces", lambda _d: ({}, [], [], []))
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _d: ())
    monkeypatch.setattr(ese, "read_records", lambda _d: None)
    monkeypatch.setattr(ese, "framed_solid_step", lambda *_a, **_k: ese._refusal("no-framed"))

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal == "no-closed-shell"


def test_pure_flat_sheets_refuse_open_sheet_not_solid_with_diagnostics(
    tmp_path: Path, monkeypatch
) -> None:
    pts1, g1 = _flat_sheet_mesh(z=0.0, face_id=0, component_id=0, vertex_offset=0)
    pts2, g2 = _flat_sheet_mesh(z=5.0, face_id=1, component_id=1, vertex_offset=len(pts1))
    vertices = pts1 + pts2
    groups = [g1, g2]
    triangles = [t for g in groups for t in g.triangles]
    monkeypatch.setattr(
        ese, "export_mesh_with_faces", lambda _d: ({}, vertices, triangles, groups)
    )
    monkeypatch.setattr(ese, "decode_exact_surfaces", lambda _d: ())
    monkeypatch.setattr(ese, "read_records", lambda _d: None)
    monkeypatch.setattr(ese, "framed_solid_step", lambda *_a, **_k: ese._refusal("no-framed"))

    export, _, _ = ese.emit_exact_step(_part_file(tmp_path))

    assert export.refusal == "open-sheet-not-solid"
    assert export.step_text == ""
    diag = export.metadata["closure_diagnostics"]
    assert diag["open_components"] == 2
    assert diag["flat_components"] == 2
    assert diag["closed_components"] == 0
    assert diag["planar_loops"] == 2
    assert diag["non_planar_loops"] == 0


def test_non_planar_open_box_stays_no_closed_shell_with_loop_diagnostics() -> None:
    vertices, groups = _open_box_mesh()
    # groups[:-1] omits the +X (x=10) face; shift one corner off x=10 to make
    # the open boundary loop genuinely non-planar.
    corner = vertices.index((10.0, 10.0, 10.0))
    vertices[corner] = (11.5, 10.0, 10.0)
    triangles = [t for g in groups for t in g.triangles]

    export, _ = ese._emit_from_groups(vertices, triangles, groups)

    assert export.refusal == "no-closed-shell"
    diag = export.metadata["closure_diagnostics"]
    assert diag["open_components"] == 1
    assert diag["flat_components"] == 0
    assert diag["closed_components"] == 0
    assert diag["non_planar_loops"] == 1


# ---------------------------------------------------------------------------
# A flat sheet is never capped
# ---------------------------------------------------------------------------


def test_pure_flat_sheet_never_produces_false_solid() -> None:
    pts, group = _flat_sheet_mesh(z=0.0, face_id=0, component_id=0, vertex_offset=0)
    result = close_shells(pts, [group], allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.closed_components_after == 0


# ---------------------------------------------------------------------------
# Midpoint seam bridging for 2e-3 mm cracks
# ---------------------------------------------------------------------------


def test_midpoint_seam_bridge_closes_2e3_crack_within_1e3_displacement() -> None:
    assert SNAP_MAX_TOL_MM == 1e-3
    vertices, groups = _cracked_box(gap_mm=2e-3)

    # Standard 1e-3 mm snap cannot close a 2e-3 mm gap.
    snapped = close_shells(vertices, groups, snap_tol_mm=SNAP_MAX_TOL_MM)
    assert snapped.closed_components_after == 0

    # Midpoint seam bridging closes the 2e-3 mm gap with <= 1e-3 mm per-vertex move.
    bridged = close_shells(vertices, groups, bridge_seam_tol_mm=2.0 * SNAP_MAX_TOL_MM)
    assert bridged.closed_components_after == 1
    assert bridged.boundary_edges_after == 0
    assert bridged.bridged_vertices > 0
    assert "seam-bridge" in bridged.steps

    # Verify every displaced vertex moved by at most SNAP_MAX_TOL_MM (1e-3 mm).
    clusters = midpoint_bridge_clusters(vertices, groups, max_gap_mm=2.0 * SNAP_MAX_TOL_MM)
    assert clusters
    for cluster, mid in clusters:
        for index in cluster:
            assert math.dist(vertices[index], mid) <= SNAP_MAX_TOL_MM + 1e-12

    # End-to-end emitter closes and renders the 2e-3 mm cracked box cleanly.
    triangles = [t for g in groups for t in g.triangles]
    export, _ = ese._emit_from_groups(vertices, triangles, groups)
    assert export.refusal is None, export.metadata
    assert export.metadata["shell_closure_bridged_vertices"] > 0
    assert export.shell_count == 1
    assert esv.analyze_rule1(export.step_text).ok


def test_midpoint_seam_bridge_rejects_gap_above_2e3() -> None:
    vertices, groups = _cracked_box(gap_mm=2.5e-3)
    bridged = close_shells(vertices, groups, bridge_seam_tol_mm=2.0 * SNAP_MAX_TOL_MM)
    assert bridged.closed_components_after == 0
    assert bridged.bridged_vertices == 0


def test_midpoint_seam_bridge_reverts_on_collapsed_triangle() -> None:
    # Two open triangles sharing a very narrow 1.5e-3 mm edge that would collapse
    # when both vertices are clustered together.
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (1.5e-3, 0.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    groups = [FaceGroup(face_id=0, component_id=0, triangles=((0, 1, 2),), provenance="record")]
    bridged = close_shells(vertices, groups, bridge_seam_tol_mm=2.0 * SNAP_MAX_TOL_MM)
    assert bridged.bridged_vertices == 0
    assert bridged.vertices == tuple(vertices)
    assert bridged.face_groups == tuple(groups)


def test_midpoint_seam_bridge_reverts_on_non_manifold_or_unclosed_result() -> None:
    # Two open triangles separated by 2e-3 mm along one edge, leaving the other
    # edges still open -> must revert because affected component does not close.
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (-1.0, 0.5, 0.0),
        (2e-3, 0.0, 0.0),
        (2e-3, 1.0, 0.0),
        (1.0, 0.5, 0.0),
    ]
    groups = [
        FaceGroup(
            face_id=0,
            component_id=0,
            triangles=((0, 1, 2), (4, 3, 5)),
            provenance="record",
        )
    ]
    bridged = close_shells(vertices, groups, bridge_seam_tol_mm=2.0 * SNAP_MAX_TOL_MM)
    assert bridged.bridged_vertices == 0
    assert bridged.vertices == tuple(vertices)
    assert bridged.face_groups == tuple(groups)


def test_failed_seam_bridge_leaves_the_planar_cap_retry_untouched(monkeypatch) -> None:
    vertices, groups = _cracked_box(gap_mm=2e-3)
    triangles = [t for g in groups for t in g.triangles]
    real_refine = ese.refine_with_stored_surfaces

    def refine(cur_vertices, *args, **kwargs):
        # Fail the fit on the bridged mesh only: its seam sits on x = 5.
        if any(abs(v[0] - 5.0) < 1e-9 for v in cur_vertices):
            raise ValueError("bridged mesh")
        return real_refine(cur_vertices, *args, **kwargs)

    monkeypatch.setattr(ese, "refine_with_stored_surfaces", refine)

    export, _ = ese._emit_from_groups(vertices, triangles, groups)

    assert export.refusal is None, export.metadata
    assert export.shell_count == 2
    assert export.metadata["shell_closure_planar_caps"] == 2


def test_bridged_seam_attempt_receives_the_retry_options(monkeypatch) -> None:
    vertices, groups = _cracked_box(gap_mm=2e-3)
    triangles = [t for g in groups for t in g.triangles]
    real_emit = ese._emit_from_groups
    bridged_options = []
    curves = (object(),)

    def emit(cur_vertices, *args, **kwargs):
        # Only the bridged mesh has its seam on x = 5.
        if any(abs(v[0] - 5.0) < 1e-9 for v in cur_vertices):
            bridged_options.append(
                tuple(kwargs.get(k) for k in ("join_cylinders", "adaptive_resplit", "stored_curves"))
            )
        return real_emit(cur_vertices, *args, **kwargs)

    monkeypatch.setattr(ese, "_emit_from_groups", emit)

    export, _ = ese._emit_from_groups(
        vertices,
        triangles,
        groups,
        join_cylinders=True,
        adaptive_resplit=True,
        stored_curves=curves,
    )

    assert export.refusal is None, export.metadata
    assert bridged_options == [(True, True, curves)]


def test_seam_bridge_never_trades_a_capped_component_for_a_dropped_one() -> None:
    cracked_vertices, cracked_groups = _cracked_box(gap_mm=2e-3)
    open_vertices, open_groups = _open_box_mesh(
        (20.0, 0.0, 0.0), face_id_offset=100, component_id=5
    )
    offset = len(cracked_vertices)
    vertices = cracked_vertices + open_vertices
    groups = cracked_groups + [
        dataclasses.replace(
            g,
            triangles=tuple(tuple(i + offset for i in t) for t in g.triangles),
        )
        for g in open_groups
    ]
    triangles = [t for g in groups for t in g.triangles]

    export, _ = ese._emit_from_groups(vertices, triangles, groups)

    assert export.refusal is None, export.metadata
    assert export.shell_count == 3


def test_non_manifold_solid_beside_a_sheet_is_not_reported_as_a_sheet() -> None:
    # Two boxes sharing one edge: no boundary edge, yet not a valid solid.
    first, _, first_groups = ese._box_geometry(
        (0.0, 0.0, 0.0), (1.0, 1.0, 1.0), face_id_offset=0, component_id=0
    )
    second, _, second_groups = ese._box_geometry(
        (1.0, 1.0, 0.0), (1.0, 1.0, 1.0), face_id_offset=10, component_id=0
    )
    vertices = list(first)
    remap = {}
    for index, point in enumerate(second):
        if point in vertices:
            remap[index] = vertices.index(point)
        else:
            remap[index] = len(vertices)
            vertices.append(point)
    groups = list(first_groups) + [
        dataclasses.replace(
            g, triangles=tuple(tuple(remap[i] for i in t) for t in g.triangles)
        )
        for g in second_groups
    ]
    sheet_points, sheet = _flat_sheet_mesh(vertex_offset=len(vertices))
    vertices += sheet_points
    groups.append(sheet)

    code, diag = ese._no_closed_shell_outcome(
        vertices,
        groups,
        [t for g in groups for t in g.triangles],
        no_surface_display=False,
    )

    assert code == "no-closed-shell", diag
