#!/usr/bin/env python3
"""dyn-913 (#1232): is there a parabola or a hyperbola record in the stored B-rep?

``--measure CORPUS_ROOT`` reads the Dev parts of the manifest that are there and
writes, in ``docs/evidence/data``:

* ``dyn-913-curve-classes.csv``: every curve class, in E5 and in framed records;
* ``dyn-913-functions.csv``: what the function curves (E5 ``0x9b``, framed ``0x1d``) hold;
* ``dyn-913-sections.csv``: the plane-cone curves, by kind of section and class;
* ``dyn-913-splines.csv``: one row per different shape of a spline on the plane of a section;
* ``dyn-913-parts.csv``: the parts with a plane-cone curve;
* ``dyn-913-conics-claims.csv``: the claims, in the form that ``l3.py`` reads.

Without options it writes the tables of the note.  ``--check`` compares the
tables and adds the CSVs up again, without the corpus.  ``--selftest`` plants a
hyperbola and a record of each class that Dev does not have, and finds them.
"""

from __future__ import annotations

import argparse
import bisect
import collections
import csv
import io
import math
import re
import struct
import sys
from collections.abc import Callable
from fractions import Fraction
from functools import partial
from multiprocessing import Pool
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts/triage")]

import build_dyn912_stored_profiles as dyn912  # noqa: E402
import probe_bulk_stream as bulk  # noqa: E402

from catpart.brep import stored_profiles as sp  # noqa: E402
from catpart.geometry import e5_planar, grid  # noqa: E402

MANIFEST = ROOT / "manifests/corpus-manifest.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-913-conics.md"
DATA = ROOT / "docs/evidence/data"
FIELDS = {
    "curve-classes": (
        "form",
        "class",
        "place",
        "reading",
        "conic",
        "records",
        "parts",
        "in_edge_curves",
        "law_cases",
        "law_hold",
    ),
    "functions": ("form", "surface", "functions", "records", "parts", "square_terms"),
    "sections": (
        "form",
        "section",
        "plane_class",
        "cone_class",
        "pairs",
        "parts",
        "measured",
        "on_cone",
        "max_to_cone_mm",
    ),
    "splines": (
        "section",
        "pairs",
        "splines",
        "parts",
        "semi_angle_deg",
        "above_limit_deg",
        "knots",
        "own_cone_mm",
        "chord_mm",
        "other_cone_mm",
        "eccentricity",
        "fitted_eccentricity",
        "example",
    ),
    "parts": (
        "sha12",
        "form",
        "line",
        "circle",
        "ellipse",
        "parabola",
        "hyperbola",
        "point",
        "not_read",
    ),
    "conics-claims": (
        "claim",
        "construct",
        "statement",
        "scope",
        "observations",
        "passes",
        "rate",
        "label",
        "note",
    ),
}
PATHS = {name: DATA / f"dyn-913-{name}.csv" for name in FIELDS}

E5, FRAMED = "E5", "framed"
#: The framed runs without ids, whose references are steps (dyn-912).
SHORT = "framed, no ids"
#: The numbers of the curve classes: the 3D curves, then the ones on a surface.
RANGES = {E5: range(0x64, 0xAB), FRAMED: range(0x0E, 0x22)}
#: E5 class, framed class, place, reading, and whether it is a conic.
CURVES = (
    (0x64, 0x0E, "3D", "line", ""),
    (0x65, 0x0F, "3D", "circle", "circle"),
    (0x69, 0x13, "3D", "helix", ""),
    (0x6E, 0x14, "3D", "another curve moved by a distance", ""),
    (0x78, 0x15, "3D", "spline of degree 5", ""),
    (0x82, 0x16, "3D", "B-spline", ""),
    (0x96, 0x18, "surface", "line", ""),
    (0x97, 0x19, "surface", "circle", "circle"),
    (0x98, 0x1A, "surface", "ellipse", "ellipse"),
    (0x9B, 0x1D, "surface", "one function for each coordinate", ""),
    (0xA0, 0x20, "surface", "spline of degree 5", ""),
    (0xAA, 0x21, "surface", "B-spline", ""),
)
#: Numbers next to the circle and the ellipse that no record uses, with their place.
FREE = {
    E5: {0x66: "3D", 0x67: "3D", 0x68: "3D", 0x99: "surface", 0x9A: "surface"},
    FRAMED: {0x10: "3D", 0x11: "3D", 0x12: "3D", 0x1B: "surface", 0x1C: "surface"},
}
PLANE, CONE = e5_planar.PLANE, e5_planar.CONE
CURVE_RECORDS = (e5_planar.CURVE, e5_planar.CIRCLE_CURVE, e5_planar.COMPOSITE_CURVE)
#: Framed class -> its E5 twin, for the records that an edge needs.
TWINS = (
    {framed: e5 for e5, framed, *_rest in CURVES}
    | dict(zip(FREE[FRAMED], FREE[E5]))
    | {
        0x23: e5_planar.CIRCLE_CURVE,
        0x24: e5_planar.CURVE,
        0x25: e5_planar.COMPOSITE_CURVE,
        0x27: PLANE,
        0x29: CONE,
    }
)
ON_SURFACE = range(0x96, 0xAB)
SPLINE, FUNCTIONS, LINE = 0xA0, 0x9B, 0x96
SECTIONS = ("line", "circle", "ellipse", "parabola", "hyperbola", "point", "not_read")

#: Two angles, or a plane and an apex, nearer than this are the same.
ANGLE_TOL = 1e-9
APEX_TOL_MM = 1e-6
ON_CONE_MM = 1e-5
#: Where a spline is measured inside each space between knots.
INSIDE = (0.21, 0.5, 0.83)

Vec = tuple[float, ...]
Records = dict[int, tuple[int, bytes]]


def dot(a: Vec, b: Vec) -> float:
    return sum(x * y for x, y in zip(a, b))


def cross(a: Vec, b: Vec) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def references(payload: bytes) -> tuple[list[int], bytes] | None:
    """The reference list of a record and the bytes after it.

    A tag of 0x80 or more is the id.  Else its bits 0x08, 0x10, 0x20 and 0x40
    say which of the four bytes of the id follow.
    """
    if not payload or payload[0] < 0x80:
        return None
    refs, offset = [], 1
    for _ in range(payload[0] - 0x80):
        parsed = _token(payload, offset)
        if parsed is None:
            return None
        value, offset = parsed
        refs.append(value)
    return refs, payload[offset:]


def _token(payload: bytes, offset: int) -> tuple[int, int] | None:
    if offset >= len(payload):
        return None
    tag = payload[offset]
    offset += 1
    if tag >= 0x80:
        return tag - 0x80, offset
    shifts = [shift for bit, shift in ((8, 0), (16, 8), (32, 16), (64, 24)) if tag & bit]
    if tag & ~0x78 or not shifts or offset + len(shifts) > len(payload):
        return None
    value = sum(payload[offset + i] << shift for i, shift in enumerate(shifts))
    return value, offset + len(shifts)


# --- the surfaces and the section ------------------------------------------


def plane_frame(payload: bytes) -> tuple[Vec, Vec, Vec] | None:
    """Origin and the two axes of a plane.

    ``_plane_basis`` reads some of the short forms.  They all follow one law:
    bits 0 to 5 of the byte after the origin say which of the six numbers of
    the two axes are zero and left out.
    """
    basis = e5_planar._plane_basis(payload)
    if basis is not None:
        return basis
    if len(payload) < 26 or payload[0] != 0x80 or payload[25] > 0x3F:
        return None
    count = 6 - payload[25].bit_count()
    if len(payload) != 26 + 8 * count + 48:
        return None
    stored = iter(struct.unpack_from(f"<{count}d", payload, 26))
    axes = [0.0 if payload[25] >> bit & 1 else next(stored) for bit in range(6)]
    u_axis, v_axis = tuple(axes[:3]), tuple(axes[3:])
    if any(
        not abs(value) <= 1e-9
        for value in (dot(u_axis, u_axis) - 1, dot(v_axis, v_axis) - 1, dot(u_axis, v_axis))
    ):
        return None
    return struct.unpack_from("<3d", payload, 1), u_axis, v_axis


