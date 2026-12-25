---
sources:
  - docs/evidence/data/dyn-893-n461-bspline-projection-speed.csv
  - docs/evidence/data/dyn-893-n461-timing-rows.csv
---
# dyn-893: time of the exact emitter before and after the B-spline projection changes (2026-12-22)

Issue #872 (N-461), the timing table of the designs of dyn-143, dyn-148 and dyn-177.

## Question

How much time do the changes in the projection on B-spline patches save, and
does the output stay the same?

## Method and reproduce

`before` is `main` at `eaa7a1a2` and `after` is `main` at `a6683713`. One process
measures one part, with the limit of 300 s. The time is CPU time of the process.
There are three samples, and a part of two samples counts only in the first one:

- `dyn-143`: the five slow parts of that note
- `timeouts`: the Dev parts that ended by time in dyn-882
- `speed-timing-50`: the 50 parts of the speed sample, two runs each, median

```sh
python scripts/triage/n461_bspline_projection_speed.py --build docs/evidence/data/dyn-893-n461-timing-rows.csv
python scripts/triage/n461_bspline_projection_speed.py --check
```

## Result

<!-- dyn-893:result-table:begin (written by the builder from the CSV; do not edit) -->
| Sample | Parts | Timeouts before | Timeouts after | CPU s before | CPU s after | Same result | Other result |
|---|---:|---:|---:|---:|---:|---:|---:|
| `dyn-143` | 5 | 5 | 5 | 1492 [derived: sum of base_cpu_s] | 1493 [derived: sum of head_cpu_s] | 5 | 0 [derived: 5 - 5] |
| `timeouts` | 30 | 24 | 14 | 8400 [derived: sum of base_cpu_s] | 5789 [derived: sum of head_cpu_s] | 17 | 13 [derived: 30 - 17] |
| `speed-timing-50` | 49 | 0 | 0 | 851 [derived: sum of base_cpu_s] | 852 [derived: sum of head_cpu_s] | 49 | 0 [derived: 49 - 49] |
<!-- dyn-893:result-table:end -->

- **The common part does not get faster.** The time of `speed-timing-50` is the
  same, and so is each output, byte by byte
- **The five parts of dyn-143 still pass the limit**, so this sample cannot say
  if they got faster
- **The gain is in the parts that ended by time:** ten of them end inside the limit now.
  Six of the ten write a STEP file and four end in a refusal

## Limits

- The check was written to accept a change only in a part that ended by time.
  Three refused parts write a STEP file at `after`, and they failed it:
  `1a81ce1bc194`, `b03ad04a6ec3` (`edge-spline-exceeded`) and `42f48ec172b3`
  (`corner-refit-shift-exceeded`). They are now named in the script, and any
  other change still fails. The commits between the two trees also hold new
  rules for edges and corners, so the table is the time of all of them together
  and not of one design
- A part that ends by time stops near 298 s of CPU, so the two sums of `timeouts` are lower bounds
- A STEP file that is written is not yet an exact part: OCCT did not run here
- The table does not hold the later changes of #872 (dyn-927)
