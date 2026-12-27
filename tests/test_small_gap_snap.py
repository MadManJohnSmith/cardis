"""Bounded boundary snap (dyn-62): guards, T-junction repair and reverts.

Every fixture is synthetic, so the suite is CI-safe (no corpus, no OCCT).
The tests pin the module's promises:

* the snap is opt-in and hard-capped at ``SNAP_MAX_TOL_MM`` (5e-4 mm);
* one cluster never displaces a vertex farther than the requested
  tolerance (no-chaining), and vertices of closed components are frozen;
* a merge is kept only when the whole part ends closed, manifold,
  consistently wound and outward - the T-junctions the merge exposes are
  resolved in the same pass;
* anything short of that (an unclosed remainder, a collapsed triangle, a
  pinch or a non-manifold edge) reverts the pass bit-for-bit.
"""

from __future__ import annotations

import math

from catpart.brep.boundary_weld import (
    SNAP_MAX_TOL_MM,
    snap_boundary_clusters,
    weld_open_boundaries,
)
from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import FaceGroup
from catpart.brep.shell_closure import close_shells

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def _cube(origin: Point = (0.0, 0.0, 0.0)) -> tuple[list[Point], list[Triangle]]:
    x0, y0, z0 = origin
    x1, y1, z1 = x0 + 1.0, y0 + 1.0, z0 + 1.0
    vertices: list[Point] = [
        (x0, y0, z0),
        (x1, y0, z0),
        (x1, y1, z0),
        (x0, y1, z0),
        (x0, y0, z1),
        (x1, y0, z1),
        (x1, y1, z1),
        (x0, y1, z1),
    ]
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4),
        (3, 7, 6), (3, 6, 2),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    return vertices, triangles


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _closed_count(vertices: list[Point], groups: tuple[FaceGroup, ...]) -> int:
    return extract_closed_components(vertices, groups).closed_count


def _open_box_with_lid(offset: Point) -> tuple[list[Point], FaceGroup]:
    """A cube whose top face is a separate lid displaced by ``offset``."""
    vertices, triangles = _cube()
    top = [4, 5, 6, 7]
    base = list(vertices)
    lid = list(range(len(base), len(base) + 4))
    base.extend(
        (
            vertices[index][0] + offset[0],
            vertices[index][1] + offset[1],
            vertices[index][2] + offset[2],
        )
        for index in top
    )
    body = [t for t in triangles if t not in ((4, 5, 6), (4, 6, 7))]
    body.extend(((lid[0], lid[1], lid[2]), (lid[0], lid[2], lid[3])))
    return base, _group(body)


def _subdivided_lid_box(gap: float) -> tuple[list[Point], FaceGroup]:
    """Open box whose lid boundary edge (l0, l1) is split at its midpoint.

    Merging the four coincident lid corners leaves ``lm`` in the interior
    of the body edge, so the seam closes only when the snap also resolves
    that T-junction.
    """
    vertices, triangles = _cube()
    body = [t for t in triangles if t not in ((4, 5, 6), (4, 6, 7))]
    pool = list(vertices)
    l0, l1, l2, l3, lm = 8, 9, 10, 11, 12
    pool.extend(
        [
            (0.0 + gap, 0.0, 1.0),
            (1.0 + gap, 0.0, 1.0),
            (1.0 + gap, 1.0, 1.0),
            (0.0 + gap, 1.0, 1.0),
            (0.5 + gap, 0.0, 1.0),
        ]
    )
    body.extend(((l0, lm, l3), (lm, l1, l2), (lm, l2, l3)))
    return pool, _group(body)


def _open_tube_with_duplicated_rim() -> tuple[list[Point], FaceGroup]:
    """A box without top and bottom, whose top rim is duplicated within tol.

    Snapping closes the top rim but the bottom rim stays open, so the pass
    must revert instead of keeping a half-repair.
    """
    vertices, triangles = _cube()
    sides = [t for t in triangles if t not in ((0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7))]
    pool = list(vertices)
    rim = [8, 9, 10, 11]
    pool.extend(
        (
            vertices[index][0] + 5e-4,
            vertices[index][1],
            vertices[index][2],
        )
        for index in (4, 5, 6, 7)
    )
    # A second copy of the top rim as a zero-area-free strip of triangles
    # that only becomes closed after the merge.
    sides.extend(((rim[0], rim[1], 4), (rim[1], 5, 4)))
    return pool, _group(sides)


