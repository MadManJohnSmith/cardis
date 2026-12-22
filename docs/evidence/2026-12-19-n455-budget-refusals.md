---
sources:
  - docs/evidence/data/n455-budget-refusals.csv
  - docs/evidence/data/n455-budget-profile-default.csv
  - docs/evidence/data/n455-budget-profile-shadow.csv
  - docs/evidence/data/n455-budget-profile-shadow-integration.csv
  - docs/evidence/data/n455-budget-cap-parts.csv
---

# N-455 · Budget refusals: fit budget (3), unprofiled over cap (4), residual over envelope (3), envelope boundary (1)

Issue #870. Re-measured on `origin/main` (b197f2cc) on 2026-12-21 with
`scripts/triage/exact_step_corpus_run.py` (300 s part cap) and the dyn-40
stage profiler `scripts/triage/profile_emitter_timeouts.py`, driven by
`scripts/triage/profile_budget_parts.py`. The inherited table was a stale
copy: three of its rows no longer match the parts. Negative result
(ADR-0008): no writer change is proposed, because the fit budget is not
what stops the three budget parts - with the cap disabled they still spend
the whole raised cap in `refine-face-groups`.

## Measurement

On the build VM, from a checkout of `origin/main` at b197f2cc:

- Status: `exact_step_corpus_run.py --split dev --manifest <part>.csv
  --corpus-root ~/dev/catpart-corpus --part-timeout-s 300
  --emitter exact_step_emitter:emit_exact_step --occ-python
  ~/.local/share/catpart-occ/bin/python`.
- Profile, default arm: `profile_budget_parts.py --jobs 4` over the 4 parts
  present in `n455-budget-profile-default.csv`: the 3 `over-fit-budget` parts
  (`ab1c7b09f52a`, `ae85fae7b1e6`, `ccbb7862d8b2`) and `d594d37ad093`.
- Profile, shadow arm: `profile_budget_parts.py --jobs 3
  --part-timeout-s 1800 --fit-budget 0 --validate` over the 3
  `over-fit-budget` parts only (the rows of
  `n455-budget-profile-shadow.csv`).
- Integration arm: the same shadow command on the integration branch
  (`t3/ccf0cd3b`) over all seven budget/cap parts
  (`docs/evidence/data/n455-budget-cap-parts.csv`), with a local
  `CATPART_FIT_BUDGET_TRIANGLES=0` environment override. That override is
  not merged: `profile_budget_parts.py --fit-budget 0` passes the argument
  directly, and the emitter keeps only its metric constant.

## Result

The 11 rows were re-run on `origin/main`: 8 keep the refusal the old table
recorded and 3 are wrong. `e42e380569bd` and `7d20d4f1708f` are `exact_ok`
now, and `8372dba76349` refuses `edge-spline-exceeded`, not
`corner-refit-residual-exceeded`. The only part still refused with a corner
residual is `d594d37ad093`.

With the fit budget disabled and the part cap raised, none of the 3
fit-budget parts is `exact_ok`: each times out inside `refine-face-groups`.
At the default budget the profile shows the refusal right after mesh
export, before shell closure or any fit, so the old note's "dominant stage"
column was never measured.

## Profile

Stage times in milliseconds, from the profiler (inclusive; the `fit:`
stages are measured inside `refine-face-groups`).

| part | default budget | shadow (budget off) |
| --- | --- | --- |
| `ab1c7b09f52a` | mesh-export 19034.5, then `fit-budget-exceeded` | refine-face-groups 1736283.6, shell-closure 44014.3, mesh-export 18844.7; timeout |
| `ae85fae7b1e6` | mesh-export 29242.6, then `fit-budget-exceeded` | refine-face-groups 1696505.4, shell-closure 73527.7, mesh-export 28608.6; timeout |
| `ccbb7862d8b2` | mesh-export 18926.7, then `fit-budget-exceeded` | refine-face-groups 1719423.7, shell-closure 60846.9, mesh-export 18954.4; timeout |
| `d594d37ad093` | refine-face-groups 3309.7 (fit:cylinder 1610.5, fit:cone 1459.0, fit:torus 225.5), shell-closure 125.9, step-render 143.9; `corner-refit-residual-exceeded` | not run (the residual does not depend on the cap) |

`d594d37ad093` refuses on vertex 178: residual 0.000999992 mm against the
0.000620426 mm limit (shift 0 mm against 0.002 mm); the figures are in
`docs/evidence/data/topology-refusals-parts.csv` (and
`docs/evidence/data/dyn-131-residue-parts.csv`). `086a4effaab7`,
`34aebc45ad63`, `41e4f9c9cd83` and `4d1b6c35efc8` are timeouts at the
300 s cap, as the old note said; their stage profile on `origin/main` was
not taken (the audit narrows the profile to the parts that still refuse
with a named cause).

## Shadow

None of the 3 fit-budget parts would be exact with unlimited budget at a
30-minute cap: all three spend about 28 minutes in `refine-face-groups` and
time out. On the integration branch the same shadow run over the 4 over-cap
parts leaves 3 timed out and `34aebc45ad63` refuses `unfitted-faces` after
1373 s of fit work; none is exact either. A speedup in the fit ladder is
the prerequisite for any cap change, not a larger cap.

## What this does not show

- Why the fits take that long: the profile names `refine-face-groups` as
  the stage, and its `fit:` rows (torus, cylinder, cone) split the time,
  but no single fit function is shown to be super-linear here.
- Whether the parts are close to exact: none finishes, so no face count or
  Rule result exists for them.
- The four timeouts were not re-profiled on `origin/main`; the integration
  arm is the only stage data for them.
- OCCT accepting the emitted solid is what the metric measures; other STEP
  readers were not tried.
