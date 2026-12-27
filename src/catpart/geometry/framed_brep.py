"""Length-framed ``CATPrtCont`` B-rep adapter: frame it and hand it to ``e5_planar``.

Some V5 parts store their B-rep in ``CATPrtCont`` as contiguous runs of
A/B-family length-framed records (``docs/evidence/2026-11-19-bulk-stream.md``,
``docs/evidence/2026-12-22-dyn-896-last-two-parts-of-813.md``) instead of
E5 records or an early ``b3 00`` chain::

    A-family (u32 length): byte0 = 0xA4 + W  (a5/a6/a7/a8 = W 1..4)
      +1 flag (03/13/83)  +2 class  +3 payload_len:u32le
      +7 token[W]  payload @ +7+W  next @ +7+W+payload_len

    B-family (u8 length):  byte0 = 0xB1 + W  (b2/b3/b4/b5 = W 1..4)
      +1 flag (03/13/83)  +2 class  +3 payload_len:u8
      +4 token[W]  payload @ +4+W  next @ +4+W+payload_len

In the id-addressed form, the width-``W`` little-endian token is the unique
record id, reference lists use all seven E5 bitmask forms (bits ``0x08``,
``0x10``, ``0x20``), and the class table maps directly onto the E5 B-rep
classes (``0x60`` -> ``0x01`` link, ``0x61`` -> ``0x08`` body,
``0x5f`` -> ``0x00`` face, ``0x62`` -> ``0x09`` loop, ``0x5e`` -> ``0xff``
edge-use, ``0x06`` -> ``0x0e`` parameter, ``0x18``/``0x19``/``0x1a`` ->
p-curves, ``0x23``/``0x24``/``0x25`` -> ``0xbf`` curve, ``0x27`` -> ``0xc8``
plane, ``0x28`` -> ``0xc9`` cylinder, and ``0x29``/``0x2a``/``0x2b``/``0x2c``/
``0x37`` -> cone/sphere/torus/extrusion/fillet).

:func:`frame_records` returns ``{id: (e5_class, e5_payload)}`` or ``None``.
It fails closed on repeated record ids (including relative-id streams),
record ids >= 2^24, malformed reference lists, dangling references in
mapped topology records, invalid trailers, or missing body records.
"""

from __future__ import annotations

import struct

from catpart.geometry import e5_planar, grid

A_FAMILY_BASE = 0xA4
B_FAMILY_BASE = 0xB1
MAX_WIDTH = 4
FLAGS = (0x03, 0x13, 0x83)
MIN_CHAIN = 3
MAX_PAYLOAD = 1 << 20
MAX_RECORDS = 200_000
MAX_ID = 1 << 24

FRAMED_LINK = 0x60
FRAMED_BODY = 0x61
FRAMED_FACE = 0x5F
FRAMED_LOOP = 0x62
FRAMED_EDGE = 0x5E
FRAMED_PARAMETER = 0x06
FRAMED_LINE = 0x18
FRAMED_ARC = 0x19
FRAMED_ELLIPSE = 0x1A
FRAMED_PLANE = 0x27
FRAMED_CYLINDER = 0x28
FRAMED_FILLET = 0x37

E5_CLASS: dict[int, int] = {
    FRAMED_LINK: e5_planar.LINK,
    FRAMED_BODY: e5_planar.BODY,
    FRAMED_FACE: e5_planar.FACE,
    FRAMED_LOOP: e5_planar.LOOP,
    FRAMED_EDGE: e5_planar.EDGE_USE,
    FRAMED_PARAMETER: e5_planar.PARAMETER,
    FRAMED_LINE: e5_planar.PCURVE,
    FRAMED_ARC: e5_planar.ARC_PCURVE,
    FRAMED_ELLIPSE: e5_planar.ELLIPSE_PCURVE,
    0x23: e5_planar.CIRCLE_CURVE,
    0x24: e5_planar.CIRCLE_CURVE,
    0x25: e5_planar.CIRCLE_CURVE,
    FRAMED_PLANE: e5_planar.PLANE,
    FRAMED_CYLINDER: e5_planar.CYLINDER,
    0x29: e5_planar.CONE,
    0x2A: e5_planar.SPHERE,
    0x2B: e5_planar.TORUS,
    0x2C: e5_planar.EXTRUSION,
    FRAMED_FILLET: e5_planar.FILLET,
}