# ---------------------------------------------------------------------------
# Tolerance guards
# ---------------------------------------------------------------------------


def test_snap_ceiling_is_the_rule3_budget() -> None:
    assert SNAP_MAX_TOL_MM == 5e-4


def test_snap_is_opt_in() -> None:
    vertices, group = _open_box_with_lid((5e-4, 0.0, 0.0))
    default = close_shells(vertices, (group,))
    assert default.steps == ()
    assert default.closed_components_after == default.closed_components_before
    assert default.face_groups == (group,)


def test_snap_closes_a_seam_below_1e_3() -> None:
    vertices, group = _open_box_with_lid((5e-4, 0.0, 0.0))
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert "snap" in result.steps
    assert result.closed_components_after > result.closed_components_before
    assert result.snapped_vertices == 4
    assert _closed_count(list(result.vertices), result.face_groups) >= 1


def test_snap_beyond_the_ceiling_is_disabled() -> None:
    vertices, group = _open_box_with_lid((5e-4, 0.0, 0.0))
    for tol in (6e-4, 1e-3, 1.5e-3, 2e-3, 1e-2, -1e-3, 0.0, float("nan"), float("inf")):
        result = close_shells(vertices, (group,), snap_tol_mm=tol)
        assert result.face_groups == (group,), tol
        assert result.snapped_vertices == 0, tol


def test_gap_beyond_requested_tolerance_is_not_snapped() -> None:
    vertices, group = _open_box_with_lid((1.5e-3, 0.0, 0.0))
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.face_groups == (group,)
    assert result.snapped_vertices == 0


def test_cluster_proposals_are_empty_beyond_the_ceiling() -> None:
    vertices, group = _open_box_with_lid((5e-4, 0.0, 0.0))
    assert snap_boundary_clusters(vertices, (group,), tol_mm=SNAP_MAX_TOL_MM)
    for tol in (0.0, -1.0, 5.01e-4, 1e-3, 1.001e-3, float("nan"), float("inf")):
        assert snap_boundary_clusters(vertices, (group,), tol_mm=tol) == (), tol


# ---------------------------------------------------------------------------
# Displacement and frozen-vertex bounds
# ---------------------------------------------------------------------------


def test_cluster_members_never_exceed_the_requested_tolerance() -> None:
    vertices, group = _open_box_with_lid((4e-4, 0.0, 0.0))
    clusters = snap_boundary_clusters(vertices, (group,), tol_mm=SNAP_MAX_TOL_MM)
    assert clusters
    for cluster in clusters:
        members = sorted(cluster)
        for left in members:
            for right in members:
                assert math.dist(vertices[left], vertices[right]) <= SNAP_MAX_TOL_MM


