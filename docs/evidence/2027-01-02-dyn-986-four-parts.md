---
sources:
  - docs/evidence/data/dyn-986-four-parts-runs.csv
  - docs/evidence/data/dyn-986-four-parts.csv
---
# dyn-986: the four parts dyn-971 left without a verdict (2027-01-02)

Issue #871.

## Question

`08ab03c16e7c`, `13bb5c0c4961`, `1f9685813701` and `50c37f72816f` were still
emitting at 1800 s in dyn-971. What verdict do they get with the emitter cap
at 14400 s, and where does their time go?

## Method and reproduce

`scripts/triage/dyn986_measure.py run --work DIR` on `main` `b07a1e71`: the
official corpus runner with `--part-timeout-s 14400`, one part per core on a
4-core cloud machine, with the dyn-971 stack sampler. `13bb5c0c4961` then hit
the 60 s validator cap, so it was run again alone with
`--only 13bb5c0c4961 --validator-timeout-s 3600` (work directory
`DIR/validator`). `collect --work DIR` writes the runs CSV, and
`scripts/triage/build_dyn986_four_parts.py` writes the CSV and table below.
Times are wall-clock on that machine.

## Result

All four finish. Three are refused as `unfitted-faces` after 2 to 2.5 hours.
`13bb5c0c4961` passes Rules 1 to 3 (60 solids, 32730 faces, all decoded), with
its emitter at 2172 s and its validator at 70 s.

<!-- dyn-986:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | wall_s | emitter_cap_s | validator_cap_s | status | reason | emit_s | validate_s | n_solids | n_faces | volume_tol_rel | metric_emitter_cap_s | metric_validator_cap_s | dyn971_cap_s | time_goes_to | share_pct |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 08ab03c16e7c | 8895.8 | 14400 | 60 | emitter_refused | unfitted-faces | 8892 |  |  | 0 |  | 300 | 60 | 1800 | decoded-guided resplit (spline projection) | 96 |
| 13bb5c0c4961 | 2254.7 | 14400 | 3600 | exact_ok | none | 2172 | 70 | 60 | 32730 | 0.25 | 300 | 60 | 1800 | stored-solid volume tolerance (face boxes and distance) |  |
| 1f9685813701 | 7773.1 | 14400 | 60 | emitter_refused | unfitted-faces | 7772 |  |  | 0 |  | 300 | 60 | 1800 | decoded-guided resplit (spline projection) | 97 |
| 50c37f72816f | 7202.4 | 14400 | 60 | emitter_refused | unfitted-faces | 7200 |  |  | 0 |  | 300 | 60 | 1800 | decoded-guided resplit (spline projection) | 95 |
<!-- dyn-986:result-table:end -->

This is not a metric gain: under the caps of the exact-STEP metric (300 s
emitter, 60 s validator) `13bb5c0c4961` is still a failure. It corrects the
reading of dyn-971, where no part that passed 300 s was known to become
`exact_ok` with more time.

## What this does NOT show

- One run per part and cap.
- The `13bb5c0c4961` rerun raised both runs' caps only; no rule or tolerance
  moved. Its volume tolerance (0.25) is the ceiling of the tolerance law.
- Nothing about the official Dev figure.

## Reopen criterion (ADR-0008)

For `13bb5c0c4961`: a change that brings its emitter under 300 s and its
validator under 60 s, with the same facts. For the three refused parts: an
`unfitted-faces` fix that applies to them.

## Sources

- `docs/evidence/data/dyn-986-four-parts-runs.csv`
- `docs/evidence/data/dyn-986-four-parts.csv` (generated)
- `scripts/triage/dyn986_measure.py`
- `scripts/triage/build_dyn986_four_parts.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #871
