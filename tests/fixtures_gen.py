"""Seeded synthetic fixture generator for CATIA V5-shaped files (A2, #12).

The real corpus is gitignored and never present in CI (Spec A #8,
ADR-0003); every test assembles its fixtures from the documented
structures instead. This module is the single generator: byte assembly
primitives, a seeded deterministic front end, and the named corrupted
variants that cover the fitness error-classification classes.

Structural facts exercised (evidence notes, byte ranges):

- 32-byte header: magic ``V5_CFV2\\0`` (bytes 0-8), big-endian dword8
  (bytes 8-12), big-endian dword12 (bytes 12-16, == file size - dword8,
  law H1), eight ``0xFF`` bytes (bytes 16-24) — or, in the dual-region
  variant, two more big-endian dwords — zeros (bytes 24-32).
- Container-name table records (B1 record layout, little-endian): the
  40-byte prefix with constants f5=``0x006c0001``, f6=2, f8=0 and the
  f9 anchor ``0x20810002``, two NUL-terminated ASCII names zero-padded
  to a multiple of 8 (law T1), the constant 8-byte tail, and a 16-byte
  GUID.
- CNEXTINFOS version-marker line after the table region.
- Writer registration block ``[0x4e][u32le 17]"DASSAULT-SYSTEMES"[u32le
  5]"CATIA"[u32le 6]"041803"`` in the payload (B1).
- Trailer: the last 36 bytes, seven big-endian dwords A..G (A=1,
  C==D, E=0, G==dword12) plus the ``CB__END\\0`` marker (B1).
- Identity block with the save-time document name (C3, payload-blocks).

Determinism: the generator is a pure function of ``(kind, seed,
variant)`` — same inputs, byte-identical output. The seed drives the
GUIDs, the payload filler and the table padding only; the structural
skeleton (names, framing, laws) is fixed so every fixture stays
genuine-shaped.

Corrupted variants (fitness classification classes, #14/#26; measured
by ``tests/test_fixturegen.py``):

- ``bad-magic``        -> missing-invariant (``magic-v5-cfv2`` fires).
- ``truncated-table``  -> the record region is cut mid-record with
  dword12 re-patched to the truncated size but the trailer's G field
  left stale: the H1 chain breaks and ``tail-region-chain`` fires
  (missing-invariant). A chain-*consistent* truncation classifies
  clean — partial tables are a legitimate corpus shape (B1/C1b) —
  which the test suite pins as documented parser behavior.
- ``missing-trailer``  -> parser reports ``trailer: null``; legitimate
  shape (262 corpus files), so the expected classification is clean.
- ``junk-payload``     -> random filler in the opaque payload region;
  the parser does not interpret it, so the expected class is clean
  (robustness against false failures).
- ``oversized-dword``  -> header dword8 > file size; missing-invariant
  (``header-dword-below-file-size`` fires).
- ``short-file``       -> fewer than 32 bytes; the parser refuses with
  ``NotACatiaContainerError`` (a ``ValueError`` subtype), i.e. the
  ``not-catia-container`` class (corpus junk behavior, #26).

Valid variants: ``None`` (ff x 8 header) and ``dual-region`` (the
146-file header generation) — both clean.

Geometry-bearing variants (G4, #32): the payload carries a synthetic
CATStdCont-shaped nested V5_CFV2 stream store (G1/G2/G3 decode model)
whose known f32le pool, ``01 06`` count group and 0x4a/0x4c facet
records mirror the corpus worked example ``10b9ae4a3cd58298`` — the
20 x 100 x 60 box whose six facet records decode to its six faces only
under LEXICOGRAPHIC RANK references (G3 claim F2b), here split into 4 x
0x4a triangle-strip faces and 2 x 0x4c closed-polygon faces (12
triangles, a closed oriented manifold). The pool's walk order is the
corpus box's deliberately non-lexicographic order so the export exercises
the lex-rank mapping (correction C8).

- ``geometry``                  -> valid; exports 12 triangles, closed
  manifold, no warnings.
- ``geometry-open-shell``       -> valid-shaped; the x=20 face record is
  dropped (G3 F6's real sheet-like open shells) and one well-formed
  0x41 triangle-list record carries a degenerate all-same-rank loop
  (skipped per F7): exports 10 triangles with the ``open-shell``,
  ``unresolved-facet-family`` and ``degenerate-triangles-skipped``
  warning classes.
- ``geometry-bad-nested-magic`` -> the nested store's V5_CFV2 magic is
  corrupted in place: no store header, and the CB0001 catalog is not
  re-validatable as a header-less store either -> ``missing-geometry-
  store``.
- ``geometry-truncated-pool``   -> the pool group's count field says 8
  but only 6 vertex records precede the facet region -> ``malformed-
  pool-group`` (G2 P2g violation).
- ``geometry-out-of-range-refs``-> one facet reference points past the
  pool -> ``undecoded-variant`` (G3 open question 2).
- ``geometry-nan-coords``       -> one pool vertex carries a NaN f32le
  coordinate -> ``malformed-pool-vertex`` (G2 P3 violation).
- ``geometry-missing-facet-payload`` -> every facet record is cut after
  its count byte, before its references: no parse survives the tiling
  law -> ``undecoded-variant`` (no exportable facet content).
- ``geometry-composite-index-space`` -> an ``01 02`` edge-group wrapper
  (G3 F8's 6-byte ``02 02 (u16be)(u16be)`` records) marks the composite
  index space -> ``undecoded-variant`` (open question 1).

Non-composite parity shapes (V2 #41, the harness-gap fixtures: the
decision paths the first export parity run left unexercised):

- ``geometry-u16be-facets``     -> the box's six faces re-encoded with
  u16be references over a 300-vertex pool (the 8 corners + 292
  lex-smaller fillers): the P1g ff-escaped count (> 255) and the F1w
  clean-store width law (every record's u8 count windows fail the
  count law, the u16be parse tiles exactly -> the unanimous vote sets
  prefer=2) -> exports 12 triangles + the ``unused-pool-vertices``
  warning (292 unreferenced fillers).
- ``geometry-degenerate-cross`` -> a 9th pool vertex collinear on the
  z=0 face's diagonal and the face's strip re-threaded through it:
  one strip triangle has three DISTINCT vertices and an exactly-zero
  cross product -> skipped by the ``(0.0, 0.0, 0.0)`` tuple equality
  (the G3 F7 arm the repeated-vertex fixture does not reach) ->
  exports with the ``degenerate-triangles-skipped`` and
  ``unused-pool-vertices`` warnings.
- ``geometry-second-store-exports`` -> two ``CATStdCont`` blocks: the
  first store's catalog tail matches neither recovery family (the
  shipped ``malformed-store-header`` rejection) and the second store
  is canonical -> the first exportable store wins, summary
  ``store_ordinal`` = 1 and the rejection never surfaces (the twin's
  candidate-walk law).

Recovery variants (G6 stage 3a, #34 — the locator recovery extension;
each is the fixture twin of a stage-1 census recovery family):

- ``geometry-seebody-store``    -> the store sits in a ``CATSeeBodyCont``
  block and no ``CATStdCont`` block exists (census case 03efd608,
  no_stdcont family): the container probe recovers it -> exports 12
  triangles, summary ``store_recovery`` = seebody/shipped.
- ``geometry-xdoclink-store``   -> a store-less ``CATStdCont`` block and
  the store in a ``CATXDocLinkCont`` block (census case 01f2a48c,
  next_block_store family, R19) -> exports via the xdoclink probe,
  ``store_recovery`` = xdoclink/shipped.
- ``geometry-overshoot-tail``   -> the stdcont store's ``dword8``
  overshoots the catalog magic by 9 B (G1 correction C3; the shipped
  tail runs past ``CB__END``) -> the relaxed tail law recovers it,
  ``store_recovery`` = stdcont/overshoot.
- ``geometry-padded-tail``      -> the stdcont store's catalog trailer
  sits inside the tail, zero-padded to dword12 = 128 (G1 padded-tail
  variant) -> relaxed tail law ends the tail at its ``CB__END``,
  ``store_recovery`` = stdcont/padded.
- ``geometry-seebody-composite``-> a seebody store carrying the ``01 02``
  edge group: recovered, then the composite gate fires ->
  ``undecoded-variant`` with the recovery named on the error detail.
- ``geometry-seebody-empty``    -> a ``CATSeeBodyCont`` block carrying no
  store (census case 084841b3): the probe matches nothing, fail-closed
  -> ``missing-geometry-store``.
- ``geometry-othercontainer-store`` -> the store in a
  ``CATBRepModeContainer`` block (stage-12 #34: the other-container
  probe family, the census's dominant recovery region) -> exports via
  the stage-12 probe, ``store_recovery`` = other-container/shipped
  with ``container_name`` = CATBRepModeContainer.
- ``geometry-overshoot-bad-tail`` -> an overshoot store whose corrected
  tail also violates N6 (C != D): neither tail family recovers,
  fail-closed -> ``malformed-store-header``.
- ``geometry-othercontainer-composite`` -> the composite-gate store
  inside a ``CATBRepModeContainer`` block: recovered by the stage-12
  probe, then the composite gate fires -> ``undecoded-variant`` naming
  the block on the error detail.
- ``geometry-othercontainer-bad-tail`` -> the neither-family-recovers
  store inside a ``CATBRepModeContainer`` block: the stage-12 probe
  raises the shipped ``malformed-store-header`` rejection (fail-closed
  — the same rules as the named families).
- ``geometry-othercontainer-behind-empty-stdcont`` /
  ``geometry-stdcont-precedence`` -> the stage-12 probe fires only
  when nothing located before it (a store-less ``CATStdCont`` block
  does not block the probe) and never overrides a located
  ``CATStdCont`` store.
"""

from __future__ import annotations

import math
import random
import struct

MAGIC = b"V5_CFV2\x00"
CNEXTINFOS_LINE = (
    b"NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-SafeEarlyBlock-"
    b"StrongEarly&V5R21SP0HF0 built on 01-15-2014.20.00"
)
TRAILER_MARKER = b"CB__END\x00"

#: Constants of the B1 record layout (all little-endian prefix fields).
RECORD_F5 = 0x006C0001
RECORD_ANCHOR = 0x20810002  # f9, bytes 02 00 81 20 little-endian
RECORD_TAIL = b"\x03\x00\xf7\x00\x03\x00\x00\x00"
TABLE_ID_CONTAINERS = 0x00030001

#: Record name pairs by kind: CATPrtCont present -> kind "part" per the
#: kind-law evidence note (K1); CATProdCont/CATMechProdCont without
#: CATPrtCont -> product.
KIND_RECORDS: dict[str, tuple[tuple[str, str], ...]] = {
    "part": (
        ("CATPrtCont", "CATProdCont"),
        ("CATFeatCont", "CATPrtCont"),
        ("CGMGeom", "CATContainer"),
    ),
    "product": (
        ("CATProdCont", "CATContainer"),
        ("CATMechProdCont", "CATContainer"),
    ),
}

VALID_VARIANTS = (
    None,
    "dual-region",
    "geometry",
    "geometry-open-shell",
    # Non-composite parity shapes (V2 #41): the harness-gap fixtures
    # (the u16be clean-store width law + the P1g ff-escaped pool count,
    # the zero-cross degenerate skip, the multi-store candidate walk).
    "geometry-u16be-facets",
    "geometry-degenerate-cross",
    "geometry-second-store-exports",
    # The writer lists a facet of a clean store twice (#1196): the
    # stage-15 dedup solves the first and the third, declines the second,
    # and does not run on the last.
    "geometry-relisted-facet",
    "geometry-relisted-facet-fin",
    "geometry-relisted-facet-two-boxes",
    "geometry-relisted-facet-extended",
    # Exact B-spline surface fallback (2026-11-19): a CATPrtCont block
    # with one a5 03 34 degree-5 C2 surface record and no facet store —
    # the export path tessellates it (surface-head/tessellation notes).
    # The bulged twin adds a smooth interior z-dome peaking away from the
    # corners so interior (u, v) contraction parity is exercised.
    "geometry-surface-bspline",
    "geometry-surface-bspline-bulged",
    # Subtype-4 patch grammar (2026-11-19): a CATPrtCont block with one
    # a5 03 34 patch record — u degree 5, a stored v degree, optional
    # rational weights — and no facet store; the export path tessellates
    # it (join-order probe note).
    "geometry-surface-patch",
    "geometry-surface-patch-rational",
    # Structured point-grid fallback (2026-11-19): a CATPrtCont block
    # with a chained ``e5 0d`` run whose record payload carries a
    # row-major 4x5 f64 point net and no facet store and no a5 frame —
    # the export path triangulates it (candidate connectivity, the
    # grid-meshing note).
    "geometry-point-grid",
    # Display-carrier fallback (2026-11-19): a CATPrtCont block with
    # decoded carriers but no surface and no grid reading — the profile
    # point variant carries a 6-point f64 run (below the >=3x3 grid
    # shape), the curve variant carries 33 3X records whose law-holding
    # 33 32 line pins one segment while a law-failing twin, a circle
    # center and an undecoded 33 36 record exercise the gates.  The
    # export returns points + curve_segments, never a triangle
    # (docs/evidence/2026-11-19-no-surface-fallback.md).
    "geometry-no-surface-points",
    "geometry-no-surface-curves",
    # N-603 (#900): a clean pool with no facets beside an unwrapped
    # ``01 01`` polyline list in the same CATPrtCont region; the
    # references resolve as the pool's lex ranks (F2/E2), so the display
    # draws their segments, and the out-of-pool and coincident records
    # contribute nothing.
    "geometry-no-surface-polyline",
    # An E5 body with two faces on a class-0xcc torus (#1197).
    "geometry-e5-torus-cap",
    # Composite-law variants (G6 stage 2c/3d, #34): the identity law
    # decodes both forms; slanted quads, curve-entry loops and the
    # u16be no-repeat rule are the law's shapes.
    "geometry-composite-law",
    # Stage-3a recovery variants (#34): valid-shaped, export pass.
    "geometry-seebody-store",
    "geometry-xdoclink-store",
    "geometry-overshoot-tail",
    "geometry-padded-tail",
    # Stage-12 recovery variants (#34, 2026-11-13): the store in a
    # CATBRepModeContainer block (the other-container probe family —
    # the corpus's dominant recovery region, census section 2), behind
    # a store-less CATStdCont block, and the stdcont-precedence pin.
    "geometry-othercontainer-store",
    "geometry-othercontainer-behind-empty-stdcont",
    "geometry-stdcont-precedence",
    "geometry-self-named-store",
    # Stage-13 second-chance element-space positives (#34, 2026-11-13):
    # the composite element-space structure WITHOUT its routing markers
    # (no `01 02` edge group / opener) — the clean path fails with the
    # no-pool or refs-beyond raise and the second-chance route re-routes
    # to the unchanged composite decode (the stage-13 finding).
    "geometry-unrouted-elementspace-refs-beyond",
    "geometry-unrouted-elementspace-no-pool",
    # dyn-77 opt-in record-set pilot: two independent token-node record
    # sets, no pool group (default exports set 0 only; the opt-in path
    # exports both).  The malformed-second variant keeps the default
    # export unchanged and makes the opt-in path fail closed.
    "geometry-unrouted-elementspace-two-record-sets",
    "geometry-unrouted-elementspace-two-record-sets-malformed-second",
    # W1-B multi-region second chance (N-621, #907): two periods, each
    # its own token node and records; the single-rep reading stays not
    # manifold and the per-period reading is adopted.
    "geometry-unrouted-elementspace-multi-region",
    # Stage-3d identity-law variants (#34): both forms export under the
    # table walk + element-index refs.
    "geometry-composite-law-big",
    "geometry-composite-law-slanted",
    "geometry-composite-law-curve-entries",
    "geometry-composite-law-u16be",
    # The 0x49 triangle-list family (2026-11-18): its record carries no
    # count table (u16be refs, three per triangle, n == 3*ty); the
    # composite path exports it on the 0x42 terms.
    "geometry-composite-law-0x49",
    "geometry-composite-law-0x49-primary-filter",
    # Stage-5 law variants (#34, 2026-11-12): the stage-4b width laws
    # (u24be for element counts above 65,535; the plane tiebreak over
    # interleaved families) and the per-rep decomposition (a rep that
    # does not absorb stays unexported).
    "geometry-composite-law-u24be",
    "geometry-composite-law-width-plane",
    "geometry-composite-law-multi-rep",
    "geometry-composite-law-multi-rep-partial",
    # Stage-6 law variant (#34, 2026-11-12): the stage-4a raw-array law
    # (the walk-mismatch residue exports through the trail-escape-pinned
    # raw f32 triples).
    "geometry-composite-law-raw-array",
    # Stage-9 law variants (#34, 2026-11-12): the stage-8 mixed-write
    # locator/predicate artifacts — the STRIP_RE false match inside the
    # point region truncates the single-rep window (the full-body per-
    # rep scan recovers it), the zero-block extent candidates fix the
    # layout() overshoot, the flat law decodes the near-zero coordinates
    # the raw scan's 1e-6 floor rejects, and the per-rep composition
    # exports multi-rep walk-mismatch stores.
    "geometry-composite-law-raw-array-strip-false-match",
    "geometry-composite-law-table-overshoot",
    "geometry-composite-law-flat-near-zero",
    "geometry-composite-law-mixedwrite-multi-rep",
    # N-231 (#814, dyn-855): the bounded forced-surplus waiver — rep 0's
    # pool carries 13 distinct vertices (all 12 re-listed written points
    # plus one surplus) against 12 declared elements, so the missing set
    # is exactly the pigeonhole surplus and the waiver exports it named.
    "geometry-composite-law-mixedwrite-forced-surplus",
    # The #72 raw-vs-flat absorption tiebreak (Fase 3 L2; pinned
    # N-623, #909): a stray 0xFF one triple past the flat region pins
    # the raw start 12 bytes late; the raw claim misses the pool's
    # first corner, the flat reading absorbs it -> the flat reading wins.
    "geometry-composite-law-mixedwrite-flat-tiebreak",
    # Stage-10 E0-b dup-pin variants (#34, 2026-11-12; RELAXED stage-15
    # 2026-11-13 owner-authorized — the battery criterion removed): the
    # positives fire; the non-empty / multi-rep-conservative negatives
    # keep the E0 whole-store rule, the unpinnable negatives keep the
    # fail-closed arm, and the nonplanar / normal-less shapes now
    # EXPORT under the relaxed law (their old conservative response is
    # the overturned stage-10 behavior — the re-scoped tests pin the
    # fire).
    "geometry-composite-law-e0b-dup-pin",
    "geometry-composite-law-e0b-degenerate-split",
    "geometry-composite-law-e0b-single-loop",
    "geometry-composite-law-e0b-nonplanar",
    "geometry-composite-law-e0b-normal-less",
    "geometry-composite-law-e0b-nonempty",
    "geometry-composite-law-e0b-mesh-guard",
    "geometry-composite-law-e0b-multi-rep-conservative",
    "geometry-composite-law-e0b-multi-rep-unsupported-veto",
    "geometry-composite-law-e0b-unpinnable",
    "geometry-composite-law-e0b-nonplanar-refused",
    "geometry-composite-law-e0b-multi-rep-relaxed",
    # Stage-15 unordered-triangle dedup variants (#34, 2026-11-13, the
    # stage-14 review F1 family): the positive fires on a not-manifold
    # mesh whose duplicate unordered triple resolves it; the manifold
    # two-sided sheet never fires (a passing store's row must not
    # change), the insufficient-duplicates store declines fail-closed,
    # and the degenerate-skip store fires while the pre-existing skips
    # stay a separate gate check (the b912cbef shape).
    "geometry-composite-law-dedup-unordered",
    "geometry-composite-law-dedup-manifold-no-fire",
    "geometry-composite-law-dedup-declined",
    "geometry-composite-law-dedup-degenerate",
    "geometry-composite-law-dedup-coord-relist",
    # Primary-emit seam variants (2026-11-18, #34): a tiny fin loop
    # over a twice-used box edge is dropped (mesh manifold) while a
    # large one is kept and, when both appear, the store declines the
    # seam fail-closed (pre-seam emission returned unchanged).
    "geometry-composite-law-primary-seam-tiny",
    "geometry-composite-law-primary-seam-declined",
    # The seam's two keep arms alone (N-610, #902): one large loop
    # over a twice-used box edge — kept and named (not manifold), or
    # skipped by the re-listed-keep pass once its candidate re-checks
    # manifold.
    "geometry-composite-law-primary-keep-fin",
    "geometry-composite-law-primary-keep-relist",
    # Extended-header decline fixture (the 2026-11-18 family; the
    # fleet-A1 harness gap): the closed box plus one 0x47 extended-
    # header record re-listing the y=110 face — every edge is already
    # at two uses, so the manifold-assembly gate declines the record
    # whole (extended_header_declined = 1, the box's 12 triangles
    # stay; docs/evidence/2026-11-18-extended-header-family.md
    # section 12).
    "geometry-composite-law-extended-declined",
)
CORRUPTED_VARIANTS = (
    "bad-magic",
    "truncated-table",
    "missing-trailer",
    "junk-payload",
    "oversized-dword",
    "short-file",
    # Geometry-bearing corrupted variants (G4, #32): nested-store level.
    "geometry-bad-nested-magic",
    "geometry-composite-index-space",
    "geometry-missing-facet-payload",
    "geometry-nan-coords",
    "geometry-out-of-range-refs",
    "geometry-truncated-pool",
    # W8 signature law (2026-11-22): a located store whose body carries
    # no geometry payload of any pinned kind -> the named
    # ``empty-geometry-store`` class (unclassified.py).
    "geometry-empty-body",
    # Exact B-spline surface fail-closed (2026-11-19): the a5 03 34
    # record is present but the pole net has no arc, so no surface
    # passes the evaluable battery -> the named no-evaluable-surface
    # class, never an empty mesh.
    "geometry-surface-no-evaluable",
    # Structured point-grid fail-closed (2026-11-19): the grid candidate
    # is present (5x5) but its last station row stalls, so no grid
    # triangulates -> the named untriangulable-grid class, never a
    # partial mesh.
    "geometry-point-grid-stalled",
    # Stage-3a fail-closed negatives (#34): recovered-then-failing,
    # probe-matches-nothing, and neither-tail-family-recovers.
    "geometry-seebody-composite",
    "geometry-seebody-empty",
    "geometry-overshoot-bad-tail",
    # Stage-12 fail-closed negatives (#34, 2026-11-13): recovered-then-
    # composite-failing and broken-tail stores in an other-container
    # block (the same fail-closed rules as the named families).
    "geometry-othercontainer-composite",
    "geometry-othercontainer-bad-tail",
    # Composite-law corrupted variants (G6 stage 3d, #34): the fail-
    # closed ladder's specific gaps.  The stage-2c nonplanar variant is
    # retired (2026-11-11): under the identity law non-coplanarity is
    # not a decode gap (multi-plane strips are legitimate geometry) —
    # the plane law is the coplanarity battery, not an export gate.
    "geometry-composite-law-walk-mismatch",
    "geometry-composite-law-unabsorbed",
    # Stage-6 raw-array fail-closed negatives (#34, 2026-11-12): the
    # start rule cannot pin a trail-escape (wrong offset) / the pool is
    # not re-listed in the triples / a walk-EXACT non-finite coordinate
    # is not the raw family (the trigger-ordering pin).
    "geometry-composite-law-raw-array-wrong-offset",
    "geometry-composite-law-raw-array-unabsorbed",
    "geometry-composite-law-walk-nan",
    # Stage-9 fail-closed negative (#34, 2026-11-12): a multi-rep
    # walk-mismatch store whose second pool group carries a 9th vertex
    # no decoded region re-lists (the sub-node records' residue) — the
    # element index is unpinned, the store stays fail-closed for export.
    "geometry-composite-law-mixedwrite-multi-rep-subnode",
    # N-231 (#814): rep 0 carries 13 distinct pool vertices against 12
    # declared elements, but TWO are missing (11 of the 12 points plus
    # two extras) — 2 > the 1 forced surplus, so the bounded waiver
    # does not fire and the store stays fail-closed.
    "geometry-composite-law-mixedwrite-surplus-beyond",
    # Stage-12 recovery positive (#34, 2026-11-13): see above.
    "geometry-othercontainer-composite-law",
    # Stage-13 second-chance fail-closed negatives (#34, 2026-11-13):
    # the second-chance element-space route declines and the ORIGINAL
    # clean-path error re-raises unchanged (no token node / a walk-
    # failing node).
    "geometry-unrouted-elementspace-no-node",
    "geometry-unrouted-elementspace-walk-mismatch",
)
GEOMETRY_VARIANTS = (
    "geometry",
    "geometry-open-shell",
    # Non-composite parity shapes (V2 #41): the harness-gap fixtures
    # (the u16be clean-store width law + the P1g ff-escaped pool count,
    # the zero-cross degenerate skip, the multi-store candidate walk).
    "geometry-u16be-facets",
    "geometry-degenerate-cross",
    "geometry-second-store-exports",
    # The writer lists a facet of a clean store twice (#1196): the
    # stage-15 dedup solves the first and the third, declines the second,
    # and does not run on the last.
    "geometry-relisted-facet",
    "geometry-relisted-facet-fin",
    "geometry-relisted-facet-two-boxes",
    "geometry-relisted-facet-extended",
    "geometry-surface-bspline",
    "geometry-surface-bspline-bulged",
    "geometry-surface-patch",
    "geometry-surface-patch-rational",
    "geometry-point-grid",
    "geometry-no-surface-points",
    "geometry-no-surface-curves",
    "geometry-no-surface-polyline",
    "geometry-e5-torus-cap",
    "geometry-seebody-store",
    "geometry-xdoclink-store",
    "geometry-overshoot-tail",
    "geometry-padded-tail",
    "geometry-othercontainer-store",
    "geometry-othercontainer-behind-empty-stdcont",
    "geometry-stdcont-precedence",
    "geometry-self-named-store",
) + (
    "geometry-bad-nested-magic",
    "geometry-composite-index-space",
    "geometry-missing-facet-payload",
    "geometry-nan-coords",
    "geometry-out-of-range-refs",
    "geometry-truncated-pool",
    "geometry-empty-body",
    "geometry-surface-no-evaluable",
    "geometry-point-grid-stalled",
    "geometry-seebody-composite",
    "geometry-seebody-empty",
    "geometry-overshoot-bad-tail",
    # Stage-12 fail-closed negatives (#34, 2026-11-13): recovered-then-
    # composite-failing and broken-tail stores in an other-container
    # block (the same fail-closed rules as the named families).
    "geometry-othercontainer-composite",
    "geometry-othercontainer-bad-tail",
)
COMPOSITE_VARIANTS = (
    "geometry-composite-law",
    # Stage-13 second-chance element-space variants (#34, 2026-11-13):
    # the element space without its routing markers (positives export
    # through the second-chance route; negatives keep the original
    # clean-path error).
    "geometry-unrouted-elementspace-refs-beyond",
    "geometry-unrouted-elementspace-no-pool",
    # dyn-77 opt-in record-set pilot: two independent token-node record
    # sets, no pool group (default exports set 0 only; the opt-in path
    # exports both).  The malformed-second variant keeps the default
    # export unchanged and makes the opt-in path fail closed.
    "geometry-unrouted-elementspace-two-record-sets",
    "geometry-unrouted-elementspace-two-record-sets-malformed-second",
    "geometry-unrouted-elementspace-multi-region",
    "geometry-unrouted-elementspace-no-node",
    "geometry-unrouted-elementspace-walk-mismatch",
    "geometry-composite-law-big",
    "geometry-composite-law-slanted",
    "geometry-composite-law-curve-entries",
    "geometry-composite-law-u16be",
    "geometry-composite-law-0x49",
    "geometry-composite-law-0x49-primary-filter",
    "geometry-composite-law-u24be",
    # Stage-12 recovery positive (#34, 2026-11-13): the composite-law
    # store inside a CATBRepModeContainer block — a recovered store
    # EXPORTING through the composite path (store_recovery must ride
    # on composite summaries too).
    "geometry-othercontainer-composite-law",
    "geometry-composite-law-width-plane",
    "geometry-composite-law-multi-rep",
    "geometry-composite-law-multi-rep-partial",
    "geometry-composite-law-walk-mismatch",
    "geometry-composite-law-unabsorbed",
    "geometry-composite-law-raw-array",
    "geometry-composite-law-raw-array-wrong-offset",
    "geometry-composite-law-raw-array-unabsorbed",
    "geometry-composite-law-walk-nan",
    "geometry-composite-law-raw-array-strip-false-match",
    "geometry-composite-law-table-overshoot",
    "geometry-composite-law-flat-near-zero",
    "geometry-composite-law-mixedwrite-multi-rep",
    "geometry-composite-law-mixedwrite-forced-surplus",
    "geometry-composite-law-mixedwrite-multi-rep-subnode",
    "geometry-composite-law-mixedwrite-surplus-beyond",
    "geometry-composite-law-mixedwrite-flat-tiebreak",
    "geometry-composite-law-e0b-dup-pin",
    "geometry-composite-law-e0b-degenerate-split",
    "geometry-composite-law-e0b-single-loop",
    "geometry-composite-law-e0b-nonplanar",
    "geometry-composite-law-e0b-normal-less",
    "geometry-composite-law-e0b-nonempty",
    "geometry-composite-law-e0b-mesh-guard",
    "geometry-composite-law-e0b-multi-rep-conservative",
    "geometry-composite-law-e0b-multi-rep-unsupported-veto",
    "geometry-composite-law-e0b-unpinnable",
    "geometry-composite-law-e0b-nonplanar-refused",
    "geometry-composite-law-e0b-multi-rep-relaxed",
    "geometry-composite-law-dedup-unordered",
    "geometry-composite-law-dedup-manifold-no-fire",
    "geometry-composite-law-dedup-declined",
    "geometry-composite-law-dedup-degenerate",
    "geometry-composite-law-dedup-coord-relist",
    # Primary-emit seam variants (2026-11-18, #34): a tiny fin loop
    # over a twice-used box edge is dropped (mesh manifold) while a
    # large one is kept and, when both appear, the store declines the
    # seam fail-closed (pre-seam emission returned unchanged).
    "geometry-composite-law-primary-seam-tiny",
    "geometry-composite-law-primary-seam-declined",
    "geometry-composite-law-primary-keep-fin",
    "geometry-composite-law-primary-keep-relist",
    # The extended-header decline (2026-11-18 family; see
    # VALID_VARIANTS above).
    "geometry-composite-law-extended-declined",
)

