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
<!-- dyn-923:result-table:end -->

**The faces of this note are tori, and the STEP file has them as B-splines.** The table gives the
number of parts and faces. A reader of the STEP file sees `B_SPLINE_SURFACE_WITH_KNOTS`, with
weights, and not a torus.

## Why a B-spline is exact here

- The record has the limits of the face, around the axis and along the tube. The piece between
  them is always the outer side of the tube, where the surface does not cross itself.
- An arc is a rational curve with no error. The piece is one arc turned around an axis, so it is
  a rational B-spline of degree 4 by 4 with no error too. **Nothing is fitted.**
- `tests/test_stored_spindles.py` compares the B-spline with the law of the torus. They agree
  within 1e-9 of the radius, and the normals agree too.

The surface is used only when it passes every vertex of the face within the `tol_mm` of the writer,
as for all the stored surfaces of [dyn-900](2026-12-22-dyn-900-stored-surface-retry.md). The list
of entities of Rule 1 and `TORUS_MIN_RING_MARGIN` do not change (ADR-0006), and no tolerance moves.

## Method and reproduce

The list is the refused Dev parts that are on this machine and have such a record. `--measure` emits
each one twice in the same tree, without and with these tori. The tree has #1227, #1233, #1246 and
#1251 too, because most of these parts also have fillets or patches of those. Only the second try
of the writer reads these records, so a part that is exact without them cannot change.

```sh
python scripts/triage/build_dyn923_stored_spindles.py --measure CORPUS_ROOT SHA12 ...
python scripts/triage/build_dyn923_stored_spindles.py --ab AB_CSV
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
- `docs/evidence/2026-12-22-dyn-900-stored-surface-retry.md`
- Issues #1253, #1235, #846
