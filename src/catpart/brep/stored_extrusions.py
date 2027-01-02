"""The extruded surfaces that the file stores, as exact B-splines (#861).

An extrusion is a profile curve that moves along a straight line: one reference
to the curve, the unit direction, two limits along it, and the length of the
profile (law of dyn-852).  The profile is a spline or an ellipse, in space or on
a plane, and each of these has its poles in the file or gives them with no
approximation.  So the surface is a B-spline of degree 1 along the direction,
and nothing is fitted.

A file has them in one of three forms, with the same numbers in each one
(``docs/evidence/2026-12-22-dyn-907-stored-extrusions.md``):

* E5 records of class ``0xd2``, whose references are ids;
* length-framed records of class ``0x2c`` whose references are ids too;
* the same records with no ids, whose references count records from their own.
"""

from __future__ import annotations

import array
import bisect
import dataclasses
import functools
import itertools
import math
import struct
from collections.abc import Iterator, Sequence
from typing import Any

from catpart.brep.stored_profiles import _hermite_poles
from catpart.geometry import e5_planar, e5_tokens, grid
from catpart.geometry.surface import _packed_lane

Point3 = tuple[float, float, float]
Record = tuple[int, bytes]

_SPLINE_3D, _HERMITE_3D, _SPLINE_2D = 0x82, 0x78, 0xAA
_MAX_DEGREE = 15
#: Chain of references from the extrusion to its profile.
_MAX_WRAPPERS = 4
#: A span that turns more gets a knot in its middle; the curve is the same.
_MAX_TURN = math.radians(30.0)
_LEAST_SPAN = 2.0**-16
#: Feet kept for each surface before the store starts again from empty.
FEET_KEPT = 20_000


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _sub(a: Sequence[float], b: Sequence[float]) -> Point3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a: Sequence[float], b: Sequence[float]) -> Point3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _along(a: Sequence[float], b: Sequence[float], step: float) -> Point3:
    return (a[0] + step * b[0], a[1] + step * b[1], a[2] + step * b[2])


