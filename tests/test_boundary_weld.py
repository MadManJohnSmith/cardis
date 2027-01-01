"""Boundary welding: fast path, exact/tolerance seams and fail-closed reverts.

Every fixture is synthetic, so the suite is CI-safe (no corpus, no OCCT).
The closed-cube checks pin the no-op fast path that protects the corpus
parts which are already closed; the open-box checks pin the two merge
stages; the pinch case pins the fail-closed revert.
"""

from __future__ import annotations

import statistics
import time

from catpart.brep.boundary_weld import BoundaryWeldResult, weld_open_boundaries
from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import FaceGroup

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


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
        (0, 2, 1), (0, 3, 2),  # bottom, -z
        (4, 5, 6), (4, 6, 7),  # top, +z
        (0, 1, 5), (0, 5, 4),  # front, -y
        (3, 7, 6), (3, 6, 2),  # back, +y
        (0, 4, 7), (0, 7, 3),  # left, -x
        (1, 2, 6), (1, 6, 5),  # right, +x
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
    """A cube whose top face is a separate, coincident-ish lid.

    The lid vertices are new pool entries at the top-face coordinates
    plus ``offset``; with ``offset == 0`` the seam is bit-exact, a small
    offset needs the tolerance stage, a large one must not weld.
    """
    vertices, triangles = _cube()
    top = [4, 5, 6, 7]
    lid_vertices = [
        (
            vertices[index][0] + offset[0],
            vertices[index][1] + offset[1],
            vertices[index][2] + offset[2],
        )
        for index in top
    ]
    base = list(vertices)
    lid = list(range(len(base), len(base) + 4))
    base.extend(lid_vertices)
    body = [triangle for triangle in triangles if triangle not in ((4, 5, 6), (4, 6, 7))]
    body.extend(((lid[0], lid[1], lid[2]), (lid[0], lid[2], lid[3])))
    return base, _group(body)


def test_closed_cube_is_exact_fast_path_noop() -> None:
    vertices, triangles = _cube()
    groups = (_group(triangles),)
    result = weld_open_boundaries(vertices, groups)
    assert isinstance(result, BoundaryWeldResult)
    assert result.boundary_edges_before == 0
    assert result.boundary_edges_after == 0
    assert result.merged_exact_vertices == 0
    assert result.merged_tol_vertices == 0
    assert result.rescued_components == 0
    assert result.reverted_components == 0
    assert result.face_groups == groups
    assert result.vertices == tuple(vertices)


def test_two_closed_cubes_sharing_coordinates_stay_untouched() -> None:
    first_vertices, first_triangles = _cube()
    second_vertices, second_triangles = _cube((1.0, 1.0, 1.0))  # corner shared
    vertices = first_vertices + second_vertices
    shifted = [(a + 8, b + 8, c + 8) for a, b, c in second_triangles]
    groups = (_group(first_triangles, face_id=0), _group(shifted, face_id=1))
    result = weld_open_boundaries(vertices, groups)
    assert result.boundary_edges_before == 0
    assert result.merged_exact_vertices == 0
    assert result.merged_tol_vertices == 0
    assert result.face_groups == groups


def test_exact_duplicate_seam_closes_the_box() -> None:
    vertices, group = _open_box_with_lid((0.0, 0.0, 0.0))
    result = weld_open_boundaries(vertices, (group,))
    assert result.boundary_edges_before == 8
    assert result.boundary_edges_after == 0
    assert result.merged_exact_vertices == 4
    assert result.merged_tol_vertices == 0
    assert result.rescued_components >= 1
    assert result.reverted_components == 0
    assert _closed_count(vertices, result.face_groups) >= 1


def test_tolerance_seam_closes_at_1e_4() -> None:
    vertices, group = _open_box_with_lid((5e-5, 0.0, 0.0))
    result = weld_open_boundaries(vertices, (group,), tol_mm=1e-4)
    assert result.merged_exact_vertices == 0
    assert result.merged_tol_vertices == 4
    assert result.boundary_edges_after == 0
    assert result.rescued_components >= 1
    assert _closed_count(vertices, result.face_groups) >= 1


def test_gap_beyond_tolerance_is_not_welded() -> None:
    vertices, group = _open_box_with_lid((5e-4, 0.0, 0.0))
    result = weld_open_boundaries(vertices, (group,), tol_mm=1e-4)
    assert result.merged_exact_vertices == 0
    assert result.merged_tol_vertices == 0
    assert result.boundary_edges_after == result.boundary_edges_before
    assert result.rescued_components == 0
    assert result.face_groups == (group,)


def test_pinching_merge_is_reverted_whole() -> None:
    # Edge (0, 1) already has two uses; the flap's edge (4, 5) would land
    # on it after the exact merge 4->0, 5->1, giving a third use.
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 1.0),
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.5, 0.5, 0.5),
    ]
    group = _group([(0, 1, 2), (1, 0, 3), (4, 5, 6)])
    result = weld_open_boundaries(vertices, (group,))
    assert result.merged_exact_vertices == 0
    assert result.merged_tol_vertices == 0
    assert result.reverted_components >= 1
    assert result.face_groups == (group,)


