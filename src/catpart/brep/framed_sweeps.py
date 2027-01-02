"""The swept surfaces that the file stores: fillets and ruled ones (#1216, dyn-904).

Two classes of length-framed records of ``CATPrtCont``, and their two older E5
twins, store a surface as the sweep of a simple section.  For each knot along
the sweep they have some points of the section with their first and second
derivatives by the parameter.  Between two knots, each value is the quintic
polynomial with those ends.

* Class ``0x32``, E5 class ``0xd8``, is a rolling-ball fillet: the point where
  the ball touches each of the two walls, the centre of the ball, and the angle
  between the two points.  The section is an arc of constant radius.  A rational
  quadratic is that arc exactly.  At an end of the sweep the two points can be
  one.
* Class ``0x39``, E5 class ``0xf3``, is a ruled surface: two points of each
  line.  The end of the record gives the parameters of the two points, and from
  where to where each line goes.

So both are B-spline surfaces of degree 5 along the sweep, and nothing is
fitted.  A fillet whose centre runs along a line or a circle is a cylinder or a
torus, and it is given as one.
"""

from __future__ import annotations

import bisect
import dataclasses
import functools
import itertools
import math
import re
import struct
from collections.abc import Iterator, Sequence
from typing import Any

from catpart.brep.stored_extrusions import FEET_KEPT
from catpart.brep.stored_surfaces import StoredSurface
from catpart.geometry import e5_planar, grid

Point3 = tuple[float, float, float]
#: A value and its first two derivatives.
Jet = tuple[float, float, float]

#: Width of the token, flag, class.  The length has four bytes.
_HEADER = re.compile(rb"[\xa5-\xa8][\x03\x13\x83][\x32\x39]", re.DOTALL)
_FILLET, _RULED = 0x32, 0x39
#: Class of an E5 record -> its framed twin.
_E5_TWINS = {0xD8: _FILLET, 0xF3: _RULED}
_DEGREE = 5
#: The law of the record: both contact points at the radius, the angle right.
_LAW_TOL = 1e-6
#: Under this angle, in radians, the arc is too short to give its plane.
_SHORT_ARC = 0.02
#: From here on, the middle weight of the arc is too close to zero.
_MAX_ANGLE = math.radians(175.0)


def _sub(a: Sequence[float], b: Sequence[float]) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Sequence[float], b: Sequence[float]) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _scaled(a: Sequence[float], factor: float) -> Point3:
    return (a[0] * factor, a[1] * factor, a[2] * factor)