@dataclasses.dataclass(frozen=True)
class Profile:
    """A B-spline curve: ``weights`` is None when it is not rational."""

    degree: int
    knots: tuple[float, ...]
    multiplicities: tuple[int, ...]
    poles: tuple[Point3, ...]
    weights: tuple[float, ...] | None = None

    @functools.cached_property
    def _full(self) -> tuple[float, ...]:
        return tuple(
            knot
            for knot, count in zip(self.knots, self.multiplicities)
            for _ in range(count)
        )

    @functools.cached_property
    def _lifted(self) -> list[tuple[float, float, float, float]]:
        """The poles times their weights, and the weights."""
        weights = self.weights or (1.0,) * len(self.poles)
        return [(x * w, y * w, z * w, w) for (x, y, z), w in zip(self.poles, weights)]

    def at(self, parameter: float) -> tuple[Point3, Point3]:
        """The point and the first derivative."""
        full, degree = self._full, self.degree
        span = min(
            max(bisect.bisect_right(full, parameter) - 1, degree),
            len(full) - degree - 2,
        )
        # De Boor, with the four sums written out: a search for a foot asks for
        # tens of points, and each vertex of a face asks for a foot.
        work = self._lifted[span - degree : span + 1]
        sx = sy = sz = sw = 0.0
        for level in range(1, degree + 1):
            bx, by, bz, bw = work[degree]
            if level == degree:
                width = full[span + 1] - full[span]
                ax, ay, az, aw = work[degree - 1]
                sx = degree * (bx - ax) / width
                sy = degree * (by - ay) / width
                sz = degree * (bz - az) / width
                sw = degree * (bw - aw) / width
            for index in range(degree, level - 1, -1):
                low = full[index + span - degree]
                share = (parameter - low) / (full[index + 1 + span - level] - low)
                rest = 1.0 - share
                ax, ay, az, aw = work[index - 1]
                work[index] = (
                    rest * ax + share * bx,
                    rest * ay + share * by,
                    rest * az + share * bz,
                    rest * aw + share * bw,
                )
                bx, by, bz, bw = ax, ay, az, aw
        x, y, z, w = work[degree]
        x, y, z = x / w, y / w, z / w
        return (x, y, z), ((sx - x * sw) / w, (sy - y * sw) / w, (sz - z * sw) / w)

    def _with_knot(self, knot: float) -> Profile:
        """The same curve with one knot more (Boehm)."""
        full, degree = self._full, self.degree
        span = bisect.bisect_right(full, knot) - 1
        weights = self.weights or (1.0,) * len(self.poles)
        lifted = [
            (*(c * w for c in pole), w) for pole, w in zip(self.poles, weights)
        ]
        inner = []
        for index in range(span - degree + 1, span + 1):
            share = (knot - full[index]) / (full[index + degree] - full[index])
            inner.append(
                tuple(
                    (1.0 - share) * a + share * b
                    for a, b in zip(lifted[index - 1], lifted[index])
                )
            )
        lifted[span - degree + 1 : span] = inner
        at = bisect.bisect_right(self.knots, knot)
        return Profile(
            degree,
            (*self.knots[:at], knot, *self.knots[at:]),
            (*self.multiplicities[:at], 1, *self.multiplicities[at:]),
            tuple((x / w, y / w, z / w) for x, y, z, w in lifted),
            None if self.weights is None else tuple(row[3] for row in lifted),
        )

    def _turn(self, low: float, high: float) -> float:
        """How much the tangent turns between two knots."""
        steps = [self.at(low + (high - low) * k / 16.0)[1] for k in range(1, 16)]
        return sum(
            math.atan2(math.hypot(*_cross(a, b)), _dot(a, b))
            for a, b in itertools.pairwise(steps)
        )

    def with_short_spans(self) -> Profile:
        """The same curve with a knot wherever a span turns too much.

        The writer looks for the nearest point of a surface from the middle of
        each span.  In a span that turns like a U that can end on the far leg.
        """
        curve, index = self, 0
        # A cusp turns at any scale, so a span stops at a share of its curve.
        least = (self.knots[-1] - self.knots[0]) * _LEAST_SPAN
        while index < len(curve.knots) - 1:
            low, high = curve.knots[index : index + 2]
            if high - low > least and curve._turn(low, high) > _MAX_TURN:
                curve = curve._with_knot(0.5 * (low + high))
            else:
                index += 1
        return curve

    @functools.cached_property
    def samples(self) -> tuple[tuple[float, Point3], ...]:
        steps = max(8, 2 * self.degree)
        out = [
            a + (b - a) * step / steps
            for a, b in itertools.pairwise(self.knots)
            for step in range(steps)
        ]
        return tuple((t, self.at(t)[0]) for t in (*out, self.knots[-1]))