def cone_frame(payload: bytes) -> tuple[Vec, Vec, float] | None:
    """Apex, axis and semi-angle of a cone.

    The stored angle goes from the plane across the axis to the wall, so the
    semi-angle is the rest of the right angle.
    """
    if len(payload) == 184:
        payload = b"\x80" + payload
    if len(payload) != 185 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<14d", payload, 1)
    origin, axis, stored, radius = values[:3], values[9:12], values[12], values[13]
    if not all(map(math.isfinite, values)) or not 0 < stored < math.pi / 2 or radius < 0:
        return None
    if not abs(dot(axis, axis) - 1) <= 1e-9:
        return None
    back = radius * math.tan(stored)
    return tuple(origin[i] - back * axis[i] for i in range(3)), axis, math.pi / 2 - stored


def to_cone(cone: tuple[Vec, Vec, float], point: Vec) -> float:
    """Distance from a point to the wall of the cone (both sides of the apex)."""
    apex, axis, angle = cone
    offset = tuple(point[i] - apex[i] for i in range(3))
    height = dot(offset, axis)
    across = math.sqrt(max(0.0, dot(offset, offset) - height * height))
    return abs(across - abs(height) * math.tan(angle)) * math.cos(angle)


def above_limit(normal: Vec, cone: tuple[Vec, Vec, float]) -> float:
    """The angle between the plane and the axis, less the semi-angle."""
    return math.asin(min(1.0, abs(dot(normal, cone[1])))) - cone[2]


def classify(origin: Vec, normal: Vec, cone: tuple[Vec, Vec, float]) -> str:
    """The section of a cone by a plane, from their positions alone."""
    gap = above_limit(normal, cone)
    if abs(dot(tuple(cone[0][i] - origin[i] for i in range(3)), normal)) <= APEX_TOL_MM:
        return "point" if gap > ANGLE_TOL else "line"
    if math.hypot(*cross(normal, cone[1])) <= ANGLE_TOL:
        return "circle"
    if abs(gap) <= ANGLE_TOL:
        return "parabola"
    return "ellipse" if gap > 0 else "hyperbola"


# --- the curves -------------------------------------------------------------


def spline(tail: bytes) -> tuple[Vec, Vec, Vec, int] | None:
    """Knots, values and second derivatives of an E5 ``0xa0`` record.

    The layout of ``e5_planar._spline_a0``, and the last two numbers can be a
    part of the knot range (dyn-820).
    """
    if len(tail) < 42 or struct.unpack_from("<3I", tail) != (5, 0, 0):
        return None
    count = struct.unpack_from("<I", tail, 12)[0]
    if count < 2 or len(tail) != 42 + 60 * count:
        return None
    knots = (0.0, *struct.unpack_from(f"<{count - 1}d", tail, 28))
    start = 24 + 12 * count
    values = struct.unpack_from(f"<{4 * count}d", tail, start)
    second = struct.unpack_from(f"<{2 * count}d", tail, start + 32 * count + 2)
    if not all(map(math.isfinite, (*knots, *values, *second))):
        return None
    if any(a >= b for a, b in zip(knots, knots[1:])):
        return None
    return knots, values, second, count


def spline_uv(curve: tuple[Vec, Vec, Vec, int], parameter: float) -> Vec:
    knots, values, second, count = curve
    index = min(max(bisect.bisect_right(knots, parameter) - 1, 0), count - 2)
    step = knots[index + 1] - knots[index]
    fraction = (parameter - knots[index]) / step
    point = []
    for axis in (0, 1):
        place, slope, bend = axis * count + index, (2 + axis) * count + index, axis * count + index
        coefficients = e5_planar._quintic_coeffs(
            *values[place : place + 2], *values[slope : slope + 2], *second[bend : bend + 2], step
        )
        value = 0.0
        for coefficient in reversed(coefficients):
            value = value * fraction + coefficient
        point.append(value)
    return tuple(point)


def fitted_eccentricity(points: list[Vec]) -> float | None:
    """Eccentricity of the one conic through five points of a plane.

    Under 1 an ellipse, 1 a parabola, over 1 a hyperbola.  The elimination is
    exact, so the only error is the one of the points.
    """
    low = [min(p[axis] for p in points) for axis in (0, 1)]
    size = max(math.dist(p, q) for p in points for q in points)
    if not size > 0:
        return None
    rows = []
    for point in points:
        x, y = (Fraction((point[axis] - low[axis]) / size) for axis in (0, 1))
        rows.append([x * x, x * y, y * y, x, y, Fraction(1)])
    pivots: list[int] = []
    for column in range(6):
        row = len(pivots)
        pivot = next((i for i in range(row, 5) if rows[i][column]), None)
        if pivot is None:
            continue
        rows[row], rows[pivot] = rows[pivot], rows[row]
        head = rows[row][column]
        rows[row] = [value / head for value in rows[row]]
        for i in range(5):
            if i != row and rows[i][column]:
                factor = rows[i][column]
                rows[i] = [a - factor * b for a, b in zip(rows[i], rows[row])]
        pivots.append(column)
        if len(pivots) == 5:
            break
    if len(pivots) != 5:
        return None
    free = next(column for column in range(6) if column not in pivots)
    solution = [Fraction(0)] * 6
    solution[free] = Fraction(1)
    for row, column in enumerate(pivots):
        solution[column] = -rows[row][free]
    a, b, c, d, e, f = solution
    # The two ends of the quadratic part, and the sign that says which is which.
    scale = max(map(abs, (a, b, c, d, e, f)))
    a, b, c, d, e, f = (float(value / scale) for value in (a, b, c, d, e, f))
    spread = math.hypot(a - c, b)
    whole = (
        a * (c * f - e * e / 4) - b / 2 * (b / 2 * f - e * d / 4) + d / 2 * (b * e / 4 - c * d / 2)
    )
    way = 1.0 if whole < 0 else -1.0
    base = way * (a + c) + spread
    return math.sqrt(2 * spread / base) if base > 0 else None


# --- the function curves ----------------------------------------------------


def functions(tail: bytes) -> list[tuple] | None:
    """The functions of an E5 ``0x9b`` or framed ``0x1d`` record, or None.

    After four limits there is one function for each coordinate: a tag, of two
    bytes or of one (four times the tag and one more), and its numbers.  The
    framed form can have 0x41 before the tag, which says nothing here, or 0x2d:
    then a second function follows, and the first one takes its value.

    * 1, polynomial: a count, then the constant, the slopes and a last number;
    * 2, cosine: amplitude, phase, rate, constant;
    * 3, one cosine over another cosine;
    * 4, a sum of functions: a count, one factor for each and a constant;
    * 7, five numbers (r, b, c, d, 0).
    """
    offset, found = 32, []
    while offset < len(tail):
        parsed = _function(tail, offset)
        if parsed is None:
            return None
        function, offset = parsed
        found.append(function)
    return found if len(found) == 2 else None


def _numbers(tail: bytes, offset: int, count: int) -> tuple[Vec, int] | None:
    end = offset + 8 * count
    if end > len(tail):
        return None
    values = struct.unpack_from(f"<{count}d", tail, offset)
    return (values, end) if all(map(math.isfinite, values)) else None


