"""Conic rims and the (u, v) triangulation of notched faces (#806)."""

import math
import struct

from catpart.geometry import e5_planar


def test_the_refinement_keeps_the_outline_and_bounds_the_inner_edges() -> None:
    # A square of three radians with many points on one side.
    outline = [(0.1 * i, 0.0) for i in range(30)]
    outline += [(3.0, 0.25 * i) for i in range(12)]
    outline += [(3.0 - 0.25 * i, 3.0) for i in range(12)]
    outline += [(0.0, 3.0 - 0.25 * i) for i in range(12)]
    points = list(outline)
    # A scan can stall on a straight side, so try other starts, as the face does.
    for start in range(len(points)):
        ids = [(start + i) % len(points) for i in range(len(points))]
        clipped = e5_planar._ear_clip([points[i] for i in ids], ids)
        if clipped is not None:
            break
    limit = math.pi / 6.0

    triangles = e5_planar._refine_in_angles(clipped, points, limit)

    edges = [(t[i], t[(i + 1) % 3]) for t in triangles for i in range(3)]
    outer = [edge for edge in edges if (edge[1], edge[0]) not in edges]
    assert sorted(outer) == sorted(
        (i, (i + 1) % len(outline)) for i in range(len(outline))
    )
    for a, b in edges:
        if (b, a) in edges:
            assert max(abs(points[a][i] - points[b][i]) for i in (0, 1)) <= limit + 1e-9
    area = sum(e5_planar._orientation(*(points[i] for i in t)) for t in triangles)
    assert math.isclose(area, 2 * 9.0)


def _cone() -> bytes:
    origin, u, v, w = (0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)
    tail = (math.pi / 4, 5.0, 0.0, 6.0, -10.0, 10.0, 10.0, 1.0, 0.0, 0.0, 6.0)
    return b"\x80" + struct.pack("<23d", *origin, *u, *v, *w, *tail)


def test_a_rim_of_a_cone_is_a_ratio_of_cosines() -> None:
    wave = 0.1
    num = (1.0, 0.0, wave, 3.0)
    den = (0.25, 0.0, wave, 1.0)
    payload = (
        b"\x81\x85"
        + struct.pack("<4d", 0.0, 10.0, 0.0, 10.0)
        + b"\x01\x00\x01\x00"
        + bytes(16)
        + b"\xf0\x3f"
        + b"\x03\x00\x02\x00"
        + struct.pack("<4d", *num)
        + b"\x02\x00"
        + struct.pack("<4d", *den)
    )
    surface = (e5_planar.CONE, _cone())

    points, uvs = e5_planar._cosine_9b_points(payload, 5, surface, 0.0, 10.0)

    for (u, v), point in zip(uvs, points, strict=True):
        assert math.isclose(
            v, (math.cos(wave * u) + 3.0) / (0.25 * math.cos(wave * u) + 1.0)
        )
        basis = e5_planar._cone_basis(surface[1])
        assert math.dist(point, e5_planar._cone_point(basis, u, v)) < 1e-12
    assert e5_planar._cosine_9b_points(payload, 5, surface, 0.0, 11.0) is None


