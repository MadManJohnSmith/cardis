# Analytic face records from cadmpeg-codec-catia (2026-12-15)

No issue: the owner asked for this change directly. It ports the analytic
face records that cadmpeg-codec-catia decodes (its §5.8 records: cylinder,
cone, sphere and torus, with their parameters stored in the file) and uses
them where the mesh fit leaves a curved face unfitted or fits it as the
wrong kind. cadmpeg-codec-catia and catpart-parser are both Apache-2.0, and this
note credits it as the source of the record layout.

**Result: on the 243 N-401 Dev parts that are not exact and carry these
records, 16 more parts become exact (13 to 29), 0 are lost; on 535 parts,
every one of the 502 STEP files main writes is byte-identical.**

This changes the corner residual limit of ADR-0007 (see "Corner envelope"
below). The ADR is frozen, so its text is unchanged here; the owner decides
whether the change needs its own ADR. Dev only; no held-out file was
opened (ADR-0005). Nothing under `src/catpart/geometry/` changed, so there
is no Rust parity duty.

## Records

`tag:u32le <prebyte> 00 33 <kind>`, then the parameters as big-endian
float32, then little-endian bounds and a sense byte. Kinds: `0x33`
cylinder, `0x34` cone, `0x35` sphere, `0x38` torus (`0x32`, the plane, is
not decoded). The "33 33 mid-ring" and "33 38 conic" byte patterns in
`curves.py` are these cylinder and torus records.

## What changed

* `src/catpart/brep/analytic_records.py` (new): `iter_analytic_records`
  decodes the records into `AnalyticRecord`.
* `src/catpart/brep/analytic_face_fallback.py` (new):
  * `fit_unfitted_from_records`: a face group the fitter left unfitted
    takes the record surface whose residual over the group's vertices is
    within the fit tolerance (best residual wins; one record per face).
  * `upgrade_fitted_from_records`: a fitted cylinder, cone, sphere or torus
    is replaced by a matching record. Planes, decoded surfaces and
    B-spline surfaces are kept.
* `scripts/triage/exact_step_emitter.py`:
  * the fill runs after the N-428 store fallback, before the reindex;
  * when the render refuses and the part has records, the emitter upgrades
    the fitted curved faces, re-renders once and keeps the retry only if it
    does not refuse (`analytic_record_retry` in the metadata);
  * `use_analytic_records` (default on); A/B arms
    `emit_exact_step_no_analytic_records` and
    `emit_exact_step_before_cadmpeg_port` (no records and the bare
    corner envelope, i.e. main).
* `src/catpart/brep/exact_solid.py`: see "Corner envelope"; switch
  `CORNER_FIT_ENVELOPE_ROUNDING` (default on).
* `scripts/triage/n448_step_identity.py`: `--before-arm` accepts both arms.
* `scripts/triage/step_digest_run.py` (new): STEP digests of a manifest
  with a given checkout's emitter, for the base-vs-branch identity check.
* Tests: `tests/test_analytic_records.py` (new, 20 cases: decoding, the
  fill, the upgrade, and what each keeps), one corner test in
  `tests/test_exact_solid_corner_refit.py`.

## Corner envelope

ADR-0007 accepts a corner refit residual up to
`max(1e-8 mm, 32 * eps * |p|, 1 * float32 ULP(|p|), max incident max_mm)`.
With the records filling the last unfitted faces, 9 parts stopped at
`corner-refit-shift-exceeded` with a seed residual 1.4e-17 to 1.1e-15 mm
**above** the `max_mm` of its fitted cylinder or torus: the fitter measured
`max_mm` at that very vertex, and re-evaluating the distance lands a few
double ulps higher. The change adds the same float64 arithmetic floor to
the envelope term:

`max(1e-8 mm, 32 * eps * |p|, 1 * float32 ULP(|p|), max incident max_mm + 32 * eps * |p|)`

so a seed on its own declared envelope is kept. The shift limit (2e-3 mm)
is unchanged. Off (`CORNER_FIT_ENVELOPE_ROUNDING = False`) restores the
ADR-0007 formula.

## Measurements

Data committed with this note (under [`data/`](data/)):

* [`ab-cadmpeg-records-parts.csv`](data/ab-cadmpeg-records-parts.csv): one
  row per part of the 243, status and cause before and after, Rules 1 to 3
  after, emit time both ways, outcome.
* [`cadmpeg-records-identity.csv`](data/cadmpeg-records-identity.csv): STEP
  digest and refusal on main and on the branch for 535 Dev parts.
* [`build_cadmpeg_records_csvs.py`](../../scripts/triage/build_cadmpeg_records_csvs.py)
  builds them from the run outputs;
  [`check_cadmpeg_records_csvs.py`](../../scripts/triage/check_cadmpeg_records_csvs.py)
  re-derives every figure below (registered in `checks.toml`).

Run locally on a 4-core cloud machine (not the Build VM), on the 1,098 Dev
parts reachable from it (283 Dev parts sit in Git LFS repos it could not
download), with main at `1fd5a0b`:

1. **Cohort.** The N-401 Dev parts that are not `exact_ok` and for which
   `iter_analytic_records` returns at least one record: 243 parts.
