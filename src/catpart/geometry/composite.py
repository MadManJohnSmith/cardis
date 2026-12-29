"""The composite index space decoded under the recovered identity law (G6, #34).

Integrates the stage-3b/3d decode of the scene-graph list nodes' point
regions into the exporter (docs/evidence/2026-11-10-node-streams.md;
stage-3b table law dated 2026-11-11, byte-measured on the corpus):

- Layout (P1t, corrected 2026-11-11 stage 3b): the list node's payload
  = header + token ``ff ff 02 00 01`` + the declared counts
  (element_count, edge_ref_bound, P1g) + a zero block + **the 2-bit
  per-element table of exactly ``ceil(element_count / 4)`` bytes** + a
  **P1g count of the region's f32 words** (1 B, ``ff`` escapes to
  u32le) + **the point region** (count x f32) + a trailing region
  (semantics open, U2).  The stage-2c ``+1 byte`` table span was the
  count byte miscounted into the table.
- Table semantics (U1, solved 2026-11-11 stage 3b): 2 bits per
  element, LSB-first within each byte, one slot per element in region
  order; the value is the element's write shape in f32 words:
  **0 = ``[x][y][z]``** (3 words, an x-write/run start), **1 = skip**
  (0 words — the curve entries: no coordinates in the region, U4),
  **2 = ``[z]``** (1 word), **3 = ``[y][z]``** (2 words).  The initial
  LCP state is the origin (P1i subsumed: the first write's shape comes
  from the table like every other element's).  The walk is
  deterministic — no DP, no probe — and consumes exactly the declared
  write count on every store the law decodes.
- Segments (U3, resolved for the single-table family): there are no
  per-segment tables and no segment headers — ONE table + ONE write
  count cover the whole region; value-0 slots delimit the x-groups,
  and corner groups sit out of x order at their element slots.  One
  table covers both forms (small and big differ only in size).
- Element space (M2b, refined 2026-11-11 stage 3b): facet and edge
  references are **0-based element indices in region order — the
  identity**.  The element space IS the region's element sequence
  (written points + skip slots); there is no sigma search.

  REVISED 2026-11-11 (stage 3d, #34): the stage-2c sigma solver
  (:func:`solve_shift_profile`, the monotone shift-profile CSP) and its
  ambiguity path are REMOVED.  The stage-3b corpus decode established
  the identity reading directly (elem_decl == max_ref + 1 on the
  ref-carrying decoded family; every normal-carrying loop's refs
  resolve to points sharing the loop's plane), so the shift profiles
  were artifacts of matching refs onto WRITTEN-point indices — the
  shift equalled the skip slots before each point and was
  automatically monotone.  Curve entries ARE referenced by loops (the
  stage-2c "never referenced" inference is corrected in the claims
  ledger); a loop referencing a skip slot cannot triangulate exactly
  (U4: the entry's coordinates live in the curve records, open), so
  the exporter skips exactly those loops and names the gap — the rest
  of the store exports.

  Stage-10 E0-b dup-pin law (2026-11-12, #34; the landed analysis's
  RESTRICTED recommendation — docs/evidence/
  2026-11-12-curve-entry-analysis.md section 5, claims row
  ``U4-stage5-recommendation``, + the stage-9-baseline recompute
  addendum): a dropped loop whose skip slots can be welded to the
  written vertex of their immediately preceding written element (the
  U4-D dup law, ported from the stage-4a decoder's ``dup_prev``, not
  re-derived: no new vertices) may export under the dup pin.

  PER-LOOP 2026-11-18 (the surface-loss fix, #34; see
  docs/evidence/2026-11-18-composite-loop-weld.md): the decision is
  made for EACH dropped loop, independently — a loop is welded exactly
  when (1) every referenced skip slot is pinnable, (2) the loop is
  battery-supported: its record carries no normal, or the dup-pinned
  coordinates are coplanar against that normal at
  :data:`PLANE_TOL` (2e-3), and (3) it is mesh-safe: the incremental
  guard keeps the assembled mesh manifold (no undirected edge past two
  uses, no degenerate emission; :func:`_e0b_dup_pin`).  The old E0
  whole-store precondition (the
  store's primary triangulation had to be EMPTY) is GONE: on
  labios/main the non-empty 4,261-triangle primary mesh hid 10
  droppable loops worth 3,097 mm² (the three envelope panels at
  x=-22.7 and y=±12.4 plus six smaller loops; measured deviations
  <= 1.4e-6).  The battery is NOT weakened: the three width-misparsed
  loops it refuses there measure 2e-2..8.  The mesh guard is what
  keeps a weld from tipping a passing store's L2 row: without it the
  first full-corpus A/B found 26 manifold -> non-manifold regressions
  (welded loops whose boundary edges already had two uses in the
  surviving primary mesh); with it the same A/B has zero.  A refused
  or unpinnable loop stays dropped under the
  conservative non-export rule with its warning — it never vetoes
  another loop's weld.  The U4-M mid law stays DEMOTED to unsupported
  and is NOT implemented; the battery discriminates dup from next/mid
  wherever a loop references a slot (twin probe), and a ``mid`` slot is
  by construction referenced by no facet loop, so it enters no
  triangle either way.
- Primary-emit seam (2026-11-18, #34; docs/evidence/
  2026-11-18-primary-emit-seam.md): the short records' primary loop
  emission is guarded by the same incremental :func:`_mesh_safe` lever.
  A refused candidate is dropped only when it is a sliver — its area
  <= :data:`PRIMARY_LOOP_AREA_REL` (1%) of the store-level mesh area
  (:func:`decode_composite_store` measures it in a registry pass with
  the seam off) — and the store's mesh becomes manifold
  (``primary-loop-manifold-skip``); a larger over-use is real surface
  and is kept exactly as before (``primary-loop-manifold-kept``); a
  store that stays not-manifold after the slivers are out declines the
  seam fail-closed and keeps its pre-seam emission
  (``primary-loop-manifold-declined``).  The 24 not-manifold corpus
  parts split 15 flips / 9 kept with no surface above 0.76% dropped.
- Loop plane law: coplanarity against the record's stored 12-B normal
  (the corner quads are slanted planes; the axis-constant reading was
  too strict).  It is the weld's validation battery (above) and the
  width rank's tiebreak; not a blanket export gate: multi-plane
  fillet/bevel strips are legitimate geometry where whole-loop
  coplanarity does not apply (stage-3b loop battery: coplanar +
  skip-ref + multi-plane = 98.3% of testable loops).
- Record width (stage-3b rule, extended 2026-11-11 stage 4b,
  integrated 2026-11-12 stage 5; gap-edge battery 2026-11-18): per-record
  u8/u16be/u24be chosen by
  end-alignment onto the next header, ranked exact tiling first, then
  **no-repeated-refs-within-a-loop** (a u8 misread of a u16be record
  repeats refs inside the loop), then no out-of-range refs, then the
  **loop plane law** (a candidate whose normal-carrying loops are
  non-coplanar against the record's stored normal loses to one that is
  coplanar — the narrow-width tiebreak over interleaved non-STRIP_RE
  families, where u8 and u16be tie on tiling/repeats/oob and the
  committed rule picked the narrower misread), then the narrower
  width.  From 2026-11-18 the plane-law tiebreak also tests skip-bearing
  loops on their dup-pinned coordinates (the same battery): a gap-edge
  width whose loops land on skip slots and are nonplanar there loses to
  the fully-written width (labios/main's 3 misparsed records, 13.4 mm²
  recovered), while a legitimate curve loop stays coplanar (<= 1.4e-6)
  and is not penalized.  u24be enters for element counts above 65,535 (a 2-byte ref
  cannot index them; 13bb5c0c: element_count 236,385, records tile
  exactly at u24be, byte-verified — docs/evidence/
  2026-11-11-per-rep-and-width-laws.md R10/R11).  The plane law is a
  tiebreak inside the width rank, not an export gate (the multi-plane
  fillet/bevel strips stay legitimate geometry, stage-3d decision).

- Raw-array law (stage 4a-residue, integrated 2026-11-12 stage 6, #34):
  a walk-mismatch composite payload continues past the header as RAW
  f32 triples — ``[token][count1][count2][tail][elem_decl x [x][y][z]
  stride 12, x ascending][FF][count3 u32le][trail]``
  (docs/evidence/2026-11-10-node-streams.md section "Stage 4a-residue";
  rates in residue-raw-scan.csv).  The start is pinned by the
  **trail-escape condition** ``payload[start + 12*elem_decl] == 0xFF``
  over the committed scan's 4-aligned candidate range 32..64 — the
  law applies only when exactly one candidate satisfies it.  Strong
  fit = nice >= 0.98 AND x-ascending >= 0.98 over the full elem_decl
  span (the committed scan criteria, ported verbatim including the
  scan's coordinate predicate) AND the pool re-listed verbatim in the
  triples (absorption, exact f32 — the scan's ``pool_absorbed_raw``).
  It triggers ONLY where the table walk fails with the census family
  signature (the layout raises, or the probe-semantics walk — all
  slots, bounded only by the payload, no coordinate aborts — does not
  end at the declared region end): a store the table walk handles is
  never routed here, and a walk-exact store with junk coordinates is
  not the family (its own failure is re-raised).  Everything else
  stays fail-closed with the gap named on top of the triggering walk
  failure.  Named opens stay open: the tail field's semantics, count3's
  semantics (recorded, unvalidated), the weak-fit and no-fit stores.

Mixed-write composition (stage 8 integrated 2026-11-12 stage 9, #34;
docs/evidence/2026-11-12-mixedwrite-reps.md + the amended declaration in
2026-11-12-stage9-integration.md): on the walk-mismatch residue the
stage-8 census located three LOCATOR/PREDICATE artifacts — the write
laws were never wrong on these payloads.  Integrated on the walk-
mismatch path ONLY (after the stage-6 raw-array reading declines), so
every store the table walk handles keeps its exact code path (the
trigger-ordering discipline; walk-OK rows byte-identical):

- (a) the list-node window: the per-rep scan runs over the FULL body
  (``_scan_token_nodes`` — NODE_MAGIC to NODE_MAGIC, the exporter's own
  convention).  The single-rep locator keeps the stage-3d window (it
  ends at the first STRIP_RE match, which false-matches INSIDE point
  regions on 8/93 stores); a full-window single-rep locator would
  re-select the payload on 823/857 non-trigger composite stores (829 walk-exact + 28 raw-family), so the full-body
  scan is the walk-mismatch path's locator (the artifact's only
  manifestation — a store whose window truncates its node fails the
  primary walk and lands here).
- (b) the zero-block extent: ``layout()`` skips ALL consecutive zero
  groups after the counts; when the region opens with >= 16 full-write
  slots the 2-bit table's own leading bytes form whole zero groups and
  the skip overshoots INTO the table (misaligned P1g count; 38/133
  decoded table reps, 36 stores).  The walk-mismatch path's table law
  takes the zero-block EXTENT as a candidate (1..k groups): exactly one
  extent must yield the walk-exact decode, ambiguity stays fail-closed
  (measured: all 133 corpus table reps resolve at a unique extent).
- (c) the flat law (the stage-7 container PART-1 reading) joins the
  raw law as the third per-node fallback: c1 full triples straight
  after the 4-B tail field (start pinned by counts_end, NO escape
  required), all-nice under :func:`_nice` (the raw scan's 1e-6 floor
  rejects real near-zero coordinates — d51eb38c: floor-fit 0.632,
  exporter-predicate all-nice), x-ascending or the pool fully
  re-listed; the sub-sections follow byte-adjacent.
- (d) on a walk-mismatch the per-rep composition runs over ALL token
  nodes before fail-closing: pool group k is absorbed by the k-th
  law-decoded rep's region (exact f32, then the stage-4b noise
  tolerance, capped at 10,000-vertex pools — measured 0 noise on the
  81), the M2b refs gate applies per rep, and the store exports only
  when EVERY pool vertex is region-absorbed.  A bounded forced-surplus
  waiver (N-231 #814; dyn-168 design, dyn-855 evidence) accepts one
  rep's missing set only when it is exactly the pigeonhole surplus
  ``distinct - element_decl`` with every declared element slot written
  (``len(pts) == elem``); the waived surplus vertices stay unexported
  and are named by ``pool_vertices_unabsorbed_surplus``.  Any other
  missing vertex — vertices re-listed only by the ``05 08 01``
  sub-node records, whose element indices are unpinned — keeps the
  store fail-closed for export until the sub-node element-index law
  pins them.

Amended declaration basis (stage9-absorption-probe.csv, committed
before the A/B): the census's pairing loop breaks at the FIRST full
match and its sub-node record set includes the pool wrappers' own
``05 08 01`` vertex records, so on multi-rep stores pools 1+ were
matched at rep 0 before their diagonal rep's region was tested — the
census's "22 subnode-assisted" class is that early-break artifact.
Re-measured without the break: 81 of the 82 reps-full stores are fully
region-absorbed DIAGONALLY (60 single-rep strict + 21 multi-rep; all
dev, exact f32), bad44bdf (1 uncovered vertex) and the 11 UV-family
stores stay fail-closed.  D1 is therefore +81 exports (amended from
the note's +60); the amendment is committed before the corpus run.
Amended 2026-12-18 (N-231 #814, dyn-183 census): bad44bdf's uncovered
vertex is exactly the pigeonhole-forced surplus (distinct 64,539 >
elem 64,538), the census found that pattern in 1 of the 101 L2-fail
frame stores (bad44bdf itself; 0 other forced or partial stores), and
the bounded waiver above now accepts only that forced surplus while
any non-forced missing vertex keeps the fail-closed raise.

Fail-closed ladder (refined 2026-11-11 stage 3d, not abandoned): a
store exports only when its table walk is exact (layout fits, the walk
consumes exactly the declared write count, every coordinate finite and
plausible), the pool is re-listed verbatim in the decoded points
(absorbed), and the exported-family references resolve in-bounds.
Stores outside the law keep the ``undecoded-variant`` classification
with the specific gap named: a layout that does not fit, a walk-exact
failure (the U3-variant second layout family, ~14% of big-form
stores), non-finite coordinates, an unabsorbed pool, references
beyond the element space, or a store without a token-bearing list
node.  There is no guessing.
"""

from __future__ import annotations

import bisect
import dataclasses
import heapq
import itertools
import math
import operator
import os
import re
import struct

from catpart.geometry.errors import ExportError
from catpart.geometry.facets import (
    EXTENDED_ESCAPED_B4_RE,
    EXTENDED_ESCAPED_TY_RE,
    MULTI_PRIM_HEADER_LEN,
    MAX_REFS,
    NORMAL_MARKERS_ALL,
    STRIP_RE,
    facet_headers,
    header_len,
    read_count,
    read_counts,
)
from catpart.geometry import mesh
from catpart.geometry.mesh import EdgeGuard, edge_key, edge_uses, loop_area, mesh_area
from catpart.geometry.vote import (
    WidthCandidate,
    dup_pin_map as _dup_pin_map,
    groups_repeat,
    loop_plane_penalty,
    loop_plane_status as _loop_plane_status,
    read_refs,
    refs_oob,
    vote_ref_width,
)

NODE_MAGIC = b"\x04\x04\xfd\xff"
LIST_TOKEN = b"\xff\xff\x02\x00\x01"

MAX_ELEMENT_COUNT = 10_000_000
MAX_TABLE_BYTES = 1 << 20
#: The #34-era strip vote's count-table length cap: the base the #65
#: extension gates on (see :data:`MAX_LOOP_COUNTS`).
BASE_LOOP_COUNTS = 16
#: The strip vote's count-table length cap. 16 through the #34 era (the
#: corpus's clean stores carry k <= 16); 64 from #65 (2026-11-20): the
#: Trappe_Parachute gap records carry k == ty 24..39 — the cap was their
#: only blocker (565 unresolved 0x42 candidates on 77 parts parse at
#: (w2, k = ty), 379 of them exact-tiling + in-bounds; probe
#: scripts/triage/probe_top10_mesh_gap_dump.py --census-42). The
#: extension is zero-gated: a u16be count table misreads as u8 pairs
#: with a zero at every other entry (the CAAGsiStartVolume regression
#: measured 16/32 zeros and a not-manifold mesh), while every corpus
#: record the extension admits carries a zero-free table — a strip
#: writer never emits an empty loop.
MAX_LOOP_COUNTS = 64

_F32 = struct.Struct("<f")

#: The four LSB-first 2-bit slots of every table byte, precomputed: the
#: table walk is one of the decoder's hottest loops and the shift/mask
#: quadruple is the same for all 256 byte values.
_SLOT_QUADS = tuple(
    (b & 3, (b >> 2) & 3, (b >> 4) & 3, (b >> 6) & 3) for b in range(256)
)

# Table value -> f32 words written (0 = skip: the element carries no
# coordinates in the region — the curve entries, U4).
SHAPES = {0: 3, 1: 0, 2: 1, 3: 2}


def _f32(data, pos: int) -> float:
    return _F32.unpack_from(data, pos)[0]


def _nice(v: float) -> bool:
    """Finite coordinate check (the stage-3b walk's predicate).

    The table-driven walk needs no pruning predicate (the table fixes
    the parse), so the stage-2c probe's 1e-6 floor is dropped (dated
    2026-11-11): real tessellation coordinates reach ~1e-15 around
    zero, and junk detection falls to the walk-exact / pool / in-bounds
    checks."""
    return v == v and abs(v) < 1e9


def find_list_node(data, lo: int, hi: int):
    """The largest token-bearing scene-graph node in [lo, hi).

    Returns ``(payload, element_count, edge_ref_bound)`` or ``None``.
    Every composite store's node territory carries the token (N1,
    939/939); the LIST node is the one whose payload carries the point
    region — the largest payload (the stage-2b census; the stage-3b
    residue notes that on the U3-variant family this payload is a
    multi-part container — those stores fail the walk below, named).
    """
    best = None
    pos = lo
    while True:
        pos = data.find(NODE_MAGIC, pos, hi)
        if pos < 0:
            break
        end = data.find(NODE_MAGIC, pos + 4, hi)
        if end < 0:
            end = hi
        payload = bytes(data[pos + 4 : end])
        tok = payload.find(LIST_TOKEN)
        if 0 <= tok <= 64:
            try:
                c1, p = read_count(payload, tok + 5)
                c2, p = read_count(payload, p)
            except IndexError:
                p = len(payload) + 1
            # A node that ends inside its two counts is not a list node.
            if p <= len(payload) and 0 < c1 <= MAX_ELEMENT_COUNT:
                if best is None or len(payload) > len(best[0]):
                    best = (payload, c1, c2)
        pos += 1
    return best


def declares_more_elements(data, span, pool_size: int) -> bool:
    """True when the list node declares more elements than the pool holds."""
    node = find_list_node(data, span.body_lo, span.body_hi)
    return node is not None and node[1] > pool_size


def layout(payload: bytes, element_count: int):
    """Region layout after the zero block (P1t corrected, stage 3b).

    The 2-bit table spans exactly ``ceil(element_count / 4)`` bytes
    after the zero block, then the P1g write count, then the region.

    Returns ``(table_start, table_len, count_pos, region_start,
    write_count)``; raises :class:`ExportError` (``undecoded-variant``)
    when the layout does not fit the payload.
    """
    tok = payload.find(LIST_TOKEN)
    if tok < 0:
        raise ExportError("undecoded-variant", "list node payload without the list token")
    p = tok + 5
    _, p = read_count(payload, p)
    _, p = read_count(payload, p)
    while p + 4 <= len(payload) and payload[p : p + 4] == b"\x00\x00\x00\x00":
        p += 4
    table_len = (element_count + 3) // 4
    if table_len > MAX_TABLE_BYTES:
        raise ExportError(
            "undecoded-variant",
            f"declared element count {element_count} implies a "
            f"{table_len} B table, above the {MAX_TABLE_BYTES} B sanity cap",
        )
    count_pos = p + table_len
    if count_pos >= len(payload):
        raise ExportError(
            "undecoded-variant",
            f"the {table_len} B 2-bit table runs past the payload "
            f"(count position {count_pos} >= payload length {len(payload)}); "
            "the store's layout does not fit the P1t law",
        )
    write_count, region_start = read_count(payload, count_pos)
    region_end = region_start + 4 * write_count
    if region_end > len(payload):
        raise ExportError(
            "undecoded-variant",
            f"declared write count {write_count} overruns the payload "
            f"(region end {region_end} > {len(payload)})",
        )
    return p, table_len, count_pos, region_start, write_count


def table_slots(payload: bytes, table_start: int, table_len: int, element_count: int):
    """The 2-bit table: LSB-first slots, one per element."""
    slots = []
    extend = slots.extend
    quads = _SLOT_QUADS
    for i in range(table_start, table_start + table_len):
        extend(quads[payload[i]])
    return slots[:element_count]


def decode_region(payload: bytes, element_count: int):
    """Deterministic table-driven decode of the point region (U1, stage 3b).

    Returns ``(elements, info)`` where ``elements[i] = (slot_value,
    point_or_None)`` in region order (the point is ``None`` for skip
    slots — the curve entries) and ``info`` carries the layout.  The
    walk is bounded by the declared region: a slot needing words past
    ``region_start + 4 * write_count``, a walk ending short of it, or a
    non-finite/implausible coordinate each raise :class:`ExportError`
    (``undecoded-variant``) with the specific gap — the walk-exact
    failures are the U3-variant second layout family's signature.
    """
    table_start, table_len, count_pos, region_start, write_count = layout(
        payload, element_count
    )
    if write_count > 3 * element_count:
        raise ExportError(
            "undecoded-variant",
            f"declared write count {write_count} exceeds the table's word "
            f"budget (3 x {element_count} elements): the region does not "
            "decode under the table law",
        )
    slots = table_slots(payload, table_start, table_len, element_count)
    region_end = region_start + 4 * write_count
    pos = region_start
    x = y = z = 0.0  # the initial LCP state is the origin (P1i subsumed)
    elements = []
    append = elements.append
    unpack = _F32.unpack_from
    shapes = SHAPES
    for i, v in enumerate(slots):
        shape = shapes[v]
        if shape == 0:
            append((v, None))
            continue
        if pos + 4 * shape > region_end:
            raise ExportError(
                "undecoded-variant",
                f"table walk exceeds the declared region at element {i} "
                f"(shape {v} needs {shape} f32 words, {region_end - pos} left "
                f"of the declared {write_count}): walk-exact failure — the "
                "store's layout family does not decode under the stage-3b "
                "table law (U3-variant residue)",
            )
        if shape == 3:
            x = unpack(payload, pos)[0]
            y = unpack(payload, pos + 4)[0]
            z = unpack(payload, pos + 8)[0]
            if not (
                x == x and abs(x) < 1e9
                and y == y and abs(y) < 1e9
                and z == z and abs(z) < 1e9
            ):
                raise ExportError(
                    "undecoded-variant",
                    f"non-finite or implausible coordinate at element {i} "
                    f"(write shape {v}): {(x, y, z)!r}",
                )
        elif shape == 2:
            y = unpack(payload, pos)[0]
            z = unpack(payload, pos + 4)[0]
            if not (
                y == y and abs(y) < 1e9
                and z == z and abs(z) < 1e9
            ):
                raise ExportError(
                    "undecoded-variant",
                    f"non-finite or implausible coordinate at element {i} "
                    f"(write shape {v}): {(y, z)!r}",
                )
        else:
            z = unpack(payload, pos)[0]
            if not (z == z and abs(z) < 1e9):
                raise ExportError(
                    "undecoded-variant",
                    f"non-finite or implausible coordinate at element {i} "
                    f"(write shape {v}): {(z,)!r}",
                )
        pos += 4 * shape
        append((v, (x, y, z)))
    if pos != region_end:
        raise ExportError(
            "undecoded-variant",
            f"table walk consumed {pos - region_start} of the declared "
            f"{4 * write_count} region words (write count {write_count}): "
            "walk-exact failure — the store's layout family does not decode "
            "under the stage-3b table law (U3-variant residue)",
        )
    info = {
        "table_bytes": table_len,
        "write_count": write_count,
        "region_bytes": 4 * write_count,
        "walk_end": pos,
    }
    return elements, info


def decode_node_points(payload: bytes, element_count: int):
    """Decode the list node's point region (both forms, identity law).

    Returns ``(points, skip_count, info)``: ``points`` is the written
    point list in region order (the skip slots — the curve entries —
    carry no coordinates, U4), ``skip_count`` the number of skip slots,
    ``info`` the layout block from :func:`decode_region`.  Raises
    :class:`ExportError` (``undecoded-variant``) when the layout does
    not fit or the walk is not exact.
    """
    elements, info = decode_region(payload, element_count)
    points = [pt for _v, pt in elements if pt is not None]
    return points, len(elements) - len(points), info


def parse_049_record(data, o: int, nxt: int, n: int, normal, element_count):
    """The 0x49 triangle-list record under its PINNED law (2026-11-18).

    ``01 49 ty ff`` + ``u32le n`` + the 12-B f32le normal, then **no
    count table**: the ``n`` references are u16be element indices, three
    consecutive refs per triangle (``n == 3 * ty`` — the
    ``BR2-18b`` predicate), one 3-ref strip loop per triangle.  The
    record ends at or before the next header.

    Corpus measurement behind the law (docs/evidence/
    2026-11-18-composite-0x49.md, claims 0X49-01..07; the census runs on
    the exact parse seam over every composite store the exporter
    reaches): of 270,762 short-form 0x49 candidate headers, 270,743
    satisfy ``n == 3 * ty``, 269,905 tile EXACTLY to the next header
    (the family's record is 26 B at ``ty=1``), 270,270 keep every
    reference inside the decoded element space, and **270,270 / 270,270
    of those loops are coplanar against the stored normal at
    ``PLANE_TOL``** (the dup-pinned battery used by the weld).  The
    generic count law reaches only 2,233 of them and never reproduces
    this shape (its count bytes eat the first reference byte), which is
    why the family has its own reader instead of a new (width, k) vote:
    the count table is absent, not variant.

    Returns ``(offset, marker, normal, counts, refs, 2)`` — the counts
    are ``ty`` loops of three references (the family's triangle split) —
    or ``None`` when the record does not fit the law (a false-positive
    ``01 49`` byte pattern, or a store outside the element space).
    """
    ty = data[o + 2]
    if n != 3 * ty:
        return None
    end = o + 20 + 2 * n
    if end > nxt:
        return None
    refs = tuple(
        int.from_bytes(data[o + 20 + 2 * j : o + 22 + 2 * j], "big")
        for j in range(n)
    )
    if element_count is not None and any(r >= element_count for r in refs):
        return None
    return (o, 0x49, normal, (3,) * ty, refs, 2)


def parse_041_record(data, o: int, nxt: int, n: int, element_count, bounds, hi: int):
    """The 0x41 triangle-list record under the unified 4-bit bitmask (bit0=ty,
    no normal, no count table — the normal-less twin of :func:`parse_049_record`).

    ``01 41 ty ff`` + ``u32le n`` (``n == 3 * ty``), followed directly by ``n``
    element refs (3 consecutive refs per triangle, no count table). Uses the
    same width vote (u8/u16be/u24be when elem > 65535) and exact-tiling onto
    merged ``bounds``. Returns ``(offset, 0x41, None, (3,) * ty, refs, width, end)``
    or ``None`` when the record does not fit the no-count triangle-list law.
    """
    ty = data[o + 2]
    if ty == 0 or n != 3 * ty:
        return None
    refs_start = o + 8
    widths = (1, 2, 3) if element_count is not None and element_count > 65_535 else (1, 2)

    def _cands():
        for width in widths:
            end = refs_start + width * n
            if end > hi:
                continue
            j = bisect.bisect_left(bounds, end)
            nxt_eff = bounds[j] if j < len(bounds) else hi
            if end > nxt and end != nxt_eff:
                continue
            yield WidthCandidate(
                width=width,
                little=False,
                counts=(3,) * ty,
                counts_end=refs_start,
                end=end,
                exact=(end == nxt_eff),
                tri_count=ty,
            )

    won = vote_ref_width(
        data,
        n,
        _cands(),
        element_count=element_count,
        normal=None,
        elements=None,
    )
    if won is None:
        return None
    refs, counts, width, end = won
    return (o, 0x41, None, counts, refs, width, end)


