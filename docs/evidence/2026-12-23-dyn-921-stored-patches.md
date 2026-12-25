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
   `2ec1f479a35e` (`M4_Locknut`) all those faces lie on a stored B-spline patch. When the
   second try of #1202 is refused, a third one asks the stored patches first, for every face that
   is not flat. The first two tries do not change: on all Dev, this rule in the second try lost
   two exact parts (`bfcf8a949ea9`, `df2ef82709e3`). The vertices alone are not enough: the four corners of a flat lid over a trough are
   on the trough too. So no edge of the face can turn more than 90° on the patch, the limit that
   cylinders already have. And when two stored patches pass the vertices and are apart by more
   than twice the tolerance in the middle of an edge or of a facet, this try refuses the part:
   the review found that the order of the file chose one, and that a later step can fill a face
   left without a surface. The search for the second patch uses the dense scan too. No Dev part
   is known with this case.
2. **An edge that turns back.** Where two surfaces are almost tangent, the edge comes to the
   other wall, turns and goes back next to itself. A cubic through few vertices swings to the
   other branch, and the refinement never comes back. When the projected spline fails, the
   edge is tried once more with a denser chain. Each new point comes from the middle of a chord,
   and never leaves its segment.
3. **An edge that slides to the side.** Along a seam between two tangent faces, a projected
   point can move across the edge and still be on both faces. In `f5b90eec19df` (`M3_Nut`) a seam
   was 0.0123 mm away from its own vertex, and Rule 3 refused the part. In the third try, such an
   edge takes the line of the patch, or keeps the vertices that are already on both faces. In the
   other tries it lost two exact parts (`7bfee99f85f2`, `f5f7741ebcaa`). In an edge of two
   vertices, the middle of the chord counts as a vertex when it is on both faces.
4. **A border that is right and was not accepted.** The border of a stored patch is an exact edge
   of the part, and it was measured again on its own patch. Beside a side that is one point, that
   search stops early and gave up to 0.001 mm for points that are on the patch. The line is now
   measured only on the other face.

No tolerance changes. Steps 1 and 3 run only in the third try, so never in a part that another try
writes, and never in one with a fitted arc (#1191). Step 2 runs after the first spline of an edge
fails, which can happen in a part that is exact today, because an edge has other ways after
that one. **Steps 2 and 4 can change an edge of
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
| `unfitted-faces` | `unfitted-faces` | 83 |
| `emitted` | `emitted` | 32 |
| `edge-spline-exceeded` | `emitted` | 18 |
| `edge-spline-exceeded` | `edge-spline-exceeded` | 5 |
| `edge-spline-exceeded` | `timeout` | 4 |
| `timeout` | `edge-spline-exceeded` | 1 |
| `unfitted-faces` | `timeout` | 1 |

Parts that write a STEP file only without it: 0.

Parts that write a STEP file only with the change: 18.

`05091b5d7fa8` `2ec1f479a35e` `2eddd5c7f8cc` `3cd14556c4b9` `41cde56ae85a` `4bb4646cb31a`
`5f63b708f124` `76bba22760d3` `8b0243864de4` `93ee5c7633eb` `9a2f57fa7f66` `ba0900267e20`
`d4a6712936b0` `d748c70cb995` `e0fb41e62ef4` `e3d0bbc7e51b` `eb536f05f702` `f5b90eec19df`
<!-- dyn-921:result-table:end -->

The parts that write a file on both sides owe it to #1271 or to the readers before it, not to this
change. `40d765c7896d` (`M2.5_Nut`), one of the nuts of the issue, is still refused, with
`edge-spline-exceeded`.

## What this does not show

- `614bd5f7e31e` (`M4_Nut`) has no row in the CSV: dyn-930 has it as `validation_failed`, and the
  table takes the refused parts. That its small faces lie on a stored patch, the 0.0123 mm of
  `f5b90eec19df` and the 0.001 mm of the border are readings made while the cause was looked for,
  and they are not in the CSV.

- The denser chain costs time. Some parts that were refused quickly now reach the limit here,
  `88cd5a9a33b8` among them. The official limit is 300 s.
- OCCT did not run here, so a part that writes a STEP file is not an exact part yet. The official
  runner is the one that says so.
- `timeout` is this machine with other runs beside, and its limit.
- The CSV has no exact part of today. The comparison on all Dev is the one of the pull request.