def _function(tail: bytes, offset: int) -> tuple[tuple, int] | None:
    if tail[offset : offset + 1] == b"\x2d":
        outer = _function(tail, offset + 1)
        inner = outer and _function(tail, outer[1])
        return inner and (("chain", outer[0], inner[0]), inner[1])
    if tail[offset : offset + 1] == b"\x41":
        offset += 1
    if offset + 2 > len(tail):
        return None
    if tail[offset] & 3 == 1 and tail[offset] > 1:
        tag, offset = tail[offset] >> 2, offset + 1
    else:
        tag, offset = struct.unpack_from("<H", tail, offset)[0], offset + 2
    if tag in (1, 4):
        if offset + 4 > len(tail):
            return None
        if tail[offset] >= 0x80:
            count, offset = tail[offset] - 0x80, offset + 1
        else:
            count, offset = struct.unpack_from("<I", tail, offset)[0], offset + 4
        if (
            not 1 <= count <= 16
            or (parsed := _numbers(tail, offset, count + (2 if tag == 1 else 1))) is None
        ):
            return None
        values, offset = parsed
        if tag == 1:
            return ("polynomial", count, *values), offset
        parts = []
        for _ in range(count):
            if (inner := _function(tail, offset)) is None:
                return None
            parts.append(inner[0])
            offset = inner[1]
        return ("sum", values, tuple(parts)), offset
    if tag == 3:
        above, below = _function(tail, offset), None
        if above is not None and above[0][0] == "cosine":
            below = _function(tail, above[1])
        if below is None or below[0][0] != "cosine":
            return None
        return ("quotient", above[0][1:], below[0][1:]), below[1]
    name, count = {2: ("cosine", 4), 7: ("ball", 5)}.get(tag, ("", 0))
    if not name or (parsed := _numbers(tail, offset, count)) is None:
        return None
    return (name, *parsed[0]), parsed[1]


def signature(function: tuple) -> str:
    if function[0] == "polynomial":
        return f"polynomial of degree {function[1]}"
    if function[0] == "sum":
        return "sum(" + " + ".join(map(signature, function[2])) + ")"
    if function[0] == "chain":
        return f"{signature(function[1])} of {signature(function[2])}"
    return function[0]


def square_terms(function: tuple) -> int:
    """How many polynomials go past the first degree: a parabola would."""
    if function[0] == "polynomial":
        return int(function[1] > 1 or function[-1] != 0.0)
    if function[0] == "sum":
        return sum(map(square_terms, function[2]))
    if function[0] == "chain":
        return sum(map(square_terms, function[1:]))
    return 0


def split_form(payload: bytes) -> tuple[list[int], bytes] | None:
    """The one surface of a curve on a surface, and the rest.

    A framed record can have the id with no list: ``4 * id + 1`` in one byte, or
    a byte of 4, 8 or 12 and then one, two or three bytes of the id.
    """
    parts = references(payload)
    if parts is not None and len(parts[0]) == 1:
        return parts
    if payload and payload[0] & 3 == 1 and payload[0] != 0x81:
        return [payload[0] >> 2], payload[1:]
    if payload and payload[0] in (4, 8, 12) and len(payload) > 4:
        end = 1 + payload[0] // 4
        return [int.from_bytes(payload[1:end], "little")], payload[end:]
    return None


# --- one law for each class: a record of another curve would break it --------


def unit(vector: Vec) -> bool:
    return abs(dot(vector, vector) - 1) <= 1e-9


def turn(radius: float, low: float, high: float) -> bool:
    """Limits in arc length, at most one turn apart."""
    return radius > 0 and 0 < high - low <= 2 * math.pi * radius * (1 + 1e-9)


def line_law(payload: bytes) -> bool:
    """A point, a unit direction, 1 and two limits."""
    return len(payload) in (72, 73) and unit(struct.unpack_from("<3d", payload[-72:], 24))


def flat_line_law(payload: bytes) -> bool:
    """A point and a unit direction on the surface."""
    parts = split_form(payload)
    line = parts and e5_planar._pcurve96_coeffs(b"\x80" + parts[1])
    return bool(line) and unit(line[2:4])


def flat_circle_law(payload: bytes) -> bool:
    """A centre, one radius, two limits in arc length and 1."""
    parts = split_form(payload)
    if parts is None or len(parts[1]) not in (56, 64):
        return False
    radius, low, high, one = struct.unpack_from("<4d", parts[1], 24)
    return abs(one - 1) <= 1e-9 and turn(radius, low, high)


def ellipse_law(payload: bytes) -> bool:
    """A centre, two semi-axes a and b, and limits where a turn is 2 pi hypot(a, b)."""
    parts = split_form(payload)
    if parts is None or len(parts[1]) not in (72, 74, 80):
        return False
    first, second, _start, low, high, one = struct.unpack_from(
        "<6d", parts[1], 18 if len(parts[1]) == 74 else 24
    )
    return one == 1 and min(first, second) > 0 and turn(math.hypot(first, second), low, high)


def _count(payload: bytes, offset: int) -> tuple[int, int]:
    """A whole number: four bytes, or the short form of the framed records."""
    head = payload[offset : offset + 4]
    if len(head) == 4 and head[1:] == bytes(3):
        return head[0], offset + 4
    if head and head[0] & 3 == 1:
        return head[0] >> 2, offset + 1
    if head and head[0] in (4, 8, 12):
        end = offset + 1 + head[0] // 4
        return int.from_bytes(payload[offset + 1 : end], "little"), end
    return -1, offset


def stored_law(payload: bytes, read) -> bool:
    """The whole law of a 3D spline, by the reader of dyn-912."""
    return read(payload[payload[:1] == b"\x80" :]) is not None


def flat_spline_law(payload: bytes, hermite: bool) -> bool:
    """The degree, then the number of knots, and room for the numbers of each knot.

    This is a test of the size.  It does not read the numbers.
    """
    parts = split_form(payload)
    payload = parts[1] if parts else b""
    if payload[:2] == bytes(2):
        payload = payload[2:]
    elif payload[:1] == b"\x01" and payload[1:4] != bytes(3):
        payload = payload[1:]
    degree, offset = _count(payload, 0)
    knots = 0
    for _ in range(3):
        if knots >= 2:
            break
        knots, offset = _count(payload, offset)
    room = knots * 8 * 7 if hermite else (knots + 4) * 8
    return (degree == 5 if hermite else 1 <= degree <= 15) and knots >= 2 and len(payload) >= room


def function_law(payload: bytes) -> bool:
    """Two functions with known tags, none of them past the first degree."""
    parts = split_form(payload)
    both = parts and functions(parts[1])
    return bool(both) and not any(map(square_terms, both))


def circle_law(payload: bytes) -> bool:
    """Centre, two unit axes, radius, two limits in arc length, 1, start."""
    if len(payload) not in (112, 113):
        return False
    values = struct.unpack("<14d", payload[-112:])
    first, second = values[3:6], values[6:9]
    right = unit(first) and unit(second) and abs(dot(first, second)) <= 1e-9
    return right and values[12] == 1 and turn(*values[9:12])


def helix_law(payload: bytes) -> bool:
    """Axis point, axis, start, pitch, two limits in arc length, 0, hand.

    The turns times the pitch must be a whole number of millimetres, which the
    record does not say.
    """
    if len(payload) != 113 or payload[:5] != b"\x80\0\0\0\0":
        return False
    values = struct.unpack_from("<13d", payload, 5)
    offset = tuple(values[6 + i] - values[i] for i in range(3))
    around = math.hypot(*cross(offset, values[3:6]))
    if not unit(values[3:6]) or around <= 0:
        return False
    rise = (values[11] - values[10]) / (2 * math.pi * around) * values[9]
    return rise > 0.5 and abs(rise - round(rise)) <= 1e-6


