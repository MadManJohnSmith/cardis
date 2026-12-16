# N-474: reject cylinder fits with no outward sense (2026-12-14)

Issue [#878](https://github.com/MadManJohnSmith/catpart-parser/issues/878).
One N-401 Dev part refused with `face-degenerate-triangle`
("cylindrical face has zero projected area about its axis"). N-474 finds why
and removes that refusal.

**Result: the `face-degenerate-triangle` refusal is gone, 0 Dev parts gain
`exact_ok`, 0 exact parts are lost.** The one part now refuses later, with
`edge-spline-exceeded` (a projected B-spline edge does not converge, worst
0.090932 mm after 10 passes). This is a moved cause, not a gain.

No tolerance, rule or threshold changed (ADR-0006, ADR-0007). Dev only; no
held-out file was opened (ADR-0005). Nothing under `src/catpart/geometry/`
changed, so there is no Rust parity duty.

## Cause

The part is `351426c06514` (an SD card reader). The refusing face group has
4 triangles on 6 vertices: two chords of an arc about Z, extruded 0.2 mm.
All 6 vertices lie on the true cylinder about Z (radius 0.9130 mm) and also on
a cylinder about X (radius 0.1408 mm), because in the YZ projection they are
the corners of a rectangle. `refine_face_groups` tries the neighbour axes as
seeds in `surface_fit.fit_cylinder_group`; both candidates fit every vertex,
and the X cylinder won on float noise.

The facet normals of that group are not radial about X. Summed over the
group, `cross(edge1, edge2) · r̂` cancels to zero, so
`exact_solid._face_orientation` cannot tell which side is outside and
refuses.

## What changed

* `src/catpart/brep/surface_fit.py`: new `_sense_agreement(triangles, axis,
  center, centroid)`, the ratio |Σ cross·r̂| / Σ|cross| over the group (1
  when every facet faces the same way about the axis, 0 when they cancel).
  `fit_cylinder_group` skips a candidate whose agreement is at or below
  `CYL_MIN_SENSE_AGREEMENT = 1e-9`. That value is a float64 cancellation
  floor, not a geometric tolerance: any real cylinder face sits far above it,
  and a candidate below it can never be oriented. `CYL_REJECT_UNDECIDED_SENSE`
  switches the gate for A/B.
* `scripts/triage/exact_step_emitter.py`: new A/B "before" arm
  `emit_exact_step_sense_blind_cylinders` (gate off).
* `scripts/triage/n448_step_identity.py`: `--before-arm` accepts it.
* `tests/test_n474_cylinder_sense.py`: the part's real face group (float32
  vertices and neighbour axes). With the gate the fit picks the Z axis and the
  true radius and the face orients; the test fails with the gate off.
* `tests/test_surface_fit_stress.py`: the same gate fixes the one-strip
  fillet case pinned as a strict `BUG-CP04B` xfail
  (`test_one_strip_fillet_never_claims_a_wrong_cylinder`). On those synthetic
  strips the fitter returned a zero-residual R≈2 cylinder with an axis
  perpendicular to the true one; its facets have no outward sense about that
  axis, so the fitter now declines all 9 cases. The xfail marker is removed
  and the test passes as written.

## Measurements

Data committed with this note (all under [`data/`](data/)):

* [`ab-n474-parts.csv`](data/ab-n474-parts.csv): the one part, refusal and
  annotation before and after.
* [`n474-identity.csv`](data/n474-identity.csv): the STEP digest of every Dev
  part that was `exact_ok` before this change (the 609 N-401 `exact_ok` parts
  plus the 2 N-428 gains), with the gate off and on.
* [`build_n474_csvs.py`](../../scripts/triage/build_n474_csvs.py) builds them
  from the run outputs;
  [`check_n474_csvs.py`](../../scripts/triage/check_n474_csvs.py) re-derives
  every figure below (registered in `checks.toml`).

Commands, run locally on a 4-core cloud machine (not the Build VM) at the
branch head, with the Dev corpus at `/home/user/corpus`:

1. **Part.** `exact_step_emitter.py --part <file> --validate --json` on the
   part, once with `CYL_REJECT_UNDECIDED_SENSE` off and once on.
2. **Identity.** `n448_step_identity.py --before-arm
   emit_exact_step_sense_blind_cylinders` over the 611 exact parts, one part
   at a time, 8 GiB address-space cap.

| Figure | Value |
| --- | --- |
| Parts refused with `face-degenerate-triangle` (N-401) | 1 |
| Still refused with it after | 0 |
| Gained `exact_ok` | 0 |
| After refusal | `edge-spline-exceeded` |
| Exact parts checked | 611 |
| Exact parts whose STEP changed | 0 |

## What this does not show

* Only the one-part cohort was re-run end to end. Other refused Dev parts
  were not re-run, so a part refused for another reason could move cause;
  none can lose `exact_ok`, which the identity check covers.
* It does not make the part exact. Its next refusal, `edge-spline-exceeded`,
  belongs to the B-spline edge levers.
* OCCT Rules 1 to 3 were not re-run on the part, because it still refuses
  before export.
