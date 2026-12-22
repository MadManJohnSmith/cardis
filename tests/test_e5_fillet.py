"""N-250 0xf1-family laws (issue #820).

Each test pins one measured law with the values the Dev census gave:

- edge-use tails ``0x29``/``0x2a`` are accepted;
- a repeated parameter reference is one entry only when its values are equal;
- a straight edge may key a different form at each end;
- a fillet strip never puts a triangle across the bore;
- a kind-2 0xf1 record is the ref0 0xcc torus;
- a bridged multi-hole polygon whose naive bridge crosses an unmerged hole
  still triangulates (Bague-Vissage-Propu plane faces 0x7e12/0x88b2).

The multi-hole case fails on the pre-fix tree (checked at 6f6d60b0).
"""

from __future__ import annotations

import math
import struct

from catpart.geometry import e5_planar


def _ref(value: int) -> bytes:
    if value < 0x80:
        return bytes((0x80 + value,))
    return b"\x18" + struct.pack("<H", value)


def _refs(values: tuple[int, ...]) -> bytes:
    return bytes((0x80 + len(values),)) + b"".join(_ref(value) for value in values)


def _torus_payload() -> bytes:
    words = (
        0.0, 0.0, 0.0,
        1.0, 0.0, 0.0,
        0.0, 1.0, 0.0,
        0.0, 0.0, 1.0,
        5.0, 2.0,
        0.0, math.pi, -math.pi / 2, math.pi / 2,
        0.0, math.pi, -math.pi / 2, math.pi / 2,
        5.0, 2.0, 0.0,
    )  # fmt: skip
    return b"\x80" + struct.pack("<25d", *words)


def test_edge_use_tails_29_and_2a_are_measured() -> None:
    assert b"\x29" in e5_planar._EDGE_USE_TAILS
    assert b"\x2a" in e5_planar._EDGE_USE_TAILS


def _parameters(*entries: tuple[int, float]) -> bytes:
    return (
        _refs(tuple(ref_id for ref_id, _value in entries))
        + bytes((0x80 + len(entries),))
        + b"".join(struct.pack("<dI", value, 1) for _ref_id, value in entries)
    )


def test_repeated_parameter_reference_needs_equal_values() -> None:
    same = _parameters((7, 1.5), (7, 1.5))
    different = _parameters((7, 1.5), (7, 2.5))
    assert e5_planar._parameter_map(same) == {7: 1.5}
    assert e5_planar._parameter_map(different) is None
    assert e5_planar._parameter_entries(same) == {7: (1.5, 1)}
    assert e5_planar._parameter_entries(different) is None


