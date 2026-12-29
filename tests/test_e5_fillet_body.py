"""Fillet bodies through the E5 route (issue #820).

A box with twelve rounded edges and eight sphere corners exports closed and
lies on its real surfaces, in Python and in the Rust port. The smaller tests
pin one law each: the range of a form that is not keyed upward, the trimmed
spline trailer, the shared points of a fillet edge, the inner points of a
fillet patch and the wall that is no strip.
"""

from __future__ import annotations

import math
import struct
import subprocess
from pathlib import Path

import pytest

import fixtures_gen
from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar
from catpart.geometry.mesh import signed_volume
from fixtures_gen import e5_refs
from test_e5_fillet import _torus_payload
from test_e5_planar import _a0_payload, _plane121_payload
from test_port_fidelity import fidelity

QUARTER = math.pi / 2.0


def _sphere_payload(radius: float = 2.0, w_sign: float = 1.0) -> bytes:
    axes = (radius, 0.0, 0.0, 0.0, radius, 0.0, 0.0, 0.0, w_sign * radius)
    words = (1.0, 2.0, 3.0, *axes, radius, 0.0, 1.0, 0.0, 1.0, 1.0)
    return b"\x80" + struct.pack("<18d", *words)


def _cylinder_payload(radius: float = 10.0) -> bytes:
    frame = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    limits = (radius, 0.0, 2.0 * math.pi * radius, -50.0, 50.0, 1.0, 1.0)
    return b"\x80" + struct.pack("<16d", *frame, *limits)


def _line_form(surface_id: int, *words: float) -> bytes:
    return e5_refs(surface_id) + struct.pack("<6d", *words)


def test_filleted_box_exports_closed_and_on_its_real_surfaces(tmp_path: Path) -> None:
    part = tmp_path / "filleted-box.CATPart"
    part.write_bytes(fixtures_gen.build_e5_filleted_box())
    assert _score_export(build_export(part, tmp_path / "box.ply"))["status"] == L2_PASS

    body = e5_planar.decode(part.read_bytes())
    assert body is not None
    assert len(set(body.triangle_face_ids)) == 26

    def height(point: tuple[float, ...]) -> float:
        """Distance to the box of the fillet centres."""
        return math.dist(
            point,
            [
                max(-half, min(half, value))
                for value, half in zip(point, fixtures_gen.E5_BOX_CENTRES, strict=True)
            ],
        )

    radius = fixtures_gen.E5_BOX_RADIUS
    assert all(abs(height(point) - radius) < 1e-9 for point in body.vertices)
    # A closed mesh can still cut through the body: every triangle stays
    # within the sagitta of one 15 degree step in both directions.
    sagitta = 2.0 * radius * (1.0 - math.cos(math.radians(7.5)))
    for triangle in body.triangles:
        corners = [body.vertices[index] for index in triangle]
        centroid = [sum(point[i] for point in corners) / 3.0 for i in range(3)]
        assert radius - sagitta < height(centroid) < radius + 1e-9
    a, b, c = (2.0 * half for half in fixtures_gen.E5_BOX_CENTRES)
    exact = (
        a * b * c
        + 2.0 * radius * (a * b + b * c + c * a)
        + math.pi * radius**2 * (a + b + c)
        + 4.0 / 3.0 * math.pi * radius**3
    )
    volume = signed_volume(body.vertices, list(body.triangles), precise=True)
    assert 0.998 * exact < volume < exact


def test_filleted_box_is_byte_identical_in_the_rust_port(tmp_path: Path) -> None:
    part = tmp_path / "filleted-box.CATPart"
    part.write_bytes(fixtures_gen.build_e5_filleted_box())
    build_export(part, tmp_path / "python.ply")
    subprocess.run(
        [fidelity.build_port_bin(), "export", part, tmp_path / "port.ply"],
        check=True,
        capture_output=True,
    )
    assert (tmp_path / "port.ply").read_bytes() == (
        tmp_path / "python.ply"
    ).read_bytes()


def _box_with_one_other_corner(scale: float, word: int, value: float) -> bytes:
    """The filleted box with another corner sphere and other forms on it."""
    part = bytearray(fixtures_gen.build_e5_filleted_box())
    records: dict[int, tuple[int, int, int]] = {}
    at = part.find(b"\xe5\x0d\x03")
    while at >= 0:
        record_class, length, record_id = struct.unpack_from("<HII", part, at + 3)
        records[record_id] = (record_class, at + 13, length)
        at = part.find(b"\xe5\x0d\x03", at + 13 + length)

    def on(record_class: int, surface_id: int) -> list[tuple[int, int]]:
        refs = e5_refs(surface_id)
        return [
            (start, length)
            for kind, start, length in records.values()
            if kind == record_class and part[start : start + len(refs)] == refs
        ]

    sphere, start = next(
        (record_id, start)
        for record_id, (kind, start, _length) in records.items()
        if kind == e5_planar.SPHERE
    )
    frame = struct.unpack_from("<10d", part, start + 25)
    struct.pack_into("<10d", part, start + 25, *(scale * axis for axis in frame))
    fillet = next(
        record_id
        for record_id, (_kind, start, length) in records.items()
        if (start, length) in on(e5_planar.FILLET, sphere)
    )
    forms = on(e5_planar.PCURVE, fillet)
    assert len(forms) == 3
    for start, length in forms:
        struct.pack_into("<d", part, start + length - 48 + 8 * word, value)
    return bytes(part)


