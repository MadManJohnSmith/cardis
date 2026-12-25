"""The stored sweeps, classes 0x32 and 0x39 and their E5 twins (#1216, dyn-904).

Every fillet here is made from a formula for its centre line, so the surface
between two knots has a right answer that does not come from the record.
"""

from __future__ import annotations

import math
import struct
from collections.abc import Callable

import fixtures_gen as gen
import pytest

from catpart.brep import framed_sweeps as sweeps
from catpart.brep import stored_surfaces as stored
from catpart.brep.exact_solid import (
    _parameter_line_edge,
    _spline_surface_derivatives,
    _spline_surface_evaluate,
)
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.geometry import e5_planar

Point = tuple[float, float, float]
UP = (0.0, 0.0, 1.0)


def _parabola(t: float) -> tuple[Point, Point]:
    """A centre line and its unit normal in the plane z = 0."""
    size = math.hypot(1.0, 0.2 * t)
    return (t, 0.1 * t * t, 0.0), (-0.2 * t / size, 1.0 / size, 0.0)


def _line(t: float) -> tuple[Point, Point]:
    return (2.0 * t, 1.0, 0.0), (0.0, 1.0, 0.0)


def _circle(t: float) -> tuple[Point, Point]:
    out = (math.cos(t), math.sin(t), 0.0)
    return (5.0 * out[0], 5.0 * out[1], 0.0), out


def _columns(path: Callable, radius: float, turn: float, t: float) -> list[float]:
    """The ten values of a knot: the arc goes from ``UP`` towards the normal."""
    centre, side = path(t)
    angle = 1.2 + turn * t
    first = [c + radius * u for c, u in zip(centre, UP)]
    second = [
        c + radius * (math.cos(angle) * u + math.sin(angle) * s)
        for c, u, s in zip(centre, UP, side)
    ]
    return [*first, *second, *centre, angle]


def _payload(
    path: Callable, *, radius: float = 0.5, turn: float = 0.1, count: int = 7
) -> bytes:
    knots = [-1.5 + 3.0 * i / (count - 1) for i in range(count)]
    step = 1e-2
    values: list[list[float]] = [[], [], []]
    for knot in knots:
        a, b, c, d, e, f, g = (
            _columns(path, radius, turn, knot + k * step) for k in range(-3, 4)
        )
        values[0] += d
        for at in zip(a, b, c, d, e, f, g):
            first = (at[6] - at[0]) - 9.0 * (at[5] - at[1]) + 45.0 * (at[4] - at[2])
            second = (
                2 * (at[0] + at[6])
                - 27 * (at[1] + at[5])
                + 270 * (at[2] + at[4])
                - 490 * at[3]
            )
            values[1].append(first / (60.0 * step))
            values[2].append(second / (180.0 * step * step))
    return (
        struct.pack("<3I", count, 5, count)
        + b"\x04"
        + struct.pack(f"<{count}d", *knots)
        + b"\x01"
        + struct.pack(f"<{30 * count}d", *values[0], *values[1], *values[2])
        + struct.pack("<6d", knots[0], knots[-1], 0.0, radius, radius, 0.0)
        + bytes(15)
    )


def _on_arc(
    path: Callable, u: float, t: float, *, radius: float = 0.5, turn: float = 0.1
) -> Point:
    centre, side = path(t)
    angle = u * (1.2 + turn * t)
    return tuple(
        c + radius * (math.cos(angle) * z + math.sin(angle) * s)
        for c, z, s in zip(centre, UP, side)
    )


def _frame(payload: bytes, width: int = 1, flag: int = 0x03) -> bytes:
    head = bytes((0xA4 + width, flag, 0x32)) + len(payload).to_bytes(4, "little")
    return head + b"\x05" * width + payload


def _part(*frames: bytes) -> bytes:
    noise = b"\x00" * 40
    return gen.build_catpart(
        header_dword=0x0000_0100,
        payload=gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + noise
        + noise.join(frames)
        + noise,
        pad_before_table=0x600,
    )


def test_the_records_of_the_part_stream_are_read_once() -> None:
    free, bent = _payload(_parabola), _payload(_circle, radius=1.0, count=25)
    data = _part(
        _frame(free), _frame(bent, 4, 0x13), _frame(free, 2, 0x83), _frame(bytes(900))
    )
    found = sweeps.read_framed_sweeps(data)
    assert [fillet.radius for fillet in found] == [0.5, 1.0]
    assert [surface.entity for surface in sweeps.stored_sweep_surfaces(data)] == [
        "TOROIDAL_SURFACE",
        "B_SPLINE_SURFACE_WITH_KNOTS",
    ]


