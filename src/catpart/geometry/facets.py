"""The nested store's facet records and their primitive semantics (G3).

Adapted from ``scripts/triage/decode_facet_semantics.py`` (G3's corpus
decoder) with the decode semantics unchanged; the triage script stays
the analysis tool (ticket #32).

Model (docs/evidence/2026-11-09-facet-semantics.md):

- Record grammar (F1): ``01 <mk> <ty> ff [u32le n][12B f32le normal]
  [k u8 counts][n refs]`` — markers 0x41-0x4f; the 12-byte normal
  payload appears on 0x49/0x4a/0x4c (and on the 5-byte-form markers
  0x4b/0x4e, whose header carries one extra byte before ``ff``). The k
  count bytes (0..4) sum to n and delimit the ty sub-loops. The
  reference width is per-record u8 or u16be (big-endian), chosen by the
  tiling law (F1w, as corrected 2026-11-10 #35, class-bounded to clean
  stores 2026-11-10): a record is accepted when some (width, k) parse
  ends at or before the next record header (or the body end); the
  exact-tiling parse wins, then — on a gap edge of a CLEAN store (no
  ``01 02`` edge group and no trailer opener, the class where the
  defect was verified) — the store-width context: the widths of the
  store's exact-tile records (those ending at the next header position)
  vote, and a unanimous vote wins the gap-edge tie-break (a
  cluster-final u16be record before a gap keeps its width); mixed votes
  or no exact tiles fall back to the narrower width. Composite stores
  keep the unconditional narrower-width gap behavior (until G6 decodes
  the composite index space from first principles). Records tile their
  region header-to-header; content that fails every parse is gap
  variant content (unresolved), not exported geometry.
- Index space (F2, correction C8): the references are LEXICOGRAPHIC
  RANKS of the pool coordinates (x, then y, then z), not walk positions
  — on the clean subset the strip reading under lex ranks reproduces the
  stored normals at 0.9923 vs 0.2746 under walk order.
- Primitive semantics (F3/F4/F9/F10): 0x4a loops (and 0x42, which is
  structurally identical without the normal payload) are triangle-strip
  segments — (r_t, r_{t+1}, r_{t+2}) with the flip on odd t, phase reset
  per loop; 0x4c loops are closed polygons in ring order, fan-
  triangulated from the first corner (orientation-preserving for the CCW
  ring order). 0x41/0x49 satisfy the byte law n == 3*type. 0x49 is a
  TRIANGLE LIST on the composite path (2026-11-18,
  docs/evidence/2026-11-18-composite-0x49.md): its record carries no
  count table — n == 3*ty u16be element refs, three per triangle
  (270,270/270,270 in-space corpus candidates coplanar against the
  stored normal at 2e-3; 269,905/270,762 exact tiles) — so the composite
  reader emits three-ref strip loops for it
  (``composite.parse_049_record``) and the strip window
  (``composite._loop_triangles``) triangulates them.  This module's
  generic count-table reader
  (``parse_facet_record``) is unchanged and still sees 0x49 under the
  count law on the clean path (BR2 / ticket #54: BR2-07b resolves 3,657
  of the 3,737 0x49 records); the no-count law's clean-path adoption is
  a follow-up, not this ticket's change. 0x41's primitive reading is not
  established.
  0x41 carries 88 loops over 61 corpus records in TWO subsets — 45
  records resolve under the count law (53 loops: BR2-27), and 16 are
  count-variant and contribute 35 loops through the byte-parse fallback
  (:func:`record_loops`, one loop per count byte: BR2-27b). 0x44/0x4b/0x4e
  are open.
- Export convention (F5/F7): the winding law is counter-clockwise seen
  from the stored normal (right-hand rule, the OBJ/PLY convention) —
  every decoded triangle is emitted as-is; the only skips are
  degenerate strip triangles (a repeated vertex or an exactly-zero cross
  product). Repeated references are real geometry (strip joins / apex
  fans), never deduplicated.
"""

from __future__ import annotations

import dataclasses
import re
import struct

STRIP_RE = re.compile(rb"\x01[\x41-\x4f].\xff", re.DOTALL)

