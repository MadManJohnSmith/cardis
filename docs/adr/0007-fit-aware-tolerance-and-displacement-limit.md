# ADR-0007: Fit-aware tolerance and the fixed 2e-3 mm corner displacement limit

The corner refit originally accepted a solution against a fixed 1e-9 mm
residual gate and a fixed 2e-3 mm displacement gate. The dyn-18 diagnosis
([note](../evidence/2026-12-07-corner-refit-root-cause.md), PR #121) measured
185 refused pilot parts and found that 183 of their first failures already had
a seed inside the incident faces' declared fit envelope: the 1e-9 mm gate was
five orders of magnitude below the surfaces' own accuracy and was the only
thing rejecting them. The decision (implemented in
[`src/catpart/brep/exact_solid.py`](../../src/catpart/brep/exact_solid.py)):

- the **residual** acceptance is fit-aware:
  `max(1e-8 mm, 32 * eps * |p|, 1 * float32 ULP(|p|), max incident FaceSurface.max_mm)`
  — the declared fit envelope, the float64 arithmetic floor at the vertex
  magnitude, and one float32 ULP of the decoded input;
- the **displacement** budget stays the pre-registered **2e-3 mm**; a
  scale-aware allowance `max(2e-3, 8 x float32 ULP)` was implemented, A/B
  tested over all 185 failures and reverted because it changed zero part
  outcomes;
- if a candidate misses either budget but the decoded seed is already inside
  the incident fit envelope, the seed is kept (zero movement) rather than
  sliding to a spurious exact intersection;
- refusals get specific labels (`corner-refit-shift-exceeded`,
  `corner-refit-residual-exceeded`, `corner-refit-degenerate`,
  `corner-refit-non-finite`) sharing the `corner-refit-` prefix.

Measured on the 477-part dev pilot: 266 -> 363 exact-valid (97 recoveries, 0
regressions). The 12 remaining corner refusals are real displacement mismatches
(>= 65 ULP), not precision.

## Considered Options

- Keep the 1e-9 mm absolute residual gate: rejected — it is below the measured
  fit and arithmetic precision and rejected fit-consistent corners.
- Scale the displacement gate with float32 ULP: rejected by measurement (zero
  outcome change), and it would have weakened the one budget that catches real
  mismatches.
- Drop the displacement gate entirely: rejected — it is what refuses the 12
  genuine displacement mismatches and the 0.01 mm negative fixtures.

## Consequences

- Acceptance is explainable per corner: every accepted or refused corner can
  be traced to one of the four precision terms.
- 2e-3 mm remains the hard displacement limit; any future change needs its own
  before/after measurement, not a convenience argument.
- The tolerance change moved 7 parts to `edge-spline-exceeded` and 1 to OCCT
  rule 2; those were failures before and after and are recorded as the honest
  cost, not as regressions.

## Addendum (2026-12-30): Stored-solid unresolved-corner fallback

When [`src/catpart/brep/stored_solid.py`](../../src/catpart/brep/stored_solid.py)
projects decoded B-rep vertices onto incident stored surfaces, `_project_corner`
enforces the same fixed **2e-3 mm** displacement limit and fit-aware residual
gate (requiring the unfloored fit-aware residual whenever `rank < 3`, and using
a `RULE_3_MM` (`1e-3` mm) residual floor only for full-rank `rank >= 3` decoded
intersections whose surfaces carry `max_mm = 0.0`).

Migrated CATIA V4/V5 stored B-reps and NURBS/torus fillet corners (measured on
the 1381-part all-Dev A/B: `89f6f5ec67dd`, `1ee458de940a`, `8fbbd5372d8e`) can
carry a `1e-3`–`5e-2` mm stored vertex gap while their solid still passes OCCT
Rule 3. Refusing those corners unconditionally regressed 3 `exact_ok` parts to
`unfitted-faces`. Accordingly, when both the mean seed and the closest
on-surface edge endpoint fail `_project_corner` — yet every incident stored
surface lies within `VERTEX_TOL_MM` (`5e-2` mm) of the seed —
`_Writer.place_vertices`:

- keeps the decoded `seed` (zero movement) and marks the corner as an
  unresolved fallback corner;
- preserves exact analytic `CIRCLE` edges and isoparametric `_patch_line`
  curves on incident edges (rather than fitting a spline that drifts off the
  surface); and
- records `corner_refit_fallbacks` (count of unresolved fallback corners) and
  `corner_refit_fallback_max_gap_mm` (maximum incident surface gap) in
  `ExactStepExport.metadata` whenever the count is non-zero.
