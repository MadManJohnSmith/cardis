"""The reader of compact see-body nodes that #1141 replaced.

It found the face records by searching for the graphic attribute before each
one, so it lost the first face of a node, and it took the attribute of the
record before for the colour. The notes W26, W28, dyn-842, dyn-843 and the
mesh-gap ones measured the corpus with it, so their scripts keep it to give the
same numbers again. New code uses ``catpart.geometry.seebody_gp``. Everything
below is copied from that module at ``415d4ad0``.
"""

from __future__ import annotations

import dataclasses
import re
import struct

from catpart.geometry import composite, mesh

SOURCE = "seebody-compact-face-gp"

SHAPES = {0: 3, 1: 0, 2: 1, 3: 2}
DEFAULT_COLOR = (210, 210, 255)
#: Walk-exact node bound (anti-OOM): the declared vertex count must stay
#: inside a part-scale envelope before the LCP table's slot list is built.
MAX_VERTS = 3_000_000
_TAG_51_RE = re.compile(rb"\x02\x00\x33\x32")
_TAG_50_RE = re.compile(rb"[\x20\x30]\x04\x04\xff\xff.{3}\x50", re.DOTALL)
#: the 0x50 header shape with the 0x51 event flag (format A-51 records;
#: the normal 0x51 records are excluded by their ``02 00 33 32`` tag)
_HDR_51_RE = re.compile(rb"[\x20\x30]\x04\x04\xff\xff.{3}\x51", re.DOTALL)
_TERM_RE = re.compile(rb"[\x20\x30]\x04\x04\xff\xff.{3}\x00", re.DOTALL)


@dataclasses.dataclass(frozen=True)
class SeeBodyScan:
    """One part's compact see-body decode."""

    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]
    tri_colors: tuple[tuple[int, int, int], ...]
    nodes: int
    #: Nodes using the two-sample, candidate full-XYZ array framing.
    full_write_nodes: int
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
        return int.from_bytes(data[p + 1 : p + 5], "little"), p + 5
    return data[p], p + 1


def _find_cgr_nodes(data: bytes):
    nodes = []
    pos = 0
    n = len(data)
    while True:
        npos = data.find(b"\x04\x04\xfd\xff", pos)
        if npos < 0:
            break
        node = _node_at(data, npos, n)
        if node is not None:
            nodes.append(node)
        pos = npos + 4
    return nodes


#: The shipped token form: ``ff ff 02 00`` + P1g float count.
CGR_TOKEN = b"\xff\xff\x02\x00"
#: The count-first token form (dyn-30, candidate): ``ff ff 00 ff`` +
#: u32le float count.  Measured on the see-body-empty population: the
#: only exact-walk node form of 9/25 parts (the shipped form finds no
#: token at all in them).
CGR_COUNT_FIRST_TOKEN = b"\xff\xff\x00\xff"
#: The vertex-region header signature (sag=0.2f, angle=pi/4 before it).
CGR_HEADER_SIG = b"\xa5\xd4\x68\x53"


def _node_at(data: bytes, npos: int, n: int):
    """One ``04 04 fd ff`` node under the declared vertex-region law.

    Tries the shipped token form first, then the count-first form; the
    first walk-exact declaration wins (one node per magic, the shipped
    priority kept).  Every gate below is the committed one: the 2-bit
    LCP table walk must consume exactly the declared u32le write count,
    every coordinate must be plausible, and the region must fit.
    """
    limit = min(n, npos + 64)
    tok = data.find(CGR_TOKEN, npos + 4, limit)
    if tok >= 0 and tok + 5 <= n:
        try:
            n_floats, after = _read_p1g(data, tok + 4)
        except (IndexError, struct.error):
            n_floats = None
        if n_floats is not None:
            node = _walk_vertex_region(data, npos, n_floats, after)
            if node is not None:
                return node
            node = _walk_full_write_vertex_region(data, npos, n_floats, after)
            if node is not None:
                return node
    tok = data.find(CGR_COUNT_FIRST_TOKEN, npos + 4, limit)
    if tok >= 0 and tok + 8 <= n:
        n_floats = int.from_bytes(data[tok + 4 : tok + 8], "little")
        after = tok + 8
        node = _walk_vertex_region(data, npos, n_floats, after)
        if node is not None:
            return node
        return _walk_full_write_vertex_region(data, npos, n_floats, after)
    return None


