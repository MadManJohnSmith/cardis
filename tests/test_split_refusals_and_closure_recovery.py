"""Tests for split non-solid refusals, per-component closure, midpoint seam
bridging, and multi-body tangent-seam vertex duplication.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import math
import sys
from pathlib import Path

from catpart.brep.boundary_weld import SNAP_MAX_TOL_MM, midpoint_bridge_clusters
from catpart.brep.exact_types import ExactStepExport, FaceGroup
from catpart.brep.shell_closure import close_shells, diagnose_open_components
from catpart.geometry import composite
from catpart.geometry.mesh import EdgeGuard, edge_uses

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
# Requirement 1 & 2: Non-solid refusal split + closure diagnostics + fallbacks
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
# Requirement 3: Per-component closure for mixed volumetric + flat-sheet parts
# ---------------------------------------------------------------------------


def test_mixed_component_closes_volumetric_body_and_leaves_flat_sheet_uncapped() -> None:
    box_pts, box_groups = _open_box_mesh()
    sheet_pts, sheet_group = _flat_sheet_mesh(
        z=25.0, face_id=50, component_id=1, vertex_offset=len(box_pts)
    )
    vertices = box_pts + sheet_pts
    groups = box_groups + [sheet_group]

    result = close_shells(vertices, groups, allow_planar_caps=True)

    assert len(result.planar_caps) == 1
    assert result.closed_components_after == 1
    diag = diagnose_open_components(result.vertices, result.face_groups)
    assert diag["closed_components"] == 1
    assert diag["open_components"] == 1
    assert diag["flat_components"] == 1

    # End-to-end exact STEP emission succeeds on the volumetric solid only.
    triangles = [t for g in groups for t in g.triangles]
    export, _ = ese._emit_from_groups(vertices, triangles, groups)
    assert export.refusal is None, export.metadata
    assert export.shell_count == 1
    assert esv.analyze_rule1(export.step_text).ok


def test_pure_flat_sheet_never_produces_false_solid() -> None:
    pts, group = _flat_sheet_mesh(z=0.0, face_id=0, component_id=0, vertex_offset=0)
    result = close_shells(pts, [group], allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.closed_components_after == 0


# ---------------------------------------------------------------------------
# Requirement 4: Midpoint seam bridging for 2e-3 mm cracks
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


# ---------------------------------------------------------------------------
# Requirement 5: Multi-body tangent-seam vertex duplication in composite.py
# ---------------------------------------------------------------------------


def test_tangent_seam_duplication_admits_second_shell_without_non_manifold_edges() -> None:
    # Shell 1 (closed tetrahedron on 0, 1, 2, 3) already uses seam edge (0, 1) twice.
    # Shell 2 (closed tetrahedron on 0, 1, 4, 5) arrives via dup-pin loops sharing
    # seam edge (0, 1) tangentially.  Both shells must stay closed and 2-manifold.
    elements = [
        (0, (0.0, 0.0, 0.0)),  # 0 (seam vertex A)
        (0, (1.0, 0.0, 0.0)),  # 1 (seam vertex B)
        (0, (0.5, 1.0, 0.0)),  # 2 (shell 1 apex 1)
        (0, (0.5, 0.5, 1.0)),  # 3 (shell 1 apex 2)
        (0, (0.5, -1.0, 0.0)),  # 4 (shell 2 apex 1)
        (1, None),  # 5 -> dup-pins to element 4 (rank 4)
        (0, (0.5, -0.5, -1.0)),  # 6 (shell 2 apex 2)
        (1, None),  # 7 -> dup-pins to element 6 (rank 5)
    ]
    points = [pt for _v, pt in elements if pt is not None]
    written_rank = {
        i: rank
        for rank, i in enumerate(i for i, (_v, pt) in enumerate(elements) if pt is not None)
    }
    # Closed tetrahedron 1 (4 faces, every edge used twice, including (0, 1)).
    shell1_tris = [(0, 1, 2), (1, 0, 3), (0, 2, 3), (1, 3, 2)]
    # Closed tetrahedron 2 arriving via dup-pin loops, tangent along seam edge (0, 1).
    dropped = [
        (0x42, None, (0, 1, 5)),
        (0x42, None, (1, 0, 7)),
        (0x42, None, (0, 5, 7)),
        (0x42, None, (1, 7, 5)),
    ]

    result = composite._e0b_dup_pin(elements, points, written_rank, dropped, shell1_tris)

    assert result["loops"] == 4
    assert result["refused"] == 0
    assert result["degenerate"] == 0
    assert len(result["triangles"]) == 4
    assert len(result["extra_points"]) == 2

    all_tris = shell1_tris + result["triangles"]
    uses = edge_uses(all_tris)
    assert min(uses.values()) == 2
    assert max(uses.values()) == 2
    # Shell 2's two seam faces share the duplicated seam edge (6, 7), keeping Shell 2 closed.
    assert uses[(6, 7)] == 2
    # Every vertex index in all_tris is valid in points and no triangle is degenerate.
    for a, b, c in all_tris:
        assert 0 <= a < len(points)
        assert 0 <= b < len(points)
        assert 0 <= c < len(points)
        assert len({a, b, c}) == 3


def test_tangent_seam_duplication_rolls_back_open_stray_patch() -> None:
    # Regression guard for 65329ee154d0 (rule3): if a refused curve-entry loop
    # touches a 2-used seam edge of an existing shell without closing a second
    # 2-manifold shell, _e0b_dup_pin must roll back the seam split completely
    # (zero extra points, zero stray triangles) so downstream closure and Rule 3
    # see the exact unmodified mesh.
    elements = [
        (0, (0.0, 0.0, 0.0)),  # 0 (seam vertex A)
        (0, (1.0, 0.0, 0.0)),  # 1 (seam vertex B)
        (0, (0.5, 1.0, 0.0)),  # 2 (shell 1 apex 1)
        (0, (0.5, 0.5, 1.0)),  # 3 (shell 1 apex 2)
        (0, (0.5, -1.0, 0.0)),  # 4 (stray open patch vertex)
        (1, None),  # 5 -> dup-pins to element 4
    ]
    points = [pt for _v, pt in elements if pt is not None]
    orig_len = len(points)
    written_rank = {
        i: rank
        for rank, i in enumerate(i for i, (_v, pt) in enumerate(elements) if pt is not None)
    }
    shell1_tris = [(0, 1, 2), (1, 0, 3), (0, 2, 3), (1, 3, 2)]
    dropped = [(0x42, None, (0, 1, 5))]

    result = composite._e0b_dup_pin(elements, points, written_rank, dropped, shell1_tris)

    assert result["loops"] == 0
    assert result["refused"] == 1
    assert result["triangles"] == []
    assert "extra_points" not in result
    assert len(points) == orig_len


def test_tangent_seam_rollback_preserves_two_component_planar_cap_rescue() -> None:
    # End-to-end model of 65329ee154d0: component 1 is closed, component 2 is open
    # with one planar hole (rescued by planar_caps=True), and a refused dup-pin
    # loop touches a 2-used seam edge of component 1.  Rolling back the stray
    # split keeps component 2 eligible for planar-cap rescue -> 2 closed solids.
    c1_pts, _, c1_groups = ese._box_geometry(
        (0.0, 0.0, 0.0), (10.0, 10.0, 10.0), face_id_offset=0, component_id=0
    )
    c2_pts, c2_groups = _open_box_mesh(
        (20.0, 0.0, 0.0), (10.0, 10.0, 10.0), face_id_offset=10, component_id=1
    )
    offset = len(c1_pts)
    stray_pt = (5.0, -5.0, 0.0)
    elements = [(0, pt) for pt in c1_pts] + [(0, pt) for pt in c2_pts] + [
        (0, stray_pt),
        (1, None),  # dup-pins to stray_pt
    ]
    points = [pt for _v, pt in elements if pt is not None]
    written_rank = {
        i: rank
        for rank, i in enumerate(i for i, (_v, pt) in enumerate(elements) if pt is not None)
    }
    c1_tris = [t for g in c1_groups for t in g.triangles]
    c2_tris = [
        (a + offset, b + offset, c + offset) for g in c2_groups for a, b, c in g.triangles
    ]
    stray_skip_idx = len(elements) - 1
    # Edge (0, 1) is a 2-used edge of closed box c1.
    dropped = [(0x42, None, (0, 1, stray_skip_idx))]

    dp = composite._e0b_dup_pin(elements, points, written_rank, dropped, c1_tris + c2_tris)
    assert dp["loops"] == 0
    assert "extra_points" not in dp

    # Downstream emitter rescues component 2 with 1 planar cap -> 2 closed solids.
    shifted_c2_groups = [
        dataclasses.replace(
            g,
            triangles=tuple(
                (a + offset, b + offset, c + offset) for a, b, c in g.triangles
            ),
        )
        for g in c2_groups
    ]
    all_groups = list(c1_groups) + shifted_c2_groups
    all_tris = [t for g in all_groups for t in g.triangles]
    export, _ = ese._emit_from_groups(points[: offset + len(c2_pts)], all_tris, all_groups)
    assert export.refusal is None, export.metadata
    assert export.shell_count == 2
    assert export.metadata.get("rescue_dropped_components") is True
    assert export.metadata.get("shell_closure_planar_caps") == 1
    assert esv.analyze_rule1(export.step_text).ok


def test_tangent_seam_duplication_does_not_split_duplicate_or_folded_triangle() -> None:
    points = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.5, 1.0, 0.0),
        (0.5, 0.0, 1.0),
    ]
    placed = [(0, 1, 2), (1, 0, 3)]
    guard = EdgeGuard.from_triangles(placed)
    extra: list = []
    remap: dict[int, int] = {}

    # Reversed copy of an already-placed triangle must be refused, not duplicated.
    assert (
        composite._split_tangent_seam(
            guard, points, extra, [(placed, None)], [(2, 1, 0)], remap
        )
        is None
    )
    assert extra == []
    assert remap == {}


def test_tangent_seam_duplication_refuses_overlap_rep_and_same_shell_pinch() -> None:
    # 1. Edge (0, 1) has use count 2 only because (0, 1, 2) was duplicated twice
    # (overlap-rep): not a manifold 2-face seam, must be refused.
    points = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.5, 1.0, 0.0),
        (0.5, -1.0, 0.0),
        (0.5, 0.0, 1.0),
    ]
    dup_placed = [(0, 1, 2), (0, 1, 2)]
    guard_dup = EdgeGuard.from_triangles(dup_placed)
    extra_dup: list = []
    remap_dup: dict[int, int] = {}
    assert (
        composite._split_tangent_seam(
            guard_dup, points, extra_dup, [(dup_placed, None)], [(0, 1, 3)], remap_dup
        )
        is None
    )
    assert extra_dup == []
    assert remap_dup == {}

    # 2. Candidate shares non-seam vertex 2 with the existing shell (while also
    # introducing new vertex 3): duplicating only (0, 1) would tear the same
    # shell while leaving a pinch at vertex 2, so it must be refused.
    placed = [(0, 1, 2), (1, 0, 4)]
    guard_same = EdgeGuard.from_triangles(placed)
    extra_same: list = []
    remap_same: dict[int, int] = {}
    assert (
        composite._split_tangent_seam(
            guard_same,
            points,
            extra_same,
            [(placed, None)],
            [(3, 0, 1), (3, 1, 2)],
            remap_same,
        )
        is None
    )
    assert extra_same == []
    assert remap_same == {}