@dataclasses.dataclass(frozen=True)
class _Sweep:
    """The values at the knots: ``jets[knot][column]``."""

    knots: tuple[float, ...]
    jets: tuple[tuple[Jet, ...], ...]
    entity = "B_SPLINE_SURFACE_WITH_KNOTS"

    @functools.cached_property
    def _spans(self) -> list[tuple[float, float, list[tuple[float, ...]]]]:
        """The start and the width of each span, and its polynomial in each column."""
        out = []
        for index, (here, after) in enumerate(itertools.pairwise(self.knots)):
            width = after - here
            columns = []
            for (f0, d0, s0), (f1, d1, s1) in zip(self.jets[index], self.jets[index + 1]):
                b0, b1, b2 = f0, d0 * width, 0.5 * s0 * width * width
                rise, slope = f1 - b0 - b1 - b2, d1 * width - b1 - 2.0 * b2
                bend = 0.5 * s1 * width * width - b2
                b3 = 10.0 * rise - 4.0 * slope + bend
                b4 = -15.0 * rise + 7.0 * slope - 2.0 * bend
                b5 = 6.0 * rise - 3.0 * slope + bend
                columns.append((b0, b1, b2, b3, b4, b5))
            out.append((here, width, columns))
        return out

    def _span(self, parameter: float) -> tuple[float, float, list[tuple[float, ...]]]:
        """The place in its span of a parameter, from 0 to 1, the width and the columns."""
        start, width, columns = self._spans[
            min(max(bisect.bisect_right(self.knots, parameter) - 1, 0), len(self.knots) - 2)
        ]
        return (parameter - start) / width, width, columns

    def at(self, parameter: float, columns: range) -> list[Jet]:
        """Value and derivatives of some columns."""
        t, width, found = self._span(parameter)
        return [
            (
                b0 + t * (b1 + t * (b2 + t * (b3 + t * (b4 + t * b5)))),
                (b1 + t * (2 * b2 + t * (3 * b3 + t * (4 * b4 + t * 5 * b5)))) / width,
                (2 * b2 + t * (6 * b3 + t * (12 * b4 + t * 20 * b5))) / (width * width),
            )
            for b0, b1, b2, b3, b4, b5 in found[columns.start : columns.stop]
        ]

    def _values(self, parameter: float, count: int) -> list[float]:
        """The first columns of :meth:`at`, with no derivatives."""
        t, _width, found = self._span(parameter)
        return [
            b0 + t * (b1 + t * (b2 + t * (b3 + t * (b4 + t * b5))))
            for b0, b1, b2, b3, b4, b5 in found[:count]
        ]

    def _plane(self, parameter: float) -> tuple[Point3, Point3]:
        """A point and the unit normal of a plane that has the whole section."""
        raise NotImplementedError

    def _reach(self, point: Point3, parameter: float) -> float:
        """Distance from a point to one section."""
        raise NotImplementedError

    @functools.cached_property
    def _steps(self) -> tuple[list[float], list[tuple[Point3, Point3]]]:
        """The parameters where a search starts, and the planes of their sections."""
        steps = [
            a + (b - a) * step / 4.0
            for a, b in itertools.pairwise(self.knots)
            for step in range(4)
        ] + [self.knots[-1]]
        return steps, [self._plane(step) for step in steps]

    def _feet(self, point: Point3) -> list[float]:
        """The parameters of the sections whose plane has the point, and both ends."""

        def height(parameter: float) -> float:
            place, across = self._plane(parameter)
            return _dot(_sub(point, place), across)

        steps, planes = self._steps
        values = [_dot(_sub(point, place), across) for place, across in planes]
        feet = [steps[0], steps[-1]]
        for a, b, fa, fb in zip(steps, steps[1:], values, values[1:]):
            if fa * fb > 0.0:
                continue
            # Regula falsi, with half the weight for an end that stays.
            for _ in range(60):
                if fa == fb or abs(b - a) <= 1e-14 * max(abs(a), abs(b)):
                    break
                foot = (a * fb - b * fa) / (fb - fa)
                value = height(foot)
                if value * fb < 0.0:
                    a, fa = b, fb
                else:
                    fa *= 0.5
                b, fb = foot, value
                if abs(value) <= 1e-12:
                    break
            feet.append(b)
        return feet

    @functools.cached_property
    def _known(self) -> dict[Point3, list[tuple[float, float]]]:
        return {}

    def _reaches(self, point: Point3) -> list[tuple[float, float]]:
        """The feet of a point, each one after its distance.

        Each triangle around a vertex asks for them, so they are kept.
        """
        found = self._known.get(point)
        if found is None:
            found = [(self._reach(point, foot), foot) for foot in self._feet(point)]
            if len(self._known) >= FEET_KEPT:
                self._known.clear()
            self._known[point] = found
        return found

    def distance(self, point: Sequence[float]) -> float:
        """Distance from a point to the fillet, between its two walls."""
        return min(reach for reach, _foot in self._reaches((point[0], point[1], point[2])))

    def _nearest(self, point: Point3) -> float:
        return min(self._reaches(point), key=lambda pair: pair[0])[1]

    def _spline(self, rows: Sequence[Sequence[Sequence[Jet]]]) -> dict[str, Any]:
        """The B-spline whose rows of poles follow some homogeneous jets."""
        points, weights = [], []
        count = len(self.knots)
        for row in rows:
            row_points, row_weights = [], []
            for index, jets in enumerate(row):
                here = self.knots[index]
                before = self.knots[max(index - 1, 0)] - here
                after = self.knots[min(index + 1, count - 1)] - here
                # The blossom at (t, t, t, a, b) from the value and derivatives at t.
                for a, b in ((before, before), (before, after), (after, after)):
                    x, y, z, w = (
                        f + d * (a + b) / 5.0 + s * a * b / 20.0 for f, d, s in jets
                    )
                    row_points.append((x / w, y / w, z / w))
                    row_weights.append(w)
            points.append(tuple(row_points))
            weights.append(tuple(row_weights))
        return {
            "u_degree": len(rows) - 1,
            "v_degree": _DEGREE,
            "control_points": tuple(points),
            "weights": tuple(weights) if len(rows) > 2 else None,
            "u_knots": (0.0, 1.0),
            "u_multiplicities": (len(rows), len(rows)),
            "v_knots": self.knots,
            "v_multiplicities": (6, *([3] * (count - 2)), 6),
        }