_TOPOLOGY_CLASSES = frozenset(
    {FRAMED_LINK, FRAMED_BODY, FRAMED_FACE, FRAMED_LOOP, FRAMED_EDGE}
)
_MOST_BEFORE = 8


def _compact(value: int) -> bytes:
    """Standard E5 compact reference token for ``value``."""
    if value < 0x80:
        return bytes([0x80 + value])
    if value < 0x100:
        return bytes([0x08, value])
    if value < 0x10000:
        return b"\x18" + struct.pack("<H", value)
    return b"\x38" + struct.pack("<I", value)[:3]


def _read_token(payload: bytes, offset: int) -> tuple[int, int] | None:
    """Read one E5 reference token, including the 0x20 and 0x28 bitmasks."""
    if offset >= len(payload):
        return None
    tag = payload[offset]
    offset += 1
    if tag >= 0x80:
        return tag - 0x80, offset
    if tag & ~0x38 or not (tag & 0x38):
        return None
    value = 0
    for bit, shift in ((0x08, 0), (0x10, 8), (0x20, 16)):
        if tag & bit:
            if offset >= len(payload):
                return None
            value |= payload[offset] << shift
            offset += 1
    return value, offset


def _read_references(payload: bytes) -> tuple[list[int], int] | None:
    """Parse a framed record's reference list and return ``(refs, tail_offset)``."""
    if not payload or payload[0] < 0x80:
        return None
    count = payload[0] - 0x80
    offset = 1
    refs: list[int] = []
    for _ in range(count):
        parsed = _read_token(payload, offset)
        if parsed is None:
            return None
        value, offset = parsed
        refs.append(value)
    return refs, offset


def _signed(data: bytes, at: int) -> tuple[int, int] | None:
    """Packed signed integer used in framed shells, loops, faces and parameters."""
    if at >= len(data):
        return None
    first = data[at]
    at += 1
    if first & 1:
        size = first >> 2
    else:
        width = first >> 2
        if not 1 <= width <= MAX_WIDTH or at + width > len(data):
            return None
        size = int.from_bytes(data[at : at + width], "little")
        at += width
    return (-size - 1 if first & 2 else size), at


def _parse_frame(data, pos: int, hi: int) -> tuple[int, int, int, int] | None:
    """Parse one A/B-family frame at ``pos`` -> ``(rid, cls, payload, end)``."""
    if pos + 4 > hi:
        return None
    byte0 = data[pos]
    if A_FAMILY_BASE < byte0 <= A_FAMILY_BASE + MAX_WIDTH:
        width = byte0 - A_FAMILY_BASE
        if pos + 7 + width > hi or data[pos + 1] not in FLAGS:
            return None
        payload_len = struct.unpack_from("<I", data, pos + 3)[0]
        if payload_len > MAX_PAYLOAD:
            return None
        payload = pos + 7 + width
        end = payload + payload_len
        if end > hi:
            return None
        rid = int.from_bytes(data[pos + 7 : payload], "little")
        return rid, data[pos + 2], payload, end
    if B_FAMILY_BASE < byte0 <= B_FAMILY_BASE + MAX_WIDTH:
        width = byte0 - B_FAMILY_BASE
        if pos + 4 + width > hi or data[pos + 1] not in FLAGS:
            return None
        payload_len = data[pos + 3]
        payload = pos + 4 + width
        end = payload + payload_len
        if end > hi:
            return None
        rid = int.from_bytes(data[pos + 4 : payload], "little")
        return rid, data[pos + 2], payload, end
    return None


def _walk_frames(data, lo: int, hi: int) -> list[tuple[int, int, int, int]] | None:
    """Collect all contiguous runs of >= MIN_CHAIN A/B frames in ``data[lo:hi]``."""
    frames: list[tuple[int, int, int, int]] = []
    pos = lo
    while pos + 8 <= hi:
        first = _parse_frame(data, pos, hi)
        if first is None:
            pos += 1
            continue
        run = [first]
        cur = first[3]
        while cur < hi:
            nxt = _parse_frame(data, cur, hi)
            if nxt is None:
                break
            run.append(nxt)
            cur = nxt[3]
            if len(frames) + len(run) > MAX_RECORDS:
                return None
        if len(run) >= MIN_CHAIN:
            frames.extend(run)
            pos = cur
        else:
            pos += 1
    return frames