def moved_law(payload: bytes) -> bool:
    """A curve and its two limits, a distance or zero, a unit direction, two limits."""
    if len(payload) < 66:
        return False
    head = payload[-56:]
    distance, *direction, low, high = struct.unpack_from("<6d", head, 8)
    return unit(direction) and math.isfinite(distance) and low < high


#: By E5 class.  The line and the circle on a surface have short forms in the
#: framed records, which are not read here.
LAWS = {
    0x64: line_law,
    0x65: circle_law,
    0x69: helix_law,
    0x6E: moved_law,
    0x78: partial(stored_law, read=sp.read_hermite),
    0x82: partial(stored_law, read=sp.read_bspline),
    0x96: flat_line_law,
    0x97: flat_circle_law,
    0x98: ellipse_law,
    0x9B: function_law,
    0xA0: partial(flat_spline_law, hermite=True),
    0xAA: partial(flat_spline_law, hermite=False),
}
NOT_TESTED = (0x18, 0x19)


# --- one part ---------------------------------------------------------------


def e5_records(data) -> list[tuple[int, int, bytes]]:
    """Id, class (two bytes) and payload, from the container that has them."""
    for container in ("CATPrtCont", "CATTTRSCont"):
        found = [
            (
                struct.unpack_from("<I", data, payload - grid.E5_HEADER_BYTES + 9)[0],
                record_class,
                bytes(data[payload:end]),
            )
            for low, high in grid.regions(data, container)
            for _start, payload, end, record_class in grid._records(data, low, high)
        ]
        if found:
            return found
    return []


def framed_records(data) -> list[tuple[int, int, bytes]]:
    """Token, class and payload of the framed records of ``CATPrtCont``."""
    return [
        (
            int.from_bytes(data[frame.payload - frame.width : frame.payload], "little"),
            frame.cls,
            bytes(data[frame.payload : frame.end]),
        )
        for low, high in grid.regions(data)
        for run in bulk.clusters(data, low, high)
        for frame in bulk.walk(data, run.start, run.end)[0]
    ]


def listed_ids(records: Records, number: int) -> list[int]:
    return (references(records[number][1]) or ([], b""))[0]


def surface_id(records: Records, form: int) -> int | None:
    parts = split_form(records[form][1])
    return parts and parts[0][0]


def leaves(records: Records, curve: int) -> list[int]:
    """The curves that a curve record lists, through the records inside it."""
    out, seen, left = [], {curve}, [curve]
    while left:
        for ref in listed_ids(records, left.pop()):
            if ref in records and ref not in seen:
                seen.add(ref)
                (left if records[ref][0] in CURVE_RECORDS else out).append(ref)
    return out


def plane_cone_pairs(records: Records, listed=listed_ids, under=surface_id) -> set[tuple[int, int]]:
    """The two forms of each curve that is on a plane and on a cone.

    ``listed`` gives the ids that a curve record names, and ``under`` the id of
    the surface of a form.  Only the forms that one record names itself are two
    forms of the same curve: a composite curve has the ones of its pieces too.
    """
    pairs = set()
    for number, (record_class, _payload) in records.items():
        if record_class not in CURVE_RECORDS:
            continue
        sides = collections.defaultdict(list)
        for form in listed(records, number):
            if (
                records.get(form, (0,))[0] in ON_SURFACE
                and (surface := under(records, form)) in records
            ):
                sides[records[surface][0]].append(form)
        pairs |= {(a, b) for a in sides[PLANE] for b in sides[CONE]}
    return pairs


class Flat(NamedTuple):
    """A line or a spline on a plane: ``t -> (u, v)`` between the breaks."""

    at: Callable[[float], Vec]
    breaks: Vec
    knots: int = 0  # none in a line
    tail: bytes = b""


def flat_e5(record_class: int, tail: bytes) -> Flat | None:
    """The line or the spline of an E5 record, or None for any other curve."""
    if record_class == SPLINE and (curve := spline(tail)) is not None:
        return Flat(partial(spline_uv, curve), curve[0], curve[3], tail)
    line = e5_planar._pcurve96_coeffs(b"\x80" + tail) if record_class == LINE else None
    if line is None or max(map(abs, line[4:6])) >= e5_planar.UNBOUNDED_PARAMETER:
        return None
    return Flat(lambda t: (line[0] + t * line[2], line[1] + t * line[3]), tuple(line[4:6]))


def flat_short(store: dyn912.Store, form: int) -> Flat | None:
    """The same for a record of a run without ids, over the range in use."""
    curve = dyn912.flat_curve(store, form)
    if curve is None or not curve[2][0] < curve[2][1]:
        return None
    _surface, at, (low, high), knots, _base = curve
    if knots is None:
        return Flat(at, (low, high))
    breaks = low, *(knot for knot in knots if low < knot < high), high
    return Flat(at, breaks, len(knots), store.references(form)[1])


def measure_section(frame, own, cones: list, curve: Flat | None) -> dict:
    """The section of a cone by a plane, and how far the curve on the plane is from it."""
    origin, u_axis, v_axis = frame
    normal = cross(u_axis, v_axis)
    row = {"section": classify(origin, normal, own), "to_cone": None, "spline": None}
    if curve is None:
        return row
    breaks = curve.breaks
    uv = [curve.at(a + part * (b - a)) for a, b in zip(breaks, breaks[1:]) for part in INSIDE]

    def furthest(cone, points: list[Vec]) -> float:
        return max(
            to_cone(cone, tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3)))
            for u, v in points
        )

    row["to_cone"] = furthest(own, uv)
    if not curve.knots:
        return row
    ends = [curve.at(breaks[0]), curve.at(breaks[-1])]
    parts = [math.dist(p, ends[0]) / (math.dist(*ends) or 1.0) for p in uv]
    chord = [tuple(ends[0][k] + part * (ends[1][k] - ends[0][k]) for k in (0, 1)) for part in parts]
    others = [cone for cone in cones if not same_cone(cone, own)]
    span = breaks[-1] - breaks[0]
    five = [curve.at(breaks[0] + part * span) for part in (0.03, 0.27, 0.49, 0.74, 0.96)]
    row["spline"] = {
        "tail": curve.tail,
        "semi_angle_deg": math.degrees(own[2]),
        "above_limit_deg": math.degrees(above_limit(normal, own)),
        "knots": curve.knots,
        "own_cone_mm": row["to_cone"],
        "chord_mm": furthest(own, chord),
        "other_cone_mm": min((furthest(cone, uv) for cone in others), default=None),
        "eccentricity": math.hypot(*cross(normal, own[1])) / math.cos(own[2]),
        "fitted_eccentricity": fitted_eccentricity(five),
    }
    return row


def plane_cone_sections(form: str, records: Records, store: dyn912.Store | None = None):
    """Form, class on the plane, class on the cone and section of each plane-cone curve.

    ``store`` is there for a run without ids, where dyn-912 follows the
    references and reads the short forms.
    """
    if store is None:
        listed, under = listed_ids, surface_id
    else:

        def listed(_records, number):
            return (store.references(number, many=True) or ([], b""))[0]

        def under(_records, number):
            return (store.references(number) or ([None], b""))[0][0]

    pairs = plane_cone_pairs(records, listed, under)
    cones = [
        cone
        for record_class, payload in records.values()
        if record_class == CONE and pairs and (cone := cone_frame(payload)) is not None
    ]
    for plane_form, cone_form in sorted(pairs):
        plane, cone = (under(records, number) for number in (plane_form, cone_form))
        own = cone_frame(records[cone][1])
        if store is None:
            frame = plane_frame(records[plane][1])
            curve = flat_e5(records[plane_form][0], split_form(records[plane_form][1])[1])
        else:
            frame = dyn912.frame(store, plane)
            frame, curve = frame and frame[:3], flat_short(store, plane_form)
        if frame is None or own is None:
            section = {"section": "not_read", "to_cone": None, "spline": None}
        else:
            section = measure_section(frame, own, cones, curve)
        yield form, records[plane_form][0], records[cone_form][0], section