def _split_keyed_edge(du: float, dv: float) -> e5_planar._Edge | None:
    """The edge between z = 11 and z = 14 of two coaxial cylinders.

    The origins are 10 mm apart; the start record keys the first form and
    the end record the second. Both also key the curve, with values that no
    two-value agreement rule accepts.
    """

    def cylinder(z: float) -> bytes:
        frame = (0.0, 0.0, z, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
        limits = (2.0, 0.0, 4.0 * math.pi, -50.0, 50.0, 1.0, 1.0)
        return b"\x80" + struct.pack("<16d", *frame, *limits)

    def form(surface_id: int) -> bytes:
        return _refs((surface_id,)) + struct.pack("<6d", 0.0, 0.0, du, dv, 0.0, 20.0)

    records = {
        1: (e5_planar.CYLINDER, cylinder(0.0)),
        2: (e5_planar.CYLINDER, cylinder(10.0)),
        3: (e5_planar.PCURVE, form(1)),
        4: (e5_planar.PCURVE, form(2)),
        5: (e5_planar.CURVE, _refs((3, 4))),
        8: (e5_planar.PARAMETER, _parameters((5, 1.0), (3, 11.0))),
        9: (e5_planar.PARAMETER, _parameters((5, 14.5), (4, 4.0))),
        10: (e5_planar.EDGE_USE, _refs((5, 6, 7, 8, 9)) + b"\x21"),
    }
    return e5_planar._decode_edge(3, 10, records)


def test_straight_edge_keyed_by_a_different_form_at_each_end() -> None:
    edge = _split_keyed_edge(0.0, 1.0)
    assert edge is not None
    assert edge.p0 == (2.0, 0.0, 11.0)
    assert edge.p1 == (2.0, 0.0, 14.0)
    assert edge.mid_points == ()
    # A rim is curved: two points are not the edge.
    assert _split_keyed_edge(1.0, 0.0) is None


def test_fillet_strip_does_not_cross_the_bore() -> None:
    """Every triangle of a half-turn strip stays in one 15 degree sector."""
    basis = e5_planar._torus_basis(_torus_payload())
    assert basis is not None
    segments = 12

    def at(index: int, v: float) -> e5_planar.Vec3:
        point = e5_planar._torus_point(basis, basis[4] * math.pi * index / segments, v)
        assert point is not None
        return point

    def ring(edge_id: int, v0: int, v1: int, v: float) -> e5_planar._Edge:
        points = [at(index, v) for index in range(segments + 1)]
        return e5_planar._Edge(
            v0, v1, points[0], points[-1], tuple(points[1:-1]), edge_id
        )

    loop = e5_planar._Face(
        face_id=1,
        edges=(
            ring(11, 1, 2, 0.0),
            e5_planar._Edge(2, 3, at(segments, 0.0), at(segments, math.pi), (), 12),
            ring(13, 4, 3, math.pi),
            e5_planar._Edge(1, 4, at(0, 0.0), at(0, math.pi), (), 14),
        ),
    )
    coordinates = {
        1: at(0, 0.0),
        2: at(segments, 0.0),
        3: at(segments, math.pi),
        4: at(0, math.pi),
    }
    triangles = e5_planar._triangulate_cylinder_face(loop, coordinates)
    assert triangles is not None
    assert len(triangles) == 2 * segments
    points = {
        key: point
        for edge in loop.edges
        for key, point, _uv in e5_planar._edge_entries(edge, coordinates)
    }
    for triangle in triangles:
        angles = [math.atan2(points[key][1], points[key][0]) for key in triangle]
        assert max(angles) - min(angles) <= math.pi / segments + 1e-9


def test_kind2_fillet_resolves_to_its_ref0_torus() -> None:
    torus_id = 11
    records = {
        torus_id: (e5_planar.TORUS, _torus_payload()),
        torus_id + 1: (
            0xF1,
            _refs((torus_id,)) + struct.pack("<H", 2) + b"\x00" * 26,
        ),
    }
    assert e5_planar._fillet_torus(records, torus_id + 1) == records[torus_id]


def test_pcurve_on_a_kind2_fillet_uses_the_torus() -> None:
    torus_id = 11
    fillet_id = 12
    torus_payload = _torus_payload()
    records = {
        torus_id: (e5_planar.TORUS, torus_payload),
        fillet_id: (
            0xF1,
            _refs((torus_id,)) + struct.pack("<H", 2) + b"\x00" * 26,
        ),
    }
    base = e5_planar._torus_basis(torus_payload)
    assert base is not None
    pcurve = (
        _refs((fillet_id,))
        + struct.pack("<6d", 1.0, 0.5, 0.0, 1.0, 0.0, 1.0)
    )
    decoded = e5_planar._pcurve96_points(
        pcurve, fillet_id, records[torus_id], 0.25, 0.75, records
    )
    assert decoded is not None
    points, uv = decoded
    expected = [
        e5_planar._torus_point(base, 1.0, 0.5 + value) for value in (0.25, 0.75)
    ]
    assert len(points) == len(expected)
    for point, target in zip(points, expected, strict=True):
        assert target is not None
        assert math.dist(point, target) <= 1e-12
    assert uv and uv[0] == (1.0, 0.75)


def test_multihole_bridge_avoids_the_unmerged_hole() -> None:
    """The naive nearest bridge crosses the unmerged hole; the fallback does not."""
    outer = (list(range(4)), [(-20.0, -20.0), (20.0, -20.0), (20.0, 20.0), (-20.0, 20.0)], 1600.0)

    def circle(cx: float, cy: float, radius: float, sides: int, base: int):
        points = [
            (
                cx + radius * math.cos(2.0 * math.pi * index / sides),
                cy + radius * math.sin(2.0 * math.pi * index / sides),
            )
            for index in range(sides)
        ]
        return (list(range(base, base + sides)), points, abs(e5_planar._signed_area(points)))

    polygons = [outer, circle(-10.0, 1.0, 3.0, 6, 100), circle(3.0, 10.0, 2.0, 4, 200)]
    triangles = e5_planar._triangulate_loops(polygons)
    assert triangles is not None
    assert len(triangles) == 16