def parse_strip_records(data, lo: int, hi: int, element_count: int, elements=None):
    """Every strip record with the width disambiguated (stage-3b rule,
    extended 2026-11-11 stage 4b: u24be candidate + the loop plane
    tiebreak; integrated 2026-11-12 stage 5, #34).

    The 0x49 triangle-list family has its own pinned reader
    (:func:`parse_049_record`, 2026-11-18): it carries no count table,
    so the generic (width, k) vote is not applied to it.

    Candidate parses: width u8/u16be (plus u24be ONLY when
    ``element_count > 65,535`` — a 2-byte ref cannot index such an
    element space, and on smaller spaces a 3-byte candidate can only
    read junk past them: measured on the corpus A/B, 4 exported stores
    flip to OOB junk when u24be is offered below the threshold) x
    count-byte k (0..16 through the #34 era; 0..64 from #65,
    2026-11-20 — the extension zero-gated: a u16be count table misreads
    as u8 pairs with a zero at every other entry, while every corpus
    record the extension admits carries a zero-free table) summing to
    n, ending at or before the next header.  Rank: exact tiling, then
    no out-of-range refs, then no-repeated-refs-within-a-loop, then
    **non-coplanar normal-carrying loops** (only computed when
    ``elements`` — the decoded element space the refs index — is
    passed; a candidate whose loops are non-coplanar against the
    record's stored normal loses to one that is coplanar; from
    2026-11-18 a skip-bearing loop is tested on its dup-pinned
    coordinates with the same battery, so the gap-edge width choice
    prefers the fully-written parse over a misread whose loops land on
    skip slots), then the narrower width.  The winning parse is then
    gated fail-closed on the element space (#66, 2026-11-20): a record
    whose refs leave it stays unresolved, the same post-vote rule the
    extended family applies.

    The relaxed 0x41/0x44 primitive (#66, 2026-11-20): those two
    markers are read in **u16 little-endian** as well as the committed
    u16be/u8 candidates (the byte forensics of the 10 OOB records in
    docs/evidence/2026-11-20-composite-relaxed-primitive.md: 6 are
    u16le — e.g. MB-chair ``0x88b70`` reads ``[69..76,70,66,65,64,
    68,328]`` with 0 OOB — and 2 are u8).  Two fail-closed conditions
    keep the u16le hypothesis from claiming byte patterns that are not
    records (measured over the 1,442-part corpus; 5 relaxed records
    straddle a 6-byte extended header, 3 of them u8 winners):

    * a u16le candidate whose ref block would swallow a subsequent
      6-byte extended-header candidate is a misread (the Audi
      ``0x301e912``/``0x2a3f1b7`` false headers sit inside another
      record's ref stream and end inside a real ``0x47``);
    * a u8 winner whose 2n-wide block straddles a 6-byte header while
      the bytes it leaves before that header are themselves whole,
      in-bounds u16le refs is a half-reading of a u16 stream, not a
      u8 record (the same Audi ``0x301e912``: three leftover refs
      932/1008/903, all inside its 5,561-element space; the 3 genuine
      u8 records that straddle an extended candidate leave OOB
      leftovers).

    Returns ``(records, n_headers)`` where each record is ``(offset,
    marker, normal, counts, refs, width)``.
    """
    hdrs = [m.start() for m in STRIP_RE.finditer(data, lo, hi)]
    # W7-B (2026-11-22): the #65 exact-tiling exception extended to the
    # short form needs the merged boundary list (strip + facet header
    # positions) — Motor.CATPart's u16 record at 51508595 exact-tiles
    # onto a 0x47 facet header, and _NPart#194321's u24 record onto a
    # short header; the strip-only list misses both.
    # The boundary list admits only the committed extended witnesses (the
    # 6-byte 0x47/0x4f forms): a 5-byte multi-primitive pattern is common
    # in ref bytes, and two such false candidates tile onto each other
    # (MB-base-tubes-YR: the short walk lost 104 records when the 5-byte
    # patterns entered the exact-tiling bounds).  The 5-byte records are
    # still parsed as records by parse_extended_facet_records.
    bounds = sorted(
        hdrs + [h for h in facet_headers(data, lo, hi) if header_len(data, h) == 6]
    )
    # The #65 overlap guard's own accepts: exception-admitted records
    # may span past the next candidate header, so in-span positions are
    # false positives in the record's refs and must not parse. Offsets
    # grow and no record starts before ``accepted_end``, so it is the
    # furthest end so far and a later record never overlaps an earlier one.
    accepted_end = lo
    widths = (1, 2, 3) if element_count > 65_535 else (1, 2)
    ext_hdrs = (
        facet_headers(data, lo, hi)
        if any(data[h + 1] in RELAXED_SHORT_MARKERS for h in hdrs)
        else []
    )
    out = []
    for i, o in enumerate(hdrs):
        # The #65 overlap guard (W7-B short-form extension): a walk
        # position inside an exception-admitted record's span is a false
        # positive in that record's refs, not a record of its own.
        if o < accepted_end:
            continue
        nxt = hdrs[i + 1] if i + 1 < len(hdrs) else hi
        hlen = header_len(data, o)
        if hlen is None or hlen in (5, 6):
            continue  # the 5-byte and 6-byte multi-primitive forms have their own parser
        mk = data[o + 1]
        if o + hlen + 4 > nxt:
            continue
        n = int.from_bytes(data[o + hlen : o + hlen + 4], "little")
        if not (0 <= n <= 1_000_000):
            continue
        has_normal = mk in NORMAL_MARKERS_ALL
        base = o + hlen + 4 + (12 if has_normal else 0)
        normal = None
        if has_normal:
            if base > hi:
                continue
            normal = struct.unpack("<fff", data[o + hlen + 4 : o + hlen + 16])
        if mk == 0x49:
            # The triangle-list family's own law (no count table; u16be
            # refs; n == 3*ty). The generic (width, k) vote below would
            # eat the first reference byte as a count. The law is the
            # 4-byte header form (``01 49 ty ff``); a 5-byte-form
            # candidate (zero accepted corpus records, BR2-17) stays
            # unresolved rather than falling back to the misparse.
            if hlen == 4:
                rec = parse_049_record(data, o, nxt, n, normal, element_count)
                if rec is not None:
                    out.append(rec)
            continue
        relaxed = mk in RELAXED_SHORT_MARKERS
        i6 = bisect.bisect_right(ext_hdrs, o) if relaxed else len(ext_hdrs)
        h6 = ext_hdrs[i6] if i6 < len(ext_hdrs) else None

        def _half_read(width: int, end: int) -> bool:
            """The #66/W1 anti-half-read battery for one short winner."""
            if (
                relaxed
                and width == 1
                and h6 is not None
                and end < h6 < end + n
                and h6 + 2 <= end + n
                and all(
                    int.from_bytes(data[p : p + 2], "little") < element_count
                    for p in range(end - n, end + n, 2)
                )
            ):
                return True
            if (
                width == 1
                and n >= 8
                and end + n <= hi
                and all(data[end - n + j] == 0 for j in range(0, 2 * n, 2))
                and any(
                    int.from_bytes(
                        data[end - n + j : end - n + j + 2], "big"
                    )
                    >= element_count
                    for j in range(0, 2 * n, 2)
                )
            ):
                return True
            return False

        def _candidates():
            for width in widths:
                endians = ("big", "little") if (relaxed and width == 2) else ("big",)
                for endian in endians:
                    # The count table is read ONCE, incrementally: the
                    # old read_counts(k) rebuilt the k-prefix for every
                    # k, O(k^2) per record (the 13bb LedStrips profile:
                    # the dominant cost of the whole export). Same
                    # grammar and same P1g/MAX_REFS gates.
                    counts: list[int] = []
                    counts_pos = base
                    counts_total = 0
                    for k in range(0, MAX_LOOP_COUNTS + 1):
                        if k:
                            if counts_pos >= nxt:
                                break
                            if data[counts_pos] == 0xFF:
                                if counts_pos + 5 > nxt:
                                    break
                                value = int.from_bytes(
                                    data[counts_pos + 1 : counts_pos + 5], "little"
                                )
                                counts_pos += 5
                            else:
                                value = data[counts_pos]
                                counts_pos += 1
                            if value > MAX_REFS:
                                break
                            counts.append(value)
                            counts_total += value
                            if counts_total > n:
                                # Counts are non-negative: once the running
                                # sum passes n no longer prefix can total it,
                                # so the scan can stop early (same candidate
                                # set as the full k walk).
                                break
                        if counts_total != n:
                            continue
                        if k > BASE_LOOP_COUNTS and 0 in counts:
                            # #65 zero gate on the k extension: a u16be count
                            # table misreads as u8 pairs with a zero at every
                            # other entry (CAAGsiStartVolume: 16/32 zeros, a
                            # not-manifold mesh); every corpus record the
                            # extension admits is zero-free.
                            continue
                        counts_end = counts_pos
                        end = counts_end + width * n
                        # W7-B (2026-11-22): the exact-tiling slot reads
                        # the MERGED boundary list — an end exactly on a
                        # facet header (M4x10's u16 @ 20635818 tiling
                        # onto the next 0x47) is as exact as one tiling
                        # onto the next strip header. Viability keeps
                        # the strip-only ``nxt``; an end past it admits
                        # only through the #65 exception.
                        j = bisect.bisect_left(bounds, end)
                        nxt_eff = bounds[j] if j < len(bounds) else hi
                        past = end > nxt
                        if past:
                            # The #65 exact-tiling exception extended to
                            # the short form: the in-span candidate
                            # headers are the record's own ref bytes
                            # (false positives), so an end past ``nxt``
                            # is viable only when it lands exactly on a
                            # later merged candidate header (Motor.CATPart
                            # u16 @ 51508595 / _NPart#194321 u24 @
                            # 1778227; their u8 misreads emitted the L2
                            # degenerate-triangles counts).
                            if end != nxt_eff or end > hi:
                                continue
                        if (
                            endian == "little"
                            and h6 is not None
                            and counts_end < h6 < end
                        ):
                            # #66 fail-closed on the u16le hypothesis: a
                            # block that would swallow a 6-byte extended
                            # header candidate is a misread. The two Audi
                            # false headers (0x301e912, 0x2a3f1b7) end
                            # inside a real 0x47 this way; every verified
                            # u16le/u8 record clears its next extended
                            # candidate (corpus census: 5 straddling
                            # records, the two false headers among them).
                            continue
                        yield WidthCandidate(
                            width=width,
                            little=(endian == "little"),
                            counts=tuple(counts),
                            counts_end=counts_end,
                            end=end,
                            exact=(end == nxt_eff),
                            relaxed_u16=relaxed,
                            k=k,
                        )

        won = vote_ref_width(
            data,
            n,
            _candidates(),
            element_count=element_count,
            normal=normal,
            elements=elements,
        )
        if won is not None:
            _refs, _counts, _width, _end = won
            if _half_read(_width, _end):
                # The committed winner is a half-read of a wider stream:
                # the record is unresolvable either way. Do NOT let the
                # 0x41 no-count reading resurrect it (the Audi
                # 0x301e912 canary).
                continue
        if mk == 0x41 and hlen == 4 and n == 3 * data[o + 2]:
            # The unified 4-bit no-count reading is the 0x41 primitive:
            # it replaces a viable count-law winner (the small u16 refs
            # can spell a coincidental count table) but never a winner
            # the anti-half-read battery declined above.
            rec41 = parse_041_record(
                data, o, nxt, n, element_count, bounds, hi
            )
            if rec41 is not None:
                _o41, _mk41, _nrm41, cnt41, refs41, w41, end41 = rec41
                won = (refs41, cnt41, w41, end41)
        if won is None:
            continue
        refs, counts, width, end = won
        if _half_read(width, end):
            # The no-count winner carries the same guard (a width-1
            # no-count parse can still be a half-read on its own).
            continue
        out.append((o, mk, normal, counts, refs, width))
        # The #65 overlap guard's input (W7-B short-form extension): an
        # exception-admitted record ends past ``nxt``, so later in-span
        # walk positions must skip.
        accepted_end = end
    if element_count is not None:
        # #1275: a record of the list ends where the next one starts, and no list
        # closes between two of them. If not, one can be of another store, or
        # read at the wrong width, and the list of the file tells. It tells too
        # when a wider reading of a record ends where another one can start.
        spans = _short_record_spans(data, lo, hi, out)
        counted = None
        if any(
            RECORD_START_RE.match(data, end, hi) is None
            or LIST_END_RE.search(data, end, start) is not None
            for (_, end), (start, _) in itertools.pairwise(spans)
        ) or not any(
            pattern.match(data, end, hi)
            for _start, end in spans[-1:]
            for pattern in (RECORD_START_RE, LIST_END_RE)
        ) or any(
            RECORD_START_RE.match(data, end + more * len(record[4]), hi)
            or LIST_END_RE.match(data, end + more * len(record[4]), hi)
            for record, (_, end) in zip(out, spans, strict=True)
            for more in range(1, (3 if element_count > 65_535 else 2) - record[5] + 1)
        ):
            counted = _records_counted(data, lo, hi, spans, element_count)
        if counted is not None:
            listed = {(record.offset, record.end) for record in counted}
            out = [record for record, span in zip(out, spans, strict=True) if span in listed]
    return out, len(hdrs)


#: Short-record markers the composite path exports. 0x49 is the strip
#: family the clean path already exports (``facets.SOUP_MARKERS`` —
#: ``STRIP_MARKERS`` includes it; 2026-11-18 ticket: the composite
#: admission lagged the clean path by this one marker). It is admitted
#: on exactly the 0x42 terms: the record must pass the committed
#: count/tiling law (:func:`parse_strip_records` — the escaped-count
#: reader, the width/plane rank, exact tiling), its references must
#: resolve in the element space (:data:`GATED` already included 0x49),
#: written loops emit under the strip window, and skip-bearing loops go
#: through the SAME structural acceptance as every other loop — the
#: per-loop dup-pin weld's coplanarity battery and incremental edge-use
#: (manifold) guard. No new reading is introduced.
EXPORTED_SHORT_MARKERS = (0x42, 0x49, 0x4A, 0x4C)

#: The T3 relaxed families (#61, 2026-11-20): 0x44 and 0x41 parse under
#: the SAME (width, k) tiling law as the exported families (226/226
#: carrier records: header_len=4, types 1/2, widths 1/2, counts tiling,
#: refs in pool range) but carry no 12-B normal. Their primitive is now
#: pinned (#66, 2026-11-20): u16 little-endian, with u8 as the compact
#: fallback — :func:`parse_strip_records` offers the u16le candidate and
#: prefers u16 over u8 for these two markers. Their loops export in the
#: SECOND pass of :func:`_triangulate`, under the STRICT mesh guard — no
#: seam-area exception — so a base-manifold mesh stays manifold by
#: construction and the base pass stays byte-identical to the pre-T3
#: behavior. The accepted/declined loop counts ride the summary as
#: ``relaxed_loops_accepted`` / ``relaxed_loops_declined``.
RELAXED_SHORT_MARKERS = (0x44, 0x41)

# --- the extended-header facet family (0x47/0x4f, 2026-11-18) --------------
#
# The header form is ``01 <mk> ty b3 b4 ff`` (`ff` at +5, not +3), then
# `u32le n`, a 12-B f32le normal on 0x4f (none on 0x47), the `b3 + b4`
# loop counts (one u8 each), and the refs. The ref block is
# ``3*ty`` independent-triangle refs followed by the loops the counts
# delimit; the first `b3` loops are triangle strips (the 0x42 law) and
# the last `b4` are closed polygons (the 0x4c fan law). The ref WIDTH is
# voted per record (u8/u16be/u24be — #62, 2026-11-20: exact tiling, then
# refs in bounds, then no repeated refs, then the 0x4f plane law, then
# the narrower width; the corpus's big-element stores tile at u24be,
# 97.6% vs u16be's 2.1%). The HEADER bytes ty/b3/b4 may each escape via
# read_count (P1g: u8 or ff + u32le) before the fixed ff — the escaped
# form (#64, 2026-11-20) joins as a second pass with repeats RANKED
# (their exact-tile records carry legitimate strip joins); the 6-byte
# pass keeps the #62 misread disqualification. The law is
# byte-measured on the Gabarit store's 9 records
# (docs/evidence/2026-11-18-extended-header-family.md): `b3 + b4` equals
# the counts-table length, `sum(counts) + 3*ty == n`, every record ends at
# or before the next header (8/9 exact tiles; the ninth is body-final),
# and the decoded mesh is a closed manifold whose three 0x4f faces
# reproduce pi*(r_out^2 - r_in^2) to <2%.

#: Multi-primitive markers under the unified 4-bit bitmask
#: (bit0=ty triangles, bit1=b3 strips, bit2=b4 polygons, bit3=12B normal):
#: 5-byte 2-primitive forms (0x43/45/46/4b/4d/4e) and 6-byte 3-primitive forms (0x47/4f).
EXTENDED_HEADER_MARKERS = (0x43, 0x45, 0x46, 0x47, 0x4B, 0x4D, 0x4E, 0x4F)

#: Multi-primitive markers carrying the 12-byte normal payload (bit3 set).
EXTENDED_NORMAL_MARKERS = (0x4B, 0x4D, 0x4E, 0x4F)


@dataclasses.dataclass(frozen=True)
class ExtendedFacetRecord:
    """One extended-header facet record (see the block comment above)."""

    offset: int
    marker: int
    triangles: int  # ty: independent triangles at the start of the refs
    strips: int  # b3: leading loops, triangle-strip semantics
    polygons: int  # b4: trailing loops, closed-polygon fan semantics
    counts: tuple[int, ...]
    refs: tuple[int, ...]
    end: int
    normal: tuple[float, float, float] | None
    width: int = 2  # the voted ref width (u8/u16be/u24be, #62)


#: The escaped-header counts-table cap (#64): ``b3 + b4`` may escape to
#: u32le values, so the counts-table length needs a sanity bound (the
#: corpus's escaped records carry ``k`` 192; 4,096 is 20x that).
ESCAPED_MAX_K = 4_096


def _parse_escaped_extended_records(data, lo, hi, hdrs, element_count, elements, shipped):
    """The P1g-escaped extended-header records (#64, 2026-11-20).

    The 2026-11-18 header law reads ``ty``/``b3``/``b4`` as raw u8; the
    CAASdd*Stiffener gap forensics (#62 follow-up) measured a second
    header form where each of them may escape via :func:`read_count`
    (P1g: ``u8`` or ``0xff + u32le``) before the fixed ``ff`` +
    ``u32le n``: ``01 <mk> <ty@P1g> <b3@P1g> <b4@P1g> ff <u32le n>
    [12B normal if 0x4f] <b3+b4 counts@P1g> <n refs>``. The +2 shape
    (``ty`` escaped) and the +4 shape (``b4`` escaped) are invisible to
    both committed discovery patterns; the +3 shape (``b3`` escaped)
    rides the committed ``STRIP_RE``/``FACET_HEADER_RE`` candidates that
    the 6-byte law skips (``header_len != 6``).

    Everything after the header is the #62 law unchanged — counts law
    (``n == 3*ty + sum(counts)``), the width vote ranked ``(exact
    tiling, in-bounds, repeats, loop plane law, narrower width)`` — with
    ONE deliberate difference: **repeats are RANKED, not disqualified**.
    The escaped records carry legitimate strip joins (the CAASdd
    exact-tile records repeat refs in 114 of 453 loop groups; the facets
    model F3 already treats repeated references as real geometry), so
    the #62 misread disqualification would decline 127 of the 129
    corpus records. The winner's refs must still resolve in-bounds (the
    false-positive rule), and the emission keeps the per-record
    ``_mesh_safe`` guard, so a repeats-laden misread that slips past the
    rank still has to survive the manifold battery.

    Returns ``(records, candidates)`` — candidates counts every tried
    position; a candidate whose winning parse's refs leave the element
    space stays unresolved, and a candidate overlapping an already
    accepted record (shipped or escaped) is skipped, so the bytes are
    never parsed twice.
    """
    positions = {m.start() for m in EXTENDED_ESCAPED_TY_RE.finditer(data, lo, hi)}
    positions |= {m.start() for m in EXTENDED_ESCAPED_B4_RE.finditer(data, lo, hi)}
    positions |= {
        h
        for h in hdrs
        if data[h + 1] in EXTENDED_HEADER_MARKERS
        and header_len(data, h) != MULTI_PRIM_HEADER_LEN.get(data[h + 1])
    }
    if not positions:
        return [], 0
    bounds = sorted(set(hdrs) | positions | {hi})
    widths = (1, 2, 3) if element_count is not None and element_count > 65_535 else (1, 2)
    shipped_reach = _span_reach((r.offset, r.end) for r in shipped)
    records = []
    accepted_end = lo
    tried = 0
    for o in sorted(positions):
        tried += 1
        if o < accepted_end or _overlaps_span(shipped_reach, o, o + 1):
            continue
        mk = data[o + 1]
        if mk not in EXTENDED_HEADER_MARKERS:
            continue
        try:
            p = o + 2
            ty = b3 = b4 = 0
            if mk & 1:
                ty, p = read_count(data, p)
            if mk & 2:
                b3, p = read_count(data, p)
            if mk & 4:
                b4, p = read_count(data, p)
            if p >= hi or data[p] != 0xFF or p + 5 > hi:
                continue
            n = int.from_bytes(data[p + 1 : p + 5], "little")
            p += 5
            if not (0 <= n <= MAX_REFS):
                continue
            has_normal = mk in EXTENDED_NORMAL_MARKERS
            if has_normal:
                if p + 12 > hi:
                    continue
                normal = struct.unpack("<fff", data[p : p + 12])
                p += 12
            else:
                normal = None
            k = b3 + b4
            if k > ESCAPED_MAX_K:
                continue
            read = read_counts(data, p, k, hi)
            if read is None:
                continue
            counts, clen = read
            counts = tuple(counts)
            refs_start = p + clen
            if n != 3 * ty + sum(counts):
                continue
        except (IndexError, struct.error):
            continue
        j = bisect.bisect_right(bounds, o)
        nxt = bounds[j] if j < len(bounds) else hi
        won = vote_ref_width(
            data,
            n,
            (
                WidthCandidate(
                    width=width,
                    little=False,
                    counts=counts,
                    counts_end=refs_start,
                    end=refs_start + width * n,
                    exact=(refs_start + width * n == nxt),
                    tri_count=ty,
                )
                for width in widths
                if refs_start + width * n <= min(nxt, hi)
            ),
            element_count=element_count,
            normal=normal,
            elements=elements,
            # The escaped family's strip joins are legitimate repeats:
            # they RANK (the #64 semantic), never disqualify.
            repeats_ranked=True,
        )
        if won is None:
            continue
        refs, _counts, width, end = won
        records.append(
            ExtendedFacetRecord(
                offset=o,
                marker=mk,
                triangles=ty,
                strips=b3,
                polygons=b4,
                counts=counts,
                refs=refs,
                end=end,
                normal=normal,
                width=width,
            )
        )
        accepted_end = end
    return records, tried


def _readings_at(data, o: int, stop: int, element_count: int, ends=None):
    """Every record that the bytes at ``o`` can be, ending at or before ``stop``.

    ``ends``, when given, says whether a record can end at a place, so that its
    references are not read in vain.

    The four low bits of the marker say what the record has: independent
    triangles (1), strips (2), polygons (4) and a normal (8). Each count of the
    header, and of the table, is a u8 or ``ff`` and a u32le.
    """
    mk = data[o + 1]
    p = o + 2
    head = []
    for bit in (1, 2, 4):
        value = 0
        if mk & bit:
            if p + 5 > stop:
                return
            value, p = read_count(data, p)
        head.append(value)
    ty, b3, b4 = head
    base = p + 5 + (12 if mk & 8 else 0)
    if base > stop or data[p] != 0xFF:
        return
    n = int.from_bytes(data[p + 1 : p + 5], "little")
    normal = struct.unpack("<fff", data[p + 5 : p + 17]) if mk & 8 else None
    k = b3 + b4
    if k > stop - base or 3 * ty > n or n > stop - base:
        return
    tables = []
    read = read_counts(data, base, k, stop)
    if read is not None:
        tables.append((tuple(read[0]), base + read[1]))
    if k and base + 2 * k <= stop:
        tables.append((struct.unpack_from(f">{k}H", data, base), base + 2 * k))
    widths = (1, 2, 3) if element_count > 65_535 else (1, 2)
    for counts, start in tables:
        if n != 3 * ty + sum(counts):
            continue
        for width in widths[: 1 if n == 0 else None]:
            end = start + width * n
            if end > stop:
                break
            if ends is not None and not ends(end):
                continue
            refs = tuple(read_refs(data, start, n, width, False))
            if refs_oob(refs, element_count):
                continue
            yield ExtendedFacetRecord(o, mk, ty, b3, b4, counts, refs, end, normal, width)


#: What stands before the first facet record of a store: ``02 0a`` and the
#: number of records, a u8 or ``ff`` and a u32le.
FACET_COUNT_RE = re.compile(rb"\x02\x0a(?:([\x01-\xfe])|\xff(.{4}))(?=\x01[\x40-\x4f])", re.S)

#: The first two bytes of a facet record, and the ones that close their list.
RECORD_START_RE = re.compile(rb"\x01[\x40-\x4f]")
LIST_END_RE = re.compile(rb"[\x10\x20\x30\x40\x50\x60\x70\x80\x90\xa0\xb0\xc0\xd0\xe0\xf0]\x04\x04\xff")


def _tile_records(data, start: int, stop: int, exact, element_count: int, budget=None):
    """The one way to read ``data[start:stop]`` as records, or ``None``.

    With ``exact`` as ``None`` the records fill the bytes to the last one. A
    number there says how many records there are, and the bytes after them have
    to be the ones that close the list (:data:`LIST_END_RE`). ``budget`` is a list
    with the references that may still be read, for calls that share them.
    """

    def ends(at):
        return (
            RECORD_START_RE.match(data, at, stop)
            or (at == stop if exact is None else LIST_END_RE.match(data, at, stop))
        )

    budget = [4 * (stop - start)] if budget is None else budget
    chains = {(start, 0): [()]}
    pending = [(start, 0)]
    found = []
    while pending:
        o, used = state = heapq.heappop(pending)
        ways = chains.pop(state)
        if o == stop if exact is None else used == exact:
            if exact is None or LIST_END_RE.match(data, o, stop):
                found += ways
            continue
        if o + 7 > stop or data[o] != 1 or data[o + 1] & 0xF0 != 0x40:
            continue
        for record in _readings_at(data, o, stop, element_count, ends):
            budget[0] -= len(record.refs)
            if budget[0] < 0:
                return None
            key = (record.end, used + 1)
            if key not in chains:
                chains[key] = []
                heapq.heappush(pending, key)
            chains[key] += [(way, record) for way in ways[:2]]
    if len(found) != 1:
        return None
    records = []
    way = found[0]
    while way:
        way, record = way
        records.append(record)
    return records[::-1]


def _records_counted(data, lo: int, hi: int, spans, element_count: int):
    """The records of the store by the count of the file alone, or ``None`` (#1275).

    The count stands before the first record, the records follow one another,
    and the list closes after the last. When the bytes are that many records in
    one way only, they are the list, and no header has to be told from a
    reference. ``spans`` are the records that the readers by header took: the
    count is looked for before the first of them, and when they are the whole
    list already there is nothing to read again.
    """
    if not spans:
        return None
    spans = sorted(spans)
    first = spans[0][0]
    whole = LIST_END_RE.match(data, spans[-1][1], hi) and all(
        end == start for (_, end), (start, _) in itertools.pairwise(spans)
    )
    # A damaged store can have many false counts, and they share one budget.
    budget = [4 * (hi - lo)]
    for m in FACET_COUNT_RE.finditer(data, lo, min(first + 2, hi)):
        declared = m[1][0] if m[1] else int.from_bytes(m[2], "little")
        if whole and m.end() == first and declared == len(spans):
            return None
        if 7 * declared <= hi - m.end():
            tiled = _tile_records(data, m.end(), hi, declared, element_count, budget)
            if tiled is not None:
                return tiled
            if budget[0] < 0:
                return None
    return None


def _records_declared(data, lo: int, hi: int, spans, element_count: int):
    """The records that the count of the file asks for and no reader took (#1241).

    The records of a store stand one after the other, and their number stands
    before the first one. When the readers above leave bytes between two
    records, before the first or after the last, those bytes have to be the
    missing records, all of them, and in one way only. If not, nothing changes.
    """
    spans = sorted(spans)
    if not spans:
        return []
    for m in FACET_COUNT_RE.finditer(data, lo, min(spans[0][0] + 2, hi)):
        declared = m[1][0] if m[1] else int.from_bytes(m[2], "little")
        at = m.end()
        if at > spans[0][0] or declared < len(spans):
            continue
        missing = []
        for start, end in spans:
            if start > at:
                tiled = _tile_records(data, at, start, None, element_count)
                if tiled is None:
                    break
                missing += tiled
            at = max(at, end)
        else:
            left = declared - len(spans) - len(missing)
            if left > 0:
                tiled = _tile_records(data, at, hi, left, element_count)
                if tiled is None:
                    continue
                missing += tiled
            if left >= 0:
                return [record for record in missing if record.refs]
    return []


def _span_reach(spans):
    """The spans' starts in order, and the furthest end up to each."""
    ordered = sorted(spans)
    ends = itertools.accumulate((end for _start, end in ordered), max)
    return [start for start, _end in ordered], list(ends)


def _overlaps_span(reach, lo: int, hi: int) -> bool:
    """Whether one of the spans of :func:`_span_reach` meets ``[lo, hi)``."""
    starts, ends = reach
    i = bisect.bisect_left(starts, hi)
    return i > 0 and ends[i - 1] > lo


def unread_headers(data, lo: int, hi: int, spans) -> int:
    """Facet headers of any form in ``[lo, hi)`` that no span of ``spans`` covers.

    With the spans of every accepted record these are the records that stay
    unread. The candidate counts of the two readers cannot tell: each one
    counts headers that the other accepted.
    """
    reach = _span_reach(spans)
    found = set(facet_headers(data, lo, hi))
    for pattern in (STRIP_RE, EXTENDED_ESCAPED_TY_RE, EXTENDED_ESCAPED_B4_RE):
        found.update(m.start() for m in pattern.finditer(data, lo, hi))
    return sum(not _overlaps_span(reach, o, o + 1) for o in found)


