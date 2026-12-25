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
`9b1c847216a3` a cone is tangent to a cylinder, and one point of that edge did not
converge with the new origin. #1272 (points of an edge between two tangent faces)
corrects that, so this change goes after it.

The tree is `main` with #1271 (nine joined pull requests) and #1272, and this
change. Parts of dyn-930 that this machine has, the official per-part runner, OCP
8.0.1.1, 300 s per part. The time is the sample of dyn-927, on the same tree
without and with this change:

```sh
PYTHONPATH=src:scripts/triage python scripts/triage/exact_step_corpus_run.py \
  --split dev --corpus-root DIR --part-timeout-s 300 --out-jsonl exact.jsonl \
  --emitter exact_step_emitter:emit_exact_step
PYTHONPATH=src:scripts/triage python scripts/triage/build_dyn927_fit_proof.py --emit PART... > after.csv
python scripts/triage/build_dyn929_exact_derivatives.py --build exact.jsonl timeout.jsonl control.jsonl before.csv after.csv
python scripts/triage/build_dyn929_exact_derivatives.py --check
```

## Result

<!-- dyn-929:result-table:begin (written by the builder from the CSV; do not edit) -->
| | parts |
|---|---:|
| exact in dyn-930, on this machine | 854 |
| of them, exact now | 853 |
| past the limit in dyn-930, on this machine | 57 |
| of them, `edge-spline-exceeded` now | 1 |
| of them, `exact_ok` now | 10 |
| of them, `fit-budget-exceeded` now | 2 |
| of them, `no-closed-shell` now | 1 |
| of them, `rule3` now | 2 |
| of them, `timeout` now | 17 |
| of them, `unfitted-faces` now | 18 |
| of them, `unsupported-surface` now | 4 |
| of them, `worker` now | 2 |
| of the 10 that are exact now, exact without this change too | 7 |
| sample of dyn-927 | 60 |
| of them, the same end | 60 |
| processor seconds before | 718 [derived: sum of before_s] |
| processor seconds after | 575 [derived: sum of after_s] |
<!-- dyn-929:result-table:end -->

Three parts are exact only with this change: `8269ca4e5257`, `97a0a420923c` and
`ee8b7579e49f`. Without it they end in `timeout` on the same tree and the same machine.
The other parts that are exact now come from #1271.

## What this does NOT show

- Which change ends the parts of the timeout set that are not exact. That tree also
  has the pull requests of #1271 and #1272, and dyn-930 ran on another machine.
- That the three parts end in time everywhere. They take 197 to 252 s [derived: emit_ms of the run] here.
- That a part that ends is exact: many of them have a face with no surface.
- The Dev parts that are not on this machine.
