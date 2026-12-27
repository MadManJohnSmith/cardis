"""dyn-39 round 2 + dyn-74: the measured cap gate and the crack-weld decision.

Every fixture is synthetic and CI-safe (no corpus, no OCCT).  The tests
pin the behaviour the dyn-39/dyn-74 evidence supports:

* a cap is admitted only when the whole part is closed afterwards, the
  loop is planar to float32 precision, the capped volume is not a sheet,
  and the cap does not pass through existing geometry;
* a component with several planar loops is capped at every loop
  (dyn-74); a flat annulus and a component with one non-planar loop are
  still refused;
* the weld tolerance is not scaled blindly: a 0.5 mm seam on a 1 mm part
  is *not* welded, because the measured crack population had no residual
  gap inside the 0.01 mm safety cap (see
  ``docs/evidence/2026-12-07-cap-rule3-and-cracks.md``);
* a hanging vertex within the existing tolerance is still split.
"""

from __future__ import annotations

from catpart.brep.exact_solid import extract_closed_components
from catpart.brep.exact_types import FaceGroup
from catpart.brep.shell_closure import close_shells

Point = tuple[float, float, float]
Triangle = tuple[int, int, int]


def _group(triangles: list[Triangle], face_id: int = 0) -> FaceGroup:
    return FaceGroup(
        face_id=face_id,
        component_id=0,
        triangles=tuple(triangles),
        provenance="record",
    )