@dataclasses.dataclass(frozen=True)
class Fillet(_Sweep):
    """One class-0x32 record.

    Columns 0 to 2 are the first contact point, 3 to 5 the second one, 6 to 8
    the centre, and 9 the angle.
    """

    radius: float

    @functools.cached_property
    def box(self) -> tuple[Point3, Point3]:
        """A box around the fillet: the balls at the knots and between them."""
        low, high = [math.inf] * 3, [-math.inf] * 3
        for a, b in itertools.pairwise(self.knots):
            for step in range(5):
                centre = self.at(a + (b - a) * step / 4.0, range(6, 9))
                for k in range(3):
                    slack = self.radius + abs(centre[k][1]) * (b - a) / 8.0
                    low[k] = min(low[k], centre[k][0] - slack)
                    high[k] = max(high[k], centre[k][0] + slack)
        return tuple(low), tuple(high)  # type: ignore[return-value]

    def _section(self, parameter: float) -> tuple[Point3, Point3, Point3, Point3]:
        """Both contact points and the centre, and the unit normal of their plane."""
        values = self._values(parameter, 9)
        first, second, centre = tuple(values[:3]), tuple(values[3:6]), tuple(values[6:])
        across = _cross(_sub(first, centre), _sub(second, centre))
        size = math.hypot(*across)
        if size <= _SHORT_ARC * self.radius**2:
            # The arc is almost one point.  The path of the centre has the same
            # direction.
            path = self.at(parameter, range(6, 9))
            across = _scaled([jet[1] for jet in path], self._sense)
            size = math.hypot(*across) or 1.0
        return first, second, centre, _scaled(across, 1.0 / size)

    @functools.cached_property
    def _sense(self) -> float:
        """1 when the arcs turn around the direction of the path, or else -1."""
        widest = max(self.jets, key=lambda knot: knot[9][0])
        first, second, centre = (
            tuple(widest[k + j][0] for k in range(3)) for j in (0, 3, 6)
        )
        across = _cross(_sub(first, centre), _sub(second, centre))
        return math.copysign(1.0, _dot(across, [jet[1] for jet in widest[6:9]]))

    def _plane(self, parameter: float) -> tuple[Point3, Point3]:
        return self._section(parameter)[2:]

    def _reach(self, point: Point3, parameter: float) -> float:
        """Distance from a point to the arc of one section."""
        first, second, centre, across = self._section(parameter)
        offset = _sub(point, centre)
        height = _dot(offset, across)
        flat = _sub(offset, _scaled(across, height))
        if (
            _dot(_cross(_sub(first, centre), flat), across) >= 0.0
            and _dot(_cross(flat, _sub(second, centre)), across) >= 0.0
        ):
            return math.hypot(math.hypot(*flat) - self.radius, height)
        return min(math.dist(point, first), math.dist(point, second))

    def normal(self, point: Sequence[float]) -> Point3 | None:
        """The normal of :attr:`params` near a point."""
        point = (point[0], point[1], point[2])
        foot = self._nearest(point)
        first, _second, centre, across = self._section(foot)
        offset = _sub(point, centre)
        length = math.hypot(*offset)
        jets = self.at(foot, range(10))
        # The speed of the surface at the point.  The one of the centre can have
        # the other direction, when the ball is larger than the bend of its path.
        start = _sub(first, centre)
        turned = math.atan2(_dot(_cross(start, offset), across), _dot(start, offset))
        share = min(max(turned / (jets[9][0] or 1.0), 0.0), 1.0)
        speed = [(1.0 - share) * jets[k][1] + share * jets[3 + k][1] for k in range(3)]
        turn = _dot(_cross(_cross(across, offset), speed), offset)
        if length <= 0.0 or turn == 0.0:
            return None
        return _scaled(offset, math.copysign(1.0 / length, turn))

    def as_quadric(self, tol_mm: float = 1e-6) -> StoredSurface | None:
        """The cylinder or torus of a fillet whose centre runs on a line or a circle."""
        spans = itertools.pairwise(self.knots)
        path = [
            self.at(a + (b - a) * step / 4.0, range(6, 9))
            for a, b in spans
            for step in range(5)
        ]
        centres = [tuple(jet[0] for jet in point) for point in path]
        start, end = centres[0], centres[-1]
        chord = _sub(end, start)
        length = math.hypot(*chord)
        if length > 0.0:
            axis = _scaled(chord, 1.0 / length)
            if all(
                math.hypot(*_cross(_sub(c, start), axis)) <= tol_mm for c in centres
            ):
                return StoredSurface(
                    "CYLINDRICAL_SURFACE",
                    start,
                    axis,
                    {"origin": start, "axis": axis, "radius": self.radius},
                )
        speed, bend = (tuple(jet[order] for jet in path[0]) for order in (1, 2))
        axis = _cross(speed, bend)
        size, pace = math.hypot(*axis), math.hypot(*speed)
        if size <= 1e-9 * pace**3 or pace == 0.0:
            return None
        axis = _scaled(axis, 1.0 / size)
        major = pace**3 / size
        middle = tuple(
            c + n * major
            for c, n in zip(start, _scaled(_cross(axis, speed), 1.0 / pace))
        )
        if major <= self.radius or any(
            abs(_dot(_sub(c, middle), axis)) > tol_mm
            or abs(math.dist(c, middle) - major) > tol_mm
            for c in centres
        ):
            return None
        return StoredSurface(
            "TOROIDAL_SURFACE",
            middle,
            axis,
            {
                "origin": middle,
                "axis": axis,
                "major_radius": major,
                "minor_radius": self.radius,
            },
        )

    @functools.cached_property
    def params(self) -> dict[str, Any]:
        """The rational B-spline surface, in the parameters of its STEP entity."""
        rows: list[list[tuple[Jet, Jet, Jet, Jet]]] = [[], [], []]
        for knot in self.jets:
            angle = knot[9]
            half, half1, half2 = (0.5 * value for value in angle)
            w = math.cos(half)
            w1 = -math.sin(half) * half1
            w2 = -w * half1 * half1 - math.sin(half) * half2
            weight = (w, w1, w2)
            # The corner of the arc, times its weight: w C + (P + Q - 2 C) / (2 w).
            g = (0.5 / w, -0.5 * w1 / w**2, -0.5 * w2 / w**2 + w1**2 / w**3)
            corner = []
            for k in range(3):
                p, q, c = knot[k], knot[3 + k], knot[6 + k]
                chord = tuple(p[d] + q[d] - 2.0 * c[d] for d in range(3))
                corner.append(
                    tuple(
                        a + b for a, b in zip(_product(weight, c), _product(g, chord))
                    )
                )
            one = (1.0, 0.0, 0.0)
            rows[0].append((*knot[0:3], one))
            rows[1].append((*corner, weight))
            rows[2].append((*knot[3:6], one))
        return self._spline(rows)


