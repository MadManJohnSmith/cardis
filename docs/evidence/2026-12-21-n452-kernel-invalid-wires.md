---
sources:
  - docs/evidence/data/n452-wire-causes.csv
  - docs/evidence/data/ab-f3a4617-d654561-list-675.csv
  - docs/evidence/data/ab-f3a4617-d654561-dyn126-regression-200.csv
---

# N-452: kernel-invalid wires of the rule-3-valid family (#867)

Issue #867, measured on top of the cylinder seam fix of #869 (N-454). Dev
split only; no held-out file was opened (ADR-0005).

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
crossing pair. A/B of the regression sample:

    .venv/bin/python scripts/agents/ab_run.py --base origin/main --head <sha> --sample dyn126-regression-200 --level exact --runner vm

The fix is in `src/catpart/brep/exact_solid.py`. `_build_edge_curve_ladder`
used to keep a `CIRCLE`/`ELLIPSE` that missed a `VERTEX_POINT` by up to
`ANALYTIC_EDGE_ANCHOR_TOLERANCE_MM`, so the two pcurve ends meeting at the
corner disagreed. `_reanchor_conic` translates the conic of an open edge (a
circle onto the in-plane perpendicular bisector of the vertices, an ellipse by
damped Gauss-Newton) so both vertices lie on it. The moved conic is used only
when it reaches both vertices and the arc between them stays on both surfaces,
within the tolerances that already existed; otherwise the edge takes the spline
as before. A miss under 1e-7 mm [derived: `Precision::Confusion` of OCCT, the
distance below which it takes two points as one] is left alone when closing it
would move the conic by more than that: such a move took a circle of
`99ea903ca869` off the axis of its cylinder.

## Result

Four of the nine parts become `exact_ok` and none is lost. With the seam and
the caps of #868 and #869 (N-453, N-454) the change gains 10 parts and loses
none: `ab-f3a4617-d654561-list-675.csv` has the 675 parts that were
`exact_ok` or `validation_failed`, and the dyn126 regression sample stays all
exact (`ab-f3a4617-d654561-dyn126-regression-200.csv`). Three were already `exact_ok` on the base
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

* Only the 675 parts of the A/B and the dyn126 sample were measured; the Dev
  headline moves only at the next full run. Other STEP readers were not tried.
* The two negatives are diagnosed, not proven impossible: a corner-slide
  policy and explicit pcurves would each need their own pre-registered metric.

## Reopen criterion (ADR-0008)

Reopen when the corner allowance is revisited for near-tangent corners, or
when the writer can emit pcurves; both are measured in the per-part rows.

## Sources

`docs/evidence/data/n452-wire-causes.csv`: one row per part with the bad
faces, surface, status, cause and outcome. The two `ab-*.csv` files are the A/B rows.
