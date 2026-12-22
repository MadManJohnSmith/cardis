---
sources:
  - docs/evidence/data/n441-conditioning-summary.csv
  - docs/evidence/data/n441-conditioning-parts.csv
  - docs/evidence/data/n441-conditioning-edges.csv
  - docs/evidence/data/n441-conditioning-regression.csv
  - docs/evidence/data/n441-conditioning-census-on-parts.csv
---
# N-441: conditioning cause (35 parts), D4 analytic intersection + edge refit (2026-12-21)

Issue #858 (parent #857). Design: cause B / section 5.2 of
`docs/evidence/2026-12-12-dyn-173-dyn128-residual.md` (D4). This note
supersedes the earlier N-441 note of 2026-12-19, which claimed
`0 gained / 0 lost` without a script, a prototype or per-part rows and
could not show that D4 ever acted.

## Question

The 35 parts whose primary proximate cause is `acondicionamiento`
(surface-fit conditioning) still refuse `edge-spline-exceeded`. Does an
analytic quadric intersection plus an edge-spline refit convert any of
them to `exact_ok`, and does it lose any part on the regression sample?

## Method and reproduce

D4 is implemented in `src/catpart/brep/exact_solid.py` behind
`CATPART_D4_ANALYTIC_QUADRIC` (default off; the toggle is read once at
import). When the projected-spline fallback is reached, the exact
intersection branch of a quadric pair is computed:

* `PLANE cap CYLINDRICAL_SURFACE`: circle, ellipse, or both generatrix
  lines (the old line branch was the cylinder axis, not the intersection);
* `CYLINDRICAL_SURFACE cap CYLINDRICAL_SURFACE`: parallel-axis lines and
  the two bisector-plane ellipses of equal-radius, intersecting axes.

The branch nearest the whole chain is selected. A line is emitted only
when every chain point is on it. For a circle/ellipse the chain's conic
parameters must be monotone inside one arc (or the endpoints alone define
the short arc of a two-point chain); the refit then samples that arc
uniformly in conic parameter and runs the unchanged projected-spline
acceptance (`worst <= tolerance`, no tolerance moved). Anything that does
not verify falls back to the old path.

The cohort and the four evidence tables are built by
`scripts/triage/n441_conditioning_cause.py` (`--census`, `--build`,
`--check`); the regression sample is
`docs/evidence/data/ab-samples/dyn126-regression-200.csv`. D4 and its tests
are on the source branch at commit `331ad7b1`, not in `main`; `--check` only
recomputes the tables from the committed CSVs, it does not re-run the lever.
The runs were made on the build VM from the integration branch
`a0bdeb78` (origin/main plus unreviewed swarm commits), one process per
part, with D4 OFF and ON:

```sh
/home/alan/dev/catpart-wt/cohort.sh n441-main-off <35-list>
/home/alan/dev/catpart-wt/cohort.sh n441-main-on  <35-list> CATPART_D4_ANALYTIC_QUADRIC=1
/home/alan/dev/catpart-wt/cohort.sh n441-main-reg-on <200-list> CATPART_D4_ANALYTIC_QUADRIC=1
PYTHONPATH=src:scripts/triage .venv/bin/python \
  scripts/triage/n441_conditioning_cause.py --census --out .runtime/census-off
CATPART_D4_ANALYTIC_QUADRIC=1 PYTHONPATH=src:scripts/triage \
  .venv/bin/python scripts/triage/n441_conditioning_cause.py \
  --census --out .runtime/census-on
```

## Result

On the 35-part cohort, 34 parts refuse before and 34 refuse after the
change: 0 gained, 0 lost, 0 changed. The only `exact_ok` part is
e64d07139808, which was already `exact_ok` before.

D4 demonstrably acts: it was reached 4,793 times over the cohort and
returned a curve 2,166 times (all `B_SPLINE`), on 30 of the parts. Part
18ad2b498a39 alone records 180 attempts and 83 actions.

Of 233 failing edges before, 232 remain failing. The single conversion is
e9ca6192a285 edge 5918 (`CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE`). By
entity pair the failures before are 140 `CYLINDRICAL_SURFACE|PLANE`, 67
`CYLINDRICAL_SURFACE|CYLINDRICAL_SURFACE`, 22
`CONICAL_SURFACE|CYLINDRICAL_SURFACE` and 4
`CYLINDRICAL_SURFACE|TOROIDAL_SURFACE`; only the cylinder/cylinder pair
converts one edge.

The regression sample keeps 200 parts `exact_ok` before and 200 after,
with 0 lost.

The five smallest parts of the cohort by manifest size
(19b939afa509, e37f90d2b4f6, 5ec5c865235e, 5a43f2f9e07e, f9afcdf70d58)
stay at their before status: 4 refuse `edge-spline-exceeded` and
5ec5c865235e is the rule-2 validation failure.

## What this does NOT show

* No part converts. The remaining plane/cylinder blockers are chains
  that alternate between the two exact branches of a near-tangent pair
  (for example 7ded692876be: two nearly parallel lines, the chain hopping
  between them); one `EDGE_CURVE` cannot represent such a chain, so this
  is a topology limit, not a search limit.
* The cylinder/cylinder blockers are unequal-radius quartic pairs with
  no conic branch, and the cone/cylinder and cylinder/torus pairs are
  outside D4.
* D4 is not in `main`; on the source branch it stays off by default and
  has no measured part gain. No timing claim is made (the VM is shared).
* Held-out v1 was not opened and held-out v2 was never touched.

## Reopen criterion (ADR-0008)

Reopen when an alternating chain can be split at its branch switch (a
topology change), or when the surface-refit attempt of dyn-173 section
5.2 (attempt 2) is authorized. D4 attempt 1 alone is a fit limit for this
cohort.

## Sources

* [`n441-conditioning-summary.csv`](data/n441-conditioning-summary.csv)
  -- every headline count, recomputed by `--check`.
* [`n441-conditioning-parts.csv`](data/n441-conditioning-parts.csv)
  -- one row per cohort part: status/refusal before and after, delta,
  `exact_ok`, D4 attempts/actions/kinds.
* [`n441-conditioning-edges.csv`](data/n441-conditioning-edges.csv)
  -- one row per edge that failed before: entity pair, failure class and
  residual before, D4 action, failure class and residual after,
  converted.
* [`n441-conditioning-regression.csv`](data/n441-conditioning-regression.csv)
  -- one row per regression-sample part: base/arm status and delta.
* Inputs: [`n441-conditioning-cohort.csv`](data/n441-conditioning-cohort.csv),
  [`n441-conditioning-arm-off.csv`](data/n441-conditioning-arm-off.csv),
  [`n441-conditioning-arm-on.csv`](data/n441-conditioning-arm-on.csv),
  [`n441-conditioning-census-off.csv`](data/n441-conditioning-census-off.csv),
  [`n441-conditioning-census-on.csv`](data/n441-conditioning-census-on.csv),
  [`n441-conditioning-census-on-parts.csv`](data/n441-conditioning-census-on-parts.csv),
  [`n441-conditioning-regression-in.csv`](data/n441-conditioning-regression-in.csv).