def _translate_body_tail(count: int, tail: bytes) -> bytes | None:
    """Translate a framed ``0x61`` shell tail into E5 ``0x08`` body tail."""
    head = _read_token(tail, 0)
    if head is None or head[0] != count or count >= 0x80:
        return None
    rest = tail[head[1] :]
    if len(rest) == 2 * (count + 2):
        return _compact(count) + rest
    side = _signed(rest, 0)
    if side is None or len(rest) != side[1] + 2 * count + 1:
        return None
    if not (-32768 <= side[0] <= 32767):
        return None
    return (
        _compact(count)
        + struct.pack("<h", side[0])
        + rest[side[1] : side[1] + 2 * count]
        + b"\x00\x00"
    )


def _translate_face_tail(tail: bytes) -> bytes | None:
    """Translate a framed ``0x5f`` face tail into an E5 ``0x00`` face tail."""
    if tail in (b"\x01\x00", b"\xff\xff", b"\x01\x00\x00", b"\xff\xff\x00"):
        return tail
    if len(tail) == 1:
        val = _signed(tail, 0)
        if val is not None and val[1] == 1:
            if val[0] == 1:
                return b"\x01\x00"
            if val[0] == -1:
                return b"\xff\xff"
    return None


def _translate_loop_tail(count: int, tail: bytes) -> bytes | None:
    """Translate a framed ``0x62`` loop tail into an E5 ``0x09`` loop tail."""
    head = _read_token(tail, 0)
    if head is None or 2 * head[0] not in (count, count - 1):
        return None
    edges, rest = head[0], tail[head[1] :]
    if edges >= 0x80:
        return None
    has_surface = count == 2 * edges + 1
    pad = b"\x00\x00\x00\x00\x00\x00" if has_surface else b"\x00\x00\x00\x00"
    if len(rest) >= 2 + 6 * edges and rest[:2] in (b"\x01\x00", b"\xff\xff"):
        if len(rest) == (8 if has_surface else 6) + 6 * edges:
            return _compact(edges) + rest
        whole = struct.unpack_from("<h", rest, 0)[0]
        senses = struct.unpack_from(f"<{3 * edges}h", rest, 2)
        uses = [whole * s for s in senses[2::3]]
        triples = [v for u in uses for v in (1, 1, u)]
        return _compact(edges) + struct.pack(f"<{3 * edges + 1}h", 1, *triples) + pad
    at = 0
    whole = 1
    for idx in range(3):
        number = _signed(rest, at)
        if number is None:
            return None
        if idx == 0:
            whole = number[0]
        at = number[1]
    if whole not in (1, -1) or len(rest) < at + 6 * edges:
        return None
    senses = struct.unpack_from(f"<{3 * edges}h", rest, at)
    uses = [whole * a * b for a, b in zip(senses[1::3], senses[2::3])]
    triples = [v for u in uses for v in (1, 1, u)]
    return _compact(edges) + struct.pack(f"<{3 * edges + 1}h", 1, *triples) + pad


def _translate_parameter_tail(count: int, tail: bytes) -> bytes | None:
    """Translate a framed ``0x06`` parameter tail into an E5 ``0x0e`` tail."""
    head = _read_token(tail, 0)
    if head is None or head[0] != count:
        return None
    at = head[1]
    if len(tail) - at == 12 * count:
        return struct.pack("<I", count) + tail[at:]
    out = bytearray(struct.pack("<I", count))
    for _ in range(count):
        if at + 8 >= len(tail):
            return None
        mark = _signed(tail, at + 8)
        if mark is None or mark[0] < -_MOST_BEFORE:
            return None
        out.extend(tail[at : at + 8])
        out.extend(struct.pack("<i", mark[0]))
        at = mark[1]
    if at != len(tail):
        return None
    return bytes(out)


def _translate_line_tail(tail: bytes) -> bytes | None:
    """Translate a framed ``0x18`` line p-curve tail into an E5 ``0x96`` tail."""
    if len(tail) in (48, 64):
        return tail
    if len(tail) in (25, 49) and tail[0] & 3 == 1:
        kind, body = tail[0] >> 2, tail[1:]
    elif len(tail) in (26, 50):
        kind, body = struct.unpack_from("<H", tail, 0)[0], tail[2:]
    else:
        return None
    if kind == 0 and len(body) == 48:
        return body
    if kind not in (1, 2) or len(body) != 24:
        return None
    fixed, low, high = struct.unpack("<3d", body)
    if kind == 1:
        return struct.pack("<6d", fixed, 0.0, 0.0, 1.0, low, high)
    return struct.pack("<6d", 0.0, fixed, 1.0, 0.0, low, high)


