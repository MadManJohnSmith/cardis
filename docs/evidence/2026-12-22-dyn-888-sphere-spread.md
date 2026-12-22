---
sources:
  - docs/evidence/data/dyn-888-exact.csv
  - docs/evidence/data/dyn-888-store-seeds.csv
---
# dyn-888: the sphere fit refused spheres that are far from the origin (2026-12-22)

Issue #822 (N-252).

## Question

Issue #822 asks for a reader of the `0xcb` sphere records of the E5 store. How
many Dev parts does it gain, in L2 and in exact STEP, and why does the fit of
the exact STEP writer miss those spheres today?

## Method and reproduce

`surface_fit._sphere_spread` asks if the points of a face spread over a sphere
or only along a circle. It had two errors:

- `fit_sphere_group` gave it the points in the frame of the part and the centre
  relative to the centroid of the face. When the part is far from the origin
  along one axis, all the directions look equal, and the sphere is refused.
- The covariance of the directions kept its lower half at zero, but
  `_jacobi_eigen` needs a symmetric matrix. The result changed with the
  direction of the face.

Now the points and the centre are in the same frame, and the matrix is
symmetric. No threshold changes.

`scripts/triage/n252_sphere_probe_emitters.py` has two probes for the corpus
runner. `emit_log_spread` logs the answer of the gate before and after, for each
sphere fit. `emit_store_seeds` offers the analytic records of the store to the
faces that no fit accepts. The runs use OCP 8.0.1.1 and 200 s per part:

```sh
N252_LOG=spread.jsonl PYTHONPATH=src:scripts/triage \
  python scripts/triage/exact_step_corpus_run.py --split dev --corpus-root DIR \
  --part-timeout-s 200 --out-jsonl after.jsonl \
  --emitter n252_sphere_probe_emitters:emit_log_spread
python scripts/triage/build_dyn888_sphere_spread.py --check
```

The run read 1,287 of the 1,381 Dev parts. It leaves out the 32 that ended in a
timeout before, and 62 that were not available on the machine of this run: their
public source does not match the manifest any more. The spread gate is the only
code that changes, so a part where it gives the same answers writes the same
file. The CSV has the parts where an answer changes, and the runner measured
those again on `main` at `e27f415f`.

## Result

<!-- dyn-888:result-table:begin (written by the builder from the CSVs; do not edit) -->
| | |
|---|---|
| parts where the spread gate of a sphere fit changes | 14 |
| of those, exact STEP before | 1 |
| of those, exact STEP after | 8 |
| exact before and not after | 0 |
| `unfitted-faces` parts with E5 records | 145 |
| of those, exact STEP with the fixed fit | 7 |
| of those, exact STEP with the fixed fit and the store records | 14 |
| face groups without a surface, on a store sphere | 64 |
| face groups without a surface, on a store torus | 127 |
| face groups without a surface, on a store cone | 22 |
| face groups without a surface, on a store cylinder | 0 |
| face groups without a surface, on a store plane | 2 |
| face groups without a surface, with no store record | 790 |
<!-- dyn-888:result-table:end -->

### The fit

Seven parts are exact now, and no part is lost. In each one, a sphere
face with all its points within 1e-4 mm of the fitted sphere was refused.

**The new spheres are in the model.** Each of the seven files stores one `0xcb`
record. The fitted centre and radius are within 2.3e-3 mm of it in the smallest
cap, and within 2.3e-4 mm in the other parts. This was measured by hand and is
not in the CSVs.

In five parts the gate now refuses a face that it accepted before. In four of
them (`b1aa1e3349d2`, `4f9f3bc5e418`, `396a9d79370f` and `bfcf8a949ea9`) the face
is a chamfer: its points are on two circles, and a sphere goes through any two
circles with one axis. Only the half-empty matrix said that they spread enough.
None of the five changes between exact and refused. `b1aa1e3349d2` stays exact,
and its STEP file gets better: two wrong spheres become the cones of 45 degrees
that they are. The review of #1208 found this.

### The records of the store

The records add seven parts after the correction of the fit:

- **Spheres, six parts:** copies of one connector, `bc257632c53b`,
  `aa6621da4881`, `b77af663b2d5`, `ef433b07c612`, `7d8d9cfe44d5` and
  `618357053e10`. There the sphere fits on the whole face, but
  `refine_face_groups` tries only a plane and a cylinder before it splits the
  face, and the split leaves pieces of 6 or 7 points.
- **Cones, one part:** `bd79fa8e39e8`. The probe reads the angle of a `0xca`
  record as the one between the wall and the plane across the axis. With the
  other reading, the one of `e5_planar._cone_basis`, no cone record explained a
  face.
- **Tori, no part:** they explain twice as many faces as the spheres, but of the
  11 parts where a torus explains every such face, 5 stop next at
  `edge-spline-exceeded` and 6 for other reasons.

This work adds no reader of these records to the writer. #860 changes the step
that splits the face, and #1202 tries a refused part again with the surfaces of
the file.

### L2

A reader of `0xcb` gains no part in L2 today. The mesh of the parts that have
these records comes from other routes. Only `03212512bd13` fails L2 and has
them, and it also needs a law for six `0xf1` fillets of kind 1, which nobody
has. This was measured by hand and is not in the CSVs.

## What this does NOT show

- That no chamfer can pass as a sphere. When its arc is wide enough, two circles
  still spread along three directions, and the cone fit does not always take the
  face first. The review of #1208 built such a face. None of the spheres that are
  new in these 14 parts is one.
- The published rates do not move here. They move with the next full run
  (ADR-0001).
- The result for the 32 parts that ended in a timeout and for the 62 that this
  machine lacks.
- That #860 or #1202 recovers the seven parts of the store records. Each one is
  measured in its own work.

## Reopen criterion (ADR-0008)

A part with a `0xcb` record that stays without a surface on that face after
#860 and #1202, and that becomes exact when `emit_store_seeds` uses the record.

## Sources

- `docs/evidence/data/dyn-888-exact.csv` (generated)
- `docs/evidence/data/dyn-888-store-seeds.csv` (generated)
- `scripts/triage/build_dyn888_sphere_spread.py`
- `scripts/triage/n252_sphere_probe_emitters.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #822
