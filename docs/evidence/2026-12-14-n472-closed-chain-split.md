# N-472: cut a closed chain at the same vertices from both faces (2026-12-14)

Issue [#876](https://github.com/MadManJohnSmith/catpart-parser/issues/876).
7 N-401 Dev parts refused with `shell-non-manifold`. N-472 finds why all 7
refuse and fixes it.

**Result: 4 more Dev parts become exact, 0 exact parts are lost.** Of the 7
parts, 4 are now `exact_ok`, 2 refuse later with `edge-spline-exceeded`, and
1 now writes a STEP that fails validation (wrong volume, below).

No tolerance, rule or threshold changed (ADR-0006, ADR-0007). Dev only; no
held-out file was opened (ADR-0005). Nothing under `src/catpart/geometry/`
changed, so there is no Rust parity duty.

## Cause

All 7 refuse in `exact_solid.build_shell_topology` with "canonical edge
(...) is used by 1 face chains": an edge chain that only one of its two
faces uses.

When two curved faces meet along a whole ring (on `466dd6e51017`, two
cylinders), each face's loop
merges the ring into one closed chain. `_split_closed_chain` then cuts it
at two vertices so each arc is an open curve: the smallest vertex, and the
vertex half way round from it. To make "half way round" the same for both
faces, it compares the walk with its reverse and keeps the smaller. But the
reverse it built was `reversed(rotated)`, which ends with the smallest
vertex instead of starting with it, so the comparison always kept the
face's own walk. The two faces walk the ring in opposite directions, and on
a ring with an odd number of vertices the vertex half way round differs by
direction.

On `466dd6e51017` the ring has 19 vertices; one cylinder cuts it at
vertices 116 and 171, the other at 116 and 166, so neither face's arcs
match the other's. Rings with an even number of vertices were not
affected: there "half way" is the same vertex in both directions.

## What changed

* `src/catpart/brep/exact_solid.py`: the reversed walk now keeps the
  smallest vertex first (`[rotated[0], *reversed(rotated[1:])]`), so both
  faces pick the same direction and the same two cuts.
  `CLOSED_CHAIN_SPLIT_DIRECTION_FREE` switches it for A/B.
* `scripts/triage/exact_step_emitter.py`: new A/B "before" arm
  `emit_exact_step_direction_bound_chain_split`.
* `scripts/triage/n448_step_identity.py`: `--before-arm` accepts it.
* `tests/test_n472_closed_chain_split.py`: every walk of rings of 5, 6, 7,
  19 and 20 vertices (each start, both directions) gives the same two arcs;
  the 19-vertex corpus ring is cut alike from both faces; with the switch
  off it is not.

## Measurements

Data committed with this note (all under [`data/`](data/)):

* [`ab-n472-parts.csv`](data/ab-n472-parts.csv): one row per part, with its
  status and cause before and after, the Rules 1 to 3 results and the
  outcome.
* [`n472-identity.csv`](data/n472-identity.csv): the STEP digest of every
  Dev part that was `exact_ok` before this change (the 609 N-401 `exact_ok`
  parts plus the 2 N-428 and 4 N-475 gains), before and after.
* [`build_n472_csvs.py`](../../scripts/triage/build_n472_csvs.py) builds them
  from the run outputs;
  [`check_n472_csvs.py`](../../scripts/triage/check_n472_csvs.py) re-derives
  every figure below (registered in `checks.toml`).

Commands, run locally on a 4-core cloud machine (not the Build VM) at the
branch head, with the Dev corpus at `/home/user/corpus`:

1. **After.** `exact_step_corpus_run.py --split dev` with a 7-row manifest
   of the parts, emitter `exact_step_emitter:emit_exact_step`, batch size 25,
   300 s part cap, 8 GiB address-space cap.
2. **Before.** The same runner with
   `exact_step_emitter:emit_exact_step_direction_bound_chain_split`.
3. **Identity.** `n448_step_identity.py --before-arm
   emit_exact_step_direction_bound_chain_split` over the 615 exact parts,
   one part at a time, 8 GiB address-space cap.

| Figure | Value |
| --- | --- |
| Parts refused with `shell-non-manifold` (N-401) | 7 |
| Still refused with it before the change | 7 |
| Gained `exact_ok` | 4 |
| Moved to `edge-spline-exceeded` | 2 |
| Moved to a failed validation | 1 |
| Lost `exact_ok` | 0 |
| Exact parts checked | 615 |
| Exact parts whose STEP changed | 0 |

The 4 new exact parts are `2be6b9450a1b` (CAA sample `V_BALL-TF-16S`, 43
faces), `466dd6e51017` and `e90ea64832aa` (two copies of
`SP02_ALPHA_BAGUE_2`, 25 faces) and `7c9244b6c088` (`SP02_BETA_COUPLEUR`,
12 faces with 2 tori). Their relative volume
errors are 0.2 % to 3.2 %, inside the runner's chord volume bound for each
part (0.05 to 0.16 relative), which is the tolerance law of ADR-0007,
unchanged here.

## What this does not show

* `c975b4083c41` (CAA sample `driver_3d`, 7 fitted faces) now writes a
  STEP, but its solid has volume -4354 mm³ against a mesh volume of
  8110 mm³, so Rule 2 rejects it and the runner records
  `validation_failed`. It was not exact before and is not exact now; the
  wrong volume is a separate defect, left for a later lever.
* The 2 parts that now refuse with `edge-spline-exceeded` belong to the
  B-spline edge levers; this change does not make them exact.
* Other refused Dev parts were not re-run, so a part refused for another
  reason could move cause; none can lose `exact_ok`, which the identity
  check covers.
* The Dev headline moves only at the next full run; +4 is measured on these
  7 parts only.
