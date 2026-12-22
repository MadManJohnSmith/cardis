"""N-250 0xf1-family laws (issue #820).

Each test pins one measured law with the values the Dev census gave:

- edge-use tails ``0x29``/``0x2a`` are accepted;
- a repeated parameter reference is one entry only when its values are equal;
- a 0x97 arc on a plane evaluates at its arc length;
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


def _plane90_payload(selector: int) -> bytes:
    return (
        b"\x80"
        + struct.pack("<3d", 1.0, 2.0, 3.0)
        + bytes((selector,))
        + struct.pack(
            "<8d", 1.0, 1.0, 1.0, 1.0, -1e7, 1e7, -1e7, 1e7
        )
    )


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


def test_repeated_parameter_reference_needs_equal_values() -> None:
    def payload(first: float, second: float) -> bytes:
        return (
            _refs((7, 7))
            + b"\x82"
            + struct.pack("<dI", first, 1)
            + struct.pack("<dI", second, 1)
        )

    assert e5_planar._parameter_map(payload(1.5, 1.5)) == {7: 1.5}
    assert e5_planar._parameter_map(payload(1.5, 2.5)) is None


def test_arc97_on_a_plane_is_evaluated_at_its_arc_length() -> None:
    plane_id = 3
    plane = (e5_planar.PLANE, _plane90_payload(46))
    radius = 2.0
    arc = (
        _refs((plane_id,))
        + struct.pack("<7d", 0.0, 0.0, 0.0, radius, 0.0, math.pi, 1.0)
    )
    decoded = e5_planar._arc97_plane_points(
        arc, plane_id, plane, math.pi / 4.0 * radius, math.pi / 2.0 * radius
    )
    assert decoded is not None
    points, uv = decoded
    assert uv == ()
    expected = (
        (1.0 + radius * math.cos(math.pi / 4.0), 2.0 + radius * math.sin(math.pi / 4.0), 3.0),
        (1.0, 2.0 + radius, 3.0),
    )
    for point, target in zip(points, expected, strict=True):
        assert max(abs(a - b) for a, b in zip(point, target, strict=True)) <= 1e-12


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