def _short_record_spans(data, lo, hi, records):
    """(start, end) spans of the accepted short records.

    The #65 exact-tiling exception's overlap guard reads these: an
    extended candidate whose winning span would swallow an accepted
    short record stays unresolved. Ends are recomputed from the same
    deterministic walk the vote used (0x49 has no count table; its law
    pins ``o + 20 + 2*n``).
    """
    spans = []
    for o, mk, _normal, counts, _refs, width in records:
        if mk == 0x49:
            spans.append((o, o + 20 + 2 * sum(counts)))
            continue
        if mk == 0x41 and header_len(data, o) == 4 and all(c == 3 for c in counts):
            n41 = int.from_bytes(data[o + 4 : o + 8], "little")
            if n41 == 3 * data[o + 2] and n41 == sum(counts):
                # The unified 0x41 reading is the no-count triangle list:
                # its refs start at +8, with no count table. Accepted
                # 0x41 records that are NOT this form (a failed no-count
                # parse) carry non-(3,)-counts, so they fall through.
                spans.append((o, o + 8 + width * n41))
                continue
        hlen = header_len(data, o)
        has_normal = mk in NORMAL_MARKERS_ALL
        base = o + hlen + 4 + (12 if has_normal else 0)
        read = read_counts(data, base, len(counts), hi)
        clen = read[1] if read else 0
        spans.append((o, base + clen + width * sum(counts)))
    return spans


def parse_extended_facet_records(
    data, lo: int, hi: int, element_count=None, elements=None, shipped_spans=()
):
    """Every extended-header record in ``[lo, hi)`` under the 2026-11-18 law.

    Returns ``(records, candidates)``: ``candidates`` counts the
    extended-header positions (``ff`` at +5) and ``records`` the ones the
    law accepts. The loop count comes from the header (``b3 + b4``), not
    from a tiling search — the counts table is exactly that long (and
    stays a raw ``u8`` table: the P1g escape never fires on the corpus's
    12,376 candidates — #62's probe measured zero ``0xff`` count bytes).

    ``element_count`` (when known) bounds the references: an extended
    candidate whose refs leave the element space is NOT this family (a
    false-positive ``01 4x ... ff`` byte pattern), so it stays an
    unresolved candidate instead of failing the whole store on the refs
    gate. Every accepted record ends at or before the next facet header.

    The ref width is VOTED per record (#62, 2026-11-20; the corpus probe
    behind it measured w2 exact-tiling 2.1% vs w3 97.6% on the 19
    declined files — the family's refs are u24be on the big-element
    stores, while the small-space stores stay u16be): the candidates are
    width u8/u16be (plus u24be ONLY when ``element_count > 65,535`` —
    the same threshold the short-form width law uses, and a 2-byte ref
    cannot index larger spaces) ranked by **exact tiling** first
    (``end == nxt``; width-unambiguous for ``n > 0`` — ``nxt -
    refs_start == width * n`` has one solution), then refs in bounds,
    then the loop plane law (0x4f only — the only normal-carrying
    marker; tested when ``elements`` is passed, on dup-pinned
    coordinates for skip-bearing loops, the same battery as
    :func:`parse_strip_records`), then the narrower width. A candidate
    whose parse REPEATS a reference within a triangle/loop is
    DISQUALIFIED outright (the short-form law's misread detector: a
    narrow misread of a wider record repeats refs inside the loop, and a
    legitimate record never repeats — a repeated ref emits a degenerate
    triangle the emission battery declines anyway). The counts law
    (``n == 3*ty + sum(counts)``) is width-independent, so a candidate
    failing it under one width fails under all. A record whose winning
    candidate's refs leave the element space is declined as a whole (the
    false-positive rule above), so the accepted records never trip the
    store-level refs gate.

    CAASdd*Stiffener verification (2026-11-20, the #62 fix design's
    second probe; CORRECTED 2026-11-20 #64 — the analysis below ran on
    the FIRST list node's elem_decl 640 before the per-rep pairing was
    known to split this file into four stores; the 0x47/0x4f records
    there live in a store with elem_decl 116,471, u24be IS offered, and
    they exact-tile at w3 — see the #64 paragraph and
    ``_parse_escaped_extended_records``): the CAASddEditStiffener/
    CreateStiffener stores carry
    ``elem_decl`` 640, so u24be is never offered there — and their
    0x47/0x4f records exact-tile at NO width (only rec@4772007 and
    rec@4772268 tile, at w2, areas 531/464 m2 inside the store's 104.6 m
    exported-mesh bbox diag — kept, no area guard). The non-tiling
    records' u8 misreads stay in-bounds and used to win the rank on the
    in-bounds slot; the repeats disqualification above declines them
    (measured 50,779 m2 of km-scale garbage exported without it — the
    documented decline the ticket asks for: no exact tiling, area
    4-60x beyond bbox_diag^2).

    #64 (2026-11-20, the P1g-escaped header form): the CAASdd gap
    forensics measured a SECOND header form where ``ty``/``b3``/``b4``
    each escape via :func:`read_count` before the fixed ``ff`` —
    ``01 <mk> <ty@P1g> <b3@P1g> <b4@P1g> ff <u32le n> …`` — invisible to
    both discovery patterns when the fixed ``ff`` lands at +2 or +4 (the
    +3 shape rides the committed candidates this law used to skip on
    ``header_len != 6``). Corpus census: 202 candidates, 129 parse (the
    counts law passes on every one that reaches it), 75 exact-tile +
    in-bounds on 44 files. The escaped records join as a SECOND pass
    (this 6-byte pass is byte-identical to the pre-#64 behavior; overlap
    rejection keeps the passes from claiming the same bytes) with ONE
    rank difference: **repeats are RANKED, not disqualified** — their
    exact-tile records carry legitimate strip joins (114/453 loop groups
    on the CAASdd records), so the misread disqualification would
    decline 127 of the 129. Everything else is the same law: the winner's
    refs must resolve in-bounds, and the emission keeps the per-record
    ``_mesh_safe`` guard. The CAASdd runtime twin measured +8,847
    triangles per Stiffener file (manifold; used_vertex_fraction
    0.037 -> 0.076 / 0.076 -> 0.111); the head/frente files carry no
    escaped-form records (measured negative).

    #65 (2026-11-20, the counts-table reading chain + the exact-tiling
    exception): the top-10 MESH gap probe
    (``scripts/triage/probe_top10_mesh_gap_dump.py``) measured two
    further readings of the SAME 6-byte form. The povdoigt
    _NPart#194287 / SP02_ALPHA5_SEPA2_MINI_RESSORTS gap (2 records,
    46,835 B) carries a plain u8 header whose COUNTS TABLE escapes via
    :func:`read_counts` (16/211 and 22/220 counts are ``ff + u32le``) —
    the #62 raw-u8 counts law breaks the n-law on it (+6,951 / +9,755)
    and the #64 escaped pass skips ``hlen == 6`` candidates, so the
    record fell between the two passes. The CAAEwrFilter BundleSegment3
    gap (2 records + an open 0x43, 3,729 B) carries a **u16be counts
    table** (n-law exact: 767 = 3*18 + 713, 765 = 3*17 + 714). Both
    exact-tile at w2 in-bounds. The law therefore retries the SAME
    table as P1g counts, then as ``k`` u16be words, only when the u8
    reading fails the counts law (byte-identical for every store the
    #62 law handled), ranks repeats instead of disqualifying them on
    the fallback readings (the #64 semantic), and adds the
    exact-tiling exception: a width whose end runs past the next
    candidate header is viable only when the record ends exactly on a
    later candidate header — the internal STRIP_RE matches are the
    record's own ref bytes (the MINI_RESSORTS 0x4f pair sits inside the
    second 0x47's refs) — and swallows no already-accepted record
    (``shipped_spans`` + this law's own accepts). The committed u8
    path's semantics are provably unchanged: with ``end <= nxt`` the
    ``_nxt_eff`` boundary degenerates to ``nxt`` and no candidate can
    sit inside the span.

    #1186 (docs/evidence/2026-12-22-dyn-889-last-extended-record.md):
    the last record of a store has no header after it, and discovery does
    not list a header whose ``ty`` escapes. With a false header pattern
    inside its refs such a record was dropped, or read at half its width.
    Its end is viable when the reading proves itself on the decoded
    elements: more than one triangle and no loop under three, every
    reference in bounds, no repeat inside a triangle or a loop, every loop
    on the plane of the stored normal. It is the last resort: a reading that
    ends on a header, or before the next one with the same proof, stays, and
    it must not cover a header that starts a record of its own.

    #1241 (docs/evidence/2026-12-23-dyn-922-open-shells.md): the file
    says how many records the store has. The records that this function and
    ``shipped_spans`` do not hold are read last, by :func:`_records_declared`.
    """
    records = []
    candidates = 0
    hdrs = sorted(
        [m.start() for m in STRIP_RE.finditer(data, lo, hi)]
        + facet_headers(data, lo, hi)
    )
    widths = (1, 2, 3) if element_count is not None and element_count > 65_535 else (1, 2)

    def _reads_alone(h):
        # #1186: whether a record with references of its own starts at ``h``,
        # in any form of its header and of its counts. A loop can repeat a
        # reference, or be short.
        nonlocal proof_refs_left
        for record in _readings_at(data, h, hi, element_count):
            proof_refs_left -= len(record.refs)
            if record.refs or proof_refs_left < 0:
                return True  # with no budget left to tell: do not cover it
        return False

    shipped_reach = _span_reach(shipped_spans)
    # #1186: false headers of a damaged store could each ask for a proof of
    # the same bytes. No Dev store needs more than 0.3 refs per byte.
    proof_refs_left = 4 * (hi - lo)
    accepted_end = lo
    for i, o in enumerate(hdrs):
        mk = data[o + 1]
        expected_hlen = MULTI_PRIM_HEADER_LEN.get(mk)
        if expected_hlen is None or header_len(data, o) != expected_hlen:
            continue
        if o < accepted_end or _overlaps_span(shipped_reach, o, o + 1):
            # #65 (2026-11-20): a candidate inside an already-accepted
            # record's span (a shipped short record, or an earlier
            # extended one) is a false-positive byte pattern in that
            # record's refs, not a record of its own.
            continue
        candidates += 1
        nxt = hdrs[i + 1] if i + 1 < len(hdrs) else hi
        if mk not in EXTENDED_HEADER_MARKERS:
            continue
        p_hdr = o + 2
        ty = b3 = b4 = 0
        if mk & 1:
            ty = data[p_hdr]
            p_hdr += 1
        if mk & 2:
            b3 = data[p_hdr]
            p_hdr += 1
        if mk & 4:
            b4 = data[p_hdr]
            p_hdr += 1
        k = b3 + b4
        has_normal = mk in EXTENDED_NORMAL_MARKERS
        n_off = o + expected_hlen
        if n_off + 4 + (12 if has_normal else 0) > hi:
            continue
        base = n_off + 4 + (12 if has_normal else 0)
        normal = None
        if has_normal:
            normal = struct.unpack("<fff", data[n_off + 4 : n_off + 16])
        refs_start = base + k
        if refs_start > hi:
            continue
        n = int.from_bytes(data[n_off : n_off + 4], "little")

        def _nxt_eff(end):
            # The exact-tiling boundary past the internal false
            # positives (#65): the first candidate header at or after
            # ``end`` (hi when none). An ``end`` that IS a header is an
            # exact tile; the candidates strictly inside (o, end) are
            # the record's own ref bytes (its internal STRIP_RE
            # matches), not record boundaries.
            j = bisect.bisect_left(hdrs, end)
            return hdrs[j] if j < len(hdrs) else hi

        def _proves_itself(counts, refs_start, width):
            nonlocal proof_refs_left
            # #1186: the end of a record can be on no known header. The last
            # record of a store has none after it, and the list leaves out a
            # header whose first count escapes (``01 47 ff``). The content has to
            # prove the reading then: every reference inside the element space,
            # with a place, none repeated inside a triangle or a loop, and every
            # loop on the plane of the stored normal. A single triangle, a loop of fewer
            # than three or a normal without a direction proves nothing.
            if elements is None or element_count is None:
                return False
            if n <= 3 or min(counts, default=3) < 3:
                return False
            if normal is not None and not 0 < sum(x * x for x in normal) < math.inf:
                return False
            proof_refs_left -= n
            if proof_refs_left < 0:
                return False
            refs = read_refs(data, refs_start, n, width, False)
            return not (
                refs_oob(refs, element_count)
                or max(refs) >= len(elements)
                or _dup_pin_map(elements, refs) is None
                or groups_repeat(refs, ty, counts)
                or loop_plane_penalty(refs, ty, counts, normal, elements)
            )

        def _covers_a_record(end):
            # The proof can hold by chance: in a large element space any small
            # enough bytes pass as references, and a loop of three is on some
            # plane. So the reading must not run over a header that starts a
            # record.
            covered = RECORD_START_RE.finditer(data, o + 2, min(end + 1, hi))
            return any(_reads_alone(m.start()) for m in covered)

        def _vote(counts, refs_start, repeats_ranked, last_resort):
            # The #62 width vote (exact tiling, in-bounds, repeats,
            # loop plane law, narrower width) — the ONE rank in
            # :mod:`catpart.geometry.vote`. ``repeats_ranked`` is the
            # #64 escaped law's semantic — repeats are legitimate
            # strip joins on the escaped-form family — so the committed
            # u8 reading keeps the misread disqualification while the
            # #65 fallback readings rank them; the emission keeps the
            # per-record ``_mesh_safe`` guard either way.
            def _candidate(width, end):
                return WidthCandidate(
                    width=width,
                    little=False,
                    counts=tuple(counts),
                    counts_end=refs_start,
                    end=end,
                    exact=(end == _nxt_eff(end)),
                    tri_count=ty,
                )

            def _choose(candidates):
                return vote_ref_width(
                    data,
                    n,
                    candidates,
                    element_count=element_count,
                    normal=normal,
                    elements=elements,
                    repeats_ranked=repeats_ranked,
                )

            # #65: past the next candidate header a record ends exactly on a
            # later candidate header and swallows no shipped short record.
            viable, headless = [], []
            for width in widths:
                end = refs_start + width * n
                if end > hi:
                    continue
                if end > min(nxt, hi):
                    if _overlaps_span(shipped_reach, o, end):
                        continue
                    if end != _nxt_eff(end):
                        headless.append((width, end))
                        continue
                viable.append(_candidate(width, end))
            if last_resort:
                viable = [
                    _candidate(width, end)
                    for width, end in headless
                    if _proves_itself(counts, refs_start, width)
                    and not _covers_a_record(end)
                ]
            won = _choose(viable)
            if won is None:
                return None
            refs, _counts, width, end = won
            return refs, width, end, tuple(counts)

        # The counts-table reading chain (#65, 2026-11-20). The
        # committed u8 reading (the #62 law) runs first and alone on
        # every candidate it covers — every store the #62 law handled
        # keeps its exact parse. A candidate whose u8 table fails the
        # counts law retries the SAME table as P1g counts (u8 or
        # ``ff + u32le`` — the #64 encoding; the povdoigt _NPart#194287/
        # MINI_RESSORTS gap records carry 16/211 and 22/220 escaped
        # counts and exact-tile at w2 under it), then as ``k`` u16be
        # words (the BundleSegment3 gap records: the table IS 2-byte
        # big-endian there — n-law exact at 767 = 3*18 + 713). The
        # fallback variants join with repeats RANKED and the same
        # gates (in-bounds refs, emission ``_mesh_safe``).
        def _read(last_resort):
            counts_u8 = tuple(data[base:refs_start])
            best = None
            if n == 3 * ty + sum(counts_u8):
                best = _vote(counts_u8, refs_start, False, last_resort)
            if best is None:
                read = read_counts(data, base, k, hi)
                if read is not None:
                    counts_p1g, clen = read
                    counts_p1g = tuple(counts_p1g)
                    if n == 3 * ty + sum(counts_p1g):
                        best = _vote(counts_p1g, base + clen, True, last_resort)
            if best is None and base + 2 * k <= hi:
                counts16 = tuple(
                    int.from_bytes(data[base + 2 * j : base + 2 * j + 2], "big")
                    for j in range(k)
                )
                if n == 3 * ty + sum(counts16):
                    best = _vote(counts16, base + 2 * k, True, last_resort)
            return best

        best = _read(last_resort=False)
        # #1186: a reading that runs past a header and ends on none is the
        # last resort. It needs its own proof, and it never replaces a reading
        # that ends on a header, or where the list closes, or that proves itself
        # too.
        if best is None or (
            best[2] != _nxt_eff(best[2])
            and LIST_END_RE.match(data, best[2], hi) is None
            and not _proves_itself(best[3], best[2] - best[1] * n, best[1])
        ):
            best = _read(last_resort=True) or best
        if best is None:
            continue
        refs, width, end, counts = best
        if element_count is not None and any(r >= element_count for r in refs):
            # The winning parse's refs leave the element space: not this
            # family (the false-positive rule; the record stays
            # unresolved instead of tripping the store-level refs gate).
            continue
        records.append(
            ExtendedFacetRecord(
                offset=o,
                marker=mk,
                triangles=ty,
                strips=b3,
                polygons=b4,
                counts=counts,
                refs=refs,
                end=end,
                normal=normal,
                width=width,
            )
        )
        accepted_end = end
    # #64 (2026-11-20): the P1g-escaped header form joins as a SECOND
    # pass over the same span — the 6-byte form's candidates, boundaries
    # and rank above are byte-identical to the pre-#64 behavior, so every
    # store the #62 law handled keeps its exact parse; the escaped-form
    # records only fill the gaps (candidates whose header bytes escape
    # via read_count, invisible to the 6-byte discovery and declined by
    # its raw-u8 counts law). Overlap rejection keeps both passes from
    # claiming the same bytes.
    escaped, escaped_candidates = _parse_escaped_extended_records(
        data, lo, hi, hdrs, element_count, elements, records
    )
    if escaped:
        records = sorted(records + escaped, key=lambda r: r.offset)
    if element_count is not None:
        spans = [*shipped_spans, *((r.offset, r.end) for r in records)]
        counted = _records_counted(data, lo, hi, spans, element_count)
        shipped = set(shipped_spans)
        if counted is not None and shipped <= {(r.offset, r.end) for r in counted}:
            records = [r for r in counted if r.refs and (r.offset, r.end) not in shipped]
            return records, candidates + escaped_candidates
        declared = _records_declared(data, lo, hi, spans, element_count)
        if declared:
            records = sorted(records + declared, key=lambda r: r.offset)
    return records, candidates + escaped_candidates


# Plane tolerance of the committed loop battery (stage 3b): the
# per-coordinate normal distance bound; f32 coordinate rounding ~1e-4.
# PLANE_TOL, :func:`_loop_plane_status` and :func:`_dup_pin_map` live in
# :mod:`catpart.geometry.vote` (the battery is shared with the width
# vote) and are imported above under their historical names.


def _loop_triangles_classified(mk, idxs, points):
    """Like :func:`_loop_triangles`, separating file-authored repeated-vertex
    triangles (two equal vertex indices) from zero-area triangles with
    distinct vertex indices.

    Returns ``(triangles, degenerate, repeated_vertex)``.
    """
    lp = [points[i] for i in idxs]
    triangles = []
    append = triangles.append
    degenerate = 0
    repeated_vertex = 0
    n = len(lp)
    if n < 3:
        return triangles, degenerate, repeated_vertex
    if mk == 0x4C:
        i0 = idxs[0]
        a = lp[0]
        for t in range(1, n - 1):
            i1 = idxs[t]
            i2 = idxs[t + 1]
            if i0 == i1 or i1 == i2 or i0 == i2:
                repeated_vertex += 1
                continue
            b = lp[t]
            c = lp[t + 1]
            if a == b or b == c or a == c:
                degenerate += 1
                continue
            append((i0, i1, i2))
    else:
        for t in range(n - 2):
            i0 = idxs[t]
            i1 = idxs[t + 1]
            i2 = idxs[t + 2]
            if i0 == i1 or i1 == i2 or i0 == i2:
                repeated_vertex += 1
                continue
            a = lp[t]
            b = lp[t + 1]
            c = lp[t + 2]
            if a == b or b == c or a == c:
                degenerate += 1
                continue
            # Inlined :func:`_cross_zero`: the same three products in the
            # same order, compared against zero (the tuple equality of the
            # helper is elementwise ``== 0.0``).
            abx = b[0] - a[0]
            aby = b[1] - a[1]
            abz = b[2] - a[2]
            acx = c[0] - a[0]
            acy = c[1] - a[1]
            acz = c[2] - a[2]
            if (
                aby * acz - abz * acy == 0.0
                and abz * acx - abx * acz == 0.0
                and abx * acy - aby * acx == 0.0
            ):
                degenerate += 1
                continue
            if t % 2 == 1:
                append((i2, i1, i0))
            else:
                append((i0, i1, i2))
    return triangles, degenerate, repeated_vertex


def _loop_triangles(mk, idxs, points):
    """One exported loop's triangles under the strip/polygon semantics
    (G3): 0x4c polygon fans triangulate from the first reference,
    0x42/0x49/0x4a strips use the sliding window with the odd-triangle
    winding flip (0x49 enters as a triangle list — its reader emits
    three-ref loops, :func:`parse_049_record`); degenerate triangles
    (repeated coordinates, or the exactly-zero cross product on strips,
    G3 F7) are skipped and counted.

    Returns ``(triangles, degenerate)``; ``idxs`` are written-point
    ranks (indices into ``points``, the exported vertex list)."""
    triangles, degenerate, repeated_vertex = _loop_triangles_classified(mk, idxs, points)
    return triangles, degenerate + repeated_vertex


# The emission guards moved to :mod:`catpart.geometry.mesh`
# (:class:`EdgeGuard` — the ONE topology lever behind the weld, the
# extended records, the relaxed loops and the primary seam — plus
# :func:`triangle_area` / :func:`loop_area` / :func:`mesh_area`); they
# are imported above under their historical names.


# The primary-loop seam's keep threshold (2026-11-18, #34).  A refused
# candidate loop is dropped only when its area is at most this fraction
# of the assembled mesh's area (the store-level mesh area: the guard is
# order-independent and per-rep stores compare against the whole part,
# not one rep).  A larger loop is real surface and is kept as today (the
# over-use is named, never hidden).
#
# Measured on the 24 not-manifold corpus parts: the refused loops split
# at 0.76% / 2.92% (largest declined 0.7599% = d4127e6b, the held-out
# row; smallest kept 2.9175% = 26504a08), so 1% sits in the measured
# gap and yields the 15/9 split the ticket's targets require.  The
# ticket's 0.1% was measured too and does not reproduce its own target:
# 0.1% of the store area flips 11/24 (the held-out row needs 0.7599%)
# and 0.1% of the running area flips 3/24 (an early duplicate loop is
# 100% of its rep's area but 0.003% of the part) — docs/evidence/
# 2026-11-18-primary-emit-seam.md section 3.
PRIMARY_LOOP_AREA_REL = 1e-2

# The entry-point sentinel of :func:`decode_composite_store`: unset means
# "run the registry pass first, then the guarded pass with the measured
# store area"; ``None`` disables the seam (the registry pass);
# a float is the reference area.
_SEAM_UNSET = object()


def _loop_triangles_split(mk, idxs, points):
    """`_loop_triangles` with the collapsed triangles SPLIT off
    per-triangle (the W16 A4 emission law, adopted 2026-11-22 from
    ``curves.split_loop_triangles`` — the same G3 F7 degeneracy
    predicate: repeated coordinates or the exactly-zero cross product,
    winding-invariant, so the strip flip below classifies identically).

    The W16 A4 finding (docs/evidence/2026-11-22-u4-skip-coordinate-
    law.md section 4): a dup-pinned loop one of whose strip triangles
    collapses is the WRITER's degenerate-quad convention — e.g. the
    quad ``(P, X, P, Y)`` = triangle ``(X, P, Y)`` plus a collapsed
    half — and its dup pins are battery-TRUE, so the real surface is
    recoverable by skipping the collapsed triangles the same way the
    primary strips skip theirs.  Returns ``(real_triangles,
    degenerate_count, degenerate_triples)`` — the same enumeration and
    winding flip as :func:`_loop_triangles`, with the collapsed
    triangles named instead of only counted."""
    lp = [points[i] for i in idxs]
    real = []
    degen = []
    add_real = real.append
    add_degen = degen.append
    n = len(lp)
    if n < 3:
        return real, 0, degen
    if mk == 0x4C:
        i0 = idxs[0]
        a = lp[0]
        for t in range(1, n - 1):
            b = lp[t]
            c = lp[t + 1]
            if a == b or b == c or a == c:
                add_degen((i0, idxs[t], idxs[t + 1]))
                continue
            add_real((i0, idxs[t], idxs[t + 1]))
    else:
        for t in range(n - 2):
            a = lp[t]
            b = lp[t + 1]
            c = lp[t + 2]
            # Inlined :func:`_cross_zero` (same products, same order).
            abx = b[0] - a[0]
            aby = b[1] - a[1]
            abz = b[2] - a[2]
            acx = c[0] - a[0]
            acy = c[1] - a[1]
            acz = c[2] - a[2]
            if (
                a == b
                or b == c
                or a == c
                or (
                    aby * acz - abz * acy == 0.0
                    and abz * acx - abx * acz == 0.0
                    and abx * acy - aby * acx == 0.0
                )
            ):
                if t % 2 == 1:
                    add_degen((idxs[t + 2], idxs[t + 1], idxs[t]))
                else:
                    add_degen((idxs[t], idxs[t + 1], idxs[t + 2]))
                continue
            if t % 2 == 1:
                add_real((idxs[t + 2], idxs[t + 1], idxs[t]))
            else:
                add_real((idxs[t], idxs[t + 1], idxs[t + 2]))
    return real, len(degen), degen


#: The dup-pin weld's ablation toggle (debt #1 of the honesty audit,
#: docs/evidence/audit-honesty.md). ``CATPART_DISABLE_DUP_PIN=1`` in the
#: environment at import — or flipping :data:`DUP_PIN_DISABLED` in-process —
#: short-circuits :func:`_e0b_dup_pin` to the conservative rule it relaxes:
#: every dropped curve-entry loop stays dropped, none is welded. The law
#: and its battery are untouched, and no other code path reads the flag, so
#: an ablated run differs from its baseline only by the weld (the
#: monkey-patch of scripts/ablate_dup_pin.py produces the same output).
DUP_PIN_DISABLED = os.environ.get("CATPART_DISABLE_DUP_PIN", "").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)


class _FaceTracker:
    """Allocates globally unique face ids for one composite decode pass.

    A face id names one accepted record (short, extended or relaxed); the
    metadata beside it is what the ``FaceGroup`` side channel reports
    (``source_marker``, ``source_offset``, ``stored_normal``).  Ids are
    allocated in emission order, so a pass is deterministic.  The tracker
    is created per decode pass (the seam's registry/guarded passes, a
    per-rep reading) and shared by every rep of that pass, so ids never
    collide across reps.
    """

    def __init__(self):
        self._next = 0
        self.meta: dict[int, dict] = {}

    def new_face(self, marker: int, offset: int, normal) -> int:
        face_id = self._next
        self._next += 1
        self.meta[face_id] = {
            "source_marker": f"0x{marker:02x}",
            "source_offset": offset,
            "stored_normal": normal,
        }
        return face_id


