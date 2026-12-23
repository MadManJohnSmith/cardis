"""The extrusions that the file stores, as exact surfaces of the STEP (#861, dyn-907).

The wall of every test is the curve ``y = 1 - x ** 4`` along z.  A spline of
degree 5 has it with no error, so the right answer does not come from a record.
"""

from __future__ import annotations

import importlib.util
import math
import struct
import sys
from pathlib import Path

import fixtures_gen as gen
import pytest

from catpart.brep import stored_extrusions as ext
from catpart.brep.exact_types import FaceGroup
from catpart.brep.spline_geometry import surface_evaluate
from catpart.brep.stored_surfaces import match_stored_surface
from catpart.geometry import e5_planar

ROOT = Path(__file__).resolve().parents[1]
UP = (0.0, 0.0, 1.0)
KNOTS = (-1.0, 0.0, 1.0)
HEIGHT = 2.0
AXES = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
SWEEP = (*UP, 0.0, HEIGHT, 1.0, 0.0, 0.0, KNOTS[-1] - KNOTS[0])


def _script(name: str):
    if name not in sys.modules:
        path = ROOT / "scripts" / "triage" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _doubles(*values: float) -> bytes:
    return struct.pack(f"<{len(values)}d", *values)


def _place(x: float) -> tuple[float, float, float]:
    return (x, 1.0 - x**4, 0.0)


def _jets(width: int) -> tuple[list[float], list[float]]:
    """Values with first derivatives, and second derivatives, one row an axis."""
    rows = (
        (lambda x: x, lambda x: 1.0 - x**4, lambda x: 0.0),
        (lambda x: 1.0, lambda x: -4.0 * x**3, lambda x: 0.0),
        (lambda x: 0.0, lambda x: -12.0 * x**2, lambda x: 0.0),
    )
    first, second, third = ([f(x) for f in row[:width] for x in KNOTS] for row in rows)
    return [*first, *second], third


def _e5(record_id: int, record_class: int, payload: bytes) -> bytes:
    head = struct.pack("<HII", record_class, len(payload), record_id)
    return b"\xe5\x0d\x03" + head + payload


def _frame(token: int, record_class: int, payload: bytes) -> bytes:
    if len(payload) < 256:
        head = bytes((0xB2, 0x03, record_class, len(payload)))
    else:
        head = bytes((0xA5, 0x03, record_class)) + struct.pack("<I", len(payload))
    return head + bytes((token,)) + payload


def _part(records: bytes) -> bytes:
    return gen.build_catpart(
        header_dword=0x0000_0100,
        payload=gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + bytes(40)
        + records
        + bytes(40),
        pad_before_table=0x600,
    )


def _e5_part() -> bytes:
    flat, bend = _jets(3)
    curve = (
        struct.pack("<5I", 5, 0, 0, 3, 0)
        + _doubles(*KNOTS)
        + struct.pack("<3IH", 6, 3, 6, 3)
        + _doubles(*flat)
        + struct.pack("<H", 1)
        + _doubles(*bend)
        + bytes(16)
    )
    return _part(
        _e5(9, e5_planar.EXTRUSION, b"\x81\x87" + _doubles(*SWEEP) + bytes(8))
        + _e5(7, 0x78, curve)
        # A run of the store has eight records or more.
        + b"".join(_e5(20 + k, 0x01, b"\x80") for k in range(8))
    )


def _framed_part(*, by_id: bool, plane: bytes | None = None) -> bytes:
    """Four records in a row; the references are ids, or say how far back."""
    flat, bend = _jets(3 if by_id else 2)
    if by_id:
        # A packed integer v is the byte 4 v + 1.
        lane = bytes(4 * v + 1 for v in (5, 0, 0, 3, 0))
        counts = bytes(4 * v + 1 for v in (6, 3, 6))
        curve = b"\x80" + lane + _doubles(*KNOTS) + counts + b"\1"
        curve += _doubles(*flat) + b"\1" + _doubles(*bend) + bytes(17)
        return _part(
            _frame(1, 0x27, bytes(30))
            + _frame(2, 0x15, curve)
            + _frame(3, 0x24, b"\x81\x82" + bytes(20))
            + _frame(4, 0x2C, b"\x81\x83" + _doubles(*SWEEP) + bytes(2))
        )
    back = b"\x05"  # one record back: 4 * 1 + 1
    # The zeros of both axes are left out, and so are the limits.
    plane = plane or _doubles(0.0, 0.0, 0.0) + bytes((0xEE,)) + _doubles(1.0, 1.0)
    curve = back + struct.pack("<2I", 5, 3) + b"\4" + _doubles(*KNOTS) + b"\1" + bytes(4)
    curve += _doubles(*flat) + bytes(2) + _doubles(*bend) + bytes(18)
    return _part(
        _frame(1, 0x27, plane)
        + _frame(2, 0x20, curve)
        + _frame(3, 0x24, back + bytes(20))
        + _frame(4, 0x2C, back + _doubles(*SWEEP) + bytes(8))
    )