@pytest.mark.parametrize(
    ("offset", "value"),
    [
        (14 + 8 * 7, 1e-3),  # the first contact point leaves the ball
        (14 + 8 * 7 + 8 * 9, 1e-3),  # the angle is not the one of the points
        (13 + 8, 9.0),  # the knots do not go up
        (14 + 8 * 7 + 8 * 40, math.inf),
        (14 + 248 * 7 + 24, 1e-3),  # the radius of the end of the record
    ],
)
def test_a_record_that_breaks_the_law_is_dropped(offset: int, value: float) -> None:
    payload = bytearray(_payload(_parabola))
    assert sweeps._read(0x32, bytes(payload)) is not None
    old = struct.unpack_from("<d", payload, offset)[0]
    struct.pack_into("<d", payload, offset, old + value)
    assert sweeps._read(0x32, bytes(payload)) is None


def test_a_cut_record_is_dropped() -> None:
    payload = _payload(_parabola)
    for size in (0, 12, 13, 200, len(payload) - 40):
        assert sweeps._read(0x32, payload[:size]) is None


def test_the_surface_is_the_arc_between_the_knots_too() -> None:
    fillet = sweeps._read(0x32, _payload(_parabola))
    for i in range(31):
        t = -1.5 + 0.1 * i
        for k in range(9):
            # The rational arc has its own speed, so compare by the distance.
            point = _spline_surface_evaluate(fillet.params, k / 8.0, t)
            centre, side = _parabola(t)
            offset = [p - c for p, c in zip(point, centre)]
            assert math.hypot(*offset) == pytest.approx(0.5, abs=1e-5)
            turned = math.atan2(sum(a * b for a, b in zip(offset, side)), offset[2])
            assert -1e-5 <= turned <= 1.2 + 0.1 * t + 1e-5
            assert fillet.distance(_on_arc(_parabola, k / 8.0, t)) < 1e-5


def test_the_distance_stops_at_the_walls_and_the_ends() -> None:
    fillet = sweeps._read(0x32, _payload(_parabola))
    centre, side = _parabola(0.35)
    away = tuple(
        c + 0.7 * s * math.sin(0.6) + 0.7 * z * math.cos(0.6)
        for c, s, z in zip(centre, side, UP)
    )
    assert fillet.distance(away) == pytest.approx(0.2, abs=1e-6)
    # The other side of the ball is at the radius too, and it is not the fillet.
    behind = tuple(c - 0.5 * s for c, s in zip(centre, side))
    assert fillet.distance(behind) > 0.5
    assert fillet.distance(_on_arc(_parabola, 0.5, 1.9)) > 0.3


@pytest.mark.parametrize("reverse", [False, True])
def test_the_normal_is_the_one_of_the_step_surface(reverse: bool) -> None:
    path = (lambda t: _parabola(-t)) if reverse else _parabola
    fillet = sweeps._read(0x32, _payload(path, turn=0.0))
    for u, t in ((0.2, -1.1), (0.5, 0.05), (0.9, 1.3)):
        along_u, along_v = _spline_surface_derivatives(fillet.params, u, t)
        normal = fillet.normal(_spline_surface_evaluate(fillet.params, u, t))
        assert sum(a * b for a, b in zip(sweeps._cross(along_u, along_v), normal)) > 0.0


def test_a_straight_fillet_is_a_cylinder_and_a_round_one_a_torus() -> None:
    cylinder = sweeps._read(0x32, _payload(_line)).as_quadric()
    assert cylinder.entity == "CYLINDRICAL_SURFACE"
    assert cylinder.axis == pytest.approx((1.0, 0.0, 0.0))
    torus = sweeps._read(0x32, _payload(_circle, count=25)).as_quadric()
    assert torus.entity == "TOROIDAL_SURFACE"
    assert torus.params["major_radius"] == pytest.approx(5.0, abs=1e-6)
    for surface, path in ((cylinder, _line), (torus, _circle)):
        for u, t in ((0.0, -1.0), (0.4, 0.3), (1.0, 1.2)):
            assert surface.distance(_on_arc(path, u, t)) < 1e-6
    assert sweeps._read(0x32, _payload(_parabola)).as_quadric() is None