@dataclasses.dataclass(frozen=True)
class Extrusion:
    """``profile(u) + v * direction`` for v between the two limits."""

    profile: Profile
    direction: Point3
    limits: tuple[float, float]
    entity = "B_SPLINE_SURFACE_WITH_KNOTS"

    @functools.cached_property
    def box(self) -> tuple[Point3, Point3]:
        """The box of the poles, which has the whole surface inside."""
        poles = [pole for row in self.params["control_points"] for pole in row]
        return (  # type: ignore[return-value]
            tuple(min(pole[k] for pole in poles) for k in range(3)),
            tuple(max(pole[k] for pole in poles) for k in range(3)),
        )

    def _flat(self, vector: Point3) -> Point3:
        return _along(vector, self.direction, -_dot(vector, self.direction))

    @functools.cached_property
    def _feet(self) -> dict[Point3, tuple[float, float, Point3]]:
        return {}

    def _foot(self, point: Point3) -> tuple[float, float, Point3]:
        """Distance across the direction, parameter and tangent of the nearest line.

        Each triangle around a vertex asks for it, so it is kept.
        """
        found = self._feet.get(point)
        if found is None:
            found = self._search(point)
            if len(self._feet) >= FEET_KEPT:
                self._feet.clear()
            self._feet[point] = found
        return found

    def _search(self, point: Point3) -> tuple[float, float, Point3]:
        samples = self.profile.samples
        apart = [math.hypot(*self._flat(_sub(point, place))) for _, place in samples]
        order = sorted(range(len(samples)), key=apart.__getitem__)[:3]
        best = (math.inf, 0.0, (0.0, 0.0, 0.0))
        for index in order:
            low = samples[max(index - 1, 0)][0]
            high = samples[min(index + 1, len(samples) - 1)][0]
            for _ in range(60):
                middle = 0.5 * (low + high)
                place, tangent = self.profile.at(middle)
                done = middle == low or middle == high
                if _dot(self._flat(_sub(point, place)), tangent) > 0.0:
                    low = middle
                else:
                    high = middle
                if done:  # no float is left between them, so no step moves them
                    break
            for parameter in (low, high):
                place, tangent = self.profile.at(parameter)
                gap = math.hypot(*self._flat(_sub(point, place)))
                if gap < best[0]:
                    best = (gap, parameter, tangent)
        return best

    def distance(self, point: Sequence[float]) -> float:
        """Distance from a point to the wall between its two limits."""
        point = (point[0], point[1], point[2])
        gap, parameter, _tangent = self._foot(point)
        place = self.profile.at(parameter)[0]
        height = _dot(_sub(point, place), self.direction)
        low, high = self.limits
        return math.hypot(gap, max(low - height, height - high, 0.0))

    def normal(self, point: Sequence[float]) -> Point3 | None:
        """The normal of :attr:`params` near a point."""
        tangent = self._foot((point[0], point[1], point[2]))[2]
        normal = _cross(self.direction, tangent)
        length = math.hypot(*normal)
        return None if length <= 0.0 else tuple(c / length for c in normal)

    @functools.cached_property
    def params(self) -> dict[str, Any]:
        """The B-spline surface, in the parameters of its STEP entity."""
        profile = self.profile
        rows = tuple(
            tuple(_along(pole, self.direction, limit) for pole in profile.poles)
            for limit in self.limits
        )
        return {
            "u_degree": 1,
            "v_degree": profile.degree,
            "control_points": rows,
            "weights": None if profile.weights is None else (profile.weights,) * 2,
            "u_knots": (0.0, 1.0),
            "u_multiplicities": (2, 2),
            "v_knots": profile.knots,
            "v_multiplicities": profile.multiplicities,
        }


def _finite(values: Sequence[float]) -> bool:
    return all(map(math.isfinite, values))


def _lane(body: bytes, start: int):
    """Degree, knots, multiplicities, number of poles, and where the lane ends."""
    if start + 20 > len(body):
        return None
    degree, _a, _b, count, _c = struct.unpack_from("<5I", body, start)
    end = start + 20 + 12 * count
    if not (1 <= degree <= _MAX_DEGREE and 2 <= count) or end > len(body):
        return None
    knots = struct.unpack_from(f"<{count}d", body, start + 20)
    counts = struct.unpack_from(f"<{count}I", body, start + 20 + 8 * count)
    if (
        not _finite(knots)
        or any(b <= a for a, b in itertools.pairwise(knots))
        or counts[0] != degree + 1
        or counts[-1] != degree + 1
        or any(not 1 <= value <= degree for value in counts[1:-1])
    ):
        return None
    return degree, knots, counts, sum(counts) - degree - 1, end


def _spline(body: bytes, start: int, width: int, tail: int):
    """A spline with its poles in the record, of two or three numbers each."""
    lane = _lane(body, start)
    if lane is None:
        return None
    degree, knots, counts, poles, end = lane
    begin = end + (2 if width == 3 else 0)
    if len(body) != begin + 8 * width * poles + tail:
        return None
    values = struct.unpack_from(f"<{width * poles}d", body, begin)
    if not _finite(values):
        return None
    points = [values[k : k + width] for k in range(0, len(values), width)]
    return degree, knots, counts, points, None


def _hermite(knots, values, slopes, bends):
    """The spline of degree 5 with these values and derivatives at the knots."""
    count = len(knots)
    points = list(_hermite_poles(knots, values, slopes, bends))
    return 5, tuple(knots), (6, *([3] * (count - 2)), 6), points, None


def _hermite_3d(body: bytes):
    lane = _lane(body, 0)
    if lane is None:
        return None
    degree, knots, counts, _poles, end = lane
    n = len(knots)
    if (
        degree != 5
        or any(value != 3 for value in counts[1:-1])
        or len(body) != end + 72 * n + 20
        or struct.unpack_from("<H", body, end)[0] != n
        or struct.unpack_from("<H", body, end + 2 + 48 * n)[0] != 1
    ):
        return None
    flat = struct.unpack_from(f"<{6 * n}d", body, end + 2)
    bend = struct.unpack_from(f"<{3 * n}d", body, end + 4 + 48 * n)
    if not _finite((*flat, *bend)):
        return None
    return _hermite(
        knots,
        [flat[i : 3 * n : n] for i in range(n)],
        [flat[3 * n + i :: n] for i in range(n)],
        [bend[i::n] for i in range(n)],
    )


