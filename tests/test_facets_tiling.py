"""Facet record tiling: the clean-store width context on gap edges (P3-B, #35).

2026-11-10 re-scope: the greedy scanner's gap-edge tie-break
(``end < nxt``) no longer unconditionally prefers the narrower width. A
pre-pass over the store's exact-tile records (those whose end equals
the next header position) votes their reference width; a unanimous vote
wins the gap-edge tie-break, so a cluster-final u16be record before a
gap or a 5-byte-form header keeps its width instead of truncating to
the u8 half-read. Mixed votes (or no exact tiles) keep the historical
width-1 preference, so pure-w1 stores stay byte-identical.

2026-11-10 third re-scope (final): the store-width context is BOUNDED
to the clean store class — no ``01 02`` edge group AND no trailer
opener, the class where the cluster-final truncation was verified. The
store decode already knows the class; it passes one flag down to
:func:`scan_facets` (the exporter passes the knowledge from the
composite-space check it already performs). Composite stores — and any
caller that does not pass the flag, the fail-safe default — keep the
historical unconditional width-1 gap behavior exactly, until G6 decodes
the composite index space from first principles.

The tests are corpus-free: every store body is hand-assembled from the
F1 grammar (``01 <mk> <ty> ff [u32le n][k counts][n refs]``, marker
0x41 — a strip family, no normal payload). Reference payloads avoid the
coincidence classes that add spurious (width, k) variants: u16be refs
carry a non-zero high byte (the k+1 count window then never sums to n),
and no ref byte is ``01``-before-``[41-4f]``-before-``ff`` (no false
STRIP_RE headers). The golden export contract — the corpus-equivalent
byte-identity check through the export seam — lives in
``test_export_v1.py`` and runs unchanged.
"""

from __future__ import annotations

import struct

import pytest

from catpart.geometry import composite, facets
from catpart.geometry.export import ExportError, _export_store
from catpart.geometry.facets import scan_facets
from catpart.geometry.store import StoreSpan
from fixtures_gen import (
    NESTED_EDGE_SUBKIND,
    NESTED_FULL_WRAP,
    NESTED_POOL_SUBKIND,
    NESTED_VREC,
)
from timing_guard import best_seconds


def u32le(value: int) -> bytes:
    return struct.pack("<I", value)


def u16be_refs(values: tuple[int, ...]) -> bytes:
    return b"".join(struct.pack(">H", v) for v in values)


def facet_record(mk: int, ty: int, n: int, counts: tuple[int, ...], refs: bytes) -> bytes:
    """One 4-byte-form F1 record (0x41 carries no normal payload)."""
    out = bytearray(bytes((0x01, mk, ty, 0xFF)))
    out += u32le(n)
    out += bytes(counts)
    out += refs
    return bytes(out)


def five_byte_record(mk: int, ty: int, b3: int, tail: bytes) -> bytes:
    """One 5-byte-form F1 record (``01 <mk> <ty> <b3> ff ...``).

    STRIP_RE does not match this form, so the record is not a candidate:
    it sits in the gap between candidates (the observed 0x4b/0x4e
    variant). Its payload only has to avoid manufacturing a false
    ``01 [41-4f] . ff`` hit.
    """
    return bytes((0x01, mk, ty, b3, 0xFF)) + tail


W1_REFS = bytes((0x07, 0x0C, 0x11))  # n=3, u8
W2_REFS_3 = u16be_refs((0x0100, 0x0102, 0x0104))  # n=3, u16be
W2_REFS_4 = u16be_refs((0x0101, 0x0103, 0x0105, 0x0107))  # n=4, u16be
GAP = b"\xaa" * 6  # gap filler: no 0x01/0xff bytes, no false headers


def exact_w1() -> bytes:
    """A record whose u8 parse ends exactly at the next header."""
    return facet_record(0x41, 1, 3, (3,), W1_REFS)


