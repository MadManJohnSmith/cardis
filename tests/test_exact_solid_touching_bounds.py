"""Bounds that a face may have and the exact writer refused or wrote wrong.

Each rule comes from one Dev part that wrote no STEP, or a STEP that OCCT
called invalid (docs/evidence/2026-12-23-dyn-934-face-bounds.md):

* a ball cut by two planes has two holes and no outer bound;
* a pipe swept along a curve has a ring at each end and no outer bound;
* a full circle that touches a straight border goes through its own vertex;
* a cylinder whose far rim is in two halves puts its seam on one of them;
* a corner of planes that are all the same up to noise keeps its vertex.
"""

from __future__ import annotations

import dataclasses
import math
from types import SimpleNamespace

import pytest

from catpart.brep import exact_solid
from catpart.brep.exact_solid import (
    EdgeCurveGeometry,
    EdgeTopology,
    ExactSolidError,
    FaceSurface,
    LoopTopology,
    render_exact_solid_step,
)
from test_exact_solid_torus_sphere import (
    OCC_AVAILABLE,
    FaceGroup,
    _plane_surface,
    _sphere_surface,
    _validate,
)

COLUMNS = 48


def _revolved(profile, rows, sections, surfaces):
    """A closed solid from rings of points and the row ranges of its faces."""
    vertices = [
        profile(row, 2.0 * math.pi * j / COLUMNS) for row in range(rows) for j in range(COLUMNS)
    ]
    groups = []
    for face, (first, last) in enumerate(sections):
        triangles = []
        for row in range(first, last):
            for j in range(COLUMNS):
                k = (j + 1) % COLUMNS
                a, b = row * COLUMNS + j, row * COLUMNS + k
                c, d = (row + 1) * COLUMNS + k, (row + 1) * COLUMNS + j
                triangles += [(a, b, c), (a, c, d)]
        groups.append(FaceGroup(face, 0, tuple(triangles), "record"))
    for ring, flip in ((0, True), (rows - 1, False)):
        fan = []
        for j in range(1, COLUMNS - 1):
            corner = (ring * COLUMNS, ring * COLUMNS + j, ring * COLUMNS + j + 1)
            fan.append(corner[::-1] if flip else corner)
        groups.append(FaceGroup(len(groups), 0, tuple(fan), "record"))
    return vertices, groups, dict(enumerate(surfaces))


def _belt():
    """A ball of radius 10 cut by the planes x = -4 and x = 4."""

    def point(row, angle):
        x = -4.0 + row
        r = math.sqrt(100.0 - x * x)
        return (x, r * math.cos(angle), r * math.sin(angle))

    return _revolved(
        point,
        9,
        [(0, 8)],
        [
            _sphere_surface(),
            _plane_surface(normal=(-1.0, 0.0, 0.0), origin=(-4.0, 0.0, 0.0)),
            _plane_surface(normal=(1.0, 0.0, 0.0), origin=(4.0, 0.0, 0.0)),
        ],
    )


