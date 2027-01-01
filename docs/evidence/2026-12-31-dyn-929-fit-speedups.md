---
sources:
  - docs/evidence/data/dyn-929-fit-speedups.csv
---
# dyn-929: what the fit speedups change now (2026-12-31)

Issue #1264. PR #1535 (`6ea653ea`) against `main` (`234781a8`).

## Question

#1264 asks for exact derivatives, with no exact part lost and the count of the
parts past 300 s that end now. The derivatives for cylinder, cone and torus are
in `main` already. #1535 adds early exits and a cache of failed fits on top. Does
it lose an exact part, and what does it gain?

## Method and reproduce

The exact writer with OCCT Rules 1-3 (`cadquery-ocp` 8.0.1.1.0), 300 s for each
part, on a cloud machine with 4 cores. Both sides ran at the same time, part by
part, so they had the same load. #1535 was merged into `234781a8` without
conflicts. The parts are the `exact_ok` parts of dyn-939 and the parts that
still timed out alone in its solo rerun, as far as their source URLs still give
the file with the hash of the manifest. All are Dev parts.

```sh
python scripts/triage/exact_step_corpus_run.py --manifest LIST.csv \
  --corpus-root DIR --split dev --emitter exact_step_emitter:emit_exact_step \
  --part-timeout-s 300 --resume --out-jsonl RUNS/base-X.jsonl
B=scripts/triage/build_dyn929_fit_speedups.py
python $B --build RUNS
python $B --check
```

## Result

<!-- dyn-929:exact:begin (written by the builder from the CSV; do not edit) -->
| side | exact parts of dyn-939 run | `exact_ok` | emitter seconds |
|---|---:|---:|---:|
| `main` | 988 | 988 | 4,297 [derived: sum of base_emit_ms] |
| with #1535 | 988 | 988 | 4,222 [derived: sum of head_emit_ms] |
<!-- dyn-929:exact:end -->

<!-- dyn-929:slow:begin (written by the builder from the CSV; do not edit) -->
| end of the 63 parts that timed out in dyn-939 | `main` | with #1535 |
|---|---:|---:|
| `exact_ok` | 16 [derived: count] | 16 [derived: count] |
| `no-closed-shell` | 1 [derived: count] | 1 [derived: count] |
| `rule2` | 1 [derived: count] | 1 [derived: count] |
| `rule3` | 6 [derived: count] | 6 [derived: count] |
| `timeout` | 14 [derived: count] | 14 [derived: count] |
| `unfitted-faces` | 15 [derived: count] | 15 [derived: count] |
| `worker` | 10 [derived: count] | 10 [derived: count] |
<!-- dyn-929:slow:end -->

Both sides end 49 [derived: 63 - 14] of the 63 old timeouts inside 300 s.

All 988 exact parts of dyn-939 that were run are still `exact_ok` on `main`.

No part ends differently on the two sides. The gain in time is small. It was
measured once, so a few percent may be noise.

Some parts that are `exact_ok` on both sides get another volume. Among the 988
exact parts of dyn-939 that were run, five change it by more than 1e-5 relative
[derived: count of rows with set = exact where
abs(head_volume_mm3 - base_volume_mm3) / base_volume_mm3 > 1e-5]:
`0f0ff88b4bab` and `eb8df968f4e0` (both 7.6e-3), `60c4f882106a` (4.9e-4),
`7c9244b6c088` (3.7e-4) and `7d20d4f1708f` (2.3e-5). Smaller differences are not
listed. In `0f0ff88b4bab` and `eb8df968f4e0` the volume error against the mesh
goes down. `7d20d4f1708f` has 68 faces in place of 63: other cylinder faces, all
of them decoded in place of fitted. The CSV has no mesh volume and no face types,
so it does not show these last two statements.

`9b1c847216a3`, the part that stopped the first try (PR #1299), is `exact_ok`
on both sides and ends in seconds.

## What this does not show

- The exact parts of dyn-939 that could not be fetched: their files changed
  upstream (`Apoloo13/ASE_III`). A machine with the whole corpus has to run them.
- Why the parts that now end in time do so: `main` changed much since dyn-939,
  and both sides have those changes.
- `main` moved during the run. The later commits were not measured.