def exact_w2() -> bytes:
    """A record whose u16be parse ends exactly at the next header (its
    u8 variant ends short — a gap edge — so the exact tile wins)."""
    return facet_record(0x41, 2, 3, (3,), W2_REFS_3)


def cluster_final_w2() -> bytes:
    """A u16be record followed by a gap: both width parses validate and
    end short of the next header, so the tie-break decides (the
    truncation case — the u8 half-read of the u16be payload)."""
    return facet_record(0x41, 1, 4, (4,), W2_REFS_4)


def exported_exact_w2() -> bytes:
    """``exact_w2`` under the exported 0x42 strip family (structurally
    0x4a without the normal payload; no (n, ty) byte law is checked on
    it)."""
    return facet_record(0x42, 1, 3, (3,), W2_REFS_3)


def exported_cluster_final_w2() -> bytes:
    """``cluster_final_w2`` under the exported 0x42 strip family."""
    return facet_record(0x42, 1, 4, (4,), W2_REFS_4)


# --- the store-width context (clean stores) --------------------------------


@pytest.mark.parametrize("clean_store", [False, True], ids=["default", "clean"])
def test_pure_w1_store_gap_record_stays_u8(clean_store: bool) -> None:
    """A store whose exact tiles are all u8 keeps the width-1 preference:
    the gap-edge record (whose u16be variant also validates) stays u8 —
    under the context (a unanimous u8 vote) and without it (the
    fail-safe default), alike."""
    body = exact_w1() + exact_w1() + cluster_final_w2() + b"\xaa" * 8
    scan = scan_facets(body, 0, len(body), clean_store=clean_store)
    assert scan.candidates == 3
    assert scan.unresolved_candidates == 0
    assert [r.width for r in scan.records] == [1, 1, 1]
    # the gap record keeps the historical u8 half-read of its u16be
    # payload (01 01 | 01 03 | ...): unchanged behavior at context 1
    assert scan.records[2].refs == (0x01, 0x01, 0x01, 0x03)
    assert scan.records[2].end == 37  # not the u16be variant's end (41)


def test_mixed_store_cluster_final_record_flips_to_u16be() -> None:
    """Exact u16be tiles vote 2 unanimously, so the cluster-final u16be
    record before a gap keeps its width (was truncated to u8). This is
    the unbounded mechanism's verdict, now reached on the clean-store
    path (the flag the store decode passes down)."""
    body = (
        exact_w2() + exact_w2() + cluster_final_w2() + GAP + exact_w2()
    )
    scan = scan_facets(body, 0, len(body), clean_store=True)
    assert scan.candidates == 4
    assert scan.unresolved_candidates == 0
    assert [r.width for r in scan.records] == [2, 2, 2, 2]
    assert scan.records[2].refs == (0x0101, 0x0103, 0x0105, 0x0107)
    assert scan.records[2].end == 47  # the u16be end, not the u8 half (43)


def test_mixed_store_before_5byte_header_flips_to_u16be() -> None:
    """Same flip when the gap hides a 5-byte-form record: it is not a
    candidate, so the cluster-final record's next header is far away and
    the store-width context still resolves the width."""
    five_byte = five_byte_record(
        0x4B, 0x01, 0x01, u32le(2) + bytes((0x33, 0x33)) + b"\x55" * 4
    )
    body = exact_w2() + cluster_final_w2() + five_byte + GAP + exact_w2()
    scan = scan_facets(body, 0, len(body), clean_store=True)
    assert scan.candidates == 3  # the 5-byte header is not a candidate
    assert scan.unresolved_candidates == 0
    assert [r.width for r in scan.records] == [2, 2, 2]
    assert scan.records[1].refs == (0x0101, 0x0103, 0x0105, 0x0107)
    assert scan.records[1].end == 32  # abuts the 5-byte-form record


