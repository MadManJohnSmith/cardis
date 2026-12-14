# N-475: classify B-spline face loops by the face's area vector (2026-12-14)

Issue [#879](https://github.com/MadManJohnSmith/catpart-parser/issues/879).
11 N-401 Dev parts refused with `loop-role-undecided`. N-475 finds why 10 of
them refuse and fixes it.

**Result: 4 more Dev parts become exact, 0 exact parts are lost.** Of the 11
parts, 4 are now `exact_ok`, 6 refuse later with `edge-spline-exceeded`, and
1 still refuses with `loop-role-undecided` for a different reason (a sphere
face, below).

No tolerance, rule or threshold changed (ADR-0006, ADR-0007). Dev only; no
held-out file was opened (ADR-0005). Nothing under `src/catpart/geometry/`
changed, so there is no Rust parity duty.

## Cause

`exact_solid.build_shell_topology` classifies each face's loops (one outer
bound with positive area, holes negative) by their projected area. A
B-spline face has no classifier of its own, so it took the generic branch,
which projected every loop on `mesh_normal`. For a B-spline,
`_face_orientation` returns as that "hint" the surface's own normal at the
first triangle, not the outward direction.

On 10 parts the refusing face is a B-spline whose surface normal points
inward (`same_sense` false, common for decoded surfaces). Its loops follow
the outward mesh winding, so projected on the inward normal the outer loop
has negative area: "no positively oriented outer loop" (9 parts). On the
10th (`2bfc85fd0179`) the face is curved enough that a single point's
normal also gave one of its two holes a positive area ("2 positive loops").

## What changed

* `src/catpart/brep/exact_solid.py`: a B-spline face's loops are now
  projected on its oriented area vector, the sum of its triangles' cross
  products (`_mesh_normal`). The mesh winding is outward, and by Stokes'
  theorem a boundary's vector area equals the face's, so the outer loop
  projects positive whatever the curvature and whichever way the surface
  normal points. If that sum is zero, the code falls back to the point
  normal flipped by `same_sense`. `BSPLINE_LOOPS_BY_AREA_VECTOR` switches it
  for A/B.
* `scripts/triage/exact_step_emitter.py`: new A/B "before" arm
  `emit_exact_step_bspline_loops_by_point_normal`.
* `scripts/triage/n448_step_identity.py`: `--before-arm` accepts it.
* `tests/test_n475_bspline_loops.py`: the B-spline saddle fixture of
  `test_exact_solid_revolution_bspline.py` with its surface's u and v
  swapped (same geometry, inward normal). It now emits 6 faces; with the
  switch off it refuses with `loop-role-undecided`.

## Measurements

Data committed with this note (all under [`data/`](data/)):

* [`ab-n475-parts.csv`](data/ab-n475-parts.csv): one row per part, with its
  status and cause before and after, the Rules 1 to 3 results and the
  outcome.
* [`n475-identity.csv`](data/n475-identity.csv): the STEP digest of every
  Dev part that was `exact_ok` before this change (the 609 N-401 `exact_ok`
  parts plus the 2 N-428 gains), before and after.
* [`build_n475_csvs.py`](../../scripts/triage/build_n475_csvs.py) builds them
  from the run outputs;
  [`check_n475_csvs.py`](../../scripts/triage/check_n475_csvs.py) re-derives
  every figure below (registered in `checks.toml`).

Commands, run locally on a 4-core cloud machine (not the Build VM) at the
branch head, with the Dev corpus at `/home/user/corpus`:

1. **After.** `exact_step_corpus_run.py --split dev` with an 11-row manifest
   of the parts, emitter `exact_step_emitter:emit_exact_step`, batch size 25,
   300 s part cap, 8 GiB address-space cap.
2. **Before.** The same runner with
   `exact_step_emitter:emit_exact_step_bspline_loops_by_point_normal`.
3. **Identity.** `n448_step_identity.py --before-arm
   emit_exact_step_bspline_loops_by_point_normal` over the 611 exact parts,
   one part at a time, 8 GiB address-space cap.

| Figure | Value |
| --- | --- |
| Parts refused with `loop-role-undecided` (N-401) | 11 |
| Still refused with it before the change | 11 |
| Gained `exact_ok` | 4 |
| Moved to `edge-spline-exceeded` | 6 |
| Still `loop-role-undecided` (sphere face) | 1 |
| Lost `exact_ok` | 0 |
| Exact parts checked | 611 |
| Exact parts whose STEP changed | 0 |

The 4 new exact parts are CAA sample bundle segments
(`1be84e2e76de`, `343b75614cc4`, `826d7713208e`, `abb6483761f9`). All their
faces are decoded (2 planes plus 2 or 6 B-splines). Their relative volume
errors are 0.7 % to 1.6 %, inside the runner's chord volume bound for each
part (0.05 to 0.26 relative), which is the tolerance law of ADR-0007,
unchanged here.

## What this does not show

* `34e031c0aa25` still refuses: face 42 is a sphere with two loops of the
  same unwrapped (u, v) orientation (`_classify_periodic_uv_loops`). That is
  a different cause, left for a later lever.
* The 6 parts that now refuse with `edge-spline-exceeded` belong to the
  B-spline edge levers; this change does not make them exact.
* Other refused Dev parts were not re-run, so a part refused for another
  reason could move cause; none can lose `exact_ok`, which the identity
  check covers.
* The Dev headline moves only at the next full run; +4 is measured on these
  11 parts only.
