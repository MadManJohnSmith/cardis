"""The ``CATSurfacicRep`` face mesh (#1119).

A ``CATSurfacicRep`` class record that starts at ``lo`` holds one point
array and a chain of face records:

- ``C = lo+63``  u32le  number of floats (``3 * points``)
- ``C+4``        u32le  number of face records
- ``C+8``        u32le  0
- ``C+12``       f32le  tessellation sag
- ``C+16``       f32le  the points
- then           u8 0, u32le ``n``, i16le * ``n``: the unit normals of
  the curved points
- then the face records, one after the other, each:

    +0       u8         flag: 0x51 planar, 0x50 curved
    +49      4 x u32le  kind (3 planar, 0 curved), triangles, strips, fans
    +65      u8         4 planar, 0 curved
    +66      3 x i16le  the plane normal, length 32767 (0x51 only)
    then     u16be      3 per triangle, one count per strip and per fan,
                        then the values of the strips and fans; every
                        value is 3 * vertex
    then     u8 0 and the graphic attribute of THIS record:
             [0x20|0x30] a b ff ff B G R

Nothing is searched for: a record starts where the one before it ends, so
a record whose own counts or attribute do not fit ends the walk of its
class record, and the faces that were declared and not read are counted
(``declared_faces`` against ``sub_records``).  A record contributes only
through the strict gate (:func:`_gate_sub_record`) and the in-order,
manifold-safe assembly (:func:`_assemble`).

Evidence: docs/evidence/2026-12-21-dyn-858-face-gp-law.md.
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

MAX_FLOATS = 3_000_000
MAX_FACES = 1_000_000
#: Strips and fans of one record, and their values.
MAX_STREAM = 100_000

#: The bounds of the array's first words.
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
#: The zero byte and the graphic attribute that end a face record.
TAIL_BYTES = 9

_U32 = struct.Struct("<I")
_HEADER = struct.Struct("<4I")
_F3 = struct.Struct("<3f")


@dataclasses.dataclass(frozen=True)
class SubRecord:
    """One face record; ``length`` is what its own counts give, 0 if they do not fit."""

    flag: int = 0
    kind: int = 0
    n_tris: int = 0
    n_strips: int = 0
    n_fans: int = 0
    length: int = 0
    closed_exact: bool = False
    indices: tuple[int, ...] = ()
    triangles: tuple[tuple[int, int, int], ...] = ()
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
    """The face record that takes exactly ``[start, end)``."""
    sub = _read_record(data, start, end)
    return sub if sub.length == end - start else dataclasses.replace(sub, closed_exact=False)


def _read_record(data, start: int, end: int) -> SubRecord:
    """The face record at ``start``, bounded by ``end``."""
    end = min(end, len(data))
    if start + HEADER_AT + 16 > end:
        return SubRecord()
    flag = data[start]
    if flag == FLAG_FACE_GP:
        stream = start + STREAM_AT_FACEGP
    elif flag == FLAG_COUNTER_TABLE:
        stream = start + STREAM_AT_COUNTER
    else:
        return SubRecord(flag=flag)
    kind, n_tris, n_strips, n_fans = _HEADER.unpack_from(data, start + HEADER_AT)
    sub = SubRecord(flag=flag, kind=kind, n_tris=n_tris, n_strips=n_strips, n_fans=n_fans)
    n_counts = n_strips + n_fans
    counts_at = stream + 6 * n_tris
    values_at = counts_at + 2 * n_counts
    if n_counts > MAX_STREAM or values_at > end:
        return sub
    counts = struct.unpack_from(f">{n_counts}H", data, counts_at)
    n_values = sum(counts)
    tail = values_at + 2 * n_values
    if n_values > MAX_STREAM or tail + TAIL_BYTES > end:
        return sub
    corners = struct.unpack_from(f">{3 * n_tris}H", data, stream)
    values = struct.unpack_from(f">{n_values}H", data, values_at)
    triangles = [
        (corners[j] // 3, corners[j + 1] // 3, corners[j + 2] // 3)
        for j in range(0, len(corners), 3)
    ]
    cursor = 0
    for k, count in enumerate(counts):
        run = [value // 3 for value in values[cursor : cursor + count]]
        cursor += count
        for w in range(count - 2):
            if k >= n_strips:
                triangles.append((run[0], run[w + 1], run[w + 2]))
            elif w % 2 == 0:
                triangles.append((run[w], run[w + 1], run[w + 2]))
            else:
                triangles.append((run[w + 1], run[w], run[w + 2]))
    return dataclasses.replace(
        sub,
        length=tail + TAIL_BYTES - start,
        closed_exact=(
            data[tail] == 0
            and data[tail + 1] in (0x20, 0x30)
            and data[tail + 4] == data[tail + 5] == 0xFF
        ),
        indices=corners + values,
        triangles=tuple(triangles),
        normal=(
            struct.unpack_from("<3h", data, start + NORMAL_AT) if flag == FLAG_FACE_GP else None
        ),
    )


def _unit(normal) -> bool:
    return abs(math.sqrt(sum(value * value for value in normal)) - 32767) <= 40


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
    if sub.normal is not None and not _unit(sub.normal):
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
    records = sub_records = gated = guard_refused = dedup_dropped = 0
    counter_records = counter_gated = declared_faces = 0
    tri_face_ids: list[int] = []
    face_meta: dict[int, dict] = {}
    for start, end, name in _class_record_spans(data):
        if name != "CATSurfacicRep":
            continue
        head = start + POINTS_COUNT_AT
        if head + 16 > end:
            continue
        count, faces, zero, sag = struct.unpack_from("<3If", data, head)
        if count % 3 or not 9 <= count <= MAX_FLOATS:
            continue
        if not 1 <= faces <= MAX_FACES or zero != 0 or not 1e-4 < sag < 10:
            continue
        normals_at = head + 16 + 4 * count + 5
        if normals_at > end:
            continue
        words = struct.unpack_from(f"<{count}f", data, head + 16)
        if not _head_gate(words[:HEAD_WORDS]) or not all(_word_ok(word) for word in words):
            continue
        if data[normals_at - 5] != 0:
            continue
        n_normals = _U32.unpack_from(data, normals_at - 4)[0]
        cur = normals_at + 2 * n_normals
        if n_normals % 3 or cur >= end:
            continue
        normals = struct.unpack_from(f"<{n_normals}h", data, normals_at)
        if not all(_unit(normals[j : j + 3]) for j in range(0, n_normals, 3)):
            continue
        points = [words[j : j + 3] for j in range(0, count, 3)]
        declared_faces += faces
        members = []
        for _ in range(faces):
            sub = _read_record(data, cur, end)
            if not sub.closed_exact:
                break
            stop = cur + sub.length
            sub_records += 1
            counter_records += sub.flag == FLAG_COUNTER_TABLE
            if _gate_sub_record(sub, len(points)):
                rgb = (data[stop - 1], data[stop - 2], data[stop - 3])
                members.append((sub.triangles, gated, sub.flag, cur, rgb))
                gated += 1
                counter_gated += sub.flag == FLAG_COUNTER_TABLE
            cur = stop
        track = _FaceTrack()
        folded, dropped, refused = _assemble(members, track)
        dedup_dropped += dropped
        guard_refused += refused
        if not folded:
            continue
        records += 1
        offset = len(vertices)
        vertices.extend(points)
        triangles.extend((a + offset, b + offset, c + offset) for a, b, c in folded)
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
        declared_faces=declared_faces,
    )


def warning_detail(scan: FaceGpScan) -> str:
    return (
        "no surface decoded: the CATSurfacicRep face records decode as one "
        "chain (#1119: 0x51 planar and 0x50 curved records, each closed by "
        f"its graphic attribute); {scan.sub_records_gated} gated of "
        f"{scan.sub_records} read of {scan.declared_faces} declared face "
        f"record(s) folded into a manifold mesh across {scan.records} record "
        f"stream(s), guard refused {scan.guard_refused}, duplicate unordered "
        f"triangles dropped {scan.dedup_dropped}; source {SOURCE}"
    )