@pytest.mark.parametrize("clean_store", [False, True], ids=["default", "clean"])
def test_ambiguous_store_keeps_width1_preference(clean_store: bool) -> None:
    """Exact tiles of both widths are a mixed vote: the gap-edge
    tie-break falls back to the historical narrower-width preference —
    under the context and without it, alike."""
    body = (
        exact_w1() + exact_w2() + cluster_final_w2() + b"\xaa" * 6
    )
    scan = scan_facets(body, 0, len(body), clean_store=clean_store)
    assert [r.width for r in scan.records] == [1, 2, 1]
    assert scan.records[2].refs == (0x01, 0x01, 0x01, 0x03)  # the u8 half-read
    assert scan.records[2].end == 40


@pytest.mark.parametrize("clean_store", [False, True], ids=["default", "clean"])
def test_store_without_exact_tiles_keeps_width1_preference(
    clean_store: bool,
) -> None:
    """No record ends at its next header: no votes at all, so the gap
    edges keep the historical width-1 preference — under the context
    and without it, alike."""
    body = cluster_final_w2() + GAP + cluster_final_w2() + b"\xaa" * 6
    scan = scan_facets(body, 0, len(body), clean_store=clean_store)
    assert scan.candidates == 2
    assert scan.unresolved_candidates == 0
    assert [r.width for r in scan.records] == [1, 1]
    assert [r.end for r in scan.records] == [13, 36]  # both u8 gap edges


@pytest.mark.parametrize("clean_store", [False, True], ids=["default", "clean"])
def test_scan_is_deterministic(clean_store: bool) -> None:
    """Scanning the same body twice yields identical records (the
    pre-pass reads, never writes)."""
    body = exact_w2() + cluster_final_w2() + GAP + exact_w2()
    assert scan_facets(
        body, 0, len(body), clean_store=clean_store
    ) == scan_facets(body, 0, len(body), clean_store=clean_store)


# --- the clean-store class bound (third re-scope, #35) ----------------------


def test_composite_store_keeps_width1_gap_behavior() -> None:
    """The bound: the store-width context applies ONLY to clean stores.
    A composite store (an ``01 02`` edge group or a trailer opener is
    present — the caller's knowledge, the scanner's flag) keeps the
    historical unconditional width-1 gap behavior: the same w2-exact +
    w1-gap structure that flips a clean store does NOT flip here. The
    default flag value — any caller that does not pass it — behaves as
    the composite path (fail-safe = the pre-bound behavior)."""
    body = exact_w2() + exact_w2() + cluster_final_w2() + GAP + exact_w2()
    default_scan = scan_facets(body, 0, len(body))
    composite_scan = scan_facets(body, 0, len(body), clean_store=False)
    assert default_scan == composite_scan
    assert composite_scan.candidates == 4
    assert composite_scan.unresolved_candidates == 0
    # the exact tiles still decode u16be; only the gap edge is bound
    assert [r.width for r in composite_scan.records] == [2, 2, 1, 2]
    assert composite_scan.records[2].refs == (0x01, 0x01, 0x01, 0x03)
    assert composite_scan.records[2].end == 43  # not the u16be end (47)


# --- the exporter plumbing (the flag through the export seam) ---------------

#: The composite-space classification.  At main 781d1fa (2026-11-10)
#: the exporter's undecoded-variant raise preceded the facet scan; the
#: stage-2c integration (#34, 2026-11-11) decodes composite stores
#: under the recovered merge law instead, so a composite body without a
#: token-bearing list node fails with the node gap (the store this
#: body builds carries no node).
COMPOSITE_DETAIL = (
    "composite store without a token-bearing list node "
    "(N1: 939/939 composite stores carry one)"
)


def pool_group_bytes(n_vertices: int) -> bytes:
    """One ``01 06`` pool group of ``n_vertices`` lex-distinct vertices.

    Vertex ``i`` sits at ``(i, i % 5, 0)``: the x coordinate is the walk
    index, so the lexicographic rank map is the identity and u16be
    references can name ranks directly; the y coordinate varies so the
    strip triangles are not collinear."""
    vertices = b"".join(
        NESTED_VREC + struct.pack("<fff", float(i), float(i % 5), 0.0)
        for i in range(n_vertices)
    )
    return (
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + b"\xff"
        + u32le(n_vertices)
        + vertices
    )