@dataclasses.dataclass(frozen=True)
class Ruled(_Sweep):
    """One class-0x39 record: columns 0 to 2 are a point, 3 to 5 the other one.

    ``limits`` are the ends of the lines, with 0 at the first point and 1 at the
    second one.
    """

    limits: tuple[float, float]

    @functools.cached_property
    def _ends(self) -> Ruled:
        """The same surface with the two ends of each line in the columns."""
        low, high = self.limits
        jets = tuple(
            tuple(
                tuple(a + s * (b - a) for a, b in zip(knot[k], knot[3 + k]))
                for s in (low, high)
                for k in range(3)
            )
            for knot in self.jets
        )
        return dataclasses.replace(self, jets=jets, limits=(0.0, 1.0))

    @functools.cached_property
    def box(self) -> tuple[Point3, Point3]:
        """The box of the poles, which has the whole surface inside."""
        poles = [pole for row in self.params["control_points"] for pole in row]
        return (  # type: ignore[return-value]
            tuple(min(pole[k] for pole in poles) for k in range(3)),
            tuple(max(pole[k] for pole in poles) for k in range(3)),
        )

    def _line(self, parameter: float) -> tuple[Point3, Point3, Point3]:
        """Both ends of a line, and the direction of the sweep in its middle."""
        jets = self._ends.at(parameter, range(6))
        start, end = (tuple(jets[k + j][0] for k in range(3)) for j in (0, 3))
        return start, end, tuple(jets[k][1] + jets[k + 3][1] for k in range(3))

    def _plane(self, parameter: float) -> tuple[Point3, Point3]:
        start, end, along = self._line(parameter)
        line = _sub(end, start)
        across = _sub(
            along, _scaled(line, _dot(along, line) / (_dot(line, line) or 1.0))
        )
        return start, _scaled(across, 1.0 / (math.hypot(*across) or 1.0))

    def _reach(self, point: Point3, parameter: float) -> float:
        start, end, _along = self._line(parameter)
        line, offset = _sub(end, start), _sub(point, start)
        share = min(max(_dot(offset, line) / (_dot(line, line) or 1.0), 0.0), 1.0)
        return math.dist(offset, _scaled(line, share))

    def normal(self, point: Sequence[float]) -> Point3 | None:
        """The normal of :attr:`params` near a point."""
        start, end, along = self._line(self._nearest((point[0], point[1], point[2])))
        normal = _cross(_sub(end, start), along)
        length = math.hypot(*normal)
        return _scaled(normal, 1.0 / length) if length > 0.0 else None

    @functools.cached_property
    def params(self) -> dict[str, Any]:
        """The B-spline surface, in the parameters of its STEP entity."""
        one = (1.0, 0.0, 0.0)
        return self._spline(
            [[(*knot[k : k + 3], one) for knot in self._ends.jets] for k in (0, 3)]
        )