def _hermite_2d(body: bytes):
    """A class-0xa0 curve, whole: the face can use only a part of it."""
    if len(body) < 42:
        return None
    n = struct.unpack_from("<I", body, 12)[0]
    if n < 2 or len(body) != 42 + 60 * n:
        return None
    if struct.unpack_from("<7I", body) != (5, 0, 0, n, 0, 0, 0):
        return None
    knots = (0.0, *struct.unpack_from(f"<{n - 1}d", body, 28))
    counts = struct.unpack_from(f"<{n + 1}I", body, 20 + 8 * n)
    start = 24 + 12 * n
    values = struct.unpack_from(f"<{4 * n}d", body, start)
    bend = struct.unpack_from(f"<{2 * n}d", body, start + 32 * n + 2)
    if (
        counts != (6, *([3] * (n - 2)), 6, n)
        or struct.unpack_from("<H", body, start + 32 * n)[0] != 1
        or not _finite((*knots, *values, *bend))
        or any(b <= a for a, b in itertools.pairwise(knots))
    ):
        return None
    return _hermite(
        knots,
        [values[i : 2 * n : n] for i in range(n)],
        [values[2 * n + i :: n] for i in range(n)],
        [bend[i::n] for i in range(n)],
    )


def _ellipse(body: bytes):
    """A class-0x98 ellipse, or the part of one that the record gives.

    Centre, two half axes, the angle of the first axis on the plane, and the
    two ends of the parameter, which is the angle from the first axis times
    ``hypot(a, b)``.
    """
    if len(body) not in (72, 80) or struct.unpack_from("<2I", body, 16) != (1, 1):
        return None
    cu, cv = struct.unpack_from("<2d", body)
    a, b, tilt, first, last, marker = struct.unpack_from("<6d", body, 24)
    if not _finite((cu, cv, a, b, tilt, first, last)) or min(a, b) <= 0.0:
        return None
    scale = math.hypot(a, b)
    turn = (last - first) / scale
    if marker != 1.0 or not 0.0 < turn <= 2.0 * math.pi * (1.0 + 1e-9):
        return None
    arcs = max(1, math.ceil(turn / (0.5 * math.pi) - 1e-9))
    half = 0.5 * turn / arcs
    cos_tilt, sin_tilt = math.cos(tilt), math.sin(tilt)
    points, weights = [], []
    for index in range(2 * arcs + 1):
        angle = first / scale + index * half
        weight = 1.0 if index % 2 == 0 else math.cos(half)
        x, y = a * math.cos(angle) / weight, b * math.sin(angle) / weight
        points.append(
            (cu + x * cos_tilt - y * sin_tilt, cv + x * sin_tilt + y * cos_tilt)
        )
        weights.append(weight)
    knots = tuple(first + (last - first) * index / arcs for index in range(arcs + 1))
    return 2, knots, (3, *([2] * (arcs - 1)), 3), points, tuple(weights)


_ON_A_PLANE = {
    _SPLINE_2D: lambda body: _spline(body, 2, 2, 37) if body[:2] == b"\0\0" else None,
    e5_planar.SPLINE_PCURVE: _hermite_2d,
    e5_planar.ELLIPSE_PCURVE: _ellipse,
}
_IN_SPACE = {
    _SPLINE_3D: lambda body: _spline(body, 0, 3, 37),
    _HERMITE_3D: _hermite_3d,
}