# --- nested-store geometry (G4, #32) -----------------------------------
# The nested V5_CFV2 store's byte vocabulary (G1/G2/G3 evidence notes).
NESTED_CB0001 = b"CATIA_V5 CB0001\x00"
NESTED_FULL_WRAP = b"\x10\x24\x04\xff\xff\x00\x00\x00"  # G2 P1g wrapper
NESTED_VREC = b"\x05\x08\x01"  # 15-byte vertex record prefix (G2 P1)
NESTED_POOL_SUBKIND = b"\x01\x06"  # vertex pool group (G2 P1g)
NESTED_EDGE_SUBKIND = b"\x01\x02"  # edge group (G3 F8: composite space)
NESTED_CATALOG_LEN = 52  # CB0001 magic (16 B) + 36 B trailer

#: The corpus box 10b9ae4a3cd58298's pool in walk order (G2 worked
#: example): the 8 corners of the 20 x 100 x 60 mm box, deliberately NOT
#: in lexicographic order.
GEOMETRY_POOL_WALK = (
    (0.0, 0.0, 0.0),
    (20.0, 0.0, 0.0),
    (0.0, 100.0, 0.0),
    (20.0, 100.0, 0.0),
    (0.0, 100.0, 60.0),
    (20.0, 100.0, 60.0),
    (0.0, 0.0, 60.0),
    (20.0, 0.0, 60.0),
)

#: lex[rank] = walk position: the lexicographic ranks of (x, y, z) over
#: GEOMETRY_POOL_WALK (G3 claim F2 / correction C8). Facet references
#: are ranks into this map.
GEOMETRY_LEX = (0, 6, 2, 4, 1, 7, 3, 5)

#: The six box faces as facet records: (marker, outward normal, lex-rank
#: refs). The four 0x4a strip faces reuse the corpus box's verified
#: reference tuples (G2 worked example / G3 F2b, 12/12 sign-positive);
#: the two x-faces are 0x4c closed polygons in ring order (G3 F4: the
#: Newell normal equals the stored normal, sign +).
GEOMETRY_FACES = (
    (0x4A, (0.0, 0.0, -1.0), (4, 0, 6, 2)),
    (0x4A, (0.0, 1.0, 0.0), (6, 2, 7, 3)),
    (0x4A, (0.0, 0.0, 1.0), (7, 3, 5, 1)),
    (0x4A, (0.0, -1.0, 0.0), (5, 1, 4, 0)),
    (0x4C, (-1.0, 0.0, 0.0), (0, 1, 3, 2)),
    (0x4C, (1.0, 0.0, 0.0), (4, 6, 7, 5)),
)


