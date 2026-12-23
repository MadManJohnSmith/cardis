"""The stored tori whose tube crosses their own axis (#1253, dyn-923)."""

from __future__ import annotations

import math
import struct

import pytest

from catpart.brep import stored_spindles, stored_surfaces
from catpart.brep.exact_solid import (
    _spline_surface_derivatives,
    _spline_surface_evaluate,
)
from catpart.brep.exact_types import FaceGroup, validate_surface_params
from catpart.geometry import e5_planar

ORIGIN = (1.0, 2.0, 3.0)
FRAME = (0.0, 1.0, 0.0, 0.0, 0.0, 1.0)
LEFT = (0.0, 0.0, 1.0, 0.0, 1.0, 0.0)
AXIS = (1.0, 0.0, 0.0)
MAJOR, MINOR = 1.0, 1.5
#: Where the tube meets the axis.
LOBE = math.acos(-MAJOR / MINOR)


def _payload(
    around=(0.3, 2.9), along=(-1.0, 1.2), frame=FRAME, major=MAJOR, minor=MINOR
) -> bytes:
    turn = (0.0, 2.0 * math.pi)
    tail = (*around, *turn, *along, -LOBE, LOBE, major, minor, 0.0)
    return b"\x80" + struct.pack("<25d", *ORIGIN, *frame, *AXIS, major, minor, *tail)


def _read(monkeypatch, *payloads: bytes) -> tuple[stored_spindles.StoredSpindle, ...]:
    records = {n: (e5_planar.TORUS, payload) for n, payload in enumerate(payloads)}
    monkeypatch.setattr(e5_planar, "_record_index", lambda _data: records)
    return stored_spindles.read_stored_spindles(b"")


def _torus(theta: float, phi: float, frame=FRAME) -> tuple[float, ...]:
    """The law of the torus, written again."""
    ring = MAJOR + MINOR * math.cos(phi)
    across = (ring * math.cos(theta), ring * math.sin(theta))
    return tuple(
        ORIGIN[k]
        + across[0] * frame[k]
        + across[1] * frame[3 + k]
        + MINOR * math.sin(phi) * AXIS[k]
        for k in range(3)
    )


@pytest.mark.parametrize("frame", [FRAME, LEFT])
@pytest.mark.parametrize(
    "around, along",
    [((0.3, 2.9), (-1.0, 1.2)), ((5.0, 9.5), (-LOBE, LOBE)), ((0.0, 0.2), (-1.4, 0.0))],
)
def test_the_spline_is_the_torus(monkeypatch, frame, around, along) -> None:
    (spindle,) = _read(monkeypatch, _payload(around, along, frame))
    params = spindle.params
    validate_surface_params(spindle.entity, params)
    assert min(min(row) for row in params["weights"]) > 0.0
    for i in range(13):
        for j in range(13):
            u = along[0] + (along[1] - along[0]) * i / 12
            v = around[0] + (around[1] - around[0]) * j / 12
            point = _spline_surface_evaluate(params, u, v)
            offset = [point[k] - ORIGIN[k] for k in range(3)]
            height = sum(a * b for a, b in zip(offset, AXIS))
            radial = math.sqrt(max(sum(a * a for a in offset) - height**2, 0.0))
            assert math.hypot(radial - MAJOR, height) == pytest.approx(MINOR, abs=1e-12)
            assert spindle.distance(point) == pytest.approx(0.0, abs=1e-9)
    # The corners are at the limits of the record, in its own frame.
    for u in along:
        for v in around:
            corner = _torus(v, u, frame)
            assert math.dist(_spline_surface_evaluate(params, u, v), corner) < 1e-12


@pytest.mark.parametrize("frame", [FRAME, LEFT])
def test_the_normal_is_the_one_of_the_spline(monkeypatch, frame) -> None:
    (spindle,) = _read(monkeypatch, _payload(frame=frame))
    du, dv = _spline_surface_derivatives(spindle.params, 0.4, 1.7)
    cross = [du[k - 2] * dv[k - 1] - du[k - 1] * dv[k - 2] for k in range(3)]
    size = math.hypot(*cross)
    normal = spindle.normal(_spline_surface_evaluate(spindle.params, 0.4, 1.7))
    assert normal == pytest.approx([value / size for value in cross])