def _product(a: Jet, b: Sequence[float]) -> Jet:
    return (
        a[0] * b[0],
        a[1] * b[0] + a[0] * b[1],
        a[2] * b[0] + 2.0 * a[1] * b[1] + a[0] * b[2],
    )


def _long(payload: bytes, at: int) -> tuple[int, int]:
    """An integer of four bytes, and where it ends."""
    return struct.unpack_from("<I", payload, at)[0], at + 4


def _packed(payload: bytes, at: int) -> tuple[int, int]:
    """A packed integer: four times the value plus one in a byte, or a tag and bytes."""
    tag = payload[at]
    if tag & 3 == 1:
        return tag >> 2, at + 1
    end = at + 1 + {0x08: 1, 0x18: 2, 0x38: 3}[tag]
    if end > len(payload):
        raise IndexError(end)
    return int.from_bytes(payload[at + 1 : end], "little"), end


def _plain_head(payload: bytes) -> tuple[Sequence[float], int] | None:
    """The knots and where the values start, in the form of the framed records."""
    count, degree, again = struct.unpack_from("<3I", payload)
    # A byte 4, or a byte 0 and an integer, go before the knots.  After them, a
    # byte 1, or a byte 0 and the multiplicity of each knot.  With a smaller one
    # the sweep is smoother there, and the values say the same.
    after = {4: 13, 0: 17}[payload[12]] + 8 * count
    if degree != _DEGREE or again != count or payload[after] > 1:
        return None
    knots = struct.unpack_from(f"<{count}d", payload, after - 8 * count)
    return knots, after + 1 + (0 if payload[after] else 4 * count)


