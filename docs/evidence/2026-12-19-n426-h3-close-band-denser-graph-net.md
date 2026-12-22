---
sources:
  - docs/evidence/data/n426-h3-close-band.csv
  - docs/evidence/data/n426-decoded-parts.csv
  - docs/evidence/data/n426-decoded-groups.csv
  - docs/evidence/data/n426-h3-emit-timing.csv
  - docs/evidence/data/n426-h3-exact-on.csv
  - docs/evidence/data/n426-regression-200.csv
  - docs/evidence/data/dyn-134-far-groups.csv
---
# N-426 · H3 close band: denser graph net and decoded surfaces (#852)

Investigation of the 35 `h3-freeform-net-close` groups of
`docs/evidence/data/dyn-134-far-groups.csv` (13 parts), following the two
bounded attempts of the dyn-134 diagnosis §8.4 and the pre-registered OCCT
metric (ADR-0006).

The earlier version of this note reported a fit-level count with no committed
script. The script is now
`scripts/triage/n426_h3_close_band.py`; the two groups that timed out before
(part `f4a5df2adceb`) were re-run with a 3600 s cap and are measured here. The
decoded-surface question was not answered before and is the primary result.

## Question

Can the close band be closed by (a) a denser graph-net ladder, or (b) the
decoded B-spline surfaces some of the groups already carry, and does either
move the OCCT `exact_ok` metric without a regression?

## Method and reproduce

Attempt 1 walks every integer control count 4..`floor(sqrt(n_points))` within
the 20-pole cap; attempt 2 is the same fit against the
`BSPLINE_SURFACE_TARGET_RATIO` target. The dense ladder was measured on the
swarm branch at commit `541889ab`, behind a toggle that is not in `main`
(the helper lives in `src/catpart/brep/surface_fit.py` only on that branch);
`--check` revalidates the committed CSV, it does not re-run the fit. The
decoded probe mirrors production (decoded records forwarded to
`refine_face_groups`) on a detached `origin/main` checkout, because the swarm
branch carries unreviewed surface-fit commits.

Measured commands (all on the build VM, fanned out under `cb-slot`):

```sh
# dense ladder, one process per group
scripts/triage/n426_h3_close_band.py --list | xargs -P 35 -I{} cb-slot \
  .venv/bin/python scripts/triage/n426_h3_close_band.py --group {} \
  --out-jsonl-dir .runtime/n426/groups --timeout-s 3600

# decoded refine and completeness, one process per part (origin/main)
scripts/triage/n426_h3_close_band.py --list-parts | xargs -P 13 -I{} cb-slot \
  .venv/bin/python scripts/triage/n426_h3_close_band.py --decoded-part {} \
  --out-jsonl-dir .runtime/n426/decoded --timeout-s 3600

# exact-STEP A/B, three paired repeats, plus the regression sample
/home/alan/dev/catpart-wt/cohort.sh n426-off-1 .runtime/n426/parts.txt
/home/alan/dev/catpart-wt/cohort.sh n426-on-1 .runtime/n426/parts.txt \
  CATPART_BSPLINE_DENSE_LADDER=1
/home/alan/dev/catpart-wt/cohort.sh n426-reg-on-1 \
  docs/evidence/data/ab-samples/dyn126-regression-200.csv \
  CATPART_BSPLINE_DENSE_LADDER=1
```

The CSVs are rebuilt from the run JSONL with `--build`, `--build-decoded` and
`--timing`, and validated with `--check` and `--check-decoded`.

## Result

**The denser net improves residuals but cannot move the metric.** All 35 close
groups were measured (`n426-h3-close-band.csv`; longest 535.504 s): 14 cross
1e-3 mm and 4 of those cross 0.5e-3 mm. 7 rows reach the 20-pole cap; the rest
are limited by `control_count^2 <= n_points`. 16 rows improve on the census
even-ladder residual. The 21 groups that do not cross stop between
0.00104100374 mm and 0.00298613212 mm, so the residual floor stays above the
gate.

**The decoded surfaces do not fit.** 14 of the 35 groups carry at least one
decoded B-spline surface (`n_decoded_surfaces > 0`), and decoded is the only
provenance Rule 1 admits for a `B_SPLINE_SURFACE_WITH_KNOTS` face. 10 of the 14
have no decoded surface whose bbox overlaps the group, so no residual is
measurable. The 4 with a bbox hit project at best to 2.3716641 mm (twice),
4.67430312 mm and 4.67577496 mm against the 0.001 mm gate
(`n426-decoded-groups.csv`); the shipped matcher and the 24x24 dense retry
confirm none.

**No part is complete.** Under the production decoded refine, every one of the
13 parts still has unfitted groups, between 2 and 827
(`n426-decoded-parts.csv`); all 35 close groups remain unfitted and 0 parts are
exact-ready.

**The metric does not move.** In three paired repeats on the 13 parts
(`n426-h3-emit-timing.csv`), every part is `emitter_refused` or the runner's
per-part timeout in both arms: 0 exact_ok in either arm, no gain, no loss.
Against the completed shared base run (`n426-h3-exact-on.csv`) 12 parts are
same and 1 is changed (base timeout, arm `emitter_refused`): 0 gained, 0 lost.
The 200-part regression sample stays exact_ok on 200/200 parts with the
toggle on (`n426-regression-200.csv`): 0 lost.

**Cost.** The median emit-time ratio ON/OFF is 1.1636 over the three repeats.

**Why this is a negative.** Rule 1 of `scripts/triage/exact_step_validate.py`
refuses a `B_SPLINE_SURFACE_WITH_KNOTS` face whose provenance is `fitted`; the
graph net is always fitted. The denser ladder therefore cannot add exact_ok by
itself, and the only admissible decoded surfaces are absent or 2.3716641 mm to
4.67577496 mm away. The toggle stays OFF.

## What this does NOT show

- Whether the 10 close groups whose decoded surfaces miss the bbox could be
  helped by another frame or a split; only bbox-hitting candidates were
  projected.
- Whether the 21 non-crossing groups could cross with more than the admissible
  pole count; the ladder never exceeds `control_count^2 <= n_points`.
- Exact status for the remaining 11 H3 parts against the shared base run: that
  base had not reached them when this was measured, so only the paired OFF/ON
  statuses are complete.
- Any L2 effect of the toggle; only the exact-STEP metric was measured.

## Reopen criterion (ADR-0008)

Reopen only with a decoded surface that bbox-hits a close group at a residual
under the 1e-3 mm gate, or with a change that lets Rule 1 admit fitted
B-splines (an ADR decision, not a fit change).

## Sources

- `docs/evidence/data/n426-h3-close-band.csv` · `n426_h3_close_band.py --check`
- `docs/evidence/data/n426-decoded-parts.csv` · `docs/evidence/data/n426-decoded-groups.csv` · `n426_h3_close_band.py --check-decoded`
- `docs/evidence/data/n426-h3-emit-timing.csv` · `n426_h3_close_band.py --timing`
- `docs/evidence/data/n426-h3-exact-on.csv` · `docs/evidence/data/n426-regression-200.csv` · produced by cohort.sh