def _patch(*, move: float = 0.0, flip: bool = False) -> tuple[list[Point], FaceGroup]:
    vertices = [
        _on_arc(_parabola, u / 4.0, -1.0 + t / 3.0) for t in range(6) for u in range(5)
    ]
    vertices[12] = tuple(c + move for c in vertices[12])
    triangles = [
        triangle
        for t in range(5)
        for u in range(4)
        for a in (5 * t + u,)
        for triangle in ((a, a + 1, a + 6), (a, a + 6, a + 5))
    ]
    if flip:
        triangles = [(a, c, b) for a, b, c in triangles]
    return vertices, FaceGroup(0, 0, tuple(triangles), "record")


@pytest.mark.parametrize("flip", [False, True])
def test_a_face_takes_the_fillet_that_passes_its_vertices(flip: bool) -> None:
    fillet = sweeps._read(0x32, _payload(_parabola))
    vertices, group = _patch(flip=flip)
    surface = stored.match_stored_surface(vertices, group, (fillet,), tol_mm=1e-3)
    assert surface is not None
    assert surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert surface.provenance == "decoded"
    assert surface.max_mm < 1e-5
    a, b, c = (vertices[i] for i in group.triangles[0])
    facet = sweeps._cross(sweeps._sub(b, a), sweeps._sub(c, a))
    along_u, along_v = _spline_surface_derivatives(fillet.params, 0.1, -0.9)
    outward = sum(x * y for x, y in zip(sweeps._cross(along_u, along_v), facet)) > 0.0
    assert surface.same_sense is outward
    moved, group = _patch(move=0.004, flip=flip)
    assert stored.match_stored_surface(moved, group, (fillet,), tol_mm=1e-3) is None


def test_a_cylinder_that_passes_the_face_goes_before_a_fillet() -> None:
    fillet = sweeps._read(0x32, _payload(_line, turn=0.0))
    cylinder = fillet.as_quadric()
    vertices = [
        _on_arc(_line, u / 4.0, t - 1.0, turn=0.0) for t in range(3) for u in range(5)
    ]
    triangles = tuple((a, a + 1, a + 6) for a in (0, 1, 2, 3, 5, 6, 7, 8))
    group = FaceGroup(0, 0, triangles, "record")
    surface = stored.match_stored_surface(
        vertices, group, (cylinder, fillet), tol_mm=1e-3
    )
    assert surface.entity == "CYLINDRICAL_SURFACE"


def _screw(t: float) -> tuple[Point, Point]:
    """A point of a thread and another one at 1 mm on the line of its flank."""
    out = (math.cos(t), math.sin(t), 0.0)
    foot = (2.0 * out[0], 2.0 * out[1], 0.3 * t)
    return foot, tuple(f + 0.6 * o + 0.8 * z for f, o, z in zip(foot, out, UP))


def _ruled(*, low: float = -0.5, high: float = 1.5, listed: bool = True) -> bytes:
    fillet = _payload(lambda t: (_screw(t)[0], UP), count=9)
    knots = struct.unpack_from("<9d", fillet, 13)
    turn = math.cos, math.sin
    values: list[list[float]] = [[], [], []]
    for t in knots:
        c, s = (f(t) for f in turn)
        for radius, lift in ((2.0, 0.0), (2.6, 0.8)):
            values[0] += [radius * c, radius * s, 0.3 * t + lift]
            values[1] += [-radius * s, radius * c, 0.3]
            values[2] += [-radius * c, -radius * s, 0.0]
    head = struct.pack("<3I", 9, 5, 9)
    if listed:
        between = (
            b"\0" + struct.pack("<I", 4),
            b"\0" + struct.pack("<9I", 6, *[1] * 7, 6),
        )
    else:
        between = b"\4", b"\1"
    return (
        head
        + between[0]
        + struct.pack("<9d", *knots)
        + between[1]
        + struct.pack("<162d", *values[0], *values[1], *values[2])
        + struct.pack("<6d", knots[0], knots[-1], low, high, 0.0, 1.0)
    )


@pytest.mark.parametrize("listed", [False, True])
def test_a_thread_flank_is_a_ruled_surface(listed: bool) -> None:
    sweep = sweeps._read(0x39, _ruled(listed=listed))
    assert sweep.params["weights"] is None
    for t in (-1.5, -0.4, 0.07, 1.3):
        start, end = _screw(t)
        for u in (0.0, 0.25, 1.0):
            s = -0.5 + 2.0 * u
            point = tuple(a + s * (b - a) for a, b in zip(start, end))
            assert _spline_surface_evaluate(sweep.params, u, t) == pytest.approx(
                point, abs=1e-5
            )
            assert sweep.distance(point) < 1e-5
            along_u, along_v = _spline_surface_derivatives(sweep.params, u, t)
            normal = sweeps._cross(along_u, along_v)
            size = math.hypot(*normal)
            # It is the one in the middle of the line: the sign is what counts.
            assert sum(a * b for a, b in zip(sweep.normal(point), normal)) > 0.9 * size
            off = tuple(p + 0.01 * n / size for p, n in zip(point, normal))
            assert sweep.distance(off) == pytest.approx(0.01, abs=2e-3)
    beyond = tuple(a + 1.7 * (b - a) for a, b in zip(*_screw(0.5)))
    assert sweep.distance(beyond) > 0.15