def _e0b_dup_pin(
    elements,
    points,
    written_rank,
    dropped,
    triangles,
    *,
    track_faces=False,
    face_ids=None,
    _allow_seam_split=True,
):
    """The dup-pin weld, evaluated PER LOOP behind a mesh guard
    (2026-11-18, #34).

    Each dropped loop is welded independently when it is

    1. fully pinnable — every referenced skip slot has a preceding
       written element (:func:`_dup_pin_map`), and
    2. battery-supported — the record carries no normal, or the
       dup-pinned coordinates are coplanar against it at
       :data:`PLANE_TOL` (:func:`_loop_plane_status`; the real corpus
       loops measure <= 1.4e-6, the width-misparsed ones 2e-2..8), and
    3. mesh-safe — its triangles carry no UNRESOLVED degenerate
       emission (the W16 A4 split, 2026-11-22: a collapsed triangle is
       the writer's degenerate-quad convention and splits off —
       :func:`_loop_triangles_split` — instead of refusing the loop;
       a loop whose every triangle collapses stays dropped) and adding
       the real remainder keeps the assembled mesh MANIFOLD: no
       undirected edge would exceed two uses (``triangles`` is the
       primary mesh already emitted by this call; previously welded
       loops are folded in as they are accepted).

    The guard is incremental — O(the loop's triangles) per loop, with
    the edge histogram built once from the primary mesh — and
    fail-closed: a rejected loop leaves the histogram untouched and
    stays dropped.  The loop order is the records'/dropped order, so
    the accepted set is deterministic.  It is what keeps a weld from
    tipping a passing store's L2 row: the 26 non-manifold regressions
    of the 2026-11-18 full-corpus A/B were exactly welded loops whose
    boundary edges already had two uses in the surviving primary mesh.

    A loop failing any test stays dropped on the conservative rule; it
    does not veto another loop's weld, and the decision no longer
    depends on the store's primary mesh being empty (the 2026-11-18
    surface-loss fix: the empty-mesh precondition hid 10 droppable
    loops / 3,097 mm² on labios/main behind a non-empty 4,261-triangle
    primary mesh).

    Returns ``{"triangles", "degenerate", "split_skips", "loops",
    "refused"}``: the welded loops' triangles (written-rank
    indexed), the degenerate-emission count (0 for welded loops —
    the W16 A4 split moves the collapsed halves to
    ``split_skips``), the split-off count, the welded-loop count
    and the refused-loop count.  With ``track_faces`` the dict also
    carries ``tri_face_ids``, parallel to ``triangles``: the record id
    of the dropped loop each welded triangle came from (the dropped
    entries are then the ``(kind, normal, loop, rec_id)`` tuples
    :func:`_triangulate` builds; the 3-tuple form stays accepted)."""
    if DUP_PIN_DISABLED:
        result = {
            "triangles": [],
            "degenerate": 0,
            "split_skips": 0,
            "loops": 0,
            "refused": len(dropped),
        }
        if track_faces:
            result["tri_face_ids"] = []
        return result
    welded_triangles = []
    welded_faces: list[int] = []
    work_points = points if isinstance(points, list) else list(points)
    orig_point_count = len(work_points)
    extra_points: list = []
    seam_remap: dict[int, int] = {}
    seam_shell_verts: set[int] = set()
    degenerate = 0
    split_skips = 0
    welded = 0
    refused = 0
    guard = EdgeGuard.from_triangles(triangles)
    for entry in dropped:
        mk, normal, loop = entry[:3]
        # The record the dropped loop came from (the face id pool of this
        # pass); direct callers may pass the historical 3-tuple.
        rec_id = entry[3] if len(entry) > 3 else None
        pin = _dup_pin_map(elements, loop)
        if pin is None:
            refused += 1
            continue
        resolved = [pin.get(r, r) for r in loop]
        if normal is not None:
            status, _dev = _loop_plane_status(resolved, normal, elements)
            if status != "coplanar" and not _pins_on_plane(loop, pin, normal, elements):
                refused += 1
                continue
        tris, deg = _loop_triangles(
            mk, [written_rank[r] for r in resolved], points
        )
        if deg:
            # W16 A4 (2026-11-22): a degenerate emission is the writer's
            # degenerate-quad convention, not a coordinate failure — the
            # loop's dup pins are battery-TRUE, so the collapsed
            # triangles split off (the G3 F7 skip convention the primary
            # strips apply) and the real remainder still faces the mesh
            # guard.  The split-off count joins the store's degenerate
            # count (the primary strips' own convention).  A loop whose
            # every triangle collapses has nothing real to weld and
            # stays dropped.
            tris, _deg, deg_tris = _loop_triangles_split(
                mk, [written_rank[r] for r in resolved], points
            )
            if not tris:
                refused += 1
                continue
            # The split-off collapsed halves are NOT degenerate
            # emissions in the L2 sense (the anomaly counter the
            # MAX_DEGENERATE_TRIANGLES = 0 gate reads): the collapse
            # arises from the DUP PIN — two loop positions resolve to
            # one written vertex — the writer never emitted a
            # degenerate facet.  They carry their own stat so the
            # corpus invariant degenerate_triangle_count == 0 on
            # passing parts is preserved by construction.
            split_skips += len(deg_tris)
            deg = 0
        # Incremental manifold guard (the shared EdgeGuard lever): any
        # edge the candidate loop would push past two uses rejects the
        # whole loop (no partial weld).
        admitted = False
        if _allow_seam_split and seam_remap:
            mapped = _remap_split_shell_loop(tris, seam_remap, seam_shell_verts)
            if mapped is not None and guard.admit(mapped):
                tris = mapped
                admitted = True
        if not admitted and not guard.admit(tris):
            welds = (welded_triangles, welded_faces if track_faces else None)
            meshes = [(triangles, face_ids), welds]
            rest = None
            if normal is None:
                rest = _without_shared_folds(guard, meshes, tris)
            if rest is None and _allow_seam_split:
                rest = _split_tangent_seam(
                    guard,
                    work_points,
                    extra_points,
                    meshes,
                    tris,
                    seam_remap,
                    seam_shell_verts=seam_shell_verts,
                )
            if rest is None:
                refused += 1
                continue
            tris = rest
        welded_triangles += tris
        if track_faces:
            welded_faces += [rec_id] * len(tris)
        degenerate += deg
        welded += 1
    if extra_points and not _seam_split_components_closed(
        triangles + welded_triangles, orig_point_count
    ):
        del work_points[orig_point_count:]
        return _e0b_dup_pin(
            elements,
            points,
            written_rank,
            dropped,
            triangles,
            track_faces=track_faces,
            face_ids=face_ids,
            _allow_seam_split=False,
        )
    result = {
        "triangles": welded_triangles,
        "degenerate": degenerate,
        "split_skips": split_skips,
        "loops": welded,
        "refused": refused,
    }
    if extra_points:
        result["extra_points"] = extra_points
    if track_faces:
        result["tri_face_ids"] = welded_faces
    return result


def _pins_on_plane(loop, pin, normal, elements) -> bool:
    """Whether the pins of a loop hold when a stored point is off its plane.

    The plane of the record is there to prove the pins. A point that the file
    stores needs no proof, and it can be a little off the plane (#1241). So the
    pins have to be on one plane with three stored points of the loop or more.
    """
    pins = [pin[r] for r in loop if r in pin]
    if _loop_plane_status(pins, normal, elements)[0] != "coplanar":
        return False
    stored = {r for r in loop if r not in pin}
    on_plane = [
        r
        for r in stored
        if _loop_plane_status([pins[0], r], normal, elements)[0] == "coplanar"
    ]
    return len(on_plane) >= 3


def _without_shared_folds(guard, meshes, candidate):
    """What is left of ``candidate`` when the folds in its way go (#1241).

    Two curved faces can both have the flat sliver between three points of the
    edge that they share, one seen from each side. A triangle and its turned
    copy are a fold with nothing inside, and they fill the edges that the next
    face needs. Without them the faces meet along the chord. The folds that
    touch an edge with too many uses go, in ``candidate`` and in ``meshes``, the
    lists of triangles placed so far, each with its list of faces or ``None``.
    That happens only when the rest of ``candidate`` then fits, and it comes
    back admitted by ``guard``.
    """
    full = {
        edge for edge, n in edge_uses(candidate).items() if guard.uses.get(edge, 0) + n > 2
    }

    def touches(a, b, c):
        return edge_key(a, b) in full or edge_key(b, c) in full or edge_key(c, a) in full

    placed = [
        (m, i, t)
        for m, (triangles, _faces) in enumerate(meshes)
        for i, t in enumerate(triangles)
        if touches(*t)
    ]
    waiting: dict[tuple[int, int, int], list] = {}
    folds = []
    for unit in [(-1, i, t) for i, t in enumerate(candidate)] + placed:
        a, b, c = unit[2]
        turned = waiting.get(_from_least(c, b, a))
        if turned:
            folds += [turned.pop(), unit]
        else:
            waiting.setdefault(_from_least(a, b, c), []).append(unit)
    own = {i for m, i, _t in folds if m < 0}
    rest = [t for i, t in enumerate(candidate) if i not in own]
    if not folds or not rest:
        return None
    gone = [t for m, _i, t in folds if m >= 0]
    guard.unfold(gone)
    if not guard.admit(rest):
        guard.fold(gone)
        return None
    for m, i in sorted(((m, i) for m, i, _t in folds if m >= 0), reverse=True):
        for column in meshes[m]:
            if column is not None:
                del column[i]
    return rest


def _from_least(a: int, b: int, c: int) -> tuple[int, int, int]:
    """The triangle from its least vertex on, with the same winding."""
    return min((a, b, c), (b, c, a), (c, a, b))


def _remap_split_shell_loop(tris, seam_remap, seam_shell_verts):
    """Remap a subsequent loop of an already-split second shell onto its seam copies.

    Only applies when the loop touches at least one vertex in ``seam_remap``
    and its remaining vertices are non-empty and disjoint from the existing
    shell(s) owning those seam edges (``seam_shell_verts``).
    """
    if not tris or not seam_remap:
        return None
    verts = {v for tri in tris for v in tri}
    if not (verts & seam_remap.keys()):
        return None
    other_verts = verts - seam_remap.keys()
    if not other_verts or (other_verts & seam_shell_verts):
        return None
    remapped = [
        (seam_remap.get(a, a), seam_remap.get(b, b), seam_remap.get(c, c))
        for a, b, c in tris
    ]
    if any(len({a, b, c}) != 3 for a, b, c in remapped):
        return None
    return remapped


def _seam_split_components_closed(all_triangles, orig_point_count: int) -> bool:
    """True when every component touching a duplicated seam vertex is closed and 2-manifold."""
    edge_to_tris: dict[tuple[int, int], list[int]] = {}
    seed_tris: list[int] = []
    for idx, (a, b, c) in enumerate(all_triangles):
        if a >= orig_point_count or b >= orig_point_count or c >= orig_point_count:
            seed_tris.append(idx)
        for edge in (edge_key(a, b), edge_key(b, c), edge_key(c, a)):
            edge_to_tris.setdefault(edge, []).append(idx)
    if not seed_tris:
        return True
    visited: set[int] = set()
    stack = list(seed_tris)
    while stack:
        idx = stack.pop()
        if idx in visited:
            continue
        visited.add(idx)
        a, b, c = all_triangles[idx]
        for edge in (edge_key(a, b), edge_key(b, c), edge_key(c, a)):
            incident = edge_to_tris[edge]
            if len(incident) != 2:
                return False
            for nbr in incident:
                if nbr not in visited:
                    stack.append(nbr)
    return True


def _split_tangent_seam(
    guard,
    points,
    extra_points,
    meshes,
    candidate,
    seam_remap,
    *,
    seam_shell_verts: set[int] | None = None,
):
    """Duplicate shared seam vertices when two distinct shells meet tangentially.

    When ``candidate`` pushes one or more seam edges past two uses because an
    existing shell already uses those edges twice, give the incoming shell its
    own copies of the shared seam vertices so both shells remain 2-manifold.
    Refuses (returns ``None``, no mutation) if ``candidate`` itself has an
    over-used internal edge, shares a duplicate/folded triangle with the placed
    mesh, or still fails ``guard.admit`` after duplication.
    """
    if not candidate:
        return None
    cand_uses = edge_uses(candidate)
    if any(n > 2 for n in cand_uses.values()):
        return None
    over_edges = {
        edge for edge, n in cand_uses.items() if guard.uses.get(edge, 0) + n > 2
    }
    if not over_edges or any(guard.uses.get(edge, 0) != 2 for edge in over_edges):
        return None
    placed_tris = {
        frozenset((points[a], points[b], points[c]))
        for triangles, _faces in meshes
        for a, b, c in triangles
    }
    for a, b, c in candidate:
        if frozenset((points[a], points[b], points[c])) in placed_tris:
            return None

    over_verts = sorted({v for edge in over_edges for v in edge})
    over_vert_set = set(over_verts)
    cand_verts = {v for tri in candidate for v in tri}
    if cand_verts <= over_vert_set:
        return None
    # Find the vertex set of the placed edge-connected component(s) owning
    # ``over_edges``.  Each over-used seam edge must belong to two distinct
    # placed triangles (not duplicate copies of the same face from an
    # overlap-rep), and a distinct shell meeting tangentially must not share
    # any non-seam vertices with those component(s).
    all_placed = [tri for triangles, _faces in meshes for tri in triangles]
    edge_to_tris: dict[tuple[int, int], list[int]] = {}
    for idx, (a, b, c) in enumerate(all_placed):
        for edge in (edge_key(a, b), edge_key(b, c), edge_key(c, a)):
            edge_to_tris.setdefault(edge, []).append(idx)
    for edge in over_edges:
        incident = edge_to_tris.get(edge, ())
        if len({frozenset(all_placed[i]) for i in incident}) != 2:
            return None
    visited: set[int] = set()
    stack = [idx for edge in over_edges for idx in edge_to_tris.get(edge, ())]
    local_seam_shell_verts: set[int] = set()
    while stack:
        idx = stack.pop()
        if idx in visited:
            continue
        visited.add(idx)
        a, b, c = all_placed[idx]
        local_seam_shell_verts.update((a, b, c))
        for edge in (edge_key(a, b), edge_key(b, c), edge_key(c, a)):
            for nbr in edge_to_tris.get(edge, ()):
                if nbr not in visited:
                    stack.append(nbr)
    if (cand_verts - over_vert_set) & local_seam_shell_verts:
        return None
    # Reject a candidate triangle that is coplanar with and lies on the SAME
    # side of a shared over-used edge as an already-placed triangle (an
    # overlapping/re-covering face, not a second shell meeting tangentially).
    for ca, cb, cc in candidate:
        for u, v, p in ((ca, cb, cc), (cb, cc, ca), (cc, ca, cb)):
            ek = edge_key(u, v)
            if ek not in over_edges:
                continue
            pu, pv, pp = points[u], points[v], points[p]
            ex, ey, ez = pv[0] - pu[0], pv[1] - pu[1], pv[2] - pu[2]
            px, py, pz = pp[0] - pu[0], pp[1] - pu[1], pp[2] - pu[2]
            cn = (ey * pz - ez * py, ez * px - ex * pz, ex * py - ey * px)
            cn_len = math.hypot(*cn)
            if cn_len <= 1e-12:
                continue
            for tidx in edge_to_tris.get(ek, ()):
                ta, tb, tc = all_placed[tidx]
                other = next((q for q in (ta, tb, tc) if q != u and q != v), None)
                if other is None:
                    continue
                pq = points[other]
                qx, qy, qz = pq[0] - pu[0], pq[1] - pu[1], pq[2] - pu[2]
                pn = (ey * qz - ez * qy, ez * qx - ex * qz, ex * qy - ey * qx)
                pn_len = math.hypot(*pn)
                if pn_len <= 1e-12:
                    continue
                # Both normals use the same directed edge (u -> v), so a
                # positive dot product close to +1 means coplanar AND on the
                # same side of (u, v).
                cos_angle = (
                    cn[0] * pn[0] + cn[1] * pn[1] + cn[2] * pn[2]
                ) / (cn_len * pn_len)
                if cos_angle > 0.999:
                    return None

    def _try_remap(reuse_existing: bool):
        local_map: dict[int, int] = {}
        new_pts: list = []
        base_idx = len(points)
        if reuse_existing:
            for v in cand_verts:
                if v in seam_remap:
                    local_map[v] = seam_remap[v]
        for v in over_verts:
            if v not in local_map:
                local_map[v] = base_idx + len(new_pts)
                new_pts.append(points[v])
        remapped = [
            (local_map.get(a, a), local_map.get(b, b), local_map.get(c, c))
            for a, b, c in candidate
        ]
        if any(len({a, b, c}) != 3 for a, b, c in remapped):
            return None
        if not guard.admit(remapped):
            return None
        return remapped, local_map, new_pts

    attempt = _try_remap(reuse_existing=True)
    if attempt is None:
        attempt = _try_remap(reuse_existing=False)
    if attempt is None:
        return None
    remapped, local_map, new_pts = attempt
    points.extend(new_pts)
    extra_points.extend(new_pts)
    for v in over_verts:
        seam_remap[v] = local_map[v]
    if seam_shell_verts is not None:
        seam_shell_verts.update(local_seam_shell_verts)
    return remapped


def _triangulate(
    elements,
    records,
    extended=(),
    seam_area=None,
    relist_skip=False,
    *,
    track_faces=False,
    tracker=None,
):
    """Triangles under the identity mapping (strip/polygon semantics).

    Loop references are 0-based element indices; triangles index the
    WRITTEN points (the exported vertex list), so referenced elements
    are remapped through the written rank.  Loops referencing skip
    slots (curve entries — their coordinates live in the curve records,
    U4) are evaluated per loop by the dup-pin weld
    (:func:`_e0b_dup_pin`, 2026-11-18): a loop that is fully pinnable and
    battery-supported (its record carries no normal, or the dup-pinned
    coordinates are coplanar at :data:`PLANE_TOL`) and mesh-safe (its
    triangles keep the assembled mesh manifold, no degenerate emission)
    exports with its skip
    slots welded to the written vertex of the immediately preceding
    written element (no new vertices); every other loop stays dropped
    under the conservative rule, which names the gap instead of guessing
    coordinates.  The decision is per loop — it never depends on the
    store's primary mesh being empty, and the incremental edge-use guard
    is the topology check the coplanarity battery cannot make.  Strip
    triangles (0x42/0x49/0x4a) skip the degenerate ones (repeated
    coordinates or exactly-zero cross product, G3 F7); polygon fans
    (0x4c) skip repeated coordinates.  The 0x49 triangle-list family is
    admitted on these exact terms (2026-11-18): its own pinned reader
    (no count table, u16be refs, n == 3*ty) feeds the same per-loop
    emission, so a skip-bearing 0x49 loop faces the same weld battery
    and manifold guard as every other marker.

    ``extended`` carries the extended-header records
    (:class:`ExtendedFacetRecord`, 2026-11-18): their ``ty`` independent
    triangles first (each is one triangle, not a loop — the loop counters
    exclude them), then the loops the counts delimit — the first
    ``strips`` loops under the 0x42 strip law, the last ``polygons``
    loops under the 0x4c fan law. The family's geometry was the one
    emission outside a structural check (the 2026-11-18 review: 9 carrier
    parts flipped to not-manifold), so each record is emitted ONLY when
    its triangles keep the assembled mesh manifold (:func:`_mesh_safe` —
    the same lever as the weld) and its emission carries no degenerate
    triangle (the G3 F7 skip convention makes any degenerate emission an
    L2 failure). A record failing either test is declined as a whole,
    counted in ``extended_declined``, and its skip-bearing loops stay
    dropped; skip-slot references of an accepted record follow the same
    conservative curve-entry rule as the short records.

    The primary-loop seam (2026-11-18, #34): each short record's loop is
    emitted behind the same incremental guard, made fidelity-neutral by
    an area rule — a loop the guard refuses is dropped only when its
    area is <= :data:`PRIMARY_LOOP_AREA_REL` (1%) of ``seam_area``, the
    store-level assembled mesh's area (a sliver over-using an edge); a
    larger over-use is kept exactly as before (never drop real surface),
    counted in ``primary_loop_kept``.  ``seam_area=None`` disables the
    seam — the registry pass :func:`decode_composite_store` runs first to
    measure the store's area (the guard is order-independent and
    per-rep stores compare against the whole part, not one rep).  A kept
    over-use's edges are folded in, so later loops see the same
    over-used histogram today's unguarded emission produced.  The
    skipped slivers are counted in ``primary_loop_skips``; the two
    counters and the warning classes ``primary-loop-manifold-skip`` /
    ``primary-loop-manifold-kept`` name both outcomes
    (docs/evidence/2026-11-18-primary-emit-seam.md).

    Returns ``(triangles, degenerate, stats)`` where ``stats`` carries
    the loop counters for the summary's composite block (plus the
    ``dup_pin`` block exactly when at least one dropped loop was
    evaluated; consumers pop it before assembling ``info``, offset it
    per rep and merge the welded loops; the two primary-seam counters
    ride ``stats`` and are summed per rep by the multi-rep paths).
    """
    written_rank: dict[int, int] = {}
    skips: set[int] = set()
    points = []
    add_point = points.append
    for i, (_v, pt) in enumerate(elements):
        if pt is None:
            skips.add(i)
        else:
            written_rank[i] = len(points)
            add_point(pt)
    orig_point_count = len(points)
    ext_seam_remap: dict[int, int] = {}
    ext_extra_points: list = []
    if track_faces and tracker is None:
        tracker = _FaceTracker()
    tri_face_ids: list[int] = []

    triangles = []
    degenerate = 0
    loops_exported = 0
    loops_curve_entry = 0
    extended_triangles = 0
    primary_skips = 0
    primary_kept = 0
    guard = EdgeGuard()
    dropped = []
    # The re-listed-keep skip (Fase 3 L1, #70): with ``relist_skip`` a
    # refused loop above the sliver bound is SKIPPED at decision time
    # (the S5 seam-max world, manifold 20/20) instead of kept, and its
    # triangles are recorded so the store-level gate can verify the
    # vertex-coverage criterion before adopting the emission.
    kept_tris: list = []
    kept_loops = 0
    relist_forced = 0
    repeated_vertex_filtered = 0

    def emit(kind, normal, loop, count_loop=True, rec_id=None):
        nonlocal degenerate, loops_exported, loops_curve_entry
        nonlocal primary_skips, primary_kept, kept_loops, relist_forced
        nonlocal repeated_vertex_filtered
        if not loop:
            return
        if not skips.isdisjoint(loop):
            loops_curve_entry += 1
            dropped.append(
                (kind, normal, loop, rec_id) if track_faces else (kind, normal, loop)
            )
            return
        if count_loop:
            loops_exported += 1
        idxs = [written_rank[r] for r in loop]
        tris, deg, rep = _loop_triangles_classified(kind, idxs, points)
        degenerate += deg
        repeated_vertex_filtered += rep
        # The primary-loop seam (2026-11-18, #34): the same incremental
        # manifold guard the weld and the extended family use, made
        # fidelity-neutral by the area rule — a refused loop is dropped
        # only when it is <= PRIMARY_LOOP_AREA_REL of the store mesh's
        # area (a sliver over-using an edge); a larger over-use is real
        # surface and is kept as before, counted and named.  The area is
        # only needed on the refused arm (the guard admits most loops),
        # so it is computed there instead of for every loop.
        if not guard.admit(tris):
            if (
                seam_area is not None
                and loop_area(tris, points) <= PRIMARY_LOOP_AREA_REL * seam_area
            ):
                primary_skips += 1
                return
            if relist_skip:
                relist_forced += 1
                kept_loops += 1
                kept_tris.extend(tris)
                return
            primary_kept += 1
            guard.fold(tris)
        triangles.extend(tris)
        if track_faces:
            tri_face_ids.extend([rec_id] * len(tris))

    for _off, mk, normal, counts, refs, _w in records:
        if mk not in EXPORTED_SHORT_MARKERS:
            continue
        rec_id = tracker.new_face(mk, _off, normal) if track_faces else None
        o = 0
        for c in counts:
            emit(mk, normal, refs[o : o + c], rec_id=rec_id)
            o += c

    extended_declined = 0
    extended_filtered = 0
    ext_orig_point_count = len(points)
    ext_snap_tris = len(triangles)
    ext_snap_fids = len(tri_face_ids)
    ext_snap_dropped = len(dropped)
    ext_snap_loops_exported = loops_exported
    ext_snap_loops_curve_entry = loops_curve_entry
    ext_snap_extended_triangles = extended_triangles
    ext_snap_guard_uses = dict(guard.uses) if extended else None
    ext_snap_tracker_next = tracker._next if (extended and track_faces) else None
    ext_seam_shell_verts: set[int] = set()

    for allow_ext_seam_split in (True, False):
        for rec in extended:
            rec_id = (
                tracker.new_face(rec.marker, rec.offset, rec.normal)
                if track_faces
                else None
            )
            rec_triangles = []
            rec_degenerate = 0
            rec_loops = 0
            rec_dropped = []
            for j in range(0, 3 * rec.triangles, 3):
                loop = rec.refs[j : j + 3]
                if not skips.isdisjoint(loop):
                    rec_dropped.append(
                        (0x42, rec.normal, loop, rec_id)
                        if track_faces
                        else (0x42, rec.normal, loop)
                    )
                    continue
                idxs = [written_rank[r] for r in loop]
                tris, deg = _loop_triangles(0x42, idxs, points)
                rec_triangles += tris
                rec_degenerate += deg
            o = 3 * rec.triangles
            for index, c in enumerate(rec.counts):
                loop = rec.refs[o : o + c]
                o += c
                if not loop:
                    continue
                kind = 0x42 if index < rec.strips else 0x4C
                if not skips.isdisjoint(loop):
                    rec_dropped.append(
                        (kind, rec.normal, loop, rec_id)
                        if track_faces
                        else (kind, rec.normal, loop)
                    )
                    continue
                idxs = [written_rank[r] for r in loop]
                tris, deg = _loop_triangles(kind, idxs, points)
                rec_triangles += tris
                rec_degenerate += deg
                rec_loops += 1
            if rec_degenerate == 0:
                # The committed law verbatim: the valid remainder (possibly
                # EMPTY — an all-skip-bearing record contributes nothing
                # itself but its dropped loops stay weld candidates) passes
                # the incremental guard.
                accepted = False
                if allow_ext_seam_split and ext_seam_remap and rec_triangles:
                    mapped = _remap_split_shell_loop(
                        rec_triangles, ext_seam_remap, ext_seam_shell_verts
                    )
                    if mapped is not None and guard.admit(mapped):
                        rec_triangles, accepted = mapped, True
                if not accepted:
                    accepted = guard.admit(rec_triangles)
            else:
                # The member-filter law (2026-11-21, the Audi R8
                # forensics): the record's degenerate member emission is
                # FILTERED and named (extended_members_filtered) instead of
                # declining the record whole — the valid siblings still
                # emit behind the same incremental guard, and the skips
                # never count as degenerate (the L2 gate's
                # degenerate-triangle rate must stay 0).  A record whose
                # valid remainder is empty or pushes an edge past two uses
                # is declined as a whole exactly as before.
                extended_filtered += rec_degenerate
                accepted = False
                if allow_ext_seam_split and ext_seam_remap and rec_triangles:
                    mapped = _remap_split_shell_loop(
                        rec_triangles, ext_seam_remap, ext_seam_shell_verts
                    )
                    if mapped is not None and guard.admit(mapped):
                        rec_triangles, accepted = mapped, True
                if not accepted:
                    accepted = bool(rec_triangles) and guard.admit(rec_triangles)
            if not accepted and rec.normal is None:
                rest = _without_shared_folds(
                    guard,
                    [(triangles, tri_face_ids if track_faces else None)],
                    rec_triangles,
                )
                if rest is not None:
                    rec_triangles, accepted = rest, True
            if not accepted and rec_triangles and allow_ext_seam_split:
                rest = _split_tangent_seam(
                    guard,
                    points,
                    ext_extra_points,
                    [(triangles, tri_face_ids if track_faces else None)],
                    rec_triangles,
                    ext_seam_remap,
                    seam_shell_verts=ext_seam_shell_verts,
                )
                if rest is not None:
                    rec_triangles, accepted = rest, True
            if accepted:
                triangles += rec_triangles
                if track_faces:
                    tri_face_ids.extend([rec_id] * len(rec_triangles))
                loops_exported += rec_loops
                loops_curve_entry += len(rec_dropped)
                dropped += rec_dropped
                extended_triangles += len(rec_triangles)
            else:
                extended_declined += 1
                loops_curve_entry += len(rec_dropped)
        if not allow_ext_seam_split or not ext_extra_points:
            break
        if _seam_split_components_closed(triangles, ext_orig_point_count):
            break
        # Roll back unclosed seam splits so no stray open patch enters the mesh.
        del points[ext_orig_point_count:]
        ext_extra_points.clear()
        ext_seam_remap.clear()
        ext_seam_shell_verts.clear()
        del triangles[ext_snap_tris:]
        if track_faces:
            del tri_face_ids[ext_snap_fids:]
            assert ext_snap_tracker_next is not None
            for fid in range(ext_snap_tracker_next, tracker._next):
                tracker.meta.pop(fid, None)
            tracker._next = ext_snap_tracker_next
        del dropped[ext_snap_dropped:]
        loops_exported = ext_snap_loops_exported
        loops_curve_entry = ext_snap_loops_curve_entry
        extended_triangles = ext_snap_extended_triangles
        extended_declined = 0
        extended_filtered = 0
        assert ext_snap_guard_uses is not None
        guard.uses.clear()
        guard.uses.update(ext_snap_guard_uses)

    # The T3 relaxed families (#61): a SECOND pass over the same records,
    # so the base pass's outcome is bit-identical to the pre-T3 behavior
    # (the relaxed loops never touch the base pass's edge budget).  Each
    # relaxed loop enters only under the STRICT mesh guard — no
    # seam-area exception — so every fold keeps every edge at <= 2 uses
    # and a base-manifold mesh stays manifold by construction.
    relaxed_accepted = 0
    relaxed_declined = 0
    for _off, mk, normal, counts, refs, _w in records:
        if mk not in RELAXED_SHORT_MARKERS:
            continue
        rec_id = tracker.new_face(mk, _off, normal) if track_faces else None
        o = 0
        for c in counts:
            loop = refs[o:o + c]
            o += c
            if not loop:
                continue
            # Unified 4-bit bitmask: 0x44 (0100) is closed polygon fan (0x4C
            # without normal), 0x41 (0001) is triangle list (3-ref loops).
            kind = 0x4C if mk == 0x44 else 0x42
            if not skips.isdisjoint(loop):
                loops_curve_entry += 1
                dropped.append(
                    (kind, normal, loop, rec_id)
                    if track_faces
                    else (kind, normal, loop)
                )
                continue
            loops_exported += 1
            idxs = [written_rank[r] for r in loop]
            tris, deg = _loop_triangles(kind, idxs, points)
            if deg:
                # The extended-family precondition: a loop carrying a
                # degenerate emission is declined WHOLE and its skip is
                # never counted — the L2 law treats any skipped
                # degenerate as anomalous (G3 F7 rate 0 on clean stores),
                # so the corpus invariant degenerate_triangle_count == 0
                # on passing parts is preserved by construction.
                relaxed_declined += 1
                continue
            if guard.admit(tris):
                triangles.extend(tris)
                if track_faces:
                    tri_face_ids.extend([rec_id] * len(tris))
                # (the fold already happened inside :meth:`EdgeGuard.
                # admit`'s accept arm; the T3 commit's extra fold here
                # double-counted every accepted relaxed loop's edges,
                # over-refusing later relaxed loops on the same
                # histogram — a Python-twin-only bug the port never
                # copied; surfaced by the Dodge store's relaxed loops,
                # Fase 3 L2 #72)
                relaxed_accepted += 1
            else:
                relaxed_declined += 1

    stats = {
        "loops_exported": loops_exported,
        "loops_curve_entry": loops_curve_entry,
    }
    if repeated_vertex_filtered:
        stats["repeated_vertex_filtered"] = repeated_vertex_filtered
    if primary_skips:
        stats["primary_loop_skips"] = primary_skips
    if primary_kept:
        stats["primary_loop_kept"] = primary_kept
    if kept_tris:
        stats["kept_loop_tris"] = kept_tris
        stats["kept_loop_count"] = kept_loops
        stats["relist_forced"] = relist_forced
    if extended:
        stats["extended_triangles"] = extended_triangles
        stats["extended_declined"] = extended_declined
        if extended_filtered:
            stats["extended_members_filtered"] = extended_filtered
    if relaxed_accepted or relaxed_declined:
        stats["relaxed_loops_accepted"] = relaxed_accepted
        stats["relaxed_loops_declined"] = relaxed_declined
    if dropped:
        if track_faces:
            dp = _e0b_dup_pin(
                elements,
                points,
                written_rank,
                dropped,
                triangles,
                track_faces=True,
                face_ids=tri_face_ids,
            )
        else:
            # The default call stays exactly the historical one (its
            # signature is what wrappers/spies monkeypatch).
            dp = _e0b_dup_pin(elements, points, written_rank, dropped, triangles)
        stats["dup_pin"] = dp
        if dp["split_skips"]:
            stats["dup_pin_split_skips"] = dp["split_skips"]
    if len(points) > orig_point_count:
        stats["_extra_points"] = points[orig_point_count:]
    if track_faces:
        stats["_tri_face_ids"] = tri_face_ids
        stats["_face_meta"] = tracker.meta
    return triangles, degenerate, stats