FORMS = {
    "e5": _e5_part,
    "ids": lambda: _framed_part(by_id=True),
    "counted": lambda: _framed_part(by_id=False),
}


@pytest.mark.parametrize("form", FORMS)
def test_each_form_of_the_records_gives_the_same_wall(form: str) -> None:
    (wall,) = ext.read_stored_extrusions(FORMS[form]())
    assert wall.entity == "B_SPLINE_SURFACE_WITH_KNOTS"
    for k in range(21):
        x = -1.0 + 0.1 * k
        for height in (0.0, 0.7, HEIGHT):
            place = (*_place(x)[:2], height)
            point = surface_evaluate(wall.params, height / HEIGHT, x)
            assert math.dist(point, place) < 1e-12
            assert wall.distance(place) < 1e-9


@pytest.mark.parametrize(
    "plane",
    [
        _doubles(0.0, 0.0, 0.0) + b"\xfe" + _doubles(1.0),  # an axis with no length
        _doubles(0.0, 0.0, 0.0) + b"\xee" + _doubles(1.0),  # one number too few
        _doubles(0.0, 0.0, 0.0) + b"\xee" + _doubles(1.0, 0.5),
        _doubles(0.0, 0.0, 0.0) + b"\xae" + _doubles(1.0, 1.0),  # bit 6 is not set
    ],
)
def test_a_plane_that_does_not_close_drops_the_extrusion(plane: bytes) -> None:
    assert ext.read_stored_extrusions(_framed_part(by_id=False, plane=plane)) == ()


@pytest.mark.parametrize(
    ("index", "value"), [(2, 0.9), (3, 5.0), (4, math.nan), (5, 2.0)]
)
def test_numbers_that_break_the_law_of_an_extrusion(index: int, value: float) -> None:
    profile = ext.Profile(1, (0.0, 1.0), (2, 2), ((0.0,) * 3, (1.0, 0.0, 0.0)))
    values = list(SWEEP)
    assert ext._swept(values, profile) is not None
    values[index] = value
    assert ext._swept(values, profile) is None


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (b"\x05", (-1, 1)),
        (b"\x0b", (3, 1)),
        (b"\x04\x50", (-80, 2)),
        (b"\x08\x01\x02", (-513, 3)),
        (b"\x08\x01", None),
        (b"\x02", None),
        (b"", None),
    ],
)
def test_a_reference_counts_records(body: bytes, expected) -> None:
    assert ext._step(body, 0) == expected


def test_an_ellipse_keeps_its_tilt_apart_from_its_first_angle() -> None:
    a, b, tilt, first, last = 3.0, 1.0, 0.4, 0.2, 4.9
    size = math.hypot(a, b)
    body = _doubles(5.0, 6.0) + struct.pack("<2I", 1, 1)
    body += _doubles(a, b, tilt, first * size, last * size, 1.0)
    degree, knots, counts, poles, weights = ext._ellipse(body)
    flat = tuple((u, v, 0.0) for u, v in poles)
    curve = ext.Profile(degree, knots, counts, flat, weights)
    for end, angle in ((knots[0], first), (knots[-1], last)):
        along, across = a * math.cos(angle), b * math.sin(angle)
        x = 5.0 + along * math.cos(tilt) - across * math.sin(tilt)
        y = 6.0 + along * math.sin(tilt) + across * math.cos(tilt)
        assert curve.at(end)[0] == pytest.approx((x, y, 0.0))
    for k in range(50):
        x, y, _ = curve.at(knots[0] + (knots[-1] - knots[0]) * k / 49.0)[0]
        along = (x - 5.0) * math.cos(tilt) + (y - 6.0) * math.sin(tilt)
        across = (y - 6.0) * math.cos(tilt) - (x - 5.0) * math.sin(tilt)
        assert math.hypot(along / a, across / b) == pytest.approx(1.0)


