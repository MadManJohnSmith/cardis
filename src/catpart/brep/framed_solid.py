"""The solid that the length-framed records of ``CATPrtCont`` store.

A part of an older version has no E5 store, and keeps the same solid in
records of one byte of class (:mod:`catpart.brep.stored_extrusions` reads their
frames).  They say what the E5 ones say, in another writing, so this module
gives each one its E5 class and payload, and
:mod:`catpart.brep.stored_solid` writes the solid with no change.

The records have two forms:

* **With ids.** The token of a record is its id, and a reference is an id, as
  in E5.
* **With positions.** The token says how far the record goes on from the
  position of the one before it, and a reference says how far the named record
  is.  Both are one number with a sign.  The low two bits of its first byte say
  how it is written: ``01`` and ``11`` are the two signs, with the size in the
  other six bits, and ``00`` and ``10`` are the same two signs with the size in
  the next bytes, one for each 4 in the first byte.  A size with the second
  sign is one more.  Records can come out of order, and two of them never have
  one position.

The senses of a loop or a shell are one bit each in the form with positions,
and an integer can be packed in one byte in the form with ids.

Evidence: docs/evidence/2026-12-23-dyn-935-framed-solids.md.
"""

from __future__ import annotations

import itertools
import math
import struct
from collections.abc import Callable, Sequence

from catpart.brep.exact_types import ExactStepExport, FaceGroup
from catpart.brep.stored_extrusions import _counted_lane, _framed_plane, _runs
from catpart.brep.stored_solid import MADE_SURFACES, MOVED, stored_solid_step, swept_limits
from catpart.brep.stored_topology import (
    BODY,
    CELL,
    EDGE,
    FACE,
    LOOP,
    LUMP,
    SHELL,
    Records,
    compact,
    references,
)
from catpart.stream_pieces import in_one_piece

CURVE = 0x1BF
PARAMETER = 0x0E
_EDGE, _LINE, _PARAMETER = 0x5E, 0x18, 0x06
#: The E5 class of a curve that is the forms it has on its faces.
_CURVE = 0x1BF
#: Framed class -> E5 class, for the records that a solid is made of.
E5_CLASS = {
    0x5B: BODY,
    0x65: LUMP,
    0x60: CELL,
    0x61: SHELL,
    0x5F: FACE,
    0x62: LOOP,
    0x5E: EDGE,
    0x23: CURVE,
    0x24: CURVE,
    0x25: CURVE,
    0x06: PARAMETER,
    0x18: 0x96,
    0x19: 0x97,
    0x1A: 0x98,
    0x20: 0xA0,
    0x21: 0xAA,
    0x0E: 0x82,
    0x15: 0x78,
    0x16: 0x82,
    0x27: 0xC8,
    0x28: 0xC9,
    0x29: 0xCA,
    0x2A: 0xCB,
    0x2B: 0xCC,
    0x2C: 0xD2,
    0x2D: 0xD3,
    0x2E: 0xD4,
    0x30: 0xD6,
    0x31: 0xD7,
    0x32: 0xD8,
    0x34: 0xE7,
    0x37: 0xF1,
    0x38: 0xF2,
    0x39: 0xF3,
    0x3B: 0xD4,
    0x3D: MOVED,
    0x40: 0xF4,
}
#: The classes with no count before their references, in the form with positions.
_FIXED = {
    0x18: 1,
    0x19: 1,
    0x1A: 1,
    0x20: 1,
    0x21: 1,
    0x2C: 1,
    0x2D: 1,
    0x2E: 1,
    0x30: 2,
    0x31: 1,
}
_NONE = frozenset({0x0E, 0x15, 0x16, 0x27, 0x28, 0x29, 0x2A, 0x2B, 0x32, 0x34, 0x39})
_WIDEST = 4


def _signed(data: Sequence[int], at: int) -> tuple[int, int] | None:
    """A number with its sign, and where it ends."""
    if at >= len(data):
        return None
    first = data[at]
    at += 1
    if first & 1:
        size = first >> 2
    else:
        width = first >> 2
        if not 1 <= width <= _WIDEST or at + width > len(data):
            return None
        size = int.from_bytes(bytes(data[at : at + width]), "little")
        at += width
    return (-size - 1 if first & 2 else size), at


def _named(ids: Sequence[int]) -> bytes:
    """A list of ids as an E5 record writes it."""
    count = bytes([0x80 + len(ids)]) if len(ids) < 0x80 else b"\x78" + struct.pack("<I", len(ids))
    return count + b"".join(b"\x78" + struct.pack("<I", i) for i in ids)


# -- the payload of each class, after its references --------------------------


def _bits(rest: bytes, count: int, first: int) -> tuple[int, ...] | None:
    """``count`` senses of one bit each from bit ``first``; a two-byte end follows."""
    size = (first + count + 7) // 8
    if len(rest) - size < 1:
        return None
    flags = int.from_bytes(rest[:size], "little") >> first
    return tuple(1 if flags >> index & 1 else -1 for index in range(count))