#: Candidate discovery for the two observed header forms: the 4-byte form
#: (``ff`` at +3) and the extended 6-byte form (``ff`` at +5, the
#: 0x47/0x4f family — docs/evidence/2026-11-18-extended-header-family.md).
#: The 5-byte variant (``ff`` at +4, the 0x4b/0x4e gap family) stays OUT of
#: discovery: its semantics are open (G2 unknown 6) and this scanner does
#: not change its status. The header length is derived from the ff position
#: (:func:`header_len`), never assumed to be +3.
FACET_HEADER_RE = re.compile(rb"\x01[\x41-\x4f](?:.\xff|..\xff|...\xff)", re.DOTALL)

#: The extended family's P1g-escaped header forms (#64, 2026-11-20): the
#: ``ty``/``b3``/``b4`` header bytes may each escape to ``ff + u32le``, so
#: the fixed ``ff`` before ``u32le n`` lands at +2 (``ty`` escaped — the
#: CAASdd*Stiffener gap records), +3 (``b3`` escaped — already inside
#: :data:`STRIP_RE`/:data:`FACET_HEADER_RE` discovery) or +4 (``b4``
#: escaped). The +2 and +4 shapes are invisible to both committed
#: patterns, so they get their own candidates; the parse itself
#: (``ty/b3/b4`` through ``read_count``) validates them.
EXTENDED_ESCAPED_TY_RE = re.compile(rb"\x01[\x43\x45\x46\x47\x4b\x4d\x4e\x4f]\xff", re.DOTALL)
EXTENDED_ESCAPED_B4_RE = re.compile(rb"\x01[\x43\x45\x46\x47\x4b\x4d\x4e\x4f].{2}\xff", re.DOTALL)

#: Loop families: strips (triangle-strip segments) and closed polygons.
STRIP_MARKERS = (0x41, 0x42, 0x49, 0x4A)
POLY_MARKERS = (0x4C,)
NORMAL_MARKERS_ALL = (0x49, 0x4A, 0x4B, 0x4C, 0x4E)  # carry the 12-B normal
SOUP_MARKERS = STRIP_MARKERS + POLY_MARKERS

#: Markers whose primitive semantics are pinned end-to-end by G3 (the
#: exported families); anything else a record parses under is reported
#: as an unresolved facet family in the summary warnings.
EXPORTED_MARKERS = (0x42, 0x4A, 0x4C)

MAX_REFS = 1_000_000  # G3's sanity cap on n


def header_len(data, o: int) -> int | None:
    """Header length of the facet record at ``o``, derived from ``ff``.

    4 for the short form (``01 <mk> <ty> ff``), 5 for the observed
    0x4b/0x4e variant (``ff`` at +4, reached only by direct callers —
    :data:`FACET_HEADER_RE` does not discover it), 6 for the extended
    form (``01 <mk> ty b3 b4 ff``, the 0x47/0x4f family, ``ff`` at +5).
    ``None`` when no form matches at ``o``.
    """
    for length in (4, 5, 6):
        if data[o + length - 1] == 0xFF:
            return length
    return None


def read_count(data, pos: int) -> tuple[int, int]:
    """One facet count: a u8, or ``ff`` escaping to a u32le (P1g form).

    Returns ``(value, next_pos)``. The escaped form appears at the count
    table's *first* entry on this corpus (the 528-ref 0x42 records,
    docs/evidence/2026-11-18-extended-header-family.md section 1); the
    same P1g encoding is already implemented by
    :func:`catpart.geometry.composite.read_count` for the list node's
    counts, and is reused here for the facet count table.
    """
    if data[pos] == 0xFF:
        return int.from_bytes(data[pos + 1 : pos + 5], "little"), pos + 5
    return data[pos], pos + 1


def read_counts(data, base: int, k: int, limit: int):
    """``k`` P1g counts from ``base``: ``(counts, byte_length)`` or ``None``.

    ``limit`` bounds the last count's bytes (the next header or the body
    end, whichever is nearer). The composite path reuses this reader so the
    escape and the byte length cannot drift between the two facet parsers."""
    counts = []
    pos = base
    for _ in range(k):
        end = pos + 5 if pos < limit and data[pos] == 0xFF else pos + 1
        if end > limit:
            return None
        value, pos = read_count(data, pos)
        if value > MAX_REFS:
            return None
        counts.append(value)
    return counts, pos - base


