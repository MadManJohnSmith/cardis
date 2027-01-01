---
sources:
  - docs/evidence/data/dyn-946-residual-reuse.csv
---
# dyn-946: the reuse of the current residuals saves no measurable time (2026-12-31)

Issue #872 (N-461), the design of dyn-177 that was measured and dropped. It is a
negative result (ADR-0008).

## Question

The solver has the residuals at the current parameters, and
`_numeric_jacobian_generic` evaluates them again. Does passing them in save time,
and does the output stay the same?

## Method and reproduce

`base` is `main` at `47a9c21f`. `reuse` is the same tree with the residuals
passed in. One process measures one part, with the limit of 300 s, two times for
each arm, and the table keeps the median of the processor time. Three processes
ran at a time on a cloud machine with 4 cores.

The sample is the Dev parts of `speed-timing-50.csv` that the public
repositories still serve with the digest of the manifest. The commands are in
the docstring of `scripts/triage/n461_residual_reuse.py`.

```sh
python scripts/triage/n461_residual_reuse.py --build rows.csv
python scripts/triage/n461_residual_reuse.py --check
```

## Result

<!-- dyn-946:result-table:begin (written by the builder from the CSV; do not edit) -->
| Parts | CPU s base | CPU s reuse | Same result | Other result |
|---:|---:|---:|---:|---:|
| 13 | 73.2 [derived: sum of base_cpu_s] | 72.8 [derived: sum of reuse_cpu_s] | 13 | 0 [derived: 13 - 13] |
<!-- dyn-946:result-table:end -->

- **The time does not change** by more than repeated runs differ
- **The output is the same**, byte by byte
- **Do not add the change.** The cone and torus fits have exact derivatives now,
  so fewer fits take this path than when the design was written

## What this does NOT show

- The other parts of the sample: their files changed upstream
- The five parts of dyn-143: this run did not measure them. dyn-266 ran them with
  the same idea and each one passed the limit in both arms
- OCCT did not run, so this says nothing about whether a STEP file is exact