def ceil8(n: int) -> int:
    return ((n + 7) // 8) * 8


def container_record(
    name: str,
    parent_name: str,
    *,
    stream_id: int = 1,
    weight: int = 11,
    table_id: int = TABLE_ID_CONTAINERS,
    index: int = 1,
    guid: bytes = bytes(16),
) -> bytes:
    """One container-name table record in the B1 layout (law T1/T3)."""
    names = name.encode("ascii") + b"\x00" + parent_name.encode("ascii") + b"\x00"
    area = ceil8(len(names))
    prefix = struct.pack(
        "<8I",
        stream_id,
        weight,
        table_id,
        index,
        RECORD_F5,
        2,  # f6 constant
        0,  # f7 (small value; 0 is the corpus mode)
        0,  # f8 constant
    )
    prefix += struct.pack("<2I", RECORD_ANCHOR, area // 8 + 1)  # f9, f10 (law T1)
    return prefix + names + b"\x00" * (area - len(names)) + RECORD_TAIL + guid


def registration_block(tag: int = 0x4E) -> bytes:
    """The writer registration block (B1): tag + length-prefixed strings."""
    return (
        bytes([tag])
        + struct.pack("<I", 17)
        + b"DASSAULT-SYSTEMES"
        + struct.pack("<I", 5)
        + b"CATIA"
        + struct.pack("<I", 6)
        + b"041803"
    )


def storage_property_block(name1: bytes, name2: bytes = b"") -> bytes:
    """One CATStorageProperty block with the given name1/name2 (B3/C3).

    Byte layout observed in the corpus (docs/evidence/
    2026-11-08-units-names-probe.md): the B3 block header, name1
    tag34-framed and 0x9f-terminated, then the name2 field
    ``a0 02 00 00 00 00 34 <len> <ascii> 9f`` (empty: ``34 00 9f``),
    then the ``3b 10`` marker with the block's 16 zero bytes (null GUID)
    and a trailing ``9f``. The G1 nested-store probe (decode_nested_
    store.valid_blocks) recognizes a block by this header.
    """
    block = b"\x34\x12" + b"CATStorageProperty"
    block += b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00"
    block += b"\x34\x01\x01\x00" + b"\x34\x10" + b"CATUnicodeString"
    block += b"\xa0\x02\x00\x00\x00\x00\x34" + bytes([len(name1)]) + name1 + b"\x9f"
    block += b"\xa0\x02\x00\x00\x00\x00\x34"
    block += bytes([len(name2)]) + name2 + b"\x9f"
    block += b"\x3b\x10" + bytes(16) + b"\x9f"
    return block


def catia_identity_block(name2: bytes = b"") -> bytes:
    """One CATStorageProperty identity block named CATIA (C3 phase A
    claims D1/D2) — :func:`storage_property_block` with name1 CATIA."""
    return storage_property_block(b"CATIA", name2)


def build_catpart(
    *,
    magic: bytes = MAGIC,
    header_dword: int = 0x0001_0000,
    records: tuple[tuple[str, str], ...] = KIND_RECORDS["part"],
    with_marker: bool = True,
    with_trailer: bool = True,
    with_registration: bool = True,
    dual_region: bool = False,
    payload: bytes = b"\x12\x34\x56\x78" * 8,
    pad_before_table: int = 0x700,
    identity_name2: str | bytes | None = None,
) -> bytes:
    """Assemble a minimal, structurally genuine CATIA V5-shaped file.

    ``dual_region=True`` emits the 146-file variant header (two more
    big-endian dwords at 16-24 instead of the eight ``0xFF`` bytes, B1
    evidence note). The header dword12 and the trailer G field are the
    law-H1 chain values (dword8 + dword12 == file size, G == dword12);
    a deliberately malformed ``header_dword`` larger than the file gets
    dword12 = 0 so the fixture itself stays well-formed at the byte
    level while violating the invariant under test.

    ``identity_name2`` (C3 phase A) appends a CATStorageProperty
    identity block to the payload: a ``str`` is stored as its ASCII
    name2 (the save-time document name), ``bytes`` verbatim (for
    malformed-walk fixtures), ``None`` (default) omits the block
    entirely (the parser must then report a null document_name).
    """
    header = magic[:8].ljust(8, b"\x00")
    header += struct.pack(">I", header_dword)
    header += b"\x00" * 4  # dword12 patched below, big-endian
    if dual_region:
        # Two more big-endian dwords instead of the ff x8 marker; the
        # corpus values are region offsets the parser reports as-is.
        header += struct.pack(">II", 0x0000_0010, 0x0000_0020)
    else:
        header += b"\xff" * 8
    header += b"\x00" * 8
    assert len(header) == 32

    body = [header, b"\x00" * pad_before_table]
    for i, (name, parent_name) in enumerate(records):
        body.append(
            container_record(
                name,
                parent_name,
                stream_id=1 + 5 * i,
                index=i + 1,
                guid=struct.pack(">QQ", 0, 0x1AE0 + i),
            )
        )
    if with_marker:
        body.append(b"\x00\x00\x00\x00" + CNEXTINFOS_LINE)
    if identity_name2 is not None:
        if isinstance(identity_name2, str):
            identity_name2 = identity_name2.encode("ascii")
        body.append(catia_identity_block(identity_name2))
    body.append(payload)

    registration_offset = 0
    if with_trailer and with_registration:
        registration_offset = sum(len(part) for part in body)
        body.append(registration_block())

    data = b"".join(body)
    final_size = len(data) + (36 if with_trailer else 0)
    dword12 = final_size - header_dword
    if not 0 <= dword12 <= 0xFFFFFFFF:
        dword12 = 0
    data = data[:12] + struct.pack(">I", dword12) + data[16:]

    if with_trailer:
        # Trailer model (B1): A=1, B=registration offset, C==D, E=0,
        # F=0, G==dword12, then the CB__END\0 marker.
        data += (
            struct.pack(
                ">7I",
                1,
                registration_offset,
                0xE7,
                0xE7,
                0,
                0,
                dword12,
            )
            + TRAILER_MARKER
        )
    return data


def _facet_record(marker: int, normal, refs: tuple[int, ...], width: int = 1) -> bytes:
    """One facet record in the G3 grammar (F1): 4-byte header ``01 <mk>
    <ty=1> ff``, u32le n, the 12-byte normal when the marker carries
    one, one loop-count byte (k=1, summing to n — the tiling law needs
    count bytes for n > 0, as the corpus 0x41 records show), then the
    references (u8 lexicographic ranks on the clean stores; u8, u16be
    or — stage-4b, element counts above 65,535 — u24be element indices
    on the composite stores, per the width rule)."""
    rec = bytes([0x01, marker, 0x01, 0xFF]) + struct.pack("<I", len(refs))
    if normal is not None:
        rec += struct.pack("<fff", *normal)
    if width == 1:
        return rec + bytes([len(refs)]) + bytes(refs)
    if width == 2:
        return (
            rec
            + bytes([len(refs)])
            + b"".join(struct.pack(">H", r) for r in refs)
        )
    return (
        rec
        + bytes([len(refs)])
        + b"".join(struct.pack(">I", r)[1:] for r in refs)
    )


def _facet_record_049(normal, refs: tuple[int, ...]) -> bytes:
    """One 0x49 triangle-list record (the 2026-11-18 pinned law).

    ``01 49 ty ff`` + ``u32le n`` + the 12-B normal + **no count
    table**: ``n`` u16be refs, three per triangle (``n == 3 * ty``).
    """
    ty = len(refs) // 3
    assert len(refs) == 3 * ty
    return (
        bytes([0x01, 0x49, ty, 0xFF])
        + struct.pack("<I", len(refs))
        + struct.pack("<fff", *normal)
        + b"".join(struct.pack(">H", r) for r in refs)
    )


def _extended_record_047(triangle_refs: tuple[int, ...]) -> bytes:
    """One 0x47 extended-header record (the 2026-11-18 law).

    The 6-byte header ``01 47 ty b3 b4 ff`` (``ff`` at +5; 0x47 stores
    no normal) + ``u32le n`` + the ``b3 + b4`` count bytes + ``n`` u16be
    element-index refs.  This builder writes ``ty`` independent
    triangles only (b3 = b4 = 0), so the counts law pins
    ``n == 3 * ty + sum(counts)``
    (docs/evidence/2026-11-18-extended-header-family.md section 2).
    """
    ty = len(triangle_refs) // 3
    assert len(triangle_refs) == 3 * ty
    return (
        bytes([0x01, 0x47, ty, 0, 0, 0xFF])
        + struct.pack("<I", len(triangle_refs))
        + b"".join(struct.pack(">H", r) for r in triangle_refs)
    )


def _geometry_box_edges_lex() -> tuple[tuple[int, int], ...]:
    """The box's 12 edges as lex-rank pairs (F8: the 01 02 edge table's
    endpoints are lex-adjacent pool vertices)."""
    return (
        (0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3),
        (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7),
    )


# --- composite-store fixtures (G6 stages 2c->3d, #34) --------------------
#
# Synthetic composite stores whose list node carries a point region
# encoded under the stage-3b table law (P1t: 2-bit per-element table of
# EXACTLY ceil(elem/4) bytes + a P1g write count + the region) and
# whose facet records reference 0-based element indices in region
# order (M2b identity, stage 3d).  The pool is re-listed verbatim
# (absorbed).  Variants:
#
# - geometry-composite-law               small form, curve entries 0;
#                                        exports 12 triangles, closed.
# - geometry-composite-law-big           big form: a 10x10x10 grid
#                                        (1,000 elements, write count
#                                        1,108 > 255 -> the ff-escape
#                                        count), u16be refs, exports
#                                        the box's 12 triangles.
# - geometry-composite-law-slanted       small form with one slanted
#                                        quad (coplanar vs the stored
#                                        normal, no axis-constant
#                                        coordinate) — exports under
#                                        the coplanar-vs-normal plane
#                                        law.
# - geometry-composite-law-curve-entries small form with 3 skip slots
#                                        (curve entries); one extra
#                                        loop references a skip slot
#                                        (not exported, U4 — named
#                                        warning), the box exports.
# - geometry-composite-law-u16be         big form + one record whose
#                                        u8 misread repeats refs
#                                        inside the loop: the stage-3b
#                                        no-repeated-refs rule picks
#                                        u16be.
# - geometry-composite-law-u24be         stage-4b width gap 1: a
#                                        65,600-element grid (> 65,535)
#                                        whose face records carry
#                                        u24be refs (top corners up to
#                                        65,599) and tile exactly only
#                                        at width 3 -> the box exports.
# - geometry-composite-law-width-plane   stage-4b width gap 2: one
#                                        record whose u8/u16be parses
#                                        tie on (tiling, repeats, oob)
#                                        over interleaved filler bytes;
#                                        the u8 read is nonplanar vs
#                                        the stored normal, the u16be
#                                        read coplanar -> the plane
#                                        tiebreak picks u16be.
# - geometry-composite-law-multi-rep     stage-4b per-rep law: two
#                                        reps (pool group k re-lists in
#                                        the k-th node's region), the
#                                        stage-3d single-rep reading
#                                        fails absorption -> both reps
#                                        export merged.
# - geometry-composite-law-multi-rep-partial  as above, but rep 1's
#                                        pool carries a 9th vertex no
#                                        region re-lists -> rep 1 stays
#                                        unexported (per-rep fail-
#                                        closed), rep 0 exports.
# - geometry-composite-law-walk-mismatch corrupted: the declared write
#                                        count exceeds what the table
#                                        encodes -> walk-exact failure
#                                        (undecoded-variant).
# - geometry-composite-law-unabsorbed    corrupted: the pool carries a
#                                        vertex the node list does not
#                                        re-list -> undecoded-variant.
# - geometry-composite-law-raw-array     stage-4a raw-array law (stage-6
#                                        integration): the element space
#                                        rides as raw f32 triples past
#                                        the header (no table, no write
#                                        count); the trail-escape byte
#                                        pins start 40 -> exports
#                                        through the raw path.
# - geometry-composite-law-raw-array-wrong-offset  corrupted: the
#                                        escape byte sits one past every
#                                        candidate start's array end ->
#                                        the start rule pins nothing
#                                        (fail-closed).
# - geometry-composite-law-raw-array-unabsorbed  corrupted: a 9th pool
#                                        vertex the triples do not
#                                        re-list -> absorption not
#                                        established (fail-closed).
# - geometry-composite-law-walk-nan      corrupted: the walk is EXACT
#                                        but a coordinate is non-finite
#                                        -> not the raw-array family
#                                        (trigger-ordering pin: the
#                                        walk's own failure stands).
# - geometry-composite-law-raw-array-strip-false-match  stage-8
#                                        artifact 1 (stage-9 #34): the
#                                        point region carries a STRIP_RE
#                                        false match (01 45 00 ff across
#                                        two nice floats) -> the
#                                        single-rep window truncates the
#                                        node mid-region, the raw law's
#                                        12*elem_decl span no longer
#                                        fits -> the full-body per-rep
#                                        scan recovers the raw region.
# - geometry-composite-law-table-overshoot  stage-8 artifact 2: the
#                                        region opens with 16+ full-write
#                                        slots, the 2-bit table's own
#                                        leading bytes are zero and
#                                        layout()'s zero-group skip
#                                        overshoots INTO the table -> the
#                                        extent candidates select the
#                                        unique walk-exact extent.
# - geometry-composite-law-flat-near-zero  stage-8 artifact 3: four
#                                        non-pool triples carry near-zero
#                                        coordinates (|v| ~ 1e-14) -> the
#                                        raw scan's 1e-6 floor weak-fits
#                                        (nice 0.667 < 0.98) -> the flat
#                                        law (start pinned by counts_end,
#                                        exporter predicate) decodes.
# - geometry-composite-law-mixedwrite-multi-rep  the stage-9
#                                        composition: two raw-layout
#                                        reps, each pool group absorbed
#                                        by its diagonal rep's region ->
#                                        both export merged (stage
#                                        identity-mixedwrite-reps).
# - geometry-composite-law-mixedwrite-multi-rep-subnode  corrupted: rep
#                                        1's pool carries a 9th vertex no
#                                        region re-lists -> absorption
#                                        not established (sub-node
#                                        residue, fail-closed).
# - geometry-composite-law-mixedwrite-forced-surplus  N-231: rep 0's pool
#                                        carries 13 distinct vertices
#                                        against 12 elements (1 forced
#                                        surplus) -> bounded waiver
#                                        exports, surplus named.
# - geometry-composite-law-mixedwrite-surplus-beyond  N-231 negative:
#                                        pool has 13 distinct against 12
#                                        elements but 2 are missing ->
#                                        beyond forced surplus, stays
#                                        fail-closed.
# - geometry-composite-law-mixedwrite-flat-tiebreak  the #72 raw-vs-
#                                        flat absorption tiebreak: the
#                                        trail escape sits one triple
#                                        past the flat region, so the
#                                        raw start rule claims 12 bytes
#                                        late and its reading misses the
#                                        first pool corner; the flat
#                                        reading absorbs the pool and
#                                        wins (identity-mixedwrite-reps,
#                                        rep_laws flat 1).
# - geometry-composite-law-e0b-dup-pin   stage-10: skip slots at
#                                        elements 2/6/10; one record
#                                        with TWO dropped loops, both
#                                        normal-carrying and coplanar
#                                        under the dup pin -> the dup-
#                                        pin law fires, the pinned
#                                        loops export (4 triangles).
# - geometry-composite-law-e0b-single-loop  the one-dropped-loop
#                                        positive (the 4ad53b87 shape).
# - geometry-composite-law-e0b-nonplanar one coplanar + one NONPLANAR
#                                        dropped loop: under the per-loop
#                                        law (2026-11-18) only the
#                                        coplanar loop welds; the
#                                        nonplanar one stays dropped.
# - geometry-composite-law-e0b-normal-less  one coplanar + one on a
#                                        normal-less 0x42 strip
#                                        (08f2eccb): both weld (a
#                                        normal-less record has no plane
#                                        to test; the 25/26 corpus
#                                        pinned meshes are the
#                                        normal-less family).
# - geometry-composite-law-e0b-nonplanar-refused  three skip-bearing
#                                        fans, one coplanar and two
#                                        NONPLANAR under the pin: only
#                                        the coplanar fan welds, the mesh
#                                        stays manifold at 2 triangles
#                                        (the no-manifold-regression pin:
#                                        the naive gate removal emits all
#                                        three and over-uses edge (1,6)).
# - geometry-composite-law-e0b-nonempty  the OPEN box (its y=10 face
#                                        removed) plus a battery- and
#                                        mesh-safe dropped loop: the
#                                        per-loop weld fires on the
#                                        non-empty primary mesh (10 -> 12
#                                        triangles, manifold) — the
#                                        missing-panel shape of
#                                        labios/main in miniature.
# - geometry-composite-law-e0b-mesh-guard  the FULL closed box plus the
#                                        same battery-supported loop:
#                                        the fan re-covers the box's y=10
#                                        face, so adding it would push an
#                                        edge past two uses — the
#                                        per-loop mesh guard refuses it
#                                        and the box's 12 triangles stay
#                                        (the 26-regression shape).
# - geometry-composite-law-e0b-multi-rep-conservative  rep 1 carries a
#                                        battery-supported dropped loop,
#                                        rep 0 exports its box: rep 1's
#                                        loop still welds (12 -> 14; the
#                                        per-rep paths weld per loop too).
# - geometry-composite-law-e0b-multi-rep-relaxed  BOTH reps carry
#                                        NORMAL-LESS dropped loops, both
#                                        empty -> both reps' pins export.
# - geometry-composite-law-e0b-multi-rep-unsupported-veto  BOTH reps
#                                        empty: rep 0 carries an
#                                        UNPINNABLE dropped loop
#                                        (skip slot = rep 0's element
#                                        0), rep 1 a pinnable one — rep
#                                        1 still welds; rep 0's loop
#                                        stays dropped and counted (no
#                                        store-level veto).
# - geometry-composite-law-e0b-unpinnable  the dropped loop's skip
#                                        slot is ELEMENT 0: no
#                                        preceding written element
#                                        to weld to (review F4).
# - geometry-composite-law-dedup-unordered  stage-15: the box + a
#                                        second record re-writing box
#                                        triangle (6,0,9) REVERSED as
#                                        (9,0,6) -> edge {6,0} used
#                                        3x (not-manifold); the dedup
#                                        drops the later copy -> the
#                                        exact 12-triangle box,
#                                        manifold (review F1).
# - geometry-composite-law-dedup-manifold-no-fire  the zero-regression
#                                        direction: a two-sided sheet
#                                        (two triangles, opposite
#                                        windings, same three
#                                        vertices) is MANIFOLD -> the
#                                        fire gate must NOT fire, the
#                                        emitted rows stay verbatim.
# - geometry-composite-law-dedup-declined  box + dup + one FIN on the
#                                        same edge: dropping the dup
#                                        still leaves it over-used ->
#                                        the dedup DECLINES (fail-
#                                        closed), triangles verbatim,
#                                        declined named.
# - geometry-composite-law-dedup-degenerate  the b912cbef shape: box +
#                                        dup + a degenerate skip; the
#                                        dedup fires and the skip
#                                        rides untouched -> the L2
#                                        gate fails degenerate-
#                                        triangles (a separate check).
# - geometry-composite-law-dedup-coord-relist  stage-15's COORDINATE
#                                        arm (2026-11-18): rep 1
#                                        re-lists rep 0's box at the
#                                        SAME coordinates in its own
#                                        element space (no index triple
#                                        matches) plus one 2000 mm² fin
#                                        loop over box edge (0, 3) ->
#                                        edge used 3x, store
#                                        not-manifold; the coordinate
#                                        dedup drops rep 1's 12
#                                        re-listed copies (rep 0 wins)
#                                        -> box + fin, manifold, the
#                                        fin's surface kept.
# - geometry-composite-law-extended-declined  the extended-header
#                                        decline (2026-11-18 family,
#                                        the fleet-A1 gap): the box
#                                        plus one 0x47 record (ty=2,
#                                        b3=b4=0) re-listing the
#                                        y=110 face — every edge at
#                                        two uses already, the
#                                        assembly gate declines the
#                                        record whole (its 1200 mm2
#                                        are the measured loss).

COMPOSITE_POOL_WALK = (
    (0.0, 10.0, 0.0),
    (20.0, 10.0, 0.0),
    (0.0, 110.0, 0.0),
    (20.0, 110.0, 0.0),
    (0.0, 110.0, 60.0),
    (20.0, 110.0, 60.0),
    (0.0, 10.0, 60.0),
    (20.0, 10.0, 60.0),
)

#: The merged element space: the pool corners plus the four z-edge
#: midpoints, lexicographically sorted (the node list itself — the
#: pool is absorbed, re-listed verbatim, curve entries 0).
COMPOSITE_POINTS = (
    (0.0, 10.0, 0.0),
    (0.0, 10.0, 30.0),
    (0.0, 10.0, 60.0),
    (0.0, 110.0, 0.0),
    (0.0, 110.0, 30.0),
    (0.0, 110.0, 60.0),
    (20.0, 10.0, 0.0),
    (20.0, 10.0, 30.0),
    (20.0, 10.0, 60.0),
    (20.0, 110.0, 0.0),
    (20.0, 110.0, 30.0),
    (20.0, 110.0, 60.0),
)

#: The six box faces as facet records over the element indices (the
#: same record shapes as the clean box: 4 x 0x4a strips + 2 x 0x4c
#: polygons, 12 triangles, a closed oriented manifold; every triangle
#: winds CCW against its outward normal).
COMPOSITE_FACES = (
    (0x4A, (0.0, 0.0, -1.0), (6, 0, 9, 3)),
    (0x4A, (0.0, 1.0, 0.0), (11, 9, 5, 3)),
    (0x4A, (0.0, 0.0, 1.0), (2, 8, 5, 11)),
    (0x4A, (0.0, -1.0, 0.0), (6, 8, 0, 2)),
    (0x4C, (-1.0, 0.0, 0.0), (0, 2, 5, 3)),
    (0x4C, (1.0, 0.0, 0.0), (6, 9, 11, 8)),
)

COMPOSITE_EDGES = (
    (0, 3), (3, 9), (9, 6), (6, 0),
    (2, 5), (5, 11), (11, 8), (8, 2),
    (0, 2), (3, 5), (6, 8), (9, 11),
)

#: The slanted-corner-quad variant (the coplanar-vs-normal plane law):
#: the y~10 face's four corners are coplanar on a slanted plane
#: (normal (120, -1200, -40); no axis-constant coordinate — the old
#: axis-constant reading rejected exactly this shape), while every
#: other face stays axis-planar so the box stays closed.
COMPOSITE_SLANTED_POINTS = (
    (0.0, 8.0, 60.0),
    (0.0, 10.0, 0.0),
    (0.0, 110.0, 0.0),
    (0.0, 110.0, 30.0),
    (0.0, 110.0, 60.0),
    (20.0, 10.0, 0.0),
    (20.0, 10.0, 30.0),
    (20.0, 10.0, 60.0),
    (20.0, 12.0, 0.0),
    (20.0, 110.0, 0.0),
    (20.0, 110.0, 30.0),
    (20.0, 110.0, 60.0),
)

#: Face corners as coordinates, resolved to lex indices by the builder.
COMPOSITE_SLANTED_FACES = (
    (0x4A, (0.0, 0.0, -1.0), ((20.0, 12.0, 0.0), (0.0, 10.0, 0.0),
                              (20.0, 110.0, 0.0), (0.0, 110.0, 0.0))),
    (0x4A, (0.0, 1.0, 0.0), ((20.0, 110.0, 60.0), (20.0, 110.0, 0.0),
                             (0.0, 110.0, 60.0), (0.0, 110.0, 0.0))),
    (0x4A, (0.0, 0.0, 1.0), ((0.0, 8.0, 60.0), (20.0, 10.0, 60.0),
                             (0.0, 110.0, 60.0), (20.0, 110.0, 60.0))),
    (0x4A, (120.0, -1200.0, -40.0), ((20.0, 12.0, 0.0), (20.0, 10.0, 60.0),
                                     (0.0, 10.0, 0.0), (0.0, 8.0, 60.0))),
    (0x4C, (-1.0, 0.0, 0.0), ((0.0, 10.0, 0.0), (0.0, 8.0, 60.0),
                              (0.0, 110.0, 60.0), (0.0, 110.0, 0.0))),
    (0x4C, (1.0, 0.0, 0.0), ((20.0, 12.0, 0.0), (20.0, 110.0, 0.0),
                             (20.0, 110.0, 60.0), (20.0, 10.0, 60.0))),
)

#: The slanted variant's pool: the box's 8 quad corners (two of which
#: moved with the slanted face) — re-listed verbatim by the node list.
COMPOSITE_SLANTED_POOL = (
    (0.0, 10.0, 0.0),
    (20.0, 12.0, 0.0),
    (0.0, 110.0, 0.0),
    (20.0, 110.0, 0.0),
    (0.0, 110.0, 60.0),
    (20.0, 110.0, 60.0),
    (0.0, 8.0, 60.0),
    (20.0, 10.0, 60.0),
)

#: The big-form variant's element space: a 10 x 10 x 10 grid in lex
#: order (1,000 elements, all written; the region's write count 1,108
#: exceeds one byte -> the ff-escape P1g count).
COMPOSITE_GRID_SIDE = 10


def _composite_grid_points():
    return [
        (float(x), float(y), float(z))
        for x in range(COMPOSITE_GRID_SIDE)
        for y in range(COMPOSITE_GRID_SIDE)
        for z in range(COMPOSITE_GRID_SIDE)
    ]


def _composite_grid_element(x: int, y: int, z: int) -> int:
    return (x * COMPOSITE_GRID_SIDE + y) * COMPOSITE_GRID_SIDE + z


#: The grid box's faces over element indices (the 8 corners of the
#: 0..9 cube): 4 x 0x4a strips + 2 x 0x4c rings, 12 triangles.
COMPOSITE_GRID_FACES = (
    (0x4A, (0.0, 0.0, -1.0), (900, 0, 990, 90)),
    (0x4A, (0.0, 1.0, 0.0), (999, 990, 99, 90)),
    (0x4A, (0.0, 0.0, 1.0), (9, 909, 99, 999)),
    (0x4A, (0.0, -1.0, 0.0), (900, 909, 0, 9)),
    (0x4C, (-1.0, 0.0, 0.0), (0, 9, 99, 90)),
    (0x4C, (1.0, 0.0, 0.0), (900, 990, 999, 909)),
)

COMPOSITE_GRID_POOL_WALK = (
    (0.0, 0.0, 0.0),
    (9.0, 0.0, 0.0),
    (0.0, 9.0, 0.0),
    (9.0, 9.0, 0.0),
    (0.0, 9.0, 9.0),
    (9.0, 9.0, 9.0),
    (0.0, 0.0, 9.0),
    (9.0, 0.0, 9.0),
)


# --- stage-5 law fixtures (G6 stage 4b integration, #34, 2026-11-12) -----

#: The u24be variant's element space: a 40 x 40 x 41 grid (65,600
#: elements > 65,535 — a 2-byte ref cannot index the top corners; the
#: stage-4b width gap 1, 13bb5c0c's law).
COMPOSITE_U24_SHAPE = (40, 40, 41)


def _composite_u24_points():
    nx, ny, nz = COMPOSITE_U24_SHAPE
    return [
        (float(x), float(y), float(z))
        for x in range(nx)
        for y in range(ny)
        for z in range(nz)
    ]


def _composite_u24_element(x: int, y: int, z: int) -> int:
    nx, ny, nz = COMPOSITE_U24_SHAPE
    return (x * ny + y) * nz + z


#: The u24 grid box's faces over element indices (the 8 corners of the
#: 0..39 / 0..39 / 0..40 cube; same strip/ring topology as the 10-grid
#: box, so the export is a closed oriented manifold).  The top corners
#: exceed 65,535 (max 65,599): only a u24be parse can carry them.
COMPOSITE_U24_FACES = (
    (0x4A, (0.0, 0.0, -1.0), (63960, 0, 65559, 1599)),
    (0x4A, (0.0, 1.0, 0.0), (65599, 65559, 1639, 1599)),
    (0x4A, (0.0, 0.0, 1.0), (40, 64000, 1639, 65599)),
    (0x4A, (0.0, -1.0, 0.0), (63960, 64000, 0, 40)),
    (0x4C, (-1.0, 0.0, 0.0), (0, 40, 1639, 1599)),
    (0x4C, (1.0, 0.0, 0.0), (63960, 65559, 65599, 64000)),
)

#: The u24 grid's pool: the box's 8 corners (re-listed verbatim by the
#: node list; deliberate non-lex walk order, as in the 10-grid).
COMPOSITE_U24_POOL_WALK = (
    (0.0, 0.0, 0.0),
    (39.0, 0.0, 0.0),
    (0.0, 39.0, 0.0),
    (39.0, 39.0, 0.0),
    (0.0, 39.0, 40.0),
    (39.0, 39.0, 40.0),
    (0.0, 0.0, 40.0),
    (39.0, 0.0, 40.0),
)


def _composite_u24_edges() -> tuple[tuple[int, int], ...]:
    """The box's 12 edges over x <= 38 corners (every index <= 65,535,
    so the decorative 02 02 edge records stay u16be — the edge-table
    law's width set; the FACET records carry the >65,535 refs)."""
    g = _composite_u24_element
    return (
        (g(0, 0, 0), g(38, 0, 0)), (g(0, 0, 0), g(0, 39, 0)),
        (g(0, 0, 0), g(0, 0, 40)), (g(38, 0, 0), g(38, 39, 0)),
        (g(38, 0, 0), g(38, 0, 40)), (g(0, 39, 0), g(38, 39, 0)),
        (g(0, 39, 0), g(0, 39, 40)), (g(0, 0, 40), g(38, 0, 40)),
        (g(0, 0, 40), g(38, 0, 40)), (g(38, 39, 0), g(38, 39, 40)),
        (g(38, 39, 0), g(0, 39, 40)), (g(38, 0, 40), g(38, 39, 40)),
    )


#: The narrow-width tiebreak fixture's record (stage-4b width gap 2,
#: ef30cb2f's law): u16be refs (10, 260, 520, 770 — all z=0, coplanar
#: against the stored normal (0,0,1)) whose byte stream ALSO parses as
#: u8 refs (0, 10, 1, 4 — the high/low interleaving, nonplanar: z =
#: 0,0,1,4).  Three interleaved filler bytes follow, so neither parse
#: tiles onto the next header and u8/u16be tie on (tiling, repeats,
#: oob) — the committed narrower-width rule picked the u8 misread; the
#: stage-4b plane tiebreak picks u16be.
COMPOSITE_WIDTH_PLANE_REFS = (10, 260, 520, 770)
COMPOSITE_WIDTH_PLANE_NORMAL = (0.0, 0.0, 1.0)
COMPOSITE_WIDTH_PLANE_FILLER = b"\x0c\x0d\x0e"


def _composite_width_plane_record() -> bytes:
    return (
        bytes([0x01, 0x4A, 0x01, 0xFF])
        + struct.pack("<I", len(COMPOSITE_WIDTH_PLANE_REFS))
        + struct.pack("<fff", *COMPOSITE_WIDTH_PLANE_NORMAL)
        + bytes([len(COMPOSITE_WIDTH_PLANE_REFS)])
        + b"".join(struct.pack(">H", r) for r in COMPOSITE_WIDTH_PLANE_REFS)
        + COMPOSITE_WIDTH_PLANE_FILLER
    )


def _composite_elements(points, skip_slots=()):
    """(slot_value, point_or_None) per element in region order.

    The written points' slots follow the LCP law with the origin as the
    initial state (x-change = 0 -> [x][y][z], y-change = 3 -> [y][z],
    else 2 -> [z]); the skip slots (curve entries, U4) carry value 1
    and no coordinates.  ``points`` must be the region-order (lex)
    list.
    """
    skips = set(skip_slots)
    total = len(points) + len(skips)
    elements = []
    wi = 0
    px = py = 0.0
    for i in range(total):
        if i in skips:
            elements.append((1, None))
            continue
        x, y, z = points[wi]
        if x != px:
            slot = 0
        elif y != py:
            slot = 3
        else:
            slot = 2
        elements.append((slot, (x, y, z)))
        px, py = x, y
        wi += 1
    return elements


def _pack_slots(slots) -> bytes:
    """LSB-first 2-bit packing of the per-element slot values."""
    out = bytearray((len(slots) + 3) // 4)
    for i, v in enumerate(slots):
        out[i // 4] |= v << (2 * (i % 4))
    return bytes(out)


def _p1g_count(n: int) -> bytes:
    """P1g count: one byte when it fits, ff escaping to u32le."""
    return bytes([n]) if n < 0xFF else b"\xff" + struct.pack("<I", n)


def _composite_node_payload(elements, write_count_override: int | None = None):
    """The list node's payload under the P1t layout (stage 3b).

    29-B header + token + the declared counts (P1g) + the zero block +
    the 2-bit table (EXACTLY ceil(elem/4) bytes) + the P1g write count
    + the point region + a trailing region (U2).  The table's slots
    delimit the region writes, so the walk consumes exactly the
    declared count; ``write_count_override`` lies about it (the
    walk-mismatch variant's corruption).
    """
    words: list[bytes] = []
    for slot, pt in elements:
        if slot == 1:
            continue
        x, y, z = pt
        if slot == 0:
            words.append(struct.pack("<fff", x, y, z))
        elif slot == 3:
            words.append(struct.pack("<ff", y, z))
        else:
            words.append(struct.pack("<f", z))
    elem_decl = len(elements)
    header = (
        struct.pack("<I", 1)  # 00 00 00 01
        + struct.pack("<I", 7)  # node id
        + struct.pack("<I", 0)  # flags
        + struct.pack("<fff", 10.0, 60.0, 30.0)  # origin
        + struct.pack("<I", 3)  # kind
        + b"\x00"  # trailing header byte (the 29-B corpus header)
    )
    body = header
    body += LIST_TOKEN_MARKER
    body += _p1g_count(elem_decl) + _p1g_count(elem_decl)
    body += b"\x00\x00\x00\x00"  # the zero block
    body += _pack_slots([slot for slot, _pt in elements])
    # the P1g count counts f32 WORDS (3 per [x][y][z], 2 per [y][z],
    # 1 per [z]), not writes
    words_written = sum(
        (3 if s == 0 else 2 if s == 3 else 1)
        for s, _pt in elements
        if s != 1
    )
    write_count = words_written if write_count_override is None else write_count_override
    body += _p1g_count(write_count)
    body += b"".join(words)
    body += b"\x00\x00\x00\x00" + b"\x00\x04\x02\x0a" + b"\x02"  # trailing (U2)
    return body


LIST_TOKEN_MARKER = b"\xff\xff\x02\x00\x01"


def _composite_store(variant: str) -> bytes:
    """A composite store: pool + edge group + the list node (point
    region under the stage-3b table law) + facet records whose
    references are 0-based element indices in region order."""
    if variant.startswith("geometry-unrouted-elementspace-two-record-sets"):
        return _record_sets_store(variant)
    if variant == "geometry-unrouted-elementspace-multi-region":
        return _multi_region_store()
    if variant.startswith("geometry-unrouted-elementspace"):
        return _unrouted_elementspace_store(variant)
    if variant in (
        "geometry-composite-law-multi-rep",
        "geometry-composite-law-multi-rep-partial",
        "geometry-composite-law-e0b-multi-rep-conservative",
        "geometry-composite-law-e0b-multi-rep-unsupported-veto",
        "geometry-composite-law-e0b-multi-rep-relaxed",
        "geometry-composite-law-dedup-coord-relist",
    ):
        return _composite_multi_rep_store(variant)
    if variant in (
        "geometry-composite-law-raw-array",
        "geometry-composite-law-raw-array-wrong-offset",
        "geometry-composite-law-raw-array-unabsorbed",
        "geometry-composite-law-raw-array-strip-false-match",
        "geometry-composite-law-flat-near-zero",
        "geometry-composite-law-mixedwrite-flat-tiebreak",
    ):
        return _composite_raw_store(variant)
    if variant in (
        "geometry-composite-law-mixedwrite-multi-rep",
        "geometry-composite-law-mixedwrite-forced-surplus",
        "geometry-composite-law-mixedwrite-multi-rep-subnode",
        "geometry-composite-law-mixedwrite-surplus-beyond",
    ):
        return _composite_mixedwrite_multi_rep_store(variant)
    if variant == "geometry-composite-law-table-overshoot":
        return _composite_table_overshoot_store()
    if variant == "geometry-composite-law-big":
        points = _composite_grid_points()
        elements = _composite_elements(points)
        pool_walk = COMPOSITE_GRID_POOL_WALK
        faces = COMPOSITE_GRID_FACES
        width = 2
        extra_record = None
        write_count_override = None
    elif variant == "geometry-composite-law-u16be":
        points = _composite_grid_points()
        elements = _composite_elements(points)
        pool_walk = COMPOSITE_GRID_POOL_WALK
        faces = COMPOSITE_GRID_FACES
        width = 2
        # The no-repeated-refs rule fixture: n = 4, u16be k = 1 (count
        # byte 4) + 4 u16be refs (1, 258, 769, 770 — distinct); the u8
        # misread with k = 5 (counts 4,0,0,0,0) + 4 u8 refs (3,1,3,2)
        # tiles exactly too but repeats refs inside the loop, so the
        # stage-3b rank picks u16be.  Both parses end at the same byte.
        extra_record = (
            bytes([0x01, 0x4C, 0x01, 0xFF])
            + struct.pack("<I", 4)
            + struct.pack("<fff", 0.0, 1.0, 0.0)
            + bytes([4, 0, 0, 0, 0])
            + bytes([0x00, 0x01, 0x01, 0x02, 0x03, 0x01, 0x03, 0x02])
        )
        write_count_override = None
    elif variant == "geometry-composite-law-u24be":
        # The stage-4b u24be width law: 65,600 elements (> 65,535 — a
        # 2-byte ref cannot index the top corners at 65,599); the box's
        # face records carry u24be refs and tile exactly only at
        # width 3.
        points = _composite_u24_points()
        elements = _composite_elements(points)
        pool_walk = COMPOSITE_U24_POOL_WALK
        faces = COMPOSITE_U24_FACES
        width = 3
        extra_record = None
        write_count_override = None
    elif variant == "geometry-composite-law-width-plane":
        # The stage-4b plane tiebreak: the extra record's u8/u16be
        # candidates tie on (tiling, repeats, oob) — three interleaved
        # filler bytes keep both off the next header — and the u8 read
        # is nonplanar against the stored normal while the u16be read
        # is coplanar, so the plane law picks u16be.
        points = _composite_grid_points()
        elements = _composite_elements(points)
        pool_walk = COMPOSITE_GRID_POOL_WALK
        faces = COMPOSITE_GRID_FACES
        width = 2
        extra_record = _composite_width_plane_record()
        write_count_override = None
    elif variant == "geometry-composite-law-slanted":
        points = list(COMPOSITE_SLANTED_POINTS)
        elements = _composite_elements(points)
        pool_walk = COMPOSITE_SLANTED_POOL
        faces = tuple(
            (mk, normal, tuple(points.index(c) for c in corners))
            for mk, normal, corners in COMPOSITE_SLANTED_FACES
        )
        width = 1
        extra_record = None
        write_count_override = None
    else:
        points = list(COMPOSITE_POINTS)
        skip_slots = ()
        pool_walk = COMPOSITE_POOL_WALK
        if variant == "geometry-composite-law-curve-entries":
            # 3 curve entries at element indices 4, 9, 14; the element
            # space is 15 slots over the 12 written points.
            skip_slots = (4, 9, 14)
            elements = _composite_elements(points, skip_slots)
            # written rank -> element index: walk past every skip at or
            # before the position (cascading)
            def _elem(r: int) -> int:
                e = r
                for s in skip_slots:
                    if s <= e:
                        e += 1
                    else:
                        break
                return e

            faces = tuple(
                (mk, normal, tuple(_elem(r) for r in refs))
                for mk, normal, refs in COMPOSITE_FACES
            )
            # one extra loop references a skip slot (element 4) plus
            # written points 0, 5, 6: not exportable (U4), named.
            extra_record = _facet_record(
                0x4C, (0.0, 0.0, -1.0), (4, _elem(0), _elem(5), _elem(6))
            )
            width = 1
            write_count_override = None
        elif variant.startswith("geometry-composite-law-e0b"):
            # Stage-10 E0-b dup-pin fixtures (#34, 2026-11-12): skip
            # slots at ELEMENT indices 2, 6, 10 over the 12-point box;
            # each pin welds to the preceding written element — element
            # 1 = P1 (0,10,30), element 5 = P4 (0,110,30), element 9 =
            # P7 (20,10,30).  The e0b records' loops are given in
            # ELEMENT indices; the pinned points sit on the box's
            # y=10 / y=110 faces, so a dup-pinned loop is coplanar with
            # the stored normal (0,1,0) — the battery-supported E0-b
            # shape (the landed analysis's restricted subset).
            skip_slots = (2, 6, 10)
            if variant == "geometry-composite-law-e0b-unpinnable":
                # the unpinnable variant's skip slot is ELEMENT 0 (see
                # the variant branch below): the walk-back has no
                # preceding written element to weld to.
                skip_slots = (0,)
            elements = _composite_elements(points, skip_slots)

            def _e0b_record(
                marker: int, normal, loops: tuple[tuple[int, ...], ...]
            ) -> bytes:
                # one facet record with k = len(loops) count bytes (the
                # multi-loop record form; _facet_record writes k = 1)
                refs = [r for loop in loops for r in loop]
                rec = bytes([0x01, marker, 0x01, 0xFF])
                rec += struct.pack("<I", len(refs))
                if normal is not None:
                    rec += struct.pack("<fff", *normal)
                return rec + bytes(len(loop) for loop in loops) + bytes(refs)

            # skip 2 pins P1: coplanar fan (rank 1,0,6),(1,6,2) on y=10
            skip_loop_a = (2, 0, 8, 3)
            # skip 6 pins P4: coplanar fan (4,3,9),(4,9,5) on y=110
            skip_loop_b = (6, 4, 12, 7)
            # skip 6 pins P4 but the loop also carries P1 (y=10):
            # NONPLANAR under the pin (the 3dff4d93 shape)
            skip_loop_bad = (6, 4, 12, 1)
            faces = ()
            width = 1
            write_count_override = None
            if variant == "geometry-composite-law-e0b-dup-pin":
                # 2 dropped loops, BOTH coplanar under the pin: the law
                # fires (the 2fca9bc4 / 505bbe1f shape).
                extra_record = _e0b_record(
                    0x4C, (0.0, 1.0, 0.0), (skip_loop_a, skip_loop_b)
                )
            elif variant == "geometry-composite-law-e0b-single-loop":
                # 1 dropped loop, coplanar: fires (the 4ad53b87 /
                # 4ae0392d shape).
                extra_record = _facet_record(0x4C, (0.0, 1.0, 0.0), skip_loop_a)
            elif variant == "geometry-composite-law-e0b-nonplanar":
                # one coplanar + one NONPLANAR dropped loop: under the
                # per-loop law (2026-11-18) only the coplanar loop
                # welds; the nonplanar one stays dropped and counted.
                extra_record = _facet_record(
                    0x4C, (0.0, 1.0, 0.0), skip_loop_a
                ) + _e0b_record(0x4C, (0.0, 1.0, 0.0), (skip_loop_bad,))
            elif variant == "geometry-composite-law-e0b-degenerate-split":
                # W16 A4 (2026-11-22): the writer's degenerate-quad
                # convention — the dup-pinned strip (P1, P0, P1, P3)
                # collapses its first triangle and its second is real
                # surface.  The split law welds the real remainder and
                # counts the collapsed half; the old whole-loop refusal
                # dropped both.
                extra_record = _facet_record(0x42, None, (2, 0, 1, 4))
            elif variant == "geometry-composite-law-e0b-normal-less":
                # one coplanar loop + one on a NORMAL-LESS 0x42 strip
                # (the 08f2eccb mixed-coverage shape): both weld (a
                # normal-less record has no plane to test; 25/26 corpus
                # pinned meshes are exactly the normal-less family).
                extra_record = _facet_record(
                    0x4C, (0.0, 1.0, 0.0), skip_loop_a
                ) + _facet_record(0x42, None, skip_loop_b)
            elif variant == "geometry-composite-law-e0b-nonplanar-refused":
                # the no-manifold-regression pin (fix 3, 2026-11-18):
                # three skip-bearing 0x4C fans, one coplanar and two
                # NONPLANAR under the pin.  The per-loop battery welds
                # only the coplanar fan; the two refused loops never
                # reach the mesh, which stays manifold at 2 triangles.
                # Dropping the battery emits all three and over-uses
                # edge (rank 1, rank 6) three times -> not-manifold.
                extra_record = _e0b_record(
                    0x4C,
                    (0.0, 1.0, 0.0),
                    ((2, 0, 8, 3), (2, 12, 8), (2, 13, 8)),
                )
            elif variant == "geometry-composite-law-e0b-unpinnable":
                # the UNPINNABLE arm (stage-10 review F4; the relaxed
                # law's remaining fail-closed arm): the dropped loop's
                # skip slot is ELEMENT 0 — no preceding written element
                # exists to weld to — so the law rejects and the store
                # keeps the conservative rule.
                extra_record = _facet_record(
                    0x4C, (0.0, 0.0, -1.0), (0, 6, 9, 3)
                )
            elif variant == "geometry-composite-law-e0b-mesh-guard":
                # the mesh guard's negative: the FULL closed box plus a
                # pinnable coplanar loop whose fan re-covers the box's
                # y=10 face — adding it would push the face's edges past
                # two uses, so the guard refuses it (the box's 12
                # triangles stay, mesh manifold; the loop stays named).
                def _elem(r: int) -> int:
                    e = r
                    for s in skip_slots:
                        if s <= e:
                            e += 1
                        else:
                            break
                    return e

                faces = tuple(
                    (mk, normal, tuple(_elem(r) for r in refs))
                    for mk, normal, refs in COMPOSITE_FACES
                )
                extra_record = _facet_record(0x4C, (0.0, 1.0, 0.0), skip_loop_a)
            else:  # geometry-composite-law-e0b-nonempty
                # the guard's non-empty positive: the OPEN box (its y=10
                # face removed) plus the loop that fan-fills part of that
                # opening.  The primary mesh is non-empty (10 triangles)
                # and the loop's edges are disjoint from the remaining
                # edge set, so the per-loop guard accepts it (10 + 2 =
                # 12 triangles, manifold).  This is labios/main's shape
                # in miniature: missing panels on a non-empty mesh.  The
                # box's faces are written over WRITTEN indices — remapped
                # through the skip layout (the curve-entries variant's
                # _elem walk).
                def _elem(r: int) -> int:
                    e = r
                    for s in skip_slots:
                        if s <= e:
                            e += 1
                        else:
                            break
                    return e

                faces = tuple(
                    (mk, normal, tuple(_elem(r) for r in refs))
                    for mk, normal, refs in COMPOSITE_FACES
                    if normal != (0.0, -1.0, 0.0)
                )
                extra_record = _facet_record(0x4C, (0.0, 1.0, 0.0), skip_loop_a)
        elif variant.startswith("geometry-composite-law-primary-seam"):
            # Primary-emit seam fixtures (2026-11-18, #34): the plain
            # 12-triangle box plus a FIN loop over the box edge (0, 3)
            # — the edge already has two uses (the y=10 face's
            # 0x4a strip and the x=0 polygon), so the seam's
            # incremental guard refuses the fin.  A 13th/14th node
            # point sets the fin's area:
            # - ``...-tiny``: apex (0.001, 10, 0) 0.5 mm from the edge
            #   -> 0.05 mm² = 0.0003% of the box's 18,400 mm²: the
            #   seam drops the sliver, the mesh is manifold (the box),
            #   the skip is counted and named.
            # - ``...-declined``: the tiny fin AND a large one (apex
            #   (0, 60, -10), 500 mm² = 2.7% > 1%): the large over-use
            #   is kept, the mesh stays not-manifold, so the fire gate
            #   declines the seam and the pre-seam emission (box + both
            #   fins) is returned unchanged — no surface lost for no
            #   L2 gain; the decline and the keep are both named.
            tiny = (0.001, 10.0, 0.0)
            if variant == "geometry-composite-law-primary-seam-tiny":
                points = COMPOSITE_POINTS + (tiny,)
                extra_record = _facet_record(0x42, None, (0, 3, 12))
            else:  # geometry-composite-law-primary-seam-declined
                points = COMPOSITE_POINTS + (tiny, (0.0, 60.0, -10.0))
                extra_record = _facet_record(
                    0x42, None, (0, 3, 12)
                ) + _facet_record(0x42, None, (0, 3, 13))
            elements = _composite_elements(points)
            faces = COMPOSITE_FACES
            width = 1
            write_count_override = None
        elif variant.startswith("geometry-composite-law-primary-keep"):
            # The two keep arms of the primary seam (N-610, #902): the
            # plain box plus ONE large loop over box edge (0, 3), which
            # the box already uses twice, so the loop pushes exactly that
            # edge to three uses and the guard refuses it; the area rule
            # keeps it (> 1% of the 18,400 mm² box).
            # - ``...-fin``: apex (0, 60, -10), a new node point; 500 mm²
            #   (2.7%).  The keep arm folds it, the export is the box plus
            #   the fin (13 triangles, not manifold, named), and the
            #   re-listed-keep pass declines: the apex survives nowhere.
            # - ``...-relist``: apex element 11 = (20, 110, 60), a box
            #   corner sharing no edge with 0 or 3; 3,162 mm² (17%).  The
            #   re-listed-keep pass skips it without a fold and adopts the
            #   candidate only after re-checking it: the box, manifold,
            #   every loop vertex surviving.
            if variant == "geometry-composite-law-primary-keep-fin":
                points = COMPOSITE_POINTS + ((0.0, 60.0, -10.0),)
                extra_record = _facet_record(0x42, None, (0, 3, 12))
            else:  # geometry-composite-law-primary-keep-relist
                extra_record = _facet_record(0x42, None, (0, 3, 11))
            elements = _composite_elements(points)
            faces = COMPOSITE_FACES
            width = 1
            write_count_override = None
        elif variant.startswith("geometry-composite-law-dedup"):
            # Stage-15 unordered-triangle dedup fixtures (#34,
            # 2026-11-13): the plain 12-point box (no skip slots) plus
            # extra records re-writing one box triangle in REVERSED
            # ref order — the review F1 mechanism (the writer re-lists
            # the facet from a second record, opposite winding).  Box
            # face 1 is the 0x4a strip (6, 0, 9, 3) -> triangles
            # (6,0,9) and (3,9,0); the dup record's strip loop
            # (9, 0, 6) emits (9,0,6) — the same UNORDERED triple as
            # (6,0,9).  Edge {6,0} is a box edge (2 faces use it), so
            # the dup pushes it to 3 uses: not-manifold.
            elements = _composite_elements(points)
            faces = COMPOSITE_FACES
            width = 1
            write_count_override = None
            # 0x42 strips carry NO stored normal (NORMAL_MARKERS_ALL
            # excludes 0x42 — review F6): every 0x42 record here is
            # normal-less or the width law misreads the 12-B block.
            dup_record = _facet_record(0x42, None, (9, 0, 6))
            if variant == "geometry-composite-law-dedup-unordered":
                # the positive: box + dup -> not-manifold ({6,0} x3);
                # the dedup drops (9,0,6) -> the exact 12-triangle box,
                # manifold.  First occurrence's winding wins: (6,0,9)
                # survives, (9,0,6) does not.
                extra_record = dup_record
            elif variant == "geometry-composite-law-dedup-manifold-no-fire":
                # the zero-regression direction: a two-sided sheet —
                # two triangles over the SAME three written vertices in
                # opposite windings — is MANIFOLD (each shared edge
                # used once per winding, closed even): the fire gate's
                # pre-manifold condition must NOT fire, and both
                # copies survive verbatim (a passing store's row must
                # not change).  The sheet's vertices are box points,
                # but the box faces are OMITTED so the sheet's edges
                # are free-standing (the box would push them to 4
                # uses).
                faces = ()
                extra_record = _facet_record(
                    0x42, None, (0, 1, 3)
                ) + _facet_record(0x42, None, (3, 1, 0))
            elif variant == "geometry-composite-law-dedup-declined":
                # the fail-closed arm: box + dup + one FIN triangle on
                # the same box edge {6,0} (0,6,7 — distinct vertices,
                # non-coplanar content) — dropping the dup still leaves
                # {6,0} used 3x, so the dedup DECLINES: the emitted 14
                # triangles are kept verbatim and the declined dedup is
                # named.  Removing the post-manifold condition would
                # export 13 — red.
                extra_record = dup_record + _facet_record(
                    0x4C, (0.0, -1.0, 0.0), (0, 6, 7)
                )
            else:  # geometry-composite-law-dedup-degenerate
                # the b912cbef shape: box + dup + one DEGENERATE strip
                # (three collinear distinct vertices 3, 4, 5 — zero area,
                # counted in degenerate_triangle_count, no triangle).  The
                # dedup fires (12 triangles, manifold) and the pre-existing
                # degenerate skip rides UNTOUCHED: the L2 gate fails
                # degenerate-triangles (a separate check, never deduped away).
                extra_record = dup_record + _facet_record(
                    0x4A, (0.0, 1.0, 0.0), (3, 4, 5)
                )
        elif variant == "geometry-composite-law-extended-declined":
            # The extended-header decline (2026-11-18 family, the
            # fleet-A1 harness gap): the plain 12-point box (no skip
            # slots) plus one 0x47 extended-header record re-listing
            # the y=110 face's two strip triangles as ty=2 independent
            # triangles — (11, 9, 5) and (3, 5, 9), the exact triangles
            # the face's 0x4a strip emits.  The closed box has every
            # edge at two uses, so the manifold-assembly gate declines
            # the record whole: extended_header_declined = 1, the box's
            # 12 triangles stay, and the record's 1200 mm2 are what
            # the export leaves out (docs/evidence/
            # 2026-11-18-extended-header-family.md section 12).
            points = COMPOSITE_POINTS
            elements = _composite_elements(points)
            faces = COMPOSITE_FACES
            width = 1
            write_count_override = None
            extra_record = _extended_record_047((11, 9, 5, 3, 5, 9))
        else:
            elements = _composite_elements(points)
            faces = COMPOSITE_FACES
            width = 1
            extra_record = None
            write_count_override = (
                17 + 2 if variant == "geometry-composite-law-walk-mismatch" else None
            )
            if variant == "geometry-composite-law-walk-nan":
                # Walk-exact with a non-finite coordinate (stage-6
                # trigger-ordering pin): the walk's own failure — the
                # raw-array law must not swallow it (the probe walk is
                # exact, so the store is not the walk-mismatch family).
                slot, (x, y, _z) = elements[5]
                elements[5] = (slot, (x, y, float("nan")))
            elif variant == "geometry-composite-law-0x49":
                # The 0x49 triangle-list family (2026-11-18): the box's
                # -z strip face (one 4-ref 0x4a loop = two triangles) is
                # re-listed as two 0x49 records (3 refs each, no count
                # table, u16be refs).  The closed box must survive
                # marker-for-marker, so the admission is measured
                # end-to-end on the same 12-triangle mesh.
                faces = COMPOSITE_FACES[1:]
                extra_record = _facet_record_049(
                    (0.0, 0.0, -1.0), (6, 0, 9)
                ) + _facet_record_049((0.0, 0.0, -1.0), (3, 9, 0))
            elif variant == "geometry-composite-law-0x49-primary-filter":
                # Primary repeated-vertex member filter parity
                # (PalmDown5motors2 / bad44bdf52f5 shape): a 0x49 record
                # carrying one valid triangle (6, 0, 9) AND one
                # repeated-vertex degenerate (0, 0, 9) in the same
                # record.  The degenerate member is filtered out cleanly
                # (repeated_vertex_filtered = 1, degenerate = 0, L2 pass).
                faces = COMPOSITE_FACES[1:]
                extra_record = _facet_record_049(
                    (0.0, 0.0, -1.0), (6, 0, 9, 0, 0, 9)
                ) + _facet_record_049((0.0, 0.0, -1.0), (3, 9, 0))
    if variant == "geometry-composite-law-unabsorbed":
        # The pool carries a vertex the node list does not re-list:
        # the unabsorbed variant (pool absorption not established).
        pool_walk = COMPOSITE_POOL_WALK + ((0.0, 0.0, 999.5),)

    node_payload = _composite_node_payload(elements, write_count_override)
    if variant == "geometry-composite-law-u24be":
        # The u24 grid box's 12 edges over x <= 38 corners (every index
        # <= 65,535: the decorative 02 02 edge records stay u16be — the
        # edge-table law's width set; the FACET records carry the
        # >65,535 refs the u24be law exists for).
        edge_records = b"".join(
            b"\x02\x02" + struct.pack(">HH", a, b)
            for a, b in _composite_u24_edges()
        )
    elif variant in (
        "geometry-composite-law-big",
        "geometry-composite-law-u16be",
        "geometry-composite-law-width-plane",
    ):
        # The grid box's 12 edges as u16be element-index pairs (the F8
        # 6-byte 02 02 record form; grid corner indices).
        g = _composite_grid_element
        edges = (
            (g(0, 0, 0), g(9, 0, 0)), (g(0, 0, 0), g(0, 9, 0)),
            (g(0, 0, 0), g(0, 0, 9)), (g(9, 0, 0), g(9, 9, 0)),
            (g(9, 0, 0), g(9, 0, 9)), (g(0, 9, 0), g(9, 9, 0)),
            (g(0, 9, 0), g(0, 9, 9)), (g(0, 0, 9), g(9, 0, 9)),
            (g(0, 0, 9), g(9, 0, 9)), (g(9, 9, 0), g(9, 9, 9)),
            (g(9, 9, 0), g(0, 9, 9)), (g(9, 0, 9), g(9, 9, 9)),
        )
        edge_records = b"".join(
            b"\x02\x02" + struct.pack(">HH", a, b) for a, b in edges
        )
    else:
        edge_records = b"".join(
            b"\x02\x02" + struct.pack(">BB", a, b) for a, b in COMPOSITE_EDGES
        )
    body_parts = [
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(pool_walk)])
        + b"".join(
            NESTED_VREC + struct.pack("<fff", *v) for v in pool_walk
        ),
        # The composite marker: an 01 02 edge group whose records are
        # the box's 12 edges as element indices (F8/E2).
        NESTED_FULL_WRAP
        + NESTED_EDGE_SUBKIND
        + bytes([12])
        + edge_records,
        b"\x04\x04\xfd\xff" + node_payload,
    ]
    for marker, normal, refs in faces:
        body_parts.append(_facet_record(marker, normal, refs, width=width))
    if extra_record is not None:
        body_parts.append(extra_record)
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _unrouted_elementspace_store(variant: str) -> bytes:
    """Stage-13 second-chance element-space fixtures (#34, 2026-11-13).

    The composite element-space structure (the list node's point region
    + facet records over 0-based element indices) WITHOUT its routing
    markers: no ``01 02`` edge group and no ``ff ..`` opener, so
    ``pool.has_composite_space`` is false and the clean path owns the
    store.  The base box's facet records reference elements 0..11
    while the pool re-lists only 8 corners — the corpus refs-beyond
    family's exact shape (stage-13 note section 2).

    - ``...-refs-beyond``: pool wrapper + node + facets.  The clean
      path raises ``facet references beyond the pool`` (max ref 11 >=
      pool 8); the second-chance route decodes the node region (the
      pool absorbs verbatim) and exports all 12 points / 12 triangles.
    - ``...-no-pool``: node + facets, NO pool wrapper.  The clean path
      raises the G2 P8 no-pool error; the composite decode runs with an
      empty pool (the absorption gate is vacuous) and exports the 12
      node points.
    - ``...-no-node``: facets only.  The second chance declines (no
      token-bearing list node) and the ORIGINAL no-pool error
      re-raises unchanged (the fail-closed negative).
    - ``...-walk-mismatch``: node + facets, the node's declared write
      count does not match its region (the stage-6 walk-mismatch
      signature); every composite gate raises and the ORIGINAL no-pool
      error re-raises unchanged.
    """
    points = list(COMPOSITE_POINTS)
    elements = _composite_elements(points)
    body_parts = []
    with_pool = variant == "geometry-unrouted-elementspace-refs-beyond"
    with_node = variant != "geometry-unrouted-elementspace-no-node"
    if with_pool:
        body_parts.append(
            NESTED_FULL_WRAP
            + NESTED_POOL_SUBKIND
            + bytes([len(COMPOSITE_POOL_WALK)])
            + b"".join(
                NESTED_VREC + struct.pack("<fff", *v) for v in COMPOSITE_POOL_WALK
            )
        )
    if with_node:
        node_payload = _composite_node_payload(elements)
        if variant == "geometry-unrouted-elementspace-walk-mismatch":
            # the walk-mismatch signature: the declared write count
            # exceeds the region's words, so the walk ends short of the
            # declared region (decode_region raises).
            node_payload = _composite_node_payload(
                elements, write_count_override=17 + 2
            )
        body_parts.append(b"\x04\x04\xfd\xff" + node_payload)
    for marker, normal, refs in COMPOSITE_FACES:
        body_parts.append(_facet_record(marker, normal, refs))
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _record_sets_store(variant: str) -> bytes:
    """Two independent record sets, no pool group (dyn-77 pilot fixture).

    Each set is a token-bearing list node with its OWN element space and
    its own facet records in ``[region_end, next token node)`` -- the
    dyn-76 record-set shape (Nut-Z04: 32 such sets, no ``01 06`` group).
    Set 1 is the 12-point box translated +200 in y.

    - ``...-two-record-sets``: both sets well-formed.  The shipped
      single-rep reading exports set 0 only (``find_list_node`` is the
      largest payload before the first strip header); the opt-in path
      exports both as independent components.
    - ``...-two-record-sets-malformed-second``: set 1's declared write
      count overruns its payload -- the shipped reading still exports
      set 0 unchanged, the opt-in path fails closed on set 1.
    """
    elements0 = _composite_elements(COMPOSITE_POINTS)
    payload0 = _composite_node_payload(elements0)
    pts1 = [(x, y + 200.0, z) for x, y, z in COMPOSITE_POINTS]
    elements1 = _composite_elements(pts1)
    payload1 = _composite_node_payload(
        elements1,
        write_count_override=(
            17 + 2 if variant.endswith("malformed-second") else None
        ),
    )
    body = (
        b"\x04\x04\xfd\xff"
        + payload0
        + b"".join(
            _facet_record(marker, normal, refs) for marker, normal, refs in COMPOSITE_FACES
        )
        + b"\x04\x04\xfd\xff"
        + payload1
        + b"".join(
            _facet_record(marker, normal, refs) for marker, normal, refs in COMPOSITE_FACES
        )
    )
    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _multi_region_store() -> bytes:
    """The W1-B multi-region shape through the export seam (N-621, #907).

    Two periods, no pool group, no edge group (the stage-13 unrouted
    family, as in MB-Frames-middle-centr-YL): each period is its own
    token node followed by its own facet records, which index that
    node's element space.  Period 0 is the 12-point box with its z = 60
    face left out (an open shell, like that part's row of panels).
    Period 1 is the same open box moved +200 in x, its five faces
    written over the OTHER diagonal with the same winding (a strip
    ``(a, b, c, d)`` becomes ``(b, d, a, c)``, a fan ``(a, b, c, d)``
    becomes ``(b, c, d, a)``).

    The single-rep reading resolves period 1's records against node 0's
    region: every quad carries both diagonals, the boundary edges are
    used three times, and no triangle repeats (the stage-15 dedup has
    nothing to drop).  The seam and the #70 relist pass do not resolve
    it either, so the store reaches the multi-region route, which reads
    each period against its own node and is adopted: 24 points, 20
    triangles, manifold, 0 degenerate (``identity-multiregion``, 2
    reps).  The box must stay open: over the closed box the relist pass
    adopts first and drops period 1.
    """
    open_faces = [
        (marker, normal, refs)
        for marker, normal, refs in COMPOSITE_FACES
        if normal != (0.0, 0.0, 1.0)
    ]
    other_diagonal = [
        (
            marker,
            normal,
            (b, d, a, c) if marker == 0x4A else (b, c, d, a),
        )
        for marker, normal, (a, b, c, d) in open_faces
    ]
    elements0 = _composite_elements(COMPOSITE_POINTS)
    elements1 = _composite_elements(
        [(x + 200.0, y, z) for x, y, z in COMPOSITE_POINTS]
    )
    body = (
        b"\x04\x04\xfd\xff"
        + _composite_node_payload(elements0)
        + b"".join(_facet_record(m, n, r) for m, n, r in open_faces)
        + b"\x04\x04\xfd\xff"
        + _composite_node_payload(elements1)
        + b"".join(_facet_record(m, n, r) for m, n, r in other_diagonal)
    )
    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _composite_multi_rep_store(variant: str) -> bytes:
    """A two-rep composite store (stage-4b per-rep law, #34).

    Rep k = (the token-bearing list node, that node's records, the
    ``01 06`` pool group whose wrapper FOLLOWS the node) — the measured
    corpus order (2026-11-18, #50 B3: 154/154 absorbing pairs have the
    pool after their node; 0/24 have it before).  Rep 0 is the 12-point
    box; rep 1 the same box translated +200 in x with its own pool
    group and its own node — each pool re-lists verbatim in exactly its
    own rep's region.  The stage-3d single-rep reading fails the
    absorption gate here (the pool concatenates BOTH groups, rep 0's
    region re-lists only its own); the per-rep reading exports both
    reps' geometry merged.

    ``geometry-composite-law-multi-rep-partial`` adds a 9th vertex to
    rep 1's pool group that no region re-lists: rep 1 stays unexported
    (per-rep fail-closed — a rep that does not absorb is not guessed),
    rep 0 exports alone.
    """
    pts0 = list(COMPOSITE_POINTS)
    pts1 = [(x + 200.0, y, z) for x, y, z in COMPOSITE_POINTS]
    pool0 = COMPOSITE_POOL_WALK
    pool1 = tuple((x + 200.0, y, z) for x, y, z in COMPOSITE_POOL_WALK)
    if variant == "geometry-composite-law-multi-rep-partial":
        # the un-absorbed 9th vertex of rep 1's pool group
        pool1 = pool1 + ((999.5, 10.0, 0.0),)
    elements0 = _composite_elements(pts0)
    rep0_records = COMPOSITE_FACES
    if variant == "geometry-composite-law-e0b-multi-rep-conservative":
        # stage-10 (#34): rep 1 carries skip slots (2, 6, 10 — the pins
        # are P1/P4/P7 +200x) and ONE battery-supported dropped loop;
        # rep 0 exports its box, so the store's mesh is NOT empty and
        # the store-level conservative gate holds (a rep-level fire
        # would regress the store's L2 state).
        elements1 = _composite_elements(pts1, (2, 6, 10))
        rep1_records = ((0x4C, (0.0, 1.0, 0.0), (2, 0, 8, 3)),)
    elif variant == "geometry-composite-law-e0b-multi-rep-relaxed":
        # stage-15 (#34, 2026-11-13): BOTH reps' primary triangulations
        # are empty and BOTH carry a NORMAL-LESS dropped loop — under
        # the relaxed dup-pin law (the battery criterion removed,
        # owner-authorized) neither rep vetoes: the store-level gate
        # fires and BOTH reps' pins export (4 triangles).  Under the
        # retired stage-10 battery this shape was the unsupported-veto
        # negative: the test pins the overturn at the store level.
        elements0 = _composite_elements(pts0, (2, 6, 10))
        elements1 = _composite_elements(pts1, (2, 6, 10))
        rep0_records = ((0x42, None, (2, 0, 8, 3)),)
        rep1_records = ((0x42, None, (2, 0, 8, 3)),)
    elif variant == "geometry-composite-law-e0b-multi-rep-unsupported-veto":
        # stage-10 review F1 (#34), re-scoped stage-15: BOTH reps'
        # primary triangulations are empty — rep 0 carries an
        # UNPINNABLE dropped loop (its skip slot is rep 0's ELEMENT 0:
        # no preceding written element to weld to — the relaxed law's
        # remaining reject arm; the old normal-less veto is the
        # overturned stage-10 behavior), rep 1 a pinnable dropped
        # loop.  The store's mesh is empty, so the store-level gate
        # decides: rep 0's None candidate vetoes and the WHOLE store
        # stays conservative (the gate's None-candidate veto; the F1
        # bug fired rep 1's pins here and zeroed the curve-entry
        # counters).
        elements0 = _composite_elements(pts0, (0,))
        elements1 = _composite_elements(pts1, (2, 6, 10))
        rep0_records = ((0x42, None, (0, 1, 5, 4)),)
        rep1_records = ((0x4C, (0.0, 1.0, 0.0), (2, 0, 8, 3)),)
    elif variant == "geometry-composite-law-dedup-coord-relist":
        # stage-15 coordinate arm (2026-11-18, #34): rep 1 re-lists
        # rep 0's box at the SAME coordinates — its own pool group and
        # element space, so not one index triple matches rep 0's — plus
        # ONE large fin loop over box edge (0, 3).  Rep 1's edge (0, 3)
        # is used 3x (two box faces + the fin), so the store is
        # not-manifold and the index pass sees no duplicate at all.  The
        # coordinate pass drops rep 1's 12 re-listed copies (rep 0's
        # listing wins — the earlier emission unit) and keeps the fin:
        # box + fin, manifold, the fin's 2000 mm² surface intact (10.9%
        # of the store's area, so the primary seam keeps it and declines
        # — the dedup, not the seam, resolves the store).
        pool1 = COMPOSITE_POOL_WALK + ((0.0, 60.0, -40.0),)
        pts1 = tuple(COMPOSITE_POINTS) + ((0.0, 60.0, -40.0),)
        elements1 = _composite_elements(pts1)
        rep1_records = COMPOSITE_FACES + ((0x42, None, (0, 3, 12)),)
    else:
        elements1 = _composite_elements(pts1)
        rep1_records = COMPOSITE_FACES
    body_parts = [
        b"\x04\x04\xfd\xff" + _composite_node_payload(elements0),
    ]
    for marker, normal, refs in rep0_records:
        body_parts.append(_facet_record(marker, normal, refs, width=1))
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(pool0)])
        + b"".join(
            NESTED_VREC + struct.pack("<fff", *v) for v in pool0
        )
    )
    body_parts.append(b"\x04\x04\xfd\xff" + _composite_node_payload(elements1))
    for marker, normal, refs in rep1_records:
        body_parts.append(_facet_record(marker, normal, refs, width=1))
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(pool1)])
        + b"".join(
            NESTED_VREC + struct.pack("<fff", *v) for v in pool1
        )
    )
    # the edge group: the box's 12 edges over rep 0's element indices
    # (decorative; edge tables do not triangulate)
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_EDGE_SUBKIND
        + bytes([12])
        + b"".join(
            b"\x02\x02" + struct.pack(">BB", a, b) for a, b in COMPOSITE_EDGES
        )
    )
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _composite_raw_node_payload(points, escape: str = "end") -> bytes:
    """A walk-mismatch list-node payload carrying the stage-4a raw-array
    layout (G6 stage 6, #34): ``[token][count1][count2][tail][elem_decl
    x [x][y][z] stride 12, x ascending][FF][count3 u32le][trail]`` — no
    zero block, no 2-bit table, no write count: the declared P1t prefix
    does not describe this payload (the table walk overruns at element
    0, the raw-array law's trigger signature).

    The array starts at 40 (4-aligned, inside the committed candidate
    range 32..64); the tail-escape byte ``payload[start + 12*elem_decl]``
    is ``0xFF`` and no other candidate start's array end carries one
    (the start rule pins start 40 uniquely — count3 480 = ``e0 01 00
    00``, then zero trail bytes).

    ``escape="wrong"`` moves the escape byte one past every candidate's
    array end (offset array_end + 1): the trail-escape condition
    selects 0 candidate starts -> the start rule stays fail-closed.

    ``escape="late"`` (the #72 tiebreak shape, N-623) writes one extra
    nice triple :data:`TIEBREAK_EXTRA_POINT` after the region and the
    escape after THAT triple: the start rule pins start 52 uniquely (12
    bytes past the flat reading at ``counts_end + 4`` = 40), so the raw
    reading is ``points[1:] + [extra]`` while the flat reading is
    ``points``.
    """
    header = (
        struct.pack("<I", 1)  # 00 00 00 01
        + struct.pack("<I", 7)  # node id
        + struct.pack("<I", 0)  # flags
        + struct.pack("<fff", 10.0, 60.0, 30.0)  # origin
        + struct.pack("<I", 3)  # kind
        + b"\x00"  # trailing header byte (the 29-B corpus header)
    )
    body = header
    body += LIST_TOKEN_MARKER
    body += _p1g_count(len(points)) + _p1g_count(len(points))
    body += b"\x00\x00\x00\x01"  # the tail field (the observed 4-B form)
    start = 40
    assert len(body) == start, "the raw array must start 4-aligned at 40"
    body += b"".join(struct.pack("<fff", *p) for p in points)
    end = start + 12 * len(points)
    if escape == "end":
        body += b"\xff" + struct.pack("<I", 480) + b"\x00\x00\x00\x00"
    elif escape == "wrong":
        # one byte of filler, THEN the escape: payload[end] != 0xff for
        # every candidate start (0 selections, fail-closed)
        body += b"\x00\xff" + struct.pack("<I", 480) + b"\x00\x00\x00"
    elif escape == "late":
        # one stray triple, THEN the escape (payload[52 + 12n] == 0xff);
        # every other candidate's array end reads a 0x00 byte
        body += struct.pack("<fff", *TIEBREAK_EXTRA_POINT)
        body += b"\xff" + struct.pack("<I", 480) + b"\x00" * 16
    else:  # pragma: no cover - builder guard
        raise ValueError(f"unknown escape placement: {escape}")
    assert len(body) > end
    return body