def gap_edge_store_body(composite: bool) -> bytes:
    """A store body with the corpus mixed-store structure: exact u16be
    tiles + a cluster-final u16be record before a gap. With 264 pool
    vertices both width parses stay in-pool, so the width decides the
    exported triangles (the u8 half-read of the cluster-final record is
    the (1, 1, 1 | 1, 1, 3) strip — every triangle degenerate)."""
    parts = [pool_group_bytes(264)]
    if composite:
        # G3 F8's edge-table sketch: the composite-index-space marker.
        parts.append(
            NESTED_FULL_WRAP
            + NESTED_EDGE_SUBKIND
            + b"\x02\x02"
            + struct.pack(">HH", 0, 1)
        )
    parts.append(exported_exact_w2())
    # second exact tile, distinct ranks (two identical records would
    # emit the same triangle twice)
    parts.append(facet_record(0x42, 1, 3, (3,), u16be_refs((0x0102, 0x0104, 0x0106))))
    parts.append(exported_cluster_final_w2())
    parts.append(GAP)
    return b"".join(parts)


def export_body(data: bytes):
    """Run the exporter's per-store seam on a hand-built body (the span
    a ``v5header``-origin locate would produce)."""
    span = StoreSpan(
        block_start=0,
        origin=0,
        origin_kind="v5header",
        body_lo=0,
        body_hi=len(data),
        catalog_len=0,
    )
    return _export_store(data, span, 0)


def test_export_passes_the_clean_store_flag_to_the_scanner() -> None:
    """The exporter passes the class knowledge its decode already
    performed (the composite-space check) down to :func:`scan_facets`:
    on the clean store the gap-edge record keeps its u16be width, and
    the exported soup carries the u16be reading's triangles (the
    width-1 fallback would leave the cluster-final record's half-read,
    all-degenerate strips)."""
    summary, flat, triangles = export_body(gap_edge_store_body(composite=False))
    assert summary["facet_candidate_count"] == 3
    assert summary["facet_record_count"] == 3
    assert len(flat) == 264
    assert sorted(triangles) == sorted(
        [
            (256, 258, 260),  # exact tile 1
            (258, 260, 262),  # exact tile 2
            (257, 259, 261),  # cluster-final record, u16be t=0
            (263, 261, 259),  # cluster-final record, u16be t=1 (flipped)
        ]
    )


def test_export_composite_classification_unchanged() -> None:
    """A composite store with the same w2-exact + w1-gap structure
    classifies exactly as at main: the undecoded-variant raise precedes
    the facet scan, byte-identical class and detail."""
    with pytest.raises(ExportError) as excinfo:
        export_body(gap_edge_store_body(composite=True))
    assert excinfo.value.error_class == "undecoded-variant"
    assert excinfo.value.detail == COMPOSITE_DETAIL


# --- the escaped facet count (2026-11-18) ---------------------------------


def escaped_count_record(n: int, refs: bytes) -> bytes:
    """One 4-byte-form record whose single count is the P1g escape
    ``ff <u32le n>`` (the 528-ref 0x42 records of the Gabarit store)."""
    out = bytearray(bytes((0x01, 0x42, 0x01, 0xFF)))
    out += u32le(n)
    out += b"\xff" + u32le(n)
    out += refs
    return bytes(out)


def test_escaped_facet_count_parses_as_one_count() -> None:
    """The count position reads the P1g escape (one byte, ``ff`` escapes
    to u32le) like the list node's counts do: the 300-ref record's
    single escaped count parses as ``(300,)`` instead of five raw u8
    count bytes that would not sum to n."""
    refs = u16be_refs(tuple(range(300)))
    body = escaped_count_record(300, refs)
    scan = scan_facets(body, 0, len(body))
    assert scan.candidates == 1
    assert scan.unresolved_candidates == 0
    (record,) = scan.records
    assert record.counts == (300,)
    assert record.n == 300
    assert record.width == 2
    assert record.end == len(body)
    assert record.refs[0] == 0 and record.refs[-1] == 299


