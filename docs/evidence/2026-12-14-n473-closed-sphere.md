# N-473: emit a closed sphere with its meridian seam (2026-12-14)

Issue [#877](https://github.com/MadManJohnSmith/catpart-parser/issues/877).
2 N-401 Dev parts refused with `sphere-pole-degenerate`. N-473 writes the
closed sphere face the way OpenCASCADE writes one, and both parts become
exact.

**Result: 2 more Dev parts become exact, 0 exact parts are lost.**

No tolerance, rule or threshold changed (ADR-0006, ADR-0007). Dev only; no
held-out file was opened (ADR-0005). Nothing under `src/catpart/geometry/`
changed, so there is no Rust parity duty.

## Cause

Both parts are sets of loose balls (`Billes`): each shell is one
`SPHERICAL_SURFACE` face that covers the whole sphere, so its mesh has no
boundary at all. `build_shell_topology` found no boundary loop on the face
and refused it, because the writer had no wire to bound it with.

A closed B-rep sphere still needs a wire. The form OpenCASCADE itself
writes is one seam edge: a half `CIRCLE` on the sphere from the south pole
to the north pole, used once in each direction in a single `EDGE_LOOP`.
A hand-written lone sphere of radius 10 mm in that form reads back in the
independent OCCT interpreter as 1 valid solid of 4,188.7902 mm³, which is
4/3 pi r³ to the printed digits.

## What changed

* `src/catpart/brep/exact_solid.py`:
  * new switch `SPHERE_CLOSED_SEAM` (default on). Off restores the
    `sphere-pole-degenerate` refusal.
  * `build_shell_topology`: a shell that is one spherical face with no
    boundary loop gets `_closed_sphere_topology` (the face, its orientation
    and signed volume, no edges or corners) instead of the refusal.
  * `_emit_shell`: such a face is bounded by `_emit_sphere_seam_bound`.
    The sphere is placed on +Z with +X as reference, so its u = 0 seam is
    the half circle in the XZ plane through +X. The circle's placement is
    at the centre with axis -Y and reference +X, which runs it from the
    south pole through +X to the north pole.
  * A sphere face with no loop inside a shell of several faces is still
    refused by name.
* `scripts/triage/exact_step_emitter.py`: new A/B "before" arm
  `emit_exact_step_refuse_closed_sphere`.
* `scripts/triage/n448_step_identity.py`: `--before-arm` accepts it.
* `tests/test_exact_solid_torus_sphere.py`: the corpus-free full sphere
  now emits 1 face, 1 circle, 1 edge used twice and 2 vertices, and
  validates against real OCCT (Rules 1 to 3); the old refusal test runs
  with the switch off.

## Measurements

Data committed with this note (all under [`data/`](data/)):

* [`ab-n473-parts.csv`](data/ab-n473-parts.csv): one row per part, with its
  status and cause before and after, the Rules 1 to 3 results and the
  outcome.
* [`n473-identity.csv`](data/n473-identity.csv): the STEP digest of every
  Dev part that was `exact_ok` before this change (the 609 N-401 `exact_ok`
  parts plus the 2 N-428, 4 N-475, 4 N-472 and 5 N-471 gains), before and
  after.
* [`build_n473_csvs.py`](../../scripts/triage/build_n473_csvs.py) builds them
  from the run outputs;
  [`check_n473_csvs.py`](../../scripts/triage/check_n473_csvs.py) re-derives
  every figure below (registered in `checks.toml`).

Commands, run locally on a 4-core cloud machine (not the Build VM) at the
branch head, with the Dev corpus at `/home/user/corpus`:

1. **After.** `exact_step_corpus_run.py --split dev` with a 2-row manifest
   of the parts, emitter `exact_step_emitter:emit_exact_step`, batch size 25,
   300 s part cap, 8 GiB address-space cap.
2. **Before.** The same runner with
   `exact_step_emitter:emit_exact_step_refuse_closed_sphere`.
3. **Identity.** `n448_step_identity.py --before-arm
   emit_exact_step_refuse_closed_sphere` over the 624 exact parts, one
   part at a time, 8 GiB address-space cap.

| Figure | Value |
| --- | --- |
| Parts refused with `sphere-pole-degenerate` (N-401) | 2 |
| Still refused with it before the change | 2 |
| Gained `exact_ok` | 2 |
| Lost `exact_ok` | 0 |
| Exact parts checked | 624 |
| Exact parts whose STEP changed | 0 |

The 2 new exact parts are `3bceb97f2669` (`Billes`) and `90d343ed2b07`
(`Billes_1`), each 8 separate spheres (8 solids, 8 faces). Their exact
volumes are 8 x 4/3 pi r³ for r = 1.125 mm and r = 2.5 mm; the meshes are
1.6 % and 1.3 % smaller because they are faceted, inside each part's chord
volume bound (9.7 % and 7.6 % relative), the tolerance law of ADR-0007,
unchanged here. Every mesh vertex lies within 1e-6 mm of the written
surfaces.

## What this does not show

* OCCT accepting the face is what the metric measures. Other STEP readers
  were not tried.
* A closed sphere face that shares its shell with other faces (a sphere
  touching something at a point) is still refused; no N-401 Dev part
  other than these 2 refuses with this cause.
* Other refused Dev parts were not re-run, so a part refused for another
  reason could move cause; none can lose `exact_ok`, which the identity
  check covers.
* The Dev headline moves only at the next full run; +2 is measured on these
  2 parts only.