def _shell(count: int, tail: bytes, by_id: bool) -> bytes | None:
    if by_id:
        head = compact(tail, 0)
        if head is None or head[0] != count:
            return None
        rest = tail[head[1] :]
        if len(rest) == 2 * (count + 2):
            return tail
        side = _signed(rest, 0)
        if side is None or len(rest) != side[1] + 2 * count + 1:
            return None
        senses = struct.unpack_from(f"<{count}h", rest, side[1])
        number = side[0]
    else:
        senses = _bits(tail, count, 4)
        number = {1: 1, 3: 3, 15: -1}.get(tail[0] & 15) if tail else None
        if senses is None or number is None:
            return None
    return _named_count(count) + struct.pack(f"<{count + 2}h", number, *senses, 0)


def _loop(count: int, tail: bytes, by_id: bool) -> bytes | None:
    """A loop has a sense, and each edge has three.

    The edge goes on the hand of the loop times its second and third senses,
    about the normal of the surface.  The early form with ids has no second one.
    """
    head = compact(tail, 0)
    if head is None or 2 * head[0] not in (count, count - 1):
        return None
    edges, rest = head[0], tail[head[1] :]
    whole = 1
    if by_id:
        # One number of two bytes, or three of one byte, come before the senses.
        if len(rest) >= 2 + 6 * edges and rest[:2] in (b"\x01\0", b"\xff\xff"):
            whole = struct.unpack_from("<h", rest)[0]
            senses = struct.unpack_from(f"<{3 * edges}h", rest, 2)
            return _uses(edges, [whole * sense for sense in senses[2::3]])
        at = 0
        for _ in range(3):
            number = _signed(rest, at)
            if number is None:
                return None
            if not at:
                whole = number[0]
            at = number[1]
        if len(rest) < at + 6 * edges:
            return None
        senses = struct.unpack_from(f"<{3 * edges}h", rest, at)
    else:
        senses = _bits(rest, 3 * edges, 8)
        if senses is None:
            return None
        whole = -1 if rest[0] & 0x80 else 1
    if whole not in (1, -1):
        return None
    return _uses(edges, [whole * a * b for a, b in zip(senses[1::3], senses[2::3])])


def _uses(edges: int, uses: Sequence[int]) -> bytes:
    """The end of an E5 loop: its number, and three senses for each edge."""
    senses = [value for use in uses for value in (1, 1, use)]
    return _named_count(edges) + struct.pack(f"<{3 * edges + 1}h", 1, *senses)


def _named_count(count: int) -> bytes:
    return bytes([0x80 + count]) if count < 0x80 else b"\x78" + struct.pack("<I", count)


def _face(_count: int, _tail: bytes, _by_id: bool) -> bytes | None:
    """The own sense of a face is already in the senses of these loops."""
    return struct.pack("<h", 1)


def _lump(count: int, tail: bytes, _by_id: bool) -> bytes | None:
    first = _signed(tail, 0)
    if first and first[0] == count and _signed(tail, first[1]) == (3, len(tail)):
        return struct.pack("<Ih", count, 3)
    return tail


def _parameter(count: int, tail: bytes, by_id: bool) -> bytes | None:
    """One number and one mark for each curve.  The mark is a segment of its knots."""
    at = 0
    if by_id:
        head = compact(tail, 0)
        if head is None or head[0] != count:
            return None
        at = head[1]
    out = []
    if len(tail) - at == 12 * count:
        out = [tail[at + 12 * i : at + 12 * i + 12] for i in range(count)]
    else:
        for _ in range(count):
            mark = _signed(tail, at + 8)
            if mark is None or mark[0] < -_MOST_BEFORE:
                return None
            out.append(tail[at : at + 8] + struct.pack("<i", mark[0]))
            at = mark[1]
        if at != len(tail):
            return None
    return struct.pack("<I", count) + b"".join(out)


def _line_form(_count: int, tail: bytes, _by_id: bool) -> bytes | None:
    if len(tail) % 8 == 1 and tail[0] & 3 == 1 and len(tail) in (25, 49):
        kind, body = tail[0] >> 2, tail[1:]
    elif len(tail) % 8 == 2:
        kind, body = int.from_bytes(tail[:2], "little"), tail[2:]
    else:
        return None
    if kind == 0 and len(body) == 48:
        return body
    if kind not in (1, 2) or len(body) != 24:
        return None
    return _line(kind, *struct.unpack("<3d", body))


def _line(kind: int, fixed: float, low: float, high: float) -> bytes:
    """A line where only v (kind 1) or only u (kind 2) changes."""
    if kind == 1:
        return struct.pack("<6d", fixed, 0.0, 0.0, 1.0, low, high)
    return struct.pack("<6d", 0.0, fixed, 1.0, 0.0, low, high)


