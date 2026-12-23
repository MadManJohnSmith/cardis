---
sources:
  - docs/evidence/data/dyn-923-stored-spindles.csv
---
# dyn-923: the stored tori whose tube crosses their own axis (2026-12-23)

Issue #1253, child of #846.

## Question

Some files store a round edge as a torus whose minor radius is as large as the major one, or
larger, so the tube crosses the axis. The writer refuses such a torus, because
`TOROIDAL_SURFACE` is only for a tube that stays off the axis. Can the writer use the piece that
the face lies on, and do more parts get an exact STEP with it?

## Result

<!-- dyn-923:result-table:begin (written by the builder from the CSV; do not edit) -->
| without them | with them | parts |
|---|---|---:|
| unfitted-faces | emitted | 11 |
| unfitted-faces | unfitted-faces | 11 |
| emitted | emitted | 2 |
| timeout | timeout | 2 |
| edge-spline-exceeded | edge-spline-exceeded | 1 |
| edge-spline-exceeded | emitted | 1 |
| timeout | unfitted-faces | 1 |
| unfitted-faces | timeout | 1 |
| **all** | | 30 |

| part that reaches the end now | faces that are such a torus | worst mm | official |
|---|---:|---:|---|
| `234b04f89276` | 12 | 1.6e-06 | validation_failed |
| `2d92b6996a45` | 12 | 5.7e-07 | exact_ok |
| `3e802cad6b8d` | 16 | 1.4e-05 | exact_ok |
| `554ef6339fcf` | 26 | 5.9e-05 | not run |
| `65eb023d5fbe` | 2 | 1.3e-06 | exact_ok |
| `6e1546981265` | 4 | 2.3e-07 | exact_ok |
| `738295758598` | 20 | 2.6e-07 | not run |
| `7bfee99f85f2` | 14 | 2.3e-04 | validation_failed |
| `89fad3db7102` | 2 | 3.2e-14 | exact_ok |
| `d6848e7bf18e` | 48 | 3.7e-05 | not run |
| `f5f7741ebcaa` | 14 | 2.3e-04 | validation_failed |
| `f9dd9ba1cabe` | 8 | 1.8e-06 | exact_ok |
| **12 parts** | 178 | | |
<!-- dyn-923:result-table:end -->

**The faces of this note are tori, and the STEP file has them as B-splines.** The table gives the
number of parts and faces. A reader of the STEP file sees `B_SPLINE_SURFACE_WITH_KNOTS`, with
weights, and not a torus.

**Three parts reach the end and fail the validator, and the torus is not the cause:**

- `7bfee99f85f2` and `f5f7741ebcaa`: an edge between a flat face and a tangent fillet leaves the
  face. Issue #1274 has the cause and the fix.
- `234b04f89276`: the mesh has a triangle with three corners on one line, and the writer gives it
  a face of its own. That face has no area, so OCCT refuses the solid.

## Why a B-spline is exact here

- The record has the limits of the face, around the axis and along the tube. The piece between
  them is always the outer side of the tube, where the surface does not cross itself.
- An arc is a rational curve with no error. The piece is one arc turned around an axis, so it is
  a rational B-spline of degree 4 by 4 with no error too. **Nothing is fitted.**
- **At a whole turn a weight of the patch is zero.** So a face that goes all the way around gets
  no patch, and a tube with a whole turn is refused.
- `tests/test_stored_spindles.py` compares the B-spline with the law of the torus. They agree
  within 1e-9 of the radius, and the normals agree too.

The surface is used only when it passes every vertex of the face within the `tol_mm` of the writer,
as for all the stored surfaces of [dyn-900](2026-12-22-dyn-900-stored-surface-retry.md). The list
of entities of Rule 1 and `TORUS_MIN_RING_MARGIN` do not change (ADR-0006), and no tolerance moves.

## Method and reproduce

The list is the refused Dev parts that are on this machine and have such a record. `--measure`
emits each one twice in the same tree, without and with these tori. The tree is the one of #1271,
because most of these parts also have fillets, extrusions or patches of other issues. Only the
second try of the writer reads these records. A part that the first try writes can still get there,
since #1226 (walls of thin raised shapes), so the exact parts are counted. Of the 854 exact parts
of dyn-930 on this machine, only `0c2902c77f4a`, `abc92ce8f30b`, `d523721f99b2` and `e4e7ee25ad6d`
have such a record, and their STEP files are the same byte for byte with and without these tori.

```sh
python scripts/triage/build_dyn923_stored_spindles.py --measure CORPUS_ROOT SHA12 ...
python scripts/triage/build_dyn923_stored_spindles.py --ab AB_PARTS_CSV
python scripts/triage/build_dyn923_stored_spindles.py --check
```

## What this does NOT show

- The official rate. "Reaches the end" is not a verdict: the column `official` has it.
- The Dev parts that this machine does not have.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

A face of such a record that lies on the inner side of the tube, past the point where it meets the
axis.

## Sources

- `docs/evidence/data/dyn-923-stored-spindles.csv`, written by
  `scripts/triage/build_dyn923_stored_spindles.py --measure`
- `docs/evidence/data/ab-parts-f41bf71-dyn923-nine.csv`: the official runner with OCCT, by
  `claude`, on nine of the parts at `f41bf714`
- `docs/evidence/2026-12-22-dyn-900-stored-surface-retry.md`
- Issues #1253, #1274, #1235, #846