@dataclasses.dataclass(frozen=True)
class FacetRecord:
    """One facet record parsed under the (width, k) tiling law (F1/F1w)."""

    offset: int
    marker: int
    type: int
    header_len: int
    n: int
    width: int  # 1 = u8, 2 = u16be
    counts: tuple[int, ...]  # k loop counts (u8 or ff-escaped u32le), summing to n
    refs: tuple[int, ...]  # lexicographic ranks into the pool
    end: int
    normal: tuple[float, float, float] | None


@dataclasses.dataclass(frozen=True)
class FacetScan:
    """The facet content of one store body."""

    candidates: int  # STRIP_RE header positions
    records: tuple[FacetRecord, ...]  # records accepted by the tiling law
    unresolved_candidates: int  # header positions no parse accepted
    skipped_markers: dict[int, int]  # parsed records outside EXPORTED_MARKERS
    #: Multi-primitive (5/6-byte) records the clean path also reads.  They
    #: are `composite.ExtendedFacetRecord`s, attached by the caller that
    #: knows the store class (export.py), so this module stays independent
    #: of the composite reader.
    extended: tuple = ()


@dataclasses.dataclass(slots=True)
class _FacetChoice:
    width: int
    counts: list[int]
    counts_end: int
    end: int


@dataclasses.dataclass(slots=True)
class _FacetSelection:
    offset: int
    marker: int
    type: int
    header_len: int
    n: int
    has_normal: bool
    exact: _FacetChoice | None
    gap_w1: _FacetChoice | None
    gap_w2: _FacetChoice | None


def _select_facet_record(
    data, o: int, body_hi: int, nxt: int
) -> _FacetSelection | None:
    """Select the winning exact tile and first valid gap-edge parse per width.

    Reads counts at most once per ``k`` (independent of reference width) and
    defers vertex-reference and normal decoding until a candidate is accepted.
    """
    mk = data[o + 1]
    ty = data[o + 2]
    hlen = header_len(data, o)
    if hlen is None or hlen in (5, 6):
        # The extended 6-byte form is a different grammar (its own parser:
        # catpart.geometry.composite.parse_extended_facet_records).
        return None
    if o + hlen + 4 > body_hi:
        return None
    n = int.from_bytes(data[o + hlen : o + hlen + 4], "little")
    if not (0 <= n <= MAX_REFS):
        return None
    has_normal = mk in NORMAL_MARKERS_ALL
    base = o + hlen + 4 + (12 if has_normal else 0)
    if base > body_hi:
        return None
    limit = min(nxt, body_hi)
    # The type byte declares the loop count, so a record with more than
    # four loops is read at exactly that ``k`` (N-265 #1147: two cable
    # connector records with 42 and 41 loops were left unread).
    loop_counts = (0, 1, 2, 3, 4, ty) if ty > 4 else (0, 1, 2, 3, 4)
    exact: _FacetChoice | None = None
    gap_w1: _FacetChoice | None = None
    gap_w2: _FacetChoice | None = None
    for k in loop_counts:
        read = read_counts(data, base, k, limit)
        if read is None:
            break
        counts, counts_bytes = read
        if not ((n > 0 and sum(counts) == n) or (n == 0 and k == 0)):
            continue
        counts_end = base + counts_bytes
        end1 = counts_end + n
        end2 = counts_end + 2 * n
        if end1 == nxt:
            # Exact tiling with width 1 has rank (0, 1), the global minimum.
            exact = _FacetChoice(1, counts, counts_end, end1)
            break
        if end2 == nxt:
            # Exact tiling with width 2 has rank (0, 2); keep the smallest k
            # and continue checking later k values in case width 1 tiles
            # exactly (rank (0, 1) < (0, 2)).
            if exact is None:
                exact = _FacetChoice(2, counts, counts_end, end2)
            continue
        if exact is None:
            if end1 < nxt and gap_w1 is None:
                gap_w1 = _FacetChoice(1, counts, counts_end, end1)
            if end2 < nxt and gap_w2 is None:
                gap_w2 = _FacetChoice(2, counts, counts_end, end2)
    if exact is None and gap_w1 is None and gap_w2 is None:
        return None
    return _FacetSelection(
        offset=o,
        marker=mk,
        type=ty,
        header_len=hlen,
        n=n,
        has_normal=has_normal,
        exact=exact,
        gap_w1=gap_w1,
        gap_w2=gap_w2,
    )