def _profile(records: dict[int, Record], curve_id: int) -> Profile | None:
    for _ in range(_MAX_WRAPPERS):
        record = records.get(curve_id)
        if record is None:
            return None
        record_class, payload = record
        refs = e5_planar._references(payload)
        if record_class in _IN_SPACE:
            found = _IN_SPACE[record_class](payload[refs[1] :] if refs else payload)
            if found is None:
                return None
            return Profile(*found[:3], tuple(tuple(p) for p in found[3]), found[4])
        if refs is None or len(refs[0]) != 1:
            return None
        curve_id = refs[0][0]
        if record_class in _ON_A_PLANE:
            found, plane = _ON_A_PLANE[record_class](payload[refs[1] :]), records.get(curve_id)
            if found is None or plane is None or plane[0] != e5_planar.PLANE:
                return None
            basis = e5_planar._plane_basis(plane[1])
            if basis is None:
                return None
            origin, u_axis, v_axis = basis
            poles = tuple(
                _along(_along(origin, u_axis, u), v_axis, v) for u, v in found[3]
            )
            return Profile(*found[:3], poles, found[4])
        if record_class != e5_planar.CURVE:
            return None
    return None


def _swept(values: Sequence[float], profile: Profile | None) -> Extrusion | None:
    """The extrusion of a profile: direction, two limits, and the number 1."""
    direction, (low, high, marker) = tuple(values[:3]), values[3:6]
    if (
        profile is None
        or not _finite(values)
        or abs(math.hypot(*direction) - 1.0) > 1e-9
        or marker != 1.0
        or not low < high
    ):
        return None
    return Extrusion(profile.with_short_spans(), direction, (low, high))


def _e5_extrusions(data) -> Iterator[Extrusion | None]:
    records = e5_planar._record_index(data) or {}
    for record_class, payload in records.values():
        refs = e5_planar._references(payload)
        if (
            record_class == e5_planar.EXTRUSION
            and refs is not None
            and len(refs[0]) == 1
            and len(payload) == refs[1] + 80
        ):
            values = struct.unpack_from("<9d", payload, refs[1])
            yield _swept(values, _profile(records, refs[0][0]))


# --- the length-framed records of CATPrtCont ---

_EXTRUSION, _TRIMMED, _PLANE = 0x2C, 0x24, 0x27
_CURVE_3D, _CURVE_2D, _POLES_2D = 0x15, 0x20, 0x21
#: First byte of a payload whose references are ids: how many there are.
_ONE_ID = 0x81
_MIN_RUN = 4


def _frame(data, at: int, limit: int) -> tuple[int, int, int, int] | None:
    """Token, class, and both ends of the payload of the record at ``at``."""
    if at + 5 > limit or data[at + 1] not in (0x03, 0x13, 0x83):
        return None
    family = data[at]
    if 0xA5 <= family <= 0xA8:
        size, width = 4, family - 0xA4
    elif 0xB2 <= family <= 0xB5:
        size, width = 1, family - 0xB1
    else:
        return None
    start = at + 3 + size + width
    end = start + int.from_bytes(data[at + 3 : at + 3 + size], "little")
    if end > limit:
        return None
    return int.from_bytes(data[at + 3 + size : start], "little"), data[at + 2], start, end


class _Frames(Sequence):
    """The frames of one run, as tuples made when they are read.

    A large part has millions of them, and a list of tuples takes several times
    the room of their numbers.
    """

    __slots__ = ("_numbers",)

    def __init__(self, numbers: array.array) -> None:
        self._numbers = numbers

    def __len__(self) -> int:
        return len(self._numbers) // 4

    def __getitem__(self, index: int) -> tuple[int, int, int, int]:
        if not 0 <= index < len(self):
            raise IndexError(index)
        return tuple(self._numbers[4 * index : 4 * index + 4])

    def __iter__(self) -> Iterator[tuple[int, int, int, int]]:
        return zip(*[iter(self._numbers)] * 4)


def _runs(data) -> Iterator[Sequence[tuple[int, int, int, int]]]:
    """Each chain of framed records, one right after the other."""
    for low, high in grid.regions(data):
        at = low
        while at < high:
            run = None
            step = at
            while (frame := _frame(data, step, high)) is not None:
                if run is None:
                    run = array.array("q")
                run.extend(frame)
                step = frame[3]
            if run is not None and len(run) >= 4 * _MIN_RUN:
                yield _Frames(run)
                at = step
            else:
                at += 1


