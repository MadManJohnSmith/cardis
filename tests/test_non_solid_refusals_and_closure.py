"""Unit tests for non-solid refusal splitting, loop admission, selective closure, and open-mesh stored solids."""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace

import pytest

from catpart.brep import exact_solid
from catpart.brep.boundary_weld import SNAP_MAX_TOL_MM
from catpart.brep.exact_types import FaceGroup
from catpart.brep.framed_solid import framed_solid_step
from catpart.brep.shell_closure import (
    _MIN_CAP_VOLUME_RATIO,
    classify_no_closed_shell,
    close_shells,
)
from catpart.brep.stored_solid import stored_solid_step
from catpart.geometry import composite, export as geom_export
from catpart.geometry.mesh import EdgeGuard
from tests.test_exact_step_emitter import _box, _part_file, _patch_geometry, ese, esv
from tests.test_framed_solid import solid_cube
from tests.test_stored_solid import HalfBar, mesh as bar_mesh


# ---------------------------------------------------------------------------
# Requirement 1 & 6: Refusal classification (no-surface, flat-sheet, no-closed-shell)
# ---------------------------------------------------------------------------


def test_classify_no_surface_flat_sheet_and_open_shell() -> None:
    assert classify_no_closed_shell([], ()) == "no-surface"

    flat_verts = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]
    flat_group = (
        FaceGroup(
            face_id=0,
            component_id=0,
            triangles=((0, 1, 2), (0, 2, 3)),
            provenance="record",
        ),
    )
    assert classify_no_closed_shell(flat_verts, flat_group) == "flat-sheet"

    # Two disjoint flat sheets on different planes are still flat-sheet.
    two_sheets_verts = [
        *flat_verts,
        (0.0, 0.0, 5.0),
        (10.0, 0.0, 5.0),
        (10.0, 10.0, 5.0),
        (0.0, 10.0, 5.0),
    ]
    two_sheets_groups = (
        flat_group[0],
        FaceGroup(
            face_id=1,
            component_id=0,
            triangles=((4, 5, 6), (4, 6, 7)),
            provenance="record",
        ),
    )
    assert classify_no_closed_shell(two_sheets_verts, two_sheets_groups) == "flat-sheet"

    # Non-planar open 5-face box is actionable no-closed-shell.
    box_verts, _box_tris, box_groups = _box()
    assert classify_no_closed_shell(box_verts, box_groups[:-1]) == "no-closed-shell"


def test_render_exact_solid_step_classifies_no_surface_and_flat_sheet() -> None:
    empty = exact_solid.render_exact_solid_step([], (), {})
    assert empty.refusal == "no-surface"
    assert empty.step_text == ""

    flat_verts = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]
    flat_group = (
        FaceGroup(
            face_id=0,
            component_id=0,
            triangles=((0, 1, 2), (0, 2, 3)),
            provenance="record",
        ),
    )
    sheet = exact_solid.render_exact_solid_step(flat_verts, flat_group, {})
    assert sheet.refusal == "flat-sheet"
    assert sheet.step_text == ""


def test_emitter_refuses_no_surface_without_stored_solid_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    _patch_geometry(monkeypatch, [], [], ())
    called = False

    def should_not_run(*_args, **_kwargs):
        nonlocal called
        called = True
        return ese._refusal("unexpected")

    monkeypatch.setattr(ese, "framed_solid_step", should_not_run)
    export, vertices, triangles = ese.emit_exact_step(_part_file(tmp_path))
    assert export.refusal == "no-surface"
    assert export.step_text == ""
    assert vertices == [] and triangles == []
    assert not called


def test_planar_sheet_volume_gate_constant_unchanged() -> None:
    assert _MIN_CAP_VOLUME_RATIO == 1e-6


# ---------------------------------------------------------------------------
# Requirement 2: Curve-entry loop admission
# ---------------------------------------------------------------------------