def _resolve_selection(sel: _FacetSelection, prefer_width: int) -> _FacetChoice:
    """Resolve the winning choice under ``prefer_width`` (F1/F1w)."""
    if sel.exact is not None:
        return sel.exact
    if prefer_width == 2 and sel.gap_w2 is not None:
        return sel.gap_w2
    if sel.gap_w1 is not None:
        return sel.gap_w1
    assert sel.gap_w2 is not None
    return sel.gap_w2


def _build_facet_record(
    data, sel: _FacetSelection, choice: _FacetChoice
) -> FacetRecord:
    """Materialize a :class:`FacetRecord`, decoding refs and normal once."""
    if choice.width == 1:
        refs = struct.unpack_from(f"{sel.n}B", data, choice.counts_end)
    else:
        refs = struct.unpack_from(f">{sel.n}H", data, choice.counts_end)
    normal = None
    if sel.has_normal:
        at = sel.offset + sel.header_len + 4
        normal = struct.unpack("<fff", data[at : at + 12])
    return FacetRecord(
        offset=sel.offset,
        marker=sel.marker,
        type=sel.type,
        header_len=sel.header_len,
        n=sel.n,
        width=choice.width,
        counts=tuple(choice.counts),
        refs=refs,
        end=choice.end,
        normal=normal,
    )


def parse_facet_record(
    data, o: int, body_hi: int, nxt: int, prefer_width: int = 1
) -> FacetRecord | None:
    """Parse one facet record at header offset ``o`` under the tiling law.

    ``nxt`` is the next record header offset (or the body end). The
    (width, k) combo must end at or before ``nxt``; the exact-tiling
    parse wins, then the narrower width — except on a gap edge
    (``end < nxt``), where ``prefer_width`` (the store-width context
    derived by :func:`scan_facets`, default 1 = the historical narrower
    width) wins the tie-break (F1/F1w). Returns ``None`` when no
    variant of the grammar validates — gap variant content.
    """
    sel = _select_facet_record(data, o, body_hi, nxt)
    if sel is None:
        return None
    return _build_facet_record(data, sel, _resolve_selection(sel, prefer_width))


#: 5-byte (2-of-3 primitive) and 6-byte (3-of-3 primitive) multi-primitive
#: markers under the unified 4-bit facet bitmask:
#: bit0=triangles (ty), bit1=strips (b3), bit2=polygons (b4), bit3=normal.
MULTI_PRIM_HEADER_LEN = {
    0x43: 5, 0x45: 5, 0x46: 5,
    0x4B: 5, 0x4D: 5, 0x4E: 5,
    0x47: 6, 0x4F: 6,
}


def facet_headers(data, lo: int, hi: int) -> list[int]:
    """Every multi-primitive (5-byte or 6-byte) header candidate in ``[lo, hi)``.

    Discovery for the 5-byte (0x43/45/46/4b/4d/4e) and 6-byte (0x47/0x4f)
    multi-primitive forms under the unified 4-bit facet bitmask. The
    committed short-form discovery (:data:`STRIP_RE`) is unchanged.
    """
    return [
        m.start()
        for m in FACET_HEADER_RE.finditer(data, lo, hi)
        if header_len(data, m.start()) == MULTI_PRIM_HEADER_LEN.get(data[m.start() + 1])
    ]


