"""Compact ``CATSeeBodyCont`` CAT3DFaceGP decoder.

The parts of this route have no 01 06 pool: their mesh is in compact nodes
inside the ``CATSeeBodyCont`` / ``CATBRepModeContainer`` regions. A node
declares its points and its faces, and everything after its magic is read in
place, one field after the other::

    +0       04 04 fd ff, 00 00 00 01 00
    +9       f32 radius, 4 bytes (0 in every Dev node), 3 x f32 centre
    +29      u32le id
    +33      ff ff, then u8 0, or u8 2 and u8 0
    then     P1g   number of floats, 3 * points
             P1g   number of FACE RECORDS
             u8 0, f32 tessellation sag, f32 angle, a5 d4 68 53
             u8 0: a 2-bit shape per point, u32le number of written floats and
                   the written floats. SHAPES gives how many of x, y, z a
                   point writes; it keeps the rest of the point before it
             u8 1: all the floats
             u8 0, or u8 2 and 2 x f32 texture coordinates per point
             P1g   3 * n, the unit normals of the curved points (see
                   ``_after_normals``)
    then     the face records, each where the one before it ends
    then     u8 0

P1g is a u8, or ``ff`` and a u32le. A face record is::

    +0       u8         0x51 planar, 0x50 curved
    +1       u32le      id
    +5       u16le      length of a name (ffff = no name), and the name
    then     10 x f32   box and sphere
             u8 0, P1g x 4: kind (3 planar, 0 curved), triangles, strips, fans
             u8 (1 or ff in Dev, not decoded), u8 4 planar, 0 curved
             3 x i16le  the plane normal, length 32767 (0x51 only)
    then     the body, :mod:`catpart.geometry.face_record`

The references of a node with more than 255 points are u16be, else u8. A
reference to a point that writes nothing is the point before it. A run of
those at the start of a node is the initial state, the origin, which joins the
points only when a record uses it.

A node whose points do not fit its own counts is skipped, and the search goes on
right after its head (see ``MAX_REREAD``). In a node, a record
that does not fit its counts or does not end with its attribute ends the walk:
the faces that were declared and not read are counted (``records_total``
against ``records_exact_close``). A face that reads but does not pass the
gates is not emitted (``records_accepted``). The colour of a face is the one of
its own attribute, read as B, G, R.

Evidence: docs/evidence/2026-12-22-dyn-883-seebody-face-chain.md. The layout of
the points is from docs/evidence/2026-11-24-seebody-compact-face-gp.md.
"""

from __future__ import annotations

import dataclasses
import struct

from catpart.geometry import composite, mesh
from catpart.geometry.face_record import (
    FLAG_CURVED,
    FLAG_PLANAR,
    FaceBody,
    read_body,
    unit_normal,
)

SOURCE = "seebody-compact-face-gp"

SHAPES = {0: 3, 1: 0, 2: 1, 3: 2}
#: Walk-exact node bound (anti-OOM): the declared vertex count must stay
#: inside a part-scale envelope before the LCP table's slot list is built.
MAX_VERTS = 3_000_000
MAX_FACES = 1_000_000

#: Points that do not fit and face records that do not close can be read again
#: by the next node. When they add up to more than this many times the size of
#: the part, it is corrupt and is refused.
MAX_REREAD = 2

NODE_MAGIC = b"\x04\x04\xfd\xff\x00\x00\x00\x01\x00"
#: The two bytes before the counts of a node.
COUNTS_AT = 33
CGR_HEADER_SIG = b"\xa5\xd4\x68\x53"
#: A name of this length is no name.
NO_NAME = 0xFFFF


@dataclasses.dataclass(frozen=True)
class SeeBodyScan:
    """One part's compact see-body decode."""

    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]
    tri_colors: tuple[tuple[int, int, int], ...]
    nodes: int
    #: Nodes that write every float of their points.
    full_write_nodes: int
    #: The face records that the nodes declare, the ones that read, and the
    #: ones in the mesh.
    records_total: int
    records_exact_close: int
    records_accepted: int
    degenerate_filtered: int
    #: Per-triangle face id: the accepted ``0x51``/``0x50`` sub-record that
    #: emitted it (empty for callers that predate the side channel; the
    #: scan always fills it on the shipped path).
    tri_face_ids: tuple[int, ...] = ()
    #: ``face_id -> {"source_marker", "source_offset", "rgb"}`` for every
    #: accepted sub-record.
    face_meta: dict[int, dict] = dataclasses.field(default_factory=dict)


def _read_p1g(data: bytes, p: int) -> tuple[int, int]:
    if data[p] == 0xFF:
        return struct.unpack_from("<I", data, p + 1)[0], p + 5
    return data[p], p + 1