def test_admit_closing_loop_drops_relisted_duplicate_and_closes_open_edge() -> None:
    # Base mesh: two triangles sharing edge (0, 2); edge (0, 1) and (2, 3) are open (1 use).
    placed = [(0, 1, 2), (0, 2, 3)]
    guard = EdgeGuard.from_triangles(placed)
    # Candidate re-lists (0, 1, 2) (causing over-use on (0, 2)) and adds (1, 4, 2)
    # which closes the open edge (1, 2) without creating any non-manifold edge.
    candidate = [(0, 1, 2), (1, 4, 2)]
    assert not guard.admit(candidate)

    rest = composite._admit_closing_loop(guard, [(placed, None)], candidate)
    assert rest == [(1, 4, 2)]
    assert all(count <= 2 for count in guard.uses.values())
    assert guard.uses[(1, 2)] == 2


def test_admit_closing_loop_rejects_non_closing_or_two_sided_flat_face() -> None:
    # Two-sided flat face: candidate is exact reversed copy of placed triangle.
    placed = [(0, 1, 2)]
    guard = EdgeGuard.from_triangles(placed)
    reversed_copy = [(2, 1, 0)]
    # Empty remainder after removing fold -> must be refused (two-sided flat face kept intact).
    assert (
        composite._admit_closing_loop(guard, [(placed, None)], reversed_copy, allow_folds=True)
        is None
    )
    assert placed == [(0, 1, 2)]

    # Non-closing duplicate: remainder (5, 6, 7) touches no open edge of placed.
    placed2 = [(0, 1, 2), (0, 2, 3)]
    guard2 = EdgeGuard.from_triangles(placed2)
    disconnected = [(0, 1, 2), (5, 6, 7)]
    assert composite._admit_closing_loop(guard2, [(placed2, None)], disconnected) is None


def test_admit_closing_loop_allows_planar_shared_fold_when_closing_open_edge() -> None:
    # Placed mesh has sliver (0, 1, 2) and adjacent face (0, 2, 3) -> edge (0, 2) has 2 uses.
    placed = [(0, 1, 2), (0, 2, 3)]
    guard = EdgeGuard.from_triangles(placed)
    # Planar candidate has turned sliver (2, 1, 0) plus real triangle (1, 4, 2)
    # closing open edge (1, 2).
    candidate = [(2, 1, 0), (1, 4, 2)]
    rest = composite._admit_closing_loop(
        guard, [(placed, None)], candidate, allow_folds=True
    )
    assert rest == [(1, 4, 2)]
    assert placed == [(0, 2, 3)]
    assert all(count <= 2 for count in guard.uses.values())


# ---------------------------------------------------------------------------
# Requirement 3: Fallback mesh trimming & face-group extraction
# ---------------------------------------------------------------------------


def test_bagrep_preferred_gates() -> None:
    _box_verts, box_tris, _box_groups = _box()
    closed_scan = SimpleNamespace(
        triangles=tuple(box_tris),
        guard_refused=0,
        declared_faces=6,
        sub_records_gated=6,
    )
    assert geom_export._bagrep_preferred(closed_scan, surface_boundary_edges=12)

    open_complete = SimpleNamespace(
        triangles=((0, 1, 2), (0, 2, 3)),
        guard_refused=0,
        declared_faces=1,
        sub_records_gated=1,
    )
    assert geom_export._bagrep_preferred(open_complete, surface_boundary_edges=10)
    assert not geom_export._bagrep_preferred(open_complete, surface_boundary_edges=4)

    open_incomplete = SimpleNamespace(
        triangles=((0, 1, 2), (0, 2, 3)),
        guard_refused=1,
        declared_faces=2,
        sub_records_gated=1,
    )
    assert not geom_export._bagrep_preferred(open_incomplete, surface_boundary_edges=100)