def short_runs(data) -> list[tuple[Records, dyn912.Store]]:
    """The framed runs without ids that have a plane and a cone.

    A record whose id repeats in its run is left out: no reference says which
    one it names.
    """
    out = []
    for run in sp.framed_runs(data):
        classes = {frame.record_class for frame in run}
        if run[0].has_ids or len(run) < sp.MIN_RUN or not {0x27, 0x29} <= classes:
            continue
        times = collections.Counter(frame.record_id for frame in run)
        records, twins = {}, {}
        for frame in run:
            if times[frame.record_id] == 1:
                number, kind, payload = frame.record_id, frame.record_class, bytes(frame.payload)
                records[number] = TWINS.get(kind, -1 - kind), payload
                twins[number] = dyn912.TWINS.get(kind, -kind), payload
        out.append((records, dyn912.Store(SHORT, twins, (), ())))
    return out


def same_cone(one, other) -> bool:
    return (
        math.dist(one[0], other[0]) <= 1e-3
        and abs(abs(dot(one[1], other[1])) - 1) <= 1e-9
        and abs(one[2] - other[2]) <= 1e-6
    )


def reaches_zero(cosine: Vec) -> bool:
    """Is a quotient over this cosine without a limit, as an open conic needs?"""
    amplitude, _phase, _rate, constant = cosine
    return abs(amplitude) >= abs(constant)


def polar_section(records: Records, tail: bytes, surface: int) -> tuple[bool, bool, str] | None:
    """A quotient of cosines on a cone: is it in one plane, and which section?

    The second value is the control, the same numbers read as a product.
    """
    found, cone = functions(tail), records.get(surface, (0, b""))
    if found is None or cone[0] != CONE or found[1][0] != "quotient":
        return None
    values = struct.unpack_from("<23d", cone[1], 1)
    origin, u_axis, v_axis, axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    stored, radius, turn = values[12], values[13], values[18]
    low, high = struct.unpack_from("<2d", tail)
    (_name, above, below) = found[1]

    def flat(product: bool) -> bool:
        points = []
        for index in range(25):
            place = low + (high - low) * index / 24
            top, bottom = (
                a * math.cos(rate * place - phase) + c for a, phase, rate, c in (above, below)
            )
            along = top * bottom if product else top / bottom
            ring, height = radius + along * math.cos(stored), along * math.sin(stored)
            around = place / turn
            points.append(
                tuple(
                    origin[i]
                    + ring * (math.cos(around) * u_axis[i] + math.sin(around) * v_axis[i])
                    + height * axis[i]
                    for i in range(3)
                )
            )
        sides = [tuple(points[k][i] - points[0][i] for i in range(3)) for k in (12, 24)]
        normal = cross(*sides)
        size = math.hypot(*normal)
        return (
            max(
                abs(dot(tuple(p[i] - points[0][i] for i in range(3)), normal)) / size
                for p in points
            )
            <= 1e-9
        )

    kind = "parabola or hyperbola" if reaches_zero(below) else "ellipse"
    return flat(False), flat(True), kind


def loose(data: bytes, classes) -> bool:
    """Is there an E5 header of one of the classes, in any place of the file?"""
    wanted = b"[" + b"".join(re.escape(bytes((number,))) for number in classes) + b"]"
    return any(
        grid._parse_record(data, hit.start(), len(data)) is not None
        for hit in re.finditer(rb"\xe5\x0d." + wanted + rb"\x00", data, re.DOTALL)
    )


def measure_part(job: tuple[str, Path]) -> dict:
    sha12, path = job
    return measure_data(sha12, path.read_bytes())


def measure_data(sha12: str, data: bytes) -> dict:
    out = {
        "sha12": sha12,
        "classes": collections.Counter(),
        "listed": collections.Counter(),
        "laws": collections.Counter(),
        "functions": collections.Counter(),
        "polar": [],
        "ball": [0, 0],
        "quotient": [0, 0],
        "pairs": [],
        "repeated": 0,
        "loose": loose(data, FREE[E5]),
        "loose_control": loose(data, (0x98,)),
    }
    for form, found in ((E5, e5_records(data)), (FRAMED, framed_records(data))):
        records: Records = {}
        for number, record_class, payload in found:
            twin = TWINS.get(record_class, -1 - record_class) if form == FRAMED else record_class
            records[number] = (twin, payload)
            if record_class in RANGES[form]:
                out["classes"][form, record_class] += 1
                law = LAWS.get(twin)
                if law is not None and record_class not in NOT_TESTED:
                    out["laws"][form, record_class, law(payload)] += 1
        # Without ids the framed token repeats and no reference can be followed.
        whole = len(records) == len(found)
        out["repeated"] += form == E5 and not whole
        for number, record_class, payload in found:
            if (TWINS.get(record_class) if form == FRAMED else record_class) != FUNCTIONS:
                continue
            parts = split_form(payload)
            both = parts and functions(parts[1])
            surface = "not followed"
            if parts and whole and parts[0][0] in records:
                surface = f"0x{records[parts[0][0]][0]:02x}" if form == E5 else "fillet"
                if form == FRAMED and records[parts[0][0]][0] != -1 - 0x37:
                    surface = "other"
            key = " and ".join(map(signature, both)) if both else "not read"
            out["functions"][form, surface, key] += 1
            out["functions"][form, surface, key, "square"] += sum(map(square_terms, both or ()))
            for one in both or ():
                if one[0] == "ball":
                    out["ball"][0] += 1
                    out["ball"][1] += abs(abs(one[1] * one[3]) - 1) <= 1e-6 and one[5] == 0
                if one[0] == "quotient":
                    out["quotient"][0] += 1
                    out["quotient"][1] += reaches_zero(one[2])
            if form == E5 and whole and both:
                polar = polar_section(records, parts[1], parts[0][0])
                if polar:
                    out["polar"].append(polar)
        if not whole or not records:
            continue
        for number, (record_class, _payload) in records.items():
            if record_class in CURVE_RECORDS:
                for leaf in leaves(records, number):
                    out["listed"][form, records[leaf][0]] += 1
        out["pairs"] += plane_cone_sections(form, records)
    for records, store in short_runs(data):
        out["pairs"] += plane_cone_sections(SHORT, records, store)
    return out


# --- the CSVs ---------------------------------------------------------------


def small(value: float | None) -> str:
    return "" if value is None else f"{value:.3g}"


def hexa(value: int) -> str:
    return f"0x{value:02x}" if value >= 0 else f"framed 0x{-1 - value:02x}"


def is_curve(number: int) -> bool:
    return number in {row[0] for row in CURVES}


