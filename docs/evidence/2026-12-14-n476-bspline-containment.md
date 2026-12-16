# N-476: retry a far projection in the B-spline containment check (2026-12-14)

Issue [#880](https://github.com/MadManJohnSmith/catpart-parser/issues/880).
26 N-401 Dev parts were refused with `unsupported-surface`. For some of them
the refusal was a measuring error, not a bad surface: the nearest-point
search landed in the wrong part of a long B-spline patch and reported mesh
vertices as millimetres away from a surface they lie on. N-476 retries such
a far projection from seeds in every knot span. 1 part becomes exact,
10 get past the check (7 to later refusals, 3 to the time cap), and 15 are
still refused.

**Result: 1 more Dev part becomes exact, 0 exact parts are lost.**

No tolerance, rule or threshold changed (ADR-0006, ADR-0007). Dev only; no
held-out file was opened (ADR-0005). Nothing under `src/catpart/geometry/`
changed, so there is no Rust parity duty.

## Cause

Every one of the 26 refusals comes from `_validate_curved_fit`: a decoded
`B_SPLINE_SURFACE_WITH_KNOTS` face "does not contain its decoded vertices".

`spline_geometry.surface_nearest` seeds its search from a fixed 7 x 7 scan
of the patch and refines once from the best seed. The harness tubes
(`Tape001`, `Multi-branchable1`, `BundleSegment`, `Corrugate002`) decode to
long patches with 8 to 40 knot spans along the tube. Seven samples along
40 spans miss the vertex's span, the refinement converges in the wrong
basin, and the check reports a distance of up to 16 mm for a vertex whose
true distance (dense seed, then refine) is about 1e-5 mm.

## What changed

* `src/catpart/brep/spline_geometry.py`:
  * `surface_nearest(..., span_seeds=False)`: the fixed scan and refinement
    are unchanged. With `span_seeds=True`, a result farther than
    `SPAN_SEED_RETRY_MM` (1e-4 mm, a speed gate, not a tolerance) is retried
    from the 4 nearest samples of a scan with at least 2 samples per knot
    span, and the nearest of all results is kept. A retry can only bring
    the reported point closer.
  * `expand_knots` is memoised (same result; the retry calls it often).
* `src/catpart/brep/exact_solid.py`: new switch
  `BSPLINE_NEAREST_SPAN_SEEDS` (default on). Only the containment check in
  `_validate_curved_fit` passes `span_seeds=True`, and only for
  `B_SPLINE_SURFACE_WITH_KNOTS`. Every other projection (orientation,
  chord, edge and corner fits) keeps the fixed scan: turning the retry on
  everywhere made the tubes about 5 times slower and time out.
* `scripts/triage/exact_step_emitter.py`: new A/B "before" arm
  `emit_exact_step_fixed_bspline_nearest_scan` (switch off).
* `scripts/triage/n448_step_identity.py`: `--before-arm` accepts it.
* `tests/test_n476_bspline_nearest.py`: a corpus-free half tube (33 x 5
  controls, wavy 400 mm spine) where the fixed scan misses samples on the
  surface and the span retry finds all of them within 1e-6 mm, is never
  farther for points off the surface, and lets `_validate_curved_fit`
  accept the tube (and refuse it with the switch off).

## Measurements

Data committed with this note (all under [`data/`](data/)):

* [`ab-n476-parts.csv`](data/ab-n476-parts.csv): one row per part, with its
  status and cause before and after, the Rules 1 to 3 results and the
  outcome.
* [`n476-identity.csv`](data/n476-identity.csv): the STEP digest of every
  Dev part that was `exact_ok` before this change (the 609 N-401 `exact_ok`
  parts plus the 2 N-428, 4 N-475, 4 N-472, 5 N-471 and 2 N-473 gains),
  before and after.
* [`build_n476_csvs.py`](../../scripts/triage/build_n476_csvs.py) builds them
  from the run outputs;
  [`check_n476_csvs.py`](../../scripts/triage/check_n476_csvs.py) re-derives
  every figure below (registered in `checks.toml`).

Commands, run locally on a 4-core cloud machine (not the Build VM) at the
branch head, with the Dev corpus at `/home/user/corpus`:

1. **After.** `exact_step_corpus_run.py --split dev` with a 26-row manifest
   of the parts, emitter `exact_step_emitter:emit_exact_step`, 300 s part
   cap, 8 GiB address-space cap.
2. **Before.** The same runner with
   `exact_step_emitter:emit_exact_step_fixed_bspline_nearest_scan`.
3. **Identity.** `n448_step_identity.py --before-arm
   emit_exact_step_fixed_bspline_nearest_scan` over the 626 exact parts,
   one part at a time, 8 GiB address-space cap.

| Figure | Value |
| --- | --- |
| Parts refused with `unsupported-surface` (N-401) | 26 |
| Still refused with it before the change | 26 |
| Gained `exact_ok` | 1 |
| Moved to `edge-spline-exceeded` | 3 |
| Moved to `corner-refit-residual-exceeded` | 1 |
| Moved to `corner-refit-shift-exceeded` | 3 |
| Now over the 300 s part cap | 3 |
| Still `unsupported-surface` | 15 |
| Lost `exact_ok` | 0 |
| Exact parts checked | 626 |
| Exact parts whose STEP changed | 0 |

The new exact part is `1d467b803be0` (`Multi-branchable1`): 1 solid of
4 faces (2 planes, 2 decoded B-splines), every mesh vertex within 3.1e-5 mm
of the written surfaces, volume 0.59 % from the mesh, inside the part's
chord volume bound (ADR-0007, unchanged).

The 3 parts now over the 300 s cap (`Corrugate002`, `BundleSegment1`,
`Tape001` `d3027997ef2f`) were refused in 26 to 44 s before. They get past
containment and then spend the time in the later edge and corner fits on
the same long patches. A timeout is not a lost exact part: none of them was
exact before.

## What this does not show

* The 15 parts still refused are 12 `SpatialLoft` parts, 1
  `Multi-branchable1` (`d696356b0f57`) and 2 other parts (`3d9e3fe61afd`,
  `57d4b85846f5`) that were not examined further. On
  one `SpatialLoft` part (`80e3a7c17de2`) a denser retry (6 samples per
  span, 8 refinements) gets past containment, and the part is then refused
  with `corner-refit-shift-exceeded`, like the other `SpatialLoft` parts
  that moved. So a denser search alone would move causes, not gain exact
  parts; that is left to the corner-refit levers.
* The 7 parts that moved cause and the 3 timeouts are new work for later
  levers; this note does not say how far each one is from exact.
* OCCT accepting the solid is what the metric measures. Other STEP readers
  were not tried.
* Other refused Dev parts were not re-run, so a part refused for another
  reason could move cause; none can lose `exact_ok`, which the identity
  check covers.
* The Dev headline moves only at the next full run; +1 is measured on these
  26 parts only.