def test_a_curved_polygon_over_the_vertex_limit_is_refused() -> None:
    surface = (e5_planar.CONE, _cone())
    basis = e5_planar._cone_basis(surface[1])
    corners = [(0.0, 0.0), (5.0, 0.0), (5.0, 2.0), (0.0, 2.0)]

    def face(inner: int):
        """A rectangle in (u, v) with ``inner`` points on each side."""
        coordinates = {}
        edges = []
        for side, a in enumerate(corners):
            b = corners[(side + 1) % 4]
            coordinates[side] = e5_planar._cone_point(basis, *a)
            mids = tuple(
                e5_planar._cone_point(
                    basis,
                    *(a[i] + step / (inner + 1) * (b[i] - a[i]) for i in (0, 1)),
                )
                for step in range(1, inner + 1)
            )
            edges.append(
                e5_planar._Edge(
                    side,
                    (side + 1) % 4,
                    coordinates[side],
                    e5_planar._cone_point(basis, *b),
                    mids,
                    side,
                )
            )
        loop = e5_planar._Face(1, tuple(edges))
        return e5_planar._triangulate_curved_polygon(1, surface, loop, coordinates)

    assert face(10) is not None
    assert face(e5_planar.MAX_FACE_VERTICES // 4) is None


def test_a_strip_that_turns_one_rim_of_a_cone_is_found() -> None:
    surface = (e5_planar.CONE, _cone())
    basis = e5_planar._cone_basis(surface[1])

    def face(low: int, high: int):
        """Half a turn between two rims of ``low`` and ``high`` steps."""
        rims = [
            [e5_planar._cone_point(basis, 30.0 * i / low, 0.0) for i in range(low + 1)],
            [e5_planar._cone_point(basis, 30.0 - 30.0 * i / high, 5.0) for i in range(high + 1)],
        ]
        coordinates = {0: rims[0][0], 1: rims[0][-1], 2: rims[1][0], 3: rims[1][-1]}

        def edge(a: int, b: int, mids: tuple, number: int):
            return e5_planar._Edge(a, b, coordinates[a], coordinates[b], mids, number)

        loop = e5_planar._Face(
            1,
            (
                edge(0, 1, tuple(rims[0][1:-1]), 10),
                edge(1, 2, (), 11),
                edge(2, 3, tuple(rims[1][1:-1]), 12),
                edge(3, 0, (), 13),
            ),
        )
        return loop, coordinates

    loop, coordinates = face(40, 24)
    strip = e5_planar._triangulate_cylinder_face(loop, coordinates)
    assert e5_planar._strip_is_twisted(surface, strip, loop, coordinates)
    better, _inner = e5_planar._triangulate_curved_polygon(1, surface, loop, coordinates)
    assert not e5_planar._strip_is_twisted(
        surface, [t for t in better if all(k[0] != "f" for k in t)], loop, coordinates
    )

    loop, coordinates = face(24, 24)
    strip = e5_planar._triangulate_cylinder_face(loop, coordinates)
    assert not e5_planar._strip_is_twisted(surface, strip, loop, coordinates)


def test_a_strip_that_turns_one_rim_of_a_cylinder_is_not_kept() -> None:
    radius = 3.0
    frame = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    payload = b"\x80" + struct.pack(
        "<16d", *frame, radius, 0.0, math.tau * radius, -10.0, 10.0, 1.0, 1.0
    )

    def point(angle: float, z: float) -> tuple[float, float, float]:
        return (radius * math.cos(angle), radius * math.sin(angle), z)

    # Half a turn between rims of 40 and 24 steps, as on the neck of ``fou``.
    rims = [
        [point(math.pi * i / 40, 0.0) for i in range(41)],
        [point(math.pi * (1 - i / 24), 5.0) for i in range(25)],
    ]
    coordinates = {0: rims[0][0], 1: rims[0][-1], 2: rims[1][0], 3: rims[1][-1]}
    loop = e5_planar._Face(
        1,
        tuple(
            e5_planar._Edge(a, (a + 1) % 4, coordinates[a], coordinates[(a + 1) % 4], mids, a)
            for a, mids in enumerate(
                (tuple(rims[0][1:-1]), (), tuple(rims[1][1:-1]), ())
            )
        ),
    )
    mid_points = {
        key: where
        for edge in loop.edges
        for key, where, _uv in e5_planar._edge_entries(edge, coordinates)
        if key[0] == "m"
    }

    strip = e5_planar._triangulate_cylinder_face(loop, coordinates)
    assert e5_planar._crosses_bore(payload, strip, coordinates, mid_points)

    wall = e5_planar._triangulate_cylinder_polygon(payload, loop, coordinates, 1e-6)
    assert not e5_planar._crosses_bore(payload, wall, coordinates, mid_points)