def _walk_vertex_region(data: bytes, npos: int, n_floats: int, count_end: int):
    """The walk-exact gate of one declared vertex region (see _node_at)."""
    if not (n_floats > 0 and n_floats % 3 == 0 and n_floats // 3 <= MAX_VERTS):
        return None
    n_verts = n_floats // 3
    n = len(data)
    sig = data.find(CGR_HEADER_SIG, count_end, min(n, count_end + 32))
    if sig < 0:
        return None
    tab_start = sig + 5
    tab_len = (n_verts + 3) // 4
    wc_pos = tab_start + tab_len
    if wc_pos + 4 > n:
        return None
    wc = int.from_bytes(data[wc_pos : wc_pos + 4], "little")
    slots = []
    for i in range(tab_start, tab_start + tab_len):
        b = data[i]
        slots += [
            (b >> 0) & 3,
            (b >> 2) & 3,
            (b >> 4) & 3,
            (b >> 6) & 3,
        ]
    slots = slots[:n_verts]
    if wc != sum(SHAPES[v] for v in slots) or wc_pos + 4 + 4 * wc > n:
        return None
    fp = wc_pos + 4
    x = y = z = 0.0
    elems = []
    for v in slots:
        sh = SHAPES[v]
        if sh == 0:
            elems.append((v, None))
            continue
        if sh == 3:
            x, y, z = struct.unpack_from("<fff", data, fp)
            fp += 12
        elif sh == 2:
            y, z = struct.unpack_from("<ff", data, fp)
            fp += 8
        else:
            (z,) = struct.unpack_from("<f", data, fp)
            fp += 4
        if not (composite._nice(x) and composite._nice(y) and composite._nice(z)):
            return None
        elems.append((v, (x, y, z)))
    return (npos, n_verts, fp, elems, "lcp")


def _walk_full_write_vertex_region(data: bytes, npos: int, n_floats: int, count_end: int):
    """Read the candidate direct-XYZ variant measured in two gap parts.

    The declared float count and the normal CGR header remain in place,
    but marker ``0x01`` is followed by all ``n_floats`` xyz words rather
    than the LCP table/write-count pair.  This is deliberately lower
    priority than the walk-exact LCP framing, and the records still have
    to close byte-exactly and pass the merged manifold gate.
    """
    if not (n_floats > 0 and n_floats % 3 == 0 and n_floats // 3 <= MAX_VERTS):
        return None
    n_verts = n_floats // 3
    n = len(data)
    sig = data.find(CGR_HEADER_SIG, count_end, min(n, count_end + 32))
    if sig < 0 or sig + 5 > n or data[sig + 4] != 0x01:
        return None
    fp = sig + 5
    end = fp + 4 * n_floats
    if end > n:
        return None
    points = list(struct.iter_unpack("<fff", data[fp:end]))
    if not all(composite._nice(x) and composite._nice(y) and composite._nice(z) for x, y, z in points):
        return None
    elems = [(0, point) for point in points]
    return (npos, n_verts, end, elems, "candidate-full-write")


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


def _read_ref(data: bytes, p: int, width: int) -> tuple[int, int]:
    """One topology reference at ``p``: u8, or u16be on a wide node."""
    if width == 1:
        return data[p], p + 1
    return int.from_bytes(data[p : p + 2], "big"), p + 2


def _decode_loop_tables(
    data: bytes,
    p: int,
    rend: int,
    width: int,
    n_strips: int,
    n_fans: int,
    *,
    split: bool,
    resolver: _KeepResolver,
    points: list[tuple[float, float, float]],
) -> tuple[bool, int, list[tuple[int, int, int]], int]:
    """Walk a record's strip/fan tables under one of the two body orders.

    ``split=False`` is the W26 up-front law: one counts table holding the
    strips' and fans' counts, then their values in the same order.
    ``split=True`` is the W28 split law: the strips' counts and values,
    then the fans' counts and values.  The caller's byte-exact closure
    gate alone decides whether either reading is the record's body.
    """
    tris: list[tuple[int, int, int]] = []
    degenerate = 0
    ok = True

    def read_count(at: int) -> int:
        if width == 1:
            return data[at]
        return int.from_bytes(data[at : at + 2], "big")

    if split:
        for phase, count_n in ((0, n_strips), (1, n_fans)):
            if not ok:
                break
            cnts = []
            for _ in range(count_n):
                if p + width > rend:
                    ok = False
                    break
                c = read_count(p)
                p += width
                cnts.append(c)
            if not ok:
                break
            for c in cnts:
                if c < 3 or p + c * width > rend:
                    ok = False
                    break
                rloop = []
                for _j in range(c):
                    r, p = _read_ref(data, p, width)
                    rr = resolver.resolve(r)
                    if rr is None:
                        ok = False
                        break
                    rloop.append(rr)
                if not ok:
                    break
                kind_m = 0x42 if phase == 0 else 0x4C
                t, d = composite._loop_triangles(kind_m, rloop, points)
                tris.extend(t)
                degenerate += d
    else:
        if p + (n_strips + n_fans) * width > rend:
            ok = False
        else:
            cnts = []
            for _ in range(n_strips + n_fans):
                c = read_count(p)
                p += width
                cnts.append(c)
            for s_i, c in enumerate(cnts):
                if c < 3 or p + c * width > rend:
                    ok = False
                    break
                rloop = []
                for _j in range(c):
                    r, p = _read_ref(data, p, width)
                    rr = resolver.resolve(r)
                    if rr is None:
                        ok = False
                        break
                    rloop.append(rr)
                if not ok:
                    break
                kind_m = 0x42 if s_i < n_strips else 0x4C
                t, d = composite._loop_triangles(kind_m, rloop, points)
                tris.extend(t)
                degenerate += d
    return ok, p, tris, degenerate


def _scan(data: bytes) -> SeeBodyScan | None:
    nodes = _find_cgr_nodes(data)
    if not nodes:
        return None
    all_pts: list[tuple[float, float, float]] = []
    all_tris: list[tuple[int, int, int]] = []
    all_cols: list[tuple[int, int, int]] = []
    all_fids: list[int] = []
    face_meta: dict[int, dict] = {}
    next_fid = 0
    tot_recs = tot_exact = tot_acc = tot_degenerate = 0

    for ni, (npos, n_verts, fend, elems, _layout) in enumerate(nodes):
        hi = nodes[ni + 1][0] if ni + 1 < len(nodes) else len(data)
        width = 1 if n_verts <= 255 else 2
        events = []
        for m in _TAG_51_RE.finditer(data, fend, hi):
            o = m.start()
            if o >= fend + 5 and data[o - 5] == 0x51 and o + 49 <= hi and data[o + 44 : o + 46] == b"\x00\x03":
                has_col = (
                    o >= fend + 13
                    and data[o - 13] in (0x20, 0x30)
                    and data[o - 12 : o - 8] == b"\x04\x04\xff\xff"
                )
                has_b0 = (
                    o >= fend + 13
                    and data[o - 13] == 0xB0
                    and data[o - 12 : o - 9] == b"\x04\x04\xff"
                )
                rstart = o - 13 if (has_col or has_b0) else o - 5
                rgb = (data[o - 6], data[o - 7], data[o - 8]) if has_col else None
                events.append((rstart, 0x51, o + 44, rgb, "upfront"))
        for m in _HDR_51_RE.finditer(data, fend, hi):
            o = m.start()
            if (
                o + 60 <= hi
                and data[o + 13 : o + 17] != b"\x02\x00\x33\x32"
                and data[o + 13 : o + 15] == b"\x00\x00"
                and data[o + 55 : o + 57] == b"\x00\x03"
            ):
                rgb = (data[o + 7], data[o + 6], data[o + 5])
                events.append((o, 0x51, o + 55, rgb, "split"))
        for m in _TAG_50_RE.finditer(data, fend, hi):
            o = m.start()
            if o + 15 > hi:
                continue
            extra = int.from_bytes(data[o + 13 : o + 15], "little")
            if extra <= 256:
                kind_off = o + 55 + extra
                if kind_off + 7 <= hi and data[kind_off : kind_off + 2] == b"\x00\x00":
                    rgb = (data[o + 7], data[o + 6], data[o + 5])
                    events.append((o, 0x50, kind_off, rgb, "upfront"))
            elif (
                extra == 0xFFFF
                and o + 62 <= hi
                and data[o + 55 : o + 57] == b"\x00\x00"
            ):
                rgb = (data[o + 7], data[o + 6], data[o + 5])
                if data[o + 57] == 0xFF:
                    if o + 66 <= hi:
                        events.append((o, 0x50, o + 55, rgb, "escape"))
                else:
                    events.append((o, 0x50, o + 55, rgb, "split"))
        terms = [m.start() for m in _TERM_RE.finditer(data, fend, hi)]
        events.sort(key=lambda e: e[0])

        points: list[tuple[float, float, float]] = []
        resolver = _KeepResolver(elems, points)

        guard = mesh.EdgeGuard()
        node_tris: list[tuple[int, int, int]] = []
        node_cols: list[tuple[int, int, int]] = []
        node_fids: list[int] = []
        last_rgb = DEFAULT_COLOR
        tot_recs += len(events)

        for idx, (rstart, flag, kind_off, rgb, fmt) in enumerate(events):
            if rgb is not None:
                last_rgb = rgb
            rend = events[idx + 1][0] if idx + 1 < len(events) else hi
            for tm in terms:
                if rstart < tm < rend:
                    rend = tm
                    break
            if fmt == "escape":
                # format B: u16le counts nt at +58, ns at +62 (nf at +64
                # is header-only — the body's one table is ns counts)
                n_tris = int.from_bytes(data[kind_off + 3 : kind_off + 5], "little")
                n_strips = int.from_bytes(data[kind_off + 7 : kind_off + 9], "little")
                n_fans = 0
                p = kind_off + 11
            else:
                n_tris = data[kind_off + 2]
                n_strips = data[kind_off + 3]
                n_fans = data[kind_off + 4]
                p = kind_off + 5 + (8 if flag == 0x51 else 2)
            rec_tris: list[tuple[int, int, int]] = []
            rec_degenerate = 0
            ok = True
            for _ in range(n_tris):
                if p + 3 * width > rend:
                    ok = False
                    break
                a, p = _read_ref(data, p, width)
                b, p = _read_ref(data, p, width)
                c, p = _read_ref(data, p, width)
                ra, rb, rc = resolver.resolve(a), resolver.resolve(b), resolver.resolve(c)
                if ra is None or rb is None or rc is None:
                    ok = False
                    break
                if ra != rb and rb != rc and ra != rc:
                    rec_tris.append((ra, rb, rc))
                else:
                    rec_degenerate += 1
            if ok and (n_strips > 0 or n_fans > 0):
                if fmt == "escape":
                    if p + n_strips * width > rend:
                        ok = False
                    else:
                        cnts = []
                        for _ in range(n_strips):
                            c = data[p] if width == 1 else int.from_bytes(data[p : p + 2], "big")
                            p += width
                            cnts.append(c)
                        for c in cnts:
                            if c < 3 or p + c * width > rend:
                                ok = False
                                break
                            rloop = []
                            for _j in range(c):
                                r, p = _read_ref(data, p, width)
                                rr = resolver.resolve(r)
                                if rr is None:
                                    ok = False
                                    break
                                rloop.append(rr)
                            if not ok:
                                break
                            t, degenerate = composite._loop_triangles(0x42, rloop, points)
                            rec_tris.extend(t)
                            rec_degenerate += degenerate
                else:
                    loop_start = p
                    prefix_len = len(rec_tris)
                    prefix_degenerate = rec_degenerate
                    loop_point_len = len(points)
                    loop_origin_rank = resolver._origin_rank
                    loop_ok, p, loop_tris, loop_degenerate = _decode_loop_tables(
                        data,
                        p,
                        rend,
                        width,
                        n_strips,
                        n_fans,
                        split=(fmt == "split"),
                        resolver=resolver,
                        points=points,
                    )
                    ok = loop_ok
                    rec_tris.extend(loop_tris)
                    rec_degenerate += loop_degenerate
                    if (
                        flag == 0x50
                        and fmt == "upfront"
                        and n_strips > 0
                        and n_fans > 0
                        and not (ok and p in (rend, rend - 1))
                    ):
                        # The measured extra <= 256 mixed records carry the
                        # split-table body; retry that ordering only after
                        # the up-front reading missed exact closure.  The
                        # same-signature 0x51 tails are unverified and stay
                        # outside this fallback.
                        del rec_tris[prefix_len:]
                        rec_degenerate = prefix_degenerate
                        del points[loop_point_len:]
                        resolver._origin_rank = loop_origin_rank
                        p = loop_start
                        ok, p, loop_tris, loop_degenerate = _decode_loop_tables(
                            data,
                            p,
                            rend,
                            width,
                            n_strips,
                            n_fans,
                            split=True,
                            resolver=resolver,
                            points=points,
                        )
                        rec_tris.extend(loop_tris)
                        rec_degenerate += loop_degenerate
            if ok and p in (rend, rend - 1):
                tot_exact += 1
            if ok and p in (rend, rend - 1) and rec_tris and guard.admit(rec_tris):
                node_tris.extend(rec_tris)
                node_cols.extend([last_rgb] * len(rec_tris))
                face_meta[next_fid] = {
                    "source_marker": f"0x{flag:02x}",
                    "source_offset": rstart,
                    "rgb": last_rgb,
                }
                node_fids.extend([next_fid] * len(rec_tris))
                next_fid += 1
                tot_degenerate += rec_degenerate
                tot_acc += 1

        if node_tris:
            base = len(all_pts)
            all_pts.extend(points)
            all_tris.extend((a + base, b + base, c + base) for a, b, c in node_tris)
            all_cols.extend(node_cols)
            all_fids.extend(node_fids)

    if not all_tris or not mesh.mesh_stats(all_tris).manifold:
        return None
    return SeeBodyScan(
        vertices=tuple(all_pts),
        triangles=tuple(all_tris),
        tri_colors=tuple(all_cols),
        nodes=len(nodes),
        records_total=tot_recs,
        records_exact_close=tot_exact,
        records_accepted=tot_acc,
        degenerate_filtered=tot_degenerate,
        full_write_nodes=sum(1 for node in nodes if node[4] == "candidate-full-write"),
        tri_face_ids=tuple(all_fids),
        face_meta=face_meta,
    )


def scan_part(data: bytes) -> SeeBodyScan | None:
    """Decode a part's compact see-body face-GP nodes, fail-closed."""
    try:
        return _scan(data)
    except (IndexError, struct.error, ValueError):
        return None


def warning_detail(scan: SeeBodyScan) -> str:
    """The summary warning's prose (the counters the scan measured)."""
    detail = (
        f"{scan.nodes} compact see-body node(s), "
        f"{scan.records_accepted}/{scan.records_total} face record(s) "
        f"accepted ({scan.records_exact_close} byte-exact closures), "
        f"{len(scan.vertices)} vertices, {len(scan.triangles)} triangles: "
        "the declared vertex region's exact coordinate gate (2-bit LCP "
        "or candidate direct full-XYZ framing), "
        "the per-record byte-exact closure gate and the incremental "
        "edge guard (docs/evidence/2026-11-24-seebody-compact-face-gp.md)"
    )
    if scan.full_write_nodes:
        detail += f"; {scan.full_write_nodes} candidate direct full-XYZ node(s)"
    if scan.degenerate_filtered:
        detail += (
            f"; {scan.degenerate_filtered} collapsed (zero-area or "
            "repeated-coordinate) member triangle(s) skipped by the "
            "strip/fan law"
        )
    return detail