def scan_facets(
    data, body_lo: int, body_hi: int, clean_store: bool = False
) -> FacetScan:
    """Walk the store body's facet region header-to-header (G3 scan_store).

    Candidates come from the ``01 [41-4f] . ff`` header regex; each
    accepted record's end positions the walk at the next header at or
    after it. Header positions no parse accepts are gap variant content
    and surface as ``unresolved_candidates``.

    ``clean_store`` bounds the store-width context to the clean store
    class (no ``01 02`` edge group and no trailer opener — the class
    where the cluster-final truncation was verified; #35's third
    re-scope, 2026-11-10). The store decode knows the class and passes
    it down. On a clean store every candidate header is selected once
    (F1w as corrected 2026-11-10 #35), exact-tile selections — those
    whose end equals the next header position — vote their width, and a
    unanimous vote becomes the gap-edge tie-break width while mixed
    votes (or no exact tiles) keep the default narrower-width
    preference; accepted selections are then materialized once during
    the header-to-header walk. Composite stores — the default, and any
    caller that does not pass the flag (fail-safe) — keep the historical
    unconditional width-1 gap behavior.
    """
    hdrs = [m.start() for m in STRIP_RE.finditer(data, body_lo, body_hi)]
    n_hdrs = len(hdrs)
    records: list[FacetRecord] = []
    consumed: set[int] = set()
    if clean_store:
        selections: list[_FacetSelection | None] = [None] * n_hdrs
        exact_widths: set[int] = set()
        for i, o in enumerate(hdrs):
            nxt = hdrs[i + 1] if i + 1 < n_hdrs else body_hi
            sel = _select_facet_record(data, o, body_hi, nxt)
            selections[i] = sel
            if sel is not None and sel.exact is not None:
                exact_widths.add(sel.exact.width)
        prefer = exact_widths.pop() if len(exact_widths) == 1 else 1
        i = 0
        while i < n_hdrs:
            sel = selections[i]
            if sel is None:
                i += 1
                continue
            rec = _build_facet_record(data, sel, _resolve_selection(sel, prefer))
            records.append(rec)
            consumed.add(hdrs[i])
            i += 1
            while i < n_hdrs and hdrs[i] < rec.end:
                i += 1
    else:
        i = 0
        while i < n_hdrs:
            o = hdrs[i]
            nxt = hdrs[i + 1] if i + 1 < n_hdrs else body_hi
            rec = parse_facet_record(data, o, body_hi, nxt, prefer_width=1)
            if rec is None:
                i += 1
                continue
            records.append(rec)
            consumed.add(o)
            i += 1
            while i < n_hdrs and hdrs[i] < rec.end:
                i += 1
    skipped: dict[int, int] = {}
    for rec in records:
        if rec.marker not in EXPORTED_MARKERS:
            skipped[rec.marker] = skipped.get(rec.marker, 0) + 1
    return FacetScan(
        candidates=n_hdrs,
        records=tuple(records),
        unresolved_candidates=n_hdrs - len(consumed),
        skipped_markers=skipped,
    )


def lex_rank_map(pool: list[tuple[float, float, float]]) -> list[int]:
    """Pool positions ordered by lexicographic rank of (x, y, z) (F2/C8).

    ``lex[rank]`` is the pool's walk position of the rank-``rank``
    coordinate triple; ties keep walk order (Python's stable sort, as in
    G3's decoder). Duplicate coordinates are not deduplicated.
    """
    return sorted(
        range(len(pool)),
        key=lambda i: (pool[i][0], pool[i][1], pool[i][2]),
    )


#: Before the vertex list of a facet store: ``ff ff 02 00 01``, the point count
#: and a second count (P1g), then ``u32be`` 0 (packed) or 1 (every value written).
VERTEX_LIST_TOKEN = b"\xff\xff\x02\x00\x01"
#: Values that a 2-bit slot of the packed form writes; the others repeat.
_SLOT_WRITES = (3, 0, 1, 2)