# --- stage 15: the unordered-triangle dedup law (the stage-14 review
# F1 family, owner-authorized 2026-11-13, #34) ---------------------------
#
# The mechanism (review F1, byte-verified): the same three ELEMENT
# indices emitted twice — from two different records 13-42 B apart in
# the same rep (6 corpus stores), from two loops of one record
# (b912cbef, ef61cfc2), or from two records in the same order
# (1d256d12, the ordered case the stage-14 child's detector saw) — the
# writer re-listed the facet; territory overlap 0 (two parses never).
# The second copy's winding is opposite (the plane normals are exact
# opposites), so the pair over-uses nothing TOGETHER — each shared edge
# is used once per copy — but every edge shared with the surrounding
# mesh counts the extra use, and the corpus stores' over-edges resolve
# when the later copy is dropped.
#
# The identity is COORDINATE identity (2026-11-18, #34): two triangles
# are the same facet when their three VERTEX POSITIONS are identical as
# an unordered triple.  An index triple is only a same-rep spelling —
# the per-rep decomposition keeps each rep's element space disjoint, so
# a rep that re-lists an earlier rep's facet necessarily writes
# DIFFERENT indices for it, and an index-keyed pass cannot see that
# copy at all (545707b9: 67 index duplicates in one rep plus 451
# coordinate duplicates re-listed by a later rep — the index pass
# declines, 212 over-edges stay; docs/evidence/
# 2026-11-18-coordinate-duplicate-dedup.md).  Coordinate identity is
# also what makes the drop AREA-PRESERVING by construction: the area of
# a triangle is a pure function of its three vertex positions, so a
# dropped copy can never remove surface the kept copy does not already
# carry (the same three points, one copy).
#
# The keeper is the copy from the EARLIEST emission unit: the rep-space
# rank of its first vertex (``space_offsets`` — ties by list order).  A
# rep's welded loops (stage-10 dup-pin) carry that rep's point base, so
# they belong to that rep's unit even though they are appended after
# every rep's primary loops; the earlier rep's listing therefore always
# wins over a later rep's re-listing.  Emission ORDER alone is not the
# rule: the welded triangles are appended last, so ordering by position
# would hand a re-listed facet to the later rep and leave the earlier
# rep's mesh split (545707b9 measures exactly that: position-order
# keeps 329 of the later rep's copies and the mesh stays not-manifold).
#
# Fail-closed fire gate (the law applies ONLY where it resolves the
# store's over-use — the stage-14 measured yield is 8 dev full-gate
# flips + b912cbef's fail-class change): the emitted mesh must be NOT
# manifold (an over-use) AND the deduplicated list must be manifold.
# A manifold (passing) store is never touched — its row must not
# change; a not-manifold store whose duplicates do NOT resolve the
# over-use keeps its exact emitted triangles (the L2 gate names
# not-manifold) and the declined dedup is named on the summary.
# Degenerate triangles never enter the list (skipped at emission and
# counted separately — b912cbef's 3 pre-existing skips are a SEPARATE
# gate check); a repeated-index triple is never deduped regardless.
# ``space_offsets`` empty means one index space (the single-rep paths):
# every copy ranks equal and list order decides.


def _apply_unordered_dedup(triangles, info, points=None, space_offsets=()):
    """The unordered-triangle dedup at one store's assembled mesh.

    Two triangles are the same facet when their vertex COORDINATES are
    identical as an unordered triple (``points`` is the store's written
    point list, the coordinates the triangles index); the later
    emission unit's copy is dropped, so an earlier rep's listing keeps
    the facet and a later rep that re-lists it loses the copy.  The
    drop is area-preserving by construction: identical coordinates mean
    identical triangle area, and exactly one copy of the facet survives.
    With ``points=None`` the index triple is the key (the same headline
    behavior inside one index space).

    Returns the triangle list to export — unchanged unless the law
    fires — and records the outcome on ``info``:
    ``unordered_dedup_dropped`` (fired: N later duplicate copies
    dropped, the mesh is manifold) or ``unordered_dedup_declined``
    (fired and declined: N duplicates found, removal leaves the mesh
    not-manifold, the emitted list is kept verbatim).  Both keys are
    additive (consumers ignore unknown properties).
    """
    if len(triangles) < 2 or mesh.mesh_stats(list(triangles)).manifold:
        return triangles
    starts = tuple(space_offsets)
    keyed: list[tuple | None] = []
    best: dict[tuple, tuple[int, int]] = {}
    for pos, tri in enumerate(triangles):
        if tri[0] == tri[1] or tri[1] == tri[2] or tri[0] == tri[2]:
            keyed.append(None)  # degenerate-shaped: never deduped
            continue
        if points is None:
            key = tuple(sorted(tri))
        else:
            key = tuple(sorted(points[i] for i in tri))
        rank = bisect.bisect_right(starts, min(tri)) - 1 if starts else 0
        keyed.append(key)
        incumbent = best.get(key)
        if incumbent is None or (rank, pos) < incumbent:
            best[key] = (rank, pos)
    keep = {pos for _rank, pos in best.values()}
    kept_positions = [
        pos for pos, tri in enumerate(triangles)
        if keyed[pos] is None or pos in keep
    ]
    kept = [triangles[pos] for pos in kept_positions]
    dropped = len(triangles) - len(kept)
    if not dropped:
        return triangles
    if mesh.mesh_stats(kept).manifold:
        info["unordered_dedup_dropped"] = dropped
        face_ids = info.get("_tri_face_ids")
        if face_ids is not None:
            # Keep the parallel face-id array aligned with the kept
            # triangles (the dropped duplicate copies lose their ids).
            info["_tri_face_ids"] = [face_ids[pos] for pos in kept_positions]
        return kept
    # The duplicates do not explain the over-use (fins/coplanar residue
    # alongside): fail-closed — keep the emitted list, name the gap.
    info["unordered_dedup_declined"] = dropped
    return triangles


def _region_decode_with_extent(payload, element_count):
    """decode_region with the stage-8 extent recovery on walk failure.

    The multi-region node scan's second chance (W10, 2026-11-22): a
    token node whose region opens with >= 16 full-write slots carries
    a 2-bit table whose leading bytes form whole zero groups, so the
    committed layout skip overshoots INTO the table and the primary
    walk fails (stage-8 artifact 2, the 221df959 shape).  The
    committed extent law (:func:`_table_decode_extents`) recovers the
    unique walk-exact extent — the same law the mixedwrite path runs;
    no new candidate, no re-ordered guess.  Measured on the Submarino:
    the ntu quartet's 12 period nodes per part decode at extent 1 (32
    leading full-write slots = 8 zero table bytes) and their
    per-period reading resolves the store (4 not-manifold -> pass,
    docs/evidence/marathon/w10-progress.md).

    Fail-closed: no zero block at the counts end, zero or several
    walk-exact extents, and the node stays declined (the original
    walk failure re-raised).
    """
    try:
        return decode_region(payload, element_count)
    except ExportError:
        tok = payload.find(LIST_TOKEN)
        if tok < 0:
            raise
        _c1, q = read_count(payload, tok + 5)
        _c2, q = read_count(payload, q)
        td = _table_decode_extents(payload, element_count, q)
        if td is None or td[0] == "ambiguous":
            raise
        _e, elements, _skips, region_end, write_count = td
        return elements, {
            "table_bytes": (element_count + 3) // 4,
            "write_count": write_count,
            "region_bytes": 4 * write_count,
            "walk_end": region_end,
            "extent": _e,
        }


def _container_decode(payload, element_count):
    """The head-record container's own reading (W17, 2026-11-22).

    The W10 negative's ``00 00 00 01`` family: token nodes whose region
    fails the table walk carry, at the counts end, the 4 bytes
    ``00 00 00 01`` and then the node's OWN point region as ``c1`` RAW
    f32 triples (no zero block, no 2-bit table, no P1g write count —
    the second layout family the U3-era probes named).  Byte evidence
    (4 local instances, probe
    ``scripts/triage/probe_w17_container_scan.py``): spoke (c1=12,
    payload 28,042 B), Clocke-pf-Spl (c1=146), ntu-57YL (c1=156),
    acc-Cont-Lft (c1=256, counts escaped) — every window decodes at
    nice-rate 1.000 under the walk's own finite/plausible predicate,
    and the facet records AFTER the window (the W10 head-record family)
    parse under the committed record laws against the container's OWN
    c1 and triangulate manifold with 0 degenerate emissions (the
    ntu-57YL container is closed and oriented: 312 triangles, boundary
    0).

    Fail-closed: no ``00 00 00 01`` at the counts end, a window that
    overruns the payload, or one implausible coordinate — the node
    stays declined (``None``).  The bytes between the window and the
    first record (the container's middle: edge/curve-side data, undec-
    oded) are skipped by the record parsers' own header scan — the
    same skip the single-rep reading's record window runs — and the
    adoption gate (merged manifold + 0 degenerate) is what makes the
    reading safe to attempt, not the middle's silence.

    Returns ``(elements, info)`` with ``info["container"]`` and
    ``info["container_window_end"]`` (the point window's payload-
    relative end — where the container's own records parse from), or
    ``None``.
    """
    counts_end = _token_counts_end(payload)
    if counts_end is None:
        return None
    if payload[counts_end : counts_end + 4] != b"\x00\x00\x00\x01":
        return None
    start = counts_end + 4
    end = start + 12 * element_count
    if end > len(payload):
        return None
    elements = []
    for k in range(element_count):
        x = _f32(payload, start + 12 * k)
        y = _f32(payload, start + 12 * k + 4)
        z = _f32(payload, start + 12 * k + 8)
        if not _nice(x) or not _nice(y) or not _nice(z):
            return None
        elements.append((3, (x, y, z)))
    return elements, {
        "table_bytes": 0,
        "write_count": 3 * element_count,
        "region_bytes": 12 * element_count,
        # The container's own territory beyond its payload is empty:
        # its records live INSIDE the payload, from the window end on
        # (the rep loop parses them from ``container_window_end``).
        "walk_end": len(payload),
        "container": True,
        "container_window_end": end,
    }


def _decode_multiregion(data, lo: int, hi: int, track_faces=False):
    """The multi-region second-chance reading (W1-B, 2026-11-22).

    The single-rep reading resolves EVERY record of the body against the
    FIRST token node's region (:func:`find_list_node` — the largest
    payload).  On a multi-period body that misresolves every period
    after the first: each period carries its OWN token node with its OWN
    element region, and the periods' records share one byte topology, so
    the misresolved facets are identical index triples over the wrong
    vertices.  Byte evidence (MB-Frames-middle-centr-YL): 50 walk-exact
    token nodes (payloads 7,803 B, elem_decl 658/676/679/682), the
    k-th node's first written point at x = 1646.04 + 120k — a row of
    frame panels; the single-rep reading exports 40,893 triangles of
    which 38,873 are unordered duplicates (the dedup declines: the
    unique mesh still carries 368 over-edges); the multi-region reading
    merges 50 reps (each manifold) into 33,925 points / 50,423
    triangles / 0 degenerate / manifold / 0 over-edges.  Census: 553 of
    757 snapshot parts carry >= 2 walk-exact nodes; 270 of them PASS L2
    through the single-rep reading and are never touched (this route
    fires only on the still-not-manifold residue); 251 of the 296
    failing multi-node parts resolve under this reading (237
    not-manifold + 14 degenerate-triangles), with 0 out-of-bounds reps
    (docs/evidence/marathon/w1b-progress.md).

    The law, fail-closed at every step:

    1. every token node in [lo, hi) decodes walk-exact under the
       committed table law (:func:`decode_region`), with the stage-8
       extent recovery on the leading-zero-table overshoot
       (:func:`_region_decode_with_extent` — the same committed law
       the mixedwrite path runs, named per rep in
       ``multiregion_extent_reps``); fewer than 2 such nodes is not
       the family;
    2. rep k = node k's territory ``[region_end_k, node k+1)``: its
       records parse under the SAME committed record laws (the width
       vote, the extended family) against node k's OWN element space;
    3. every gated reference of every rep resolves in-bounds (the #66
       post-vote gate per rep) — one OOB rep declines the whole
       reading;
    4. no surviving record may precede node 0's region end (the head
       window must parse to zero records — a record there would be
       dropped by the per-rep attribution, and surface must never
       silently vanish);
    5. the merged mesh is adopted ONLY when it is manifold and carries
       zero degenerate emissions (the L2 checks) and non-empty — the
       caller enforces this and keeps the single-rep emission
       byte-for-byte otherwise;
    6. on a merged mesh the strict reading does NOT resolve, the
       per-rep seam second chance (W10, 2026-11-22) re-emits every rep
       with the primary-loop seam armed at :data:`PRIMARY_LOOP_AREA_REL`
       of the MERGED mesh's area — the store-level law's reference
       semantics (a rep-local sliver is compared against the whole
       part, not one rep; #34's docstring) — and stands ONLY where the
       armed reading is itself manifold and degenerate-free; any other
       outcome keeps the strict (seam-off) emission byte-for-byte.
       Measured precedent: 138 of the 270 multi-node corpus passers
       carry seam sliver drops (docs/evidence/marathon/w10-progress.md).
    7. the ``00 00 00 01`` container second chance (W17, 2026-11-22):
       a walk-FAILING token node whose counts end carries
       ``00 00 00 01`` decodes as its own rep — ``c1`` raw f32
       triples, its records parsed from inside its payload against
       its OWN c1 (:func:`_container_decode`; W10's head-record
       negative: LS-Valv-75's three 0x4A records live inside the
       failing nodes' payloads, and prepending them to rep 0 was the
       misattribution that emitted 11 degenerates).  The head guard's
       law is unchanged outside container payloads; the merged mesh
       gate (law 5) is what adopts.

    Returns ``(status, result, failure)``: ``'ok'`` with ``result`` =
    ``(points, triangles, degenerate, info, space_offsets)``;
    ``'family-declined'`` with the specific fail-closed gap in
    ``failure``; ``'not-family'`` — fewer than 2 walk-exact nodes, the
    single-rep reading is the law there and no decline is named (the
    not-manifold warning already carries the store's failure).
    """
    scanned = _scan_token_nodes(data, lo, hi)
    nodes = []
    extent_reps = 0
    container_reps = 0
    for npos, payload, c1, _c2 in scanned:
        try:
            elements, rinfo = _region_decode_with_extent(payload, c1)
        except ExportError:
            # The W17 container second chance: a walk-FAILING node may
            # be the ``00 00 00 01`` container family — its own raw
            # triple region plus the head records (W10's negative).
            # A node no law decodes stays skipped, as before.
            cont = _container_decode(payload, c1)
            if cont is None:
                continue
            elements, rinfo = cont
            container_reps += 1
        if "extent" in rinfo:
            extent_reps += 1
        nodes.append((npos, payload, c1, elements, rinfo))
    if len(nodes) < 2:
        return "not-family", None, ""
    region_end_0 = nodes[0][0] + 4 + nodes[0][4]["walk_end"]
    if nodes[0][4].get("container"):
        # Node 0 IS a container rep: its records live inside its own
        # payload (attributed to it), so the head guard keeps its old
        # law only on the bytes BEFORE the node — the same bytes the
        # per-rep attribution would drop.
        head_recs, _n = parse_strip_records(data, lo, nodes[0][0] + 4, nodes[0][2])
    else:
        head_recs, _n = parse_strip_records(data, lo, region_end_0, nodes[0][2])
    if head_recs:
        return "family-declined", None, (
            f"{len(head_recs)} surviving record(s) precede node 0's "
            "region end: the per-rep attribution would drop them"
        )
    oob_failure = None

    def _decode_reps(seam_area):
        """One full per-rep emission: every rep's territory records
        triangulated against the rep's OWN element space, merged over
        the disjoint offsets.  ``seam_area`` arms the primary-loop seam
        per rep with the merged mesh's area reference (``None`` — the
        seam off, the W1-B reading)."""
        points: list = []
        triangles: list = []
        tri_face_ids: list[int] = []
        tracker = _FaceTracker() if track_faces else None
        degenerate = 0
        space_offsets: list[int] = []
        loop_stats: dict = {"loops_exported": 0, "loops_curve_entry": 0}
        skipped_markers: dict[int, int] = {}
        facet_candidates = 0
        facet_records = 0
        write_count = 0
        table_bytes = 0
        element_decl = 0
        curve_entries = 0
        node_bytes = 0
        ext_records = 0
        ext_triangles = 0
        ext_declined = 0
        ext_filtered = 0
        reps_dup_pin: list[tuple[int, dict]] = []
        reps = 0
        nonlocal oob_failure
        for k, (npos, payload, c1, elements, rinfo) in enumerate(nodes):
            region_end = npos + 4 + rinfo["walk_end"]
            t1 = nodes[k + 1][0] if k + 1 < len(nodes) else hi
            if rinfo.get("container"):
                # The container's records live INSIDE its payload, from
                # the raw triple window's end on (the middle bytes the
                # parsers skip over); its territory beyond the payload
                # end carries no records of its own.
                parse_lo = npos + 4 + rinfo["container_window_end"]
            else:
                parse_lo = region_end
            records, n_hdrs = parse_strip_records(
                data, parse_lo, t1, c1, elements
            )
            ext, ext_cands = parse_extended_facet_records(
                data,
                parse_lo,
                t1,
                c1,
                elements=elements,
                shipped_spans=_short_record_spans(data, parse_lo, t1, records),
            )
            all_refs = [
                r
                for _o, mk, _n, _ct, refs, _w in records
                if mk in GATED
                for r in refs
            ]
            all_refs += [r for rec in ext for r in rec.refs]
            oob = [r for r in all_refs if r >= c1]
            if oob:
                oob_failure = (
                    f"rep {k} (node at {npos}): {len(oob)} gated reference(s) "
                    f"leave the rep's element space ({max(oob)} >= elem_decl "
                    f"{c1}); the multi-region reading does not resolve"
                )
                return None
            tris, deg, stats_k = _triangulate(
                elements,
                records,
                extended=ext,
                seam_area=seam_area,
                track_faces=track_faces,
                tracker=tracker,
            )
            pts = [pt for _v, pt in elements if pt is not None]
            offset = len(points)
            extra_pts = stats_k.pop("_extra_points", ())
            dup_pin = stats_k.pop("dup_pin", None)
            points.extend(pts)
            if extra_pts:
                points.extend(extra_pts)
            triangles.extend(
                (a + offset, b + offset, c + offset) for a, b, c in tris
            )
            if track_faces:
                tri_face_ids += stats_k.pop("_tri_face_ids", [])
            degenerate += deg
            space_offsets.append(offset)
            reps += 1
            loop_stats["loops_exported"] += stats_k.pop("loops_exported", 0)
            loop_stats["loops_curve_entry"] += stats_k.pop("loops_curve_entry", 0)
            for _key in (
                "repeated_vertex_filtered",
                "primary_loop_skips",
                "primary_loop_kept",
                "relist_forced",
                "relaxed_loops_accepted",
                "relaxed_loops_declined",
            ):
                if _key in stats_k:
                    loop_stats[_key] = loop_stats.get(_key, 0) + stats_k.pop(_key)
            if dup_pin is not None and dup_pin.get("loops"):
                reps_dup_pin.append((offset, dup_pin))
            ext_records += len(ext)
            ext_triangles += stats_k.pop("extended_triangles", 0)
            ext_declined += stats_k.pop("extended_declined", 0)
            ext_filtered += stats_k.pop("extended_members_filtered", 0)
            facet_candidates += n_hdrs + ext_cands
            facet_records += len(records) + len(ext)
            write_count += rinfo["write_count"]
            table_bytes += rinfo["table_bytes"]
            element_decl += c1
            curve_entries += len(elements) - len(pts)
            node_bytes += len(payload)
            for _o, mk, _n, _c, _refs, _w in records:
                if mk not in EXPORTED_SHORT_MARKERS and mk not in RELAXED_SHORT_MARKERS:
                    skipped_markers[mk] = skipped_markers.get(mk, 0) + 1
        # The dup-pin weld merged per rep (the same merge the per-rep
        # path runs; a rep's welded loops carry that rep's point
        # offset).
        curve_entry_law = 0
        dup_pin_split = 0
        for base, c in reps_dup_pin:
            triangles += [
                (a + base, s + base, t + base) for a, s, t in c["triangles"]
            ]
            if track_faces:
                tri_face_ids += c.get("tri_face_ids", [])
            degenerate += c["degenerate"]
            dup_pin_split += c.get("split_skips", 0)
            loop_stats["loops_exported"] += c["loops"]
            loop_stats["loops_curve_entry"] -= c["loops"]
            curve_entry_law += c["loops"]
        if dup_pin_split:
            loop_stats["curve_entry_split_skips"] = dup_pin_split
        info = {
            "stage": "identity-multiregion",
            "element_decl": element_decl,
            "node_points": len(points),
            "curve_entries": curve_entries,
            "write_count": write_count,
            "table_bytes": table_bytes,
            "facet_candidates": facet_candidates,
            "facet_records": facet_records,
            "skipped_markers": skipped_markers,
            "node_bytes": node_bytes,
            "multiregion_reps": reps,
            **loop_stats,
        }
        if extent_reps:
            info["multiregion_extent_reps"] = extent_reps
        if container_reps:
            info["multiregion_container_reps"] = container_reps
        if ext_records:
            info["extended_header_records"] = ext_records
            info["extended_header_triangles"] = ext_triangles
            if ext_declined:
                info["extended_header_declined"] = ext_declined
            if ext_filtered:
                info["extended_members_filtered"] = ext_filtered
        if curve_entry_law:
            info["curve_entry_law"] = "e0b-dup-pin"
            info["loops_curve_entry_exported"] = curve_entry_law
        # The disjoint per-rep index spaces, in emission order (the
        # stage-15 dedup's keeper rule reads them at the assembled
        # mesh).
        info["_space_offsets"] = tuple(space_offsets)
        if track_faces:
            info["_tri_face_ids"] = tri_face_ids
            info["_face_meta"] = tracker.meta
        return (points, triangles, degenerate, info, tuple(space_offsets))

    def _adoptable(result):
        """The merged-mesh adoption gate, verbatim the caller's
        (non-empty, manifold, degenerate-free)."""
        if result is None:
            return False
        _points, triangles, degenerate, _info, _offsets = result
        if not triangles or degenerate:
            return False
        return mesh.mesh_stats(list(triangles)).manifold

    result = _decode_reps(None)
    if result is None:
        return "family-declined", None, oob_failure
    if not _adoptable(result):
        # The per-rep seam second chance (W10, 2026-11-22): the same
        # two-pass discipline the entry point's primary-emit seam runs
        # (2026-11-18, #34), with the store-level law's reference
        # semantics — the sliver is compared against the WHOLE merged
        # mesh's area, not one rep (the #34 docstring: "per-rep stores
        # compare against the whole part").  The precedent is measured,
        # not guessed: 138 of the 270 multi-node corpus passers carry
        # seam sliver drops (primary_loop_skips > 0) — passing siblings
        # with the same structure (docs/evidence/marathon/
        # w10-progress.md).  The armed reading stands ONLY where it
        # resolves the merged over-use (manifold + degenerate-free);
        # any other outcome keeps the seam-off emission byte-for-byte.
        merged_area = mesh_area(result[1], result[0])
        seam_result = _decode_reps(merged_area)
        if _adoptable(seam_result):
            result = seam_result
    return (
        "ok",
        result,
        "",
    )


def _extent_or_attribute(payload, element_count, poolv):
    """The dyn-30 single-rep layout recoveries on one payload, in order.

    Returns ``(elements, info)`` from the committed extent law
    (:func:`_region_decode_with_extent`) or the attribute-header law
    (:func:`_attribute_table_decode`), or ``None`` when neither covers
    the payload.  Both are fail-closed by construction.
    """
    try:
        elements, region_info = _region_decode_with_extent(payload, element_count)
        region_info.setdefault("stage", "identity-extent-recovery")
        return elements, region_info
    except ExportError:
        pass
    return _attribute_table_decode(payload, element_count, poolv)