def test_surface_fallback_face_groups_split_by_patch_id() -> None:
    triangles = [(0, 1, 2), (3, 4, 5)]
    track = geom_export._FaceTrack(tri_face_ids=[0, 1], face_meta={})
    groups = geom_export._build_face_groups(triangles, track)
    assert len(groups) == 2
    assert [g.face_id for g in groups] == [0, 1]
    assert all(g.provenance == "segmented" for g in groups)


# ---------------------------------------------------------------------------
# Requirement 4: Bounded snap & selective component capping
# ---------------------------------------------------------------------------


def _open_box_plus_flat_sheet():
    """An open 5-face box alongside a disjoint flat sheet (blocks Gate 1 all-closed)."""
    verts, tris, groups = _box()
    open_groups = list(groups[:-1])  # drop +x face
    base = len(verts)
    sheet_verts = [
        (30.0, 0.0, 0.0),
        (40.0, 0.0, 0.0),
        (40.0, 10.0, 0.0),
        (30.0, 10.0, 0.0),
    ]
    sheet_tris = ((base, base + 1, base + 2), (base, base + 2, base + 3))
    all_verts = verts + sheet_verts
    all_groups = [
        *open_groups,
        FaceGroup(face_id=10, component_id=1, triangles=sheet_tris, provenance="record"),
    ]
    all_tris = [t for g in all_groups for t in g.triangles]
    return all_verts, all_tris, all_groups


def _cracked_box(gap_mm: float = 5e-4):
    """A box whose +x face is detached by ``gap_mm`` (outside weld tol 1e-4, inside snap 1e-3)."""
    verts, _tris, groups = _box()
    detached_verts = list(verts)
    lid = groups[-1]
    remap: dict[int, int] = {}
    for tri in lid.triangles:
        for idx in tri:
            if idx not in remap:
                x, y, z = verts[idx]
                remap[idx] = len(detached_verts)
                detached_verts.append((x + gap_mm, y, z))
    new_lid = dataclasses.replace(
        lid,
        triangles=tuple(
            (remap[a], remap[b], remap[c]) for a, b, c in lid.triangles
        ),
    )
    new_groups = [*groups[:-1], new_lid]
    new_tris = [t for g in new_groups for t in g.triangles]
    return detached_verts, new_tris, new_groups


def test_selective_capping_closes_open_box_beside_flat_sheet() -> None:
    verts, _tris, groups = _open_box_plus_flat_sheet()
    # Default Gate 1 refuses because the auxiliary flat sheet cannot close.
    strict = close_shells(verts, groups, allow_planar_caps=True, selective_caps=False)
    assert len(strict.planar_caps) == 0
    assert strict.closed_components_after == 0

    # Selective capping closes the open box while leaving the flat sheet uncapped.
    selective = close_shells(verts, groups, allow_planar_caps=True, selective_caps=True)
    assert len(selective.planar_caps) == 1
    assert selective.closed_components_after == 1
    assert "planar-cap" in selective.steps


def test_bounded_snap_respects_max_tol_and_closes_small_gap() -> None:
    verts, _tris, groups = _cracked_box(gap_mm=5e-4)
    # Standard weld (1e-4 mm) cannot close a 5e-4 mm gap.
    no_snap = close_shells(verts, groups, snap_tol_mm=0.0)
    assert no_snap.closed_components_after == 0

    # Bounded snap <= 1e-3 mm closes it cleanly.
    snapped = close_shells(verts, groups, snap_tol_mm=SNAP_MAX_TOL_MM)
    assert snapped.closed_components_after == 1
    assert snapped.snapped_vertices > 0
    assert "snap" in snapped.steps

    # Tolerance above SNAP_MAX_TOL_MM (1e-3 mm) is rejected fail-closed.
    over_budget = close_shells(verts, groups, snap_tol_mm=2e-3)
    assert over_budget.closed_components_after == 0
    assert over_budget.snapped_vertices == 0


