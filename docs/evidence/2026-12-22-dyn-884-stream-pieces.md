---
sources:
  - docs/evidence/data/dyn-884-stream-pieces-parts.csv
---

# dyn-884: a stream that the file stores in several pieces is read in one (2026-12-22)

Issue #1147 (N-265).

## Question

A CATPart can keep one stream in several separated pieces. Our readers walked
the raw bytes in file order. Which Dev meshes were wrong because of that, and
does reading each stream in one piece lose any?

## Method and reproduce

`scripts/triage/n265_stream_pieces_census.py --corpus-root <corpus>` puts the
streams of every Dev part in one piece. Where a piece moves, it exports the
mesh from the raw and from the rebuilt bytes, and scores both with the L2 gate
of the fitness runner. Two meshes with the same triangles by position, in
another order, get `other-order`; any other difference gets `changed`.
`--check` needs no corpus.

    .venv/bin/python scripts/triage/n265_stream_pieces_census.py --check

The run had 1,319 of the 1,381 Dev parts. The other 62 are `missing` in the
CSV: their public source no longer serves the bytes that the manifest names.
The 872 parts that are already whole were not exported twice in this run.

## Result

| Dev parts | Count |
|---|---|
| Rebuilt: at least one piece moves | 443 |
| Already whole | 872 |
| Not a `V5_CFV2` file | 4 |
| Not in this run | 62 |

The catalog walks to its trailer in all 1,315 files with the magic. No part
stops passing L2 and no closed mesh opens. Of the 443 rebuilt parts, 13 get
another mesh file. In 5 of them (`other-order`) every triangle is the same and
only the order changes. In 8 (`changed`) the shape changes:

| Part | File | Triangles before | Open edges before | Triangles after | Open edges after |
|---|---|---|---|---|---|
| `43405f84effa` | CAAMaiToolEditionCustomization | 352 | 144 | 588 | 0 |
| `530674d3eb8b` | backshell_F | 810 | 4 | 812 | 0 |
| `80aad8d83204` | 510.000_NOTE A | 68,464 | 5,648 | 75,312 | 6,164 |
| `bdd7ec876d08` | backshell_M | 9,142 | 1,208 | 10,198 | 1,300 |
| `c377cd208546` | BranchableBundleSegment4 | 10,696 | 1,516 | 11,376 | 1,620 |
| `d665cd12f7be` | BACK_SHELL | 7,120 | 1,004 | 8,230 | 1,156 |
| `d7ed0772bd39` | 512.000_NOTE A | 17,728 | 1,484 | 22,432 | 1,884 |
| `d9ad440e027b` | BranchableBundleSegment3 | 6,608 | 1,024 | 6,992 | 1,088 |

The 6 that stay open gain faces, and those faces bring their own open edges.

The issue names these 8 parts and 7 more. The 7 keep their triangles and open edges:

| Part | File | Triangles | Open edges | Mesh |
|---|---|---|---|---|
| `07d3c70bcaa6` | First_Back_Shell | 8,278 | 1,152 | other order |
| `086a4effaab7` | head | 352,349 | 4,613 | same |
| `0f0ff88b4bab` | backshell_F | 24,536 | 1,948 | other order |
| `abc92ce8f30b` | TouchCols_Strips | 2,314 | 0 | same |
| `e8c4fe200220` | FemaleHeader | 684 | 0 | other order |
| `eb8df968f4e0` | Second_Back_Shell | 24,536 | 1,948 | other order |
| `f393cea8abdf` | PinHeader | 1,012 | 0 | other order |

## Why four parts passed by luck

`pool.has_composite_space` takes the composite route when an `ff` follows a
`10 24 04 ff ff 00 00 00` wrapper. In the rebuilt bytes that `ff` opens an
escaped number of the same stream. In the raw bytes of `086a4effaab7`,
`abc92ce8f30b`, `e8c4fe200220` and `f393cea8abdf` the wrapper ends a piece, and
the `ff` belongs to another stream. Read in one piece, they take the clean
route, which had two faults. The counts in this section were read by hand from
those files, and no script keeps them:

1. **Loop count.** The type byte of a 4-byte facet header is the number of
   loops. The clean reader tried only 0 to 4. `f393cea8abdf` has records with
   42 and 41 loops, 336 of its 1,012 triangles. The reader now also tries the
   number that the record declares.
2. **Elements past the pool.** `abc92ce8f30b` declares 1,289 elements in its
   list node and its pool has 312. When the clean reader leaves a record unread
   and the node declares more elements than the pool holds, the store now goes
   to the composite decode. If its law does not cover the store, the clean mesh
   stands. `086a4effaab7` needs the same (178,149 elements, pool of 916).

The test that the issue suggests, declared elements against the pool, is not
enough as the only rule. On the parts up to 1.5 MB it took the mesh away from
43 [derived: 46 meshes that changed, less the 3 that still passed] that pass
today: their lists declare more elements, but the composite law does not cover
them.

## Where the rebuilt stream goes

A stream goes where its opening bytes are. The first version of this rebuild
used its lowest offset. Files put a later piece in a small hole near the start,
so the nested file moved in front of the `CATSeeBodyCont` or `CATStdCont` block
that names it, and 12 parts lost their mesh. The catalog of the rebuilt file
holds the new starts, so a second rebuild finds nothing to move.

A file that is damaged or made to be slow is returned as it is, with the reason.
A piece may not start inside the 16-byte header, and the nested files together
may read and rebuild at most 4 times the size of the file. No Dev part of this
run needs even one time its size.

## What this does not show

- The 62 parts that are not in this run, and the 872 whole parts before and
  after. The L2 A/B over all of Dev covers both, for L2 only.
- L2 does not measure the shape. The 6 open meshes have more of the part, not
  all of it.
- `catpart.describe` and `catpart.diff` get the new mesh. Their other sections
  still read the file as it is, because they report its offsets.
- The exact STEP writer is not part of this change.
- `catpart.tail_catalog` keeps its own walk of the catalog, with the old law.

## Reopen criterion

Reopen if a Dev part stops passing L2 or a closed mesh opens because its
streams are read in one piece, or if a catalog does not walk to its trailer.
