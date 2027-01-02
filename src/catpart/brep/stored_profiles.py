"""The curves, revolutions and extrusions that a part stores as exact records.

A part keeps its exact model in one of two stores, and both hold the same laws
in another spelling:

=====================  ==========  =============================
record                 E5 class    class of the length-framed one
=====================  ==========  =============================
3D B-spline curve      ``0x82``    ``0x16``
3D quintic Hermite     ``0x78``    ``0x15``
surface of revolution  ``0xd3``    ``0x2d``
extruded surface       ``0xd2``    ``0x2c``
=====================  ==========  =============================

**E5 records** (:mod:`catpart.geometry.e5_planar`) write each integer as u32 or
u16, and each reference as the id of a record.

**Length-framed records** of ``CATPrtCont``
(``docs/evidence/2026-11-19-bulk-stream.md``) stand in runs.  In a run *with
ids* every token has four bytes and is the id.  In a run *without ids* the
token is the step from the id of the record before, and a reference is the
step back from the record that holds it.  A step is one signed number: the two
low bits of its first byte say where the value is (1 and 3: in the other six
bits; 0 and 2: in the next bytes, whose count is in the other six bits), and
in 2 and 3 it is ``-(value + 1)``.  The numbers inside a payload use the same
code, or u32.

The laws, after the reference to the profile curve:

* **extrusion**: unit direction, ``v_min``, ``v_max``, ``1.0``, ``0.0``, start
  and end on the profile, and the number of the knot segment of each of them;
* **revolution**: origin, axes U, V and W (the axis), ``u_min``, ``u_max``,
  start and end on the profile, their two segments, a scale, ``1.0``, ``1.0``,
  ``0.0``, the knot of the profile that starts segment 1, and one f64 that is
  not decoded.  The angle is ``u / scale``, and it is 0 where the profile is;
* **B-spline curve**: degree, knots, multiplicities, 3D poles, then the used
  range, by segment too;
* **Hermite curve**: knots, then x, y, z, their first derivatives and their
  second derivatives at the knots, and the used range.  With knots of
  multiplicity three it is a B-spline of degree 5, and it is given as one.

Every reader wants the exact length and gives None for any other payload.
An id can repeat in a store: then it does not say which record it names, and
the user of a ``profile`` has to look for that.
A second reader of the extrusion is in work for the STEP writer (#861);
:func:`read_extrusion` stands alone so that one of the two can go.

Evidence: ``docs/evidence/2026-12-22-dyn-912-stored-profiles.md``.
"""

from __future__ import annotations

import array
import dataclasses
import math
import re
import struct
from collections.abc import Iterator

from catpart.brep import spline_geometry
from catpart.geometry import e5_tokens, grid

Point3 = tuple[float, float, float]

BSPLINE, HERMITE, EXTRUSION, REVOLUTION = 0x82, 0x78, 0xD2, 0xD3
#: Class of a length-framed record -> its E5 twin.
FRAMED_CLASSES = {0x16: BSPLINE, 0x15: HERMITE, 0x2C: EXTRUSION, 0x2D: REVOLUTION}

UNIT_TOL = 1e-9  # the frame tolerance of catpart.geometry.e5_planar
MAX_DEGREE = 15
MAX_KNOTS = 4096
#: A longer frame is a wrong read (the limit of the bulk-stream probe).
MAX_PAYLOAD = 1 << 20
#: A shorter run of frames can be an accident, so only its own laws count.
MIN_RUN = 3

_FRAME_START = re.compile(rb"[\xa5-\xa8\xb2-\xb5][\x03\x13\x83]", re.DOTALL)


@dataclasses.dataclass(frozen=True)
class StoredCurve:
    """A non-rational 3D B-spline curve.  ``used`` is the range in use.

    ``base`` is the index of the knot that starts segment 1.
    """

    degree: int
    knots: tuple[float, ...]
    multiplicities: tuple[int, ...]
    poles: tuple[Point3, ...]
    used: tuple[float, float]
    base: int = 0

    def evaluate(self, parameter: float) -> Point3:
        return spline_geometry.curve_evaluate(
            {
                "degree": self.degree,
                "control_points": self.poles,
                "knots": self.knots,
                "multiplicities": self.multiplicities,
            },
            parameter,
        )