def _step(payload: bytes, at: int) -> tuple[int, int] | None:
    """A reference with no id: how many records on, and where it ends."""
    if at >= len(payload):
        return None
    first = payload[at]
    if first & 3 == 1:
        return -(first >> 2), at + 1
    if first & 3 == 3:
        return (first >> 2) + 1, at + 1
    width = {4: 1, 8: 2, 12: 3, 16: 4}.get(first)
    if width is None or at + 1 + width > len(payload):
        return None
    return -int.from_bytes(payload[at + 1 : at + 1 + width], "little"), at + 1 + width


class _Run:
    """One chain of records, and how its references are followed."""

    def __init__(self, data, run: Sequence[tuple[int, int, int, int]]) -> None:
        self.data, self.run = data, run

    @functools.cached_property
    def by_id(self) -> dict[tuple[int, int], int]:
        found: dict[tuple[int, int], int] = {}
        for index, (token, record_class, _start, _end) in enumerate(self.run):
            found.setdefault((record_class, token), index)
        return found

    def payload(self, index: int) -> bytes:
        _token, _class, start, end = self.run[index]
        return bytes(self.data[start:end])

    def follow(
        self, index: int, classes: Sequence[int], at: int = 0
    ) -> tuple[int, int, bool] | None:
        """The record that the reference at ``at`` names, where the reference
        ends, and whether it is an id.  Its class has to be one of ``classes``."""
        payload = self.payload(index)
        if payload[at : at + 1] == bytes([_ONE_ID]):
            reference = e5_tokens.compact(payload, at + 1, mode=e5_tokens.TagMode.ALL)
            if reference is not None:
                for record_class in classes:
                    target = self.by_id.get((record_class, reference[0]))
                    if target is not None:
                        return target, reference[1], True
            at += 1  # a trimmed curve counts its references in both forms
        reference = _step(payload, at)
        if reference is None or not 0 <= index + reference[0] < len(self.run):
            return None
        target = index + reference[0]
        return (target, reference[1], False) if self.run[target][1] in classes else None


def _counted_lane(body: bytes, at: int):
    """Degree, knots, multiplicities or None, and where the lane ends."""
    if at + 9 > len(body):
        return None
    degree, count = struct.unpack_from("<2I", body, at)
    # A byte 4, or a byte 0 and an integer, go before the knots.  After them, a
    # byte 1, or a byte 0 and the multiplicity of each knot.
    begin = {4: at + 9, 0: at + 13}.get(body[at + 8], len(body))
    after = begin + 8 * count
    if not 1 <= degree <= _MAX_DEGREE or count < 2 or after >= len(body):
        return None
    knots = struct.unpack_from(f"<{count}d", body, begin)
    counts, end = None, after + 1
    if body[after] == 0:
        if end + 4 * count > len(body):
            return None
        counts = struct.unpack_from(f"<{count}I", body, end)
        end += 4 * count
    if (
        body[after] > 1
        or not _finite(knots)
        or any(b <= a for a, b in itertools.pairwise(knots))
    ):
        return None
    return degree, knots, counts, end


def _framed_hermite(body: bytes, at: int, width: int, by_id: bool):
    """A curve of degree 5 with its values and derivatives at the knots."""
    if by_id:
        lane = _packed_lane(body, at, len(body))
        if lane is None:
            return None
        degree, knots, counts, end = lane
        # The count and a byte 1 on a plane, a byte 1 in space; then a byte
        # before the second derivatives, and the two limits and a byte.
        begin, gap, tail = end + (2 if width == 2 else 1), 1, 17
    else:
        lane = _counted_lane(body, at)
        if lane is None:
            return None
        degree, knots, counts, end = lane
        begin, gap, tail = end + (4 if width == 2 else 2), 2, 18
    n = len(knots)
    if (
        degree != 5
        or counts not in (None, (6, *([3] * (n - 2)), 6))
        or len(body) != begin + 24 * width * n + gap + tail
    ):
        return None
    flat = struct.unpack_from(f"<{2 * width * n}d", body, begin)
    bend = struct.unpack_from(f"<{width * n}d", body, begin + 16 * width * n + gap)
    if not _finite((*flat, *bend)):
        return None
    return _hermite(
        knots,
        [flat[i : width * n : n] for i in range(n)],
        [flat[width * n + i :: n] for i in range(n)],
        [bend[i::n] for i in range(n)],
    )


