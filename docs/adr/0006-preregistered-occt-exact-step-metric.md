# ADR-0006: Pre-registered OCCT exact-STEP metric; no tolerance relaxation without measurement

The exact-STEP work needs a success number that cannot move to fit the result.
The metric was therefore fixed before the runs
([plan §1](../agents/archive/exact-step-coding-plan-2026-12-06.md)) and is implemented
as three rules in
[`scripts/triage/exact_step_validate.py`](../../scripts/triage/exact_step_validate.py):
(1) lexical/provenance only — every `ADVANCED_FACE` names its provenance and
uses an analytic or byte-decoded B-spline surface, never a triangle face;
(2) independent kernel validity — OpenCASCADE reads the STEP, roots transfer,
there is exactly one exterior solid (or `BREP_WITH_VOIDS` with cavities),
`BRepCheck_Analyzer` is valid, there are zero free edges and the volume is
positive; (3) fidelity to the bytes — every tessellation vertex is within
1e-3 mm of the solid's faces and the volume is within 1e-6 relative for planar
solids or the declared chord bound for curved ones. A part counts as an exact
solid only when all three rules pass.

Tolerance is evidence, not a dial. The dyn-18 diagnosis
([corner-refit note](../evidence/2026-12-07-corner-refit-root-cause.md), PR
#121) tested a scale-aware displacement allowance `max(2e-3, 8 x float32 ULP)`
and reverted it because it changed zero part outcomes; the 2e-3 mm displacement
limit was not raised. The wave-5 run
([note](../evidence/2026-12-07-exact-step-wave5-dev-run.md), PR #136) changed no
threshold, tolerance, taxonomy label, band definition or metric rule. The
Issue #83 verdict
([note](../evidence/2026-12-07-issue83-verdict.md), PR #129) reports 0 of 9
STEPs crossing 50% and does not tune the matcher to change that.

Fail-closed is the companion rule: when a solid cannot satisfy the metric the
emitter refuses with a named class (`unfitted-faces`, `no-closed-shell`,
`edge-spline-exceeded`, `corner-refit-shift-exceeded`, `BRepCheck_*`, ...)
instead of emitting a relaxed solid.

## Considered Options

- Count any emitted STEP file: rejected — a file existing is not a valid solid.
- Trust `BRepCheck_Analyzer` alone: rejected — it does not check face
  provenance or fidelity to the decoded bytes.
- Relax a tolerance when a cohort fails: rejected — it would make the number a
  function of the desired result; a tolerance change needs its own measurement
  and before/after evidence.

## Consequences

- Counts are conservative and comparable across waves and tickets; the wave-4
  and wave-5 CSVs share the same denominators.
- Every rejected part carries a taxonomy cause, so the metric also drives the
  work queue.
- The metric depends on a dedicated OCCT interpreter outside CI; CI covers the
  pure-Python rule and the evidence CSVs instead.