@dataclasses.dataclass(frozen=True)
class ProfileRange:
    """The part of the profile in use: offsets inside two knot segments.

    Segment 1 starts at knot ``base`` of the profile, counted from zero.  An
    extrusion does not say which one that is: there ``base`` is None, and the
    profile has to give it.
    """

    start: float
    end: float
    first_segment: int
    last_segment: int
    base: int | None = None

    def on_knots(self, knots: tuple[float, ...], base: int = 0) -> tuple[float, float] | None:
        """The range as two parameters of a curve with these knots."""
        base = base if self.base is None else self.base
        if base + self.last_segment >= len(knots):
            return None
        return (
            knots[base + self.first_segment - 1] + self.start,
            knots[base + self.last_segment - 1] + self.end,
        )


@dataclasses.dataclass(frozen=True)
class StoredExtrusion:
    """The profile moved along ``direction`` by ``v_min`` to ``v_max``."""

    direction: Point3
    v_min: float
    v_max: float
    range: ProfileRange

    def point(self, profile_point: Point3, v: float) -> Point3:
        return tuple(p + v * d for p, d in zip(profile_point, self.direction))


@dataclasses.dataclass(frozen=True)
class StoredRevolution:
    """The profile turned about the line through ``origin`` along ``axis``.

    The angle is 0 where the profile is, and it grows from ``u_axis`` to
    ``v_axis``.
    """

    origin: Point3
    u_axis: Point3
    v_axis: Point3
    axis: Point3
    u_min: float
    u_max: float
    scale: float
    range: ProfileRange

    @property
    def angles(self) -> tuple[float, float]:
        return self.u_min / self.scale, self.u_max / self.scale

    def point(self, profile_point: Point3, u: float) -> Point3:
        offset = tuple(p - o for p, o in zip(profile_point, self.origin))
        x, y, height = (_dot(offset, a) for a in (self.u_axis, self.v_axis, self.axis))
        cos, sin = math.cos(u / self.scale), math.sin(u / self.scale)
        x, y = x * cos - y * sin, x * sin + y * cos
        return tuple(
            o + x * a + y * b + height * c
            for o, a, b, c in zip(self.origin, self.u_axis, self.v_axis, self.axis)
        )


@dataclasses.dataclass(frozen=True)
class StoredProfile:
    """One record: where it is, what it holds and which curve it names.

    ``run`` is 0 for the E5 store and counts the runs of framed records from
    1.  ``record_id`` and ``profile`` are ids of that run, and ``has_ids``
    says if the file writes them or only the steps between them.
    """

    run: int
    has_ids: bool
    record_id: int
    record_class: int
    item: StoredCurve | StoredExtrusion | StoredRevolution
    profile: int | None = None


@dataclasses.dataclass(frozen=True)
class FramedRecord:
    """One length-framed record, with the id that its run gives it.

    ``payload`` is a view of the file.  In a hostile file many frames can say
    that they are long and lie one over the other, so none of them is copied.
    """

    record_id: int
    record_class: int
    payload: memoryview
    has_ids: bool

    def reference(self) -> tuple[int, int] | None:
        """The id of the one record that it names, and where the rest starts."""
        if self.has_ids:
            if self.payload[:1] != b"\x81":
                return None
            return e5_tokens.compact(self.payload, 1, mode=e5_tokens.TagMode.ALL)
        step = read_step(self.payload, 0)
        return step and (self.record_id - step[0], step[1])


def read_step(data: bytes | memoryview, offset: int) -> tuple[int, int] | None:
    """A signed number of the framed records, and the offset after it."""
    if offset >= len(data):
        return None
    kind, value = data[offset] & 3, data[offset] >> 2
    offset += 1
    if kind in (0, 2):
        size = value
        if not 1 <= size <= 3 or offset + size > len(data):
            return None
        value = int.from_bytes(data[offset : offset + size], "little")
        offset += size
    return (value if kind < 2 else -value - 1), offset


class _Reader:
    """Reads a payload from left to right.  A bad read raises ``ValueError``."""

    def __init__(self, data: bytes | memoryview, compact: bool):
        self.data = data
        self.compact = compact
        self.offset = 0

    def raw(self, layout: str) -> tuple:
        try:
            values = struct.unpack_from("<" + layout, self.data, self.offset)
        except struct.error as error:
            raise ValueError("short payload") from error
        self.offset += struct.calcsize("<" + layout)
        return values

    def floats(self, count: int) -> tuple[float, ...]:
        values = self.raw(f"{count}d")
        if not all(map(math.isfinite, values)):
            raise ValueError("not finite")
        return values

    def points(self, count: int) -> tuple[Point3, ...]:
        flat = self.floats(3 * count)
        return tuple(zip(flat[::3], flat[1::3], flat[2::3]))

    def integers(self, count: int, wide: str = "I") -> tuple[int, ...]:
        """Numbers in the code of the record: compact, or ``wide``."""
        if not self.compact:
            return self.raw(f"{count}{wide}")
        out = []
        for _ in range(count):
            step = read_step(self.data, self.offset)
            if step is None or step[0] < 0:
                raise ValueError("bad number")
            out.append(step[0])
            self.offset = step[1]
        return tuple(out)

    def want(self, *choices: bytes) -> None:
        for choice in choices:
            if self.data[self.offset : self.offset + len(choice)] == choice:
                self.offset += len(choice)
                return
        raise ValueError("other mark")

    def end(self) -> None:
        if self.offset != len(self.data):
            raise ValueError("other length")