def _container_node_payload(
    points, records: bytes = b"", edges: int | None = None
) -> bytes:
    """The ``00 00 00 01`` container node payload (W17, 2026-11-22):
    the raw-array family's continuation — ``[29-B header][token][c1][c2]
    ["00 00 00 01"][c1 raw f32 triples][P1g count 2*c2][c2 4-B edge
    entries][facet records]``.  No zero block, no 2-bit table, no write
    count (the table walk fails at element 0); the triples ARE the
    node's own point region (nice 1.000 on the 4 measured instances);
    the records AFTER the middle parse against the container's OWN
    element space (the measured spokes/Clocke/ntu/acc law).

    ``edges`` is the container's c2 (the count the pair field counts
    twice); it defaults to ``len(points)`` — the measured instances
    carry c2 == c1 (spoke's c2=8 on c1=12 is the one counter-example;
    the fixture keeps the measured common shape and the edge entries'
    content is undecoded filler the record parsers skip)."""
    c2 = len(points) if edges is None else edges
    header = (
        struct.pack("<I", 1)  # 00 00 00 01
        + struct.pack("<I", 7)  # node id
        + struct.pack("<I", 0)  # flags
        + struct.pack("<fff", 10.0, 60.0, 30.0)  # origin
        + struct.pack("<I", 3)  # kind
        + b"\x00"  # trailing header byte (the 29-B corpus header)
    )
    body = header
    body += LIST_TOKEN_MARKER
    body += _p1g_count(len(points)) + _p1g_count(c2)
    body += b"\x00\x00\x00\x01"  # the container marker (the counts end)
    body += b"".join(struct.pack("<fff", *p) for p in points)
    body += _p1g_count(2 * c2)
    # c2 four-byte edge entries (XX 00 00 YY — the measured shape;
    # undecoded middle, skipped by the record parsers' header scan)
    for i in range(c2):
        body += bytes([0x10 + (i % 16), 0x00, 0x00, 0x6A + (i % 16)])
    body += records
    return body


