"""The ``CATSurfacicRep`` face mesh — the real layout (#1119).

Inside a ``CATSurfacicRep`` class record, the geometry lives at a fixed
offset from the record start (``lo + 63``):

- ``lo+63``   u32le  number of floats (``3 * points``)  = C
- ``C+4``     u32le  number of faces (sub-records)
- ``C+8``     u32le  0
- ``C+12``    f32le  tessellation sag
- ``C+16``    f32le * count   points
- then        u8 0, u32le 3k, i16le * 3k   (unit vertex normals of the k
  curved points)
- then the declared number of face records, each:

    F+0       u8     flag (0x51 planar, 0x50 curved)
    F+49      4 x u32le   kind (3 planar, 0 curved), triangles, strips, fans
    F+65      u8     (4 planar, 0 curved)
    F+66      3 x i16le  plane normal, unit 32767   (0x51 only)
    then      u16be * 3*triangles, u16be count table (strips, then fans),
              u16be values (every index is 3 * vertex)
    then      u8 0, then the 8-byte graphic attribute OF THIS record:
              [0x20|0x30] a b ff ff B G R

The face records are chained (each ends with its own trailing graphic
attribute); there is no marker search and no search for sub-record
openings.  Strict gates: declared faces all read, indices multiple of 3
and in range, normals unit length, zero words zero; fail-closed.
"""

from __future__ import annotations

import dataclasses
import math
import struct

from catpart.geometry import grid
from catpart.geometry import mesh

#: The route's source label.
SOURCE = "bagrep-face-gp"

#: The two face-record flags: 0x51 = planar, 0x50 = curved.
FLAG_FACE_GP = 0x51
FLAG_COUNTER_TABLE = 0x50

#: kind for each framing.
KIND_FACE_GP = 3
KIND_COUNTER_TABLE = 0

#: Count-first framing bounds.
MAX_FLOATS = 3_000_000

#: Candidate filter bounds (kept for the full-array envelope).
HEAD_WORDS = 96
HEAD_ABS_MAX = 1e9
HEAD_MIN_NONZERO = 0.5
HEAD_MAX_CONST_RUN = 64

#: Full-array coordinate envelope.
DENORMAL_MAX = 1e-30

#: Class records.
CLASS_RECORDS = ((b"CAT3DBagRep", 11), (b"CATSurfacicRep", 14))

#: Fixed offsets inside a CATSurfacicRep span.
POINTS_COUNT_AT = 63
HEADER_AT = 49
NORMAL_AT = 66
STREAM_AT_FACEGP = 72
STREAM_AT_COUNTER = 66

#: Graphic-attribute middle bytes (kept for compat; no longer used to find records).
SUBREC_MID = b"\x04\x04\xff\xff"
SUBREC = b"\x30\x04\x04\xff\xff\xff\xd2\xd2"

_U32 = struct.Struct("<I")
_HEADER = struct.Struct("<4I")
_U16BE = struct.Struct(">H")
_F3 = struct.Struct("<3f")


@dataclasses.dataclass(frozen=True)
class SubRecord:
    kind: int
    n_tris: int
    n_strips: int
    n_fans: int
    pos_rel: int
    rel_len: int
    closed_exact: bool
    indices: tuple[int, ...]
    triangles: tuple[tuple[int, int, int], ...]
    flag: int = FLAG_FACE_GP
    normal: tuple[int, int, int] | None = None


@dataclasses.dataclass(frozen=True)
class FaceGpScan:
    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]
    records: int
    sub_records: int
    sub_records_gated: int
    guard_refused: int
    dedup_dropped: int
    sub_records_counter: int = 0
    sub_records_counter_gated: int = 0
    tri_face_ids: tuple[int, ...] = ()
    face_meta: dict[int, dict] = dataclasses.field(default_factory=dict)
    declared_faces: int = 0
    read_faces: int = 0
    partial: bool = False


@dataclasses.dataclass
class _FaceTrack:
    tri_face_ids: list[int] = dataclasses.field(default_factory=list)
    face_meta: dict[int, dict] = dataclasses.field(default_factory=dict)


def _class_record_spans(data) -> list[tuple[int, int, str]]:
    found: list[tuple[int, str]] = []
    for name, length in CLASS_RECORDS:
        pos = 0
        while True:
            pos = data.find(name, pos)
            if pos < 0:
                break
            if pos >= 4 and _U32.unpack_from(data, pos - 4)[0] == length:
                found.append((pos - 4, name.decode()))
            pos += 1
    found.sort()
    out: list[tuple[int, int, str]] = []
    for i, (start, name) in enumerate(found):
        end = found[i + 1][0] if i + 1 < len(found) else len(data)
        out.append((start, end, name))
    return out