def test_raw_u8_reading_of_the_escaped_count_would_reject() -> None:
    """The escape is load-bearing: reading the count position as raw u8
    bytes gives (255, 44, 1, 0, 0) — a sum of 300 that only tiles if the
    reference payload shifts five bytes, so the escaped form is the only
    exact tile. Pinned as a negative fixture: a record whose escaped
    count disagrees with n is not accepted."""
    refs = u16be_refs(tuple(range(300)))
    body = escaped_count_record(300, refs)
    broken = body[:4] + b"\xff" + u32le(301) + refs
    scan = scan_facets(broken, 0, len(broken))
    assert scan.records == ()
    assert scan.unresolved_candidates == 1


def test_extended_records_decode_ty_strip_and_polygon() -> None:
    from catpart.geometry.composite import ExtendedFacetRecord

    pool = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    lex = [0, 1, 2, 3]
    strip = ExtendedFacetRecord(
        offset=0,
        marker=0x4B,
        triangles=1,
        strips=1,
        polygons=0,
        counts=(3,),
        refs=(0, 1, 2, 0, 2, 3),
        end=6,
        normal=(0.0, 0.0, 1.0),
        width=1,
    )
    scan = facets.FacetScan(
        candidates=1,
        records=(),
        unresolved_candidates=0,
        skipped_markers={},
        extended=(strip,),
    )
    soup = facets.decode_soup(pool, lex, scan)
    assert soup.triangles == ((0, 1, 2), (0, 2, 3))
    polygon = ExtendedFacetRecord(
        offset=0,
        marker=0x4D,
        triangles=1,
        strips=0,
        polygons=1,
        counts=(4,),
        refs=(0, 1, 2, 3, 0, 1, 2),
        end=7,
        normal=None,
        width=1,
    )
    scan = facets.FacetScan(
        candidates=1,
        records=(),
        unresolved_candidates=0,
        skipped_markers={},
        extended=(polygon,),
    )
    soup = facets.decode_soup(pool, lex, scan)
    assert soup.triangles == ((0, 1, 2), (3, 0, 1), (3, 1, 2))


def test_extended_record_refused_by_the_guard_is_counted() -> None:
    from catpart.geometry.composite import ExtendedFacetRecord

    pool = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
    lex = [0, 1, 2]
    record = ExtendedFacetRecord(
        offset=0,
        marker=0x4B,
        triangles=1,
        strips=0,
        polygons=0,
        counts=(),
        refs=(0, 1, 2),
        end=3,
        normal=None,
        width=1,
    )
    scan = facets.FacetScan(
        candidates=3,
        records=(),
        unresolved_candidates=0,
        skipped_markers={},
        extended=(record, record, record),
    )
    soup = facets.decode_soup(pool, lex, scan)
    # Two uses per edge are admitted; the third copy would tip them past
    # the manifold invariant, so the guard refuses exactly that record.
    assert soup.triangles == ((0, 1, 2), (0, 1, 2))
    assert soup.extended_refused == 1


def _vertex_list_bytes(points, form: int, *, table: bytes = b"", values=()) -> bytes:
    """A vertex list as the facet node stores it (layout of ``b9b887db0d51``)."""
    head = b"\xff\xff\x02\x00\x01" + bytes([len(points)]) + b"\x04" + struct.pack(">I", form)
    if form == 0:
        return head + table + bytes([len(values)]) + struct.pack(f"<{len(values)}f", *values)
    return head + b"".join(struct.pack("<3f", *point) for point in points)