#: The stage-9 false-match floats (artifact 1): adjacent f32s whose
#: little-endian bytes ``00 00 01 45`` and ``00 ff 00 42`` contain the
#: STRIP_RE sequence ``01 45 00 ff`` — a false strip header INSIDE the
#: point region.  Both floats are nice raw coordinates (2064.0 and
#: ~35.97), so the region stays a valid raw/flat reading.
STRIP_FALSE_MATCH_Y = struct.unpack("<f", bytes.fromhex("00000145"))[0]
STRIP_FALSE_MATCH_Z = struct.unpack("<f", bytes.fromhex("00ff0042"))[0]

#: The #72 tiebreak fixture's stray triple (N-623): nice, x not below
#: the last element's x (the raw reading stays x-ascending, so the raw
#: start rule claims it with nice 1.0 and asc 1.0), and no box corner.
TIEBREAK_EXTRA_POINT = (20.0, 110.0, 90.0)

#: The stage-9 near-zero coordinates (artifact 3): the note's measured
#: values (7d27c73d z = -1.19e-14, dd610ca5 x = 9.4e-15) — real
#: tessellation coordinates the raw scan's 1e-6 floor rejects and the
#: exporter predicate accepts.
NEAR_ZERO_A = struct.unpack("<f", struct.pack("<f", -1.19e-14))[0]
NEAR_ZERO_B = struct.unpack("<f", struct.pack("<f", 9.4e-15))[0]