def _framed_poles(body: bytes, at: int):
    """A spline on a plane with its poles in the record."""
    if body[at : at + 2] != b"\0\0":
        return None
    lane = _counted_lane(body, at + 2)
    if lane is None:
        return None
    degree, knots, counts, end = lane
    if counts is None:
        # The curves with no list are C2 at every inner knot.
        inner = max(degree - 2, 1)
        counts = (degree + 1, *([inner] * (len(knots) - 2)), degree + 1)
    if (
        counts[0] != degree + 1
        or counts[-1] != degree + 1
        or any(not 1 <= value <= degree for value in counts[1:-1])
    ):
        return None
    poles = sum(counts) - degree - 1
    if len(body) - end - 16 * poles not in (39, 42, 44):
        return None
    values = struct.unpack_from(f"<{2 * poles}d", body, end)
    if not _finite(values):
        return None
    return degree, knots, counts, [values[k : k + 2] for k in range(0, 2 * poles, 2)], None


def _framed_plane(payload: bytes) -> tuple[Point3, Point3, Point3] | None:
    """Origin and both axes of a class-0x27 plane, whole or compact.

    The compact form has the origin, then one byte.  Its bits 0 to 5 say which
    of the six numbers of the axes are zero and left out, and bit 7 says that
    the four limits are left out too.
    """
    if len(payload) == 121 and payload[0] == 0x80:
        values = struct.unpack_from("<9d", payload, 1)
    elif len(payload) >= 25 and payload[24] & 0x40:
        absent = payload[24]
        count = 6 - (absent & 0x3F).bit_count()
        if len(payload) != 25 + 8 * (count + (0 if absent & 0x80 else 4)):
            return None
        present = iter(struct.unpack_from(f"<{count}d", payload, 25))
        axes = (0.0 if absent >> bit & 1 else next(present) for bit in range(6))
        values = (*struct.unpack_from("<3d", payload), *axes)
    else:
        return None
    origin, u, v = values[:3], values[3:6], values[6:]
    if (
        not _finite(values)
        or abs(math.hypot(*u) - 1.0) > 1e-9
        or abs(math.hypot(*v) - 1.0) > 1e-9
        or abs(_dot(u, v)) > 1e-9
    ):
        return None
    return origin, u, v


def _framed_profile(run: _Run, index: int) -> Profile | None:
    """The profile under one trimmed curve."""
    curve = run.follow(index, (_CURVE_3D, _CURVE_2D, _POLES_2D))
    if curve is None:
        return None
    target, _end, by_id = curve
    record_class, payload = run.run[target][1], run.payload(target)
    if record_class == _CURVE_3D:
        if by_id and payload[:1] != b"\x80":
            return None
        found = _framed_hermite(payload, int(by_id), 3, by_id)
        if found is None:
            return None
        return Profile(*found[:3], tuple(found[3]))
    plane = run.follow(target, (_PLANE,))
    if plane is None:
        return None
    if record_class == _CURVE_2D:
        found = _framed_hermite(payload, plane[1], 2, plane[2])
    else:
        found = None if plane[2] else _framed_poles(payload, plane[1])
    frame = _framed_plane(run.payload(plane[0]))
    if found is None or frame is None:
        return None
    origin, u_axis, v_axis = frame
    poles = tuple(_along(_along(origin, u_axis, u), v_axis, v) for u, v in found[3])
    return Profile(*found[:3], poles)


def _framed_extrusions(data) -> Iterator[Extrusion | None]:
    for frames in _runs(data):
        run = _Run(data, frames)
        for index, (_token, record_class, start, end) in enumerate(frames):
            if record_class != _EXTRUSION:
                continue
            trimmed = run.follow(index, (_TRIMMED,))
            if trimmed is None:
                continue
            target, after, by_id = trimmed
            if end - start != after + (74 if by_id else 80):
                continue
            values = struct.unpack_from("<9d", run.payload(index), after)
            yield _swept(values, _framed_profile(run, target))


def read_stored_extrusions(data) -> tuple[Extrusion, ...]:
    """The extruded surfaces that the part stores, each one once.

    ``data`` has to be the part with its split streams rebuilt
    (:func:`catpart.stream_pieces.in_one_piece`): a reference that counts
    records goes wrong when a piece of the stream is in another place.
    """
    found = (*_e5_extrusions(data), *_framed_extrusions(data))
    return tuple(dict.fromkeys(item for item in found if item is not None))