def test_references_follow_the_stored_vertex_list() -> None:
    # z runs slowest here, so the order by x, y, z is another one.
    stored = [(0.0, 0.0, -10.0), (0.0, 5.0, -10.0), (5.0, 0.0, -10.0), (0.0, 0.0, 0.0)]
    pool = [stored[3], stored[1], stored[0], stored[2]]
    want = [2, 1, 3, 0]
    # Slots: one value (z), two (y, z), then all three twice.
    packed = _vertex_list_bytes(
        stored,
        0,
        table=bytes([0b00_00_11_10]),
        values=(-10.0, 5.0, -10.0, *stored[2], *stored[3]),
    )
    full = _vertex_list_bytes(stored, 1)
    for body in (packed, full):
        data = b"\x00" * 7 + body + b"\x00" * 7
        assert facets.reference_order(data, 0, len(data), pool) == want
        # A list that is cut, or that has other points, is not used.
        cut = data[: 7 + len(body) - 1]
        assert facets.reference_order(cut, 0, len(cut), pool) == facets.lex_rank_map(pool)
        other = [*pool[:3], (9.0, 9.0, 9.0)]
        assert facets.reference_order(data, 0, len(data), other) == facets.lex_rank_map(other)
    assert facets.lex_rank_map(pool) != want


def test_only_headers_outside_the_read_records_are_unread() -> None:
    header = b"\x01\x4b\x01\x01\xff"  # 5-byte header, as in ``fe6d27fdc91c``
    escaped = b"\x01\x47\xff"  # its triangle count is an escaped u32
    data = header + b"\x00" * 25 + header + b"\x00" * 25 + escaped + b"\x00" * 8
    assert composite.unread_headers(data, 0, len(data), [(0, 30), (30, 60)]) == 1
    assert composite.unread_headers(data, 0, len(data), [(0, 30)]) == 2
    assert composite.unread_headers(data, 0, 60, [(0, 30), (30, 60)]) == 0


def test_a_record_reads_as_many_loops_as_its_type_byte_declares() -> None:
    """Six triangle loops (``ty = 6``): the two widest records of a Dev
    connector carry 42 and 41 loops and were left unread at ``k <= 4``
    (N-265, #1147)."""
    refs = tuple(range(0x0100, 0x0112))
    body = facet_record(0x42, 6, 18, (3,) * 6, u16be_refs(refs))
    record = facets.parse_facet_record(body, 0, len(body), len(body))
    assert record is not None
    assert record.counts == (3,) * 6
    assert record.refs == refs
    assert record.end == len(body)


def test_a_loop_count_the_type_byte_does_not_declare_stays_unread() -> None:
    body = facet_record(0x42, 7, 18, (3,) * 6, u16be_refs(tuple(range(0x0100, 0x0112))))
    assert facets.parse_facet_record(body, 0, len(body), len(body)) is None


@pytest.mark.parametrize("clean_store", [False, True], ids=["default", "clean"])
def test_monotonic_scan_handles_accepted_gaps_and_body_end(clean_store: bool) -> None:
    """Multi-header scan with interleaved accepted records, unparseable gap
    candidates, and a trailing record ending either at or before ``body_hi``."""
    r1 = exported_exact_w2()
    bad_candidate = bytes((0x01, 0x44, 0x01, 0xFF)) + u32le(facets.MAX_REFS + 1)
    r2 = exported_cluster_final_w2()
    r3 = exported_exact_w2()

    o1 = 0
    o2 = len(r1) + len(bad_candidate)
    o3 = o2 + len(r2) + len(GAP) + len(bad_candidate)

    body_at_end = r1 + bad_candidate + r2 + GAP + bad_candidate + r3
    scan_at_end = scan_facets(body_at_end, 0, len(body_at_end), clean_store=clean_store)
    assert scan_at_end.candidates == 5
    assert scan_at_end.unresolved_candidates == 2
    assert len(scan_at_end.records) == 3
    assert [r.offset for r in scan_at_end.records] == [o1, o2, o3]
    assert scan_at_end.records[0].end == o1 + len(r1)
    assert scan_at_end.records[1].width == (2 if clean_store else 1)
    assert scan_at_end.records[2].end == len(body_at_end)

    body_before_end = body_at_end + GAP
    scan_before_end = scan_facets(
        body_before_end, 0, len(body_before_end), clean_store=clean_store
    )
    assert scan_before_end.candidates == 5
    assert scan_before_end.unresolved_candidates == 2
    assert len(scan_before_end.records) == 3
    assert [r.offset for r in scan_before_end.records] == [o1, o2, o3]
    assert scan_before_end.records[2].end < len(body_before_end)


