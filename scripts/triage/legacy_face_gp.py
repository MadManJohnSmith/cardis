"""The reader of ``CATSurfacicRep`` sub-records that #1119 replaced.

It found the sub-records by searching for the graphic attribute before each
one. The notes dyn-840, dyn-843 and W13 measured the corpus with it, so their
builders keep it to give the same numbers again. New code uses
``catpart.geometry.face_gp``. Everything below is copied from that module at
``27da570b``.
"""

from __future__ import annotations

import dataclasses
import struct

from catpart.geometry import mesh
from catpart.geometry.face_gp import _head_gate, _word_ok

#: The 8-byte pattern + the two sub-record flags: ``0x51`` = the face-GP
#: framing (kind 3, marker-anchored ``u16be`` stream), ``0x50`` = the
#: counter-table framing (kind 0, table-anchored ``u16be`` stream —
#: decoded 2026-11-22, see ``docs/evidence/2026-11-22-face-gp-counter-table.md``);
#: ``0x00`` = boundary artifact: ignored.
SUBREC = b"\x30\x04\x04\xff\xff\xff\xd2\xd2"
FLAG_FACE_GP = 0x51
FLAG_COUNTER_TABLE = 0x50
#: The kind/counts header sits at ``+57..+72``; the ``0x51`` stream
#: starts after the first marker at ``>= +73`` (or at ``+73`` when
#: neither appears); the ``0x50`` stream starts at ``+74`` — one pad
#: word after the header, before the ``u16be`` values and the count
#: table.
HEADER_AT = 57
STREAM_AT = 73
COUNTER_TABLE_AT = 74
MARKERS = (b"\xff\x7f", b"\x01\x80")
#: kind 3 = the CAT3DFaceGP primitive of the ``0x51`` framing; kind 0 =
#: the counter-table primitive of the ``0x50`` framing (both measured
#: corpus-wide, every sub-record carrying its framing's kind).
KIND_FACE_GP = 3
KIND_COUNTER_TABLE = 0
MAX_FLOATS = 3_000_000
HEAD_WORDS = 96
_U32 = struct.Struct("<I")
_HEADER = struct.Struct("<4I")
_U16BE = struct.Struct(">H")
_U32BE = struct.Struct(">I")


@dataclasses.dataclass(frozen=True)
class SubRecord:
    """One patch sub-record's decode under its framing's law.

    ``flag`` names the framing (``0x51`` face-GP, ``0x50`` counter
    table); the gate checks ``kind`` against the framing's kind.
    """

    kind: int
    n_tris: int
    n_strips: int
    n_fans: int
    pos_rel: int  # the stream position after the law's reads
    rel_len: int
    closed_exact: bool  # pos == rel_len - 1 (the trailing dangling byte)
    indices: tuple[int, ...]  # the raw u16be reads (mult-3 gate input)
    triangles: tuple[tuple[int, int, int], ...]  # v = idx // 3
    flag: int = FLAG_FACE_GP


#: Middle 4 bytes of the 8-byte graphic attribute header preceding every
#: CAT3DFaceGP (0x51) / counter-table (0x50) sub-record:
#: ``[0x20|0x30] 04 04 ff ff <B> <G> <R>``. Bytes [5..8] are the face's
#: native BGR color (``ff d2 d2`` is only CATIA V5's default lavender-gray
#: solid color RGB(210, 210, 255); colored parts carry any 3-byte BGR).
SUBREC_MID = b"\x04\x04\xff\xff"


def _subrecord_positions(data, lo: int, hi: int) -> list[int]:
    """The patch sub-record openings in ``[lo, hi)``, in order.

    Matches both ``0x30`` (solid) and ``0x20`` (open surface) graphic
    attribute headers with any 3-byte native BGR color followed by
    ``0x51`` (face-GP) or ``0x50`` (counter table). Every strict gate
    (kind, byte-exact closure, mult-3, bounds, manifold) remains unchanged.
    """
    if hi < lo + 9:
        return []
    out: list[int] = []
    pos = lo + 1
    end = hi - 4
    while pos < end:
        mid = data.find(SUBREC_MID, pos, end)
        if mid < 0:
            return out
        hit = mid - 1
        if (
            data[hit] in (0x20, 0x30)
            and hit + 8 < hi
            and data[hit + 8] in (FLAG_FACE_GP, FLAG_COUNTER_TABLE)
        ):
            out.append(hit)
        pos = mid + 1
    return out