@pytest.mark.parametrize("turns", [-1, 1, 2])
def test_the_limits_along_the_tube_can_be_some_turns_away(monkeypatch, turns: int) -> None:
    shift = 2.0 * math.pi * turns
    found = _read(monkeypatch, _payload(along=(-1.0 + shift, 1.2 + shift)))
    assert found[0].along == pytest.approx((-1.0, 1.2))


@pytest.mark.parametrize(
    "change",
    [
        {"major": 2.0},  # a ring torus, which the writer has already
        {"along": (-LOBE - 0.1, 0.0)},  # past the axis, on the inner side
        {"along": (1.0, 1.0)},
        {"around": (0.0, 7.0)},
        {"around": (2.0, 1.0)},
    ],
)
def test_another_torus_is_refused(monkeypatch, change: dict) -> None:
    assert _read(monkeypatch, _payload(**change)) == ()


def _face(around: tuple[float, float], along: tuple[float, float]):
    """A mesh of a piece of the torus, in steps of about 0.1 rad."""
    columns, rows = 20, 12
    vertices = [
        _torus(
            around[0] + (around[1] - around[0]) * column / columns,
            along[0] + (along[1] - along[0]) * row / rows,
        )
        for row in range(rows + 1)
        for column in range(columns + 1)
    ]
    triangles = []
    for row in range(rows):
        for column in range(columns):
            a = row * (columns + 1) + column
            b, c, d = a + 1, a + columns + 1, a + columns + 2
            triangles += [(a, b, d), (a, d, c)]
    group = FaceGroup(
        face_id=1, component_id=0, triangles=tuple(triangles), provenance="record"
    )
    return vertices, group


def test_a_face_takes_the_record_with_its_own_limits(monkeypatch) -> None:
    """Two records of one torus: the face is on both, and in one."""
    spindles = _read(
        monkeypatch, _payload(around=(3.0, 5.0)), _payload(around=(0.0, 2.0))
    )
    vertices, group = _face((0.2, 1.8), (-0.9, 1.1))
    surface = stored_surfaces.match_stored_surface(vertices, group, spindles, tol_mm=1e-3)
    assert surface is not None
    assert surface.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    assert surface.provenance == "decoded"
    assert surface.params["v_knots"] == (0.0, 2.0)


@pytest.mark.parametrize("start", [0.4, 3.9, 6.0])
def test_half_of_a_whole_turn_gets_its_own_limits(monkeypatch, start: float) -> None:
    turn = (0.7, 0.7 + 2.0 * math.pi)
    spindles = _read(monkeypatch, _payload(around=turn))
    vertices, group = _face((start, start + math.pi), (-0.9, 1.1))
    surface = stored_surfaces.match_stored_surface(vertices, group, spindles, tol_mm=1e-3)
    assert surface is not None
    low, high = surface.params["v_knots"]
    assert high - low == pytest.approx(math.pi)
    assert math.remainder(low - start, 2.0 * math.pi) == pytest.approx(0.0, abs=1e-9)


def test_a_face_of_a_whole_turn_gets_no_patch(monkeypatch) -> None:
    """The widest gap is only the step of the mesh, so it is not an end of the face."""
    turn = (0.7, 0.7 + 2.0 * math.pi)
    spindles = _read(monkeypatch, _payload(around=turn))
    vertices, group = _face((0.1, 0.1 + 1.9 * math.pi), (-0.9, 1.1))
    assert stored_surfaces.match_stored_surface(vertices, group, spindles, tol_mm=1e-3) is None


def test_a_whole_tube_is_refused(monkeypatch) -> None:
    """With equal radii the tube only touches the axis, and its lobe is a whole turn."""
    along = (-math.pi, math.pi)
    assert _read(monkeypatch, _payload(along=along, major=1.5, minor=1.5)) == ()