def test_more_knots_do_not_change_the_curve() -> None:
    narrow = ext.Profile(
        2, (0.0, 1.0), (3, 3), ((0.0, 0.0, 0.0), (0.5, 9.0, 0.0), (1.0, 0.0, 0.0)), None
    )
    more = narrow.with_short_spans()
    assert len(more.knots) > 4
    assert all(more._turn(a, b) <= ext._MAX_TURN for a, b in zip(more.knots, more.knots[1:]))
    for k in range(101):
        assert math.dist(more.at(k / 100.0)[0], narrow.at(k / 100.0)[0]) < 1e-12


def test_a_cusp_does_not_take_knots_for_ever() -> None:
    cusp = ext.Profile(
        3,
        (0.0, 1.0),
        (4, 4),
        ((0.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0), (1.0, 0.0, 0.0)),
    )
    assert len(cusp.with_short_spans().knots) < 60


def _prism(steps: int = 12):
    """The solid under the curve: the wall, the bottom and two flat ends."""
    ring = [_place(-1.0 + 2.0 * k / steps) for k in range(steps + 1)]
    n = len(ring)
    vertices = [(x, y, z) for z in (0.0, HEIGHT) for x, y, _ in ring]
    wall = [
        triangle
        for k in range(steps)
        for triangle in ((k + 1, k, n + k), (k + 1, n + k, n + k + 1))
    ]
    bottom = [(0, steps, n + steps), (0, n + steps, n)]
    # From the first point, over the convex curve.
    low = [(0, k, k + 1) for k in range(1, steps)]
    high = [(n + a, n + c, n + b) for a, b, c in low]
    groups = [
        FaceGroup(index, 0, tuple(triangles), "record")
        for index, triangles in enumerate((wall, bottom, low, high))
    ]
    return vertices, [t for group in groups for t in group.triangles], groups


def test_a_face_takes_the_wall_only_with_every_vertex_on_it() -> None:
    walls = ext.read_stored_extrusions(_e5_part())
    vertices, _triangles, groups = _prism()
    surface = match_stored_surface(vertices, groups[0], walls, tol_mm=1e-3)
    assert surface.provenance == "decoded"
    assert surface.max_mm < 1e-9
    vertices, _triangles, groups = _prism()
    vertices[5] = tuple(c + 0.004 for c in vertices[5])
    assert match_stored_surface(vertices, groups[0], walls, tol_mm=1e-3) is None


def _emit():
    vertices, triangles, groups = _prism()
    export, _ = _script("exact_step_emitter")._emit_from_groups(
        vertices,
        triangles,
        groups,
        stored_surfaces=ext.read_stored_extrusions(_e5_part()),
    )
    return export, vertices, triangles


def test_the_edges_of_the_wall_are_its_own_lines() -> None:
    export, _vertices, _triangles = _emit()
    assert export.refusal is None
    text = export.step_text
    assert text.count("ADVANCED_FACE") == 4
    # The bottom has two edges with the flat ends.  The wall has the profile
    # twice, and the two straight lines at the ends of the profile.
    assert text.count("=LINE(") == 2
    assert text.count("B_SPLINE_CURVE_WITH_KNOTS('',5,") == 2
    assert text.count("B_SPLINE_CURVE_WITH_KNOTS('',1,") == 2


def test_the_wall_passes_the_official_rules_in_occt(tmp_path: Path) -> None:
    validate = _script("exact_step_validate")
    try:
        validate._resolve_occ_python(None)
    except RuntimeError:
        pytest.skip("OCCT venv not installed")
    export, vertices, triangles = _emit()
    step = tmp_path / "wall.step"
    step.write_text(export.step_text, encoding="utf-8")
    with validate.PersistentOCCTValidator() as validator:
        report = validate.validate_exact_step(
            validator, step, vertices=vertices, triangles=triangles, chord_tol=0.05
        )
    assert report.ok, report