def _short_head(payload: bytes) -> tuple[Sequence[float], int] | None:
    """The same as :func:`_plain_head` with packed integers, and no byte after the knots."""
    count, at = _packed(payload, 0)
    degree, at = _packed(payload, at)
    again, at = _packed(payload, at)
    listed = {0x0C: False, 0: True}[payload[at]]
    if degree != _DEGREE or again != count:
        return None
    at = _packed(payload, at + 1)[1] if listed else at + 1
    knots = struct.unpack_from(f"<{count}d", payload, at)
    at += 8 * count
    for _ in range(count if listed else 0):
        _multiplicity, at = _packed(payload, at)
    return knots, at


def _lane_head(payload: bytes, integer) -> tuple[Sequence[float], int] | None:
    """The same in the form of the B-spline surfaces, with one kind of integer.

    A byte ``0x80``, the number of knots, and a lane: the degree, two numbers
    that are not read, the number of knots again, one more number, the knots and
    their multiplicities.
    """
    fields, at = [], 1
    for _ in range(6):
        value, at = integer(payload, at)
        fields.append(value)
    count = fields[0]
    if payload[0] != 0x80 or fields[1] != _DEGREE or fields[4] != count:
        return None
    knots = struct.unpack_from(f"<{count}d", payload, at)
    at += 8 * count
    for _ in range(count):
        _multiplicity, at = integer(payload, at)
    return knots, at


def _head(payload: bytes) -> tuple[Sequence[float], int] | None:
    for read in (
        _plain_head,
        _short_head,
        functools.partial(_lane_head, integer=_packed),
        functools.partial(_lane_head, integer=_long),
    ):
        try:
            head = read(payload)
        except (struct.error, IndexError, KeyError):
            continue
        if head is not None:
            return head
    return None


def _read(
    record_class: int, payload: bytes, max_angle: float = _MAX_ANGLE
) -> Fillet | Ruled | None:
    """The surface of a payload, or None when the law of its class fails.

    ``max_angle`` is the limit of the B-spline, :attr:`Fillet.params`.  A caller
    that only asks for points of the arcs can go further.
    """
    head = _head(payload)
    if head is None:
        return None
    knots, start = head
    count, columns = len(knots), 10 if record_class == _FILLET else 6
    tail = start + 24 * columns * count
    if count < 2 or tail + 48 > len(payload):
        return None
    values = struct.unpack_from(f"<{3 * columns * count}d", payload, start)
    end = struct.unpack_from("<6d", payload, tail)
    if not all(map(math.isfinite, (*knots, *values, *end))) or any(
        b <= a for a, b in itertools.pairwise(knots)
    ):
        return None
    jets = tuple(
        tuple(
            tuple(
                values[columns * (order * count + index) + column] for order in range(3)
            )
            for column in range(columns)
        )
        for index in range(count)
    )
    if record_class == _RULED:
        return _ruled(knots, jets, end)
    return _fillet(knots, jets, end, max_angle)


def _ruled(knots, jets, end: Sequence[float]) -> Ruled | None:
    low, high, first, second = end[2:6]
    if not low < high or not first < second:
        return None
    # The two points are the ends of the line, or the parameter is the length.
    if (low, high) != (first, second) and any(
        abs(
            math.dist(*([knot[k + j][0] for k in range(3)] for j in (0, 3)))
            - (second - first)
        )
        > _LAW_TOL
        for knot in jets
    ):
        return None
    size = second - first
    return Ruled(knots, jets, ((low - first) / size, (high - first) / size))