def test_weld_is_idempotent() -> None:
    vertices, group = _open_box_with_lid((5e-5, 0.0, 0.0))
    first = weld_open_boundaries(vertices, (group,), tol_mm=1e-4)
    second = weld_open_boundaries(first.vertices, first.face_groups, tol_mm=1e-4)
    assert second.face_groups == first.face_groups
    assert second.boundary_edges_after == first.boundary_edges_after


def _multi_open_boxes(
    count: int, offset: Point = (0.0, 0.0, 0.0)
) -> tuple[list[Point], tuple[FaceGroup, ...]]:
    """``count`` disjoint open boxes spaced along X, each with a separate lid."""
    vertices: list[Point] = []
    groups: list[FaceGroup] = []
    for index in range(count):
        box_vertices, box_group = _open_box_with_lid(offset)
        shift_x = float(index * 3)
        base = len(vertices)
        vertices.extend(
            (x + shift_x, y, z) for x, y, z in box_vertices
        )
        shifted_triangles = [
            (a + base, b + base, c + base) for a, b, c in box_group.triangles
        ]
        groups.append(_group(shifted_triangles, face_id=index))
    return vertices, tuple(groups)


def test_multi_component_open_boxes_weld_all_seams() -> None:
    count = 12
    vertices, groups = _multi_open_boxes(count, (0.0, 0.0, 0.0))
    result = weld_open_boundaries(vertices, groups)
    assert result.boundary_edges_before == 8 * count
    assert result.boundary_edges_after == 0
    assert result.merged_exact_vertices == 4 * count
    assert result.merged_tol_vertices == 0
    assert result.rescued_components == count
    assert result.reverted_components == 0
    assert _closed_count(vertices, result.face_groups) == count


def test_multi_round_rejection_with_pinching_component_preserves_valid_boxes() -> None:
    box_count = 10
    vertices, box_groups = _multi_open_boxes(box_count, (0.0, 0.0, 0.0))
    shift_x = float(box_count * 3)
    base = len(vertices)
    vertices.extend(
        [
            (shift_x + 0.0, 0.0, 0.0),
            (shift_x + 1.0, 0.0, 0.0),
            (shift_x + 0.0, 1.0, 0.0),
            (shift_x + 0.0, 0.0, 1.0),
            (shift_x + 0.0, 0.0, 0.0),
            (shift_x + 1.0, 0.0, 0.0),
            (shift_x + 0.5, 0.5, 0.5),
        ]
    )
    pinch_group = _group(
        [
            (base + 0, base + 1, base + 2),
            (base + 1, base + 0, base + 3),
            (base + 4, base + 5, base + 6),
        ],
        face_id=box_count,
    )
    groups = (*box_groups, pinch_group)
    result = weld_open_boundaries(vertices, groups)
    assert result.merged_exact_vertices == 4 * box_count
    assert result.merged_tol_vertices == 0
    assert result.boundary_edges_before == 8 * box_count + 7
    assert result.boundary_edges_after == 7
    assert result.rescued_components == box_count
    assert result.reverted_components >= 1
    assert result.face_groups[-1] == pinch_group
    assert _closed_count(vertices, result.face_groups) == box_count


def test_shared_pinch_vertex_across_two_components_reverts_both() -> None:
    # Two edge-disjoint triangles share only one coincident vertex at the origin.
    # Merging (0, 3) keeps them as two separate edge-connected components that
    # both contain representative 0, creating a two-fan vertex pinch.
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0),
        (-1.0, 0.0, 0.0),
        (0.0, -1.0, 0.0),
    ]
    groups = (
        _group([(0, 1, 2)], face_id=0),
        _group([(3, 4, 5)], face_id=1),
    )
    result = weld_open_boundaries(vertices, groups)
    assert result.merged_exact_vertices == 0
    assert result.merged_tol_vertices == 0
    assert result.boundary_edges_before == 6
    assert result.boundary_edges_after == 6
    assert result.rescued_components == 0
    assert result.reverted_components == 2
    assert result.face_groups == groups


def test_weld_open_boundaries_scales_near_linearly_across_components() -> None:
    medians: dict[int, float] = {}
    for count in (20, 200):
        vertices, groups = _multi_open_boxes(count, (0.0, 0.0, 0.0))
        elapsed: list[float] = []
        last_result: BoundaryWeldResult | None = None
        for _ in range(3):
            start = time.perf_counter()
            last_result = weld_open_boundaries(vertices, groups)
            elapsed.append(time.perf_counter() - start)
        assert last_result is not None
        assert last_result.boundary_edges_before == 8 * count
        assert last_result.boundary_edges_after == 0
        assert last_result.merged_exact_vertices == 4 * count
        assert last_result.merged_tol_vertices == 0
        assert last_result.rescued_components == count
        assert last_result.reverted_components == 0
        medians[count] = statistics.median(elapsed)

    # A 10x increase in components should stay near-linear (~10x), well below
    # the ~80-100x growth of an O(M * K) scan.
    ratio = medians[200] / max(medians[20], 1e-6)
    assert ratio < 25.0, f"expected near-linear scaling, got {ratio:.2f}x"
