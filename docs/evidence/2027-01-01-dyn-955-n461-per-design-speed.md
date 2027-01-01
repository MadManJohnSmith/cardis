---
sources:
  - docs/evidence/data/dyn-955-n461-per-design-speed.csv
  - docs/evidence/data/dyn-955-n461-per-design-speed-rows.csv
  - docs/evidence/data/dyn-955-n461-per-design-speed-validation.csv
---
# dyn-955: time before and after each speed change of #872 (2027-01-01)

Issue #872 (N-461). dyn-893 timed the projection changes together. This note
times each change that landed against its own parent commit.

## Question

How much processor time does each change save, and is the STEP text the same
byte by byte?

## Method and reproduce

One process measures one part with the source of one commit, with the limit of
300 s of wall-clock time, on one pinned core of a cloud machine with 4 cores. Each part of
`speed-timing-50` runs two times for each commit, and the table keeps the median
of the processor time. Only the Dev parts whose public file still has the digest
of the manifest run. Other jobs ran on the other cores, so a part that ends by
time can show less processor time than the limit. The parts of dyn-143 run one
time, and only for the last
three changes: dyn-893 timed them out before the first change of the list and
after the fifth. The commands are in the docstring of
`scripts/triage/build_dyn955_n461_per_design_speed.py`.

```sh
python scripts/triage/build_dyn955_n461_per_design_speed.py
python scripts/triage/build_dyn955_n461_per_design_speed.py --check
```

The commit `81772258` of #872 is not in the list. It is a correction that changes
answers, not a speed change. The residual reuse of dyn-177 did not land:
dyn-946 has its negative result.

## Result

<!-- dyn-955:result-table:begin (written by the builder from the CSV; do not edit) -->
| design | commit | sample | parts | timeouts_before | timeouts_after | cpu_s_before | cpu_s_after | same_result | other_result |
|---|---|---|---|---|---|---|---|---|---|
| scan each surface once | 15ebaee4 | speed-timing-50 | 13 | 0 | 0 | 46.2 | 46.1 | 13 | 0 |
| project each vertex once | f3e83b71 | speed-timing-50 | 13 | 0 | 0 | 46.1 | 46.2 | 13 | 0 |
| remember patch projections | 17c9832a | speed-timing-50 | 13 | 0 | 0 | 46.2 | 46.2 | 13 | 0 |
| write out the cubic patch sum | 97063280 | speed-timing-50 | 13 | 0 | 0 | 46.5 | 46.8 | 13 | 0 |
| split a spline segment early | e69c3f4d | speed-timing-50 | 13 | 0 | 0 | 46.1 | 46.1 | 13 | 0 |
| proof that no quadric fits | d281856e | speed-timing-50 | 13 | 0 | 0 | 90.3 | 68.7 | 13 | 0 |
| proof that no quadric fits | d281856e | dyn-143 | 4 | 4 | 4 | 1145.4 | 1135.0 | 4 | 0 |
| exact derivatives | 964e1e6c | speed-timing-50 | 13 | 0 | 0 | 68.7 | 36.9 | 7 | 6 |
| exact derivatives | 964e1e6c | dyn-143 | 4 | 4 | 4 | 1135.0 | 1179.8 | 4 | 0 |
| B-spline jets | 7f5dd99f | speed-timing-50 | 13 | 0 | 0 | 83.4 | 61.7 | 13 | 0 |
| B-spline jets | 7f5dd99f | dyn-143 | 4 | 4 | 4 | 1199.5 | 1190.0 | 4 | 0 |
<!-- dyn-955:result-table:end -->

- **Two changes save time on the common parts:** the proof that no quadric fits
  and the exact derivatives. The others leave the time of `speed-timing-50` as it
  was, within the difference between repeated runs
- **Only the exact derivatives change the STEP text**, in the parts that the
  column `other_result` counts. In each of them the OCCT verdict of Rules 1-3,
  the face count and the volume to the digits that differ only in rounding are
  the same before and after
  (`docs/evidence/data/dyn-955-n461-per-design-speed-validation.csv`)
- **The parts of dyn-143 that ran still pass the limit** in each of the last
  three changes, before and after
- So the clause "byte-identical on the sample" of the issue does not hold for the
  exact derivatives

## What this does NOT show

- The parts of the sample whose public files changed upstream, and one part of
  dyn-143
- The parts of dyn-143 for the first five changes: this run did not measure them
- A repeated time for the parts of dyn-143
- The speed changes that are not of #872, such as those of dyn-929 (#1264)

## Reopen criterion (ADR-0008)

A run on a machine that has the whole corpus, with another verdict or other
times for a change.

## Sources

- `docs/evidence/data/dyn-955-n461-per-design-speed.csv` (generated)
- `docs/evidence/data/dyn-955-n461-per-design-speed-rows.csv`
- `docs/evidence/data/dyn-955-n461-per-design-speed-validation.csv`
- `scripts/triage/build_dyn955_n461_per_design_speed.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #872