@pytest.mark.parametrize(
    ("scale", "word", "value"),
    [
        # The forms on the sphere fail, so every edge has the points of the
        # cylinders, which are not on the other sphere.
        (1.1, 2, 1e6),
        (0.9, 2, 1e6),
        # The angle of a form on the sphere overflows.
        (1e-3, 0, 1.7e308),
        (0.3, 1, 1.7e308),
    ],
)
def test_fillet_whose_edges_are_not_on_its_sphere_is_refused(
    scale: float, word: int, value: float, tmp_path: Path
) -> None:
    data = _box_with_one_other_corner(scale, word, value)
    assert e5_planar.decode(data) is None
    # The port writes the same empty mesh.
    part = tmp_path / "other-corner.CATPart"
    part.write_bytes(data)
    build_export(part, tmp_path / "python.ply")
    subprocess.run(
        [fidelity.build_port_bin(), "export", part, tmp_path / "port.ply"],
        check=True,
        capture_output=True,
    )
    mesh = (tmp_path / "port.ply").read_bytes()
    assert b"element face 0\n" in mesh
    assert mesh == (tmp_path / "python.ply").read_bytes()


def test_sphere_parameters_are_arc_lengths() -> None:
    basis = e5_planar._sphere_basis(_sphere_payload())
    assert basis is not None
    assert e5_planar._sphere_point(basis, 0.0, 0.0) == pytest.approx((3.0, 2.0, 3.0))
    assert e5_planar._sphere_point(basis, 2.0 * QUARTER, 0.0) == pytest.approx(
        (1.0, 4.0, 3.0)
    )
    assert e5_planar._sphere_point(basis, 0.7, 2.0 * QUARTER) == pytest.approx(
        (1.0, 2.0, 5.0)
    )
    # A left-handed frame was never measured.
    assert e5_planar._sphere_basis(_sphere_payload(w_sign=-1.0)) is None


@pytest.mark.parametrize(
    ("kind", "surface_class", "resolves"),
    [
        (1, e5_planar.CYLINDER, True),
        (2, e5_planar.TORUS, True),
        (3, e5_planar.SPHERE, True),
        (1, e5_planar.SPHERE, False),
        (3, e5_planar.TORUS, False),
        (4, e5_planar.CYLINDER, False),
    ],
)
def test_fillet_kind_names_the_class_of_its_surface(
    kind: int, surface_class: int, resolves: bool
) -> None:
    fillet = e5_refs(1) + struct.pack("<H", kind) + bytes(26)
    records = {1: (surface_class, b""), 2: (e5_planar.FILLET, fillet)}
    expected = records[1] if resolves else None
    assert e5_planar._fillet_surface(records, 2) == expected


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        # Downward inside the native range (0, 10).
        ({5: 8.0, 3: 8.0}, {5: 2.0, 3: 2.0}, (2.0, 8.0)),
        # Downward over the whole range: the native attempt has it.
        ({5: 10.0, 3: 10.0}, {5: 0.0, 3: 0.0}, None),
        # Upward: the keyed attempt has it.
        ({5: 2.0, 3: 2.0}, {5: 8.0, 3: 8.0}, None),
        # One end carries the curve's value alone, at a native end.
        ({5: 4.0, 3: 4.0}, {5: 10.0}, (4.0, 10.0)),
        ({5: 0.0}, {5: 4.0, 3: 4.0}, (0.0, 4.0)),
        # The same away from a native end, or with another curve value.
        ({5: 4.0, 3: 4.0}, {5: 9.0}, None),
        ({5: 3.0, 3: 4.0}, {5: 10.0}, None),
    ],
)
def test_range_of_a_form_that_is_not_keyed_upward(
    start: dict[int, float],
    end: dict[int, float],
    expected: tuple[float, float] | None,
) -> None:
    form = _line_form(1, 0.0, 0.0, 1.0, 0.0, 0.0, 10.0)
    records = {3: (e5_planar.PCURVE, form)}
    assert e5_planar._trimmed_range(records, 3, 5, start, end) == expected