def test_snap_never_merges_into_a_closed_component() -> None:
    # A closed cube plus an open flap whose vertices sit exactly on cube
    # vertices: the flap's boundary is the only candidate set.
    cube_vertices, cube_triangles = _cube()
    flap_origin = len(cube_vertices)
    vertices = cube_vertices + [cube_vertices[0], cube_vertices[1], (0.5, 0.5, 2.0)]
    groups = (
        _group(cube_triangles, face_id=0),
        _group([(flap_origin, flap_origin + 1, flap_origin + 2)], face_id=1),
    )
    clusters = snap_boundary_clusters(vertices, groups, tol_mm=SNAP_MAX_TOL_MM)
    members = {member for cluster in clusters for member in cluster}
    assert not members & set(range(len(cube_vertices)))
    # The flap alone cannot become a solid, so nothing changes.
    result = close_shells(vertices, groups, snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.face_groups == groups
    assert result.snapped_vertices == 0


def test_closed_component_triangles_stay_bit_identical() -> None:
    cube_vertices, cube_triangles = _cube()
    body, lid = _open_box_with_lid((5e-4, 0.0, 0.0))
    shift = len(cube_vertices)
    vertices = cube_vertices + list(body)
    groups = (
        _group(cube_triangles, face_id=0),
        _group([(a + shift, b + shift, c + shift) for a, b, c in lid.triangles], face_id=1),
    )
    result = close_shells(vertices, groups, snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.closed_components_after == 2
    assert result.face_groups[0] == groups[0]


# ---------------------------------------------------------------------------
# T-junction repair in the same pass
# ---------------------------------------------------------------------------


def test_snap_resolves_the_t_junctions_it_exposes() -> None:
    vertices, group = _subdivided_lid_box(5e-4)
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert "snap" in result.steps
    assert result.snap_t_junction_splits == 1
    assert result.snapped_vertices == 4
    assert result.boundary_edges_after == 0
    assert result.closed_components_after > result.closed_components_before


def test_snap_is_idempotent_after_the_repair() -> None:
    vertices, group = _subdivided_lid_box(5e-4)
    first = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    second = close_shells(first.vertices, first.face_groups, snap_tol_mm=SNAP_MAX_TOL_MM)
    assert second.face_groups == first.face_groups
    assert second.snapped_vertices == 0


# ---------------------------------------------------------------------------
# Fail-closed reverts
# ---------------------------------------------------------------------------


def test_partial_repair_is_reverted() -> None:
    vertices, group = _open_tube_with_duplicated_rim()
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.face_groups == (group,)
    assert result.snapped_vertices == 0
    assert result.steps == ()


def test_collapsing_merge_is_reverted() -> None:
    # The tiny edge (0, 1) is a boundary of the only component; merging it
    # would collapse the triangle, which is never a clean repair.
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (5e-4, 0.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    group = _group([(0, 1, 2)])
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.face_groups == (group,)
    assert result.snapped_vertices == 0


def test_non_manifold_merge_is_reverted() -> None:
    # Merging the flap's (8, 9) onto the box's (0, 1) would give that edge
    # a third use; the pass must refuse it (the offsets are beyond the
    # weld tolerance, so only the snap proposes the merge).
    vertices, triangles = _cube()
    pool = list(vertices) + [(5e-4, 0.0, 0.0), (1.0 + 5e-4, 0.0, 0.0), (0.5, 0.5, 0.5)]
    groups = (_group(triangles + [(8, 9, 10)]),)
    result = close_shells(pool, groups, snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.face_groups == groups
    assert result.snapped_vertices == 0


def test_merge_that_leaves_the_component_open_is_reverted() -> None:
    # Two near-coincident triangles: the snap merges the duplicate edge
    # (5e-4, beyond the weld tolerance) but the result is still an open
    # fan, so the pass must revert instead of keeping a half-repair.
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (5e-4, 0.0, 0.0),
        (1.0 + 5e-4, 0.0, 0.0),
        (0.0, -1.0, 0.0),
    ]
    group = _group([(0, 1, 2), (3, 4, 5)])
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.face_groups == (group,)
    assert result.snapped_vertices == 0


def test_snap_with_excessive_volume_drift_is_reverted() -> None:
    # A lid shifted in Z by 4e-4 on a 1 mm cube changes signed volume by
    # ~1.33e-4 relative (> _SNAP_MAX_REL_VOLUME_DRIFT = 1e-4) and must revert.
    vertices, group = _open_box_with_lid((0.0, 0.0, 4e-4))
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert result.face_groups == (group,)
    assert result.snapped_vertices == 0
    assert "snap" not in result.steps


# ---------------------------------------------------------------------------
# Interaction with the existing weld
# ---------------------------------------------------------------------------


def test_weld_still_runs_first_at_its_own_tolerance() -> None:
    vertices, group = _open_box_with_lid((5e-5, 0.0, 0.0))
    result = close_shells(vertices, (group,), snap_tol_mm=SNAP_MAX_TOL_MM)
    assert "weld" in result.steps
    assert "snap" not in result.steps  # nothing left for the snap
    assert result.snapped_vertices == 0


def test_weld_api_is_unchanged_by_the_snap_helper() -> None:
    vertices, group = _open_box_with_lid((5e-5, 0.0, 0.0))
    result = weld_open_boundaries(vertices, (group,), tol_mm=1e-4)
    assert result.boundary_edges_after == 0
