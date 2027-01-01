---
sources:
  - docs/evidence/data/dyn-971-timeout-runs.csv
  - docs/evidence/data/dyn-971-timeout-reasons.csv
---
# dyn-971: why the slow Dev parts pass the 300 s emitter cap (2027-01-01)

Issue #871.

## Question

Which Dev parts still pass the 300 s exact-STEP emitter cap, where does their
time go, and what verdict do they get when the cap is raised to 1800 s? The
cap is the only thing in their way if a part then comes out `exact_ok`.

## Method and reproduce

`scripts/triage/dyn971_measure.py` (steps `sweep`, `long`, `collect`) on the
dyn-939 rows that were not `exact_ok` and whose file was present (331 parts),
on `main` `e814a16d`, three parts at a time on three cores of a shared 4-core
cloud machine. Times are wall-clock under that load, not comparable with other
machines.

- `sweep`: the emitter alone, 300 s cap, no OCCT.
- `long`: the official corpus runner, 1800 s cap, for the parts over 300 s. A
  thread samples the emitting thread's stack every 0.5 s. The share in the
  table is the percentage of samples with the named function on the stack.
- The sweep of the recorded run used a scratch copy of the same loop; the
  committed script is that loop cleaned up and was not run again end to end.

`scripts/triage/build_dyn971_timeout_reasons.py` writes
`docs/evidence/data/dyn-971-timeout-reasons.csv` and the table under Result
from `docs/evidence/data/dyn-971-timeout-runs.csv`.

## Result

13 of the 331 parts pass 300 s. All 13 are among the dyn-939 `timeout` rows.
None is `exact_ok` with the cap raised: 9 finish (8 refused as
`unfitted-faces`, 1 fails Rule 3 by 0.229 mm) and 4 are still running at
1800 s. So for the 9 the cap is not what keeps them from exact; for the 4 no
verdict exists.

<!-- dyn-971:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | time_goes_to | share_pct | default_cap_s | raised_cap_s | finishes_within_1800s | wall_s | verdict |
|---|---|---|---|---|---|---|---|
| 08ab03c16e7c | decoded-guided resplit (spline projection) | 88 | 300 | 1800 | no | 1801.3 | none: still running at 1800 s |
| 13bb5c0c4961 | stored-solid face distance |  | 300 | 1800 | no | 1809.8 | none: still running at 1800 s |
| 1f9685813701 | decoded-guided resplit (spline projection) | 92 | 300 | 1800 | no | 1800.8 | none: still running at 1800 s |
| 34aebc45ad63 | spline projection, several stages | 44 | 300 | 1800 | yes | 617.5 | unfitted-faces |
| 4d1b6c35efc8 | spline projection, several stages | 41 | 300 | 1800 | yes | 946.9 | unfitted-faces |
| 50c37f72816f | decoded-guided resplit (spline projection) | 86 | 300 | 1800 | no | 1801.1 | none: still running at 1800 s |
| 5689954c867a | spline projection, several stages | 59 | 300 | 1800 | yes | 431.4 | unfitted-faces |
| 6dc601c83817 | spline projection, several stages | 52 | 300 | 1800 | yes | 411.5 | unfitted-faces |
| 839fb40ca8ec | decoded-guided resplit (spline projection) | 79 | 300 | 1800 | yes | 1098.7 | unfitted-faces |
| ca090500a25b | decoded-guided resplit (spline projection) | 68 | 300 | 1800 | yes | 616.3 | unfitted-faces |
| e30385fe62d9 | decoded-guided resplit (spline projection) | 79 | 300 | 1800 | yes | 1005.1 | unfitted-faces |
| e48e2ee05ca5 | spline projection, several stages | 53 | 300 | 1800 | yes | 639.6 | unfitted-faces |
| e8d9a35806f5 | spline projection, several stages | 38 | 300 | 1800 | yes | 374.2 | rule3: max_vertex_dist_mm=0.22913764746016296 rel_volume_err=0.07500168595709099 |
<!-- dyn-971:result-table:end -->

No code changed. In the parts where one stage holds most samples, that stage is
the projection of decoded points onto B-spline patches in the resplit of
unfitted faces, or (`13bb5c0c4961`) the face distance of the stored-solid path.
Making either a few times faster would still leave the 4 unfinished parts
without a verdict.

## What this does NOT show

- Parts whose file was missing here were not run.
- The 252 rows that dyn-939 refused or failed all stayed under 300 s here. The
  18:14Z board census reports 17 emitter timeouts in a similar group; its part
  list is not committed, so the difference is not explained.
- The 4 unfinished parts may or may not finish, or be exact, with more time.
- The stage shares are samples of one run each.

## Reopen criterion (ADR-0008)

Reopen when a change makes the resplit projection or the stored-solid face
distance at least 5 times faster, or when an `unfitted-faces` fix could apply
to one of the 8 refused parts.

## Sources

- `docs/evidence/data/dyn-971-timeout-runs.csv`
- `docs/evidence/data/dyn-971-timeout-reasons.csv` (generated)
- `scripts/triage/dyn971_measure.py`
- `scripts/triage/build_dyn971_timeout_reasons.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #871