def _cube(
    origin: Point = (0.0, 0.0, 0.0), scale: float = 1.0
) -> tuple[list[Point], list[Triangle]]:
    x0, y0, z0 = origin
    d = scale
    vertices: list[Point] = [
        (x0, y0, z0),
        (x0 + d, y0, z0),
        (x0 + d, y0 + d, z0),
        (x0, y0 + d, z0),
        (x0, y0, z0 + d),
        (x0 + d, y0, z0 + d),
        (x0 + d, y0 + d, z0 + d),
        (x0, y0 + d, z0 + d),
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


def _open_top(scale: float = 1.0) -> tuple[list[Point], list[Triangle]]:
    vertices, triangles = _cube(scale=scale)
    return vertices, [t for t in triangles if t not in ((4, 5, 6), (4, 6, 7))]


def _open_tube(scale: float = 1.0) -> tuple[list[Point], list[Triangle]]:
    """A box missing both opposite faces: one component with two loops."""
    vertices, triangles = _cube(scale=scale)
    return (
        vertices,
        [
            t
            for t in triangles
            if t not in ((4, 5, 6), (4, 6, 7), (0, 2, 1), (0, 3, 2))
        ],
    )


def _flat_annulus() -> tuple[list[Point], list[Triangle]]:
    """A flat square washer: outer and inner loops are both planar."""
    outer = [(0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (2.0, 2.0, 0.0), (0.0, 2.0, 0.0)]
    inner = [(0.5, 0.5, 0.0), (1.5, 0.5, 0.0), (1.5, 1.5, 0.0), (0.5, 1.5, 0.0)]
    vertices = outer + inner
    # 8 quads joining outer[i] -> inner[i] and the next corner.
    triangles: list[Triangle] = []
    for index in range(4):
        nxt = (index + 1) % 4
        o0, o1 = index, nxt
        i0, i1 = 4 + index, 4 + nxt
        triangles.append((o0, o1, i1))
        triangles.append((o0, i1, i0))
    return vertices, triangles


def _closed_count(vertices, groups) -> int:
    return extract_closed_components(vertices, groups).closed_count


def test_clean_planar_cap_is_admitted() -> None:
    vertices, triangles = _open_top()
    groups = (_group(triangles),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert len(result.planar_caps) == 1
    assert _closed_count(result.vertices, result.face_groups) == 1


def test_two_loop_tube_caps_every_loop() -> None:
    # A box missing two opposite faces has one component with two planar
    # loops.  The pre-dyn-74 cap arm refused it (``len(loops) != 1``),
    # leaving the whole part open and failing the all-components gate.
    vertices, triangles = _open_tube()
    groups = (_group(triangles),)
    assert _closed_count(vertices, groups) == 0
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert len(result.planar_caps) == 2
    assert _closed_count(result.vertices, result.face_groups) == 1


def test_two_loop_annulus_is_rejected() -> None:
    # A flat washer is not a solid: the two caps enclose zero volume, so
    # the volume gate refuses them and the groups stay untouched.
    vertices, triangles = _flat_annulus()
    groups = (_group(triangles),)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_nonplanar_loop_blocks_all_caps_of_its_component() -> None:
    # Capping only the planar end would leave the component open, and the
    # whole-part gate would reject the cap set anyway; refuse up front.
    vertices, triangles = _open_tube()
    vertices = list(vertices)
    vertices[5] = (vertices[5][0], vertices[5][1], vertices[5][2] + 0.5)
    groups = (_group(triangles),)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_two_loop_tube_still_needs_every_component_closed() -> None:
    vertices, triangles = _open_tube()
    base = len(vertices)
    # Non-planar open second component (bent V-shape, not a flat sheet).
    vertices = list(vertices) + [
        (0.0, 0.0, 5.0),
        (1.0, 0.0, 5.0),
        (1.0, 1.0, 5.0),
        (0.0, 1.0, 6.0),
    ]
    groups = (
        _group(triangles),
        _group([(base, base + 1, base + 2), (base, base + 2, base + 3)], face_id=1),
    )
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_non_planar_cap_is_rejected() -> None:
    # Large part: the old ``1e-5 * diagonal`` tolerance (17 mm here) would
    # have admitted the 10 mm lift; float32-ULP planarity does not.
    scale = 1.0e6
    vertices, triangles = _open_top(scale=scale)
    vertices = list(vertices)
    vertices[6] = (vertices[6][0], vertices[6][1], vertices[6][2] + 10.0)
    groups = (_group(triangles),)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_cap_through_geometry_is_rejected() -> None:
    # Open cone: the boundary is the unit square at z=1, the apex sits
    # 0.00005 mm below the cap plane, inside the polygon.  Planarity and
    # volume are fine, so only the through-geometry gate rejects it.
    vertices: list[Point] = [
        (0.0, 0.0, 1.0),
        (1.0, 0.0, 1.0),
        (1.0, 1.0, 1.0),
        (0.0, 1.0, 1.0),
        (0.5, 0.5, 0.99995),
    ]
    triangles: list[Triangle] = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
    groups = (_group(triangles),)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_cap_is_rejected_when_another_component_stays_open() -> None:
    vertices, triangles = _open_top()
    base = len(vertices)
    # Non-planar open second component (bent V-shape, not a flat sheet).
    vertices = list(vertices) + [
        (0.0, 0.0, 5.0),
        (1.0, 0.0, 5.0),
        (1.0, 1.0, 5.0),
        (0.0, 1.0, 6.0),
    ]
    groups = (
        _group(triangles),
        _group([(base, base + 1, base + 2), (base, base + 2, base + 3)], face_id=1),
    )
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_cap_is_admitted_when_every_other_component_is_closed() -> None:
    vertices, triangles = _open_top()
    other_vertices, other_triangles = _cube(origin=(10.0, 0.0, 0.0))
    base = len(vertices)
    vertices = list(vertices) + list(other_vertices)
    groups = (
        _group(triangles),
        _group([(a + base, b + base, c + base) for a, b, c in other_triangles], face_id=1),
    )
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert len(result.planar_caps) == 1
    assert _closed_count(result.vertices, result.face_groups) == 2


def test_thin_sheet_cap_is_rejected() -> None:
    vertices: list[Point] = [
        (0.0, 0.0, 0.0),
        (2.0, 0.0, 0.0),
        (2.0, 1.0, 0.0),
        (0.0, 1.0, 0.0),
    ]
    triangles: list[Triangle] = [(0, 1, 2), (0, 2, 3)]
    groups = (_group(triangles),)
    result = close_shells(vertices, groups, allow_planar_caps=True)
    assert result.planar_caps == ()
    assert result.face_groups == groups


def test_two_loop_cap_gate_is_off_by_default() -> None:
    # The production emitter keeps ``allow_planar_caps=False``; the
    # multi-loop change must not alter that path.
    vertices, triangles = _open_tube()
    result = close_shells(vertices, (_group(triangles),))
    assert result.planar_caps == ()
    assert "planar-cap" not in result.steps


def test_cap_gate_is_off_by_default() -> None:
    vertices, triangles = _open_top()
    result = close_shells(vertices, (_group(triangles),))
    assert result.planar_caps == ()


def test_scale_aware_weld_is_not_adopted() -> None:
    # A detached lid 0.5 mm above the rim is not welded: the measured crack
    # population had no residual gap inside the 0.01 mm safety cap, so no
    # scale-aware tolerance was adopted (honest negative).
    vertices, triangles = _cube()
    body = [t for t in triangles if t not in ((4, 5, 6), (4, 6, 7))]
    lid = [4, 5, 6, 7]
    base = list(vertices)
    base.extend(
        (vertices[index][0], vertices[index][1], vertices[index][2] + 0.5)
        for index in lid
    )
    new_lid = list(range(len(vertices), len(vertices) + 4))
    cracked = body + [
        (new_lid[0], new_lid[1], new_lid[2]),
        (new_lid[0], new_lid[2], new_lid[3]),
    ]
    result = close_shells(base, (_group(cracked),))
    assert result.boundary_edges_after == result.boundary_edges_before
    assert _closed_count(result.vertices, result.face_groups) == 0


def test_hanging_vertex_within_tolerance_is_split() -> None:
    # Same T-junction as test_shell_closure.py, but the hanging vertex is
    # 0.00005 mm off the edge: still inside the 1e-4 mm tolerance.
    vertices, _triangles = _cube()
    vertices = list(vertices) + [(0.5, 0.0, 0.00005)]
    t = 8
    triangles: list[Triangle] = [
        (0, 2, 1), (0, 3, 2),
        (4, 5, 6), (4, 6, 7),
        (0, t, 5), (0, 5, 4),
        (t, 1, 5),
        (3, 7, 6), (3, 6, 2),
        (0, 4, 7), (0, 7, 3),
        (1, 2, 6), (1, 6, 5),
    ]
    result = close_shells(vertices, (_group(triangles),))
    assert result.t_junction_splits >= 1
    assert _closed_count(result.vertices, result.face_groups) == 1