def test_spline_trailer_can_be_a_part_of_the_knot_range() -> None:
    """The record is one spline cut to the last two words."""
    payload = _a0_payload(
        10,
        (0.0, 1.5, 3.0),
        (0.0, 1.5, 3.0),
        (0.0, 0.225, 0.9),
        (1.0, 1.0, 1.0),
        (0.0, 0.3, 0.6),
        (0.0, 0.0, 0.0),
        (0.2, 0.2, 0.2),
    )

    def ends(low: float, high: float) -> tuple[e5_planar.Vec3, e5_planar.Vec3] | None:
        # The keyed value is outside the spline, so only the native range
        # can say where the edge stops.
        key = e5_refs(12, 11) + b"\x82"
        records = {
            10: (e5_planar.PLANE, _plane121_payload()),
            11: (
                e5_planar.SPLINE_PCURVE,
                payload[:-16] + struct.pack("<2d", low, high),
            ),
            12: (e5_planar.CURVE, e5_refs(11) + b"\x00"),
            15: (e5_planar.PARAMETER, key + struct.pack("<dI", 9.0, 1) * 2),
            16: (e5_planar.PARAMETER, key + struct.pack("<dI", 9.0, 1) * 2),
            17: (e5_planar.EDGE_USE, e5_refs(12, 13, 14, 15, 16) + b"\x21"),
        }
        edge = e5_planar._decode_edge(11, 17, records)
        return None if edge is None else (edge.p0, edge.p1)

    cut = ends(1.0, 2.5)
    assert cut is not None
    assert cut[0] == pytest.approx((1.0, 0.1, 0.0))
    assert cut[1] == pytest.approx((2.5, 0.625, 0.0))
    assert ends(1.0, 3.5) is None
    assert ends(2.0, 1.0) is None


def test_fillet_edge_takes_the_points_of_the_support_face() -> None:
    fillet = e5_refs(1) + struct.pack("<H", 1) + bytes(26)
    records = {
        1: (e5_planar.CYLINDER, _cylinder_payload()),
        2: (e5_planar.FILLET, fillet),
        3: (e5_planar.PLANE, _plane121_payload()),
        4: (e5_planar.PCURVE, _line_form(2, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0)),
        5: (e5_planar.PCURVE, _line_form(3, 0.0, 0.0, 0.0, 1.0, 0.0, 1.0)),
        6: (e5_planar.CURVE, e5_refs(4, 5) + b"\x00"),
        7: (e5_planar.CURVE, e5_refs(4) + b"\x00"),
        8: (e5_planar.EDGE_USE, e5_refs(6, 20, 21, 22, 23) + b"\x21"),
        9: (e5_planar.EDGE_USE, e5_refs(7, 20, 21, 22, 23) + b"\x21"),
    }
    assert e5_planar._support_form(records, 4, 8) == 5
    # Between two fillets there is no support face.
    assert e5_planar._support_form(records, 4, 9) == 4


def _surface_loop(evaluate, sides: list[tuple]) -> tuple[e5_planar._Face, dict]:
    """A loop from (u, v) sides: (start, end, number of steps)."""
    count = len(sides)
    edges, coordinates = [], {}
    for index, (start, end, steps) in enumerate(sides):
        points = [
            evaluate(
                *(a + (b - a) * k / steps for a, b in zip(start, end, strict=True))
            )
            for k in range(steps + 1)
        ]
        first, second = index + 1, (index + 1) % count + 1
        coordinates[first] = points[0]
        edges.append(
            e5_planar._Edge(
                first, second, points[0], points[-1], tuple(points[1:-1]), 11 + index
            )
        )
    return e5_planar._Face(face_id=9, edges=tuple(edges)), coordinates


@pytest.mark.parametrize("steps", [6, 3])
def test_fillet_patch_has_its_inner_points_on_the_torus(steps: int) -> None:
    """The far side may have another number of points than the near one."""
    basis = e5_planar._torus_basis(_torus_payload())
    assert basis is not None

    def evaluate(u: float, v: float) -> e5_planar.Vec3:
        point = e5_planar._torus_point(basis, u, v)
        assert point is not None
        return point

    u, v = 5.0 * QUARTER, 2.0 * QUARTER
    corners = [(0.0, 0.0), (u, 0.0), (u, v), (0.0, v)]
    counts = (6, 4, steps, 4)
    loop, coordinates = _surface_loop(
        evaluate, [(corners[k], corners[(k + 1) % 4], counts[k]) for k in range(4)]
    )
    surface = (e5_planar.TORUS, _torus_payload())
    patch = e5_planar._triangulate_fillet_patch(9, surface, loop, coordinates)
    assert patch is not None
    triangles, inner = patch
    assert len(inner) == 5 * 3
    for x, y, z in inner.values():
        assert math.hypot(math.hypot(x, y) - 5.0, z) == pytest.approx(2.0, abs=1e-12)
    # Every edge has two sides but the ones of the loop.
    directed = [(t[k], t[(k + 1) % 3]) for t in triangles for k in range(3)]
    assert len(set(directed)) == len(directed)
    border = [edge for edge in directed if edge[::-1] not in set(directed)]
    assert len(border) == sum(counts)


