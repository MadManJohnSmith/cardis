# N-428: store-curve seeds for unfitted faces (2026-12-13)

Issue [#854](https://github.com/MadManJohnSmith/catpart-parser/issues/854).
`docs/evidence/data/dyn-127-near-miss-lm-budget.csv` showed that more
Levenberg-Marquardt iterations do not help the near-miss faces. N-428 tries a
different seed instead: the coaxial cylinder and cone pairs that
`curve_index.infer_coaxial_pairs` builds from the part's decoded `33 3X` store
circles (#864), and measures the change on every N-401 Dev part that refused
with `unfitted-faces` plus every part of the near-miss face rows.

**Result: 2 more Dev parts become exact, 0 exact parts are lost.** Only 6 of
the 117 near-miss face groups cross the gate with a store seed, in 3 parts,
and none of those 3 parts becomes exact. The 2 new exact parts gain from face
groups outside the near-miss band. 13 parts now refuse later in the pipeline
or time out instead of refusing at `unfitted-faces`. For the near-miss band
this is mostly a negative result, kept as evidence under ADR-0008.

No tolerance, rule or threshold changed (ADR-0006, ADR-0007). Dev only; no
held-out file was opened (ADR-0005). Nothing under `src/catpart/geometry/`
changed, so there is no Rust parity duty.

## Which band

The issue asks for rows whose `max_2000_80_mm` lies between 1× and 2×
`gate_mm`. Every row of the dyn-127 CSV carries the instrumented
`gate_mm = 0.02`, and no row comes near it (the largest `max_2000_80_mm` is
0.00426 mm; 0 rows lie in 0.02 to 0.04 mm). This note reads the gate as the
metric gate the emitter applies to a fitted face, 1e-3 mm, so the band is
1e-3 < `max_2000_80_mm` ≤ 2e-3 mm: 117 face rows in 30 parts.

## What changed

* New `src/catpart/brep/store_face_fallback.py`,
  `fit_unfitted_from_store(vertices, groups, fitted, circles, *, tol_mm)`.
  It touches only groups the existing fitter left unfitted. For each such
  group it takes a coaxial store pair (cylinder or cone) and accepts:
  * the exact store surface (provenance `decoded`) when every group vertex
    lies on it within `tol_mm`, else
  * a Levenberg-Marquardt fit seeded with that pair's axis and radius
    (`surface_fit.fit_cylinder_group` / `fit_cone_group`) when its residual is
    within `tol_mm`.
  Otherwise the group stays unfitted and the original refusal stands.
* `exact_step_emitter.emit_exact_step` runs the fallback
  (`use_store_faces=True`) and records `store_face_fallback` statistics.
  `emit_exact_step_no_store_faces` is the A/B "before" arm.
* `n448_step_identity.py --before-arm` selects which arm the identity check
  compares against.

## Measurements

Data committed with this note (all under [`data/`](data/)):

* [`n428-store-seed-faces.csv`](data/n428-store-seed-faces.csv): one row per
  near-miss face in the band, with the store seed found, the baseline
  residual, the exact-store and seeded residuals, and whether it crosses the
  gate.
* [`ab-n428-parts.csv`](data/ab-n428-parts.csv): one row per part of the
  population, with its status and cause before and after and the outcome.
* [`n428-identity.csv`](data/n428-identity.csv): the STEP digest of every
  N-401 `exact_ok` part with and without the fallback.
* [`build_n428_csvs.py`](../../scripts/triage/build_n428_csvs.py) builds them
  from the run outputs;
  [`check_n428_csvs.py`](../../scripts/triage/check_n428_csvs.py) re-derives
  every figure below (registered in `checks.toml`).

Commands, run on a 4-core cloud machine at the branch head, with the Dev
corpus at `/home/user/corpus`:

1. **Faces.** [`probe_n428_store_seeds.py`](../../scripts/triage/probe_n428_store_seeds.py)
   rebuilds each band part's face groups and, for each band face, tries the
   store seeds against the baseline fit.
2. **OCCT, Rules 1 to 3.** `exact_step_corpus_run.py --split dev` with a
   249-row manifest of the population (244 N-401 `unfitted-faces` parts plus
   the 5 band parts that refused for another reason), emitter
   `exact_step_emitter:emit_exact_step`, batch size 25, 300 s part cap,
   8 GiB address-space cap.
3. **Causality.** The same runner with
   `exact_step_emitter:emit_exact_step_no_store_faces` on the 15 parts whose
   status or cause changed. All 15 refuse with `unfitted-faces` at current
   code without the fallback, so each change is caused by it.
4. **No losses.** `n448_step_identity.py --before-arm
   emit_exact_step_no_store_faces` on each of the 609 N-401 `exact_ok` parts.

| | Value |
|---|---|
| Band face rows (1e-3 < `max_2000_80_mm` ≤ 2e-3 mm) | 117 in 30 parts |
| Band groups found again | 117 |
| Seed: coaxial cylinder pair | 52 |
| Seed: coaxial cone pair | 21 |
| No store seed (B-spline, sphere, torus, revolution) | 44 |
| Band groups crossing the gate | 6 in 3 parts |
| Population parts | 249 |
| OCCT after: `exact_ok` | 2 |
| Outcome: gained exact | 2 |
| Outcome: moved cause | 13 |
| Outcome: unchanged | 234 |
| Outcome: lost exact | 0 |
| N-401 `exact_ok` parts with identical STEP | 609 of 609 |

The 6 band groups that cross the gate:

* `507fdc4b9286` cylinders 379 and 387: seeded fit 0.000288 mm (baseline
  0.00148 mm).
* `a24fad697156` cylinder 644: seeded fit at machine precision.
* `baf02c0b48fa` cones 89, 118 and 119: the exact store cone, about
  2.1e-6 mm.

The 2 parts that become exact, Rules 1 to 3 passing:
`288303635e4f` (`Bague centrale .CATPart`) and `9a1a46fb6f16`
(`Bague centrale _1.CATPart`). Neither has a face in the band.

The 13 parts that move:

* `edge-spline-exceeded` (8): `0a12298e4d91`, `4bda238f5c80`,
  `b85bbe94d41d`, `b9dfb43cf47f`, `b9f617391933`, `baf02c0b48fa`,
  `dd40e83a7d30`, `e7c7218ad937`.
* `corner-refit-shift-exceeded` (2): `38e7359df7a8`, `4f3ac4728a38`.
* `corner-refit-residual-exceeded` (1): `2ec1f479a35e`.
* timeout at the 300 s cap (2): `64d646b1dbf7` (204 s before) and
  `f4a5df2adceb` (261 s before). The fallback adds enough work to push both
  past the cap. Neither was exact before.

## Why the band barely moves

73 of the 117 band faces have a coaxial store pair, yet only 6 cross. For
the other 67, the exact store surface misses the group's vertices by more
than the gate (by 1e-2 mm or more for 50 of the 65 with an exact candidate),
and the seeded fit lands within 1e-6 mm of the unseeded residual for 65 of
them (the largest change is 1.4e-4 mm, still above the gate). The seed is not the limit: the face's vertex
group itself does not lie on one analytic surface within 1e-3 mm, which
matches dyn-127's finding that the residual does not move with the budget.
The remaining 44 faces have no analytic store seed at all.

## What this does not show

* The Dev headline stays at 609 of 1,381 until the next full run. Only
  population parts can change, the 609 exact parts are byte-identical, and 2
  parts gain, so the next full run should read 611 (44.24%) unless a part
  that timed out or lost its worker in N-401 behaves differently.
* The 2 new timeouts are a cost: if the part cap rises later they may finish
  either way.
* Nothing here measures held-out parts.