def _translate_short_conic(tail: bytes, count: int) -> bytes | None:
    """Expand a framed conic p-curve that omits or packs its unit markers."""
    for ones in (struct.pack("<2I", 1, 1), b"\x05\x05", b""):
        at = 16 + len(ones)
        end = at + 8 * count
        if len(tail) < end + 9 or tail[16:at] != ones:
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


def _translate_cylinder_tail(tail: bytes) -> bytes | None:
    """Pass through standard E5 cylinder tails or expand compact axis masks."""
    if len(tail) in (128, 136):
        return tail
    if len(tail) < 25 or tail[24] > 0x3F:
        return None
    absent = tail[24]
    count = 6 - absent.bit_count() + 5
    end = 25 + 8 * count
    if (
        len(tail) <= end
        or tail[end] > 7
        or len(tail) != end + 1 + 8 * (3 - tail[end].bit_count())
    ):
        return None
    values = iter(struct.unpack_from(f"<{count}d", tail, 25))
    axes = [0.0 if (absent >> bit) & 1 else next(values) for bit in range(6)]
    radius, *limits = values
    more = iter(struct.unpack_from(f"<{3 - tail[end].bit_count()}d", tail, end + 1))
    turn, second, _start = (
        usual if (tail[end] >> bit) & 1 else next(more)
        for bit, usual in enumerate((1.0, 1.0, 0.0))
    )
    return tail[:24] + struct.pack("<13d", *axes, radius, *limits, turn, second)


def _translate_tail(cls: int, count: int, tail: bytes) -> bytes | None:
    if cls == FRAMED_LINK:
        return tail if not tail else None
    if cls == FRAMED_BODY:
        return _translate_body_tail(count, tail)
    if cls == FRAMED_FACE:
        return _translate_face_tail(tail)
    if cls == FRAMED_LOOP:
        return _translate_loop_tail(count, tail)
    if cls == FRAMED_PARAMETER:
        return _translate_parameter_tail(count, tail)
    if cls == FRAMED_LINE:
        return _translate_line_tail(tail)
    if cls == FRAMED_ARC:
        return tail if len(tail) in (56, 64) else _translate_short_conic(tail, 3)
    if cls == FRAMED_ELLIPSE:
        return tail if len(tail) in (72, 80) else _translate_short_conic(tail, 5)
    if cls == FRAMED_CYLINDER:
        return _translate_cylinder_tail(tail)
    if cls == FRAMED_FILLET:
        return tail if len(tail) >= 2 else b"\x01\x00"
    return tail


def frame_records(data) -> dict[int, tuple[int, bytes]] | None:
    """``{id: (e5_class, e5_payload)}`` of framed ``CATPrtCont`` B-rep records.

    Returns ``None`` when ``CATPrtCont`` carries no id-addressed framed B-rep
    with a ``0x61`` body record, or when any framing/reference invariant fails.
    """
    raw: dict[int, tuple[int, bytes]] = {}
    for lo, hi in grid.regions(data, "CATPrtCont"):
        frames = _walk_frames(data, lo, hi)
        if frames is None:
            return None
        for rid, cls, payload_off, end in frames:
            if rid >= MAX_ID or rid in raw:
                return None
            raw[rid] = (cls, bytes(data[payload_off:end]))

    if not any(cls == FRAMED_BODY for cls, _ in raw.values()):
        return None

    records: dict[int, tuple[int, bytes]] = {}
    for rid, (cls, payload) in raw.items():
        e5_cls = E5_CLASS.get(cls)
        if e5_cls is None:
            continue
        parsed = _read_references(payload)
        if parsed is None:
            if cls in _TOPOLOGY_CLASSES:
                return None
            continue
        refs, tail_off = parsed
        if any(ref not in raw for ref in refs):
            if cls in _TOPOLOGY_CLASSES:
                return None
            continue
        tail = _translate_tail(cls, len(refs), payload[tail_off:])
        if tail is None:
            if cls in _TOPOLOGY_CLASSES:
                return None
            continue
        reencoded = _compact(len(refs)) + b"".join(_compact(ref) for ref in refs) + tail
        records[rid] = (e5_cls, reencoded)

    return records if records else None


def decode(data) -> e5_planar.PlanarBodyMesh | None:
    """Decode the largest linked framed B-rep body in ``CATPrtCont``, or None."""
    records = frame_records(data)
    return e5_planar._decode_records(records) if records is not None else None