def _composite_raw_store(variant: str) -> bytes:
    """A composite store whose list node carries the stage-4a raw-array
    layout (G6 stage 6, #34).

    ``geometry-composite-law-raw-array``: the 12-point box's element
    space rides as raw f32 triples (x-ascending, all nice); the pool
    re-lists verbatim in the triples; the facet records reference the
    array indices — the store exports through the raw path (stage
    ``identity-raw-array``, closed manifold).

    ``geometry-composite-law-raw-array-wrong-offset``: the trail-escape
    byte sits one past every candidate start's array end — the start
    rule cannot pin a start.  Stage 9 note: the flat law (no escape
    required) decodes the same region, so the store exports through the
    mixed-write composition (the raw start rule's fail-closed arm is
    pinned at unit level).

    ``geometry-composite-law-raw-array-unabsorbed``: the pool carries a
    9th vertex the triples do not re-list — strong fit, but absorption
    is not established -> fail-closed (the scan's 6/35 non-absorbed
    strong-fit stores; the composition fails on the same ground).

    ``geometry-composite-law-raw-array-strip-false-match`` (stage-8
    artifact 1, #34 stage 9): a 13th triple carries the STRIP_RE false
    match ``01 45 00 ff`` (two adjacent nice floats) — the single-rep
    window truncates the node mid-region, the raw law's 12*elem_decl
    span no longer fits the truncated payload (0 escape candidates),
    and the full-body per-rep scan recovers the raw region (stage
    ``identity-mixedwrite-reps``).

    ``geometry-composite-law-flat-near-zero`` (stage-8 artifact 3, #34
    stage 9): the four non-pool triples carry near-zero coordinates
    (|v| ~ 1e-14) — the raw law weak-fits under its 1e-6 floor (nice
    8/12 = 0.667 < 0.98, the d51eb38c shape) and the flat law (start
    pinned by counts_end, the exporter predicate) decodes the region
    (stage ``identity-mixedwrite-reps``).

    ``geometry-composite-law-mixedwrite-flat-tiebreak`` (the #72 raw-vs-
    flat absorption tiebreak, pinned N-623): the trail escape sits one
    stray triple past the region (``escape="late"``), so the raw start
    rule claims start 52 and reads ``points[1:]`` plus the stray triple
    — strong fit, but the pool's corner ``points[0]`` is missing, so the
    raw-array law declines; in the mixed-write composition the flat
    reading (start pinned by counts_end) absorbs the pool and wins the
    tiebreak (stage ``identity-mixedwrite-reps``, ``rep_laws`` flat 1).
    """
    points = list(COMPOSITE_POINTS)
    pool_walk = COMPOSITE_POOL_WALK
    escape = "end"
    if variant == "geometry-composite-law-raw-array-wrong-offset":
        escape = "wrong"
    elif variant == "geometry-composite-law-mixedwrite-flat-tiebreak":
        escape = "late"
    elif variant == "geometry-composite-law-raw-array-unabsorbed":
        pool_walk = COMPOSITE_POOL_WALK + ((0.0, 0.0, 999.5),)
    elif variant == "geometry-composite-law-raw-array-strip-false-match":
        # the false match rides the 13th triple's (y, z): adjacent
        # floats whose bytes contain 01 45 00 ff (nice coordinates, so
        # the region stays a valid raw reading on the FULL payload)
        points = points + [(30.0, STRIP_FALSE_MATCH_Y, STRIP_FALSE_MATCH_Z)]
    elif variant == "geometry-composite-law-flat-near-zero":
        # the four z-edge midpoints (non-pool elements) carry near-zero
        # coordinates: the pool corners stay clean nice floats (exact
        # f32 absorption), the raw nice rate drops to 8/12
        points = [
            (x, y, z)
            for x, y, z in COMPOSITE_POINTS
        ]
        for i, (x, y, z) in enumerate(points):
            if (x, y, z) in (
                (0.0, 10.0, 30.0),
                (0.0, 110.0, 30.0),
                (20.0, 10.0, 30.0),
                (20.0, 110.0, 30.0),
            ):
                nz = NEAR_ZERO_A if i % 2 == 0 else NEAR_ZERO_B
                points[i] = (x, nz, z)
    node_payload = _composite_raw_node_payload(points, escape=escape)
    # Node-first, pool-after (the measured order, 2026-11-18 #50 B3:
    # the pool wrapper follows its rep's list node).  The records sit in
    # the node's territory, the pool/edges decoratively behind them — the
    # shape the per-rep pairing reads.
    body_parts = [b"\x04\x04\xfd\xff" + node_payload]
    for marker, normal, refs in COMPOSITE_FACES:
        body_parts.append(_facet_record(marker, normal, refs, width=1))
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(pool_walk)])
        + b"".join(NESTED_VREC + struct.pack("<fff", *v) for v in pool_walk)
    )
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_EDGE_SUBKIND
        + bytes([12])
        + b"".join(
            b"\x02\x02" + struct.pack(">BB", a, b) for a, b in COMPOSITE_EDGES
        )
    )
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _composite_mixedwrite_multi_rep_store(variant: str) -> bytes:
    """A two-rep walk-mismatch composite store (stage-9 composition,
    #34 stage 9): both reps ride the stage-4a raw-array layout, so the
    single-rep table walk raises and the raw-array law declines the
    store (the concatenated pool spans both groups; no single region
    re-lists it all) — the stage-8 mixed-write composition decodes both
    nodes on the full-body window, absorbs each pool group by its
    diagonal rep's region, and exports both reps' boxes merged (stage
    ``identity-mixedwrite-reps``).

    ``geometry-composite-law-mixedwrite-multi-rep-subnode`` adds a 9th
    vertex to rep 1's pool group that no region re-lists (the 05 08 01
    sub-node records' residue): the element index is unpinned, the
    store stays fail-closed for export (the stage-8 note's integration
    item (e); the corpus bad44bdf class).

    ``geometry-composite-law-mixedwrite-forced-surplus`` (N-231 #814):
    rep 0's pool group carries the 12 written points plus one surplus
    vertex (13 distinct) against 12 declared elements, so the missing
    set is exactly the pigeonhole surplus — the bounded waiver accepts
    it, the surplus vertex stays unexported and
    ``pool_vertices_unabsorbed_surplus=1`` names the loss.

    ``geometry-composite-law-mixedwrite-surplus-beyond`` (N-231 #814
    negative): 11 of rep 0's written points plus two extra pool
    vertices (13 distinct) leave TWO missing against one forced surplus,
    so the waiver does not apply and the store stays fail-closed.
    """
    pts0 = list(COMPOSITE_POINTS)
    pts1 = [(x + 200.0, y, z) for x, y, z in COMPOSITE_POINTS]
    pool0 = COMPOSITE_POOL_WALK
    pool1 = tuple((x + 200.0, y, z) for x, y, z in COMPOSITE_POOL_WALK)
    if variant == "geometry-composite-law-mixedwrite-multi-rep-subnode":
        pool1 = pool1 + ((999.5, 10.0, 0.0),)
    elif variant == "geometry-composite-law-mixedwrite-forced-surplus":
        # 13 distinct pool vertices (every written point + one surplus)
        # against 12 declared elements: missing is exactly the forced
        # pigeonhole surplus (1 == 13 - 12).
        pool0 = tuple(pts0) + ((40.0, 40.0, 40.0),)
    elif variant == "geometry-composite-law-mixedwrite-surplus-beyond":
        # 13 distinct pool vertices (11 written points + two extras):
        # missing 2 exceeds the forced surplus 1 (13 - 12), so the
        # waiver stays fail-closed.
        pool0 = tuple(pts0[:-1]) + ((40.0, 40.0, 40.0), (50.0, 50.0, 50.0))
    body_parts = [b"\x04\x04\xfd\xff" + _composite_raw_node_payload(pts0)]
    for marker, normal, refs in COMPOSITE_FACES:
        body_parts.append(_facet_record(marker, normal, refs, width=1))
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(pool0)])
        + b"".join(
            NESTED_VREC + struct.pack("<fff", *v) for v in pool0
        )
    )
    body_parts.append(b"\x04\x04\xfd\xff" + _composite_raw_node_payload(pts1))
    for marker, normal, refs in COMPOSITE_FACES:
        body_parts.append(_facet_record(marker, normal, refs, width=1))
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(pool1)])
        + b"".join(
            NESTED_VREC + struct.pack("<fff", *v) for v in pool1
        )
    )
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_EDGE_SUBKIND
        + bytes([12])
        + b"".join(
            b"\x02\x02" + struct.pack(">BB", a, b) for a, b in COMPOSITE_EDGES
        )
    )
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _composite_table_overshoot_store() -> bytes:
    """A table-law composite store whose region opens with 20 full-write
    slots (stage-8 artifact 2, #34 stage 9): the 2-bit table's first 4
    bytes are zero (16 leading full-write slots), so the committed
    layout() zero-group skip overshoots INTO the table, the P1g count
    reads a region byte (0) and the walk fails at element 0 ("0 left of
    the declared 0" — the 221df959 shape).  The stage-8 extent law
    selects the unique walk-exact extent (the true table at
    counts_end + 4; the shifted extent reads a zero count and cannot
    walk exact) -> the store exports through the mixed-write
    composition (stage ``identity-mixedwrite-reps``)."""
    # 20 elements, strictly ascending x off the LCP origin (x = 1 + 3i:
    # every slot 0 = full write, so the table's first 4 bytes are zero);
    # the box corners sit at COMPOSITE_FACES's corner indices
    corner_idx = (0, 2, 3, 5, 6, 8, 9, 11)
    points = []
    for i in range(20):
        if i in corner_idx:
            k = corner_idx.index(i)
            y = 10.0 if k in (0, 1, 4, 5) else 110.0
            z = 0.0 if k in (0, 1, 2, 3) else 60.0
            points.append((1.0 + 3.0 * i, y, z))
        else:
            points.append((1.0 + 3.0 * i, 50.0, 30.0))
    corner_points = tuple(points[i] for i in corner_idx)
    elements = _composite_elements(points)
    node_payload = _composite_node_payload(elements)
    body_parts = [b"\x04\x04\xfd\xff" + node_payload]
    for marker, normal, refs in COMPOSITE_FACES:
        body_parts.append(_facet_record(marker, normal, refs, width=1))
    # Node-first, pool-after (the measured order, 2026-11-18 #50 B3).
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + bytes([len(corner_points)])
        + b"".join(
            NESTED_VREC + struct.pack("<fff", *v) for v in corner_points
        )
    )
    body_parts.append(
        NESTED_FULL_WRAP
        + NESTED_EDGE_SUBKIND
        + bytes([12])
        + b"".join(
            b"\x02\x02" + struct.pack(">BB", a, b) for a, b in COMPOSITE_EDGES
        )
    )
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    header = (
        MAGIC
        + struct.pack(">II", d8n, catalog_len)
        + b"\xff" * 8
        + b"\x00" * 8
    )
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    return header + body + catalog + tail126


def _composite_payload(variant: str) -> bytes:
    if variant == "geometry-othercontainer-composite-law":
        return _nested_store_block(
            b"CATBRepModeContainer", _composite_store("geometry-composite-law")
        )
    preamble = 250 - len(storage_property_block(b"CATStdCont", b"CATContainer"))
    return (
        storage_property_block(b"CATStdCont", b"CATContainer")
        + b"\x00" * preamble
        + _composite_store(variant)
    )


def _geometry_store(variant: str) -> bytes:
    """The nested V5_CFV2 stream store: 32-byte header (big-endian
    dword8 = catalog offset, dword12 = catalog tail length, N2), body,
    minimal catalog (CB0001 magic + 36 B trailer satisfying the G1 N6
    laws: CB__END, C == D, G == tail length) and the 126 B inter-block
    tail with the writer registration block (N9).

    Stage-3a tail variants (#34): ``geometry-overshoot-tail`` overshoots
    dword8 by 9 B (G1 C3 — the shipped tail end runs past ``CB__END``);
    ``geometry-padded-tail`` zero-pads the 52-B catalog to dword12 =
    128 (G1 padded-tail — the trailer sits inside the tail);
    ``geometry-overshoot-bad-tail`` breaks C == D on top of the
    overshoot, so neither tail family recovers (fail-closed)."""
    faces = list(GEOMETRY_FACES)
    relisted = (6, 0, 4)
    if variant == "geometry-out-of-range-refs":
        marker, normal, refs = faces[0]
        faces[0] = (marker, normal, (4, 0, 6, 200))  # 200 >= pool size 8
    if variant == "geometry-open-shell":
        faces = faces[:5]  # drop the x=20 face: real sheet-like shell (F6)

    pool_walk = list(GEOMETRY_POOL_WALK)
    facet_width = 1
    if variant == "geometry-u16be-facets":
        # The 300-vertex pool (8 corners + 292 lex-smaller fillers):
        # the P1g ff-escaped count, and the faces re-encoded with u16be
        # lex ranks — every rank is >= 292 (the fillers all sort before
        # the corners), so the first ref's high byte poisons every u8
        # count window (1 != 4 at k=1; the k=5 sum >= 53) and the u16be
        # parse tiles exactly: the unanimous exact-tile vote sets
        # prefer=2 (F1w). Resolved through the lex map by coordinates
        # (the COMPOSITE_SLANTED_FACES pattern).
        pool_walk = list(GEOMETRY_POOL_WALK) + [
            (0.0, -1000.0 - float(i), 0.0) for i in range(292)
        ]
        walk_rank = {
            walk: rank
            for rank, walk in enumerate(
                sorted(
                    range(len(pool_walk)),
                    key=lambda i: (pool_walk[i][0], pool_walk[i][1], pool_walk[i][2]),
                )
            )
        }
        faces = [
            (
                marker,
                normal,
                tuple(walk_rank[GEOMETRY_LEX[r]] for r in refs),
            )
            for marker, normal, refs in faces
        ]
        facet_width = 2
    if variant == "geometry-degenerate-cross":
        # The z=0 face's strip re-threaded through a 9th vertex
        # collinear on that face's diagonal: triangle 0 has three
        # DISTINCT vertices and an exactly-zero cross product — the
        # (0.0, 0.0, 0.0) tuple-equality skip (F7's second arm; the
        # open-shell fixture's 0x41 record only reaches the
        # repeated-vertex arm).
        pool_walk = list(GEOMETRY_POOL_WALK) + [(10.0, 0.0, 0.0)]
        walk_rank = {
            walk: rank
            for rank, walk in enumerate(
                sorted(
                    range(len(pool_walk)),
                    key=lambda i: (pool_walk[i][0], pool_walk[i][1], pool_walk[i][2]),
                )
            )
        }
        z0_walks = [GEOMETRY_LEX[r] for r in (4, 0, 6, 2)]  # the z=0 face corners
        mid_walk = 8  # (10.0, 0.0, 0.0)
        new_walks = [z0_walks[0], mid_walk, z0_walks[1], z0_walks[2], z0_walks[3]]
        faces = [
            (marker, normal, tuple(walk_rank[GEOMETRY_LEX[r]] for r in refs))
            for marker, normal, refs in faces
        ]
        faces[0] = (
            0x4A,
            (0.0, 0.0, -1.0),
            tuple(walk_rank[w] for w in new_walks),
        )
    if variant == "geometry-relisted-facet-two-boxes":
        # A second closed box on the x=20 wall of the first, with its own
        # eight points: the wall is there twice, at the same positions and
        # with other indices.  It is the mirror image, so each reference
        # list runs the other way.
        mirror = [(40.0 - x, y, z) for x, y, z in GEOMETRY_POOL_WALK]
        pool_walk = list(GEOMETRY_POOL_WALK) + mirror
        ranks = sorted(range(16), key=lambda i: pool_walk[i])
        first, second = (
            [ranks.index(shift + walk) for walk in GEOMETRY_LEX] for shift in (0, 8)
        )
        faces = [
            (marker, normal, tuple(first[r] for r in refs))
            for marker, normal, refs in GEOMETRY_FACES
        ] + [
            # Both orders turn the face over and keep its diagonal.
            (
                marker,
                (-normal[0], normal[1], normal[2]),
                tuple(
                    second[refs[i]]
                    for i in ((0, 2, 1, 3) if marker == 0x4A else (0, 3, 2, 1))
                ),
            )
            for marker, normal, refs in GEOMETRY_FACES
        ]
        relisted = tuple(first[r] for r in relisted)
    if variant == "geometry-relisted-facet-extended":
        # One triangle of the x=20 wall is in an extended record, and the
        # facet that the file lists twice has its edge {4, 6}.
        marker, normal, (a, _b, c, d) = faces[5]
        faces[5] = (marker, normal, (a, c, d))
    if variant == "geometry-nan-coords":
        # G2 P3 violation: NaN f32le coordinate in the 4th walked vertex.
        x, y, z = pool_walk[3]
        pool_walk[3] = (float("nan"), y, z)
    vertices = pool_walk
    if variant == "geometry-truncated-pool":
        # G2 P2g violation: count field 8, only 6 records before facets.
        vertices = pool_walk[:6]

    # The pool group's count field: 300 ff-escaped on the u16be
    # variant (the P1g escape path); 8 everywhere else — the
    # truncated-pool corruption REQUIRES the field to stay 8 while the
    # walked records drop to 6 (the G2 P2g violation under test).
    # Exception (review F1, ticket #41, 2026-11-14): degenerate-cross
    # grows pool_walk to 9 records the re-threaded strip references —
    # the field must state 9, or the walk stops at 8, the 9th rank
    # lands beyond the pool, and BOTH twins refuse undecoded-variant
    # before reaching the (0.0, 0.0, 0.0) cross arm the fixture exists
    # to exercise at the seam.
    pool_count_field = 300 if variant == "geometry-u16be-facets" else (
        9 if variant == "geometry-degenerate-cross"
        else 16 if variant == "geometry-relisted-facet-two-boxes" else 8
    )
    body_parts = [
        NESTED_FULL_WRAP
        + NESTED_POOL_SUBKIND
        + _p1g_count(pool_count_field)
        + b"".join(NESTED_VREC + struct.pack("<fff", *v) for v in vertices)
    ]
    if variant in ("geometry-composite-index-space", "geometry-seebody-composite"):
        # G3 F8's edge-table sketch: 6-byte `02 02 (u16be)(u16be)`
        # records — the composite index-space marker (open question 1).
        body_parts.append(
            NESTED_FULL_WRAP
            + NESTED_EDGE_SUBKIND
            + b"".join(
                b"\x02\x02" + struct.pack(">HH", a, b)
                for a, b in _geometry_box_edges_lex()
            )
        )
    for marker, normal, refs in faces:
        if variant == "geometry-missing-facet-payload":
            # Cut after the count byte, before the references: no
            # (width, k) parse survives the tiling law.
            rec = bytes([0x01, marker, 0x01, 0xFF]) + struct.pack("<I", len(refs))
            rec += struct.pack("<fff", *normal) + bytes([len(refs), 0, 0])
            body_parts.append(rec)
        else:
            body_parts.append(_facet_record(marker, normal, refs, width=facet_width))
    if variant.startswith("geometry-relisted-facet"):
        # The z=0 strip (4, 0, 6, 2) emits (4,0,6); this second record
        # emits (6,0,4), so the edges of that facet have three uses.
        body_parts.append(_facet_record(0x42, None, relisted))
    if variant == "geometry-relisted-facet-extended":
        body_parts.append(_extended_record_047((4, 6, 7)))
    if variant == "geometry-relisted-facet-fin":
        # A fin on the edge {4, 0}, across the box: without the copy that
        # edge still has three uses.
        body_parts.append(_facet_record(0x42, None, (0, 4, 7)))
    if variant == "geometry-open-shell":
        # A well-formed 0x41 triangle-list record (F9 byte law n == 3*ty)
        # whose single loop repeats one rank: the strip reading is
        # degenerate and skipped (F7), the marker surfaces as an
        # unresolved facet family.
        body_parts.append(_facet_record(0x41, None, (0, 0, 0)))
    if variant == "geometry-empty-body":
        # W8: a located, validated store whose body carries no geometry
        # payload of any pinned kind (0 pool groups, 0 wrapper markers,
        # 0 facet candidates) -> the named ``empty-geometry-store``
        # class (the CAA fixture cluster's signature, W8 evidence).
        body_parts = []
    body = b"".join(body_parts)

    catalog_len = NESTED_CATALOG_LEN
    d8n = 32 + len(body)
    d12n = NESTED_CATALOG_LEN
    after_catalog = b""
    if variant in ("geometry-overshoot-tail", "geometry-overshoot-bad-tail"):
        # G1 C3: dword8 overshoots the catalog magic by k = 9 (a corpus
        # family value); the shipped tail window inherits the same
        # overshoot and runs k B past CB__END.
        d8n += OVERSHOOT_K
        after_catalog = b"\x00" * OVERSHOOT_K
    elif variant == "geometry-padded-tail":
        # G1 padded-tail: the trailer sits inside the tail; dword12 is
        # rounded up and the difference is zero padding.
        d12n = PADDED_TAIL_LEN
    nested_magic = b"V5_CFV3\x00" if variant == "geometry-bad-nested-magic" else MAGIC
    header = nested_magic + struct.pack(">II", d8n, d12n) + b"\xff" * 8 + b"\x00" * 8
    catalog = NESTED_CB0001 + struct.pack(
        ">7I", 1, 0, 0xE7, 0xE8 if variant == "geometry-overshoot-bad-tail" else 0xE7, 0, 0, catalog_len
    ) + TRAILER_MARKER
    tail126 = registration_block() + b"\x00" * (126 - 41)
    if variant == "geometry-padded-tail":
        padding = b"\x00" * (PADDED_TAIL_LEN - NESTED_CATALOG_LEN)
        return header + body + catalog + padding + tail126
    return header + body + catalog + after_catalog + tail126