def build(results: list[dict], jobs: int) -> dict[str, list[dict]]:
    count: dict[str, collections.Counter] = {
        name: collections.Counter() for name in ("classes", "parts", "listed", "laws", "functions")
    }
    function_parts = collections.Counter()
    for result in results:
        count["classes"].update(result["classes"])
        count["parts"].update(result["classes"].keys())
        count["listed"].update(result["listed"])
        count["laws"].update(result["laws"])
        count["functions"].update(result["functions"])
        function_parts.update(key for key in result["functions"] if len(key) == 3)

    tables: dict[str, list[dict]] = {}
    named = {E5: {row[0]: row[2:] for row in CURVES}, FRAMED: {row[1]: row[2:] for row in CURVES}}
    rows = []
    for form in (E5, FRAMED):
        numbers = {*named[form], *FREE[form]}
        numbers |= {number for place, number in count["classes"] if place == form}
        for number in sorted(numbers):
            place, reading, conic = named[form].get(
                number, (FREE[form].get(number, ""), "not used", "")
            )
            if number not in named[form] and number not in FREE[form]:
                reading = "unknown"
            twin = TWINS.get(number, -1 - number) if form == FRAMED else number
            law = [count["laws"][form, number, held] for held in (True, False)]
            rows.append(
                {
                    "form": form,
                    "class": hexa(number),
                    "place": place,
                    "reading": reading,
                    "conic": conic,
                    "records": count["classes"][form, number],
                    "parts": count["parts"][form, number],
                    "in_edge_curves": count["listed"][form, twin],
                    "law_cases": sum(law) if sum(law) else "",
                    "law_hold": law[0] if sum(law) else "",
                }
            )
    tables["curve-classes"] = rows
    tables["functions"] = [
        {
            "form": key[0],
            "surface": key[1],
            "functions": key[2],
            "records": number,
            "parts": function_parts[key],
            "square_terms": count["functions"][*key, "square"],
        }
        for key, number in sorted(count["functions"].items(), key=lambda item: item[0][:3])
        if len(key) == 3
    ]

    cuts = collections.defaultdict(list)
    splines = collections.defaultdict(list)
    tables["parts"] = []
    for result in results:
        kinds = collections.defaultdict(collections.Counter)
        for form, plane_class, cone_class, section in result["pairs"]:
            kinds[form][section["section"]] += 1
            key = form, section["section"], plane_class, cone_class
            cuts[key].append((result["sha12"], section["to_cone"]))
            if section["spline"]:
                one = section["spline"]
                shape = (
                    section["section"],
                    f"{one['semi_angle_deg']:.3f}",
                    one["knots"],
                    small(one["chord_mm"]),
                    f"{one['eccentricity']:.4f}",
                    f"{one['fitted_eccentricity'] or 0:.3f}",
                )
                splines[shape].append((result["sha12"], one))
        for form, kind in sorted(kinds.items()):
            names = FIELDS["parts"][2:]
            tables["parts"].append(
                {"sha12": result["sha12"], "form": form} | {name: kind[name] for name in names}
            )
    tables["sections"] = [
        {
            "form": form,
            "section": section,
            "plane_class": hexa(plane_class),
            "cone_class": hexa(cone_class),
            "pairs": len(found),
            "parts": len({sha12 for sha12, _far in found}),
            "measured": sum(far is not None for _s, far in found),
            "on_cone": sum(far is not None and far <= ON_CONE_MM for _s, far in found),
            "max_to_cone_mm": small(
                max((far for _s, far in found if far is not None), default=None)
            ),
        }
        for (form, section, plane_class, cone_class), found in sorted(
            cuts.items(),
            key=lambda item: (
                item[0][0],
                SECTIONS.index(item[0][1]),
                item[0][2:],
            ),
        )
    ]
    tables["splines"] = sorted(
        (
            {
                "section": section,
                "pairs": len(found),
                "splines": len({one["tail"] for _s, one in found}),
                "parts": len({sha12 for sha12, _spline in found}),
                "semi_angle_deg": f"{found[0][1]['semi_angle_deg']:.4f}",
                "above_limit_deg": f"{found[0][1]['above_limit_deg']:.4f}",
                "knots": found[0][1]["knots"],
                "own_cone_mm": small(max(one["own_cone_mm"] for _s, one in found)),
                "chord_mm": small(min(one["chord_mm"] for _s, one in found)),
                "other_cone_mm": small(
                    min(
                        (o for _s, one in found if (o := one["other_cone_mm"]) is not None),
                        default=None,
                    )
                ),
                "eccentricity": f"{found[0][1]['eccentricity']:.6f}",
                "fitted_eccentricity": ""
                if (fit := found[0][1]["fitted_eccentricity"]) is None
                else f"{fit:.6f}",
                "example": min(sha12 for sha12, _spline in found),
            }
            for (section, *_shape), found in splines.items()
        ),
        key=lambda row: (SECTIONS.index(row["section"]), row["example"], *map(str, row.values())),
    )
    tables = {
        name: [{key: str(value) for key, value in row.items()} for row in rows]
        for name, rows in tables.items()
    }
    polar = [item for result in results for item in result["polar"]]
    scan = {
        "jobs": jobs,
        "read": len(results),
        "e5": sum(any(f == E5 for f, _c in r["classes"]) for r in results),
        "framed": sum(any(f == FRAMED for f, _c in r["classes"]) for r in results),
        "either": sum(bool(r["classes"]) for r in results),
        "repeated": sum(r["repeated"] for r in results),
        "loose": sum(r["loose"] for r in results),
        "loose_control": sum(r["loose_control"] for r in results),
        "listed": [
            sum(n for (_f, c), n in count["listed"].items() if among(c))
            for among in (bool, is_curve)
        ],
        "ball": [sum(r["ball"][i] for r in results) for i in (0, 1)],
        "quotient": [sum(r["quotient"][i] for r in results) for i in (0, 1)],
        "polar": len(polar),
        "polar_flat": sum(item[0] for item in polar),
        "polar_control": sum(item[1] for item in polar),
        "polar_ellipse": sum(item[2] == "ellipse" for item in polar),
    }
    tables["conics-claims"] = scan_claims(scan) + derived_claims(tables)
    return tables


def claim(name, construct, statement, scope, observations, passes, label, note) -> dict:
    rate = f"{passes / observations:.6f}" if observations else ""
    values = name, construct, statement, scope, observations, passes, rate, label, note
    return dict(zip(FIELDS["conics-claims"], map(str, values)))


def scan_claims(scan: dict) -> list[dict]:
    """The claims that only a run on the corpus can count."""
    read = scan["read"]
    return [
        claim(
            "DYN913_files_read",
            "scan",
            "Dev parts of the manifest that this machine has",
            "dev",
            scan["jobs"],
            read,
            "fact",
            "the others changed at their source",
        ),
        claim(
            "DYN913_parts_with_curves",
            "scan",
            "parts read that have a curve record of E5 or framed",
            "dev",
            read,
            scan["either"],
            "fact",
            "the rest have neither form and are not measured here",
        ),
        claim(
            "DYN913_parts_e5",
            "scan",
            "parts read with E5 curve records",
            "dev",
            read,
            scan["e5"],
            "fact",
            "",
        ),
        claim(
            "DYN913_parts_framed",
            "scan",
            "parts read with framed curve records",
            "dev",
            read,
            scan["framed"],
            "fact",
            "",
        ),
        claim(
            "DYN913_repeated_ids",
            "scan",
            "E5 parts where an id repeats, so no reference is followed",
            "dev",
            scan["e5"],
            scan["repeated"],
            "fact",
            "their classes are counted",
        ),
        claim(
            "DYN913_loose_markers",
            "scan",
            "parts with an E5 header of an unused conic number in any place of the file",
            "dev",
            read,
            scan["loose"],
            "negative",
            f"the same search for the ellipse finds {scan['loose_control']} parts",
        ),
        claim(
            "DYN913_listed_curves",
            "scan",
            "curves that an edge curve lists, whose class has a reading",
            "dev, E5 and framed with ids",
            *scan["listed"],
            "fact",
            "the rest are not curves",
        ),
        claim(
            "DYN913_ball_function",
            "function 7",
            "functions of tag 7 where r times the rate is 1 or -1",
            "dev",
            *scan["ball"],
            "fact",
            "inference: r * atan(b * cos(s / r + d)), a great circle of a ball of radius r",
        ),
        claim(
            "DYN913_polar_section",
            "function 3",
            "quotients of cosines on a cone that lie in one plane within 1e-9 mm",
            "dev",
            scan["polar"],
            scan["polar_flat"],
            "candidate",
            f"control: read as a product, {scan['polar_control']} do",
        ),
        claim(
            "DYN913_polar_ellipse",
            "function 3",
            "of those, the ones whose lower cosine never reaches zero (ellipse)",
            "dev",
            scan["polar"],
            scan["polar_ellipse"],
            "fact",
            "the form can hold a parabola or a hyperbola, and no Dev record does",
        ),
        claim(
            "DYN913_quotient_zero",
            "function 3",
            "quotients of cosines on any surface whose lower cosine reaches zero",
            "dev",
            *scan["quotient"],
            "fact",
            "an open conic needs that",
        ),
    ]


