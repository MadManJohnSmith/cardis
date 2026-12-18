# ADR-0011: Rounding margin on the corner fit envelope

Amends the residual formula of
[ADR-0007](0007-fit-aware-tolerance-and-displacement-limit.md), which stays as
written. The cadmpeg analytic-record port
([note](../evidence/2026-12-15-cadmpeg-analytic-records.md), PR #1099) fitted
the last unfitted faces of many parts, and 9 of them then stopped at
`corner-refit-shift-exceeded` with a seed residual 1.4e-17 to 1.1e-15 mm
**above** the `max_mm` of its fitted cylinder or torus. The fitter measured
`max_mm` at that very vertex; re-evaluating the distance lands a few float64
ulps higher, so a seed that lies on its own declared envelope was rejected by
rounding alone. The decision (implemented in
[`src/catpart/brep/exact_solid.py`](../../src/catpart/brep/exact_solid.py)):

- the envelope term of the residual acceptance carries the same float64
  arithmetic floor that the formula already uses on its own:
  `max(1e-8 mm, 32 * eps * |p|, 1 * float32 ULP(|p|), max incident FaceSurface.max_mm + 32 * eps * |p|)`;
- the floor is added only when the envelope is positive, so a face with no
  declared fit gains nothing;
- the **displacement** budget stays the pre-registered **2e-3 mm**;
- the change sits behind `CORNER_FIT_ENVELOPE_ROUNDING` (default on); off
  restores the ADR-0007 formula exactly, and a test pins both settings.

Measured with the port, against main at the same commit: over the 243 Dev parts
with analytic records, `Maintien_Piles` becomes exact through the envelope
alone; over the 535-part identity set, every STEP main writes is byte-identical,
and `BracketMidVer3` (no records, so only this change can touch it) now writes a
STEP that fails Rule 3 by volume (relative error 1.0068e-6 against 1e-6). The
per-part data is in
[`ab-cadmpeg-records-parts.csv`](../evidence/data/ab-cadmpeg-records-parts.csv)
and [`cadmpeg-records-identity.csv`](../evidence/data/cadmpeg-records-identity.csv).

## Considered Options

- Keep the ADR-0007 formula: rejected — it refuses corners whose seed is on the
  surface's own declared fit, by an amount below float64 precision.
- Widen the envelope by a fixed absolute margin: rejected — a fixed margin is
  either too small for large coordinates or too loose for small ones; the
  `32 * eps * |p|` floor already scales with the vertex and is the bound
  ADR-0007 uses for the same rounding.
- Loosen the displacement limit: rejected — ADR-0007 keeps it as the one budget
  that catches real mismatches, and the 9 failures were residual, not shift.

## Consequences

- A corner refused only by the rounding of its own envelope is now kept; a
  corner that is genuinely off its surfaces is still refused, by at most
  `32 * eps * |p|` more than before.
- The 2e-3 mm displacement limit is unchanged.
- One part outside the record cohort moved from a refusal to a written STEP
  that fails Rule 3; it was not exact before or after, and is recorded as the
  honest cost, not as a regression.