@dataclasses.dataclass(frozen=True)
class _Head:
    n_verts: int
    n_faces: int
    full_write: bool
    points_at: int


@dataclasses.dataclass(frozen=True)
class _Node:
    #: ``(shape, point)`` per declared point; ``None`` writes nothing. The whole
    #: list is ``None`` when the points do not fit.
    elems: list | None
    #: Where the search for the next node goes on: after the points that fit.
    end: int
    #: The first face record; ``None`` when no layout of the normals has one.
    first_face: int | None
    #: The bytes of the points and of the first face that did not read.
    wasted: int


def _head_at(data: bytes, start: int) -> _Head | None:
    """The head of a node at ``start``, or ``None`` when it is not one."""
    p = start + COUNTS_AT
    if data[p : p + 2] != b"\xff\xff":
        return None
    if data[p + 2 : p + 4] == b"\x02\x00":
        p += 4
    elif data[p + 2] == 0:
        p += 3
    else:
        return None
    n_floats, p = _read_p1g(data, p)
    n_faces, p = _read_p1g(data, p)
    if not 0 < n_floats <= 3 * MAX_VERTS or n_floats % 3 or n_faces > MAX_FACES:
        return None
    if data[p] != 0 or data[p + 9 : p + 13] != CGR_HEADER_SIG or data[p + 13] > 1:
        return None
    return _Head(n_floats // 3, n_faces, data[p + 13] == 1, p + 14)


def _find_cgr_nodes(data: bytes, pos: int) -> _Head | None:
    """The first node head from ``pos`` on."""
    while (start := data.find(NODE_MAGIC, pos)) >= 0:
        head = _try(_head_at, data, start)
        if head is not None:
            return head
        pos = start + len(NODE_MAGIC)
    return None


def _node_at(data: bytes, head: _Head) -> _Node:
    """The node after ``head``."""
    read = _all_points if head.full_write else _shaped_points
    elems, end = read(data, head.points_at, head.n_verts)
    if elems is None:
        return _Node(None, head.points_at, None, end - head.points_at)
    first_face, wasted = _first_face(data, end, head.n_verts) if head.n_faces else (None, 0)
    return _Node(elems, end, first_face, wasted)


def _shaped_points(data: bytes, tab_start: int, n_verts: int):
    """Points with a 2-bit shape each, and where the reading stopped.

    The points are ``None`` when they do not fit; the write count is the gate.
    """
    n = len(data)
    tab_len = (n_verts + 3) // 4
    wc_pos = tab_start + tab_len
    if wc_pos + 4 > n:
        return None, tab_start
    wc = struct.unpack_from("<I", data, wc_pos)[0]
    slots = [(byte >> shift) & 3 for byte in data[tab_start:wc_pos] for shift in (0, 2, 4, 6)]
    slots = slots[:n_verts]
    fp = wc_pos + 4
    if wc != sum(SHAPES[v] for v in slots) or fp + 4 * wc > n:
        return None, fp
    x = y = z = 0.0
    elems = []
    for v in slots:
        sh = SHAPES[v]
        if sh == 0:
            elems.append((v, None))
            continue
        if sh == 3:
            x, y, z = struct.unpack_from("<fff", data, fp)
        elif sh == 2:
            y, z = struct.unpack_from("<ff", data, fp)
        else:
            (z,) = struct.unpack_from("<f", data, fp)
        fp += 4 * sh
        if not (composite._nice(x) and composite._nice(y) and composite._nice(z)):
            return None, wc_pos + 4 + 4 * wc
        elems.append((v, (x, y, z)))
    return elems, fp


def _all_points(data: bytes, start: int, n_verts: int):
    """The same as :func:`_shaped_points`, for points that write every float."""
    end = start + 12 * n_verts
    if end > len(data):
        return None, start
    points = list(struct.iter_unpack("<fff", data[start:end]))
    if not all(composite._nice(value) for point in points for value in point):
        return None, end
    return [(0, point) for point in points], end


def _width(n_verts: int) -> int:
    """The bytes of a reference to one of ``n_verts`` points."""
    return 1 if n_verts <= 255 else 2


def _first_face(data: bytes, p: int, n_verts: int) -> tuple[int | None, int]:
    """The first face record, and the bytes of the ones that did not read.

    The layout of the normals is the one that has a face after it.
    """
    wasted = 0
    for after in _try(_after_normals, data, p, n_verts) or []:
        face, reached = _face_at(data, after, _width(n_verts))
        if face is not None:
            return after, wasted
        wasted += reached - after
    return None, wasted


def _after_normals(data: bytes, p: int, n_verts: int) -> list[int]:
    """Where the texture coordinates and the normals can end.

    A normal is stored as x and y (i16, 32767 = 1) and the sign of z. There are
    two layouts, and the node does not say which one it has. Short data can fit
    both, so the caller looks for a face record after each:

    - a P1g number of i16 values, the values, and 4 bits per normal: below 6
      the normal writes x and y, from 6 to 11 it writes nothing. The number of
      values must be the one that the table gives.
    - x and y of every normal, and one bit per normal. No x, y pair can be
      longer than 1.
    """
    if data[p] == 2:
        p += 8 * n_verts
    elif data[p] != 0:
        return []
    count, p = _read_p1g(data, p + 1)
    if count == 0:
        return [p]
    n = count // 3
    if count % 3 or n > n_verts:
        return []
    found = []
    n_values, values_at = _read_p1g(data, p)
    table_at = values_at + 2 * n_values
    after = table_at + (n + 1) // 2
    if after <= len(data):
        table = [nibble for byte in data[table_at:after] for nibble in (byte & 15, byte >> 4)]
        if max(table) < 12 and n_values == 2 * sum(nibble < 6 for nibble in table[:n]):
            found.append(after)
    after = p + 4 * n + (n + 7) // 8
    if after <= len(data):
        pairs = struct.iter_unpack("<2h", data[p : p + 4 * n])
        if all(x * x + y * y <= 32769 * 32769 for x, y in pairs):
            found.append(after)
    return found


class _KeepResolver:
    """Resolve LCP element references in O(1) each (AUD-06).

    A reference to a written element resolves to its written rank; a
    reference to a keep slot resolves to the immediately preceding
    written element (the LCP keep-slot convention), and a keep run that
    reaches the first slot resolves to the LCP initial state, the origin
    ``(0, 0, 0)`` (P1i) - appended lazily, only when a record actually
    references it, so a node whose records never use it keeps its exact
    point list.

    One forward pass records the rank every slot resolves to, so a node
    with one long keep run costs O(slots) once instead of a walk back
    over the run per reference (quadratic in the run length).
    """

    __slots__ = ("_resolved", "_points", "_origin_rank")

    def __init__(self, elems, points: list[tuple[float, float, float]]) -> None:
        self._resolved: list[int | None] = []
        self._points = points
        self._origin_rank: int | None = None
        rank: int | None = None
        for _v, pt in elems:
            if pt is not None:
                rank = len(points)
                points.append(pt)
            self._resolved.append(rank)

    @property
    def size(self) -> int:
        return len(self._resolved)

    def resolve(self, r: int) -> int | None:
        if r >= len(self._resolved):
            return None
        rank = self._resolved[r]
        if rank is not None:
            return rank
        if self._origin_rank is None:
            self._origin_rank = len(self._points)
            self._points.append((0.0, 0.0, 0.0))
        return self._origin_rank


@dataclasses.dataclass(frozen=True)
class _Face:
    flag: int
    normal: tuple[int, int, int] | None
    body: FaceBody


def _face_at(data: bytes, start: int, width: int) -> tuple[_Face | None, int]:
    """The face record at ``start``, ``None`` when it does not close, and where
    the reading stopped."""
    head = _try(_face_head, data, start)
    if head is None:
        return None, start
    flag, normal, body_at, counts = head
    body, reached = read_body(data, body_at, len(data), width, *counts)
    if body is None or not body.closed:
        return None, reached
    return _Face(flag, normal, body), reached


def _face_head(data: bytes, start: int):
    """Flag, normal, start of the body and its counts, or ``None``."""
    flag = data[start]
    if flag not in (FLAG_PLANAR, FLAG_CURVED):
        return None
    name = struct.unpack_from("<H", data, start + 5)[0]
    p = start + 7 + (0 if name == NO_NAME else name) + 40
    if data[p] != 0:
        return None
    kind, p = _read_p1g(data, p + 1)
    n_tris, p = _read_p1g(data, p)
    n_strips, p = _read_p1g(data, p)
    n_fans, p = _read_p1g(data, p)
    if (kind, data[p + 1]) != ((3, 4) if flag == FLAG_PLANAR else (0, 0)):
        return None
    p += 2
    normal = None
    if flag == FLAG_PLANAR:
        normal = struct.unpack_from("<3h", data, p)
        p += 6
    return flag, normal, p, (n_tris, n_strips, n_fans)


def _face_triangles(face: _Face, resolver: _KeepResolver, points):
    """``(triangles, collapsed ones)`` in point ranks, or ``None`` if refused."""
    body = face.body
    if face.normal is not None and not unit_normal(face.normal):
        return None
    if any(len(loop) < 3 for loop in body.strips + body.fans):
        return None
    if any(ref >= resolver.size for refs in (body.corners, *body.strips, *body.fans) for ref in refs):
        return None
    triangles = []
    degenerate = 0
    for k in range(0, len(body.corners), 3):
        a, b, c = (resolver.resolve(ref) for ref in body.corners[k : k + 3])
        if a != b and b != c and a != c:
            triangles.append((a, b, c))
        else:
            degenerate += 1
    for kind, loops in ((0x42, body.strips), (0x4C, body.fans)):
        for loop in loops:
            ranks = [resolver.resolve(ref) for ref in loop]
            found, skipped = composite._loop_triangles(kind, ranks, points)
            triangles.extend(found)
            degenerate += skipped
    return triangles, degenerate


def _scan(data: bytes) -> SeeBodyScan | None:
    all_pts: list[tuple[float, float, float]] = []
    all_tris: list[tuple[int, int, int]] = []
    all_cols: list[tuple[int, int, int]] = []
    all_fids: list[int] = []
    face_meta: dict[int, dict] = {}
    nodes = full_write_nodes = 0
    declared = read = tot_degenerate = 0

    pos = wasted = 0
    while (head := _find_cgr_nodes(data, pos)) is not None:
        if wasted > MAX_REREAD * len(data):
            return None
        node = _node_at(data, head)
        wasted += node.wasted
        pos = node.end
        if node.elems is None:
            continue
        nodes += 1
        full_write_nodes += head.full_write
        declared += head.n_faces
        points: list[tuple[float, float, float]] = []
        resolver = _KeepResolver(node.elems, points)
        guard = mesh.EdgeGuard()
        base, before = len(all_pts), len(all_tris)
        cur = node.first_face
        for _ in range(head.n_faces if cur is not None else 0):
            face, reached = _face_at(data, cur, _width(head.n_verts))
            if face is None:
                wasted += reached - cur
                break
            read += 1
            start, cur = cur, face.body.end
            found = _face_triangles(face, resolver, points)
            if found is None or not found[0] or not guard.admit(found[0]):
                continue
            triangles, degenerate = found
            face_id = len(face_meta)
            face_meta[face_id] = {
                "source_marker": f"0x{face.flag:02x}",
                "source_offset": start,
                "rgb": face.body.rgb,
            }
            all_tris.extend((a + base, b + base, c + base) for a, b, c in triangles)
            all_cols.extend([face.body.rgb] * len(triangles))
            all_fids.extend([face_id] * len(triangles))
            tot_degenerate += degenerate
        if len(all_tris) > before:
            all_pts.extend(points)
        if cur is not None:
            pos = cur

    if not all_tris or not mesh.mesh_stats(all_tris).manifold:
        return None
    return SeeBodyScan(
        vertices=tuple(all_pts),
        triangles=tuple(all_tris),
        tri_colors=tuple(all_cols),
        nodes=nodes,
        records_total=declared,
        records_exact_close=read,
        records_accepted=len(face_meta),
        degenerate_filtered=tot_degenerate,
        full_write_nodes=full_write_nodes,
        tri_face_ids=tuple(all_fids),
        face_meta=face_meta,
    )


def _try(read, data: bytes, *args):
    """``read``, with ``None`` for a structure that the data cuts."""
    try:
        return read(data, *args)
    except (IndexError, struct.error):
        return None


def scan_part(data: bytes) -> SeeBodyScan | None:
    """The mesh of a part's compact see-body nodes, or ``None``."""
    return _scan(data)


def warning_detail(scan: SeeBodyScan) -> str:
    """The summary warning's prose (the counters the scan measured)."""
    detail = (
        f"{scan.nodes} compact see-body node(s), "
        f"{scan.records_accepted} accepted of {scan.records_exact_close} read "
        f"of {scan.records_total} declared face record(s), "
        f"{len(scan.vertices)} vertices, {len(scan.triangles)} triangles: "
        "the exact coordinate gate of the points (2-bit shapes or all the "
        "floats), one chain of face records, each closed by its graphic "
        "attribute, and the incremental edge guard "
        "(docs/evidence/2026-12-22-dyn-883-seebody-face-chain.md)"
    )
    if scan.full_write_nodes:
        detail += f"; {scan.full_write_nodes} node(s) that write every float"
    if scan.degenerate_filtered:
        detail += (
            f"; {scan.degenerate_filtered} collapsed (zero-area or "
            "repeated-coordinate) member triangle(s) skipped by the "
            "strip/fan law"
        )
    return detail