#: Cone, sphere and torus: the length, where the four limits are, and the
#: length of a radian for the ones that are angles.
_ROUND = {
    0xCA: (185, (14, 15, 16, 17), (18, 18, None, None)),
    0xCB: (153, (13, 14, 15, 16), (17, 17, 17, 17)),
    0xCC: (201, (14, 15, 18, 19), (22, 22, 23, 23)),
}


def _extent(records: Records, place: int) -> tuple[float, ...] | None:
    """The limits of u and v of a surface, as its record has them."""
    record_class, payload = records.get(place, (0, b""))
    for _ in range(4):
        if record_class not in MADE_SURFACES and record_class != 0xD7:
            break
        named = references(payload)
        if named is None or not named[0]:
            return None
        record_class, payload = records.get(named[0][0], (0, b""))
    if record_class == 0xC8 and len(payload) >= 105:
        return struct.unpack_from("<4d", payload, 73)
    if record_class == 0xC9 and len(payload) >= 113:
        return struct.unpack_from("<4d", payload, 81)
    if record_class in _ROUND:
        length, angles, scales = _ROUND[record_class]
        if len(payload) != length:
            return None
        values = struct.unpack_from(f"<{length // 8}d", payload, 1)
        return tuple(
            values[at] * (1.0 if scale is None else values[scale])
            for at, scale in zip(angles, scales)
        )
    if record_class in (0xD8, 0xF3):
        return swept_limits(record_class, payload)
    if record_class == 0xE7:
        found, at = [], 1
        for _ in range(2):
            if at + 28 > len(payload):
                return None
            count = struct.unpack_from("<I", payload, at + 12)[0]
            last_off = at + 12 + 8 * count
            if count < 2 or last_off + 8 > len(payload):
                return None
            found += [
                struct.unpack_from("<d", payload, at + 20)[0],
                struct.unpack_from("<d", payload, last_off)[0],
            ]
            at += 20 + 12 * count
        return tuple(found)
    return None


def _short_line(tail: bytes, extent: tuple[float, ...] | None) -> bytes | None:
    """A line form of one byte and the numbers that its surface does not give.

    The low two bits of the byte are the kind.  With one of the two parameters
    fixed, bits 2, 3 and 4 say that the low limit, the high limit and the fixed
    one are the ends of the surface.  Any other line has its two limits, its
    start and its direction.  Bits 6 and 7 are the directions -v and -u.  Bit 3
    says that the high limit is the low one with the other sign.  With bit 2 the
    line goes from end to end of the surface and starts in the middle; bits 4
    and 5 are for the low and the high end of the other parameter.
    """
    if not tail or (len(tail) - 1) % 8 != 0:
        return None
    flags, kind = tail[0], tail[0] & 3
    left = list(struct.unpack_from(f"<{(len(tail) - 1) // 8}d", tail, 1))[::-1]
    if kind == 3 or flags & (4 if kind == 0 else 0x1C) and extent is None:
        return None
    ends = extent or (0.0,) * 4
    try:
        if kind:
            if flags >> 5:
                return None
            across, along = (ends[:2], ends[2:]) if kind == 1 else (ends[2:], ends[:2])
            fixed = across[0] if flags & 16 else left.pop()
            low = along[0] if flags & 4 else left.pop()
            high = along[1] if flags & 8 else left.pop()
            return None if left else _line(kind, fixed, low, high)
        way = {0: None, 1: (0.0, -1.0), 2: (-1.0, 0.0)}.get(flags >> 6)
        if flags >> 6 == 3:
            return None
        if flags & 4:
            if way is None or flags & 0x30 not in (0x10, 0x20):
                return None
            along, across = (ends[:2], ends[2:]) if way[0] else (ends[2:], ends[:2])
            high = (along[1] - along[0]) / 2.0
            low = -high
            start = [(along[0] + along[1]) / 2.0, across[1 if flags & 32 else 0]]
            if way[1]:
                start.reverse()
        else:
            if flags & 0x30:
                return None
            low = left.pop()
            high = -low if flags & 8 else left.pop()
            start = [left.pop(), left.pop()]
        if way is None:
            way = (left.pop(), left.pop())
        return None if left else struct.pack("<6d", *start, *way, low, high)
    except IndexError:
        return None


def _arc_form(_count: int, tail: bytes, _by_id: bool) -> bytes | None:
    """Centre, two ones, radius, two limits, a 1.0 and an end of eight bytes."""
    if len(tail) in (56, 64):
        return tail
    return _short_conic(tail, 3)


def _ellipse_form(_count: int, tail: bytes, _by_id: bool) -> bytes | None:
    """The same with two half axes and a tilt."""
    if len(tail) in (72, 80):
        return tail
    return _short_conic(tail, 5)


def _short_conic(tail: bytes, count: int) -> bytes | None:
    """A conic that leaves out its two ones, packs them, or leaves out its 1.0."""
    for ones in (struct.pack("<2I", 1, 1), b"\x05\x05", b""):
        at = 16 + len(ones)
        end = at + 8 * count
        if tail[16:at] != ones or len(tail) < end + 9:
            continue
        head = tail[:16] + struct.pack("<2I", 1, 1) + tail[at:end]
        one, rest = tail[end], len(tail) - end
        if one == 1 and rest == 9:
            return head + struct.pack("<d", 1.0) + tail[-8:]
        if one == 0 and rest == 17:
            return head + tail[end + 1 :]
        if rest == 16 and abs(struct.unpack_from("<d", tail, end)[0] - 1.0) <= 1e-9:
            return head + tail[end:]
    return None