2. **A/B.** `exact_step_corpus_run.py --split dev` on those 243, emitter
   `exact_step_emitter:emit_exact_step` (after) and
   `exact_step_emitter:emit_exact_step_before_cadmpeg_port` (before),
   batch 25, 300 s part cap, each arm in two shards (manifest rows 0 to 149
   and 150 to 242) run side by side.
3. **Identity.** `step_digest_run.py` over 535 Dev parts (the 501 N-401
   `exact_ok` parts reachable here, which is all of them outside LFS, plus
   34 other Dev parts that stop at the corner or edge stage), once with `--checkout` at main `1fd5a0b` and once at the
   branch.

| Figure | Value |
| --- | --- |
| Cohort parts | 243 |
| `exact_ok` before / after | 13 / 29 |
| `validation_failed` before / after | 22 / 30 |
| `emitter_refused` before / after | 204 / 179 |
| `error` (timeouts) before / after | 4 / 5 |
| Gained `exact_ok` | 16 |
| Lost `exact_ok` | 0 |
| Moved cause, still not exact | 37 |
| Identity parts | 535 |
| STEP written by main | 502 |
| Of those, changed on the branch | 0 |
| Newly written on the branch | 2 |
| Refusal moved on the branch | 19 |
| Emit time over the 243, before / after | 4,171 s / 4,696 s |

The 16 gains: 4 from the fill alone (`SP02_BETA_POINTE` and three copies of
`Connector_M`), 11 from the retry (two `TUBE_BENDABLE`, `PN-06122000-0836`,
`Alpha_Support_Cage`, `SP02_APLPHA5_PASDIDEEDENOM`,
`SP02_ALPHA_AF_BLOC_BAGUE0`, `SP02_BETA5_SEPA2_PALQUE-RETENUE`,
`Z03000-D10-M0013`, `510.023 A`, `510.024 A`, `550.001 A`) and 1 from the
corner envelope (`Maintien_Piles`).

Of the 2 parts newly written in the identity set, `Maintien_Piles` is one
of the gains; `BracketMidVer3` (not in the cohort) now writes a STEP that
fails Rule 3 only, by volume: relative error 1.0068e-6 against a 1e-6
tolerance, every vertex within 4.3e-5 mm (one runner pass, same settings).

## Costs

* 8 parts that the emitter refused now write a STEP that OCCT rejects:
  `ALPHA_SEPA_MAIN` (Rule 1), `Bague_Para_2_etage-2` (Rule 3), and 6 with
  `BRepCheck_InvalidWire` or `BRepCheck_SelfIntersectingWire`
  (`Moule_retrein`, two `Bague exeterieur`, `Beta_Fixation_Cage_Para`,
  `TUB_2009892f_5c0c_46030093_573c0`, `SP02_BETA_SEPA_PRINCIPALE`).
  The metric counts both as not exact, but a written invalid solid is a
  different failure from a named refusal.
* `SP02_BETA_Cage_Parachute` moved from `corner-refit-shift-exceeded` to the
  300 s timeout. Its retry renders the part a second time; with six runs
  sharing 4 cores the cap is tighter than on an idle machine.
* Emit time over the 243 rises by 13 % (the second render of the retry);
  over the 535 identity parts, 594 s to 794 s.

## What this does not show

* Dev only, and only the 1,098 Dev parts reachable here. The 283 LFS parts
  (108 of them N-401 `exact_ok`) were not run, so the identity check covers
  502 of the exact parts, not all of them.
* Refused Dev parts without records were not re-run. With no records the
  fill and the retry do nothing; only the corner envelope can touch them,
  and only by letting a refit that was refused go through.
* What still fails in the cohort: SMD lead micro-cylinders (radius about
  5 µm) with no matching record, four near-identical fitted planes at one
  `SOD-123` vertex (`corner-refit-degenerate`), and a spindle torus in
  `Pointe-Coiffe`, refused on purpose (`torus-spindle-degenerate`).
* OCCT accepting a face is what the metric measures; other STEP readers
  were not tried.
* The Dev headline moves only at the next full run.

## Addendum (2026-12-17): port removed by owner decision

The `cadmpeg-codec-catia` port was removed on 2026-12-17 by owner decision,
so that the repository holds only original code ahead of dual-licensing.
Removed: `src/catpart/brep/analytic_records.py`,
`src/catpart/brep/analytic_face_fallback.py`, `tests/test_analytic_records.py`,
and the emitter hooks in `scripts/triage/exact_step_emitter.py` (the
`use_analytic_records` switch, the unfitted-group fill, the render retry, and
the A/B arms `emit_exact_step_no_analytic_records` and
`emit_exact_step_before_cadmpeg_port`, also dropped from
`scripts/triage/n448_step_identity.py`).

Kept: the corner fit envelope change (`CORNER_FIT_ENVELOPE_ROUNDING` in
`src/catpart/brep/exact_solid.py`, with `tests/test_exact_solid_corner_refit.py`
and ADR-0011), which is original code. The two CSVs above, their builder and
their corpus-free checker stay as the historical record of the measurement;
the builder's inputs named the removed A/B arm and can no longer be
regenerated from this tree. The exact gains this note measured came from the
fill and the retry as well as the envelope, so they should not be read as
holding after the removal; nothing was re-measured here.