def test_fillet_patch_one_step_wide_is_left_to_the_strip() -> None:
    basis = e5_planar._torus_basis(_torus_payload())
    corners = [(0.0, 0.0), (4.0, 0.0), (4.0, 0.4), (0.0, 0.4)]
    loop, coordinates = _surface_loop(
        lambda u, v: e5_planar._torus_point(basis, u, v),
        [(corners[k], corners[(k + 1) % 4], (6, 1, 6, 1)[k]) for k in range(4)],
    )
    surface = (e5_planar.TORUS, _torus_payload())
    assert e5_planar._triangulate_fillet_patch(9, surface, loop, coordinates) is None


def _wall_loop() -> tuple[e5_planar._Face, dict]:
    """A cylinder wall with a tall middle and two low ends: no strip."""

    def evaluate(degrees: float, z: float) -> e5_planar.Vec3:
        angle = math.radians(degrees)
        return 10.0 * math.cos(angle), 10.0 * math.sin(angle), z

    outline = [
        (0.0, 0.0), (90.0, 0.0), (90.0, 3.0), (60.0, 3.0),
        (60.0, 9.0), (30.0, 9.0), (30.0, 3.0), (0.0, 3.0),
    ]  # fmt: skip
    sides = []
    for index, start in enumerate(outline):
        end = outline[(index + 1) % len(outline)]
        sides.append((start, end, max(1, round(abs(end[0] - start[0]) / 15.0))))
    return _surface_loop(evaluate, sides)


def test_cylinder_wall_that_is_no_strip_follows_the_wall() -> None:
    loop, coordinates = _wall_loop()
    points = {
        key: point
        for edge in loop.edges
        for key, point, _uv in e5_planar._edge_entries(edge, coordinates)
    }
    payload = _cylinder_payload()
    triangles = e5_planar._triangulate_cylinder_polygon(
        payload, loop, coordinates, 1e-6
    )
    assert triangles is not None
    assert len(triangles) == len(points) - 2
    area = 0.0
    for triangle in triangles:
        flat = [
            (math.atan2(points[key][1], points[key][0]), points[key][2])
            for key in triangle
        ]
        angles = [angle for angle, _z in flat]
        assert max(angles) - min(angles) <= math.radians(30.0) + 1e-9
        area += abs(e5_planar._signed_area(flat))
    assert area == pytest.approx(math.radians(90.0) * 3.0 + math.radians(30.0) * 6.0)
    middle = {key: point for key, point in points.items() if key[0] == "m"}
    assert not e5_planar._crosses_bore(payload, triangles, coordinates, middle)
    # A fan from one corner cuts across the wall.
    fan = [(("v", 1, 0), ("v", 2, 0), ("v", 3, 0))]
    assert e5_planar._crosses_bore(payload, fan, coordinates, middle)
    # Points that are off the cylinder are no wall of it.
    assert (
        e5_planar._triangulate_cylinder_polygon(
            _cylinder_payload(10.1), loop, coordinates, 1e-6
        )
        is None
    )


def test_straight_edge_keyed_with_a_constant_offset_on_two_cylinders() -> None:
    """The curve and its form may start at different values on a generator."""

    def edge(du: float, dv: float) -> e5_planar._Edge | None:
        def key(curve: float, form: float) -> bytes:
            entries = struct.pack("<dIdI", curve, 1, form, 1)
            return e5_refs(6, 4) + b"\x82" + entries

        records = {
            1: (e5_planar.CYLINDER, _cylinder_payload()),
            2: (e5_planar.CYLINDER, _cylinder_payload()),
            4: (e5_planar.PCURVE, _line_form(1, 0.0, 0.0, du, dv, 0.0, 20.0)),
            5: (e5_planar.PCURVE, _line_form(2, 0.0, 0.0, du, dv, 0.0, 20.0)),
            6: (e5_planar.CURVE, e5_refs(4, 5) + b"\x00"),
            7: (e5_planar.PARAMETER, key(0.0, 3.0)),
            8: (e5_planar.PARAMETER, key(5.0, 8.0)),
            9: (e5_planar.EDGE_USE, e5_refs(6, 20, 21, 7, 8) + b"\x21"),
        }
        return e5_planar._decode_edge(4, 9, records)

    generator = edge(0.0, 1.0)
    assert generator is not None
    assert (generator.p0, generator.p1) == ((10.0, 0.0, 3.0), (10.0, 0.0, 8.0))
    # On a rim the offset says that the two values are not one point.
    assert edge(1.0, 0.0) is None
