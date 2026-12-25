---
sources:
  - docs/evidence/data/dyn-929-exact-derivatives.csv
---
# dyn-929: exact derivatives in the cylinder, cone and torus fits (2026-12-23)

Issue #1264, part of #872 and #871. It follows dyn-927, the proof that no such
surface fits a face.

## Question

The fits took their derivatives by central differences: two walks over all the
points for each parameter, 15 walks with the residual for each step of a torus.
Do exact derivatives, in one walk, keep every exact part, and how much time do
they save?

## Method and reproduce

Two changes, and no tolerance, rule or limit moves:

- `_cylinder_columns`, `_cone_columns` and `_torus_columns` give the derivatives
  of the residuals in closed form. `tests/test_fit_derivatives.py` compares them
  with differences.
- The proof of dyn-927 has a sharper bound. It used the length of all the
  gradients of the monomials together; now it uses the gradient of the form
  itself, with a second term from the second derivatives. It is still an
  inequality, so it says "impossible" or nothing. The tests put each vertex of
  1,200 random patches 0.999 of the tolerance off its surface, and it never
  excludes one.

The derivatives change the last digits of a surface. The axis of a cylinder can
come out with the other sign, and the origin of a cone can move along its axis.
Both are the same surface, but the writer starts its edges from them. In
`9b1c847216a3` a cone almost touches a cylinder, with a gap of about 0.0001 mm
[derived: the residual where the search stops], and the search of one edge point went
far away with the new digits. With the rules of #1291 (nut threads and tangent
fillets) it is exact, so this change goes after it.

The tree is `main` at `515494d1`, after #1291, and this change. The exact parts of
dyn-938 that this machine has, the official per-part runner, OCP 8.0.1.1, 300 s per
part. The slow parts and the time run on the same `main` too, without the change:

```sh
PYTHONPATH=src:scripts/triage python scripts/triage/exact_step_corpus_run.py \
  --split dev --corpus-root DIR --part-timeout-s 300 --out-jsonl exact.jsonl \
  --emitter exact_step_emitter:emit_exact_step
PYTHONPATH=src:scripts/triage python scripts/triage/build_dyn927_fit_proof.py --emit PART... > after.csv
python scripts/triage/build_dyn929_exact_derivatives.py --build \
  exact.jsonl slow-before.jsonl slow-after.jsonl before.csv after.csv
python scripts/triage/build_dyn929_exact_derivatives.py --check
```

## Result

<!-- dyn-929:result-table:begin (written by the builder from the CSV; do not edit) -->
| | parts |
|---|---:|
| exact in dyn-938, on this machine | 924 |
| of them, exact with this change | 923 |
| slow parts | 3 |
| of them, exact without this change | 0 |
| of them, exact with this change | 0 |
| sample of dyn-927 | 60 |
| of them, the same end | 60 |
| processor seconds before | 1204 [derived: sum of before_s] |
| processor seconds after | 1044 [derived: sum of after_s] |
<!-- dyn-929:result-table:end -->

**No exact part is lost, and the gain is time.** The writer gives a STEP file for all
the exact parts. `eb536f05f702` is the one that is not `exact_ok` here: the validator
passed its own time limit, by 2.7 s [derived: validate_ms here], on this machine. In
the official run it ended 0.4 s [derived: validate_ms of dyn-938] before the limit.

The slow parts are `8269ca4e5257`, `97a0a420923c` and `ee8b7579e49f`. Before #1291
this change brought them under the limit. The third try of #1291 takes more time, and
now they pass it with this change and without it.

One part of the sample, `ee8b7579e49f`, reaches the limit in both columns. So the
real gain in time is a little larger than the table says.

## What this does NOT show

- The parts that pass the limit in dyn-938, apart from those three.
- The Dev parts that are not on this machine.
