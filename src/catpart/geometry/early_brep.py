"""Early-V5 B-rep record chain: frame it and hand it to ``e5_planar``.

Before the E5 stream, early-V5 parts store the B-rep as a chain::

    u32le id | u16le class | b3 00 | u32le 0 | u32le len | body

The next record starts at ``start + len + 21``: the 16-byte header, the
``len``-byte body and 5 body bytes the length does not count.  The body
is the E5 payload with a different integer encoding::

    early: 4 zero bytes | 1 byte (0x00 or 0x80) | u32 nrefs | u32 refs[n] | tail
           (a plane, class 0x00c8, may also have 0x81 there)
    E5:    compact(nrefs) | compact refs | tail'

``compact`` is the E5 reference token (``0x80+v`` below 0x80, ``08 v``,
``18 v16``, ``38 v24``).  ``tail'`` is ``tail`` except that the counts of
classes 0x208, 0x209 and 0x1ff are u32 in the early form and compact in
E5, and that class 0x200 drops its third and last byte.  A loop does not
name its surface, which is the older of the two loop forms that
``e5_planar`` reads.

:func:`frame_records` returns ``{id: (class & 0xff, E5 payload)}`` for
the longest chain of a file, or ``None``.  It fails closed on a body that
is too short, a repeated id, a record that runs past the file, an id or
count over 24 bits or a reference to an id the chain does not carry.  A
chain with one bad record is refused whole: no part of it is used.  The
chain must contain a 0x208 body record.

Evidence: docs/evidence/2026-12-21-c810-early-brep.md.
"""

from __future__ import annotations

import struct

from catpart.geometry import e5_planar

CHAIN_MARK = b"\xb3\x00\x00\x00\x00\x00"
#: Records that one file may walk over all its chain starts.
MAX_RECORDS = 200_000
MAX_PAYLOAD = 1_000_000
#: The widest E5 reference token has 3 bytes.
MAX_ID = 1 << 24
_VERTEX = 0xFE
#: Class of a plane record; only a plane is known to carry flag byte 0x81.
_PLANE = 0x00C8


def _u32(buf: bytes, off: int) -> int:
    return struct.unpack_from("<I", buf, off)[0]


def _compact(value: int) -> bytes:
    """The E5 reference token for ``value``."""
    if value < 0x80:
        return bytes([0x80 + value])
    if value < 0x100:
        return bytes([0x08, value])
    if value < 0x10000:
        return b"\x18" + struct.pack("<H", value)
    return b"\x38" + struct.pack("<I", value)[:3]


def _walk(data, start: int) -> tuple[list[tuple[int, int, int, int]], bool]:
    """Records from ``start`` as ``(offset, id, class, end)``, and if they are valid.

    A refused chain is still walked to its end, so that the scan does not
    take one of its suffixes for a chain.
    """
    out: list[tuple[int, int, int, int]] = []
    ids: set[int] = set()
    valid = True
    pos = start
    while pos + 16 <= len(data) and data[pos + 6 : pos + 12] == CHAIN_MARK:
        rid = _u32(data, pos)
        length = _u32(data, pos + 12)
        end = pos + 21 + length
        out.append((pos, rid, struct.unpack_from("<H", data, pos + 4)[0], end))
        if length > MAX_PAYLOAD or end > len(data):
            return out, False
        if rid in ids or rid >= MAX_ID:
            valid = False
        ids.add(rid)
        pos = end
    return out, valid


def _longest_chain(data) -> list[tuple[int, int, int, int]]:
    """The longest valid chain; empty when the file walks too many records."""
    best: list[tuple[int, int, int, int]] = []
    seen: set[int] = set()
    walked = 0
    found = data.find(CHAIN_MARK)
    while found >= 0:
        start = found - 6
        if start >= 0 and start not in seen:
            records, valid = _walk(data, start)
            walked += len(records)
            if walked > MAX_RECORDS:
                return []
            seen.update(record[0] for record in records)
            if valid and len(records) > len(best):
                best = records
        found = data.find(CHAIN_MARK, found + 1)
    return best


def _split(cls: int, body: bytes) -> tuple[list[int], bytes] | None:
    """``(refs, tail)`` of an early body, or None when it is too short."""
    flags = (0x00, 0x80, 0x81) if cls == _PLANE else (0x00, 0x80)
    if len(body) < 9 or body[:4] != b"\x00\x00\x00\x00" or body[4] not in flags:
        return None
    count = _u32(body, 5)
    if count >= MAX_ID or 9 + 4 * count > len(body):
        return None
    refs = list(struct.unpack_from(f"<{count}I", body, 9))
    if any(ref >= MAX_ID for ref in refs):
        return None
    return refs, body[9 + 4 * count :]