def _first(readers) -> object | None:
    """The result of the first reader that takes the payload whole."""
    for reader in readers:
        try:
            return reader()
        except ValueError:
            continue
    return None


def _need(condition: bool) -> None:
    if not condition:
        raise ValueError("law broken")


def _dot(a: Point3, b: Point3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _profile_range(
    limits: tuple[float, float], segments: tuple[int, int], base: int | None = None
) -> ProfileRange:
    (start, end), (first, last) = limits, segments
    _need(1 <= first <= last <= MAX_KNOTS)
    _need(first < last or start < end)
    return ProfileRange(start, end, first, last, base)


def read_extrusion(body: bytes | memoryview) -> StoredExtrusion | None:
    """The payload of an extrusion after its reference (``0xd2``, ``0x2c``)."""

    def read(compact: bool) -> StoredExtrusion:
        reader = _Reader(body, compact)
        (direction,) = reader.points(1)
        v_min, v_max, one, zero, *limits = reader.floats(6)
        segments = reader.integers(2)
        reader.end()
        _need(abs(_dot(direction, direction) - 1.0) <= UNIT_TOL)
        _need(v_min < v_max and (one, zero) == (1.0, 0.0))
        return StoredExtrusion(direction, v_min, v_max, _profile_range(limits, segments))

    return _first((lambda: read(False), lambda: read(True)))


def read_revolution(body: bytes | memoryview) -> StoredRevolution | None:
    """The payload of a revolution after its reference (``0xd3``, ``0x2d``)."""

    def read(compact: bool) -> StoredRevolution:
        reader = _Reader(body, compact)
        origin, u_axis, v_axis, axis = reader.points(4)
        u_min, u_max, *limits = reader.floats(4)
        segments = reader.integers(2)
        scale, *marks = reader.floats(4)
        (base,) = reader.integers(1)
        _need(base <= MAX_KNOTS)
        reader.floats(1)
        reader.end()
        for first, second in ((u_axis, v_axis), (u_axis, axis), (v_axis, axis)):
            _need(abs(_dot(first, second)) <= UNIT_TOL)
        for unit in (u_axis, v_axis, axis):
            _need(abs(_dot(unit, unit) - 1.0) <= UNIT_TOL)
        cross = (
            u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
            u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
            u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
        )
        _need(math.dist(cross, axis) <= UNIT_TOL)
        _need(scale > 0.0 and marks == [1.0, 1.0, 0.0])
        _need(0.0 < (u_max - u_min) / scale <= 2.0 * math.pi * (1.0 + 1e-7))
        used = _profile_range(limits, segments, base)
        return StoredRevolution(origin, u_axis, v_axis, axis, u_min, u_max, scale, used)

    return _first((lambda: read(False), lambda: read(True)))


def _knots(reader: _Reader, count: int) -> tuple[float, ...]:
    """Knots that grow.  A wrong record stops at the first one that does not."""
    _need(2 <= count <= MAX_KNOTS)
    knots = [*reader.floats(1)]
    for _ in range(count - 1):
        knots += reader.floats(1)
        _need(knots[-2] < knots[-1])
    return tuple(knots)


def _lane(reader: _Reader) -> tuple[int, int, tuple[float, ...], tuple[int, ...], int]:
    """Degree, a flag, knots, multiplicities and the knot that starts segment 1."""
    degree, zero, flag, count, base = reader.integers(5)
    _need(1 <= degree <= MAX_DEGREE and zero == 0 and flag in (0, 1))
    knots = _knots(reader, count)
    _need(base < count - 1)
    multiplicities = reader.integers(count)
    _need(multiplicities[0] == multiplicities[-1] == degree + 1)
    _need(all(1 <= m <= degree for m in multiplicities[1:-1]))
    return degree, flag, knots, multiplicities, base


def read_bspline(body: bytes | memoryview) -> StoredCurve | None:
    """A B-spline curve record (``0x82``, ``0x16``), after its empty reference list.

    The framed form without ids leaves the multiplicities out.  It was only
    seen with two knots, where they can only be full, so any other count is
    refused.  With the flag of the lane set, the number after the used range
    can be other than 1.0; what it says is not known.
    """

    def read(compact: bool, short: bool) -> StoredCurve:
        reader = _Reader(body, compact)
        if short:
            degree, count = reader.integers(2)
            _need(1 <= degree <= MAX_DEGREE and count == 2)
            reader.want(b"\x0c")
            knots = _knots(reader, count)
            multiplicities = (degree + 1, degree + 1)
            flag = 0
        else:
            degree, flag, knots, multiplicities, base = _lane(reader)
            _need(base == 0)
        reader.want(b"\x01" if compact else b"\x00\x00")
        poles = reader.points(sum(multiplicities) - degree - 1)
        segments = reader.integers(2, "H")
        *limits, number, zero = reader.floats(4)
        reader.want(b"\x00\x07" if compact else b"\x00")
        reader.end()
        _need(zero == 0.0 and (number == 1.0 or flag == 1 and number > 0.0))
        used = _profile_range(limits, segments).on_knots(knots)
        return _curve(degree, knots, multiplicities, poles, used)

    return _first((lambda: read(False, False), lambda: read(True, False), lambda: read(True, True)))


def _curve(degree, knots, multiplicities, poles, used, base=0) -> StoredCurve:
    _need(used is not None)
    # Finite derivatives can still give a pole that is too large.
    _need(all(math.isfinite(value) for pole in poles for value in pole))
    slack = 1e-9 * max(1.0, abs(knots[0]), abs(knots[-1]))
    _need(knots[0] - slack <= used[0] < used[1] <= knots[-1] + slack)
    return StoredCurve(degree, knots, multiplicities, poles, used, base)


def read_hermite(body: bytes | memoryview) -> StoredCurve | None:
    """A Hermite curve record (``0x78``, ``0x15``), after its empty reference list."""

    def read(compact: bool, short: bool) -> StoredCurve:
        reader = _Reader(body, compact)
        base = 0
        if short:
            degree, count = reader.integers(2)
            if compact:
                reader.want(b"\x0c")
            elif reader.raw("B") == (0,):
                (base,) = reader.raw("I")
            else:
                reader.offset -= 1
                reader.want(b"\x04")
            _need(degree == 5)
            knots = _knots(reader, count)
            _need(base < count - 1)
            if not compact:
                reader.want(b"\x01")
        else:
            degree, flag, knots, multiplicities, base = _lane(reader)
            count = len(knots)
            _need(degree == 5 and flag == 0 and all(m == 3 for m in multiplicities[1:-1]))
        _need(reader.integers(1, "H") == (count,))
        values = [reader.floats(count) for _ in range(6)]
        _need(reader.integers(1, "H") == (1,))
        values += [reader.floats(count) for _ in range(3)]
        used = reader.floats(2)
        if compact:
            reader.want(b"\x07")
        elif short:
            reader.want(b"\xfe\xff")
        reader.end()
        poles = _hermite_poles(knots, *(list(zip(*values[i : i + 3])) for i in (0, 3, 6)))
        multiplicities = (6, *[3] * (count - 2), 6)
        return _curve(5, knots, multiplicities, poles, used, base)

    ways = ((False, False), (False, True), (True, False), (True, True))
    return _first([lambda way=way: read(*way) for way in ways])


def _hermite_poles(knots, points, firsts, seconds) -> tuple[Point3, ...]:
    """The poles of the quintic with these points and derivatives.

    With a triple knot ``t``, the three poles at it are the blossom of the
    curve at ``(t, t, t, a, b)``, with ``a`` and ``b`` the knots beside it.
    """
    poles = []
    for index, knot in enumerate(knots):
        back = knots[max(index - 1, 0)] - knot
        ahead = knots[min(index + 1, len(knots) - 1)] - knot
        for a, b in ((back, back), (back, ahead), (ahead, ahead)):
            poles.append(
                tuple(
                    p + d * (a + b) / 5.0 + s * a * b / 20.0
                    for p, d, s in zip(points[index], firsts[index], seconds[index])
                )
            )
    return tuple(poles)


_CURVES = {BSPLINE: read_bspline, HERMITE: read_hermite}
_SURFACES = {EXTRUSION: read_extrusion, REVOLUTION: read_revolution}


def _frame(data, offset: int, end: int) -> tuple[int, int, int] | None:
    """Width of the token, start and end of the payload of the frame there."""
    if offset + 5 > end or data[offset + 1] not in (0x03, 0x13, 0x83):
        return None
    head = data[offset]
    if 0xA5 <= head <= 0xA8:
        width, start = head - 0xA4, offset + 7
        size = int.from_bytes(data[offset + 3 : offset + 7], "little")
    elif 0xB2 <= head <= 0xB5:
        width, start = head - 0xB1, offset + 4
        size = data[offset + 3]
    else:
        return None
    start += width
    if size > MAX_PAYLOAD or start + size > end:
        return None
    return width, start, start + size


def framed_runs(data, classes=None) -> Iterator[list[FramedRecord]]:
    """The runs of length-framed records of ``CATPrtCont``, with their ids.

    Fewer than :data:`MIN_RUN` frames in a row can be an accident.  Then the
    first one is given alone, and the search goes on one byte later.

    With ``classes``, a run holds only its records of those classes, and can be
    empty.  The runs are the same ones, so their numbers do not move.  A large
    part has millions of records, and only a few of them are wanted.
    """
    view = memoryview(data)
    for region_start, region_end in grid.regions(data):
        position = region_start
        while (match := _FRAME_START.search(data, position, region_end)) is not None:
            position = match.start()
            # Class, width, start and end of each frame, one after the other:
            # a list of tuples takes several times the room.
            frames = array.array("q")
            while (frame := _frame(data, position, region_end)) is not None:
                frames.extend((data[position + 2], *frame))
                position = frame[2]
            if len(frames) < 4 * MIN_RUN:
                del frames[4:]
                position = match.start() + 1
            found, run = _with_ids(view, frames, classes)
            if found:
                yield run


def _with_ids(view: memoryview, frames, classes) -> tuple[int, list[FramedRecord]]:
    """How many frames have an id, and the records of the wanted ones."""
    has_ids = all(width == 4 for width in frames[1::4])
    run = []
    found = current = 0
    for record_class, width, start, end in zip(*[iter(frames)] * 4):
        token = view[start - width : start]
        if has_ids:
            current = int.from_bytes(token, "little")
        else:
            step = read_step(token, 0)
            if step is None or step[1] != width:
                break
            current += step[0]
        found += 1
        if classes is None or record_class in classes:
            run.append(FramedRecord(current, record_class, view[start:end], has_ids))
    return found, run


def e5_records(data) -> list[tuple[int, int, bytes]]:
    """Id, class and payload of every E5 record.

    ``CATTTRSCont`` is only read when ``CATPrtCont`` has none, as in
    ``e5_planar._record_index``.  That index gives nothing for a part where an
    id repeats.  Here all the records are given.
    """
    for container in ("CATPrtCont", "CATTTRSCont"):
        found = [
            (int.from_bytes(data[payload - 4 : payload], "little"), kind, bytes(data[payload:end]))
            for low, high in grid.regions(data, container)
            for _run, payload, end, kind in grid._records(data, low, high)
        ]
        if found:
            return found
    return []


def _stored(run: int, has_ids: bool, record_id: int, record_class: int, payload, reference):
    """The record as a :class:`StoredProfile`, or None when a law does not hold."""
    if record_class in _CURVES:
        item = _CURVES[record_class](payload)
        return item and StoredProfile(run, has_ids, record_id, record_class, item)
    if reference is None:
        return None
    item = _SURFACES[record_class](payload[reference[1] :])
    return item and StoredProfile(run, has_ids, record_id, record_class, item, reference[0])


def stored_profiles(data) -> Iterator[StoredProfile]:
    """Every stored curve, revolution and extrusion of the part whose law holds."""
    for record_id, record_class, payload in e5_records(data):
        if record_class in _CURVES and payload[:1] == b"\x80":
            record = _stored(0, True, record_id, record_class, payload[1:], None)
        elif record_class in _SURFACES and payload[:1] == b"\x81":
            record = _stored(
                0,
                True,
                record_id,
                record_class,
                payload,
                e5_tokens.compact(payload, 1, mode=e5_tokens.TagMode.ALL),
            )
        else:
            continue
        if record:
            yield record
    for number, run in enumerate(framed_runs(data, FRAMED_CLASSES), start=1):
        for frame in run:
            record_class = FRAMED_CLASSES[frame.record_class]
            payload = frame.payload
            if record_class in _CURVES and frame.has_ids:
                if payload[:1] != b"\x80":
                    continue
                payload = payload[1:]
            reference = frame.reference() if record_class in _SURFACES else None
            place = number, frame.has_ids, frame.record_id
            if record := _stored(*place, record_class, payload, reference):
                yield record