def _pipe():
    """A quarter turn of a pipe, its wall one rational B-spline patch."""
    half = math.sqrt(0.5)
    circle = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1), (1, 0)]
    arc = [(1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    grid = [
        [((20.0 + 5.0 * a) * x, (20.0 + 5.0 * a) * y, 5.0 * b) for x, y in arc]
        for a, b in circle
    ]
    weights = [
        [(half if i % 2 else 1.0) * (half if j == 1 else 1.0) for j in range(3)] for i in range(9)
    ]
    wall = FaceSurface(
        "B_SPLINE_SURFACE_WITH_KNOTS",
        {
            "u_degree": 2,
            "v_degree": 2,
            "control_points": grid,
            "weights": weights,
            "u_multiplicities": [3, 2, 2, 2, 3],
            "v_multiplicities": [3, 3],
            "u_knots": [0.0, 1.0, 2.0, 3.0, 4.0],
            "v_knots": [0.0, 1.0],
        },
        True,
        "decoded",
        0.0,
        0.0,
    )

    def point(row, angle):
        turn = -math.pi / 2 * row / 12
        r = 20.0 + 5.0 * math.cos(angle)
        return (r * math.sin(-turn), r * math.cos(turn), 5.0 * math.sin(angle))

    return _revolved(
        point,
        13,
        [(0, 12)],
        [
            wall,
            _plane_surface(normal=(-1.0, 0.0, 0.0)),
            _plane_surface(normal=(0.0, -1.0, 0.0)),
        ],
    )


@pytest.mark.parametrize("solid", [_belt, _pipe])
def test_a_face_with_two_end_rings_has_no_outer_bound(solid) -> None:
    vertices, groups, surfaces = solid()
    export = render_exact_solid_step(vertices, groups, surfaces, part_name="rings")
    assert export.refusal is None, export.metadata["annotations"]
    counts = export.metadata["entity_counts"]
    assert counts["FACE_BOUND"] == 2
    assert counts["FACE_OUTER_BOUND"] == 2
    if OCC_AVAILABLE:
        result = _validate(export, vertices, groups)
        assert result.ok, result.refusal


def test_two_separate_pieces_of_a_sphere_are_still_refused() -> None:
    """Two loops around the material are two faces, not one with two holes."""
    points = {}
    loops = []
    for number, side in enumerate((1.0, -1.0)):
        ring = []
        for j in range(12):
            angle = 2.0 * math.pi * j / 12 * side
            ring.append(len(points))
            points[len(points)] = (side * 9.0, 4.0 * math.cos(angle), 4.0 * math.sin(angle))
        loops.append(LoopTopology(tuple(ring), ((number, True),), 0.0, False))
    radius = math.hypot(9.0, 4.0)
    with pytest.raises(ExactSolidError, match="same"):
        exact_solid._classify_sphere_loops(loops, points, _sphere_surface(radius=radius), 0)
    inside = _sphere_surface(radius=radius, same_sense=False)
    kept = exact_solid._classify_sphere_loops(loops, points, inside, 0)
    assert [loop.is_outer for loop in kept] == [False, False]


def _touching(radius: float, direction=(1.0, 0.0, 0.0)):
    edges = [
        EdgeTopology(0, (0, 1), 0, 1, (0, 0, 0), (0, 0, 0), (0, 1)),
        EdgeTopology(1, (1,), 1, 1, (0, 0, 0), (0, 0, 0), (0, 2)),
    ]
    topology = SimpleNamespace(edges=edges, positions={0: (-3.0, 5.0, 0.0), 1: (0.0, 5.0, 0.0)})
    line = EdgeCurveGeometry("LINE", (-3.0, 5.0, 0.0), (0.0, 5.0, 0.0), False, direction=direction)
    circle = EdgeCurveGeometry(
        "CIRCLE",
        (0.0, 5.0, 0.0),
        (0.0, 5.0, 0.0),
        True,
        center=(0.0, 0.0, 0.0),
        axis=(0.0, 0.0, 1.0),
        reference=(0.0, 1.0, 0.0),
        semi_axis_1=radius,
        semi_axis_2=radius,
    )
    _line, rim = exact_solid._rims_through_touching_vertices(topology, [line, circle])
    return rim.semi_axis_1


def test_a_circle_that_touches_a_border_goes_through_its_vertex() -> None:
    assert _touching(5.0 + 3e-8) == 5.0
    # A border that crosses the circle, or a radius that is off by more than
    # noise, is another case.
    assert _touching(5.0 + 3e-8, direction=(0.0, 1.0, 0.0)) == 5.0 + 3e-8
    assert _touching(5.0 + 1e-4) == 5.0 + 1e-4


def test_a_seam_goes_to_the_half_ring_vertex_away_from_the_other_rim() -> None:
    surface = FaceSurface(
        "CYLINDRICAL_SURFACE",
        {"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0), "radius": 5.0},
        True,
        "fitted",
        0.0,
        0.0,
    )
    positions = {
        0: (5.0, 0.0, 9.0),
        1: (-5.0, 0.0, 9.0),
        2: (5.0, 0.0, 0.0),
        3: (-4.0, 3.0, 0.0),
        4: (-4.0, -3.0, 0.0),
    }

    def edge(index, start, end):
        return EdgeTopology(index, (start, end), start, end, (0, 0, 0), (0, 0, 0), (0, 1))

    edges = [edge(0, 0, 1), edge(1, 0, 1), edge(2, 2, 3), edge(3, 3, 4), edge(4, 2, 4)]
    ring = LoopTopology((0, 1), ((0, True), (1, False)), 0.0, False)
    notched = LoopTopology((2, 3, 4), ((2, True), (3, True), (4, False)), 0.0, False)
    topology = SimpleNamespace(edges=edges, positions=positions)
    face = SimpleNamespace(surface=surface, loops=(notched, ring))
    assert exact_solid._seam_reference(face, topology) == pytest.approx((-1.0, 0.0, 0.0))
    # Two rims in halves read well with the default axis.
    face = SimpleNamespace(surface=surface, loops=(ring, ring))
    assert exact_solid._seam_reference(face, topology) is None


def test_a_corner_of_one_flat_side_in_pieces_keeps_its_vertex() -> None:
    """Four pieces of a top whose normals differ by noise meet in its middle."""
    vertices = [(float(x), float(y), float(z)) for z in (0, 1) for y in range(3) for x in range(3)]

    def cells(corner, right, up):
        """The two by two cells of one side."""
        return [
            (a, a + right, a + right + up, a + up)
            for a in (corner, corner + right, corner + up, corner + right + up)
        ]

    top = cells(9, 1, 3)
    sides = [
        (
            dataclasses.replace(
                _plane_surface(normal=(2e-6 * piece, 0.0, 1.0), origin=(1.0, 1.0, 1.0)),
                max_mm=1e-5,
            ),
            [cell],
        )
        for piece, cell in enumerate(top)
    ]
    sides += [
        (_plane_surface(normal=(0.0, 0.0, -1.0)), [c[::-1] for c in cells(0, 1, 3)]),
        (_plane_surface(normal=(0.0, -1.0, 0.0)), [(0, 1, 10, 9), (1, 2, 11, 10)]),
        (
            _plane_surface(normal=(0.0, 1.0, 0.0), origin=(0.0, 2.0, 0.0)),
            [(7, 6, 15, 16), (8, 7, 16, 17)],
        ),
        (_plane_surface(normal=(-1.0, 0.0, 0.0)), [(3, 0, 9, 12), (6, 3, 12, 15)]),
        (
            _plane_surface(normal=(1.0, 0.0, 0.0), origin=(2.0, 0.0, 0.0)),
            [(2, 5, 14, 11), (5, 8, 17, 14)],
        ),
    ]
    groups = [
        FaceGroup(
            face, 0, tuple(t for a, b, c, d in quads for t in ((a, b, c), (a, c, d))), "record"
        )
        for face, (_surface, quads) in enumerate(sides)
    ]
    surfaces = {face: surface for face, (surface, _quads) in enumerate(sides)}
    export = render_exact_solid_step(vertices, groups, surfaces, part_name="pieces")
    assert export.refusal is None, export.metadata["annotations"]
    assert export.metadata["entity_counts"]["ADVANCED_FACE"] == 9
