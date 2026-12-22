---
sources:
  - docs/evidence/data/n442-search-cause-parts.csv
  - docs/evidence/data/n442-search-cause-regression.csv
  - docs/evidence/data/n442-d3-activation.csv
---
# N-442: search cause on the 15 `busqueda` parts (2026-12-21)

Issue #859. Plan ID `N-442`, cause C (search) of dyn-173. This note
replaces the 2026-12-19 note, whose CSV had every row `not-measured`.

## Question

Does the D3 (interpolation-singular) + D2b (spline-not-reached /
overshoot) lever convert any of the 15 `X/es/busqueda` parts to
`exact_ok` under the pre-registered OCCT exact-STEP metric (ADR-0006,
Rules 1-3), and does it cost any of the 200 regression parts?

## Method and reproduce

Base is `origin/main` (`b197f2cc`); the arm is the lever commit
`4450899c` on its own branch, which is based on `a0bdeb78`. This branch
carries only the measured negative (the revert), not the lever. The base
rows come from the shared `origin/main` Dev run on the build VM
(cohort.sh reports `pending` until that run reaches a part).

```sh
/home/alan/dev/catpart-wt/cohort.sh n442-final-15 docs/evidence/data/n442-search-cause-parts.csv
/home/alan/dev/catpart-wt/cohort.sh n442-final-reg200 docs/evidence/data/ab-samples/dyn126-regression-200.csv
.venv/bin/python scripts/triage/n442_d3_activation_census.py --source 4450899c \
    --parts docs/evidence/data/n442-search-cause-parts.csv \
    --out docs/evidence/data/n442-d3-activation.csv
```

Each cohort.sh arm writes `.runtime/<arm>/{parts.jsonl,compare.csv}`;
`compare.csv` is joined per part with the issue's part list for
`docs/evidence/data/n442-search-cause-parts.csv`. The D3 census counts
every `_interpolate_spline` call whose first (legacy chord-length)
collocation solve returns `None`, per edge and per part.

## Result

All 15 parts ran: 14 [derived: 15 - 1] resolved and 1 timed out
(`8269ca4e5257`). 0 gained, 0 lost, 0 changed. Every resolved part keeps its `origin/main`
status: 13 `emitter_refused` (`edge-spline-exceeded`) and 1
`validation_failed` rule 1 (`842b5557792c`). The 200 regression parts are
also unchanged: all 200 are `exact_ok` before and after, so 0 lost.

D3 acted on 4 retried solves, on 1 edge of 1 part (`842b5557792c`); none
of the parts where it acts reaches `exact_ok`. D2b changed no part status.

The lever is therefore reverted: it converts nothing and its fallbacks
were not fail-closed (see below).

## What the earlier commit claimed

`3dd3bc68` shipped the D3/D2b code "active by default" with a note that
says no corpus run was executed, and a CSV whose every row is
`not-measured`. Nothing in it was supported by data. The audit of that
commit also found the cubic caller could receive a degree-2 knot vector,
that the regularised least-squares fallback was returned without checking
it against the chain points, that the point dedupe could drop the end
vertex, and that the minimum-gap clamp could repeat knots. That commit is
reverted here rather than repaired, because the measurement above shows
the lever has no effect on its own cohort.

## What this does NOT show

- Only the 15-part cause list and the 200-part regression sample; not the
  full 86-part search cohort, and not the other causes.
- No timing claim: wall-clock on the shared VM is noisy.
- The `8269ca4e5257` timeout is the same in both arms and is not
  diagnosed here.
- D2b activations are not counted per edge; only its part-level effect
  (none) is measured.
- `scripts/triage/n442_d3_activation_census.py` stops at the first refused
  edge of a part, so it cannot see D3 acting on later edges (for example
  `c73c54b1b6a7` edge 28).
- The remaining failures are Newton-projection stalls, refinement
  non-convergence and overshoot; this lever does not address them.

## Reopen criterion (ADR-0008)

Reopen when a lever converts at least one of the 15 parts to `exact_ok`
with 0 losses on the regression sample; rerun both cohorts and the D3
census.

## Sources

- [`n442-search-cause-parts.csv`](data/n442-search-cause-parts.csv) -- per-part base/arm status.
- [`n442-search-cause-regression.csv`](data/n442-search-cause-regression.csv) -- per-part regression status.
- [`n442-d3-activation.csv`](data/n442-d3-activation.csv) -- per-part D3 activation counts.
- [`n442_d3_activation_census.py`](../../scripts/triage/n442_d3_activation_census.py) -- the D3 census.
- Previous lever commit `3dd3bc68` and its unmeasured note.