def test_emitter_rescues_open_box_plus_flat_sheet_and_cracked_box(
    tmp_path: Path, monkeypatch
) -> None:
    for builder in (_open_box_plus_flat_sheet, lambda: _cracked_box(5e-4)):
        verts, tris, groups = builder()
        _patch_geometry(monkeypatch, verts, tris, groups)
        export, _out_v, _out_t = ese.emit_exact_step(_part_file(tmp_path))
        assert export.refusal is None, export.metadata
        assert export.step_text
        assert export.shell_count == 1
        assert export.metadata.get("rescue_selective_closure") is True
        assert esv.analyze_rule1(export.step_text).ok


# ---------------------------------------------------------------------------
# Requirement 5: Stored-solid and framed-solid open-mesh fallback
# ---------------------------------------------------------------------------


def test_stored_solid_step_recovers_from_open_mesh_with_missing_corner() -> None:
    bar = HalfBar()
    verts, groups = bar_mesh()
    # Remove the top-face triangles AND drop a corner vertex only used by top/side
    # so the tessellation is open and missing a B-rep corner.
    open_groups = groups[:-1]
    used_indices = sorted({i for g in open_groups for t in g.triangles for i in t})
    # Drop one corner vertex from the open mesh to simulate missing-corner tessellation.
    drop = used_indices[-1]
    filtered_groups = [
        dataclasses.replace(
            g,
            triangles=tuple(t for t in g.triangles if drop not in t),
        )
        for g in open_groups
    ]
    filtered_groups = [g for g in filtered_groups if g.triangles]
    kept_indices = sorted({i for g in filtered_groups for t in g.triangles for i in t})
    index_map = {old: new for new, old in enumerate(kept_indices)}
    open_verts = [verts[i] for i in kept_indices]
    remapped_groups = [
        dataclasses.replace(
            g,
            triangles=tuple(
                (index_map[a], index_map[b], index_map[c]) for a, b, c in g.triangles
            ),
        )
        for g in filtered_groups
    ]

    # Strict mode refuses when a corner is absent from the open mesh.
    strict = stored_solid_step(bar.data(), open_verts, remapped_groups, "bar")
    assert strict.refusal == "stored-solid: mesh-with-no-body"

    # Open-mesh fallback succeeds because every remaining mesh vertex lies on the stored solid.
    rescued = stored_solid_step(
        bar.data(),
        open_verts,
        remapped_groups,
        "bar",
        allow_open_mesh=True,
    )
    assert rescued.refusal is None, rescued.refusal
    assert rescued.step_text
    assert rescued.shell_count == 1
    assert esv.analyze_rule1(rescued.step_text).ok

    # Fail-closed: a stray vertex off the stored solid must still be refused.
    bad_verts = [*open_verts, (50.0, 50.0, 50.0)]
    refused = stored_solid_step(
        bar.data(),
        bad_verts,
        remapped_groups,
        "bar",
        allow_open_mesh=True,
    )
    assert refused.refusal == "stored-solid: mesh-with-no-body"


@pytest.mark.parametrize("by_id", [True, False])
def test_framed_solid_step_recovers_from_open_mesh(by_id: bool) -> None:
    records, verts, groups = solid_cube()
    part_bytes = records.part(by_id)
    # Remove one face and one corner vertex from the tessellated mesh.
    drop = len(verts) - 1
    filtered_groups = [
        dataclasses.replace(
            g, triangles=tuple(t for t in g.triangles if drop not in t)
        )
        for g in groups
    ]
    filtered_groups = [g for g in filtered_groups if g.triangles]
    open_verts = verts[:-1]

    strict = framed_solid_step(part_bytes, open_verts, filtered_groups, "cube")
    assert strict.refusal == "stored-solid: mesh-with-no-body"

    rescued = framed_solid_step(
        part_bytes, open_verts, filtered_groups, "cube", allow_open_mesh=True
    )
    assert rescued.refusal is None, rescued.refusal
    assert rescued.step_text
    assert rescued.shell_count == 1
    assert esv.analyze_rule1(rescued.step_text).ok