def decode_composite_store(
    data,
    span,
    groups,
    kinds,
    allow_unrouted_elements=False,
    *,
    _seam_area=_SEAM_UNSET,
    _relist_skip=False,
    track_faces: bool = False,
):
    """Decode one composite store span under the identity law (stage 3d;
    per-rep decomposition added 2026-11-12 stage 5, #34).

    Returns ``(points, triangles, degenerate, info)`` where ``points``
    is the written point list in region order (the exported vertices)
    and ``triangles`` are index triples into it.  Raises
    :class:`ExportError` (``undecoded-variant``) with the specific gap
    when the law does not cover the store: no token-bearing list node
    (N1), a layout that does not fit the P1t law, a walk-exact failure
    (the U3-variant second layout family), non-finite coordinates, an
    unabsorbed pool with no per-rep reading either, facet references
    beyond the element space, or no exportable facet records' families
    at all.

    Stage-13 second-chance element-space route (2026-11-13, #34):
    ``allow_unrouted_elements`` skips ONLY the marker-routing check
    below.  It is set by ``export._export_store``'s clean-path failure
    points (the no-pool raise and the refs-beyond raise) for stores
    whose body carries a token-bearing list node: the stage-13 finding
    is that the element space beyond the pool IS the list node's point
    region — the composite structure without the ``01 02`` edge group
    / ``ff ..`` opener markers (docs/evidence/
    2026-11-13-stage13-elementspace.md sections 2-3) — so the routing
    predicate was the only blocker.  Every other gate (layout,
    walk-exact, absorption, per-rep, the M2b refs gate,
    triangulation) is unchanged; on any failure the caller re-raises
    the ORIGINAL clean-path error.

    Stage-5 per-rep decomposition (stage-4b law, 2026-11-11): when the
    single-rep reading fails the pool-absorption gate, the store body
    may be a SEQUENCE of reps — rep k = (the k-th ``01 06`` pool
    wrapper, the k-th walk-exact token-bearing list node, the strip
    records in that node's territory) — and the k-th pool re-lists
    verbatim (f32-exact, or within :data:`NOISE_REL` relative — the
    measured double-rounding noise) in the k-th rep's region.  The
    stage-3d "unabsorbed" family is the single-rep reading applied to
    multi-rep stores (docs/evidence/2026-11-11-per-rep-and-width-laws.md
    R1-R5).  Per rep: absorption, the M2b identity refs gate against
    the REP's element count, and triangulation of the rep's territory
    records; merged meshes concatenate the exported reps' written
    points (disjoint element spaces, so triangle indices offset per
    rep).  Fail-closed per rep: a rep whose pool does not absorb, or
    whose gated references leave its own element space, stays
    unexported with the reason named in ``info`` — no guessing.

    Stage-6 raw-array fallback (stage-4a law, 2026-11-12, #34): when
    the table walk fails with the walk-mismatch family signature, the
    payload may continue past the header as raw f32 triples
    (:func:`decode_raw_array`); a store it covers exports with stage
    ``identity-raw-array``, one it does not cover keeps the
    ``undecoded-variant`` classification with the triggering walk
    failure AND the raw gap both named.

    Stage-9 mixed-write composition (stage-8 laws, 2026-11-12, #34):
    when the raw-array law declines the store too, the per-rep
    decomposition runs over ALL token nodes on the FULL-body window
    (:func:`_decode_mixedwrite` — the zero-block extent candidates,
    the flat law's counts_end-pinned start, the diagonal absorption
    precondition with the sub-node route fail-closed); a store it
    covers exports with stage ``identity-mixedwrite-reps``, one it
    does not cover keeps ``undecoded-variant`` with the walk, raw AND
    composition gaps all named.

    Stage-10 dup-pin weld (2026-11-12, #34; PER LOOP from 2026-11-18,
    #34 — the surface-loss fix): on every exported path, a dropped
    curve-entry loop exports when it is fully pinnable (:func:`_e0b_dup_pin`
    — each skip slot welded to the written vertex of its immediately
    preceding written element, no new vertices), battery-supported
    (its record carries no normal, or the dup-pinned coordinates are
    coplanar at :data:`PLANE_TOL`) AND mesh-safe (its triangles contain
    no degenerate emission and keep the assembled mesh manifold — the
    incremental edge-use guard).  The decision is independent per
    loop and no longer depends on the store's primary mesh being empty;
    a refused or unpinnable loop keeps the conservative non-export rule
    and its warning without vetoing the others.  The U4-M mid law stays
    unsupported and is not implemented.

    Stage-15 unordered-triangle dedup law (2026-11-13, #34; the
    stage-14 review F1 family, owner-authorized; COORDINATE identity
    added 2026-11-18): a store whose ASSEMBLED MESH (the emission it
    actually exports, after the primary seam's decision) is NOT
    manifold and whose triangle list carries duplicate UNORDERED
    triples drops the later copies when — and only when — the
    deduplicated list is manifold (:func:`_apply_unordered_dedup`; a
    store whose duplicates do not resolve the over-use keeps its exact
    emitted triangles with the declined dedup named).  A duplicate is
    the same three vertex POSITIONS (a facet the writer re-listed from
    a second record/loop with opposite winding, or that a later rep
    re-listed in its own disjoint element space); an index triple alone
    only proves the same-rep case.  The drop is area-preserving by
    construction — identical coordinates mean identical triangle area,
    and exactly one copy of the facet survives.  The law runs once, at
    the entry (``decode_composite_store``), on every path — the mesh
    the store exports is the one the fire gate must see, and running it
    after the seam keeps the seam's committed surface trade untouched.
    The raw-array path carries the same gate (it triangulates records);
    measured corpus incidence 0.

    Primary-emit seam (2026-11-18, #34; docs/evidence/
    2026-11-18-primary-emit-seam.md): the short records' primary loops
    are the one emission that had no manifold guard.  The entry point
    runs the decode twice — a registry pass with the seam off measures
    the store mesh's area, then the guarded pass drops only the refused
    loops whose area is <= :data:`PRIMARY_LOOP_AREA_REL` (1%) of it,
    keeping every larger over-use as today.  The reference is the
    store-level area, so the rule is order-independent and a per-rep
    store's sliver is compared against the whole part (a duplicate loop
    can be 100% of its rep and 0.003% of the part).  The seam stands only
    when it RESOLVES the store's over-use: after the slivers are out the
    mesh must be manifold, otherwise the pre-seam emission is returned
    unchanged and the decline named (:func:`decode_composite_store`'s
    fire gate, the dedup law's discipline).
    """
    if _seam_area is _SEAM_UNSET:
        # The registry pass: decode with the seam off, measure the
        # assembled mesh's area, then re-decode with the seam armed.
        # Deterministic (same input, same walk); the cost is the one
        # extra triangulation of already-parsed records.
        try:
            points, triangles, degenerate, info = decode_composite_store(
                data,
                span,
                groups,
                kinds,
                allow_unrouted_elements=allow_unrouted_elements,
                _seam_area=None,
                track_faces=track_faces,
            )
        except ExportError:
            # Pool-less multi-region fallback (2026-11-24): stores whose
            # single-rep walk fails (e.g. no 01 06 pool + multi-node
            # CATProdCont stores such as BW-Door-Ade-YR, Cover-hatch-carg-trp-up,
            # MD-case Exhaust manifold-B4) still carry clean per-period
            # token nodes that _decode_multiregion resolves to closed
            # manifold solids. The fallback is pool-less by construction:
            # a store WITH pool groups is governed by the stage-5/8
            # pool-absorption law, whose fail-closed verdicts (unpinned
            # 05 08 01 residue) this reading must never override.
            # Fail-closed: adopted only when no pool groups, non-empty,
            # manifold, and degenerate-free; otherwise re-raise verbatim.
            if groups:
                raise
            mr_status, mr_result, _mr_failure = _decode_multiregion(
                data, span.body_lo, span.body_hi, track_faces=track_faces
            )
            if mr_status == "ok":
                mr_points, mr_triangles, mr_degenerate, mr_info, _mr_offsets = mr_result
                if (
                    mr_triangles
                    and mr_degenerate == 0
                    and mesh.mesh_stats(list(mr_triangles)).manifold
                ):
                    mr_info.pop("_space_offsets", None)
                    return mr_points, mr_triangles, mr_degenerate, mr_info
            raise
        base_offsets = info.pop("_space_offsets", ())
        area = mesh_area(triangles, points)
        seam_points, seam_triangles, seam_degenerate, seam_info = (
            decode_composite_store(
                data,
                span,
                groups,
                kinds,
                allow_unrouted_elements=allow_unrouted_elements,
                _seam_area=area,
                track_faces=track_faces,
            )
        )
        seam_offsets = seam_info.pop("_space_offsets", ())
        skipped = seam_info.get("primary_loop_skips", 0)
        if skipped and not mesh.mesh_stats(list(seam_triangles)).manifold:
            # The seam fires ONLY where it resolves the store's over-use
            # (the same fail-closed discipline as the dedup law): a
            # store whose mesh is still not manifold after the slivers
            # are out keeps its exact pre-seam emission — no surface is
            # lost for no L2 gain.  The decline is named.
            info["primary_loop_seam_declined"] = skipped
            if seam_info.get("primary_loop_kept"):
                info["primary_loop_kept"] = seam_info["primary_loop_kept"]
            offsets = base_offsets
        else:
            points, triangles, degenerate, info = (
                seam_points,
                seam_triangles,
                seam_degenerate,
                seam_info,
            )
            offsets = seam_offsets
        # Stage-15 unordered-triangle dedup (see _apply_unordered_dedup):
        # applied to the mesh the store ACTUALLY exports (the seam's
        # decision above is unchanged, so its committed surface trade
        # stands) — fires only on a not-manifold assembled mesh whose
        # duplicate unordered triples (COORDINATE identity across the
        # store's disjoint index spaces) resolve it, so a passing
        # store's mesh is never touched.
        triangles = _apply_unordered_dedup(triangles, info, points, offsets)
        # The re-listed-keep skip (Fase 3 L1, #70; the S5 root-cause
        # investigation): a kept primary loop is the NX->CATIA writer's
        # re-listed skin — the same facets the surviving mesh already
        # carries, re-triangulated with the other diagonal (invisible
        # to the coordinate dedup).  It runs AFTER the dedup (each law
        # sees the mesh the previous one actually exports; the dedup's
        # committed outcomes are unchanged) and ONLY on the
        # still-not-manifold residue: a third decode pass re-runs the
        # emission with the refused above-sliver loops SKIPPED AT
        # DECISION TIME (the S5 seam-max world), and its result is
        # adopted ONLY when the candidate mesh is manifold AND its
        # boundary-edge count does not grow against the chosen emission
        # AND every skipped loop's vertex coordinates survive in the
        # candidate (the skin signature; a unique-surface loop with its
        # own apex coordinates is declined) AND — L1.1 (#70, 2026-11-21)
        # — the candidate carries no more degenerate-triangle skips
        # than the chosen emission: 37 of the 117 parts L1 resolved
        # landed on ``degenerate-triangles`` because the adopted
        # candidate's triangulation skips degenerates the kept mesh
        # never produced, trading a named manifold failure for an L2
        # gate failure.  The condition returns them to their previous
        # (not-manifold) class without touching the 80 whose candidates
        # were degenerate-free.  Any failed condition keeps the previous
        # emission byte-for-byte — fail-closed,
        # PRIMARY_LOOP_AREA_REL untouched.  Measured on the submarine's
        # 357 kept-loop stores: restores manifold on the clean
        # stratified bucket without opening boundary edges (docs/
        # evidence/ phase-3 L1 note).  Kept by N-623 (#909, dyn-808):
        # the pass runs on 0 of the 1,381 Dev parts, so its only measured
        # population is that external snapshot; pinned by the fixture
        # ``geometry-composite-law-primary-keep-relist``.
        chosen_stats = mesh.mesh_stats(list(triangles))
        if not chosen_stats.manifold and (
            seam_info.get("primary_loop_kept") or info.get("primary_loop_kept")
        ):
            try:
                rel_points, rel_triangles, rel_degenerate, rel_info = (
                    decode_composite_store(
                        data,
                        span,
                        groups,
                        kinds,
                        allow_unrouted_elements=allow_unrouted_elements,
                        _seam_area=area,
                        _relist_skip=True,
                        track_faces=track_faces,
                    )
                )
            except ExportError:
                rel_info = None
            if rel_info is not None and rel_triangles:
                rel_kept = rel_info.pop("_kept_loop_tris", None)
                rel_info.pop("_kept_loop_count", None)
                rel_offsets = rel_info.pop("_space_offsets", ())
                cand_stats = mesh.mesh_stats(list(rel_triangles))
                surviving: set = set()
                for t in rel_triangles:
                    for i in t:
                        surviving.add(rel_points[i])
                covered = all(
                    rel_points[i] in surviving
                    for t in (rel_kept or ())
                    for i in t
                )
                adopted = (
                    cand_stats.manifold
                    and cand_stats.boundary_edges <= chosen_stats.boundary_edges
                    and covered
                    and rel_degenerate == 0
                )
                if adopted:
                    points, triangles, degenerate = (
                        rel_points,
                        rel_triangles,
                        rel_degenerate,
                    )
                    info, offsets = rel_info, rel_offsets
                    info["primary_loop_relist_skips"] = info.pop(
                        "relist_forced", 0
                    )
                    info["primary_loop_relist_boundary"] = (
                        f"{chosen_stats.boundary_edges}->"
                        f"{cand_stats.boundary_edges}"
                    )
        # The multi-region second chance (W1-B, 2026-11-22): the
        # still-not-manifold residue of a MULTI-PERIOD body is the
        # single-rep reading's misresolution (every period after the
        # first resolved against node 0's region — see
        # :func:`_decode_multiregion` for the byte evidence).  The route
        # fires ONLY here (a passing store's decode never reaches it, so
        # its PLY is byte-identical), re-reads the body per period, and
        # is adopted ONLY when the merged mesh is manifold, degenerate
        # and non-empty; any other outcome keeps the emission above
        # byte-for-byte, with the gap named.
        # Fires on the not-manifold residue and on a manifold reading
        # that still skips degenerate members: the unified 5/6-byte
        # records can leave 2 skipped slivers where the multiregion
        # reading is clean (MB-Torpedo-rail-Bow-YR), and adoption
        # already requires a manifold, degenerate-free merge.
        if triangles and (
            degenerate or not mesh.mesh_stats(list(triangles)).manifold
        ):
            mr_status, mr_result, mr_failure = _decode_multiregion(
                data, span.body_lo, span.body_hi, track_faces=track_faces
            )
            if mr_status == "family-declined":
                info["multiregion_declined"] = mr_failure
            elif mr_status == "ok":
                (
                    mr_points,
                    mr_triangles,
                    mr_degenerate,
                    mr_info,
                    mr_offsets,
                ) = mr_result
                mr_stats = mesh.mesh_stats(list(mr_triangles))
                if (
                    mr_triangles
                    and mr_stats.manifold
                    and mr_degenerate == 0
                ):
                    # The offsets travel in ``mr_offsets``; the private
                    # key must not reach the export summary (the port's
                    # info has no such field; N-621's fixture found it).
                    mr_info.pop("_space_offsets", None)
                    points, triangles, degenerate = (
                        mr_points,
                        mr_triangles,
                        mr_degenerate,
                    )
                    info, offsets = mr_info, mr_offsets
                else:
                    info["multiregion_declined"] = (
                        f"decoded {mr_info.get('multiregion_reps', 0)} "
                        "reps: the merged mesh is not adopted "
                        f"(manifold={mr_stats.manifold}, "
                        f"degenerate={mr_degenerate}, "
                        f"triangles={len(mr_triangles)})"
                    )
        return points, triangles, degenerate, info
    seam_area = _seam_area
    lo, hi = span.body_lo, span.body_hi
    if not allow_unrouted_elements and not any(
        k == b"\x01\x02" or k[:1] == b"\xff" for k in kinds
    ):
        raise ExportError(
            "undecoded-variant",
            "composite decode invoked on a store without composite markers",
        )
    poolv = [v for g in groups for v in g.vertices]
    hdrs = [m.start() for m in STRIP_RE.finditer(data, lo, hi)]
    node_hi = hdrs[0] if hdrs else hi
    ln = find_list_node(data, lo, node_hi)
    if ln is None:
        raise ExportError(
            "undecoded-variant",
            "composite store without a token-bearing list node "
            "(N1: 939/939 composite stores carry one)",
        )
    payload, elem_decl, _edge_bound = ln
    try:
        elements, region_info = decode_region(payload, elem_decl)
    except ExportError as exc:
        # Stage-6 (2026-11-12, #34): the walk-mismatch residue's
        # raw-array law runs ONLY where the table walk fails with the
        # census family signature (layout raise, or the probe-semantics
        # walk not ending at the declared region end).  A store the
        # table walk handles never reaches this branch; a walk-exact
        # store with junk coordinates is not the family (its own
        # failure is re-raised).
        raw_detail = reps_exc = None
        raw_cause = None
        if _walk_mismatch(payload, elem_decl) is not None:
            try:
                return _decode_raw_array(
                    data,
                    lo,
                    hi,
                    groups,
                    payload,
                    elem_decl,
                    seam_area=seam_area,
                    relist_skip=_relist_skip,
                    track_faces=track_faces,
                )
            except ExportError as raw_exc:
                raw_detail = raw_exc.detail
                raw_cause = raw_exc
            # Stage-9 (2026-11-12, #34): the stage-8 mixed-write
            # composition — the per-rep decomposition over ALL token nodes
            # on the FULL-body window (the stage-8 locator), each node
            # under the table/raw/flat laws (the zero-block extent
            # candidates; the flat law's counts_end-pinned start), runs
            # before the store fails closed.  The raw path above keeps
            # the stage-6 behavior (its 28 exports are byte-identical);
            # this path only sees stores the raw law declines.
            try:
                return _decode_mixedwrite(
                    data,
                    lo,
                    hi,
                    groups,
                    seam_area=seam_area,
                    relist_skip=_relist_skip,
                    track_faces=track_faces,
                )
            except ExportError as mixed_exc:
                reps_exc = mixed_exc
        # Stage-8 extent recovery (dyn-30): the committed extent law
        # (:func:`_table_decode_extents`) already runs on the multiregion
        # and mixedwrite paths; as the last single-rep second chance it
        # recovers stores whose zero block overshoots INTO a table that
        # starts with zero bytes (the shipped greedy skip is a lower
        # bound, not a terminator).  Runs after raw/mixedwrite so every
        # store those laws already export keeps its exact emission, and
        # also on the non-mismatch family (probe-exact but not walk-exact
        # under the coordinate gate) where no other second chance exists.
        # The bounded node payload is tried first; when it fails, the
        # full-body node (the same token node without the first-strip-
        # header cut) is the second window: on the TR-1700 residue the
        # first STRIP_RE match sits INSIDE the declared point region, so
        # the bounded payload cannot carry the region the extent law
        # recovers.  The full window is still gated by the same unique
        # walk-exact law, the refs gate and the manifold assembly.
        recovered = _extent_or_attribute(payload, elem_decl, poolv)
        if recovered is None and node_hi < hi:
            full = find_list_node(data, lo, hi)
            if full is not None and full[1] == elem_decl and full[0] != payload:
                payload = full[0]
                recovered = _extent_or_attribute(payload, elem_decl, poolv)
        if recovered is None:
            detail = exc.detail
            if raw_detail is not None:
                detail += (
                    f"; the stage-4a raw-array law does not cover the "
                    f"store either ({raw_detail})"
                )
            if reps_exc is not None:
                detail += (
                    f"; the stage-8 mixed-write per-rep composition "
                    f"does not export it either ({reps_exc.detail})"
                )
            raise ExportError("undecoded-variant", detail) from (
                reps_exc or raw_cause
            )
        elements, region_info = recovered
    points = [pt for _v, pt in elements if pt is not None]
    skip_slots = len(elements) - len(points)

    pool_set = set(poolv)
    missing = pool_set - set(points)
    if missing:
        # Stage-5 per-rep decomposition (stage-4b law): try the
        # sequence-of-reps reading before failing closed.
        return _decode_per_rep(
            data,
            lo,
            hi,
            groups,
            len(missing),
            len(pool_set),
            seam_area=seam_area,
            relist_skip=_relist_skip,
            track_faces=track_faces,
        )

    records, n_hdrs = parse_strip_records(
        data, lo, hi, elem_decl, elements=elements
    )
    # Refs are 0-based element indices: every gated family's references
    # must resolve inside the element space (the exported markers plus
    # the normal-carrying 0x49, the stage-2c gate set). The extended-header
    # family (2026-11-18) indexes the same space, so its refs are gated
    # too.
    extended, ext_candidates = parse_extended_facet_records(
        data,
        lo,
        hi,
        elem_decl,
        elements=elements,
        shipped_spans=_short_record_spans(data, lo, hi, records),
    )
    all_refs = [r for _o, mk, _n, _c, refs, _w in records if mk in GATED for r in refs]
    all_refs += [r for rec in extended for r in rec.refs]
    if all_refs:
        mx = max(all_refs)
        if mx >= elem_decl:
            raise ExportError(
                "undecoded-variant",
                f"facet references beyond the element space: max ref {mx} "
                f">= element count {elem_decl} (refs are 0-based element "
                "indices in region order, M2b identity; G3 open question 2)",
            )

    triangles, degenerate, loop_stats = _triangulate(
        elements,
        records,
        extended=extended,
        seam_area=seam_area,
        relist_skip=_relist_skip,
        track_faces=track_faces,
    )
    tri_face_ids = loop_stats.pop("_tri_face_ids", None)
    face_meta = loop_stats.pop("_face_meta", None)
    extra_pts = loop_stats.pop("_extra_points", ())
    if extra_pts:
        points.extend(extra_pts)
    # The dup-pin weld (2026-11-18, per loop): ``_triangulate`` already
    # evaluated every dropped loop independently (fully pinnable,
    # battery-supported and mesh-safe).  Merge the welded loops; the
    # ones the battery or the mesh guard refused stay counted as
    # dropped.  The old empty-primary-mesh precondition is gone.
    dup_pin = loop_stats.pop("dup_pin", None)
    dup_pin_split = loop_stats.pop("dup_pin_split_skips", 0)
    curve_entry_law = 0
    if dup_pin is not None and dup_pin["loops"]:
        triangles = triangles + dup_pin["triangles"]
        if track_faces:
            tri_face_ids += dup_pin.get("tri_face_ids", [])
        degenerate += dup_pin["degenerate"]
        loop_stats["loops_exported"] += dup_pin["loops"]
        loop_stats["loops_curve_entry"] -= dup_pin["loops"]
        curve_entry_law = dup_pin["loops"]
    if dup_pin_split:
        loop_stats["curve_entry_split_skips"] = dup_pin_split

    skipped_markers: dict[int, int] = {}
    for _o, mk, _n, _c, _refs, _w in records:
        if mk not in EXPORTED_SHORT_MARKERS and mk not in RELAXED_SHORT_MARKERS:
            skipped_markers[mk] = skipped_markers.get(mk, 0) + 1

    # The extended records' counters ride their own summary keys (the
    # soup triples are not loops; the declined records are named).
    ext_triangles = loop_stats.pop("extended_triangles", 0)
    ext_declined = loop_stats.pop("extended_declined", 0)
    ext_filtered = loop_stats.pop("extended_members_filtered", 0)
    kept_tris = loop_stats.pop("kept_loop_tris", None)
    kept_loops = loop_stats.pop("kept_loop_count", 0)
    info = {
        "stage": region_info.get("stage", "identity-table-walk"),
        "element_decl": elem_decl,
        "node_points": len(points),
        "curve_entries": skip_slots,
        "write_count": region_info["write_count"],
        "table_bytes": region_info["table_bytes"],
        "facet_candidates": n_hdrs + ext_candidates,
        "facet_records": len(records) + len(extended),
        "skipped_markers": skipped_markers,
        # stage-5 fold-in (reconciliation note section 5): the list
        # node's payload byte length — lets big/small form be derived
        # from summaries/CSVs (big > 4096 B).
        "node_bytes": len(payload),
        **loop_stats,
    }
    if extended:
        info["extended_header_records"] = len(extended)
        info["extended_header_triangles"] = ext_triangles
        if ext_declined:
            info["extended_header_declined"] = ext_declined
        if ext_filtered:
            info["extended_members_filtered"] = ext_filtered
    if curve_entry_law:
        info["curve_entry_law"] = "e0b-dup-pin"
        info["loops_curve_entry_exported"] = curve_entry_law
    # The index spaces this emission indexes (one, on this path): the
    # stage-15 dedup's keeper rule needs them at the assembled mesh
    # (:func:`decode_composite_store` pops the key and applies the law
    # there — the mesh the store actually exports).
    info["_space_offsets"] = (0,)
    if track_faces:
        info["_tri_face_ids"] = tri_face_ids
        info["_face_meta"] = face_meta
    if kept_tris:
        info["_kept_loop_tris"] = kept_tris
        info["_kept_loop_count"] = kept_loops
    return points, triangles, degenerate, info


# The gated families whose references must resolve in-bounds (the
# exported markers plus the normal-carrying 0x49, the stage-2c gate set).
GATED = (0x42, 0x49, 0x4A, 0x4C)

# Noise-aware absorption tolerance (stage-4b R3): a pool vertex
# "re-listed with noise" matches a written point within NOISE_REL
# relative, per coordinate, scaled by max(1, |coord|).  Measured noise
# <= 1.25e-08 relative; the smallest genuinely-different coordinate
# pair measured is 4 decades above it.
NOISE_REL = 1e-5


def _tol_match(v, pts):
    """Noise-aware re-listing test: some written point matches ``v``
    within :data:`NOISE_REL` per coordinate.  Returns the best
    (smallest) relative delta, or ``None`` when ``pts`` is empty."""
    scale = max(1.0, abs(v[0]), abs(v[1]), abs(v[2]))
    best = None
    for p in pts:
        d = max(
            abs(p[0] - v[0]) / scale,
            abs(p[1] - v[1]) / scale,
            abs(p[2] - v[2]) / scale,
        )
        if best is None or d < best:
            best = d
    return best


def _tol_unmatched(unmatched, pts, *, tol=NOISE_REL, stop_on_first=False):
    """Return vertices in ``unmatched`` with no match in ``pts`` within ``tol``.

    Uses the exact same per-coordinate relative tolerance predicate as
    :func:`_tol_match`, but sorts unique finite points once along their
    widest-spread axis and narrows candidates via :mod:`bisect`.  When
    ``stop_on_first`` is true, returns immediately after the first
    unmatched vertex.
    """
    if not unmatched:
        return []
    unique_pts = pts if isinstance(pts, (set, frozenset)) else set(pts)
    isfinite = math.isfinite
    finite_pts = [
        p
        for p in unique_pts
        if isfinite(p[0]) and isfinite(p[1]) and isfinite(p[2])
    ]
    if not finite_pts:
        if stop_on_first:
            return [next(iter(unmatched))]
        return list(unmatched)

    min0 = max0 = finite_pts[0][0]
    min1 = max1 = finite_pts[0][1]
    min2 = max2 = finite_pts[0][2]
    for x, y, z in finite_pts:
        if x < min0:
            min0 = x
        elif x > max0:
            max0 = x
        if y < min1:
            min1 = y
        elif y > max1:
            max1 = y
        if z < min2:
            min2 = z
        elif z > max2:
            max2 = z
    span0 = max0 - min0
    span1 = max1 - min1
    span2 = max2 - min2
    if span0 >= span1 and span0 >= span2:
        axis = 0
    elif span1 >= span2:
        axis = 1
    else:
        axis = 2

    finite_pts.sort(key=operator.itemgetter(axis))
    keys = [p[axis] for p in finite_pts]

    bisect_left = bisect.bisect_left
    bisect_right = bisect.bisect_right
    pad = tol * (1.0 + 1e-12) + 1e-12
    out = []
    for v in unmatched:
        vx, vy, vz = v
        if not (isfinite(vx) and isfinite(vy) and isfinite(vz)):
            out.append(v)
            if stop_on_first:
                return out
            continue
        scale = max(1.0, abs(vx), abs(vy), abs(vz))
        margin = pad * scale
        center = v[axis]
        lo = bisect_left(keys, center - margin)
        hi = bisect_right(keys, center + margin)
        matched = False
        for idx in range(lo, hi):
            px, py, pz = finite_pts[idx]
            if (
                abs(px - vx) / scale <= tol
                and abs(py - vy) / scale <= tol
                and abs(pz - vz) / scale <= tol
            ):
                matched = True
                break
        if not matched:
            out.append(v)
            if stop_on_first:
                return out
    return out


def _scan_token_nodes(data, lo: int, hi: int):
    """Every token-bearing list node in [lo, hi) (stage-4b scan).

    Returns ``(pos, payload, element_count, edge_bound)`` per node in
    body order — unlike :func:`find_list_node` (largest payload BEFORE
    the first strip header — the stage-3d single-rep window), this
    scans the whole body: on multi-rep stores the k-th rep's node sits
    after the previous rep's records.
    """
    nodes = []
    pos = lo
    while True:
        pos = data.find(NODE_MAGIC, pos, hi)
        if pos < 0:
            break
        end = data.find(NODE_MAGIC, pos + 4, hi)
        if end < 0:
            end = hi
        payload = bytes(data[pos + 4 : end])
        tok = payload.find(LIST_TOKEN)
        if 0 <= tok <= 64:
            p = tok + 5
            try:
                c1, p = read_count(payload, p)
                c2, p = read_count(payload, p)
            except (IndexError, struct.error):
                pos += 1
                continue  # unreadable counts: not a node
            if 0 < c1 <= MAX_ELEMENT_COUNT:
                nodes.append((pos, payload, c1, c2))
        pos += 1
    return nodes


def _rep_node_positions(scanned, groups):
    """Pair each pool group with its rep node (2026-11-18, #50 B3).

    The measured corpus law: the pool wrapper FOLLOWS its rep's list
    node — the rep node is the last token-bearing list node before the
    group's wrapper.  Measured over the 1,036 located composite stores
    (1,442 manifest parts, read-only scan): 2,175 ``01 06`` pool
    groups, ALL of them with a preceding token node; that node absorbs
    the group on 2,149 of 2,175 (the 26 misses are partial/unexported
    reps, named per rep, not pairing failures).  The first node AFTER
    the wrapper absorbs 2 of 1,186 and in both cases the preceding
    node absorbs too, so "after" is never the reading — there is no
    pool-first fallback.  A node already claimed by an earlier group
    cannot re-list a second pool: the later group gets ``None``
    (ambiguous → fail-closed).  Pre-rep token nodes (the
    assembly/scene-graph nodes a recovered container can carry before
    the rep sequence) are simply not the last node before any group.
    """
    positions = []
    claimed = set()
    order = [pos for pos, _p, _c1, _c2 in scanned]
    for g in groups:
        before = [pos for pos in order if pos < g.offset]
        node = before[-1] if before else None
        if node in claimed:
            node = None
        if node is not None:
            claimed.add(node)
        positions.append(node)
    return positions


def _decode_rep_node(payload, element_count, poolv):
    """One rep node under the per-rep law ladder (2026-11-18, #50 B3).

    The committed table layout (:func:`decode_region`) is tried first,
    so every rep the per-rep path already decoded keeps that exact
    reading.  A node the committed layout rejects falls back to the
    stage-8 law set (:func:`_decode_node_mixedwrite`): the zero-block
    extent table, the raw f32 array and the flat all-triples region.
    The flat law's absorption reference is the rep's OWN pool group — a
    multi-rep store's pool spans every rep, so the store-level pool can
    never re-list in one region (the TolerantSweepDev0/1 twins: each
    8-vertex group re-lists 8/8 in its own flat region and 0/8 against
    the other rep's).  Returns ``(record, failure)``; ``record`` is
    ``None`` when no law decodes the node.
    """
    try:
        elements, info = decode_region(payload, element_count)
        return (
            {
                "law": "table",
                "elements": elements,
                "pts": [pt for _v, pt in elements if pt is not None],
                "region_end_rel": info["walk_end"],
                "write_count": info["write_count"],
                "table_bytes": info["table_bytes"],
            },
            "",
        )
    except ExportError as exc:
        committed = exc.detail
    counts_end = _token_counts_end(payload)
    if counts_end is None:
        # Unreachable behind _scan_token_nodes' validated counts.
        return None, committed
    law, elements, pts, region_end_rel, wc, failure = _decode_node_mixedwrite(
        payload, element_count, counts_end, poolv
    )
    if law is None:
        return None, failure or committed
    return (
        {
            "law": law,
            "elements": elements,
            "pts": pts,
            "region_end_rel": region_end_rel,
            "write_count": wc,
            "table_bytes": (element_count + 3) // 4 if law == "table" else 0,
        },
        "",
    )