#: Stage-3a tail-variant constants (#34): the dword8 overshoot k (the
#: census family spans 5..28, mode 13; 9 appears twice) and the padded
#: dword12 (corpus rounds to 3,072/4,096; the fixture uses a small one).
OVERSHOOT_K = 9
PADDED_TAIL_LEN = 128


def _nested_store_block(name: bytes, store_bytes: bytes | None) -> bytes:
    """One storage block carrying (or not carrying) a nested store.

    With a store, the preamble lands its origin at block + 250 (G1 N1h:
    the 248..268 window covers 1,051/1,056 corpus header stores); with
    ``None`` the block region is marker-free filler (G1 N10's
    store-less family)."""
    block = storage_property_block(name, b"CATContainer")
    if store_bytes is None:
        return block + b"\x00" * 96
    preamble = 250 - len(block)
    return block + b"\x00" * preamble + store_bytes


def _surface_bspline_payload(
    degenerate: bool = False,
    bulged: bool = False,
) -> bytes:
    """A CATPrtCont block carrying one exact ``a5 03 34`` B-spline record.

    Degree-5 C2, non-rational: ``n_u = 4``, ``n_v = 3`` distinct knots,
    hence a ``12 x 9`` pole net (the ``9*n_u*n_v`` grid law) and a
    ``30 + 8*(n_u+n_v) = 86``-byte head.  The poles sweep x by 10 mm
    per row, y by 8 mm per column and curve gently in z, so the surface
    is planar-ish but not flat and the tessellator refines it.  When
    ``bulged`` is true, z forms a smooth interior dome peaking away from
    all four corners so interior ``(u, v)`` tensor-product contraction
    sets ``bounding_box`` max z.  The payload closes on the measured
    152-byte tail.  Corpus-free bytes: the twin of
    ``scripts/triage/probe_surface_head.py``'s hand-built fixture, in a
    block the exporter's surface scanner can find.
    """
    knots_u = (0.0, 30.0, 60.0, 110.0)
    knots_v = (0.0, 24.0, 64.0)
    head = struct.pack("<IIBI", 5, len(knots_u), 0, 2)
    head += b"".join(struct.pack("<d", value) for value in knots_u)
    head += b"\x01"
    head += struct.pack("<IIBI", 5, len(knots_v), 0, 2)
    head += b"".join(struct.pack("<d", value) for value in knots_v)
    head += b"\x01\x00\x00"
    if bulged:
        poles = b"".join(
            struct.pack(
                "<3d",
                10.0 * i,
                8.0 * j,
                0.02 * i * (11 - i) * j * (8 - j),
            )
            for i in range(12)
            for j in range(9)
        )
    else:
        poles = b"".join(
            struct.pack("<3d", 10.0 * i, 8.0 * j, 0.02 * i * i)
            for i in range(12)
            for j in range(9)
        )
    if degenerate:
        # Every pole is the origin: the head still parses and the net is
        # plausible, but the surface has no arc (knot span = 0) and is
        # refused by the evaluable battery -> ``no-evaluable-surface``.
        poles = bytes(24 * 12 * 9)
    payload = head + poles + bytes(152)
    frame = b"\xa5\x03\x34" + struct.pack("<I", len(payload)) + b"\x0f" + payload
    block = storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + frame


def _surface_patch_payload(rational: bool = False) -> bytes:
    """A CATPrtCont block carrying one subtype-4 patch record.

    ``n_u = n_v = 2``, ``degree_v = 2``, so ``poles = 6 x 3``.  The u
    knots are chord-length (the net sweeps 50 mm across 5 spans) and the
    v lane spans the 16 mm column sweep.  The rational twin appends one
    weight per pole after the coordinates.  Both close on the measured
    152-byte tail; the block is the surface fixture's block with the
    patch frame in place of the two-lane one.
    """
    knots_u = (0.0, 50.0)
    knots_v = (0.0, 16.0)
    degree_v = 2
    head = struct.pack("<II", 5, len(knots_u)) + bytes([4])
    head += b"".join(struct.pack("<d", value) for value in knots_u)
    head += b"\x01"
    head += struct.pack("<II", degree_v, len(knots_v)) + bytes([4])
    head += b"".join(struct.pack("<d", value) for value in knots_v)
    head += bytes([0x01, 0x01 if rational else 0x00, 0x00])
    poles_u = 3 * len(knots_u)
    poles_v = (degree_v + 1) + 3 * (len(knots_v) - 2)
    poles = b"".join(
        struct.pack("<3d", 10.0 * i, 8.0 * j, 0.02 * i * i)
        for i in range(poles_u)
        for j in range(poles_v)
    )
    weights = b"".join(
        struct.pack("<d", 1.0) for _ in range(poles_u * poles_v)
    ) if rational else b""
    payload = head + poles + weights + bytes(152)
    frame = b"\xa5\x03\x34" + struct.pack("<I", len(payload)) + b"\x0f" + payload
    block = storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + frame


def _point_grid_points(rows: int = 4, stalled: bool = False):
    """A row-major net: rows advance x/z, columns advance y."""
    points = []
    for i in range(rows):
        source = i - 1 if stalled and i == rows - 1 else i
        for j in range(5):
            points.append((10.0 * source, 8.0 * j, 2.0 * source))
    return points


def _grid_record(points, cls: int = 0x00E7) -> bytes:
    payload = b"".join(struct.pack("<3d", *point) for point in points)
    return (
        b"\xe5\x0d"
        + b"\x03"
        + struct.pack("<H", cls)
        + struct.pack("<I", len(payload))
        + struct.pack("<I", 100)
        + payload
    )


def _point_grid_payload(stalled: bool = False) -> bytes:
    """A CATPrtCont block carrying one chained ``e5 0d`` grid run.

    The meshable grid is a row-major 4x5 net: each station row is
    constant in x/z and advances y across the five sample columns, so
    the committed shape law reads ``rows=4, cols=5`` and the
    triangulation is two cells per quad.  The valid fixture also carries
    a 5x5 net whose last station row repeats, so one grid meshes and one
    is refused by the stall gate (the ``grid-candidates-refused``
    warning path); the stalled twin carries only the stalled net, which
    is the named ``untriangulable-grid`` fixture.  Every run chains at
    least three records (the committed record law admits three), the
    grid record's class is ``0x00e7`` — the class the corpus' 98 grids
    use — and the filler records carry four bytes so they can never
    render as a point run.
    """
    grids = [_point_grid_points(stalled=True)] if stalled else [
        _point_grid_points(4),
        _point_grid_points(5, stalled=True),
    ]
    records = [_grid_record(points) for points in grids]
    records.append(_grid_record(b"", cls=0x0018))
    records.append(_grid_record(b"", cls=0x0018))
    block = storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + b"".join(records)


def _profile_points(count: int = 6):
    """A single-row profile: no ``>=3x3`` grid reading exists."""
    return [(6.0 * i, 0.0, 1.5 * i) for i in range(count)]


def _no_surface_points_payload() -> bytes:
    """A CATPrtCont block with a decoded profile run and no surface.

    The six points are an f64le triple run (a single row: below the
    ``rows >= 3`` grid bar), so the grid path owns nothing and the
    export falls to the display-carrier route: six points, no segment,
    no triangle.  The two filler records keep the ``e5 0d`` chain law
    (at least three records).
    """
    records = [
        _grid_record(_profile_points()),
        _grid_record(b"", cls=0x0018),
        _grid_record(b"", cls=0x0018),
    ]
    block = storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + b"".join(records)


def _e5_ref(value: int) -> bytes:
    return bytes((0x80 + value,)) if value < 0x80 else b"\x18" + struct.pack("<H", value)


def _e5_refs(*values: int) -> bytes:
    return bytes((0x80 + len(values),)) + b"".join(_e5_ref(value) for value in values)


#: The bolt of ``_e5_torus_cap_payload``: shaft radius and length, major and
#: minor radius of the head's torus, tube angle of the rim, phase of the seam.
E5_CAP_SHAFT, E5_CAP_LENGTH = 4.0, 20.0
E5_CAP_MAJOR, E5_CAP_MINOR = 0.5, 12.0
E5_CAP_RIM_PHI, E5_CAP_PHASE = 2.0 * math.pi - 0.6, 0.4
E5_CAP_POLE_PHI = math.pi + math.acos(E5_CAP_MAJOR / E5_CAP_MINOR)