def test_a_ruled_record_needs_its_two_points_at_one_millimetre() -> None:
    payload = bytearray(_ruled())
    struct.pack_into("<d", payload, 17 + 72 + 1 + 36, 9.0)
    assert sweeps._read(0x39, bytes(payload)) is None
    assert sweeps._read(0x39, _ruled(low=1.0, high=1.0)) is None
    # The class says how many columns a knot has.
    assert sweeps._read(0x32, _ruled()) is None


def _long(value: int) -> bytes:
    return struct.pack("<I", value)


def _packed(value: int) -> bytes:
    if value < 64:
        return bytes(((value << 2) | 1,))
    return (
        b"\x08" + bytes((value,)) if value < 256 else b"\x18" + struct.pack("<H", value)
    )


def _parts(payload: bytes) -> tuple[int, bytes, bytes]:
    """The number of knots of a framed record, the knots, and all from the values on."""
    count = struct.unpack_from("<I", payload)[0]
    knots = 13 if payload[12] == 4 else 17
    values = knots + 8 * count + 1 + (0 if payload[12] == 4 else 4 * count)
    return count, payload[knots : knots + 8 * count], payload[values:]


def _lane(payload: bytes, integer: Callable[[int], bytes]) -> bytes:
    """The same record in the form of the B-spline surfaces."""
    count, knots, rest = _parts(payload)
    head = b"".join(map(integer, (count, 5, 0, 0, count, 0)))
    ends = b"".join(map(integer, (6, *[3] * (count - 2), 6)))
    return b"\x80" + head + knots + ends + rest


def _short(payload: bytes, listed: bool) -> bytes:
    """The same record with packed integers and no byte after the knots."""
    count, knots, rest = _parts(payload)
    head = b"".join(map(_packed, (count, 5, count)))
    ends = b"".join(map(_packed, (6, *[1] * (count - 2), 6)))
    if listed:
        return head + b"\0" + _packed(3) + knots + ends + rest
    return head + b"\x0c" + knots + rest


@pytest.mark.parametrize("count", [5, 25, 70])
def test_every_form_of_a_record_gives_the_same_fillet(count: int) -> None:
    payload = _payload(_parabola, count=count)
    fillet = sweeps._read(0x32, payload)
    assert fillet is not None and len(fillet.knots) == count
    for other in (
        _lane(payload, _packed),
        _lane(payload, _long),
        _short(payload, True),
        _short(payload, False),
    ):
        assert sweeps._read(0x32, other) == fillet
        for size in (0, 1, 3, 9, 60, len(other) - 40):
            assert sweeps._read(0x32, other[:size]) is None
    # A number that needs more bytes than its tag says is not a head.
    assert sweeps._read(0x32, b"\x80\x38\x05") is None


def test_the_e5_records_hold_the_same_sweeps(monkeypatch: pytest.MonkeyPatch) -> None:
    fillet, ruled = _payload(_parabola), _ruled()
    records = [
        (0xD8, _lane(fillet, _long)),
        (0xF3, _lane(ruled, _long)),
        (0xF1, _lane(fillet, _long)),
        (0xD8, b"\x80\x02"),
        (0xD8, b"\x80" + b"\xff" * 300),
    ]
    monkeypatch.setattr(
        e5_planar, "_record_index", lambda _data: dict(enumerate(records))
    )
    assert sweeps.read_framed_sweeps(_part()) == (
        sweeps._read(0x32, fillet),
        sweeps._read(0x39, ruled),
    )
    monkeypatch.setattr(e5_planar, "_record_index", lambda _data: None)
    assert sweeps.read_framed_sweeps(_part()) == ()