def _decode_per_rep(
    data,
    lo,
    hi,
    groups,
    n_missing,
    n_pool,
    seam_area=None,
    relist_skip=False,
    track_faces=False,
):
    """The sequence-of-reps reading (stage-4b per-rep law, stage-5
    integration; pairing/territory corrected 2026-11-18, #50 B3).

    Rep k = (pool group k, the token node immediately preceding that
    group, that node's record territory ``[region_end_k, next token
    node)``); the k-th pool re-lists verbatim (or within
    :data:`NOISE_REL`) in the k-th rep's region.  Each node decodes under
    the law ladder of :func:`_decode_rep_node` (the committed table
    layout first, then the stage-8 extent/raw/flat laws with the rep's
    OWN pool group as the flat law's absorption reference).  A rep
    exports only when its pool absorbs and its gated references resolve
    in-bounds against its OWN element count; failing reps stay
    unexported with the reason named.  When no rep exports, raises the
    stage-3d ``unabsorbed`` classification with the per-rep residue
    named (fail-closed, no guessing).

    The pairing is by the GROUP's position, not by the decoded index
    (:func:`_rep_node_positions`): a rep whose region does not decode
    (or that cannot be paired) is unexported, and the next group keeps
    its own node — the shift that lost
    CAAGsiStartVolumeForBoolean's reps is closed by construction.  A
    rep's records end at the next token node (decoded or not), so a
    rep's records are never attributed to its predecessor.
    """
    scanned = _scan_token_nodes(data, lo, hi)
    rep_nodes = _rep_node_positions(scanned, groups)
    # A paired node's flat law is gated on its OWN group's vertices (see
    # _decode_rep_node); an unpaired node decodes against no pool.
    pool_by_node = {}
    for group, node in zip(groups, rep_nodes):
        if node is not None and node not in pool_by_node:
            pool_by_node[node] = group
    decoded: dict[int, dict] = {}
    node_failures = []
    for npos, payload, c1, _c2 in scanned:
        group = pool_by_node.get(npos)
        record, failure = _decode_rep_node(
            payload, c1, list(group.vertices) if group is not None else []
        )
        if record is None:
            node_failures.append(f"node@{npos}: {failure}")
            continue
        record.update(
            {
                "pos": npos,
                "payload": payload,
                "elem": c1,
                # absolute end of the point region (the territory start)
                "region_end": npos + 4 + record["region_end_rel"],
            }
        )
        decoded[npos] = record
    if not decoded:
        raise ExportError(
            "undecoded-variant",
            f"node list does not re-list the pool: {n_missing} of "
            f"{n_pool} pool vertices absent from the decoded point "
            "region (unabsorbed variant; the per-rep decomposition "
            "decodes no rep node under the table, extent, raw or flat "
            f"law either: {'; '.join(node_failures[:2]) or 'no nodes'})",
        )
    points: list = []
    triangles: list = []
    tri_face_ids: list[int] = []
    tracker = _FaceTracker() if track_faces else None
    degenerate = 0
    loop_stats = {"loops_exported": 0, "loops_curve_entry": 0}
    skipped_markers: dict[int, int] = {}
    facet_candidates = 0
    facet_records = 0
    write_count = 0
    table_bytes = 0
    element_decl = 0
    curve_entries = 0
    node_bytes = sum(len(d["payload"]) for d in decoded.values())
    # N1 (2026-11-18 review): the per-rep path exports the extended
    # family too, so its summary must name it like the single-rep path.
    ext_records = 0
    ext_triangles = 0
    ext_declined = 0
    ext_filtered = 0
    reps_unexported = []
    reps_dup_pin = []
    reps_kept_tris = []
    kept_loop_count = 0
    space_offsets = []
    reps_decoded = 0
    reps_exported = 0
    scanned_positions = [npos for npos, _p, _c1, _c2 in scanned]
    for k, (group, node) in enumerate(zip(groups, rep_nodes)):
        if node is None:
            # Fail-closed (2026-11-18, #50 B3): the group has no
            # preceding token node, or its node was already claimed by
            # an earlier group — never the "first node after" reading.
            reps_unexported.append(
                f"rep {k}: no token node precedes pool group {k} "
                "(the group's rep node is missing or ambiguous; per-rep "
                "absorption not established)"
            )
            continue
        d = decoded.get(node)
        if d is None:
            reps_unexported.append(
                f"rep {k}: the token node at {node} has no region under "
                "the committed table layout or the stage-8 extent/raw/"
                "flat laws (its pool group stays unexported)"
            )
            continue
        reps_decoded += 1
        distinct = set(group.vertices)
        pts_set = set(d["pts"])
        unmatched = [v for v in distinct if v not in pts_set]
        if unmatched:
            # noise-aware absorption (stage-4b R3): the verbatim misses
            # may be double-rounding re-listings
            unmatched = _tol_unmatched(unmatched, pts_set)
        if unmatched:
            reps_unexported.append(
                f"rep {k}: pool group {k} not re-listed "
                f"({len(unmatched)} of {len(distinct)} vertices absent "
                "from the rep's region; per-rep absorption not "
                "established)"
            )
            continue
        # A rep's territory ends at the NEXT TOKEN NODE (decoded or
        # not), so an undecoded rep's records are never attributed to
        # its predecessor (2026-11-18, #50 B3).
        nxt_candidates = [p for p in scanned_positions if p > d["pos"]]
        nxt = min(nxt_candidates) if nxt_candidates else hi
        records, n_hdrs = parse_strip_records(
            data, d["region_end"], nxt, d["elem"], elements=d["elements"]
        )
        ext_k, ext_cands = parse_extended_facet_records(
            data,
            d["region_end"],
            nxt,
            d["elem"],
            elements=d["elements"],
            shipped_spans=_short_record_spans(data, d["region_end"], nxt, records),
        )
        grefs = [
            r for _o, mk, _n, _c, refs, _w in records if mk in GATED for r in refs
        ]
        grefs += [r for rec in ext_k for r in rec.refs]
        if grefs and max(grefs) >= d["elem"]:
            mx = max(grefs)
            reps_unexported.append(
                f"rep {k}: facet references beyond the rep's element "
                f"space (max ref {mx} >= element count {d['elem']}, "
                "M2b identity per rep)"
            )
            continue
        base = len(points)
        space_offsets.append(base)
        tri_k, deg_k, stats_k = _triangulate(
            d["elements"],
            records,
            extended=ext_k,
            seam_area=seam_area,
            relist_skip=relist_skip,
            track_faces=track_faces,
            tracker=tracker,
        )
        # The dup-pin weld is per loop (2026-11-18): the rep's dropped
        # loops were evaluated independently (pinnable + battery + mesh
        # guard).  The welded ones ride along and merge at the store
        # level below with this rep's point offset; refused loops stay
        # counted as dropped.
        if "dup_pin" in stats_k:
            reps_dup_pin.append((base, stats_k.pop("dup_pin")))
        if "kept_loop_tris" in stats_k:
            # The Fase 3 L1 relist-skip post-pass (see
            # decode_composite_store): the rep's kept primary loops'
            # triangles ride to the store level with this rep's point
            # offset, exactly like the dup-pin weld above.
            reps_kept_tris.append((base, stats_k.pop("kept_loop_tris")))
            kept_loop_count += stats_k.pop("kept_loop_count", 0)
        extra_pts = stats_k.pop("_extra_points", ())
        points += d["pts"]
        if extra_pts:
            points.extend(extra_pts)
        triangles += [(a + base, b + base, c + base) for a, b, c in tri_k]
        if track_faces:
            tri_face_ids += stats_k.pop("_tri_face_ids", [])
        degenerate += deg_k
        loop_stats["loops_exported"] += stats_k["loops_exported"]
        loop_stats["loops_curve_entry"] += stats_k["loops_curve_entry"]
        # The primary-seam counters are per rep (each rep's
        # ``_triangulate`` assembled its own mesh) and sum at the store
        # level; a zero never enters ``info`` (passing rows unchanged).
        # The relaxed-family counters sum the same way (T3, #61).
        for _key in (
            "repeated_vertex_filtered",
            "primary_loop_skips",
            "primary_loop_kept",
            "relist_forced",
            "relaxed_loops_accepted",
            "relaxed_loops_declined",
        ):
            if _key in stats_k:
                loop_stats[_key] = loop_stats.get(_key, 0) + stats_k.pop(_key)
        ext_records += len(ext_k)
        ext_triangles += stats_k.pop("extended_triangles", 0)
        ext_declined += stats_k.pop("extended_declined", 0)
        ext_filtered += stats_k.pop("extended_members_filtered", 0)
        facet_candidates += n_hdrs + ext_cands
        facet_records += len(records) + len(ext_k)
        write_count += d["write_count"]
        table_bytes += d["table_bytes"]
        element_decl += d["elem"]
        curve_entries += len(d["elements"]) - len(d["pts"])
        reps_exported += 1
        for _o, mk, _n, _c, _refs, _w in records:
            if mk not in EXPORTED_SHORT_MARKERS and mk not in RELAXED_SHORT_MARKERS:
                skipped_markers[mk] = skipped_markers.get(mk, 0) + 1
    if not points:
        raise ExportError(
            "undecoded-variant",
            f"node list does not re-list the pool: {n_missing} of "
            f"{n_pool} pool vertices absent from the decoded point "
            "region (unabsorbed variant; the per-rep decomposition "
            f"exports no rep: {'; '.join(reps_unexported) or 'no reps'})",
        )
    # The dup-pin weld at the store level (2026-11-18, per loop): every
    # rep's dropped loops were evaluated independently; merge each rep's
    # welded loops with its point offset.  A rep whose loops the battery
    # or the mesh guard refused contributes none — its loops stay in
    # ``loops_curve_entry``.
    curve_entry_law = 0
    dup_pin_split = 0
    for b, c in reps_dup_pin:
        if not c["loops"]:
            continue
        triangles += [(a + b, s + b, t + b) for a, s, t in c["triangles"]]
        if track_faces:
            tri_face_ids += c.get("tri_face_ids", [])
        degenerate += c["degenerate"]
        dup_pin_split += c.get("split_skips", 0)
        loop_stats["loops_exported"] += c["loops"]
        loop_stats["loops_curve_entry"] -= c["loops"]
        curve_entry_law += c["loops"]
    if dup_pin_split:
        loop_stats["curve_entry_split_skips"] = dup_pin_split
    info = {
        "stage": "identity-per-rep",
        "element_decl": element_decl,
        "node_points": len(points),
        "curve_entries": curve_entries,
        "write_count": write_count,
        "table_bytes": table_bytes,
        "facet_candidates": facet_candidates,
        "facet_records": facet_records,
        "skipped_markers": skipped_markers,
        "node_bytes": node_bytes,
        "reps_decoded": reps_decoded,
        "reps_exported": reps_exported,
        "reps_unexported": len(reps_unexported),
        "rep_reasons": reps_unexported,
        **loop_stats,
    }
    if ext_records:
        info["extended_header_records"] = ext_records
        info["extended_header_triangles"] = ext_triangles
        if ext_declined:
            info["extended_header_declined"] = ext_declined
        if ext_filtered:
            info["extended_members_filtered"] = ext_filtered
    if curve_entry_law:
        info["curve_entry_law"] = "e0b-dup-pin"
        info["loops_curve_entry_exported"] = curve_entry_law
    # The disjoint per-rep index spaces, in emission order: the
    # stage-15 dedup's keeper rule (the earliest unit wins) needs them
    # at the assembled mesh, where a rep's re-listing of an earlier
    # rep's facet is visible by COORDINATE identity
    # (:func:`decode_composite_store` pops the key and applies the law
    # to the mesh the store actually exports).
    info["_space_offsets"] = tuple(space_offsets)
    if track_faces:
        info["_tri_face_ids"] = tri_face_ids
        info["_face_meta"] = tracker.meta
    if reps_kept_tris:
        info["_kept_loop_tris"] = [
            (a + b, s + b, t + b) for b, tris in reps_kept_tris for a, s, t in tris
        ]
        info["_kept_loop_count"] = kept_loop_count
    return points, triangles, degenerate, info


@dataclasses.dataclass(frozen=True)
class RecordSetComponent:
    """One independently decoded token-node record set (dyn-77 pilot).

    A record set is a token-bearing list node's decoded point territory
    plus the facet records in ``[region_end, next token node)`` (the
    same territory law :func:`_decode_per_rep` uses).  Every field is
    LOCAL to the set: ``points`` is its own written-point list,
    ``triangles`` index it, and ``tri_face_ids``/``face_meta`` are its
    own face-id space starting at 0.  ``centroid``/``bbox_*`` carry the
    set's placement, so merging components must offset point ids and
    namespace face ids rather than overwrite them.
    """

    component_id: int
    node_offset: int
    region_end: int
    territory_end: int
    decode_law: str
    element_count: int
    points: tuple
    triangles: tuple
    tri_face_ids: tuple
    face_meta: dict
    write_count: int
    table_bytes: int
    facet_candidates: int
    facet_records: int
    facet_records_extended: int
    skipped_markers: dict
    loop_stats: dict
    degenerate: int
    centroid: tuple
    bbox_min: tuple
    bbox_max: tuple

    @property
    def face_ids(self) -> tuple[int, ...]:
        return tuple(sorted(set(self.tri_face_ids)))


def decode_record_sets(data, span, groups=(), *, track_faces=False):
    """Opt-in pilot: every token-node record set of one store, decoded.

    This is the dyn-77 export path built on the dyn-76 evidence: a
    no-pool composite store (``pool_group_count == 0``) can carry many
    token-bearing list nodes, each with a private element space and its
    own facet territory.  The shipped single-rep reading exports exactly
    one of them (:func:`find_list_node` picks the largest payload before
    the first strip header); this function returns ALL of them as
    independent components, each with local point/face ids and its own
    placement.

    Deliberately narrow and fail-closed:

    * A store with ``01 06`` pool groups is refused: the per-rep reading
      owns those token nodes, so a second reading would be ambiguous
      (no double decoding).
    * Every token node must decode under :func:`_decode_rep_node`; its
      point territory must end before the next token node; its gated
      references must resolve inside its OWN element space; it must
      produce at least one triangle.  Any failure raises
      ``undecoded-variant`` naming the set and the reason -- no partial
      export, no guessing.
    * ``pool_group_count`` is 0, so no record set is claimed as a proven
      CATPart body; each is a solid CANDIDATE.

    Returns ``(components, info)``.  The default export path never calls
    this function, so its output is untouched.
    """
    lo, hi = span.body_lo, span.body_hi
    if groups:
        raise ExportError(
            "undecoded-variant",
            f"record-set export is ambiguous for a store with {len(groups)} "
            "01 06 pool group(s): the per-rep reading owns those token "
            "nodes (the dyn-77 pilot is defined for no-pool stores only)",
        )
    scanned = _scan_token_nodes(data, lo, hi)
    if not scanned:
        raise ExportError(
            "undecoded-variant",
            "record-set export needs at least one token-bearing list node; "
            "none found in the store body",
        )
    positions = [npos for npos, _p, _c1, _c2 in scanned]
    components: list[RecordSetComponent] = []
    for index, (npos, payload, c1, _c2) in enumerate(scanned):
        record, failure = _decode_rep_node(payload, c1, [])
        if record is None:
            raise ExportError(
                "undecoded-variant",
                f"record set {index} at {npos} does not decode under the "
                f"committed table layout or the stage-8 extent/raw/flat "
                f"laws: {failure}",
            )
        region_end = npos + 4 + record["region_end_rel"]
        territory_end = positions[index + 1] if index + 1 < len(positions) else hi
        if region_end > territory_end:
            raise ExportError(
                "undecoded-variant",
                f"record set {index} at {npos}: its point region ends at "
                f"{region_end}, past the next token node {territory_end} -- "
                "the record-set territory is ambiguous (overlapping sets)",
            )
        records, n_hdrs = parse_strip_records(
            data, region_end, territory_end, c1, elements=record["elements"]
        )
        extended, ext_cands = parse_extended_facet_records(
            data,
            region_end,
            territory_end,
            c1,
            elements=record["elements"],
            shipped_spans=_short_record_spans(
                data, region_end, territory_end, records
            ),
        )
        grefs = [r for _o, mk, _n, _c, refs, _w in records if mk in GATED for r in refs]
        grefs += [r for rec in extended for r in rec.refs]
        if grefs and max(grefs) >= c1:
            raise ExportError(
                "undecoded-variant",
                f"record set {index} at {npos}: facet references beyond its "
                f"own element space (max ref {max(grefs)} >= element count "
                f"{c1}); the set is malformed (M2b identity per set)",
            )
        points = tuple(record["pts"])
        if not points:
            raise ExportError(
                "undecoded-variant",
                f"record set {index} at {npos}: no written points in its "
                "element space",
            )
        tracker = _FaceTracker() if track_faces else None
        triangles, degenerate, stats = _triangulate(
            record["elements"],
            records,
            extended=extended,
            track_faces=track_faces,
            tracker=tracker,
        )
        tri_face_ids = tuple(stats.pop("_tri_face_ids", ()))
        face_meta = dict(stats.pop("_face_meta", {}))
        extra_pts = stats.pop("_extra_points", ())
        if extra_pts:
            points = (*points, *extra_pts)
        dup = stats.pop("dup_pin", None)
        if dup is not None and dup["loops"]:
            triangles = triangles + dup["triangles"]
            if track_faces:
                tri_face_ids += tuple(dup.get("tri_face_ids", ()))
            degenerate += dup["degenerate"]
            stats["loops_exported"] = stats.get("loops_exported", 0) + dup["loops"]
            stats["loops_curve_entry"] = (
                stats.get("loops_curve_entry", 0) - dup["loops"]
            )
        if not triangles:
            raise ExportError(
                "undecoded-variant",
                f"record set {index} at {npos}: no exportable triangle -- "
                f"{len(records)} short record(s), {len(extended)} extended "
                "record(s); the set is not a solid candidate",
            )
        skipped_markers: dict[int, int] = {}
        for _o, mk, _n, _c, _refs, _w in records:
            if mk not in EXPORTED_SHORT_MARKERS and mk not in RELAXED_SHORT_MARKERS:
                skipped_markers[mk] = skipped_markers.get(mk, 0) + 1
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        zs = [p[2] for p in points]
        components.append(
            RecordSetComponent(
                component_id=index,
                node_offset=npos,
                region_end=region_end,
                territory_end=territory_end,
                decode_law=record["law"],
                element_count=c1,
                points=points,
                triangles=tuple(triangles),
                tri_face_ids=tri_face_ids,
                face_meta=face_meta,
                write_count=record["write_count"],
                table_bytes=record["table_bytes"],
                facet_candidates=n_hdrs + ext_cands,
                facet_records=len(records),
                facet_records_extended=len(extended),
                skipped_markers=skipped_markers,
                loop_stats=dict(stats),
                degenerate=degenerate,
                centroid=(
                    sum(xs) / len(xs),
                    sum(ys) / len(ys),
                    sum(zs) / len(zs),
                ),
                bbox_min=(min(xs), min(ys), min(zs)),
                bbox_max=(max(xs), max(ys), max(zs)),
            )
        )
    info = {
        "stage": "identity-record-sets",
        "record_set_count": len(scanned),
        "record_sets_exported": len(components),
        "pool_group_count": 0,
        "element_decl": sum(c.element_count for c in components),
        "node_points": sum(len(c.points) for c in components),
        "curve_entries": sum(
            c.element_count - len(c.points) for c in components
        ),
        "write_count": sum(c.write_count for c in components),
        "table_bytes": sum(c.table_bytes for c in components),
        "facet_candidates": sum(c.facet_candidates for c in components),
        "facet_records": sum(
            c.facet_records + c.facet_records_extended for c in components
        ),
        "degenerate_triangles": sum(c.degenerate for c in components),
        "record_set_decode_laws": [
            f"{c.component_id}:{c.decode_law}" for c in components
        ],
    }
    return tuple(components), info


# --- stage-6: the walk-mismatch residue's raw-array law (stage 4a,
# integrated 2026-11-12, #34) -------------------------------------------
#
# The law as committed (docs/evidence/2026-11-10-node-streams.md section
# "Stage 4a-residue" + residue-raw-scan.csv + the reference
# implementations classify_residue_family.py --raw / probe_residue_anchor.py):
# a walk-mismatch payload continues past the header as raw f32 triples;
# the start is pinned by the trail-escape condition; strong fit = nice
# AND x-ascending over the full span (the scan's criteria and predicate,
# ported verbatim — not re-derived); the pool must re-list verbatim.
# The tail field's and count3's semantics stay open (named).

# The committed scan's candidate bound: 4-aligned starts 32..64
# (classify_residue_family.py RAW_MAX_START).
RAW_MAX_START = 64

# The committed strong-fit bar (residue-raw-scan.csv: strong = nice >=
# 0.98 AND x-ascending >= 0.98 over the full elem_decl span).
RAW_FIT_RATE = 0.98


def _raw_nice(v: float) -> bool:
    """The raw scan's coordinate predicate (the stage-2c probe's
    predicate, kept verbatim: the raw array has no table to fix the
    parse, so the rate IS the parse validation — :func:`_nice`'s
    dropped 1e-6 floor was never the measured criterion here)."""
    return v == v and (v == 0.0 or 1e-6 < abs(v) < 1e7)


def _walk_mismatch(payload: bytes, elem_decl: int):
    """The walk-mismatch family signature (the census probe's walk
    semantics, ``decode_big_form_points.decode_region``: all elem_decl
    slots walked bounded ONLY by the payload, no coordinate aborts).

    Returns the mismatch profile (dict) when the declared P1t prefix
    does not describe the payload — the layout raises, or the walk does
    not end exactly at the declared region end — and ``None`` when the
    walk is exact (a walk-exact store with junk coordinates is not the
    family; the caller re-raises the original failure).
    """
    tok = payload.find(LIST_TOKEN)
    if tok < 0:  # unreachable behind find_list_node, kept total
        return {"layout_error": "no list token"}
    p = tok + 5
    try:
        _, p = read_count(payload, p)
        _, p = read_count(payload, p)
    except (IndexError, struct.error):
        return {"layout_error": "unreadable declared counts"}
    while p + 4 <= len(payload) and payload[p : p + 4] == b"\x00\x00\x00\x00":
        p += 4
    table_len = (elem_decl + 3) // 4
    count_pos = p + table_len
    if count_pos >= len(payload):
        return {
            "layout_error": f"the {table_len} B 2-bit table runs past "
            f"the payload (count position {count_pos} >= {len(payload)})"
        }
    try:
        write_count, region_start = read_count(payload, count_pos)
    except (IndexError, struct.error):
        return {"layout_error": "unreadable write count"}
    region_end = region_start + 4 * write_count
    if region_end > len(payload):
        return {
            "layout_error": f"declared write count {write_count} "
            f"overruns the payload (region end {region_end} > "
            f"{len(payload)})"
        }
    pos = region_start
    for v in table_slots(payload, p, table_len, elem_decl):
        shape = SHAPES[v]
        if pos + 4 * shape > len(payload):
            break  # the probe's clean stop: bounded by the payload only
        pos += 4 * shape
    if pos != region_end:
        return {
            "walk_end": pos,
            "region_end": region_end,
            "delta_words": (pos - region_end) // 4,
        }
    return None


def decode_raw_array(payload: bytes, elem_decl: int, poolv, *, track_faces: bool = False):
    """The raw-array reading of a walk-mismatch list-node payload
    (stage-4a law, ported from ``classify_residue_family.py --raw`` and
    the committed start rule — not re-derived).

    ``[token][count1][count2][tail][elem_decl x [x][y][z] stride 12, x
    ascending][FF][count3 u32le][trail]``: the array start is the
    UNIQUE 4-aligned start in ``[32, RAW_MAX_START]`` whose full
    elem_decl span fits and whose trail-escape byte
    ``payload[start + 12*elem_decl]`` is ``0xFF`` (the committed start
    rule — it selected a unique start in 32/39 scan-fit stores; zero or
    several candidates stay fail-closed).  Strong fit = the scan's
    criteria at the pinned start: nice >= :data:`RAW_FIT_RATE` AND
    x-ascending >= :data:`RAW_FIT_RATE` (the scan's predicate and 1e-6
    pair tolerance).  Pool absorption = every distinct pool vertex
    re-listed verbatim in the triples (exact f32 — the scan's
    ``pool_absorbed_raw`` criterion).

    Returns ``(points, info)`` with ``points`` the elem_decl raw
    triples in array order (the element space — no skip slots, every
    element written) and ``info`` the raw anatomy for the composite
    summary block.  Raises :class:`ExportError` (``undecoded-variant``)
    with the specific gap otherwise: the start not pinned, a weak fit,
    or an unabsorbed pool.  The tail field's and count3's semantics are
    OPEN: count3 is recorded (``raw_count3``) when readable, never
    validated.
    """
    candidates = [
        s
        for s in range(32, RAW_MAX_START + 1, 4)
        if s + 12 * elem_decl < len(payload)
        and payload[s + 12 * elem_decl] == 0xFF
    ]
    n_cand = (RAW_MAX_START - 32) // 4 + 1
    if len(candidates) != 1:
        raise ExportError(
            "undecoded-variant",
            f"raw-array start not pinned: the trail-escape condition "
            f"payload[start + 12*{elem_decl}] == 0xFF selects "
            f"{len(candidates)} of the {n_cand} candidate starts "
            f"(4-aligned 32..{RAW_MAX_START}, the committed scan bound) "
            "— fail-closed (the law's start rule)",
        )
    start = candidates[0]
    if elem_decl < 2:
        raise ExportError(
            "undecoded-variant",
            f"raw-array fit undefined: elem_decl {elem_decl} leaves the "
            "scan's x-ascending rate without a consecutive pair (no-fit)",
        )
    ps = set(poolv)
    xs = []
    points = []
    nicec = 0
    span = payload[start : start + 12 * elem_decl]
    for x, y, z in struct.iter_unpack("<fff", span):
        if _raw_nice(x) and _raw_nice(y) and _raw_nice(z):
            nicec += 1
        xs.append(x)
        points.append((x, y, z))
    rate = nicec / elem_decl
    asc = sum(1 for a, b in zip(xs, xs[1:]) if b >= a - 1e-6) / (elem_decl - 1)
    if rate < RAW_FIT_RATE or asc < RAW_FIT_RATE:
        raise ExportError(
            "undecoded-variant",
            f"raw-array weak fit at the pinned start {start}: nice "
            f"{rate:.4f} / x-ascending {asc:.4f} below the "
            f"{RAW_FIT_RATE} strong-fit bar (the committed criteria; "
            "weak-fit family, fail-closed)",
        )
    missing = ps - set(points)
    if missing:
        raise ExportError(
            "undecoded-variant",
            f"raw-array pool not absorbed: {len(missing)} of {len(ps)} "
            f"pool vertices absent from the {elem_decl} raw triples "
            "(exact-f32 absorption, the scan's pool_absorbed_raw "
            "criterion; fail-closed)",
        )
    trail_at = start + 12 * elem_decl
    info = {
        "raw_start": start,
        "raw_nice_rate": round(rate, 4),
        "raw_x_asc_rate": round(asc, 4),
        "raw_trail_bytes": len(payload) - trail_at,
    }
    try:
        info["raw_count3"], _after = read_count(payload, trail_at)
    except (IndexError, struct.error):
        pass  # the escape byte's count runs past the payload: open, named
    return points, info


def _decode_raw_array(
    data,
    lo,
    hi,
    groups,
    payload,
    elem_decl,
    seam_area=None,
    relist_skip=False,
    track_faces=False,
):
    """Export path of the raw-array law: decode the array, then the
    committed export ladder on the raw element space — records parsed
    over the store body, the M2b identity refs gate (gated families'
    references resolve inside the elem_decl element space), strip/polygon
    triangulation.  Raises :class:`ExportError` (``undecoded-variant``)
    with the raw gap when the law does not cover the store."""
    poolv = [v for g in groups for v in g.vertices]
    points, raw_info = decode_raw_array(payload, elem_decl, poolv)
    elements = [(0, pt) for pt in points]
    records, n_hdrs = parse_strip_records(
        data, lo, hi, elem_decl, elements=elements
    )
    extended, ext_candidates = parse_extended_facet_records(
        data,
        lo,
        hi,
        elem_decl,
        elements=elements,
        shipped_spans=_short_record_spans(data, lo, hi, records),
    )
    all_refs = [
        r for _o, mk, _n, _c, refs, _w in records if mk in GATED for r in refs
    ]
    all_refs += [r for rec in extended for r in rec.refs]
    if all_refs:
        mx = max(all_refs)
        if mx >= elem_decl:
            raise ExportError(
                "undecoded-variant",
                f"facet references beyond the raw-array element space: "
                f"max ref {mx} >= element count {elem_decl} (M2b "
                "identity on the raw array; G3 open question 2)",
            )
    triangles, degenerate, loop_stats = _triangulate(
        elements,
        records,
        extended=extended,
        seam_area=seam_area,
        relist_skip=relist_skip,
        track_faces=track_faces,
    )
    tri_face_ids = loop_stats.pop("_tri_face_ids", None)
    face_meta = loop_stats.pop("_face_meta", None)
    extra_pts = loop_stats.pop("_extra_points", ())
    if extra_pts:
        points.extend(extra_pts)
    # The raw-array path keeps the committed curve-entry rule (it has no
    # weld branch; measured corpus incidence 0) and names the extended
    # family like every other path (N1): consume the weld candidate and
    # lift the extended counters into their own summary keys.
    loop_stats.pop("dup_pin", None)
    ext_triangles = loop_stats.pop("extended_triangles", 0)
    ext_declined = loop_stats.pop("extended_declined", 0)
    ext_filtered = loop_stats.pop("extended_members_filtered", 0)
    kept_tris = loop_stats.pop("kept_loop_tris", None)
    kept_loops = loop_stats.pop("kept_loop_count", 0)
    skipped_markers: dict[int, int] = {}
    for _o, mk, _n, _c, _refs, _w in records:
        if mk not in EXPORTED_SHORT_MARKERS and mk not in RELAXED_SHORT_MARKERS:
            skipped_markers[mk] = skipped_markers.get(mk, 0) + 1
    info = {
        "stage": "identity-raw-array",
        "element_decl": elem_decl,
        "node_points": len(points),
        "curve_entries": 0,
        "facet_candidates": n_hdrs + ext_candidates,
        "facet_records": len(records) + len(extended),
        "skipped_markers": skipped_markers,
        "node_bytes": len(payload),
        **raw_info,
        **loop_stats,
    }
    if extended:
        info["extended_header_records"] = len(extended)
        info["extended_header_triangles"] = ext_triangles
        if ext_declined:
            info["extended_header_declined"] = ext_declined
        if ext_filtered:
            info["extended_members_filtered"] = ext_filtered
    # One index space on this path (see the single-region note above).
    info["_space_offsets"] = (0,)
    if track_faces:
        info["_tri_face_ids"] = tri_face_ids
        info["_face_meta"] = face_meta
    if kept_tris:
        info["_kept_loop_tris"] = kept_tris
        info["_kept_loop_count"] = kept_loops
    return points, triangles, degenerate, info