_Lane = tuple[int, tuple[float, ...], tuple[int, ...], int, int]


def _lane(tail: bytes, at: int, by_id: bool) -> _Lane | None:
    """Degree, knots, multiplicities, the first segment and the end of a lane.

    With ids it is the E5 lane with packed integers.  With positions there are
    two forms, one of them with packed integers, and both leave out the
    multiplicities when they are the usual ones.
    """
    if not by_id and (found := _counted_lane(tail, at)) is not None:
        degree, knots, counts, end = found
        base = 0 if tail[at + 8] else struct.unpack_from("<i", tail, at + 9)[0]
        return degree, knots, counts or _usual(degree, len(knots)), base, end
    fields = []
    for _ in range(5 if by_id else 2):
        number = _signed(tail, at)
        if number is None:
            return None
        fields.append(number[0])
        at = number[1]
    degree, count, base = (fields[0], fields[3], fields[4]) if by_id else (*fields, 0)
    if not by_id:
        how = tail[at : at + 1]
        at += 1
        if how == b"\0":
            number = _signed(tail, at)
            if number is None:
                return None
            base, at = number
        elif how not in (b"\x04", b"\x0c"):
            return None
    if not 1 <= degree <= 15 or count < 2 or at + 8 * count > len(tail):
        return None
    knots = struct.unpack_from(f"<{count}d", tail, at)
    at += 8 * count
    if any(not a < b for a, b in itertools.pairwise(knots)):
        return None
    if not by_id:
        if how != b"\x0c":
            if tail[at : at + 1] != b"\x01":
                return None
            at += 1
        return degree, knots, _usual(degree, count), base, at
    counts = []
    for _ in range(count):
        number = _signed(tail, at)
        if number is None or number[0] < 1:
            return None
        counts.append(number[0])
        at = number[1]
    return degree, knots, tuple(counts), base, at


def _curve_lane(tail: bytes, at: int, by_id: bool) -> _Lane | None:
    """A lane of a curve, whose first segment is one of its knots.

    A surface lane does not use that number, so ``_lane`` does not check it.
    """
    lane = _lane(tail, at, by_id)
    if lane is None or not 0 <= lane[3] < len(lane[1]):
        return None
    return lane


def _usual(degree: int, count: int) -> tuple[int, ...]:
    """Full at both ends, and two derivatives at each inner knot."""
    return (degree + 1, *([max(degree - 2, 1)] * (count - 2)), degree + 1)


