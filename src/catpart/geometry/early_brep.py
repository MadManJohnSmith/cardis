"""Early-V5 B-rep record chain: frame it and hand it to ``e5_planar``.

Before the E5 stream, early-V5 parts store the B-rep as a chain::

    u32le id | u16le class | b3 00 | u32le 0 | u32le len | body

The next record starts at ``start + len + 21``: the 16-byte header, the
``len``-byte body and 5 body bytes the length does not count.  The body
is the E5 payload with a different integer encoding::

    early: 4 zero bytes | 1 byte (0x00 or 0x80) | u32 nrefs | u32 refs[n] | tail
    E5:    compact(nrefs) | compact refs | tail'

``compact`` is the E5 reference token (``0x80+v`` below 0x80, ``08 v``,
``18 v16``, ``38 v24``).  ``tail'`` is ``tail`` except that the counts of
classes 0x208, 0x209, 0x0d, 0x1fe and 0x1ff are u32 in the early form and
compact in E5; class 0x200 keeps 2 tail bytes; class 0x209 also gets its
face's surface id appended to the refs and two zero bytes.

:func:`frame_records` returns ``{id: (class & 0xff, E5 payload)}`` for
the longest chain of a file, or ``None``.  It fails closed on a body that
is too short, a repeated id, a record that runs past the file, an id or
count over 24 bits or a reference to an id the chain does not carry.  The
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

#: Classes whose early tail starts with a u32 count that E5 stores compact.
_COMPACT_COUNT = frozenset({0x0D, 0x1FE})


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

    A refused chain keeps the offsets it walked, so that the scan does not
    try each of its suffixes again.
    """
    out: list[tuple[int, int, int, int]] = []
    ids: set[int] = set()
    pos = start
    while pos + 16 <= len(data) and data[pos + 6 : pos + 12] == CHAIN_MARK:
        rid = _u32(data, pos)
        length = _u32(data, pos + 12)
        end = pos + 21 + length
        out.append((pos, rid, struct.unpack_from("<H", data, pos + 4)[0], end))
        if rid in ids or rid >= MAX_ID or length > MAX_PAYLOAD or end > len(data):
            return out, False
        ids.add(rid)
        pos = end
    return out, True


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


def _split(body: bytes) -> tuple[list[int], bytes] | None:
    """``(refs, tail)`` of an early body, or None when it is too short."""
    if len(body) < 9 or body[:4] != b"\x00\x00\x00\x00" or body[4] not in (0x00, 0x80):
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
    owner: dict[int, int] = {}
    for offset, rid, cls, end in chain:
        split = _split(data[offset + 16 : end])
        if split is None:
            return None
        refs, tail = split
        parsed[rid] = (cls, refs, tail)
        if cls == 0x200 and refs:
            for loop_id in refs[1:]:
                owner[loop_id] = refs[0]

    records = {}
    for rid, (cls, refs, tail) in parsed.items():
        if cls == 0x209:
            if len(tail) < 4:
                return None
            if rid in owner:
                refs = refs + [owner[rid]]
            value = _u32(tail, 0)
            if value >= MAX_ID:
                return None
            tail = _compact(value) + tail[4:] + b"\x00\x00"
        elif cls == 0x208:
            if len(tail) < 4:
                return None
            value = _u32(tail, 0)
            if value >= MAX_ID:
                return None
            tail = _compact(value) + tail[4:]
        elif cls in _COMPACT_COUNT and len(tail) == 4:
            value = _u32(tail, 0)
            if value >= MAX_ID:
                return None
            tail = _compact(value)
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
            if len(tail) < 3 or tail[2] not in (0x00, 0x01):
                return None
            tail = tail[:2]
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


def decode(data) -> e5_planar.PlanarBodyMesh | None:
    """The mesh of the longest early chain, or None."""
    records = frame_records(data)
    return e5_planar._decode_records(records) if records is not None else None