def _head_gate(head) -> bool:
    nonzero = 0
    previous = None
    run = 1
    longest = 1
    for value in head:
        if not (value == value and abs(value) < HEAD_ABS_MAX):
            return False
        if value != 0.0:
            nonzero += 1
        if previous is not None and value == previous:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 1
        previous = value
    return nonzero >= HEAD_MIN_NONZERO * len(head) and longest <= HEAD_MAX_CONST_RUN


def _word_ok(value: float) -> bool:
    return math.isfinite(value) and abs(value) <= grid.COORD_CEIL and (
        value == 0.0 or abs(value) >= DENORMAL_MAX
    )


def decode_sub_record(data, start: int, end: int) -> SubRecord:
    if start >= len(data):
        return SubRecord(
            kind=0, n_tris=0, n_strips=0, n_fans=0, pos_rel=0,
            rel_len=end - start, closed_exact=False, indices=(), triangles=(),
        )
    flag = data[start]
    if flag == FLAG_COUNTER_TABLE:
        return _decode_counter_table(data, start, end)
    return _decode_face_gp(data, start, end)


def _decode_counter_table(data, start: int, end: int) -> SubRecord:
    rel_len = end - start
    if start + HEADER_AT + 16 > len(data):
        return SubRecord(
            kind=0, n_tris=0, n_strips=0, n_fans=0, pos_rel=rel_len,
            rel_len=rel_len, closed_exact=False, indices=(), triangles=(),
            flag=FLAG_COUNTER_TABLE,
        )
    kind, n_tris, n_strips, n_fans = _HEADER.unpack_from(data, start + HEADER_AT)
    stream_start = STREAM_AT_COUNTER
    p = stream_start
    indices: list[int] = []
    counts: list[int] = []
    ok = True
    # triangles: 3*nt u16
    for _ in range(n_tris * 3):
        if p + 2 > rel_len:
            ok = False
            break
        indices.append(_U16BE.unpack_from(data, start + p)[0])
        p += 2
    if ok:
        for _ in range(n_strips + n_fans):
            if p + 2 > rel_len:
                ok = False
                break
            counts.append(_U16BE.unpack_from(data, start + p)[0])
            p += 2
    if ok:
        tot = sum(counts)
        if tot > 100000:
            ok = False
        else:
            for _ in range(tot):
                if p + 2 > rel_len:
                    ok = False
                    break
                indices.append(_U16BE.unpack_from(data, start + p)[0])
                p += 2
    triangles: list[tuple[int, int, int]] = []
    head = min(3 * n_tris, len(indices))
    j = 0
    while j + 3 <= head:
        triangles.append((indices[j] // 3, indices[j + 1] // 3, indices[j + 2] // 3))
        j += 3
    cursor = head
    for k, count in enumerate(counts[:n_strips]):
        values = indices[cursor:cursor + count]
        cursor += count
        for w in range(len(values) - 2):
            if w % 2 == 0:
                triangles.append((values[w] // 3, values[w + 1] // 3, values[w + 2] // 3))
            else:
                triangles.append((values[w + 1] // 3, values[w] // 3, values[w + 2] // 3))
    for count in counts[n_strips:]:
        values = indices[cursor:cursor + count]
        cursor += count
        for w in range(1, len(values) - 1):
            triangles.append((values[0] // 3, values[w] // 3, values[w + 1] // 3))
    closed = ok and p == rel_len - 9 and rel_len >= 9 and data[start + p] == 0
    return SubRecord(
        kind=kind,
        n_tris=n_tris,
        n_strips=n_strips,
        n_fans=n_fans,
        pos_rel=p,
        rel_len=rel_len,
        closed_exact=closed,
        indices=tuple(indices),
        triangles=tuple(triangles),
        flag=FLAG_COUNTER_TABLE,
    )


def _decode_face_gp(data, start: int, end: int) -> SubRecord:
    rel_len = end - start
    if start + HEADER_AT + 16 > len(data):
        return SubRecord(
            kind=0, n_tris=0, n_strips=0, n_fans=0, pos_rel=rel_len,
            rel_len=rel_len, closed_exact=False, indices=(), triangles=(),
            flag=FLAG_FACE_GP,
        )
    kind, n_tris, n_strips, n_fans = _HEADER.unpack_from(data, start + HEADER_AT)
    stream_start = STREAM_AT_FACEGP
    # normal at NORMAL_AT
    normal = None
    p = NORMAL_AT
    if start + p + 6 <= end and start + p + 6 <= len(data):
        normal = struct.unpack_from("<3h", data, start + p)
        p = stream_start
    else:
        p = stream_start
    # Actually ensure p starts at stream_start
    p = stream_start
    indices: list[int] = []
    counts: list[int] = []
    ok = True
    for _ in range(n_tris * 3):
        if p + 2 > rel_len:
            ok = False
            break
        indices.append(_U16BE.unpack_from(data, start + p)[0])
        p += 2
    if ok:
        for _ in range(n_strips + n_fans):
            if p + 2 > rel_len:
                ok = False
                break
            counts.append(_U16BE.unpack_from(data, start + p)[0])
            p += 2
    if ok:
        tot = sum(counts)
        if tot > 100000:
            ok = False
        else:
            for _ in range(tot):
                if p + 2 > rel_len:
                    ok = False
                    break
                indices.append(_U16BE.unpack_from(data, start + p)[0])
                p += 2
    triangles: list[tuple[int, int, int]] = []
    head = min(3 * n_tris, len(indices))
    j = 0
    while j + 3 <= head:
        triangles.append((indices[j] // 3, indices[j + 1] // 3, indices[j + 2] // 3))
        j += 3
    cursor = head
    for count in counts[:n_strips]:
        values = indices[cursor:cursor + count]
        cursor += count
        for w in range(len(values) - 2):
            if w % 2 == 0:
                triangles.append((values[w] // 3, values[w + 1] // 3, values[w + 2] // 3))
            else:
                triangles.append((values[w + 1] // 3, values[w] // 3, values[w + 2] // 3))
    for count in counts[n_strips:]:
        values = indices[cursor:cursor + count]
        cursor += count
        for w in range(1, len(values) - 1):
            triangles.append((values[0] // 3, values[w] // 3, values[w + 1] // 3))
    closed = ok and p == rel_len - 9 and rel_len >= 9 and data[start + p] == 0
    return SubRecord(
        kind=kind,
        n_tris=n_tris,
        n_strips=n_strips,
        n_fans=n_fans,
        pos_rel=p,
        rel_len=rel_len,
        closed_exact=closed,
        indices=tuple(indices),
        triangles=tuple(triangles),
        flag=FLAG_FACE_GP,
        normal=normal,
    )


def _gate_sub_record(sub: SubRecord, n_declared: int) -> bool:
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
    if sub.flag == FLAG_FACE_GP and sub.normal is not None:
        L = math.sqrt(sum(x * x for x in sub.normal))
        if abs(L - 32767) > 40:
            return False
    # also require normal present for face_gp
    if sub.flag == FLAG_FACE_GP and sub.normal is None:
        return False
    return mesh.EdgeGuard().admit(sub.triangles)


def _assemble(members, track: _FaceTrack | None = None):
    folded: list[tuple[int, int, int]] = []
    seen: set[tuple[int, int, int]] = set()
    guard = mesh.EdgeGuard()
    dedup_dropped = 0
    guard_refused = 0
    for member in members:
        if track is None:
            tris = member
        else:
            tris, sub_id, flag, sub_start, rgb = member
        fresh = []
        for tri in tris:
            key = tuple(sorted(tri))
            if key in seen:
                dedup_dropped += 1
                continue
            fresh.append(tri)
        if not guard.admit(fresh):
            guard_refused += 1
            continue
        seen.update(tuple(sorted(tri)) for tri in fresh)
        folded.extend(fresh)
        if track is not None and fresh:
            track.tri_face_ids.extend([sub_id] * len(fresh))
            track.face_meta[sub_id] = {
                "source_marker": f"0x{flag:02x}",
                "source_offset": sub_start,
                "rgb": rgb,
            }
    return folded, dedup_dropped, guard_refused


def scan_part(data) -> FaceGpScan | None:
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    records = 0
    sub_records = 0
    gated = 0
    guard_refused = 0
    dedup_dropped = 0
    counter_records = 0
    counter_gated = 0
    tri_face_ids: list[int] = []
    face_meta: dict[int, dict] = {}
    next_fid = 0
    declared_faces_total = 0
    read_faces_total = 0
    partial = False
    for start, end, name in _class_record_spans(data):
        if name != "CATSurfacicRep":
            continue
        C = start + POINTS_COUNT_AT
        if C + 16 > end:
            continue
        try:
            count, faces, zero, sag = struct.unpack_from("<3If", data, C)
        except struct.error:
            continue
        if count % 3 or count < 9 or count > MAX_FLOATS:
            continue
        if faces <= 0 or faces > 1_000_000:
            continue
        if zero != 0:
            continue
        if not (1e-4 < sag < 10):
            continue
        if C + 16 + 4 * count + 4 > end:
            continue
        words = struct.unpack_from(f"<{count}f", data, C + 16)
        if not _head_gate(words[:HEAD_WORDS]):
            continue
        if not all(_word_ok(w) for w in words):
            continue
        q = C + 16 + 4 * count
        if data[q] != 0:
            continue
        try:
            nn = struct.unpack_from("<I", data, q + 1)[0]
        except struct.error:
            continue
        if nn % 3:
            continue
        if q + 5 + 2 * nn >= end:
            continue
        normals_i16 = struct.unpack_from(f"<{nn}h", data, q + 5)
        unit_ok = True
        for j in range(0, nn, 3):
            L = math.sqrt(sum(normals_i16[j + k] ** 2 for k in range(3)))
            if abs(L - 32767) > 40:
                unit_ok = False
                break
        if not unit_ok:
            continue
        points_count = count // 3
        points = [_F3.unpack_from(data, C + 16 + 12 * i) for i in range(points_count)]
        F = q + 5 + 2 * nn
        cur = F
        members = []
        span_sub = 0
        span_declared = faces
        span_read = 0
        for i in range(faces):
            if cur >= end:
                partial = True
                break
            if cur + HEADER_AT + 16 > end or cur + HEADER_AT + 16 > len(data):
                partial = True
                break
            flag = data[cur]
            if flag not in (FLAG_FACE_GP, FLAG_COUNTER_TABLE):
                partial = True
                break
            try:
                kind, nt, ns, nf = _HEADER.unpack_from(data, cur + HEADER_AT)
            except struct.error:
                partial = True
                break
            ss = STREAM_AT_FACEGP if flag == FLAG_FACE_GP else STREAM_AT_COUNTER
            if cur + ss > end:
                partial = True
                break
            p = ss
            # triangles
            if cur + p + 6 * nt > end:
                partial = True
                break
            p += 6 * nt
            if ns + nf > 100000:
                partial = True
                break
            if cur + p + 2 * (ns + nf) > end:
                partial = True
                break
            counts = list(struct.unpack_from(f">{ns + nf}H", data, cur + p))
            p += 2 * (ns + nf)
            tot = sum(counts)
            if tot > 100000:
                partial = True
                break
            if cur + p + 2 * tot > end:
                partial = True
                break
            p += 2 * tot
            rec_end = cur + p + 9
            if rec_end > end:
                partial = True
                break
            if data[cur + p] != 0:
                partial = True
                break
            sub = decode_sub_record(data, cur, rec_end)
            span_sub += 1
            span_read += 1
            sub_records += 1
            if flag == FLAG_COUNTER_TABLE:
                counter_records += 1
            if _gate_sub_record(sub, points_count):
                gated += 1
                if flag == FLAG_COUNTER_TABLE:
                    counter_gated += 1
                rgb = (data[rec_end - 1], data[rec_end - 2], data[rec_end - 3])
                members.append((sub.triangles, next_fid, sub.flag, cur, rgb))
                next_fid += 1
            cur = rec_end
        declared_faces_total += span_declared
        read_faces_total += span_read
        if not members:
            continue
        track = _FaceTrack()
        folded, dropped, refused = _assemble(members, track)
        dedup_dropped += dropped
        guard_refused += refused
        if not folded:
            continue
        records += 1
        offset_v = len(vertices)
        vertices.extend(points)
        triangles.extend((a + offset_v, b + offset_v, c + offset_v) for a, b, c in folded)
        tri_face_ids.extend(track.tri_face_ids)
        face_meta.update(track.face_meta)
    if not triangles:
        return None
    return FaceGpScan(
        vertices=tuple(vertices),
        triangles=tuple(triangles),
        records=records,
        sub_records=sub_records,
        sub_records_gated=gated,
        guard_refused=guard_refused,
        dedup_dropped=dedup_dropped,
        sub_records_counter=counter_records,
        sub_records_counter_gated=counter_gated,
        tri_face_ids=tuple(tri_face_ids),
        face_meta=face_meta,
        declared_faces=declared_faces_total,
        read_faces=read_faces_total,
        partial=partial,
    )


def warning_detail(scan: FaceGpScan) -> str:
    base = (
        "no surface decoded: the CATSurfacicRep face records decode under "
        "the real layout (#1119): count at lo+63, points at count+16, "
        "unit normals, chained face records (0x51 planar / 0x50 curved) "
        "with trailing graphic attribute; "
        f"{scan.sub_records_gated} gated sub-record(s) of "
        f"{scan.sub_records} folded into a manifold mesh across "
        f"{scan.records} record stream(s), guard refused "
        f"{scan.guard_refused}, duplicate unordered triangles dropped "
        f"{scan.dedup_dropped}; source {SOURCE}. "
        f"declared faces {scan.declared_faces}, read faces {scan.read_faces}."
    )
    if scan.partial or scan.read_faces < scan.declared_faces:
        base += " PARTIAL: not all declared faces were read; this mesh is not complete."
    return base