def test_scan_facets_scales_linearly_with_header_count() -> None:
    """Guard against O(H^2) header-advance rescanning regressions."""
    unit = exported_exact_w2()
    small = unit * 1000
    large = unit * 4000

    (t_small, t_large), (small_scan, large_scan) = best_seconds(
        lambda: scan_facets(small, 0, len(small), clean_store=False),
        lambda: scan_facets(large, 0, len(large), clean_store=False),
    )
    assert len(small_scan.records) == 1000
    assert len(large_scan.records) == 4000
    ratio = t_large / max(t_small, 1e-9)
    assert ratio < 9.0, (
        f"expected near-linear scaling for 4x header count (1000 -> 4000), "
        f"got {ratio:.2f}x ({t_small:.4f}s -> {t_large:.4f}s)"
    )


def _zero_ref_record(mk: int = 0x42) -> bytes:
    """One 4-byte-form record with ``n == 0`` (satisfied only by ``k == 0``)."""
    return bytes((0x01, mk, 0x00, 0xFF)) + u32le(0)


def test_clean_store_edge_cases_n_zero_ty_gt4_escaped_and_ties() -> None:
    """Verify exact/gap selection across n==0, ty>4, escaped counts, exact ties,
    and smallest-k tie-breaking under both clean_store=False and True."""
    # 1. n == 0 exact tile votes width 1; n == 0 gap edge inherits prefer=2
    #    on a unanimous w2 clean store and stays width 1 otherwise.
    w2_then_zero_gap = exported_exact_w2() + _zero_ref_record() + GAP
    scan_clean = scan_facets(w2_then_zero_gap, 0, len(w2_then_zero_gap), clean_store=True)
    scan_default = scan_facets(w2_then_zero_gap, 0, len(w2_then_zero_gap), clean_store=False)
    assert [r.width for r in scan_clean.records] == [2, 2]
    assert scan_clean.records[1].n == 0
    assert scan_clean.records[1].counts == ()
    assert scan_clean.records[1].refs == ()
    assert [r.width for r in scan_default.records] == [2, 1]

    zero_exact_then_w2_gap = _zero_ref_record() + exported_cluster_final_w2() + GAP
    scan_zero_exact = scan_facets(
        zero_exact_then_w2_gap, 0, len(zero_exact_then_w2_gap), clean_store=True
    )
    assert [r.width for r in scan_zero_exact.records] == [1, 1]

    # 2. ty > 4 (6 loops) in a unanimous w2 clean store with a trailing gap.
    ty6_refs = tuple(range(0x0100, 0x0112))
    ty6_rec = facet_record(0x42, 6, 18, (3,) * 6, u16be_refs(ty6_refs))
    body_ty6 = ty6_rec + exported_cluster_final_w2() + GAP
    scan_ty6_clean = scan_facets(body_ty6, 0, len(body_ty6), clean_store=True)
    scan_ty6_default = scan_facets(body_ty6, 0, len(body_ty6), clean_store=False)
    assert [r.width for r in scan_ty6_clean.records] == [2, 2]
    assert scan_ty6_clean.records[0].counts == (3,) * 6
    assert scan_ty6_clean.records[0].refs == ty6_refs
    assert [r.width for r in scan_ty6_default.records] == [2, 1]

    # 3. Escaped-count store (0xff + u32le) voting width 2 for a gap record.
    esc_refs = tuple(range(0x0100, 0x0100 + 300))
    esc_rec = escaped_count_record(300, u16be_refs(esc_refs))
    body_esc = esc_rec + exported_cluster_final_w2() + GAP
    scan_esc_clean = scan_facets(body_esc, 0, len(body_esc), clean_store=True)
    scan_esc_default = scan_facets(body_esc, 0, len(body_esc), clean_store=False)
    assert [r.width for r in scan_esc_clean.records] == [2, 2]
    assert scan_esc_clean.records[0].counts == (300,)
    assert scan_esc_clean.records[0].refs == esc_refs
    assert [r.width for r in scan_esc_default.records] == [2, 1]

    # 4. Exact tie between width 1 (k=3) and width 2 (k=1): narrower width wins
    #    even when prefer_width == 2.
    tie_rec = bytes((0x01, 0x42, 0x01, 0xFF)) + u32le(2) + bytes((2, 0, 0, 7, 9))
    rec_tie = facets.parse_facet_record(tie_rec, 0, len(tie_rec), len(tie_rec), prefer_width=2)
    assert rec_tie is not None
    assert rec_tie.width == 1
    assert rec_tie.counts == (2, 0, 0)
    assert rec_tie.refs == (7, 9)

    # 5. Smallest-k tie-breaking within a width on a gap edge: k=1 ([3]) beats
    #    k=2 ([3, 0]) even though both sum to n=3 and end before nxt.
    gap_tie = (
        bytes((0x01, 0x42, 0x01, 0xFF))
        + u32le(3)
        + bytes((3, 0, 7, 9, 11, 13))
        + GAP
    )
    rec_gap_tie = facets.parse_facet_record(gap_tie, 0, len(gap_tie), len(gap_tie), prefer_width=1)
    assert rec_gap_tie is not None
    assert rec_gap_tie.width == 1
    assert rec_gap_tie.counts == (3,)
    assert rec_gap_tie.refs == (0, 7, 9)