def total(rows: list[dict], column: str, **where: str) -> int:
    return sum(int(row[column]) for row in rows if all(row[k] == v for k, v in where.items()))


def derived_claims(tables: dict[str, list[dict]]) -> list[dict]:
    """The claims that follow from the other CSVs."""
    classes, sections, splines = (tables[name] for name in ("curve-classes", "sections", "splines"))
    out = []
    records = total(classes, "records")
    known = {row["reading"] for row in classes} - {"unknown", "not used"}
    named = sum(int(row["records"]) for row in classes if row["reading"] in known)
    out.append(
        claim(
            "DYN913_named_classes",
            "scan",
            "curve records whose class has a reading",
            "dev",
            records,
            named,
            "fact",
            "E5 numbers 0x64 to 0xaa and framed numbers 0x0e to 0x21",
        )
    )
    for construct, name in (("CRV-04", "parabola"), ("CRV-05", "hyperbola")):
        out.append(
            claim(
                f"DYN913_{name}_record",
                construct,
                f"curve records whose class is a {name}",
                "dev",
                records,
                total(classes, "records", conic=name),
                "negative",
                "same walk finds the rare conic classes: "
                f"{total(classes, 'records', reading='ellipse')} ellipses",
            )
        )
        pairs = total(sections, "pairs", section=name)
        # Copies are not more evidence (dyn-912).
        different = total(splines, "splines", section=name)
        own = sum(
            int(row["pairs"])
            for row in sections
            if row["section"] == name and row["plane_class"] not in ("0x96", "0xa0", "0xaa")
        )
        out.append(
            claim(
                f"DYN913_{name}_position",
                construct,
                f"plane-cone curves in {name} position that are not a spline or a line on the plane",
                "dev, references followed",
                pairs,
                own,
                "negative" if different >= 30 else "candidate",
                f"spline {total(sections, 'pairs', section=name, plane_class='0xa0')}, "
                f"line {total(sections, 'pairs', section=name, plane_class='0x96')}, "
                f"different splines {different} of "
                f"{sum(row['section'] == name for row in splines)} shapes",
            )
        )
        some = [row for row in splines if row["section"] == name]
        close = [row for row in some if float(row["own_cone_mm"]) <= ON_CONE_MM]
        out.append(
            claim(
                f"DYN913_{name}_spline_on_cone",
                construct,
                f"different spline shapes in {name} position that stay within 1e-5 mm of the cone between knots",
                "dev, different shapes",
                len(some),
                len(close),
                "fact",
                "",
            )
        )
        controls = [row for row in some if row["other_cone_mm"]]
        out.append(
            claim(
                f"DYN913_{name}_control_other_cone",
                construct,
                "control: the same shapes against the nearest other cone of the part",
                "dev, different shapes",
                len(controls),
                sum(float(row["other_cone_mm"]) <= ON_CONE_MM for row in controls),
                "fact",
                "",
            )
        )
        out.append(
            claim(
                f"DYN913_{name}_control_chord",
                construct,
                "control: the straight line between the two ends of the same shapes",
                "dev, different shapes",
                len(some),
                sum(float(row["chord_mm"]) <= ON_CONE_MM for row in some),
                "fact",
                "",
            )
        )
        # A parabola has eccentricity 1, so an ellipse is what it must not be.
        fits = [float(row["fitted_eccentricity"] or 0) for row in some]
        fit, held = {
            "parabola": ("is not an ellipse", sum(value >= 1 for value in fits)),
            "hyperbola": ("is a hyperbola", sum(value > 1 for value in fits)),
        }[name]
        out.append(
            claim(
                f"DYN913_{name}_fit",
                construct,
                f"of the shapes in {name} position, the ones where the conic through five points {fit}",
                "dev, different shapes",
                len(some),
                held,
                "fact",
                "",
            )
        )
    rounds = [row for row in splines if row["section"] == "circle"]
    out.append(
        claim(
            "DYN913_circle_fit_control",
            "control",
            "spline shapes in circle position where the conic through five points is a hyperbola",
            "dev, different shapes",
            len(rounds),
            sum(float(row["fitted_eccentricity"] or 0) > 1 for row in rounds),
            "fact",
            "",
        )
    )
    return out


