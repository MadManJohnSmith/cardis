---
sources:
  - docs/evidence/data/n452-wire-causes.csv
---

# N-452: kernel-invalid wires of the rule-3-valid family (#867)

Issue #867, measured on `agent/subq/867-kernel-invalid-wires`, based on
`agent/claude/869-cylinder-seam` (`origin/main` b4e58cda plus the
cylinder-seam fix). Dev split only; no held-out file was opened.

## Question

Can the parts of `X/val/rule3-valid-kernel-invalid` that OCCT still rejects
be made kernel-valid in the STEP writer, without moving any tolerance?

## Method and reproduce

Emit and validate one part:

    PYTHONPATH=src:scripts/triage .venv/bin/python scripts/triage/exact_step_emitter.py --part <path> --out-stp /tmp/<sha12>.stp --validate --json

Read the STEP with OCCT (`/home/alan/.local/share/catpart-occ/bin/python`); for
every face `BRepCheck_Analyzer` rejects, print the surface type, the
`ShapeAnalysis_Wire` checks and per edge the vertices, 3D curve type, pcurve
type/range and surface distance. `CheckIntersectingEdges(i, j)` names the
crossing pair. Cohort A/B of the parts, then of the dyn126 sample:

    /home/alan/dev/catpart-wt/cohort.sh <arm> <list>

The fix is `_reanchor_conic` in `src/catpart/brep/exact_solid.py`.
`_build_edge_curve_ladder` used to keep a `CIRCLE`/`ELLIPSE` that missed a
`VERTEX_POINT` by up to `ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM`, so the two pcurve
ends meeting at the corner disagreed. The new step translates the conic (a
circle onto the in-plane perpendicular bisector of the vertices, an ellipse by
damped Gauss-Newton) so both vertices lie on it, and keeps it only when the
arc between them stays on both surfaces within the analytic edge tolerance.
No tolerance changed.

## Result

Four of the nine parts become `exact_ok` and none is lost; the dyn126
regression sample stays all exact. Three were already `exact_ok` on the base
(stale issue rows); 2 keep a named cause below.

## The two that stay invalid

`2b7d5e73dd24`: on every bad face two adjacent analytic edges meet at a
near-tangent corner and cross again about 1 mm away. After the re-anchor the
pcurve ends coincide, so it is the second intersection of the curves, not a
vertex miss. `_accept_corner_refit` keeps the mesh seed along the G1 null mode
(`CORNER_REFIT_RANK_TOL`); moving the corner to the crossing is a shift of
about 1 mm against the pre-registered 2e-3 mm allowance (ADR-0007), so it is
not done.

`358626639832`: the invalid faces are a full-wrap cylinder and a small plane.
Every readable `BRepCheck` sub-check (wire closed, closed in 2d, orientation)
passes, but one `ELLIPSE` edge is `SameParameter=False` and `SameRange=False`:
its pcurve on the cylinder is a B-spline approximation 2.4e-7 mm from the 3D
curve. `ShapeFix_Face` sets both flags and the face becomes valid. The writer
emits `EDGE_CURVE`s without pcurves, so that pcurve is the reader's
approximation; a writer fix needs explicit `PCURVE` emission, not done here.

## What this does not show

* Only these nine parts and the dyn126 sample were measured; the Dev headline
  moves only at the next full run. Other STEP readers were not tried.
* The two negatives are diagnosed, not proven impossible: a corner-slide
  policy and explicit pcurves would each need their own pre-registered metric.

## Reopen criterion (ADR-0008)

Reopen when the corner allowance is revisited for near-tangent corners, or
when the writer can emit pcurves; both are measured in the per-part rows.

## Sources

`docs/evidence/data/n452-wire-causes.csv`: one row per part with the bad
faces, surface, status, cause and outcome.
