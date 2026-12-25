"""The surfaces of revolution that the file stores (#1254, dyn-918).

The profile of every test is ``radius = 2 + z ** 2``, so each point of the
surface has a right answer that does not come from the record.
"""

from __future__ import annotations

import math
import struct

import pytest
from test_surface_fit_extrusion import _doubles, _e5, _frame, _part

from catpart.brep import stored_revolutions as rev
from catpart.brep.exact_solid import _spline_surface_derivatives
from catpart.brep.exact_types import FaceGroup
from catpart.brep.spline_geometry import surface_evaluate
from catpart.brep.stored_surfaces import match_stored_surface

KNOTS = (0.0, 1.0)
SCALE = 7.0
AXES = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0)


def _curve() -> bytes:
    """The profile in the plane x, z, of degree 2 with its poles."""
    poles = ((2.0, 0.0, 0.0), (2.0, 0.0, 0.5), (3.0, 0.0, 1.0))
    lane = struct.pack("<5I", 2, 0, 0, 2, 0) + _doubles(*KNOTS) + struct.pack("<2I", 3, 3)
    return lane + b"\0\0" + _doubles(*(c for pole in poles for c in pole)) + bytes(37)


def _body(low: float, high: float, axes=AXES, marker: float = 1.0) -> bytes:
    turn = (low * SCALE, high * SCALE, *KNOTS)
    return (
        _doubles(0.0, 0.0, 0.0, *axes, *turn)
        + bytes(8)
        + _doubles(SCALE, marker, 1.0, 0.0)
        + bytes(12)
    )


def _store(body: bytes) -> bytes:
    return _part(
        _e5(9, rev.REVOLUTION_E5, b"\x81\x87" + body)
        + _e5(7, 0x82, b"\x80" + _curve())
        + b"".join(_e5(20 + k, 0x01, b"\x80") for k in range(8))
    )


def _place(angle: float, z: float) -> tuple[float, float, float]:
    radius = 2.0 + z * z
    return (radius * math.cos(angle), radius * math.sin(angle), z)


@pytest.mark.parametrize("turn", [(0.0, 1.0), (0.5, 0.5 + math.pi), (0.0, 2.0 * math.pi)])
def test_the_patch_is_the_profile_turned_around_the_line(turn) -> None:
    (surface,) = rev.read_stored_revolutions(_store(_body(*turn)))
    for j in range(6):
        z = j / 5.0
        radius = 2.0 + z * z
        for k in range(17):
            u = turn[0] + (turn[1] - turn[0]) * k / 16.0
            point = surface_evaluate(surface.params, u, z)
            assert math.hypot(point[0], point[1]) == pytest.approx(radius, abs=1e-12)
            assert point[2] == pytest.approx(z, abs=1e-12)
            assert surface.distance(point) < 1e-9
        for end in turn:
            point = surface_evaluate(surface.params, end, z)
            assert math.dist(point, _place(end, z)) < 1e-12


def test_the_distance_stops_where_the_turn_ends() -> None:
    (surface,) = rev.read_stored_revolutions(_store(_body(0.0, 1.0)))
    assert surface.distance(_place(0.5, 0.5)) < 1e-9
    assert surface.distance(_place(1.1, 0.5)) > 0.2
    assert surface.distance((2.35, 0.0, 0.5)) == pytest.approx(0.0689, abs=1e-4)


def test_the_normal_is_the_one_of_the_step_surface() -> None:
    (surface,) = rev.read_stored_revolutions(_store(_body(0.5, 5.0)))
    for u, z in ((0.6, 0.1), (2.0, 0.5), (4.9, 0.9)):
        along_u, along_v = _spline_surface_derivatives(surface.params, u, z)
        point = surface_evaluate(surface.params, u, z)
        normal = surface.normal(point)
        cross = rev._cross(along_u, along_v)
        size = math.hypot(*cross)
        assert rev._dot(cross, normal) == pytest.approx(size, rel=1e-9)


@pytest.mark.parametrize(
    "body",
    [
        _body(1.0, 0.0),
        _body(0.0, 7.0),  # more than one turn
        _body(0.0, 1.0, marker=2.0),
        _body(0.0, 1.0, axes=(1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, -1.0)),
        _body(0.0, 1.0, axes=(2.0, 0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 0.0, 1.0)),
    ],
)
def test_a_record_that_breaks_the_law_is_dropped(body: bytes) -> None:
    assert rev.read_stored_revolutions(_store(body)) == ()


def test_a_framed_record_counts_its_references() -> None:
    # Degree 5 with values and derivatives, on the plane x, z.
    def jets(z: float):
        return (2.0 + z * z, z), (2.0 * z, 1.0), (2.0, 0.0)

    rows = [jets(z) for z in KNOTS]
    flat = [rows[k][d][axis] for d in (0, 1) for axis in (0, 1) for k in (0, 1)]
    bend = [rows[k][2][axis] for axis in (0, 1) for k in (0, 1)]
    back = b"\x05"
    curve = back + struct.pack("<2I", 5, 2) + b"\4" + _doubles(*KNOTS) + b"\1" + bytes(4)
    curve += _doubles(*flat) + bytes(2) + _doubles(*bend) + bytes(18)
    # The axes (1, 0, 0) and (0, 0, 1): bits 1 to 4 are the zeros.
    plane = _doubles(0.0, 0.0, 0.0) + b"\xde" + _doubles(1.0, 1.0)
    data = _part(
        _frame(1, 0x27, plane)
        + _frame(2, 0x20, curve)
        + _frame(3, 0x24, back + bytes(20))
        + _frame(4, 0x2D, back + _body(0.0, 2.0))
    )
    (surface,) = rev.read_stored_revolutions(data)
    assert max(surface.distance(_place(0.2 * k, 0.1 * k)) for k in range(10)) < 1e-9


def _patch() -> tuple[list, FaceGroup]:
    vertices = [_place(0.4 * a, 0.25 * b) for a in range(5) for b in range(5)]
    corners = [5 * a + b for a in range(4) for b in range(4)]
    triangles = [t for c in corners for t in ((c, c + 5, c + 6), (c, c + 6, c + 1))]
    return vertices, FaceGroup(0, 0, tuple(triangles), "record")


def test_a_face_takes_it_only_with_every_vertex_on_it() -> None:
    walls = rev.read_stored_revolutions(_store(_body(0.0, 2.0)))
    vertices, group = _patch()
    found = match_stored_surface(vertices, group, walls, tol_mm=1e-3)
    assert found.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert found.provenance == "decoded"
    vertices, group = _patch()
    vertices[12] = tuple(c + 0.004 for c in vertices[12])
    assert match_stored_surface(vertices, group, walls, tol_mm=1e-3) is None
