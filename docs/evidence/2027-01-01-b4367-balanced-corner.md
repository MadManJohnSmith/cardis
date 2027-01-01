---
sources:
  - docs/evidence/data/b4367-tangent-balance-bisect.csv
  - docs/evidence/data/ab-dfbbf36-350bb7a-dyn126-regression-200.csv
  - docs/evidence/data/ab-dfbbf36-350bb7a-all-dev.csv
---

# b4367e2d05b1: a balanced corner hid the exact run

## Question

Why did Dev part `b4367e2d05b1`, `exact_ok` at `912a8c7c`, fail Rule 3 at `47a9c21f`?

## Method

The first-parent merges between the two commits were bisected with `exact_step_corpus_run.py` on this one part. The suspected call was then disabled on `47a9c21f`, and the emitter's runs were traced.

## Result

- The part is exact through `fa1155e4` and fails at `47a9c21f` (#1721). With the `_tangent_balance` call (`6238fab6`, #846) disabled there, it is exact again.
- The stored-surface run was refused with `corner-refit-residual-exceeded`, and the patches-first run wrote the part. With the balanced corner the stored-surface run passed, 0.069 mm from the mesh, so the patches-first run never ran.
- Now a stored-surface run that needed a balanced corner also runs patches first. The later run wins only if it passes with no balanced corner. Otherwise the earlier one stays. The part is `exact_ok` at 0.0005 mm.
- `dyn126-regression-200`, level exact, `350bb7ac` against `dfbbf360`: 200 same. All Dev parts, level L2: 1381 same.

## What this does NOT show

Exact STEP was not run on all Dev parts, so this is not the official exact-STEP figure. The L2 run does not execute the exact emitter. A first run that passes with a balanced corner is not run again.

## Reopen criterion (ADR-0008)

Reopen if another part with a balanced corner fails Rule 2 or Rule 3 and was not refused that way before #846.

## Sources

- `docs/evidence/data/b4367-tangent-balance-bisect.csv`
- `docs/evidence/data/ab-dfbbf36-350bb7a-dyn126-regression-200.csv`
- `docs/evidence/data/ab-dfbbf36-350bb7a-all-dev.csv`