def _vertex_list(data, p: int, hi: int, count: int) -> list[tuple[float, float, float]] | None:
    """The vertex list whose point count is at ``p``, if it has ``count`` points."""
    read = read_counts(data, p, 2, hi)
    if read is None or read[0][0] != count:
        return None
    p += read[1] + 4
    if p > hi:
        return None
    form = int.from_bytes(data[p - 4 : p], "big")
    if form == 1:
        slots = [0] * count
        written = 3 * count
    elif form == 0:
        table = data[p : p + (count + 3) // 4]
        p += len(table)
        read = read_counts(data, p, 1, hi)
        if read is None:
            return None
        slots = [table[i // 4] >> (2 * (i % 4)) & 3 for i in range(count)]
        written = sum(_SLOT_WRITES[slot] for slot in slots)
        if read[0][0] != written:
            return None
        p += read[1]
    else:
        return None
    if p + 4 * written > hi:
        return None
    values = struct.unpack_from(f"<{written}f", data, p)
    points = []
    point = [0.0, 0.0, 0.0]
    at = 0
    for slot in slots:
        writes = _SLOT_WRITES[slot]
        point[3 - writes :] = values[at : at + writes]
        at += writes
        points.append(tuple(point))
    return points


def reference_order(data, lo: int, hi: int, pool: list[tuple[float, float, float]]) -> list[int]:
    """The pool position of each reference value.

    The facet node stores its vertices in the order that the references use.
    That order is read from the first list in ``[lo, hi)`` that has exactly the
    points of ``pool``; equal points keep the pool's order. Without such a list
    it is the order by x, y, z (:func:`lex_rank_map`).

    Evidence: docs/evidence/2026-12-21-dyn-863-clean-store-facets.md.
    """
    found = data.find(VERTEX_LIST_TOKEN, lo, hi)
    while found >= 0:
        points = _vertex_list(data, found + len(VERTEX_LIST_TOKEN), hi, len(pool))
        if points is not None:
            positions: dict[tuple[float, float, float], list[int]] = {}
            for i in reversed(range(len(pool))):
                positions.setdefault(pool[i], []).append(i)
            order = [positions[point].pop() for point in points if positions.get(point)]
            if len(order) == len(pool):
                return order
        found = data.find(VERTEX_LIST_TOKEN, found + 1, hi)
    return lex_rank_map(pool)


def record_loops(rec: FacetRecord) -> list[tuple[int, ...]]:
    """Split the record's references into its ty sub-loops (the k count
    bytes delimit them; G2's law, retained by G3)."""
    loops = []
    o = 0
    for c in rec.counts:
        loops.append(rec.refs[o : o + c])
        o += c
    return loops


def _cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


@dataclasses.dataclass(frozen=True)
class TriangleSoup:
    """The decoded triangle soup (G3's export convention)."""

    triangles: tuple[tuple[int, int, int], ...]  # pool walk positions
    degenerate_skipped: int
    #: Multi-primitive records that the manifold guard (or an empty
    #: emission) declined: they are parsed geometry that is NOT exported,
    #: so the summary must count them.
    extended_refused: int = 0


def _decode_soup(
    pool: list[tuple[float, float, float]],
    lex: list[int],
    scan: FacetScan,
    track_faces: bool,
):
    """The shared soup walk; returns ``(soup, tri_face_ids, face_meta)``.

    With ``track_faces`` every emitted triangle carries the index of the
    accepted record that produced it (``rec_id``: its position in
    ``scan.records``) and each such record's metadata is recorded under
    that id (``stored_normal``, ``source_marker`` as ``"0x.."``,
    ``source_offset``).  Without it the two side channels stay empty and
    the soup is byte-identical to the historical decode.
    """
    triangles: list[tuple[int, int, int]] = []
    tri_face_ids: list[int] = []
    face_meta: dict[int, dict] = {}
    degenerate = 0
    extended_refused = 0
    for rec_id, rec in enumerate(scan.records):
        if rec.marker not in SOUP_MARKERS:
            continue
        if track_faces:
            face_meta[rec_id] = {
                "stored_normal": rec.normal,
                "source_marker": f"0x{rec.marker:02x}",
                "source_offset": rec.offset,
            }
        for refs in record_loops(rec):
            pts = [lex[x] for x in refs]
            if rec.marker in POLY_MARKERS:
                for t in range(1, len(pts) - 1):
                    tri = (pts[0], pts[t], pts[t + 1])
                    a, b, c = pool[tri[0]], pool[tri[1]], pool[tri[2]]
                    if a == b or b == c or a == c:
                        degenerate += 1
                        continue
                    triangles.append(tri)
                    if track_faces:
                        tri_face_ids.append(rec_id)
            else:
                for t in range(len(pts) - 2):
                    tri = (pts[t], pts[t + 1], pts[t + 2])
                    if t % 2 == 1:
                        tri = (tri[2], tri[1], tri[0])
                    a, b, c = pool[tri[0]], pool[tri[1]], pool[tri[2]]
                    if a == b or b == c or a == c or _cross(_sub(b, a), _sub(c, a)) == (
                        0.0,
                        0.0,
                        0.0,
                    ):
                        degenerate += 1
                        continue
                    triangles.append(tri)
                    if track_faces:
                        tri_face_ids.append(rec_id)
    if scan.extended:
        # Multi-primitive records (5/6-byte headers) under the composite
        # reader's law: ty independent triangles, then the counts-delimited
        # loops (leading `strips` under the strip law, trailing `polygons`
        # under the fan law).  A record is emitted whole only when it keeps
        # the assembled mesh manifold (the same EdgeGuard the composite
        # path uses).
        from catpart.geometry.mesh import EdgeGuard

        guard = EdgeGuard.from_triangles(triangles)
        first_extended = len(scan.records)
        for ext_index, rec in enumerate(scan.extended):
            rec_degenerate = 0
            rec_triangles: list[tuple[int, int, int]] = []
            for j in range(0, 3 * rec.triangles, 3):
                tri = tuple(lex[x] for x in rec.refs[j : j + 3])
                a, b, c = pool[tri[0]], pool[tri[1]], pool[tri[2]]
                if a == b or b == c or a == c or _cross(_sub(b, a), _sub(c, a)) == (
                    0.0,
                    0.0,
                    0.0,
                ):
                    rec_degenerate += 1
                    continue
                rec_triangles.append(tri)
            o = 3 * rec.triangles
            for index, count in enumerate(rec.counts):
                pts = [lex[x] for x in rec.refs[o : o + count]]
                o += count
                if index < rec.strips:
                    for t in range(len(pts) - 2):
                        tri = (pts[t], pts[t + 1], pts[t + 2])
                        if t % 2 == 1:
                            tri = (tri[2], tri[1], tri[0])
                        a, b, c = pool[tri[0]], pool[tri[1]], pool[tri[2]]
                        if a == b or b == c or a == c or _cross(
                            _sub(b, a), _sub(c, a)
                        ) == (0.0, 0.0, 0.0):
                            rec_degenerate += 1
                            continue
                        rec_triangles.append(tri)
                else:
                    for t in range(1, len(pts) - 1):
                        tri = (pts[0], pts[t], pts[t + 1])
                        a, b, c = pool[tri[0]], pool[tri[1]], pool[tri[2]]
                        if a == b or b == c or a == c:
                            rec_degenerate += 1
                            continue
                        rec_triangles.append(tri)
            if not rec_triangles or not guard.admit(rec_triangles):
                extended_refused += 1
                continue
            degenerate += rec_degenerate
            triangles.extend(rec_triangles)
            if track_faces:
                rec_id = first_extended + ext_index
                face_meta[rec_id] = {
                    "stored_normal": rec.normal,
                    "source_marker": f"0x{rec.marker:02x}",
                    "source_offset": rec.offset,
                }
                tri_face_ids.extend([rec_id] * len(rec_triangles))
    return (
        TriangleSoup(
            triangles=tuple(triangles),
            degenerate_skipped=degenerate,
            extended_refused=extended_refused,
        ),
        tuple(tri_face_ids),
        face_meta,
    )


def decode_soup(
    pool: list[tuple[float, float, float]],
    lex: list[int],
    scan: FacetScan,
    *,
    track_faces: bool = False,
):
    """Decode the pinned facet families to a triangle soup (F3/F4/F5/F7).

    Strips: (r_t, r_{t+1}, r_{t+2}) with the flip on odd t, phase reset
    per loop. Polygons (0x4c): fan from the first corner. Skips exactly
    the degenerate strip triangles (repeated vertex or zero cross
    product — coordinate equality, as in G3's decoder); polygon fans
    skip only repeated vertices. Repeated references are real geometry.

    With ``track_faces`` the face side channel is returned too:
    ``(TriangleSoup, tri_face_ids, face_meta)`` (see
    :func:`decode_soup_with_faces`); the default call keeps the
    historical ``TriangleSoup`` return.
    """
    soup, tri_face_ids, face_meta = _decode_soup(pool, lex, scan, track_faces)
    if track_faces:
        return soup, tri_face_ids, face_meta
    return soup


def decode_soup_with_faces(
    pool: list[tuple[float, float, float]],
    lex: list[int],
    scan: FacetScan,
) -> tuple[TriangleSoup, tuple[int, ...], dict[int, dict]]:
    """Decode the soup plus its per-triangle face ids and record metadata.

    ``tri_face_ids[k]`` is the ``rec_id`` (index into ``scan.records``) of
    the accepted record that emitted ``soup.triangles[k]``;
    ``face_meta[rec_id]`` carries that record's ``stored_normal``,
    ``source_marker`` (``"0x<marker>"``) and ``source_offset``.  The
    soup itself is exactly :func:`decode_soup`'s.
    """
    return _decode_soup(pool, lex, scan, True)