def _spline_form(_count: int, tail: bytes, by_id: bool) -> bytes | None:
    """A curve of degree 5 with its values and derivatives at the knots."""
    if by_id and tail[:12] == struct.pack("<3I", 5, 0, 0) and len(tail) % 60 in (42, 44):
        return tail[: len(tail) // 60 * 60 + 42]
    lane = _curve_lane(tail, 0, by_id)
    if lane is None:
        return None
    degree, knots, counts, base, end = lane
    n = len(knots)
    if degree != 5 or counts != _usual(5, n):
        return None
    # The count and a byte go before the values, and a byte or two before the
    # second derivatives.  The two limits and a byte or two end the record.
    size = 48 * n
    for head, gap, last in ((_signed(tail, end), 1, 17), ((n, end + 3), 2, 18)):
        if head is None or head[0] != n:
            continue
        begin = head[1] + 1
        bends = begin + 32 * n + gap
        if len(tail) == begin + size + gap + last:
            return (
                struct.pack(f"<4Ii{n}d{n}I", 5, 0, 0, n, base, *knots, *counts)
                + struct.pack("<Hh", n, base)
                + tail[begin : begin + 32 * n]
                + b"\x01\0"
                + tail[bends : bends + 16 * n + 16]
            )
    return None


def _pole_form(_count: int, tail: bytes, by_id: bool) -> bytes | None:
    """A B-spline with its poles in the (u, v) plane."""
    head = next((h for h in (b"\x01", b"\0\0") if tail.startswith(h)), None)
    lane = head and (
        _curve_lane(tail, len(head), len(head) == 1) or _curve_lane(tail, len(head), False)
    )
    if not lane:
        return tail if by_id else None
    degree, knots, counts, base, end = lane
    n, poles = len(knots), 16 * (sum(counts) - degree - 1)
    if poles < 0 or len(tail) < end + poles:
        return None
    return (
        struct.pack(f"<H4Ii{n}d{n}I", 0, degree, 0, 0, n, base, *knots, *counts)
        + tail[end : end + poles]
        + bytes(37)
    )


def _long_trailer(trailer: bytes) -> bool:
    """A trailer after packed poles with one or two of its optional numbers.

    ``05 n 05 m``, eight f64, ``01 01 01`` or ``05 05 01`` (the two triples
    of the Dev records), eight f64, then for each of two directions a number and an option, and ``07 07``.  An option is ``00``, or
    ``01`` and a number.  With both options ``00`` the trailer is 141 bytes;
    each one that is there adds a byte or more.
    """
    if trailer[0:1] != b"\x05" or trailer[2:3] != b"\x05" or trailer[68:71] not in (b"\1\1\1", b"\5\5\1"):
        return False
    at = 135
    for _ in range(2):
        number = _signed(trailer, at)
        if number is None:
            return False
        at = number[1]
        option = trailer[at : at + 1]
        at += 1
        if option == b"\x01":
            number = _signed(trailer, at)
            if number is None:
                return False
            at = number[1]
        elif option != b"\0":
            return False
    return trailer[at:] == b"\x07\x07"


def _spline_surface(_count: int, tail: bytes, by_id: bool) -> bytes | None:
    """Two lanes of knots, a marker and the poles."""
    out, at, shape = b"", 0, []
    for _ in range(2):
        lane = _lane(tail, at, by_id)
        if lane is None:
            return tail if by_id else None
        degree, knots, counts, _base, at = lane
        n = len(knots)
        shape.append((degree, counts))
        out += struct.pack(f"<5I{n}d{n}I", degree, 0, 0, n, 0, *knots, *counts)
    size = 1
    for degree, counts in shape:
        poles = sum(counts) - degree - 1
        if poles < 0:
            return None
        size *= poles
    # What comes after the poles has a fixed length, and it tells the markers apart.
    for marker, rational, ends in (
        (b"\0\0", 0, (152, 154)),
        (b"\1\0", 1, (152, 154)),
        (b"\x01", 0, (141,)),
        (b"\x05", 1, (141,)),
    ):
        begin = at + len(marker)
        after = begin + (32 if rational else 24) * size
        if tail.startswith(marker, at) and (
            len(tail) - after in ends
            or (len(marker) == 1 and len(tail) - after in (142, 143) and _long_trailer(tail[after:]))
        ):
            return out + struct.pack("<H", rational) + tail[begin:]
    return None


#: The limits of a plane that leaves them out.
_FAR = 1e7


def _plane(_count: int, tail: bytes, by_id: bool) -> bytes | None:
    """Origin, two axes, the limits of u and v, and two ones."""
    frame = _framed_plane(b"\x80" + tail if by_id else tail)
    if frame is not None:
        numbers = [x for axis in frame for x in axis]
        # The limits are the last numbers, before two ones in the whole form.
        rest = tail[-48:-16] if by_id else tail[-32:]
        limits = (-_FAR, _FAR) * 2 if not by_id and tail[24] & 0x80 else struct.unpack("<4d", rest)
        return struct.pack("<15d", *numbers, *limits, 1.0, 1.0)
    return None if by_id else _masked_plane(tail)


def _masked_plane(tail: bytes) -> bytes | None:
    """A plane that starts with a mask of the numbers that it leaves out.

    Bits 0 to 2 are the zeros of the origin.  Bits 4 to 6 are the zeros of the
    first axis, and bit 3 says that its other number is 1.0 and not there.
    Bits 8 to 10 and bit 7 are the same for the second axis.  Bit 12 is for the
    four limits.  The low four bits of the first byte say how many bytes
    follow: 4 for one, with four bits of the mask beside it, and 8 for two.
    """
    if len(tail) < 3:
        return None
    if tail[0] & 15 == 4:
        mask, at = tail[1] | (tail[0] >> 4) << 8, 2
    elif tail[0] == 8:
        mask, at = tail[1] | tail[2] << 8, 3
    else:
        return None
    if not mask & 0x800 or mask >> 13 or (len(tail) - at) % 8:
        return None
    left = list(struct.unpack_from(f"<{(len(tail) - at) // 8}d", tail, at))[::-1]
    numbers: list[float] = []
    try:
        for zeros, ones in ((mask, False), (mask >> 4, mask >> 3 & 1), (mask >> 8, mask >> 7 & 1)):
            for bit in range(3):
                numbers.append(0.0 if zeros >> bit & 1 else 1.0 if ones else left.pop())
        limits = (-_FAR, _FAR) * 2 if mask & 0x1000 else [left.pop() for _ in range(4)]
    except IndexError:
        return None
    if left:
        return None
    return struct.pack("<15d", *numbers, *limits, 1.0, 1.0)


def _cylinder(_count: int, tail: bytes, _by_id: bool) -> bytes | None:
    """Origin, a mask for the zeros of the two axes, radius, four limits, a byte.

    The last byte says which of three numbers are left out: bit 0 a turn of 1,
    bit 1 a second scale of 1 and bit 2 a start of 0.  An offset of a cylinder
    keeps the arc length of the first one, and the turn is the ratio of the two
    radii.  The start does not move the angle.
    """
    if len(tail) == 136:
        return tail
    if len(tail) < 25 or tail[24] > 0x3F:
        return None
    absent = tail[24]
    count = 6 - absent.bit_count() + 5
    end = 25 + 8 * count
    if len(tail) <= end or tail[end] > 7 or len(tail) != end + 1 + 8 * (3 - tail[end].bit_count()):
        return None
    values = iter(struct.unpack_from(f"<{count}d", tail, 25))
    axes = [0.0 if absent >> bit & 1 else next(values) for bit in range(6)]
    radius, *limits = values
    more = iter(struct.unpack_from(f"<{3 - tail[end].bit_count()}d", tail, end + 1))
    turn, second, _start = (
        usual if tail[end] >> bit & 1 else next(more) for bit, usual in enumerate((1.0, 1.0, 0.0))
    )
    return tail[:24] + struct.pack("<13d", *axes, radius, *limits, turn, second)


def _space_line(count: int, tail: bytes, by_id: bool) -> bytes | None:
    """A line in space (``0x0e``) as the E5 B-spline of degree 1 that it is.

    A point, a direction of length 1, a 1.0 and two limits.  The parameter is
    the length from the point.  Only the form with ids was seen.
    """
    if not by_id or count or len(tail) != 72:
        return None
    numbers = struct.unpack("<9d", tail)
    origin, direction, (one, low, high) = numbers[:3], numbers[3:6], numbers[6:]
    if (
        not all(map(math.isfinite, numbers))
        or one != 1.0
        or not low < high
        or abs(math.hypot(*direction) - 1.0) > 1e-9
    ):
        return None
    poles = [o + t * d for t in (low, high) for o, d in zip(origin, direction)]
    return (
        struct.pack("<5I2d2I2x6d2H", 1, 0, 0, 2, 0, low, high, 2, 2, *poles, 1, 1)
        + struct.pack("<4dx", 0.0, high - low, 1.0, 0.0)
    )


def _moved_surface(count: int, tail: bytes, by_id: bool) -> bytes | None:
    """A surface moved to another place (``0x3d``): four limits, four ones and the move.

    The move is kept as it is, 12 numbers (:func:`stored_solid._moved`).  Only the
    form with ids was seen.
    """
    if not by_id or count != 1 or len(tail) != 132 or tail[32:36] != b"\x05\x05\x05\x05":
        return None
    return tail[36:]


def _whole(_count: int, tail: bytes, _by_id: bool) -> bytes | None:
    return tail


def _empty(_count: int, tail: bytes, _by_id: bool) -> bytes | None:
    return None if tail else tail


def _fillet(_count: int, _tail: bytes, _by_id: bool) -> bytes | None:
    return b"\x01\0"


def _offset_surface(count: int, tail: bytes, _by_id: bool) -> bytes | None:
    """An offset surface (0x31 -> E5 0xD7): one base surface and a finite distance."""
    if count != 1:
        return None
    body = tail
    if len(body) in (9, 41) and body[0] in (0, 1):
        body = body[1:]
    if len(body) not in (8, 40):
        return None
    values = struct.unpack(f"<{len(body) // 8}d", body)
    if not all(map(math.isfinite, values)):
        return None
    return body


_TAILS: dict[int, Callable[[int, bytes, bool], bytes | None]] = {
    0x5B: _whole,
    0x65: _lump,
    0x60: _empty,
    0x61: _shell,
    0x5F: _face,
    0x62: _loop,
    0x5E: _whole,
    0x23: _whole,
    0x24: _whole,
    0x25: _whole,
    0x06: _parameter,
    0x18: _line_form,
    0x19: _arc_form,
    0x1A: _ellipse_form,
    0x20: _spline_form,
    0x21: _pole_form,
    0x0E: _space_line,
    0x15: _whole,
    0x16: _whole,
    0x27: _plane,
    0x28: _cylinder,
    0x29: _whole,
    0x2A: _whole,
    0x2B: _whole,
    0x2C: _whole,
    0x2D: _whole,
    0x2E: _empty,
    0x30: _whole,
    0x31: _offset_surface,
    0x32: _whole,
    0x34: _spline_surface,
    0x37: _fillet,
    0x38: _whole,
    0x39: _whole,
    0x3B: _whole,
    0x3D: _moved_surface,
    0x40: _whole,
}
#: A surface that is the first one that it names.
_FIRST = frozenset({0x30, 0x38, 0x3B, 0x40})


def _references(record_class: int, payload: bytes, place: int) -> tuple[list[int], int] | None:
    """The positions that a record names, and where they end."""
    if record_class in _NONE:
        return [], 0
    at = 0
    if record_class == _EDGE:
        # One byte ends it, and most edges leave the curve out (:func:`_edges`).
        ids: list[int] = []
        while at < len(payload) - 1:
            step = _signed(payload, at)
            if step is None:
                return None
            ids.append(place - step[0])
            at = step[1]
        return (ids, at) if len(ids) in (4, 5) else None
    count = _FIXED.get(record_class)
    if count is None:
        head = compact(payload, 0)
        if head is None or head[0] > len(payload):
            return None
        count, at = head
    ids = []
    for _ in range(count):
        step = _signed(payload, at)
        if step is None:
            return None
        ids.append(place - step[0])
        at = step[1]
    return ids, at


def _translated(record_class: int, ids: Sequence[int], tail: bytes, by_id: bool) -> bytes | None:
    rest = _TAILS[record_class](len(ids), tail, by_id)
    if rest is None:
        return None
    if record_class in _FIRST:
        return _named(ids[:1])
    return _named(ids) + rest


def _places(data, run: Sequence[tuple[int, int, int, int]]) -> list[int] | None:
    """The position of each record of a run, from the steps in its tokens."""
    place, places = 0, []
    for _token, record_class, start, _end in run:
        for width in range(1, 5):
            head = start - width
            short = data[head - 4] == 0xB1 + width and data[head - 2] == record_class
            if short or data[head - 7] == 0xA4 + width and data[head - 5] == record_class:
                step = _signed(bytes(data[head:start]), 0)
                if step is not None and step[1] == width:
                    break
        else:
            return None
        place += step[0]
        places.append(place)
    return places if len(set(places)) == len(places) else None


#: No curve has this many segments before the first one, so it is another form.
_MOST_BEFORE = 8
#: Where the two limits of a form are, from the end of its E5 payload or its start.
_LIMITS = {0xA0: -16, 0x96: -16, 0x97: 32, 0x98: 48}
#: Maximum single-form CURVE hops followed when resolving a curve's parameter limits.
_MAX_CURVE_LIMIT_HOPS = 16


def _limit(records: Records, place: int, high: bool) -> float | None:
    """The low or the high end of the parameter that a form has in its record.

    A curve that has only one form ends where the form does, and one with two
    has its own limits.
    """
    current = place
    seen: set[int] = set()
    for _ in range(_MAX_CURVE_LIMIT_HOPS + 1):
        record_class, payload = records.get(current, (0, b""))
        if record_class == _CURVE:
            named = references(payload)
            if named is None:
                return None
            forms, end = named
            if len(forms) == 1:
                if current in seen:
                    return None
                seen.add(current)
                current = forms[0]
                continue
            if len(payload) < end + 19:
                return None
            return struct.unpack_from("<2d", payload, end + 3)[high]
        break
    else:
        return None
    if record_class not in _LIMITS:
        return None
    at = _LIMITS[record_class]
    named = references(payload)
    if named is None:
        return None
    begin = at + (len(payload) if at < 0 else named[1])
    if begin < 0 or begin + 16 > len(payload):
        return None
    value = struct.unpack_from("<2d", payload, begin)[high]
    if record_class == 0xA0:
        if named[1] + 20 > len(payload):
            return None
        base = struct.unpack_from("<i", payload, named[1] + 16)[0]
        if base < 0:
            return None
        knot_off = named[1] + 20 + 8 * base
        if knot_off + 8 > len(payload):
            return None
        value -= struct.unpack_from("<d", payload, knot_off)[0]
    return value


#: Where a parameter record puts the ends of a curve that it does not give.
_BEFORE, _AFTER = (0.0, -(1 << 31)), (0.0, (1 << 31) - 1)


def _short_parameter(records: Records, ids: Sequence[int], tail: bytes) -> bytes | None:
    """A parameter record that writes each different number once.

    Two bits say where the curve is, and two more for each of its one or two
    forms: 0 for a number that comes after, 1 for the high end and 2 for the
    low one.  The top bit says that the curve has the number of its first form.
    A number has its segment after it when the curve has several.
    """
    if not 2 <= len(ids) <= 3 or not tail:
        return None
    flags = tail[0]
    same = flags >> 7
    hows = [flags >> 4 & 7, *(flags >> 2 * (1 - i) & 3 for i in range(len(ids) - 1))]
    if max(hows) > 2 or same and hows[0] or len(ids) == 2 and flags & 3:
        return None
    given = [i for i, how in enumerate(hows) if not how and not (i == 0 and same)]
    marks = len(tail) - 1 - 8 * len(given)
    if marks < 0 or marks > len(given):
        return None
    if 0 < marks < len(given):
        # Only a spline has segments.
        order = sorted(given, key=lambda i: records.get(ids[i], (0, b""))[0] in (0x96, 0x97, 0x98))
        marked = set(order[:marks])
    else:
        marked = set(given) if marks else set()
    at = 1
    values: list[tuple[float, int]] = []
    for index, how in enumerate(hows):
        if index == 0 and same:
            values.append(_BEFORE)
        elif not how:
            value, mark = struct.unpack_from("<d", tail, at)[0], 1
            at += 8
            if index in marked:
                if tail[at] & 3 != 1:
                    return None
                mark, at = tail[at] >> 2, at + 1
            values.append((value, mark))
        elif index == 0:
            values.append(_AFTER if how == 1 else _BEFORE)
        else:
            limit = _limit(records, ids[index], how == 1)
            if limit is None:
                return None
            values.append((limit, 1))
    if same:
        values[0] = values[1]
    return struct.pack("<I", len(ids)) + b"".join(struct.pack("<di", *value) for value in values)


def _place_on_curve(records: Records, record_id: int) -> tuple[int, tuple[int, float]] | None:
    """The first curve of a parameter record, and the segment and offset on it."""
    record_class, payload = records.get(record_id, (0, b""))
    named = references(payload) if record_class == PARAMETER else None
    if named is None or not named[0] or named[1] + 16 > len(payload):
        return None
    offset, segment = struct.unpack_from("<di", payload, named[1] + 4)
    return named[0][0], (segment, offset)


def _close(records: Records, place: int, ids: Sequence[int]) -> None:
    """Give the end of a curve its number, when only its side was known."""
    record_class, payload = records.get(place, (0, b""))
    if record_class != PARAMETER or not ids:
        return
    named = references(payload)
    if named is None:
        return
    at = named[1] + 4
    if at + 12 > len(payload):
        return
    mark = struct.unpack_from("<i", payload, at + 8)[0]
    if mark in (_BEFORE[1], _AFTER[1]):
        limit = _limit(records, ids[0], mark == _AFTER[1])
        if limit is not None:
            end = struct.pack("<di", limit, 1)
            records[place] = PARAMETER, payload[:at] + end + payload[at + 12 :]


def _edges(records: Records) -> None:
    """Give each edge the curve that it leaves out, and the direction of the curve.

    Both ends of an edge name its curve first.  The sense of an edge in a loop
    is about the curve, so an edge whose parameter goes down is turned round.
    """
    for place, (record_class, payload) in list(records.items()):
        if record_class != EDGE:
            continue
        named = references(payload)
        if named is None or len(named[0]) not in (4, 5):
            continue
        *curve, start, stop, low, high = named[0]
        ends = _place_on_curve(records, low), _place_on_curve(records, high)
        if None in ends or ends[0][0] != ends[1][0]:
            if not curve:
                del records[place]
            continue
        curve = curve or [ends[0][0]]
        if ends[0][1] > ends[1][1]:
            start, stop, low, high = stop, start, high, low
        records[place] = EDGE, _named((*curve, start, stop, low, high))


def read_framed_records(data) -> Records:
    """The records of the solids of ``CATPrtCont``, by id, as E5 class and payload.

    ``data`` has to be in one piece (:func:`catpart.stream_pieces.in_one_piece`).
    A record that does not read is not there, and the reader of the solid
    refuses what names it.
    """
    records: Records = {}
    short: dict[int, tuple[list[int], bytes]] = {}
    lines: list[int] = []
    base = 1
    for run in _runs(data):
        tokens = [token for token, *_rest in run]
        by_id = len(set(tokens)) == len(tokens)
        places = tokens if by_id else _places(data, run)
        if places is None:
            continue
        shift = 0 if by_id else base - min(places)
        base += 0 if by_id else max(places) - min(places) + 1
        for place, (_token, record_class, start, end) in zip(places, run, strict=True):
            if record_class not in E5_CLASS:
                continue
            payload = bytes(data[start:end])
            named = references(payload) if by_id else _references(record_class, payload, place)
            if named is None:
                continue
            ids = [i + shift for i in named[0]]
            if ids and min(ids) < 0:
                continue
            found = _translated(record_class, ids, payload[named[1] :], by_id)
            if found is not None:
                records[place + shift] = E5_CLASS[record_class], found
            elif record_class in (_LINE, _PARAMETER) and named[1] < len(payload):
                short[place + shift] = ids, payload[named[1] :]
                if record_class == _LINE:
                    lines.append(place + shift)
    for place in lines:
        entry = short.pop(place, None)
        if entry is None:
            continue
        ids, tail = entry
        if not ids:
            continue
        surface = ids[0]
        line = _short_line(tail, _extent(records, surface))
        if line is not None:
            records[place] = E5_CLASS[_LINE], _named((surface,)) + line
    for place, (ids, tail) in short.items():
        parameter = _short_parameter(records, ids, tail)
        if parameter is not None:
            records[place] = PARAMETER, _named(ids) + parameter
    _edges(records)
    for place, (ids, _tail) in short.items():
        _close(records, place, ids)
    return records


def framed_solid_step(
    data,
    vertices: Sequence[Sequence[float]],
    groups: Sequence[FaceGroup],
    name: str = "catpart_exact_solid",
) -> ExactStepExport:
    """The solids of the framed records that make this mesh, or a refusal."""
    try:
        records = read_framed_records(in_one_piece(data))
    except TimeoutError:
        raise
    except Exception as reason:  # noqa: BLE001 - a bad record is a refusal
        return ExactStepExport(
            step_text="", refusal=f"framed-solid: {type(reason).__name__}: {reason}"
        )
    return stored_solid_step(None, vertices, groups, name, records)
