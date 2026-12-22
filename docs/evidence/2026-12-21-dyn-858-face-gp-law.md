---
sources:
  - docs/evidence/data/dyn-858-face-gp-law.csv
  - docs/evidence/data/ab-b4e58cd-3033ec3-facegp-l2.csv
---

# dyn-858: face-gp law (2026-12-21)

Issue #1119.

## Question

Under the real `CATSurfacicRep` framing law, how many of the 17 Dev parts
with a `CATSurfacicRep` record read exactly their declared number of face
records, and how many gain L2 export?

## Method and reproduce

`scripts/triage/build_dyn858_face_gp_law.py` scans the 17 Dev parts that
contain a `CATSurfacicRep` record (corpus needed for `--scan`; `--check`
reads the committed CSV only). For each part it records the declared face
count at `lo+63`, the number of face records actually read by the chained
walk, the point count, the triangle count, open edges before and after
welding vertices by exact coordinate, and the signed volume. The L2 A/B
is `docs/evidence/data/ab-b4e58cd-3033ec3-facegp-l2.csv` (main `b4e58cd`
vs `3033ec3`, 1,381 Dev parts).

Run:

    .venv/bin/python scripts/triage/build_dyn858_face_gp_law.py --check

## Result

<!-- dyn-858:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | path | declared_faces | read_faces | points | triangles | open_edges | open_edges_welded | volume |
|---|---|---|---|---|---|---|---|---|
| 084841b3a206 | online/CAAScdPstUseCases/samples/CAAPstPad1_1.CATPart | 4 | 4 | 118 | 228 | 6 | 0 | 53999.796725 |
| 2e1684b0e046 | online/CAAScdGsiUseCases/samples/CAAGsiCreateJoinSurface.CATPart | 2 | 2 | 25 | 9 | 25 | 11 | 0.000000 |
| 43405f84effa | sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiToolEditionCustomization.CATPart | 18 | 12 | 286 | 352 | 144 | 144 | 84118.618649 |
| 4c361f3c5f63 | online/CAAScdAsmUseCases/samples/Plate.CATPart | 10 | 10 | 118 | 116 | 118 | 0 | 226500.000227 |
| 6769a88c824d | online/CAAScdPstUseCases/samples/CAAPstFunnel.CATPart | 4 | 4 | 32 | 60 | 0 | 0 | 15307.338321 |
| 7bd0eeed0006 | online/CAAScdStrUseCases/samples/grille/grid.CATPart | 0 | 0 | 0 | 0 | 0 | 0 | 0.000000 |
| 95636572111e | online/CAAScdKhwUseCases/samples/CAAKhwRuleBaseCreate.CATPart | 52 | 52 | 604 | 700 | 518 | 0 | 967234.316692 |
| 9c14d692c9e1 | sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiUserToolDatabaseCustomization.CATPart | 18 | 18 | 286 | 588 | 0 | 0 | 1528242.976822 |
| b00e31c89c8b | online/CAAScdDriUseCases/samples/Cube.CATPart | 6 | 6 | 17 | 12 | 22 | 0 | 672000.000000 |
| b0e07338249a | online/CAAScdPriUseCases/samples/Pad.CATPart | 6 | 6 | 16 | 12 | 20 | 0 | 324000.000000 |
| bce3f5be6c73 | online/CAAScdPstUseCases/samples/CAAPstHull.CATPart | 7 | 7 | 24 | 16 | 30 | 0 | 186000.000000 |
| c2598108ba61 | online/CAAScdAsmUseCases/samples/Screw.CATPart | 9 | 9 | 76 | 124 | 24 | 0 | 2990.733646 |
| c2d1ecc6dca4 | sample/CAACATMatInterfaces.edu/CNext/resources/graphic/CAASamplePart.CATPart | 6 | 6 | 20 | 12 | 24 | 0 | 160000.000000 |
| c39744ba28cd | online/CAAScdKniUseCases/samples/p2.CATPart | 6 | 6 | 19 | 12 | 20 | 0 | 46170.004541 |
| c485d068f876 | online/CAAScdKniUseCases/samples/p1.CATPart | 8 | 8 | 46 | 24 | 50 | 0 | 343773.546417 |
| dc7e292322cf | online/CAAScdKhwUseCases/samples/CAAKhwRuleBaseRead.CATPart | 52 | 52 | 604 | 700 | 518 | 0 | 967234.316692 |
| eaf6890653df | online/CAAScdPstUseCases/samples/CAAPstPad1_2.CATPart | 4 | 4 | 60 | 116 | 0 | 0 | 81085.560084 |
<!-- dyn-858:result-table:end -->

15 of the 17 parts read all declared faces. `43405f84effa` reads 12 of 18 in the stored order: the walk runs off the end of the first piece of the stream at byte offset 24017 [derived: measured walk] into bytes of another stream, where it finds a "normal" of `(0, 10240, 0)` (not unit length), so that record and the following ones are refused (fail-closed). The second piece of the same record sits at byte 132023 [derived: measured walk]. Joining the two pieces (in memory, via the prototype `defragment`) lets the reader read all 18 of 18 faces (588 triangles). `7bd0eeed0006` carries no face records (0 declared).

Two parts gain L2: `b00e31c89c8b` (Cube) and `2e1684b0e046` (CAAGsiCreateJoinSurface), which exported nothing before. The other parts show open edges in `open_edges` because their vertices are duplicated per face; after welding by exact coordinate (`open_edges_welded`) every one of them is 0 except `2e1684b0e046` (11, an open surface) and `43405f84effa` (144, partial read).

## What this does not show

It does not prove the Rust twin decides identically on every part (covered by
`scripts/wasm_parity.py` on the same 17 parts: 17/17 match) and it does not
measure exact-STEP L2 residual, only the export-level A/B.

## Reopen criterion

Reopen if a part with a `CATSurfacicRep` record reads fewer faces than it
declares without a documented cause, or if a future law change alters the
triangle count of any of the 15 fully-read parts.