def _translate(data, chain) -> dict[int, tuple[int, bytes]] | None:
    parsed: dict[int, tuple[int, list[int], bytes]] = {}
    for offset, rid, cls, end in chain:
        split = _split(cls, data[offset + 16 : end])
        if split is None:
            return None
        refs, tail = split
        parsed[rid] = (cls, refs, tail)

    records = {}
    for rid, (cls, refs, tail) in parsed.items():
        if cls in (0x208, 0x209):
            if len(tail) < 4:
                return None
            value = _u32(tail, 0)
            if value >= MAX_ID:
                return None
            tail = _compact(value) + tail[4:]
        elif cls == 0x1FF:
            out = b""
            while len(tail) >= 6:
                value = _u32(tail, 2)
                if value >= MAX_ID:
                    return None
                out += tail[:2] + _compact(value)
                tail = tail[6:]
            tail = out + tail
        elif cls == 0x200:
            if len(tail) == 3 and tail[2] in (0x00, 0x01):
                tail = tail[:2]
            elif tail not in (b"\x01\x00", b"\xff\xff"):
                return None
        if any(ref not in parsed for ref in refs):
            return None
        records[rid] = (
            cls & 0xFF,
            _compact(len(refs)) + b"".join(map(_compact, refs)) + tail,
        )
    return records


def frame_records(data) -> dict[int, tuple[int, bytes]] | None:
    """``{id: (class & 0xff, E5 payload)}`` of the longest early chain.

    Returns None when the file carries no chain, when the chain has no
    0x208 body record, or when it violates the framing (short body,
    repeated id, length past the file, dangling reference).
    """
    chain = _longest_chain(data)
    if not any(cls == 0x208 for _, _, cls, _ in chain):
        return None
    return _translate(data, chain)


def _pack(refs: list[int], tail: bytes) -> bytes:
    return _compact(len(refs)) + b"".join(map(_compact, refs)) + tail


def _unfold_back_references(
    records: dict[int, tuple[int, bytes]],
) -> dict[int, tuple[int, bytes]] | None:
    """The usual records of a chain that stores back-references, else None.

    In this form a body lists itself after its faces, a face lists its
    loop before its surface, a loop lists itself and its face after its
    edges, and an edge-use names only its curve: the loop gives, after
    each edge-use, ``parameter, vertex, parameter, vertex``.  It is None
    when a record breaks that layout or when two loops give one edge-use
    different vertices or parameters.
    """
    parsed = {}
    for rid, (cls, payload) in records.items():
        refs = e5_planar._references(payload)
        parsed[rid] = ([], payload) if refs is None else (refs[0], payload[refs[1] :])

    def is_class(rid: int, cls: int) -> bool:
        return rid in records and records[rid][0] == cls

    out = dict(records)
    bodies = 0
    edge_uses: dict[int, list[int]] = {}
    for rid, (cls, _payload) in records.items():
        refs, tail = parsed[rid]
        if cls == e5_planar.BODY and refs and refs[-1] == rid:
            out[rid] = cls, _pack(refs[:-1], tail)
            bodies += 1
        elif cls == e5_planar.FACE and len(refs) > 1 and is_class(refs[0], e5_planar.LOOP):
            out[rid] = cls, _pack([refs[-1], *refs[:-1]], tail)
        elif cls == e5_planar.LOOP:
            if len(refs) < 8 or (len(refs) - 2) % 6 or refs[-2] != rid:
                return None
            pairs: list[int] = []
            for start in range(0, len(refs) - 2, 6):
                pcurve, edge_use, par0, vertex0, par1, vertex1 = refs[start : start + 6]
                ends = [vertex0, vertex1, par0, par1]
                if not (
                    is_class(edge_use, e5_planar.EDGE_USE)
                    and len(parsed[edge_use][0]) == 1
                    and parsed[edge_use][1] == b"\x01\x00"
                    and is_class(par0, e5_planar.PARAMETER)
                    and is_class(par1, e5_planar.PARAMETER)
                    and is_class(vertex0, _VERTEX)
                    and is_class(vertex1, _VERTEX)
                    and edge_uses.setdefault(edge_use, ends) == ends
                ):
                    return None
                pairs += [pcurve, edge_use]
            out[rid] = cls, _pack(pairs, tail)
    for edge_use, ends in edge_uses.items():
        curve = parsed[edge_use][0][0]
        out[edge_use] = e5_planar.EDGE_USE, _pack([curve, *ends], b"\x01\x00\x80")
    return out if bodies and edge_uses else None


def decode(data) -> e5_planar.PlanarBodyMesh | None:
    """The mesh of the longest early chain, or None."""
    records = frame_records(data)
    if records is None:
        return None
    decoded = e5_planar._decode_records(records)
    if decoded is None:
        unfolded = _unfold_back_references(records)
        if unfolded is not None:
            decoded = e5_planar._decode_records(unfolded)
    return decoded