# --- stage-9: the mixed-write stream's locator/predicate artifacts
# (stage 8, integrated 2026-11-12, #34) ---------------------------------
#
# The stage-8 census (scripts/triage/mixedwrite_decode.py,
# docs/evidence/2026-11-12-mixedwrite-reps.md) showed the walk-mismatch
# residue's payloads parse end-to-end with the COMMITTED write laws once
# three locator/predicate artifacts are fixed.  The functions below port
# the census's laws verbatim (not re-derived): the zero-block extent
# candidates (table_decode), the escape-pinned raw probe (raw_probe),
# the per-node law order table -> raw -> flat (decode_node), and the
# per-rep composition (audit_store), scoped to the walk-mismatch path
# and to the exporter's absorption/refs/triangulation gates.


def _token_counts_end(payload: bytes):
    """The position after the declared counts (the P1g prefix's end),
    or ``None`` when unreadable.  The mixed-write node decode pins the
    flat law's start and the zero-block extent candidates on this
    offset (the stage-8 decoder's ``counts_end``);
    :func:`_scan_token_nodes` validated the counts already, so ``None``
    here is unreachable behind it."""
    tok = payload.find(LIST_TOKEN)
    if not 0 <= tok <= 64:
        return None
    p = tok + 5
    try:
        _, p = read_count(payload, p)
        _, p = read_count(payload, p)
    except (IndexError, struct.error):
        return None
    return p


def _walk_table_region(payload: bytes, table_start: int, element_count: int):
    """Walk one 2-bit table + P1g count + f32 region, exactly.

    Returns ``(elements, skips, region_end, write_count)`` when the walk
    consumes exactly the declared region and every coordinate is finite
    and plausible (the stage-3b U1 gate), else ``None``.  This is the one
    walk shared by the committed extent law (:func:`_table_decode_extents`)
    and the attribute-header recovery (:func:`_attribute_table_decode`)
    so their gates cannot drift.
    """
    table_len = (element_count + 3) // 4
    if table_start + table_len >= len(payload):
        return None
    try:
        write_count, region_start = read_count(payload, table_start + table_len)
    except (IndexError, struct.error):
        return None
    if write_count > 3 * element_count:
        return None
    region_end = region_start + 4 * write_count
    if region_end > len(payload):
        return None
    pos = region_start
    elements = []
    skips = 0
    x = y = z = 0.0  # the initial LCP state is the origin (P1i)
    for i in range(element_count):
        v = (payload[table_start + i // 4] >> (2 * (i % 4))) & 3
        shape = SHAPES[v]
        if shape == 0:
            skips += 1
            elements.append((v, None))
            continue
        if pos + 4 * shape > region_end:
            return None
        if shape == 3:
            x, y, z = _f32(payload, pos), _f32(payload, pos + 4), _f32(payload, pos + 8)
        elif shape == 2:
            y, z = _f32(payload, pos), _f32(payload, pos + 4)
        else:
            z = _f32(payload, pos)
        vals = (x, y, z) if shape == 3 else ((y, z) if shape == 2 else (z,))
        if not all(_nice(c) for c in vals):
            return None
        pos += 4 * shape
        elements.append((v, (x, y, z)))
    if pos != region_end:
        return None
    return elements, skips, region_end, write_count


def _table_decode_extents(payload: bytes, element_count: int, counts_end: int):
    """The stage-3b table walk with the zero-block EXTENT as a
    candidate (stage-8 artifact 2; ported from
    ``mixedwrite_decode.table_decode`` — not re-derived).

    The committed :func:`layout` skips ALL consecutive zero groups
    after the counts; when the region opens with >= 16 full-write slots
    the 2-bit table's own leading bytes form whole zero groups, the
    skip overshoots INTO the table, and the P1g count reads misaligned
    (38/133 decoded table reps, 36 stores; 221df959's "declared 194").
    The extent law: the table may start at ``counts_end + 4*e`` for
    ``e`` in ``1..k`` (``k`` = the zero-group run after the counts);
    exactly one extent must yield the walk-exact decode (the walk
    consumes exactly the declared write count, every coordinate
    finite and plausible) — several decode, the extent stays
    fail-closed (ambiguous); none, this is not a table store.  The
    committed layout() is untouched: a store whose committed skip
    misaligns fails the primary walk and lands on this path, so the
    candidates cover the artifact's full incidence without re-routing
    walk-OK stores (measured: extents inside the zero block read a
    zero count and can never walk exact — the committed skip position
    is the only other candidate the law can select).

    Returns ``(extent, elements, skips, region_end_rel, write_count)``
    for the unique walk-exact extent, ``("ambiguous", results)`` when
    several decode, or ``None``.
    """
    if payload[counts_end : counts_end + 4] != b"\x00\x00\x00\x00":
        return None
    ext = 1
    while (
        payload[counts_end + 4 * ext : counts_end + 4 + 4 * ext]
        == b"\x00\x00\x00\x00"
    ):
        ext += 1
    table_len = (element_count + 3) // 4
    results = []
    for e in range(1, ext + 1):
        table_start = counts_end + 4 * e
        if table_start + table_len >= len(payload):
            continue
        walked = _walk_table_region(payload, table_start, element_count)
        if walked is None:
            continue
        elements, skips, region_end, wc = walked
        results.append((e, elements, skips, region_end, wc))
    if len(results) == 1:
        return results[0]
    if len(results) > 1:
        return ("ambiguous", results)
    return None


#: The post-count attribute header of the U3-variant family (dyn-30,
#: candidate): ``01 00 01 0k`` with ``k`` in 1..2 f32 components per
#: element.  The stage-7 container note measured the following array as
#: "PART 1" (element_count x f32 pairs on 14 stores, singles on one); the
#: dyn-30 measurement places the P1t table right after it.
ATTRIBUTE_HEADER = b"\x01\x00\x01"


def _attribute_table_decode(payload, element_count, poolv):
    """The post-count attribute-header layout (dyn-30, candidate).

    On the U3-variant family the two P1g counts are followed by the
    4-byte field ``01 00 01 0k`` (``k`` = 1 or 2 f32 components per
    element), the ``element_count * k`` f32 attribute array (the stage-7
    container note's "PART 1" pairs), one ``00`` byte and then the P1t
    2-bit table + P1g write count + point region.

    Fail-closed: the header must match exactly, the table must fit, the
    walk must be exact (:func:`_walk_table_region`), and when the store
    carries a pool the written points must absorb it (exact, or within
    :data:`NOISE_REL` for pools inside the committed cap).  Returns
    ``(elements, info)`` or ``None``.
    """
    counts_end = _token_counts_end(payload)
    if counts_end is None:
        return None
    hdr = payload[counts_end : counts_end + 4]
    if len(hdr) < 4 or hdr[:3] != ATTRIBUTE_HEADER or hdr[3] not in (1, 2):
        return None
    k = hdr[3]
    table_start = counts_end + 4 + 4 * element_count * k + 1
    if table_start >= len(payload) or payload[table_start - 1] != 0:
        return None
    walked = _walk_table_region(payload, table_start, element_count)
    if walked is None:
        return None
    elements, _skips, region_end, write_count = walked
    points = [pt for _v, pt in elements if pt is not None]
    if poolv and not _region_absorbs(points, poolv):
        return None
    return elements, {
        "table_bytes": (element_count + 3) // 4,
        "write_count": write_count,
        "region_bytes": 4 * write_count,
        "walk_end": region_end,
        "stage": "identity-attribute-table",
        "attribute_components": k,
    }


def _raw_escape_probe(payload: bytes, element_count: int):
    """The stage-4a raw-array start rule + fit rates on one node
    payload (ported from ``mixedwrite_decode.raw_probe``): the UNIQUE
    4-aligned start in ``[32, RAW_MAX_START]`` whose full elem_decl
    span fits and whose trail-escape byte ``payload[start +
    12*elem_decl]`` is ``0xFF``, with the per-triple nice rate (the
    scan's :func:`_raw_nice` predicate — 1e-6 floor kept verbatim) and
    the x-ascending rate.  Returns ``(start, nice_rate, asc_rate)`` or
    ``None`` (zero or several candidates — fail-closed)."""
    cands = [
        s
        for s in range(32, RAW_MAX_START + 1, 4)
        if s + 12 * element_count < len(payload)
        and payload[s + 12 * element_count] == 0xFF
    ]
    if len(cands) != 1:
        return None
    s = cands[0]
    nicec = 0
    xs = []
    for k in range(element_count):
        x, y, z = struct.unpack_from("<fff", payload, s + 12 * k)
        if _raw_nice(x) and _raw_nice(y) and _raw_nice(z):
            nicec += 1
        xs.append(x)
    rate = nicec / element_count
    asc = (
        sum(1 for a, b in zip(xs, xs[1:]) if b >= a - 1e-6) / (element_count - 1)
        if element_count > 1
        else 1.0
    )
    return s, rate, asc


def _region_absorbs(pts, poolv):
    """Whether ``pts`` absorbs the paired pool group's vertices — the
    exact-f32 test, then the stage-4b noise tolerance for pools within
    the committed 10,000-vertex cap (the store-level absorption
    semantics of :func:`_decode_mixedwrite`, applied to one region).
    An empty pool absorbs nothing (no evidence either way)."""
    pset = set(poolv)
    if not pset:
        return False
    pts_set = set(pts)
    missing = pset - pts_set
    if missing and len(pset) <= 10_000:
        missing = _tol_unmatched(missing, pts_set, stop_on_first=True)
    return not missing


def _flat_reading(payload: bytes, element_count: int, counts_end: int):
    """The flat law's reading: ``element_count`` full triples straight
    after the 4-B tail field (start pinned by ``counts_end``), ALL-nice
    under :func:`_nice` — the points list, or ``None`` when the span
    does not fit or any coordinate fails the predicate."""
    s = counts_end + 4
    if s + 12 * element_count <= len(payload) and element_count >= 2:
        pts = list(
            struct.iter_unpack("<fff", payload[s : s + 12 * element_count])
        )
        if all(_nice(x) and _nice(y) and _nice(z) for x, y, z in pts):
            return pts
    return None


def _decode_node_mixedwrite(payload: bytes, element_count: int, counts_end: int, poolv):
    """Decode one token-node payload with the stage-8 law set (ported
    from ``mixedwrite_decode.decode_node`` — not re-derived), in the
    census's order:

    (a) the stage-3b table law with the zero-block extent candidates
        (:func:`_table_decode_extents`);
    (b) the stage-4a raw law — the committed start rule and fit
        criteria (:data:`RAW_FIT_RATE`, the scan's :func:`_raw_nice`).
        The pool-absorption gate is NOT applied here: the composition
        judges absorption per rep (a multi-rep store's pool spans
        several regions);
    (c) the flat law (the stage-7 container PART-1 reading; stage-8
        artifact 3): ``element_count`` full triples straight after the
        4-B tail field — start pinned by ``counts_end``, NO escape
        required, no zero block or table — all-nice under
        :func:`_nice` (the exporter predicate; the raw scan's 1e-6
        floor rejects real near-zero coordinates on these stores),
        x-ascending >= :data:`RAW_FIT_RATE` OR the pool fully
        re-listed verbatim (junk spans absorb nothing and fail here).

    Returns ``(law, elements, pts, region_end_rel, write_count,
    failure)`` with ``law`` in ``{'table', 'raw', 'flat', None}``;
    ``elements`` is the (slot, point) element space (raw/flat elements
    are all written, the stage-6 raw path's shape)."""
    td = _table_decode_extents(payload, element_count, counts_end)
    if td is not None and td[0] != "ambiguous":
        _e, elements, skips, region_end, wc = td
        return (
            "table",
            elements,
            [pt for _v, pt in elements if pt is not None],
            region_end,
            wc,
            "",
        )
    if td is not None and td[0] == "ambiguous":
        return None, [], [], 0, 0, "table: ambiguous zero-block extent"
    probe = _raw_escape_probe(payload, element_count)
    if probe is not None:
        s, rate, asc = probe
        if rate >= RAW_FIT_RATE and asc >= RAW_FIT_RATE:
            pts = list(
                struct.iter_unpack("<fff", payload[s : s + 12 * element_count])
            )
            # Fase 3 L2 (#72, the S6 Dodge store anatomy): the raw-vs-
            # flat absorption tiebreak — the raw claim loses when a
            # flat reading exists that absorbs the PAIRED pool group
            # while the raw does not (evidence of absorption, not
            # probe order; measured on the Dodge Challenger's 43.88 MB
            # store: exactly 1 of the 501 raw claims flips, the
            # group-266 node whose casual 0xFF at the region boundary
            # stole the start 12 bytes past the flat reading and
            # dropped its first triple).  The store-level judgment
            # stays per rep below; stores whose raw region absorbs its
            # paired pool keep their committed decode verbatim.  Kept by
            # N-623 (#909, dyn-808): it flips 8 nodes on 2 Dev parts and
            # changes their export; pinned by the fixture
            # ``geometry-composite-law-mixedwrite-flat-tiebreak``.
            if not _region_absorbs(pts, poolv):
                flat_pts = _flat_reading(payload, element_count, counts_end)
                if flat_pts is not None and _region_absorbs(flat_pts, poolv):
                    return (
                        "flat",
                        [(0, pt) for pt in flat_pts],
                        flat_pts,
                        counts_end + 4 + 12 * element_count,
                        3 * element_count,
                        "",
                    )
            return (
                "raw",
                [(0, pt) for pt in pts],
                pts,
                s + 12 * element_count,
                3 * element_count,
                "",
            )
    pts = _flat_reading(payload, element_count, counts_end)
    if pts is not None:
        xs = [p[0] for p in pts]
        asc = (
            sum(1 for a, b in zip(xs, xs[1:]) if b >= a - 1e-6)
            / (element_count - 1)
        )
        pset = set(poolv)
        hits = len(pset & set(pts))
        if asc >= RAW_FIT_RATE or (pset and hits == len(pset)):
            return (
                "flat",
                [(0, pt) for pt in pts],
                pts,
                counts_end + 4 + 12 * element_count,
                3 * element_count,
                "",
            )
    if probe is not None:
        s, rate, asc = probe
        return (
            None,
            [],
            [],
            0,
            0,
            f"raw-weak-fit@{s} nice={rate:.4f} asc={asc:.4f}",
        )
    return None, [], [], 0, 0, "table: no walk-exact zero-block extent"


def _is_forced_surplus(missing_count, distinct_count, elem, pts_count):
    """Whether a rep's missing set is exactly the pigeonhole-forced
    surplus (N-231 #814): positive, equal to ``distinct - elem``, and
    every declared element slot written (no skip slots)."""
    return (
        missing_count > 0
        and missing_count == distinct_count - elem
        and pts_count == elem
    )


def _decode_mixedwrite(
    data, lo: int, hi: int, groups, seam_area=None, relist_skip=False, track_faces=False
):
    """The stage-8 mixed-write per-rep composition (stage 9, #34): the
    stage-5 per-rep decomposition applied to the walk-mismatch residue
    over the FULL-body window, with the stage-8 locator/predicate laws
    per node (:func:`_decode_node_mixedwrite`).

    Rep k = (pool group k, the token node immediately preceding that
    group's wrapper — the measured order, 2026-11-18 #50 B3 —, that
    node's record territory ``[region_end_k, next token node)``).
    The store exports only when EVERY pool vertex is absorbed by its
    paired rep's region (exact f32, then the stage-4b noise
    tolerance capped at 10,000-vertex pools): vertices re-listed only
    by the ``05 08 01`` sub-node records have unpinned element indices
    and keep the store fail-closed for export (the stage-8 note's
    integration item (e)).  Bounded forced-surplus waiver (N-231 #814;
    dyn-168 design, dyn-183 census: 1 forced store in the 101-part
    L2-fail frame, bad44bdf only): a rep's missing set is waived only
    when it is exactly the pigeonhole surplus
    ``len(distinct) - rep["elem"]`` and every declared slot is written
    (``len(rep["pts"]) == rep["elem"]``); those surplus vertices stay
    unexported (no appended slot or invented index) and the count rides
    ``pool_vertices_unabsorbed_surplus``.  Any other uncovered vertex
    keeps the fail-closed raise verbatim.  Per rep: the M2b refs
    gate against the rep's own element count, records parsed with the
    committed width laws, strip/polygon triangulation; merged meshes
    concatenate the exported reps' written points.  A rep whose gated
    references leave its own element space stays unexported with the
    reason named (stage-5 per-rep fail-closed); a group whose rep node
    is missing or was already claimed by an earlier group stays
    unexported too.

    Raises :class:`ExportError` (``undecoded-variant``) with the
    specific gap when no node decodes, absorption is not established,
    or no rep exports."""
    poolv = [v for g in groups for v in g.vertices]
    pool_set = set(poolv)
    nodes = _scan_token_nodes(data, lo, hi)
    # The rep pairing (2026-11-18, #50 B3; see _decode_per_rep): group
    # k pairs with the token node immediately preceding its wrapper.
    # The flat law's absorption gate uses that group's vertices only —
    # a multi-rep store's whole pool cannot re-list in one region.
    rep_nodes = _rep_node_positions(nodes, groups)
    pool_by_node = {}
    for k, node in enumerate(rep_nodes):
        if node is not None and node not in pool_by_node:
            pool_by_node[node] = k
    decoded: dict[int, dict] = {}
    law_counts = {"table": 0, "raw": 0, "flat": 0}
    node_failures = []
    for npos, payload, c1, _c2 in nodes:
        counts_end = _token_counts_end(payload)
        if counts_end is None:  # unreachable behind _scan_token_nodes
            continue
        k = pool_by_node.get(npos)
        node_poolv = list(groups[k].vertices) if k is not None else []
        law, elements, pts, region_end_rel, wc, failure = _decode_node_mixedwrite(
            payload, c1, counts_end, node_poolv
        )
        if law is None:
            node_failures.append(f"node@{npos}: {failure}" if failure else f"node@{npos}: undecoded")
            continue
        law_counts[law] += 1
        decoded[npos] = {
            "pos": npos,
            "payload": payload,
            "elem": c1,
            "law": law,
            "elements": elements,
            "pts": pts,
            # absolute end of the point region (the territory start)
            "region_end": npos + 4 + region_end_rel,
            "write_count": wc,
        }
    if not decoded:
        raise ExportError(
            "undecoded-variant",
            f"the stage-8 mixed-write per-rep composition decodes none "
            f"of the {len(nodes)} token nodes over the full-body "
            f"window (table/raw/flat laws; "
            f"{'first: ' + node_failures[0] if node_failures else 'no token nodes'})",
        )
    # Store-level absorption precondition: every pool vertex in its
    # PAIRED rep's region (exact f32, then the stage-4b noise
    # tolerance; the census measured exact f32 on all 81).  Vertices no
    # region re-lists are usually the sub-node record route's residue —
    # their element slots are unpinned, the store stays fail-closed
    # (named) — except the exact pigeonhole forced surplus waived below.
    uncovered = 0
    unabsorbed_surplus = 0
    for k, g in enumerate(groups):
        node = rep_nodes[k]
        rep = decoded.get(node) if node is not None else None
        distinct = set(g.vertices)
        if rep is None:
            uncovered += len(distinct)
            continue
        pts_set = set(rep["pts"])
        missing = distinct - pts_set
        if missing and len(distinct) <= 10_000:
            missing = _tol_unmatched(missing, pts_set)
        # Bounded forced-surplus waiver (dyn-168 design, N-231 #814):
        # pigeonhole forces |distinct| - elem uncovered vertices when a
        # rep declares fewer element slots than distinct pool vertices,
        # and every slot is written (no skip slots).  Waive only that
        # exact forced surplus; the uncovered surplus vertices stay
        # unexported (no appended slot, no invented element index) and
        # the count rides info.  Any other missing vertex keeps the
        # fail-closed raise verbatim.
        if _is_forced_surplus(
            len(missing), len(distinct), rep["elem"], len(rep["pts"])
        ):
            unabsorbed_surplus += len(missing)
            continue
        uncovered += len(missing)
    if uncovered:
        raise ExportError(
            "undecoded-variant",
            f"the stage-8 mixed-write per-rep composition does not "
            f"establish pool absorption: {uncovered} of {len(pool_set)} "
            f"pool vertices are absent from every decoded rep region "
            f"({len(decoded)} law-decoded reps for {len(groups)} pool "
            "groups; vertices re-listed only by the 05 08 01 sub-node "
            "records have unpinned element indices — fail-closed for "
            "export until the sub-node element-index law pins them)",
        )
    points: list = []
    triangles: list = []
    tri_face_ids: list[int] = []
    tracker = _FaceTracker() if track_faces else None
    degenerate = 0
    loop_stats = {"loops_exported": 0, "loops_curve_entry": 0}
    skipped_markers: dict[int, int] = {}
    facet_candidates = 0
    facet_records = 0
    write_count = 0
    table_bytes = 0
    element_decl = 0
    curve_entries = 0
    node_bytes = sum(len(d["payload"]) for d in decoded.values())
    # N1 (2026-11-18 review): the per-rep path exports the extended
    # family too, so its summary must name it like the single-rep path.
    ext_records = 0
    ext_triangles = 0
    ext_declined = 0
    ext_filtered = 0
    reps_unexported = []
    reps_dup_pin = []
    reps_kept_tris = []
    kept_loop_count = 0
    space_offsets = []
    reps_decoded = 0
    reps_exported = 0
    scanned_positions = [npos for npos, _p, _c1, _c2 in nodes]
    for k, node in enumerate(rep_nodes):
        if node is None:
            reps_unexported.append(
                f"rep {k}: the pool group's rep node (missing) has no "
                "law-decoded region (per-rep absorption unestablished)"
            )
            continue
        d = decoded.get(node)
        if d is None:
            reps_unexported.append(
                f"rep {k}: the pool group's rep node at {node} has no "
                "law-decoded region (per-rep absorption unestablished)"
            )
            continue
        reps_decoded += 1
        # A rep's territory ends at the NEXT TOKEN NODE (decoded or
        # not), so an undecoded node's records are never attributed to
        # its predecessor.
        nxt_candidates = [p for p in scanned_positions if p > d["pos"]]
        nxt = min(nxt_candidates) if nxt_candidates else hi
        records, n_hdrs = parse_strip_records(
            data, d["region_end"], nxt, d["elem"], elements=d["elements"]
        )
        ext_k, ext_cands = parse_extended_facet_records(
            data,
            d["region_end"],
            nxt,
            d["elem"],
            elements=d["elements"],
            shipped_spans=_short_record_spans(data, d["region_end"], nxt, records),
        )
        grefs = [
            r for _o, mk, _n, _c, refs, _w in records if mk in GATED for r in refs
        ]
        grefs += [r for rec in ext_k for r in rec.refs]
        if grefs and max(grefs) >= d["elem"]:
            mx = max(grefs)
            reps_unexported.append(
                f"rep {k}: facet references beyond the rep's element "
                f"space (max ref {mx} >= element count {d['elem']}, "
                "M2b identity per rep)"
            )
            continue
        base = len(points)
        space_offsets.append(base)
        tri_k, deg_k, stats_k = _triangulate(
            d["elements"],
            records,
            extended=ext_k,
            seam_area=seam_area,
            relist_skip=relist_skip,
            track_faces=track_faces,
            tracker=tracker,
        )
        # The dup-pin weld is per loop (see _decode_per_rep).
        if "dup_pin" in stats_k:
            reps_dup_pin.append((base, stats_k.pop("dup_pin")))
        if "kept_loop_tris" in stats_k:
            # The Fase 3 L1 relist-skip post-pass (see
            # decode_composite_store): the rep's kept primary loops'
            # triangles ride to the store level with this rep's point
            # offset, exactly like the dup-pin weld above.
            reps_kept_tris.append((base, stats_k.pop("kept_loop_tris")))
            kept_loop_count += stats_k.pop("kept_loop_count", 0)
        extra_pts = stats_k.pop("_extra_points", ())
        points += d["pts"]
        if extra_pts:
            points.extend(extra_pts)
        triangles += [(a + base, b + base, c + base) for a, b, c in tri_k]
        if track_faces:
            tri_face_ids += stats_k.pop("_tri_face_ids", [])
        degenerate += deg_k
        loop_stats["loops_exported"] += stats_k["loops_exported"]
        loop_stats["loops_curve_entry"] += stats_k["loops_curve_entry"]
        # The primary-seam counters are per rep (each rep's
        # ``_triangulate`` assembled its own mesh) and sum at the store
        # level; a zero never enters ``info`` (passing rows unchanged).
        # The relaxed-family counters sum the same way (T3, #61).
        for _key in (
            "repeated_vertex_filtered",
            "primary_loop_skips",
            "primary_loop_kept",
            "relist_forced",
            "relaxed_loops_accepted",
            "relaxed_loops_declined",
        ):
            if _key in stats_k:
                loop_stats[_key] = loop_stats.get(_key, 0) + stats_k.pop(_key)
        ext_records += len(ext_k)
        ext_triangles += stats_k.pop("extended_triangles", 0)
        ext_declined += stats_k.pop("extended_declined", 0)
        ext_filtered += stats_k.pop("extended_members_filtered", 0)
        facet_candidates += n_hdrs + ext_cands
        facet_records += len(records) + len(ext_k)
        write_count += d["write_count"]
        if d["law"] == "table":
            table_bytes += (d["elem"] + 3) // 4
        element_decl += d["elem"]
        curve_entries += len(d["elements"]) - len(d["pts"])
        reps_exported += 1
        for _o, mk, _n, _c, _refs, _w in records:
            if mk not in EXPORTED_SHORT_MARKERS and mk not in RELAXED_SHORT_MARKERS:
                skipped_markers[mk] = skipped_markers.get(mk, 0) + 1
    if not points:
        raise ExportError(
            "undecoded-variant",
            f"the stage-8 mixed-write per-rep composition exports no "
            f"rep: {'; '.join(reps_unexported) or 'no reps'}",
        )
    # The dup-pin weld at the store level (see _decode_per_rep).
    curve_entry_law = 0
    dup_pin_split = 0
    for b, c in reps_dup_pin:
        if not c["loops"]:
            continue
        triangles += [(a + b, s + b, t + b) for a, s, t in c["triangles"]]
        if track_faces:
            tri_face_ids += c.get("tri_face_ids", [])
        degenerate += c["degenerate"]
        dup_pin_split += c.get("split_skips", 0)
        loop_stats["loops_exported"] += c["loops"]
        loop_stats["loops_curve_entry"] -= c["loops"]
        curve_entry_law += c["loops"]
    if dup_pin_split:
        loop_stats["curve_entry_split_skips"] = dup_pin_split
    info = {
        "stage": "identity-mixedwrite-reps",
        "element_decl": element_decl,
        "node_points": len(points),
        "curve_entries": curve_entries,
        "write_count": write_count,
        "table_bytes": table_bytes,
        "facet_candidates": facet_candidates,
        "facet_records": facet_records,
        "skipped_markers": skipped_markers,
        "node_bytes": node_bytes,
        "reps_decoded": reps_decoded,
        "reps_exported": reps_exported,
        "reps_unexported": len(reps_unexported),
        "rep_reasons": reps_unexported,
        "rep_laws": law_counts,
        **loop_stats,
    }
    if ext_records:
        info["extended_header_records"] = ext_records
        info["extended_header_triangles"] = ext_triangles
        if ext_declined:
            info["extended_header_declined"] = ext_declined
        if ext_filtered:
            info["extended_members_filtered"] = ext_filtered
    if curve_entry_law:
        info["curve_entry_law"] = "e0b-dup-pin"
        info["loops_curve_entry_exported"] = curve_entry_law
    # The disjoint per-rep index spaces, in emission order (see the
    # _decode_per_rep note above).
    info["_space_offsets"] = tuple(space_offsets)
    if track_faces:
        info["_tri_face_ids"] = tri_face_ids
        info["_face_meta"] = tracker.meta
    if reps_kept_tris:
        info["_kept_loop_tris"] = [
            (a + b, s + b, t + b) for b, tris in reps_kept_tris for a, s, t in tris
        ]
        info["_kept_loop_count"] = kept_loop_count
    if unabsorbed_surplus:
        info["pool_vertices_unabsorbed_surplus"] = unabsorbed_surplus
    return points, triangles, degenerate, info


def _cross_zero(a, b, c):
    ab = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    ac = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    cross = (
        ab[1] * ac[2] - ab[2] * ac[1],
        ab[2] * ac[0] - ab[0] * ac[2],
        ab[0] * ac[1] - ab[1] * ac[0],
    )
    return cross == (0.0, 0.0, 0.0)