def _fillet(
    knots, jets, end: Sequence[float], max_angle: float = _MAX_ANGLE
) -> Fillet | None:
    radius = end[3]
    if radius <= 0.0:
        return None
    for index, knot in enumerate(jets):
        first, second, centre = (
            tuple(knot[k + j][0] for k in range(3)) for j in (0, 3, 6)
        )
        u, v, angle = _sub(first, centre), _sub(second, centre), knot[9][0]
        if (
            abs(math.hypot(*u) - radius) > _LAW_TOL
            or abs(math.hypot(*v) - radius) > _LAW_TOL
            or not (angle > 0.0 or (angle > -_LAW_TOL and index in (0, len(jets) - 1)))
            or angle >= max_angle
            or abs(math.atan2(math.hypot(*_cross(u, v)), _dot(u, v)) - angle) > _LAW_TOL
        ):
            return None
    return Fillet(knots, jets, radius)


def open_fillet(payload: bytes) -> Fillet | None:
    """A fillet whose radius changes, or whose last number is not set.

    Both contact points are as far from the centre at each knot, and the angle
    between them is the stored one.  So each section is an arc here too.
    """
    head = _head(payload)
    if head is None:
        return None
    knots, start = head
    count = len(knots)
    if count < 2 or start + 240 * count + 40 > len(payload):
        return None
    values = struct.unpack_from(f"<{30 * count}d", payload, start)
    _low, _high, first, last, _middle = struct.unpack_from("<5d", payload, start + 240 * count)
    if (
        not all(map(math.isfinite, (*knots, *values, last)))
        or any(b <= a for a, b in itertools.pairwise(knots))
        or first != 0.0
        or last <= 0.0
    ):
        return None
    jets = tuple(
        tuple(
            tuple(values[10 * (order * count + index) + column] for order in range(3))
            for column in range(10)
        )
        for index in range(count)
    )
    for knot in jets:
        place = [knot[k][0] for k in range(9)]
        ones = [a - c for a, c in zip(place[:3], place[6:])]
        others = [b - c for b, c in zip(place[3:6], place[6:])]
        size, angle = math.hypot(*ones), knot[9][0]
        if abs(math.hypot(*others) - size) > _LAW_TOL or not 0.0 <= angle < _MAX_ANGLE:
            return None
        chord = math.dist(place[:3], place[3:6])
        if abs(chord - 2.0 * size * math.sin(0.5 * angle)) > _LAW_TOL:
            return None
    return Fillet(knots, jets, last)


def _payloads(data) -> Iterator[tuple[int, bytes]]:
    """Class and payload of each candidate record of ``CATPrtCont``."""
    for start, end in grid.regions(data):
        for match in _HEADER.finditer(data, start, end):
            head = match.start()
            if head + 7 > end:
                break
            length = int.from_bytes(data[head + 3 : head + 7], "little")
            begin = head + 7 + data[head] - 0xA4
            if begin + length <= end:
                yield data[head + 2], bytes(data[begin : begin + length])


def _e5_records(data) -> Iterator[tuple[int, bytes]]:
    """The records of the E5 store, with the class of their framed twin."""
    for record_class, payload in (e5_planar._record_index(data) or {}).values():
        if record_class in _E5_TWINS:
            yield _E5_TWINS[record_class], bytes(payload)


def read_framed_sweeps(data) -> tuple[Fillet | Ruled, ...]:
    """The fillets and ruled surfaces that the part stores, each one once."""
    # One record at a time: a tuple of them copies the payloads of the whole part.
    records = itertools.chain(_payloads(data), _e5_records(data))
    found = (_read(*record) for record in records)
    return tuple(dict.fromkeys(sweep for sweep in found if sweep is not None))


def stored_sweep_surfaces(data) -> tuple[StoredSurface | Fillet | Ruled, ...]:
    """The surface of each stored sweep, the cylinders and tori first."""
    quadrics: list[StoredSurface] = []
    splines: list[Fillet | Ruled] = []
    for sweep in read_framed_sweeps(data):
        quadric = sweep.as_quadric() if isinstance(sweep, Fillet) else None
        if quadric is None:
            splines.append(sweep)
        else:
            quadrics.append(quadric)
    return (*quadrics, *splines)