def test_a_fillet_can_close_at_an_end() -> None:
    # The angle is 0 at the first knot, so the two walls meet there.
    fillet = sweeps._read(0x32, _payload(_parabola, turn=0.8))
    tip = _on_arc(_parabola, 0.0, -1.5)
    assert fillet.distance(tip) < 1e-9
    for t in (-1.5, -1.49, -1.2, 0.4):
        for u in (0.0, 0.5, 1.0):
            point = _spline_surface_evaluate(fillet.params, u, t)
            centre, _side = _parabola(t)
            assert math.dist(point, centre) == pytest.approx(0.5, abs=1e-5)
            assert fillet.distance(point) < 1e-5
    # Before the first knot there is no fillet.
    centre, _side = _parabola(-1.7)
    before = tuple(c + 0.5 * z for c, z in zip(centre, UP))
    assert fillet.distance(before) == pytest.approx(math.dist(before, tip), abs=1e-9)
    # Between two walls that are apart, an angle of 0 is no fillet.
    assert sweeps._read(0x32, _payload(_parabola, turn=1.2 / 0.5)) is None


def test_a_ruled_record_can_give_the_ends_of_its_lines() -> None:
    payload = bytearray(_ruled(low=0.0, high=1.0))
    at = 17 + 72 + 1 + 36
    # The second point of the first knot goes to twice the length.
    first, second = (struct.unpack_from("<3d", payload, at + k) for k in (0, 24))
    far = [2.0 * b - a for a, b in zip(first, second)]
    struct.pack_into("<3d", payload, at + 24, *far)
    sweep = sweeps._read(0x39, bytes(payload))
    assert sweep.limits == (0.0, 1.0)
    assert sweep.distance(far) < 1e-9
    # With other limits the parameter has to be the length, and it is not.
    struct.pack_into("<d", payload, len(payload) - 32, -0.5)
    assert sweeps._read(0x39, bytes(payload)) is None


def test_the_normal_of_a_ball_larger_than_the_bend_of_its_path() -> None:
    # The centre goes around a circle of 0.2 mm and the arc, at 0.5 mm, is on
    # the other side of the axis, so it goes back while the centre goes forward.
    def path(t: float) -> tuple[Point, Point]:
        out = (math.cos(t), math.sin(t), 0.0)
        return (0.2 * out[0], 0.2 * out[1], 0.0), (-out[0], -out[1], 0.0)

    fillet = sweeps._read(0x32, _payload(path, count=25))
    for u, t in ((0.5, -1.1), (0.75, 0.05), (1.0, 1.3)):
        along_u, along_v = _spline_surface_derivatives(fillet.params, u, t)
        normal = fillet.normal(_spline_surface_evaluate(fillet.params, u, t))
        assert sum(a * b for a, b in zip(sweeps._cross(along_u, along_v), normal)) > 0.0


def test_a_ruled_surface_can_start_at_a_point() -> None:
    payload = bytearray(_ruled(low=0.0, high=1.0))
    at = 17 + 72 + 1 + 36
    payload[at + 24 : at + 48] = payload[at : at + 24]
    sweep = sweeps._read(0x39, bytes(payload))
    tip = struct.unpack_from("<3d", payload, at)
    assert sweep.distance(tip) < 1e-9
    assert sweep.normal(tip) is None
    away = (tip[0], tip[1], tip[2] - 1.0)
    assert 0.5 < sweep.distance(away) <= 1.0 + 1e-9


def test_the_border_of_a_fillet_that_closes_is_an_edge_up_to_its_end() -> None:
    # Beside the end, where the arc is one point, the search for the nearest
    # parameters of the patch can stop early.  The border is on it anyway (#1238).
    radius, turn = 0.5, 0.8
    (fillet,) = sweeps.read_framed_sweeps(
        _part(_frame(_payload(_circle, radius=radius, turn=turn, count=13)))
    )

    def face(entity: str, params: dict) -> FaceSurface:
        return FaceSurface(
            entity=entity,
            params=params,
            same_sense=True,
            rms_mm=0.0,
            max_mm=0.0,
            provenance="decoded",
        )

    patch = face("B_SPLINE_SURFACE_WITH_KNOTS", fillet.params)
    wall = face(
        "CYLINDRICAL_SURFACE",
        {"origin": (0.0, 0.0, 0.0), "axis": UP, "radius": 5.0},
    )
    chain = [
        _on_arc(_circle, 0.0, t, radius=radius, turn=turn)
        for t in (1.4, 0.3, -0.7, -1.5)
    ]
    for walls in ((patch, wall), (wall, patch)):
        curve = _parameter_line_edge(*walls, chain, chain[0], chain[-1], 5e-5)
        assert curve is not None
        assert curve.degree == 5
        for x, y, z in curve.control_points[:1] + curve.control_points[-1:]:
            assert math.hypot(x, y) == pytest.approx(5.0) and z == radius