def _e5_torus_cap_payload(rim_shift: float = 0.0, pole_turns: int = 0) -> bytes:
    """A bolt whose domed head is two faces on a class-0xcc torus (#1197).

    The layout is the one measured on NewScrew: a shaft of two cylinder
    faces, a disc below, a ring plane, and a head of two caps.  Each cap
    names the torus itself and has three edges: a rim arc, keyed by the
    0x97 arc of the ring plane, and two meridians that run down to the
    pole, keyed by their own torus form.  The halves of one circle share
    their p-curves, and the seam meridian has two forms one turn apart.
    ``rim_shift`` moves the rim circle off the torus, and ``pole_turns``
    makes the meridians reach the same pole by another way round the tube.
    """
    records: list[bytes] = []
    ids = iter(range(200, 1000))

    def add(record_class: int, payload: bytes) -> int:
        record_id = next(ids)
        records.append(
            b"\xe5\x0d\x03"
            + struct.pack("<HII", record_class, len(payload), record_id)
            + payload
        )
        return record_id

    def surface(record_class: int, *values: float) -> int:
        return add(record_class, b"\x80" + struct.pack(f"<{len(values)}d", *values))

    def pcurve(surface_id: int, *values: float) -> int:
        return add(0x0096, _e5_refs(surface_id) + struct.pack("<6d", *values))

    major, minor = E5_CAP_MAJOR, E5_CAP_MINOR
    rim_radius = major + minor * math.cos(E5_CAP_RIM_PHI)
    v_rim = minor * E5_CAP_RIM_PHI
    v_pole = minor * (E5_CAP_POLE_PHI + 2.0 * math.pi * pole_turns)
    frame = (1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    unbounded = (1.0, 1.0, -1e6, 1e6, -1e6, 1e6)
    bottom = surface(0x00C8, 0.0, 0.0, 0.0, *frame, *unbounded)
    ring = surface(0x00C8, 0.0, 0.0, E5_CAP_LENGTH, *frame, *unbounded)
    shaft = surface(
        0x00C9, 0.0, 0.0, 0.0, *frame, E5_CAP_SHAFT,
        0.0, 2.0 * math.pi * E5_CAP_SHAFT, 0.0, E5_CAP_LENGTH, 1.0, 1.0,
    )  # fmt: skip
    limits = (0.0, 2.0 * math.pi, E5_CAP_POLE_PHI, E5_CAP_RIM_PHI)
    torus = surface(
        0x00CC,
        0.0, 0.0, E5_CAP_LENGTH + minor * math.sin(E5_CAP_RIM_PHI),
        1.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, -1.0,
        major, minor, *limits, *limits, major, minor, 0.0,
    )  # fmt: skip
    vertices = [next(ids) for _ in range(7)]
    foot_a, foot_b, neck_a, neck_b, rim_a, rim_b, pole = vertices
    phase = E5_CAP_PHASE

    def edge(curve: int, form: int, ends: tuple, values: tuple) -> int:
        """One edge-use: both parameter records key the curve and one form."""
        parameters = [
            add(
                0x000E,
                _e5_refs(curve, form)
                + struct.pack("<I", 2)
                + struct.pack("<dI", value, 1) * 2,
            )
            for value in values
        ]
        return add(0x00FF, _e5_refs(curve, *ends, *parameters) + b"\x21")

    def circle(plane: int, form: int, radius: float, first: int, second: int, x=0.0):
        """The plane's 0x97 arc and the two halves of its circle."""
        arc = add(
            0x0097,
            _e5_refs(plane)
            + struct.pack(
                "<7d", x, 0.0, 0.0, radius,
                radius * phase, radius * (phase + 2.0 * math.pi), 1.0,
            ),
        )  # fmt: skip
        curve = add(0x00C0, _e5_refs(arc, form) + b"\x00" * 8)
        turns = [radius * (phase + step * math.pi) for step in range(3)]
        return arc, (
            edge(curve, arc, (first, second), (turns[0], turns[1])),
            edge(curve, arc, (second, first), (turns[1], turns[2])),
        )

    def line(ends: tuple, values: tuple, *forms: int) -> int:
        curve = add(0x00C0, _e5_refs(*forms) + b"\x00" * 8)
        return edge(curve, forms[0], ends, values)

    along = (E5_CAP_SHAFT * phase, E5_CAP_SHAFT * (phase + math.pi))
    foot_form = pcurve(shaft, 0.0, 0.0, 1.0, 0.0, *along)
    neck_form = pcurve(shaft, 0.0, E5_CAP_LENGTH, 1.0, 0.0, *along)
    foot_arc, foot = circle(bottom, foot_form, E5_CAP_SHAFT, foot_a, foot_b)
    neck_arc, neck = circle(ring, neck_form, E5_CAP_SHAFT, neck_a, neck_b)
    rim_form = pcurve(
        torus, 0.0, v_rim, 1.0, 0.0, -major * (phase + math.pi), -major * phase
    )
    rim_arc, rim = circle(ring, rim_form, rim_radius, rim_a, rim_b, rim_shift)

    walls = [
        pcurve(shaft, E5_CAP_SHAFT * angle, 0.0, 0.0, 1.0, 0.0, E5_CAP_LENGTH)
        for angle in (phase, phase + 2.0 * math.pi, phase + math.pi)
    ]
    wall_a = line((foot_a, neck_a), (0.0, E5_CAP_LENGTH), walls[0], walls[1])
    wall_b = line((foot_b, neck_b), (0.0, E5_CAP_LENGTH), walls[2])
    # The torus axis points down, so its angle runs against the plane's.
    domes = [
        pcurve(torus, -major * angle, 0.0, 0.0, 1.0, v_pole, v_rim)
        for angle in (phase, phase + 2.0 * math.pi, phase + math.pi)
    ]
    dome_a = line((rim_a, pole), (v_rim, v_pole), domes[0], domes[1])
    dome_b = line((rim_b, pole), (v_rim, v_pole), domes[2])

    def face(surface_id: int, *loops: tuple) -> int:
        loop_ids = [
            add(0x0209, _e5_refs(*loop) + b"\x00" * (7 + 3 * len(loop)))
            for loop in loops
        ]
        return add(0x0000, _e5_refs(surface_id, *loop_ids) + b"\x01\x00")

    faces = (
        face(shaft, (foot_form, foot[0], walls[2], wall_b,
                     neck_form, neck[0], walls[0], wall_a)),
        face(shaft, (foot_form, foot[1], walls[2], wall_b,
                     neck_form, neck[1], walls[1], wall_a)),
        face(torus, (domes[0], dome_a, domes[2], dome_b, rim_form, rim[0])),
        face(torus, (domes[2], dome_b, domes[1], dome_a, rim_form, rim[1])),
        face(bottom, (foot_arc, foot[0], foot_arc, foot[1])),
        face(ring, (rim_arc, rim[0], rim_arc, rim[1]),
             (neck_arc, neck[0], neck_arc, neck[1])),
    )  # fmt: skip
    body = add(
        0x0008,
        _e5_refs(*faces)
        + bytes((0x80 + len(faces),))
        + b"\x01\x00"
        + b"\xff\xff" * (len(faces) + 1),
    )
    add(0x0001, _e5_refs(body))
    block = storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + b"".join(records)


def _curve_record(family: int, payload: bytes, length: int | None = None) -> bytes:
    """One ``33 3X`` record behind its 7-B header (BR3 C1 layout)."""
    declared = len(payload) if length is None else length
    return (
        b"\x02\x00"
        + struct.pack("<H", 7)
        + b"\x00"
        + struct.pack("<H", declared)
        + bytes((0x33, family))
        + payload
    )


def _no_surface_curves_payload() -> bytes:
    """A CATPrtCont block with curve records and no surface.

    Four records: a law-holding ``33 32`` line (P = (10, 0, 0),
    Q = (0, 10, 0), the repeated P and ``|Q|`` = 10 — the G2
    ``[P][Q][P]+|Q|`` reading, so the display segment spans
    ``P -> P+Q``), a twin whose trailing length is wrong (the law fails,
    so nothing is displayed), a ``33 37`` circle (decoded center, no
    orientation law -> a point, never a guessed circle) and a ``33 36``
    record (undecoded, skipped).  No triangle is ever emitted.
    """
    line = struct.pack(
        "<10f", 10.0, 0.0, 0.0, 0.0, 10.0, 0.0, 10.0, 0.0, 0.0, 10.0
    )
    broken = struct.pack(
        "<10f", 40.0, 0.0, 0.0, 0.0, 10.0, 0.0, 40.0, 0.0, 0.0, 7.0
    )
    circle = struct.pack(">4f", 30.0, 40.0, 0.0, 5.0) + b"\x00\x00"
    records = (
        _curve_record(0x32, line, length=2)
        + _curve_record(0x32, broken, length=2)
        + _curve_record(0x37, circle)
        + _curve_record(0x36, b"\x00\x00")
    )
    block = storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + records


def _no_surface_polyline_payload() -> bytes:
    """A CATPrtCont block with a clean pool and a ``01 01`` list (N-603).

    The pool holds 4 vertices in walk order (10,0,0), (0,0,0),
    (10,10,0), (0,10,0), so the lex ranks 0..3 name walk positions
    1, 3, 0, 2.  The u8 list carries 4 records: a 3-point strip
    (ranks 0, 2, 3 -> 2 segments), a 2-point segment (ranks 1, 3), a
    coincident pair (ranks 1, 1 -> no length, skipped) and a pair with a
    reference outside the pool (rank 9, skipped).  A trailing wrapper
    (a count-0 ``01 06`` group, not an established pool) ends the list.
    No facet header, no a5 frame, no grid run: the display route draws
    5 points and 3 segments.
    """
    vertices = ((10.0, 0.0, 0.0), (0.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0))
    pool = (
        NESTED_FULL_WRAP
        + b"\x01\x06"
        + bytes([len(vertices)])
        + b"".join(b"\x05\x08\x01" + struct.pack("<3f", *v) for v in vertices)
    )
    polyline = (
        b"\x01\x01\x04"
        + b"\x02\x03\x00\x02\x03"
        + b"\x02\x02\x01\x03"
        + b"\x02\x02\x01\x01"
        + b"\x02\x02\x01\x09"
    )
    end = NESTED_FULL_WRAP + b"\x01\x06\x00"
    block = storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + pool + polyline + end


def _geometry_payload(variant: str) -> bytes:
    """The storage blocks + property preambles + nested store(s).

    Default: one ``CATStdCont`` block carrying the store. The stage-3a
    recovery variants place the store per its census family (#34):
    ``geometry-seebody-store``/``-seebody-composite``/``-seebody-empty``
    in a ``CATSeeBodyCont`` block (no ``CATStdCont`` block at all — the
    no_stdcont family), ``geometry-xdoclink-store`` in a
    ``CATXDocLinkCont`` block behind a store-less ``CATStdCont`` block
    (the next_block_store family)."""
    if variant == "geometry-surface-bspline":
        return _surface_bspline_payload()
    if variant == "geometry-surface-bspline-bulged":
        return _surface_bspline_payload(bulged=True)
    if variant == "geometry-surface-patch":
        return _surface_patch_payload()
    if variant == "geometry-surface-patch-rational":
        return _surface_patch_payload(rational=True)
    if variant == "geometry-surface-no-evaluable":
        return _surface_bspline_payload(degenerate=True)
    if variant == "geometry-point-grid":
        return _point_grid_payload()
    if variant == "geometry-point-grid-stalled":
        return _point_grid_payload(stalled=True)
    if variant == "geometry-no-surface-points":
        return _no_surface_points_payload()
    if variant == "geometry-no-surface-curves":
        return _no_surface_curves_payload()
    if variant == "geometry-e5-torus-cap":
        return _e5_torus_cap_payload()
    if variant == "geometry-no-surface-polyline":
        return _no_surface_polyline_payload()
    if variant in ("geometry-seebody-store", "geometry-seebody-composite"):
        return _nested_store_block(b"CATSeeBodyCont", _geometry_store(variant))
    if variant == "geometry-seebody-empty":
        return _nested_store_block(b"CATSeeBodyCont", None)
    if variant == "geometry-xdoclink-store":
        return _nested_store_block(b"CATStdCont", None) + _nested_store_block(
            b"CATXDocLinkCont", _geometry_store(variant)
        )
    if variant == "geometry-othercontainer-store":
        return _nested_store_block(b"CATBRepModeContainer", _geometry_store(variant))
    if variant == "geometry-self-named-store":
        # Secondary #810 self-named-tail catalog inside a CATIA block:
        # CB0001..CB__END ends > 126 B before region_end so primary
        # locate_store misses it and locate_self_named_stores recovers it.
        canonical = _geometry_store("geometry")
        inner = canonical[32 : canonical.index(NESTED_CB0001)]
        tail_prefix = NESTED_CB0001 + b"CATIA\x00"
        tail_len = len(tail_prefix) + 36
        trailer = (
            struct.pack(">7I", 1, 0, len(inner), len(inner), 0, 0, tail_len)
            + b"CB__END\x00"
        )
        hdr = storage_property_block(b"CATIA", b"CATContainer")
        return hdr + b"\x00" * (64 - len(hdr)) + inner + tail_prefix + trailer + b"\x00" * 200
    if variant == "geometry-othercontainer-behind-empty-stdcont":
        return _nested_store_block(b"CATStdCont", None) + _nested_store_block(
            b"CATBRepModeContainer", _geometry_store("geometry")
        )
    if variant == "geometry-stdcont-precedence":
        return _nested_store_block(
            b"CATStdCont", _geometry_store("geometry")
        ) + _nested_store_block(b"CATBRepModeContainer", _geometry_store("geometry"))
    if variant == "geometry-othercontainer-composite":
        return _nested_store_block(
            b"CATBRepModeContainer",
            _geometry_store("geometry-composite-index-space"),
        )
    if variant == "geometry-othercontainer-bad-tail":
        return _nested_store_block(
            b"CATBRepModeContainer",
            _geometry_store("geometry-overshoot-bad-tail"),
        )
    if variant == "geometry-second-store-exports":
        # Two CATStdCont blocks: the first store's tail matches neither
        # recovery family (the shipped malformed-store-header
        # rejection, fail-closed), the second is canonical — the first
        # exportable store wins, store_ordinal = 1 (V2 #41's
        # candidate-walk fixture).
        return _nested_store_block(
            b"CATStdCont",
            _geometry_store("geometry-overshoot-bad-tail"),
        ) + _nested_store_block(b"CATStdCont", _geometry_store("geometry"))
    preamble = 250 - len(storage_property_block(b"CATStdCont", b"CATContainer"))
    return (
        storage_property_block(b"CATStdCont", b"CATContainer")
        + b"\x00" * preamble
        + _geometry_store(variant)
    )


def build_fixture(
    kind: str = "part",
    *,
    seed: int = 0,
    variant: str | None = None,
    document_name: str | None = None,
) -> bytes:
    """Seeded deterministic fixture: same ``(kind, seed, variant)`` ->
    byte-identical output.

    ``kind`` selects the record table ("part" or "product", kind-law
    K1). The seed drives GUIDs, payload filler and table padding only —
    the structural skeleton is fixed. ``variant`` selects a valid shape
    (``None``, ``"dual-region"``, or a geometry-bearing nested-store
    variant) or one named corrupted variant (see the module docstring
    for the expected fitness/export classification of each).
    ``document_name`` stores a save-time name in the identity block
    (the C3 ``document_name`` claim; ``None`` omits the block).
    """
    if kind not in KIND_RECORDS:
        raise ValueError(f"unknown kind: {kind!r}")
    if variant not in VALID_VARIANTS + CORRUPTED_VARIANTS:
        raise ValueError(f"unknown variant: {variant!r}")

    if variant in COMPOSITE_VARIANTS:
        # Composite-store payload (G6 stage 2c #34): the store bytes are
        # a pure function of the variant; the same nesting as the
        # geometry fixtures.
        return build_catpart(
            header_dword=0x0000_0100,
            payload=_composite_payload(variant),
            pad_before_table=0x600 + (seed % 8) * 8,
            identity_name2=document_name,
        )

    if variant in GEOMETRY_VARIANTS:
        # Nested-store payload (G4 #32): the seed drives only the table
        # padding, as in A2; the store bytes are a pure function of the
        # variant so the expected pool/facet decode stays fixed. The
        # small plausible header dword keeps the H1 chain (A2's choice).
        return build_catpart(
            header_dword=0x0000_0100,
            payload=_geometry_payload(variant),
            pad_before_table=0x600 + (seed % 8) * 8,
            identity_name2=document_name,
        )

    rng = random.Random(seed)
    records = KIND_RECORDS[kind]
    pad_before_table = 0x600 + (seed % 8) * 8
    payload = bytes(rng.randrange(256) for _ in range(64)) if variant == "junk-payload" else struct.pack(
        ">Q", rng.getrandbits(64)
    ) * 8
    rng.getrandbits(64)  # burned to keep later draws on the writer's stream

    data = build_catpart(
        magic=b"X5_BADMAG" if variant == "bad-magic" else MAGIC,
        # A plausible small dword8 (the corpus tail is 3-124 KB; the
        # fixtures are ~2-3 KB, so it must sit below the file size for
        # the H1 chain to hold — only the oversized variant breaks it).
        header_dword=0xFFFF_FFFF if variant == "oversized-dword" else 0x0000_0100,
        records=records,
        dual_region=variant == "dual-region",
        with_trailer=variant != "missing-trailer",
        payload=payload,
        pad_before_table=pad_before_table,
        identity_name2=document_name,
    )

    if variant == "short-file":
        return data[:16]  # below the 32-byte header: documented container refusal
    if variant == "truncated-table":
        # Cut into the first record, after the 40-byte prefix but before
        # the names area ends, so the record model cannot complete. The
        # trailer (kept whole) carries the ORIGINAL dword12 in its G
        # field while the header dword12 is re-patched to the truncated
        # size: the H1 chain breaks by construction (tail-region-chain).
        first_record_start = 32 + pad_before_table
        cut = first_record_start + 48
        data = data[:cut] + data[-36:]
        # Re-patch header dword12 for the truncated size (the stale G
        # is the corruption under test).
        dword12 = len(data) - 0x0000_0100
        if not 0 <= dword12 <= 0xFFFFFFFF:
            dword12 = 0
        data = data[:12] + struct.pack(">I", dword12) + data[16:]
    return data


# --- compact see-body nodes (dyn-883) -----------------------------------
#
# The layout is in the docstring of ``catpart.geometry.seebody_gp``; these
# builders write it from the other side.

SEEBODY_SHAPES = {0: 3, 1: 0, 2: 1, 3: 2}


def p1g(value: int, escape: bool = False) -> bytes:
    """A u8, or ``ff`` and a u32le when it does not fit (or on demand)."""
    if value < 255 and not escape:
        return bytes([value])
    return b"\xff" + struct.pack("<I", value)


def seebody_face(
    tris=(),
    strips=(),
    fans=(),
    *,
    flag: int = 0x51,
    width: int = 1,
    name: bytes | None = b"32",
    color=(210, 210, 255),
    mark: int = 0x30,
    opacity: int = 0xFF,
    normal=(0, 0, 32767),
    escape: bool = False,
) -> bytes:
    """One face record, with the graphic attribute that ends it."""
    letter = "B" if width == 1 else "H"

    def refs(values) -> bytes:
        return struct.pack(f">{len(values)}{letter}", *values)

    planar = flag == 0x51
    out = bytes([flag]) + struct.pack("<I", 7)
    out += struct.pack("<H", 0xFFFF) if name is None else struct.pack("<H", len(name)) + name
    out += struct.pack("<10f", *[0.0] * 9, 10.0) + b"\x00"
    for value in (3 if planar else 0, len(tris), len(strips), len(fans)):
        out += p1g(value, escape and value > 0)
    out += b"\x01\x04" + struct.pack("<3h", *normal) if planar else b"\x01\x00"
    out += refs([v for tri in tris for v in tri])
    for loops in (strips, fans):
        out += refs([len(loop) for loop in loops])
        out += refs([v for loop in loops for v in loop])
    red, green, blue = color
    return out + bytes([0, mark, 4, 4, 0xFF, opacity, blue, green, red])


def seebody_unclosed_face(n_tris: int) -> bytes:
    """The head of a face record that declares ``n_tris`` triangles it lacks."""
    head = seebody_face([()], escape=True)
    at = head.index(b"\xff\x01\x00\x00\x00")
    return head[: at + 1] + struct.pack("<I", n_tris) + head[at + 5 : -9]


def seebody_normals(count: int, shapes=None) -> bytes:
    """``count`` normals along z: every x and y, or a 4-bit shape for each."""
    if not count:
        return b"\x00"
    if shapes is None:
        return p1g(3 * count) + bytes(4 * count) + bytes((count + 7) // 8)
    written = sum(shape < 6 for shape in shapes)
    table = bytearray((count + 1) // 2)
    for i, shape in enumerate(shapes):
        table[i // 2] |= shape << (4 * (i % 2))
    return p1g(3 * count) + p1g(2 * written) + bytes(4 * written) + bytes(table)


def seebody_node(
    points,
    faces,
    *,
    slots=None,
    short_counts: bool = False,
    normals: bytes = b"\x00",
    texture: bool = False,
    declared: int | None = None,
) -> bytes:
    """A node with its points and ``faces`` (record bytes).

    ``slots`` has the shape of each point; ``None`` writes them all with no
    table. ``declared`` is the face count of the node when it must be wrong.
    """
    out = b"\x04\x04\xfd\xff\x00\x00\x00\x01\x00"
    out += struct.pack("<fIfffI", 10.0, 0, 0.0, 0.0, 0.0, 6)
    out += b"\xff\xff\x00" if short_counts else b"\xff\xff\x02\x00"
    out += p1g(3 * len(points)) + p1g(len(faces) if declared is None else declared)
    out += b"\x00" + struct.pack("<ff", 0.2, 0.7853982) + b"\xa5\xd4\x68\x53"
    if slots is None:
        out += b"\x01" + b"".join(struct.pack("<3f", *point) for point in points)
    else:
        table = bytearray((len(points) + 3) // 4)
        words = []
        for i, (point, slot) in enumerate(zip(points, slots, strict=True)):
            table[i // 4] |= slot << (2 * (i % 4))
            words += point[3 - SEEBODY_SHAPES[slot] :]
        out += b"\x00" + bytes(table) + struct.pack("<I", len(words))
        out += struct.pack(f"<{len(words)}f", *words)
    out += b"\x02" + bytes(8 * len(points)) if texture else b"\x00"
    return out + normals + b"".join(faces) + b"\x00"


# --- the viewer's native-color + crease fixture (honesty audit 2026-11-29) ---
#
# A compact see-body face-GP part (the route with per-triangle native colors):
# four 10 mm panels A-B-C-D in a strip. A->B folds 20 deg, B->C is coplanar,
# C->D folds a further 40 deg. Under the viewer's 28 deg crease law A, B and C
# share one smoothing group and D splits off. The two native colors change at
# the COPLANAR B|C hinge, so the color split never coincides with (and never
# masks) a crease decision.

SEEBODY_CREASE_COLORS = ((200, 40, 40), (40, 40, 200))


def seebody_crease_points() -> list[tuple[float, float, float]]:
    import math

    d20 = (math.cos(math.radians(20)), 0.0, math.sin(math.radians(20)))
    d60 = (math.cos(math.radians(60)), 0.0, math.sin(math.radians(60)))

    def step(p, d):
        return (p[0] + 10 * d[0], p[1], p[2] + 10 * d[2])

    pts = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]
    pts += [step(pts[1], d20), step(pts[2], d20)]  # 4, 5: B's far hinge
    pts += [step(pts[4], d20), step(pts[5], d20)]  # 6, 7: C, coplanar with B
    pts += [step(pts[6], d60), step(pts[7], d60)]  # 8, 9: D, +40 deg
    return pts


#: Panels A+B (first record, first color) and C+D (second record, second).
SEEBODY_CREASE_RECORDS = (
    ((0, 1, 2), (0, 2, 3), (1, 4, 5), (1, 5, 2)),
    ((4, 6, 7), (4, 7, 5), (6, 8, 9), (6, 9, 7)),
)


def build_seebody_crease_fixture() -> bytes:
    return seebody_node(
        seebody_crease_points(),
        [
            seebody_face(tris, color=color)
            for tris, color in zip(SEEBODY_CREASE_RECORDS, SEEBODY_CREASE_COLORS, strict=True)
        ],
    )


# --- the bag-rep Cube object (N-234, #817; 2026-12-17) ------------------
#
# A synthetic CATSeeBodyCont payload carrying the CATSurfacicRep class
# record measured on Cube.CATPart (b00e31c8...): its count-framed f32
# array (declared count 51 at record offset +63, a 12-byte header of
# faces, zero and sag, then 17 triples) is the 8 corners of an
# axis-aligned 240 x 140 x 20 box, once in full and then 9 repeats.
# dyn-845 read the first float (-120) as a part of the header, so its 17
# points were shifted by one float and one of them was no corner.  No
# connectivity law is claimed here.

BAGREP_CUBE_RECORD_PREFIX = bytes.fromhex(
    "f9faffff00000000304001fdff0000000100000000000000"
    "716d0b430000000000000000000000000000204100"
)
BAGREP_CUBE_ARRAY_GAP = bytes.fromhex("0600000000000000cdcc4c3e")
BAGREP_CUBE_POINTS = (
    (-120.0, -70.0, 20.0),
    (120.0, -70.0, 20.0),
    (-120.0, 70.0, 20.0),
    (120.0, 70.0, 20.0),
    (120.0, -70.0, 0.0),
    (-120.0, -70.0, 0.0),
    (120.0, 70.0, 0.0),
    (-120.0, 70.0, 0.0),
    (-120.0, 70.0, 0.0),
    (120.0, 70.0, 20.0),
    (120.0, -70.0, 20.0),
    (120.0, -70.0, 0.0),
    (120.0, 70.0, 0.0),
    (120.0, -70.0, 0.0),
    (-120.0, -70.0, 0.0),
    (-120.0, 70.0, 20.0),
    (-120.0, -70.0, 0.0),
)
#: The bytes after the array: a zero word, which also reads as a float.
BAGREP_CUBE_TAIL = bytes.fromhex("0000000000510000")


def build_bagrep_cube_fixture() -> bytes:
    """The synthetic Cube bag-rep record (N-234): 17 points, one box."""
    floats = b"".join(struct.pack("<3f", *point) for point in BAGREP_CUBE_POINTS)
    record = (
        struct.pack("<I", 14)
        + b"CATSurfacicRep"
        + BAGREP_CUBE_RECORD_PREFIX
        + struct.pack("<I", len(floats) // 4)
        + BAGREP_CUBE_ARRAY_GAP
        + floats
        + BAGREP_CUBE_TAIL
        + struct.pack("<I", 11)
        + b"CAT3DBagRep"
    )
    block = storage_property_block(b"CATSeeBodyCont", b"CATContainer")
    return build_catpart(
        header_dword=0x0000_0100,
        payload=block + b"\x00" * 64 + record,
        pad_before_table=0x600,
    )


# --- E5 body with fillets (issue #820) ----------------------------------

E5_BOX_CENTRES = (10.0, 6.0, 4.0)
E5_BOX_RADIUS = 2.0


def e5_refs(*values: int) -> bytes:
    """An E5 reference list: one byte below 0x80, else 0x18 and a u16le."""
    return bytes((0x80 + len(values),)) + b"".join(
        bytes((0x80 + value,)) if value < 0x80 else b"\x18" + struct.pack("<H", value)
        for value in values
    )


def _e5_filleted_box_records() -> bytes:
    """A box with all twelve edges rounded, as E5 records.

    Six planes, twelve kind-1 fillets (cylinders) and eight kind-3 fillets
    (sphere corners, each with one vertex on a pole). The edges take turns
    over the measured keying forms: upward, downward inside a longer native
    range, and one end that carries the curve's value alone at a native end.
    """
    records: list[bytes] = []
    next_id = 200

    def add(record_class: int, payload: bytes) -> int:
        nonlocal next_id
        next_id += 1
        head = b"\xe5\x0d\x03" + struct.pack(
            "<HII", record_class, len(payload), next_id
        )
        records.append(head + payload)
        return next_id

    radius, quarter = E5_BOX_RADIUS, E5_BOX_RADIUS * math.pi / 2.0
    signs = (-1.0, 1.0)
    corners = [(x, y, z) for x in signs for y in signs for z in signs]

    def unit(axis: int, sign: float) -> tuple[float, ...]:
        return tuple(sign if i == axis else 0.0 for i in range(3))

    fillets = set()

    def fillet(kind: int, surface_id: int) -> int:
        payload = e5_refs(surface_id) + struct.pack("<H", kind) + bytes(26)
        fillets.add(add(0xF1, payload))
        return next_id

    # A vertex is the point of a corner sphere on one axis.
    vertices = {
        (corner, axis): add(0x05, b"") for corner in corners for axis in range(3)
    }
    #: (surface, the sides as (vertex, vertex, uv, uv)) of each face.
    faces: list[tuple[int, list]] = []
    for corner in corners:
        x, y, z = corner
        centre = [s * c for s, c in zip(corner, E5_BOX_CENTRES, strict=True)]
        axes = [
            radius * value
            for axis in (unit(0, x), unit(1, y), unit(2, x * y))
            for value in axis
        ]
        limits = (0.0, quarter, -quarter, quarter, 1.0)
        words = (*centre, *axes, radius, *limits)
        surface = fillet(3, add(0xCB, b"\x80" + struct.pack("<18d", *words)))
        on_x, on_y, pole = ((corner, axis) for axis in range(3))
        top = x * y * z * quarter
        faces.append(
            (
                surface,
                [
                    (on_x, on_y, (0.0, 0.0), (quarter, 0.0)),
                    (on_y, pole, (quarter, 0.0), (quarter, top)),
                    (pole, on_x, (0.0, top), (0.0, 0.0)),
                ],
            )
        )
    for axis in range(3):
        i, j = (axis + 1) % 3, (axis + 2) % 3
        half = E5_BOX_CENTRES[axis]
        for first in signs:
            for second in signs:
                centre = [0.0, 0.0, 0.0]
                centre[i], centre[j] = (
                    first * E5_BOX_CENTRES[i],
                    second * E5_BOX_CENTRES[j],
                )
                frame = (*centre, *unit(i, first), *unit(j, second))
                limits = (0.0, quarter, -half - 1.0, half + 1.0, 1.0, 1.0)
                words = (*frame, radius, *limits)
                surface = fillet(1, add(0xC9, b"\x80" + struct.pack("<16d", *words)))

                def at(along: float, side: int) -> tuple:
                    corner = [0.0, 0.0, 0.0]
                    corner[axis], corner[i], corner[j] = along, first, second
                    v = first * second * along * half
                    return (tuple(corner), side), (0.0 if side == i else quarter, v)

                ring = [at(-1.0, i), at(-1.0, j), at(1.0, j), at(1.0, i)]
                faces.append((surface, _e5_ring(ring)))
        for sign in signs:
            origin = [0.0, 0.0, 0.0]
            origin[axis] = sign * (half + radius)
            limits = (1.0, 1.0, -1e6, 1e6, -1e6, 1e6)
            words = (*origin, *unit(i, 1.0), *unit(j, 1.0), *limits)
            surface = add(0xC8, b"\x80" + struct.pack("<15d", *words))
            ring = []
            for first, second in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)):
                corner = [0.0, 0.0, 0.0]
                corner[axis], corner[i], corner[j] = sign, first, second
                uv = (first * E5_BOX_CENTRES[i], second * E5_BOX_CENTRES[j])
                ring.append(((tuple(corner), axis), uv))
            faces.append((surface, _e5_ring(ring)))

    shared: dict[frozenset, list] = {}
    for index, (_surface, sides) in enumerate(faces):
        for side in sides:
            shared.setdefault(frozenset(side[:2]), []).append((index, side))
    loops: list[list[int]] = [[] for _ in faces]
    for turn, pair in enumerate(shared.values()):
        first, second = pair[0][1][:2]
        length = math.dist(*pair[0][1][2:])
        # 0: upward. 1: downward. 2: the end has only the curve's value.
        mode = turn % 3
        forms = []
        for index, (start, _end, uv0, uv1) in pair:
            if (start != first) != (mode == 1):
                uv0, uv1 = uv1, uv0
            delta = [(b - a) / length for a, b in zip(uv0, uv1, strict=True)]
            native = (-1.0 if mode else 0.0, length + (mode == 1))
            words = (*uv0, *delta, *native)
            forms.append(
                add(0x96, e5_refs(faces[index][0]) + struct.pack("<6d", *words))
            )
        curve = add(0xC0, e5_refs(*forms) + bytes(8))
        ends = (length, 0.0) if mode == 1 else (0.0, length)
        keys = [
            (curve, curve) if mode == 2 and number else (curve, *forms)
            for number in range(2)
        ]
        parameters = [
            add(
                0x0E,
                e5_refs(*key)
                + bytes((0x80 + len(key),))
                + struct.pack("<dI", value, 1) * len(key),
            )
            for key, value in zip(keys, ends, strict=True)
        ]
        uses = (curve, vertices[first], vertices[second], *parameters)
        edge = add(0xFF, e5_refs(*uses) + b"\x21")
        for form, (index, _side) in zip(forms, pair, strict=True):
            loops[index] += [form, edge]
    face_ids = []
    for (surface, sides), refs in zip(faces, loops, strict=True):
        count = len(sides)
        tail = bytes(9 + 6 * count)
        if surface in fillets:
            # The long loop form: (u, v) bounds and a trailer.
            tail += struct.pack("<4d", -1.0, -quarter, quarter, quarter) + bytes(41)
        loop = add(0x0209, e5_refs(*refs, surface) + tail)
        face_ids.append(add(0x00, e5_refs(surface, loop) + b"\x01\x00"))
    count = len(face_ids)
    tail = bytes((0x80 + count,)) + b"\x01\x00" + b"\xff\xff" * (count + 1)
    body = add(0x08, e5_refs(*face_ids) + tail)
    add(0x01, e5_refs(body))
    return b"".join(records)


def _e5_ring(ring: list) -> list:
    return [
        (ring[k][0], ring[(k + 1) % 4][0], ring[k][1], ring[(k + 1) % 4][1])
        for k in range(4)
    ]


def build_e5_filleted_box() -> bytes:
    """A CATPart whose only geometry is the filleted E5 box."""
    return build_catpart(
        header_dword=0x0000_0100,
        payload=storage_property_block(b"CATPrtCont", b"CATContainer")
        + bytes(64)
        + _e5_filleted_box_records(),
        pad_before_table=0x600,
    )