def test_clean_store_scan_single_pass_and_single_read_counts_per_k(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression guard: clean-store scan_facets must select each candidate
    header at most once and call read_counts at most once per (base, k)."""
    ty6_refs = tuple(range(0x0100, 0x0112))
    ty6_rec = facet_record(0x42, 6, 18, (3,) * 6, u16be_refs(ty6_refs))
    esc_rec = escaped_count_record(300, u16be_refs(tuple(range(0x0100, 0x0100 + 300))))
    bad_candidate = bytes((0x01, 0x44, 0x01, 0xFF)) + u32le(facets.MAX_REFS + 1)
    body = (
        exported_exact_w2()
        + ty6_rec
        + esc_rec
        + bad_candidate
        + exported_cluster_final_w2()
        + GAP
        + _zero_ref_record()
        + GAP
    )

    orig_select = facets._select_facet_record
    orig_parse = facets.parse_facet_record
    orig_read_counts = facets.read_counts

    selected_offsets: list[int] = []
    parse_calls = 0
    read_counts_keys: list[tuple[int, int]] = []

    def spy_select(data, o: int, body_hi: int, nxt: int):
        selected_offsets.append(o)
        return orig_select(data, o, body_hi, nxt)

    def spy_parse(*args, **kwargs):
        nonlocal parse_calls
        parse_calls += 1
        return orig_parse(*args, **kwargs)

    def spy_read_counts(data, base: int, k: int, limit: int):
        read_counts_keys.append((base, k))
        return orig_read_counts(data, base, k, limit)

    monkeypatch.setattr(facets, "_select_facet_record", spy_select)
    monkeypatch.setattr(facets, "parse_facet_record", spy_parse)
    monkeypatch.setattr(facets, "read_counts", spy_read_counts)

    scan = scan_facets(body, 0, len(body), clean_store=True)
    assert scan.candidates == 6
    assert scan.unresolved_candidates == 1
    assert len(scan.records) == 5
    assert [r.width for r in scan.records] == [2, 2, 2, 2, 2]
    assert parse_calls == 0
    assert len(selected_offsets) == scan.candidates
    assert len(set(selected_offsets)) == scan.candidates
    assert len(read_counts_keys) == len(set(read_counts_keys)), (
        "read_counts was invoked more than once for the same (base, k)"
    )

