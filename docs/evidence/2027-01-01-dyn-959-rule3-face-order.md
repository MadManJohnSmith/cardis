---
sources:
  - docs/evidence/data/dyn-959-rule3-face-order.csv
  - docs/evidence/data/dyn-959-identity.csv
  - docs/evidence/data/dyn-959-worker-sweep.csv
  - docs/evidence/data/dyn-959-runner.csv
---
# dyn-959: Rule 3 tries the cheap face first (2027-01-01)

Issue #798.

## Question

Some Dev parts fail exact STEP only because the OCCT worker passes its 60 s
limit (`validation_failed`, cause `worker`, in `dyn939-dev-parts.csv`). Does
trying cheap faces first in the Rule 3 distance search cut that time without
changing any kernel fact?

The emitter timeouts (`timeout: emitter exceeded 300s`) never reach the
validator, so this note does not cover them.

## Method and reproduce

The search already stops when a face is within the running maximum. A plane
2e-7 mm away had a lower bound above that of a B-spline whose box holds the
vertex, so the B-spline ran first. Bounds up to the running maximum now tie and
cost orders them. Pruning still uses the bound itself, so a result above the
maximum is the exact minimum. No rule or tolerance changed.

Three measurements, OCCT `cadquery-ocp` 8.0.1.1.0, one thread per process,
base `29eb7ff7`:

- identity: emit once, validate with the base and new validator, compare all
  kernel facts (parts with base validate time under 30 s, fastest emit first,
  stopped when the count was reached by hand);
- sweep: wall time of the worker function on the 60 s timeout parts;
- runner: `exact_step_corpus_run.py` with its default 60 s worker limit.

`scripts/triage/build_dyn959_rule3_face_order.py` writes
`docs/evidence/data/dyn-959-rule3-face-order.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn959_rule3_face_order.py
python scripts/triage/build_dyn959_rule3_face_order.py --check
```

## Result

<!-- dyn-959:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
| identity parts | 904 |
| identity parts with the same kernel facts | 904 |
| identity validate seconds, base | 394.3 |
| identity validate seconds, new | 254.7 |
| 60 s timeout parts measured | 20 |
| of those, timed on base and new | 17 |
| of those, same kernel facts | 17 |
| seconds, base (parts timed on both) | 1224.5 |
| seconds, new (parts timed on both) | 422.4 |
| runner parts | 7 |
| runner exact_ok, base | 5 |
| runner exact_ok, new | 6 |
<!-- dyn-959:result-table:end -->

Every part timed on both sides gave the same facts, so the verdicts do not
change; only whether the worker finishes in time. In the runner, `ac9483aa1f30`
goes from a worker timeout to `exact_ok`, and `ea0022868986` goes from a worker
timeout to a Rule 3 refusal, which is its real verdict.

## What this does NOT show

- Not a full Dev exact run, so no new exact-STEP count.
- Times are from a shared 4-core cloud machine, not the machine behind
  `dyn939`; several parts that took over 60 s there took less here on base too.
- `88fe100d5480`, `4ff7b61bf8c6` and `aaea685477ca` still pass 60 s with the
  change; base was not finished on them, so they have no identity check.
- The other timeout parts of `dyn939` were not timed (no local file or not run).
- The `sweep` and identity scripts were one-off; the CSVs are their output and
  the builder only summarizes them.

## Reopen criterion (ADR-0008)

A part whose kernel facts differ between base and new order. Compare them with
the identity method above.

## Sources

- `docs/evidence/data/dyn-959-identity.csv`
- `docs/evidence/data/dyn-959-worker-sweep.csv`
- `docs/evidence/data/dyn-959-runner.csv`
- `docs/evidence/data/dyn-959-rule3-face-order.csv` (generated)
- `scripts/triage/build_dyn959_rule3_face_order.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