def render_csv(name: str, rows: list[dict]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=FIELDS[name], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def read_tables() -> dict[str, list[dict]]:
    tables = {}
    for name, path in PATHS.items():
        with path.open(newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh)
            tables[name] = list(reader)
        if tuple(reader.fieldnames or ()) != FIELDS[name]:
            raise SystemExit(f"dyn-913: {path.name} has other columns")
    return tables


def measure(corpus: Path, processes: int) -> None:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        jobs = [
            (row["sha256"][:12], corpus / row["local_path"])
            for row in csv.DictReader(fh)
            if row["split"] == "dev" and row["kind"] == "part"
        ]
    present = [job for job in jobs if job[1].is_file()]
    with Pool(processes) as pool:
        results = list(pool.imap(measure_part, present, chunksize=4))
    results.sort(key=lambda result: result["sha12"])
    for name, rows in build(results, len(jobs)).items():
        PATHS[name].write_text(render_csv(name, rows), encoding="utf-8")
    print(f"dyn-913: read {len(present)} of {len(jobs)} parts")


# --- the note ---------------------------------------------------------------


def markdown(header: tuple[str, ...], rows: list[tuple], text: int) -> str:
    rule = "|" + "---|" * text + "---:|" * (len(header) - text)
    return "\n".join(
        [
            "| " + " | ".join(header) + " |",
            rule,
            *("| " + " | ".join(map(str, r)) + " |" for r in rows),
        ]
    )


def note_tables(tables: dict[str, list[dict]]) -> dict[str, str]:
    classes, sections = tables["curve-classes"], tables["sections"]
    rows = [
        (
            row["form"],
            f"`{row['class']}`",
            row["place"],
            row["reading"],
            row["records"],
            row["parts"],
            f"{row['law_hold']} of {row['law_cases']}" if row["law_cases"] else "",
        )
        for row in classes
    ]
    out = {
        "classes": markdown(
            ("form", "class", "place", "reading", "records", "parts", "law holds"), rows, 4
        )
    }
    rows = [
        (
            row["section"].replace("_", " "),
            row["form"],
            f"`{row['plane_class']}`",
            f"`{row['cone_class']}`",
            row["pairs"],
            row["parts"],
            row["measured"],
            row["on_cone"],
            row["max_to_cone_mm"],
        )
        for row in sections
    ]
    out["sections"] = markdown(
        (
            "section",
            "form",
            "class on the plane",
            "class on the cone",
            "curves",
            "parts",
            "measured",
            "within 1e-5 mm",
            "furthest from the cone, mm",
        ),
        rows,
        4,
    )
    out["claims"] = markdown(
        ("claim", "construct", "cases", "hold", "label"),
        [
            (f"`{r['claim']}`", r["construct"], r["observations"], r["passes"], r["label"])
            for r in tables["conics-claims"]
        ],
        2,
    )
    return out


def marks(name: str) -> tuple[str, str]:
    return (
        f"<!-- dyn-913:{name}:begin (written by the builder from the CSV; do not edit) -->",
        f"<!-- dyn-913:{name}:end -->",
    )


def splice(note: str, tables: dict[str, list[dict]]) -> str:
    for name, table in note_tables(tables).items():
        begin, end = marks(name)
        head, sep, rest = note.partition(begin + "\n")
        _, sep2, tail = rest.partition(end)
        if not sep or not sep2:
            raise SystemExit(f"{NOTE.relative_to(ROOT)}: the marks of {name} are not there")
        note = f"{head}{begin}\n{table}\n{end}{tail}"
    return note


def problems(tables: dict[str, list[dict]]) -> list[str]:
    """What does not add up between the CSVs."""
    bad = []
    derived = derived_claims(tables)
    if tables["conics-claims"][-len(derived) :] != derived:
        bad.append("the claims do not follow from the other CSVs")
    for section in SECTIONS:
        pairs = total(tables["sections"], "pairs", section=section)
        if pairs != sum(int(row[section]) for row in tables["parts"]):
            bad.append(f"{section}: the sections and the parts have other counts")
        if section not in ("line", "not_read"):
            splined = total(tables["splines"], "pairs", section=section)
            if splined > total(tables["sections"], "pairs", section=section, plane_class="0xa0"):
                bad.append(f"{section}: more splines than curves")
    for form, record_class in ((E5, "0x9b"), (FRAMED, "0x1d")):
        if total(tables["functions"], "records", form=form) != total(
            tables["curve-classes"], "records", form=form, **{"class": record_class}
        ):
            bad.append(f"{form}: the function curves have other counts")
    return bad


# --- the planted positive ---------------------------------------------------


def _ref(value: int) -> bytes:
    return b"\x18" + struct.pack("<H", value)


def plane_payload(origin: Vec, u_axis: Vec, v_axis: Vec) -> bytes:
    return b"\x80" + struct.pack("<15d", *origin, *u_axis, *v_axis, 1, 1, -1e3, 1e3, -1e3, 1e3)


def cone_payload(angle: float) -> bytes:
    """A cone with its apex at the origin and its axis along z."""
    frame = (0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1)
    full = 2 * math.pi
    return b"\x80" + struct.pack(
        "<23d", *frame, math.pi / 2 - angle, 0, 0, full, 0, 9, 1, 1, 0, 0, full
    )


def section_spline(angle: float, tilt: float, gap: float, half: float, knots: int = 3) -> bytes:
    """The rest of a ``0xa0`` record along the section, near its vertex.

    The plane passes ``gap`` from the apex and is at ``tilt`` from the axis.
    """
    normal = (math.cos(tilt), 0.0, math.sin(tilt))
    along = (-math.sin(tilt), 0.0, math.cos(tilt))
    square = math.tan(angle) ** 2

    def at(v: float) -> float:
        # The point is gap * normal + v * (0, 1, 0) + u * along, and on the wall.
        a = along[0] ** 2 - square * along[2] ** 2
        b = 2 * gap * (normal[0] * along[0] - square * normal[2] * along[2])
        c = gap**2 * (normal[0] ** 2 - square * normal[2] ** 2) + v * v
        if abs(a) < 1e-12:
            return -c / b
        roots = [(-b + sign * math.sqrt(b * b - 4 * a * c)) / (2 * a) for sign in (1, -1)]
        above = [u for u in roots if gap * normal[2] + u * along[2] > 0]
        return min(above)

    step = 2 * half / (knots - 1)
    places = [-half + step * index for index in range(knots)]
    h = 1e-3
    values = [at(v) for v in places]
    first = [(at(v + h) - at(v - h)) / (2 * h) for v in places]
    second = [(at(v + h) - 2 * at(v) + at(v - h)) / h**2 for v in places]
    head = struct.pack("<7I", 5, 0, 0, knots, 0, 0, 0)
    head += struct.pack(f"<{knots - 1}d", *(step * index for index in range(1, knots)))
    head += struct.pack(f"<{knots + 1}I", 6, *(3,) * (knots - 2), 6, knots)
    body = struct.pack(f"<{4 * knots}d", *values, *places, *first, *(1.0,) * knots)
    tail = struct.pack(f"<{2 * knots}d", *second, *(0.0,) * knots)
    return head + body + b"\x01\x00" + tail + struct.pack("<2d", 0.0, 2 * half)


def planted(
    angle: float, tilt: float, extra=(), gap: float = 5.0, on_plane: int = SPLINE
) -> list[tuple[int, bytes]]:
    """E5 records of one edge between a plane and a cone, then the extra classes."""
    origin = (gap * math.cos(tilt), 0.0, gap * math.sin(tilt))
    along = (-math.sin(tilt), 0.0, math.cos(tilt))
    curve = section_spline(angle, tilt, gap, half=1.0)
    line = struct.pack("<6d", 0, 0, 1, 0, 0, 1)
    return [
        (PLANE, plane_payload(origin, along, (0.0, 1.0, 0.0))),
        (CONE, cone_payload(angle)),
        (on_plane, b"\x81" + _ref(1) + curve),
        (LINE, b"\x81" + _ref(2) + line),
        (e5_planar.CURVE, b"\x82" + _ref(3) + _ref(4) + b"\x82"),
        *((number, b"\x81" + _ref(1) + bytes(72)) for number in extra),
    ]


def e5_stream(records: list[tuple[int, bytes]]) -> bytes:
    return b"".join(
        b"\xe5\x0d\x03" + struct.pack("<HII", number, len(payload), index) + payload
        for index, (number, payload) in enumerate(records, start=1)
    )


def framed_stream(records: list[tuple[int, bytes]]) -> bytes:
    return b"".join(
        bytes((0xB2, 0x03, number, len(payload), index)) + payload
        for index, (number, payload) in enumerate(records, start=1)
    )


def as_part(stream: bytes) -> bytes:
    """The stream inside the ``CATPrtCont`` of a small file."""
    sys.path.insert(0, str(ROOT / "tests"))
    import fixtures_gen

    block = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=block + bytes(64) + stream + bytes(64),
        pad_before_table=0x600,
    )


def selftest() -> int:
    angle = math.radians(30)
    result = measure_data("planted", as_part(e5_stream(planted(angle, 0.0, FREE[E5]))))
    form, plane_class, _cone_class, section = result["pairs"][0]
    assert (form, plane_class, section["section"]) == (E5, SPLINE, "hyperbola")
    assert section["spline"]["own_cone_mm"] <= 1e-4 < section["spline"]["chord_mm"]
    assert section["spline"]["fitted_eccentricity"] > 1
    assert [result["classes"][E5, number] for number in FREE[E5]] == [1] * 5 and result["loose"]
    stream = framed_stream([(number, bytes(72)) for number in (*FREE[FRAMED], 0x18)])
    result = measure_data("planted", as_part(stream))
    assert [result["classes"][FRAMED, number] for number in FREE[FRAMED]] == [1] * 5
    rows = build([result], 1)["curve-classes"]
    assert {r["class"]: r["records"] for r in rows if r["reading"] == "not used"}["0x1c"] == "1"
    print("dyn-913: selftest ok")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--measure", type=Path, metavar="CORPUS_ROOT", help="read the parts")
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--selftest", action="store_true", help="plant and find")
    args = parser.parse_args(argv)
    if args.selftest:
        return selftest()
    if args.measure:
        measure(args.measure, args.jobs)
        if not NOTE.exists():
            return 0
    tables = read_tables()
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, tables)
    if args.check:
        bad = problems(tables) + (["a table of the note is out of date"] if note != want else [])
        for line in bad:
            print(f"dyn-913: FAIL, {line}", file=sys.stderr)
        print("dyn-913: ok") if not bad else None
        return int(bool(bad))
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-913: wrote the tables of {NOTE.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
