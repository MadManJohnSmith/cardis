---
sources:
  - docs/evidence/data/dyn-921-stored-patches.csv
---
# dyn-921: the small faces of a thread take the stored patch, and three faults of their edges (2026-12-23)

Issue #1238, child of #846. It needs the readers of #1212 (surfaces of class `0x34`) and #1227
(stored fillets), which are in `main`, and it has the normal of #1231 at a side that is one point.

## Question

With those readers, every surface of a nut is in the file. The nuts were still refused. Why, and
which other refused parts stop for the same reasons?

## What stopped them

1. **A false cylinder in the small faces.** A face of two facets has four vertices, and the
   ladder finds a cylinder through any four points. In `614bd5f7e31e` (`M4_Nut`) and
   `2ec1f479a35e` (`M4_Locknut`) all those faces lie on a stored B-spline patch. The second try of
   #1202 now asks the stored patches first, for every face that is not flat. The first try does
   not change. The vertices alone are not enough: the four corners of a flat lid over a trough are
   on the trough too. So no edge of the face can turn more than 90° on the patch, the limit that
   cylinders already have.
2. **An edge that turns back.** Where two surfaces are almost tangent, the edge comes to the
   other wall, turns and goes back next to itself. A cubic through few vertices swings to the
   other branch, and the refinement never comes back. When the projected spline fails, the
   edge is tried once more with a denser chain. Each new point comes from the middle of a chord,
   and never leaves its segment.
3. **An edge that slides to the side.** Along a seam between two tangent faces, a projected
   point can move across the edge and still be on both faces. In `f5b90eec19df` (`M3_Nut`) a seam
   was 0.0123 mm away from its own vertex, and Rule 3 refused the part. Such an edge now takes the
   line of the patch, or keeps the vertices that are already on both faces. In an edge of two
   vertices, the middle of the chord counts as a vertex when it is on both faces.
4. **A border that is right and was not accepted.** The border of a stored patch is an exact edge
   of the part, and it was measured again on its own patch. Beside a side that is one point, that
   search stops early and gave up to 0.001 mm for points that are on the patch. The line is now
   measured only on the other face.

No tolerance changes. Step 1 runs in the second try, so after a refusal, or where the first try
has a fitted arc (#1191). Step 2 runs only after a refusal. **Steps 3 and 4 can change an edge of
a part that is exact today,** and only to a curve that holds the same bound on both faces and
passes closer to the vertices.

## Method

`scripts/triage/build_dyn921_stored_patches.py --emit` ran the emitter twice: "before" is `main` at
`99b6f9d6`, which already has the nine pull requests of #1271, and "after" is the same `main` with
this change. The parts are the ones that the official run of
[dyn-930](2026-12-23-dyn-930-dev-rerun.md) refused with `unfitted-faces` or `edge-spline-exceeded`
and that store a B-spline surface. The limit is 400 s per part. A part that is not on this machine
is not in the table.

## Result

<!-- dyn-921:result-table:begin (written by the script from the CSV; do not edit) -->
| before | after | parts |
|---|---|---:|
| `unfitted-faces` | `unfitted-faces` | 89 |
| `edge-spline-exceeded` | `emitted` | 40 |
| `edge-spline-exceeded` | `edge-spline-exceeded` | 4 |
| `unfitted-faces` | `emitted` | 4 |
| `unfitted-faces` | `edge-spline-exceeded` | 3 |
| `unfitted-faces` | `timeout` | 3 |
| `edge-spline-exceeded` | `timeout` | 1 |

Parts that write a STEP file only with the change: 44.

`05091b5d7fa8` `29a1c8deb1b5` `2aa2971373a4` `2d59ff1957b9` `2ec1f479a35e` `2eddd5c7f8cc`
`2fb5b092857f` `36dbade3649e` `3cd14556c4b9` `41cde56ae85a` `4a3255399d4e` `4a32f59c1e63`
`4abf3eeaf892` `4bb4646cb31a` `57d4b85846f5` `5f63b708f124` `612c5e7cc729` `688f51d2935d`
`6a693e273e42` `76bba22760d3` `7b8d01281074` `88cd5a9a33b8` `8b0243864de4` `93a61b77005f`
`93ee5c7633eb` `99a412ff91d4` `9a2f57fa7f66` `a20ea428e8f3` `b6a5ecc5f1a0` `ba0900267e20`
`bc21020dffe9` `bc235805f71f` `bfcf8a949ea9` `c0b2614649da` `d1dae6aa80a0` `d31ea2c17d63`
`d4a6712936b0` `d4eace9b7427` `d748c70cb995` `e0fb41e62ef4` `e3d0bbc7e51b` `eb536f05f702`
`ec57ac235e68` `ffdbc4f7a256`
<!-- dyn-921:result-table:end -->

## What this does not show

- OCCT did not run here, so a part that writes a STEP file is not an exact part yet. The official
  runner is the one that says so.
- `timeout` is this machine and its limit, not a fault of the part.
- The CSV has no exact part of today. The comparison on all Dev is the one of the pull request.