def _declared_arrays(data, lo: int, hi: int) -> list[tuple[int, int, int, int]]:
    """The clean declared f32 arrays in ``[lo, hi)`` as ``(count_at,
    data_start, floats, points)``.

    Count-first framing with the data start ONE WORD AFTER the count
    (the measured writer layout), the bounded head as the candidate
    filter, and the full-array envelope as the acceptance gate.
    Arrays contained in a longer one are dropped (the probe's
    containment law; ties sort by start, longer first).
    """
    found: list[tuple[int, int, int, int]] = []
    seen: set[tuple[int, int]] = set()
    view = memoryview(data)
    for offset in range(lo, max(lo, hi - 4)):
        if data[offset + 3]:
            continue
        count = _U32.unpack_from(data, offset)[0]
        if count < 9 or count > MAX_FLOATS or count % 3:
            continue
        start = offset + 8
        if start + 4 * count > hi:
            continue
        if (start, count) in seen:
            continue
        seen.add((start, count))
        words = view[start : start + 4 * count].cast("f")
        if not _head_gate(words[:HEAD_WORDS]):
            continue
        if not all(_word_ok(word) for word in words):
            continue
        found.append((offset, start, count, count // 3))
    found.sort(key=lambda item: (item[1], -item[2]))
    keep: list[tuple[int, int, int, int]] = []
    for item in found:
        if any(
            kept[1] <= item[1] and kept[1] + 4 * kept[2] >= item[1] + 4 * item[2]
            for kept in keep
        ):
            continue
        keep.append(item)
    return keep


def decode_sub_record(data, start: int, end: int) -> SubRecord:
    """One patch sub-record's decode under its framing's law.

    The flag byte at ``+8`` picks the framing: ``0x51`` decodes the
    CAT3DFaceGP law (kind 3, marker-anchored stream), ``0x50`` the
    counter-table law (kind 0, table-anchored stream — see
    :meth:`_decode_counter_table`).  A declared count larger than the
    remaining bytes stops the reads (the record then cannot close and
    the gate refuses it).
    """
    if start + 8 < len(data) and data[start + 8] == FLAG_COUNTER_TABLE:
        return _decode_counter_table(data, start, end)
    return _decode_face_gp(data, start, end)


def _decode_counter_table(data, start: int, end: int) -> SubRecord:
    """The counter-table law on one ``0x50`` sub-record.

    Measured corpus-wide (every ``0x50`` sub-record of the 44-carrier
    population closes byte-exact under it — 100/100): the same
    ``kind/N_tris/N_strips/N_fans`` header at ``+57`` with kind **0**,
    then ONE pad word at ``+73`` and the ``u16be`` stream at ``+74``:

    1. ``3 * N_tris`` values — the independent triangles;
    2. a **count table**: one ``u16be`` count per strip, then one per
       fan (header order);
    3. the table's values concatenated in the same order — each strip
       contributes ``count`` values (windows ``(j, j+1, j+2)``), each
       fan ``count`` values fanned from its first vertex.

    The reads close byte-exact at ``rel_len - 1`` (the trailing
    dangling byte, the same closure law the ``0x51`` framing obeys).
    Every value is ``3 * vertex_id`` into the span's declared array
    (the same mult-3 encoding the ``0x51`` framing carries).
    """
    rel_len = end - start
    if start + HEADER_AT + 16 > len(data):
        return SubRecord(
            kind=0, n_tris=0, n_strips=0, n_fans=0, pos_rel=rel_len,
            rel_len=rel_len, closed_exact=False, indices=(), triangles=(),
            flag=FLAG_COUNTER_TABLE,
        )
    kind, n_tris, n_strips, n_fans = _HEADER.unpack_from(data, start + HEADER_AT)
    pos = COUNTER_TABLE_AT
    indices: list[int] = []
    ok = True
    for _ in range(n_tris * 3):
        if pos + 2 > rel_len:
            ok = False
            break
        indices.append(_U16BE.unpack_from(data, start + pos)[0])
        pos += 2
    counts: list[int] = []
    for _ in range(n_strips + n_fans):
        if pos + 2 > rel_len:
            ok = False
            break
        counts.append(_U16BE.unpack_from(data, start + pos)[0])
        pos += 2
    for count in counts:
        for _ in range(count):
            if pos + 2 > rel_len:
                ok = False
                break
            indices.append(_U16BE.unpack_from(data, start + pos)[0])
            pos += 2
        if not ok:
            break
    triangles: list[tuple[int, int, int]] = []
    # bound by what was READ: a junk-huge declared N_tris must not spin
    # this loop past the sub-record's own bytes
    head = min(3 * n_tris, len(indices))
    for j in range(0, head - 2, 3):
        triangles.append(
            (indices[j] // 3, indices[j + 1] // 3, indices[j + 2] // 3)
        )
    cursor = head
    for count in counts[:n_strips]:
        values = indices[cursor : cursor + count]
        cursor += count
        for j in range(len(values) - 2):
            triangles.append(
                (values[j] // 3, values[j + 1] // 3, values[j + 2] // 3)
            )
    for count in counts[n_strips:]:
        values = indices[cursor : cursor + count]
        cursor += count
        for j in range(1, len(values) - 1):
            triangles.append(
                (values[0] // 3, values[j] // 3, values[j + 1] // 3)
            )
    return SubRecord(
        kind=kind,
        n_tris=n_tris,
        n_strips=n_strips,
        n_fans=n_fans,
        pos_rel=pos,
        rel_len=rel_len,
        closed_exact=ok and pos == rel_len - 1,
        indices=tuple(indices),
        triangles=tuple(triangles),
        flag=FLAG_COUNTER_TABLE,
    )


def _decode_face_gp(data, start: int, end: int) -> SubRecord:
    """The CAT3DFaceGP law on one ``0x51`` sub-record (the probe's,
    with the raw index list the strict gate reads).

    ``kind/N_tris/N_strips/N_fans`` at ``+57`` (``u32le``); the stream
    starts after the first ``ff 7f`` / ``01 80`` marker at ``>= +73``
    (or at ``+73``); ``N_tris`` independent triangles (``u16be``), then
    strips and fans (``count:u32be`` + ``count`` ``u16be``).  A declared
    count larger than the remaining bytes stops the reads (the record
    then cannot close and the gate refuses it).
    """
    rel_len = end - start
    if start + HEADER_AT + 16 > len(data):
        # a pattern match whose header would run past the file: structurally
        # truncated, refused fail-closed (never observed on the carriers)
        return SubRecord(
            kind=0, n_tris=0, n_strips=0, n_fans=0, pos_rel=rel_len,
            rel_len=rel_len, closed_exact=False, indices=(), triangles=(),
        )
    kind, n_tris, n_strips, n_fans = _HEADER.unpack_from(data, start + HEADER_AT)
    marker = -1
    for tag in MARKERS:
        at = data.find(tag, start + STREAM_AT, end)
        if at >= 0 and (marker < 0 or at < marker):
            marker = at
    pos = (marker + 2 - start) if marker >= 0 else STREAM_AT
    indices: list[int] = []
    ok = True
    for _ in range(n_tris):
        if pos + 6 > rel_len:
            ok = False
            break
        for _corner in range(3):
            indices.append(_U16BE.unpack_from(data, start + pos)[0])
            pos += 2
    strips: list[list[int]] = []
    for _ in range(n_strips if ok else 0):
        if pos + 4 > rel_len:
            ok = False
            break
        count = _U32BE.unpack_from(data, start + pos)[0]
        pos += 4
        values: list[int] = []
        for _ in range(count):
            if pos + 2 > rel_len:
                ok = False
                break
            values.append(_U16BE.unpack_from(data, start + pos)[0])
            pos += 2
        strips.append(values)
        if not ok:
            break
    fans: list[list[int]] = []
    for _ in range(n_fans if ok else 0):
        if pos + 4 > rel_len:
            ok = False
            break
        count = _U32BE.unpack_from(data, start + pos)[0]
        pos += 4
        values = []
        for _ in range(count):
            if pos + 2 > rel_len:
                ok = False
                break
            values.append(_U16BE.unpack_from(data, start + pos)[0])
            pos += 2
        fans.append(values)
        if not ok:
            break
    triangles: list[tuple[int, int, int]] = []
    # bound by what was READ: a junk-huge declared N_tris must not spin
    # this loop past the sub-record's own bytes
    for j in range(0, min(3 * n_tris, len(indices)) - 2, 3):
        triangles.append(
            (indices[j] // 3, indices[j + 1] // 3, indices[j + 2] // 3)
        )
    for values in strips:
        for j in range(len(values) - 2):
            triangles.append(
                (values[j] // 3, values[j + 1] // 3, values[j + 2] // 3)
            )
    for values in fans:
        for j in range(1, len(values) - 1):
            triangles.append(
                (values[0] // 3, values[j] // 3, values[j + 1] // 3)
            )
    return SubRecord(
        kind=kind,
        n_tris=n_tris,
        n_strips=n_strips,
        n_fans=n_fans,
        pos_rel=pos,
        rel_len=rel_len,
        closed_exact=ok and pos == rel_len - 1,
        indices=tuple(indices),
        triangles=tuple(triangles),
    )


def _gate_sub_record(sub: SubRecord, n_declared: int) -> bool:
    """The strict per-sub-record gate (the approved design).

    Byte-exact closure, the framing's kind (3 for ``0x51``, 0 for
    ``0x50``), every raw index ``mult-3`` and in-bounds against the
    record's declared point array, no repeated-index triangle, and
    self-manifold (every undirected edge used at most twice).  An empty
    read is refused (the probe's ``empty`` arm).
    """
    expected = KIND_COUNTER_TABLE if sub.flag == FLAG_COUNTER_TABLE else KIND_FACE_GP
    if not sub.closed_exact or sub.kind != expected:
        return False
    if not sub.triangles:
        return False
    if any(index % 3 for index in sub.indices):
        return False
    if any(
        not 0 <= vertex < n_declared for tri in sub.triangles for vertex in tri
    ):
        return False
    if any(
        tri[0] == tri[1] or tri[1] == tri[2] or tri[0] == tri[2]
        for tri in sub.triangles
    ):
        return False
    return mesh.EdgeGuard().admit(sub.triangles)
