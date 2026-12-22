---
sources:
  - docs/evidence/data/dyn-858-face-gp-law.csv
  - docs/evidence/data/ab-b4e58cd-3033ec3-facegp-l2.csv
---

# dyn-858: face-gp law (2026-12-21)

Issue #1119.

## Question

What is the layout of a `CATSurfacicRep` record, how many of the 17 Dev parts
that hold one read all the faces they declare, and what does that change in L2?

## Method and reproduce

The layout is in the docstring of `src/catpart/geometry/face_gp.py`. In a
record that starts at `lo`, the number of floats is at `lo+63`, the number of
faces at `lo+67` and the points start at `lo+79`. The unit normals of the
curved points follow, and then the face records, one after the other. Each
face record ends with its own graphic attribute.

`scripts/triage/build_dyn858_face_gp_law.py --corpus-root` reads the 17 parts
with that code and with the reader it replaces (`27da570b`). `--check` compares
the table below with the committed CSV and needs no corpus. The L2 A/B is
`docs/evidence/data/ab-b4e58cd-3033ec3-facegp-l2.csv` (1,381 Dev parts).

    .venv/bin/python scripts/triage/build_dyn858_face_gp_law.py --check

## Result

<!-- dyn-858:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | path | declared_faces | read_faces | points | triangles | open_edges | open_edges_welded | volume | old_triangles | old_in_place |
|---|---|---|---|---|---|---|---|---|---|---|
| 084841b3a206 | online/CAAScdPstUseCases/samples/CAAPstPad1_1.CATPart | 4 | 4 | 118 | 228 | 6 | 0 | 53999.796725 | 112 | 0 |
| 2e1684b0e046 | online/CAAScdGsiUseCases/samples/CAAGsiCreateJoinSurface.CATPart | 2 | 2 | 25 | 9 | 25 | 11 | 0.000000 | 0 | 0 |
| 43405f84effa | sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiToolEditionCustomization.CATPart | 18 | 12 | 286 | 352 | 144 | 144 | 84118.618649 | 418 | 0 |
| 4c361f3c5f63 | online/CAAScdAsmUseCases/samples/Plate.CATPart | 10 | 10 | 118 | 116 | 118 | 0 | 226500.000227 | 100 | 0 |
| 6769a88c824d | online/CAAScdPstUseCases/samples/CAAPstFunnel.CATPart | 4 | 4 | 32 | 60 | 0 | 0 | 15307.338321 | 30 | 0 |
| 7bd0eeed0006 | online/CAAScdStrUseCases/samples/grille/grid.CATPart | 0 | 0 | 0 | 0 | 0 | 0 | 0.000000 | 0 | 0 |
| 95636572111e | online/CAAScdKhwUseCases/samples/CAAKhwRuleBaseCreate.CATPart | 52 | 52 | 604 | 700 | 518 | 0 | 967234.316692 | 559 | 0 |
| 9c14d692c9e1 | sample/CAAManufacturingItf.edu/CNext/resources/graphic/CAAMaiUserToolDatabaseCustomization.CATPart | 18 | 18 | 286 | 588 | 0 | 0 | 1528242.976822 | 560 | 0 |
| b00e31c89c8b | online/CAAScdDriUseCases/samples/Cube.CATPart | 6 | 6 | 17 | 12 | 22 | 0 | 672000.000000 | 0 | 0 |
| b0e07338249a | online/CAAScdPriUseCases/samples/Pad.CATPart | 6 | 6 | 16 | 12 | 20 | 0 | 324000.000000 | 4 | 0 |
| bce3f5be6c73 | online/CAAScdPstUseCases/samples/CAAPstHull.CATPart | 7 | 7 | 24 | 16 | 30 | 0 | 186000.000000 | 5 | 0 |
| c2598108ba61 | online/CAAScdAsmUseCases/samples/Screw.CATPart | 9 | 9 | 76 | 124 | 24 | 0 | 2990.733646 | 102 | 0 |
| c2d1ecc6dca4 | sample/CAACATMatInterfaces.edu/CNext/resources/graphic/CAASamplePart.CATPart | 6 | 6 | 20 | 12 | 24 | 0 | 160000.000000 | 2 | 0 |
| c39744ba28cd | online/CAAScdKniUseCases/samples/p2.CATPart | 6 | 6 | 19 | 12 | 20 | 0 | 46170.004541 | 2 | 0 |
| c485d068f876 | online/CAAScdKniUseCases/samples/p1.CATPart | 8 | 8 | 46 | 24 | 50 | 0 | 343773.546417 | 4 | 0 |
| dc7e292322cf | online/CAAScdKhwUseCases/samples/CAAKhwRuleBaseRead.CATPart | 52 | 52 | 604 | 700 | 518 | 0 | 967234.316692 | 559 | 0 |
| eaf6890653df | online/CAAScdPstUseCases/samples/CAAPstPad1_2.CATPart | 4 | 4 | 60 | 116 | 0 | 0 | 81085.560084 | 30 | 0 |
<!-- dyn-858:result-table:end -->

15 of the 17 parts read every face they declare. `7bd0eeed0006` declares none.
`43405f84effa` reads 12 of 18: its stream is stored in two pieces, and the
record at byte 24017 [derived: the walk of `scan_part`] runs from the first
piece into another stream, so the byte that must be 0 after its values is
0x61. The walk stops there, and the summary of the part says 18 declared
faces, 12 read, `partial`. Reading a stream that is stored in pieces is #1147.

**The reader that this one replaces put every point in the wrong place.** It
took the points to start 8 bytes after their count, and they start 16 bytes
after it. Each point was made of the last two coordinates of one point and the
first of the next. No triangle of the 14 parts that it exported has the
points of a triangle of the new mesh (`old_in_place`). These parts passed L2
because L2 asks for a mesh that is not empty and is manifold, not for the
right shape.

Two parts gain L2: `b00e31c89c8b` (Cube) and `2e1684b0e046`, which exported
nothing before. No part loses it.

`open_edges` counts the vertices as stored, where each face has its own copy.
With equal points joined (`open_edges_welded`) the count is 0 for every part
except `2e1684b0e046`, an open surface, and `43405f84effa`, which is not
complete.

## What this does not show

- L2 does not measure whether the shape is right. The closed meshes and the
  volumes are the evidence for that here, not the L2 status.
- `43405f84effa` had 418 triangles, all in the wrong place, and has 352 now.
- The exact STEP status was not measured.

## Reopen criterion

Reopen if a part with a `CATSurfacicRep` record reads fewer faces than it
declares and the stream is stored in one piece.
