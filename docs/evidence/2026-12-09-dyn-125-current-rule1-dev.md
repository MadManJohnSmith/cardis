# dyn-125: full Dev exact STEP under the current Rule 1 contract (2026-12-09)

Full-`dev` measurement of the pre-registered exact-SOLID metric
([plan §1](../agents/archive/exact-step-coding-plan-2026-12-06.md)) after the
dyn-121 Rule 1 eligibility correction ([#189](https://github.com/MadManJohnSmith/catpart-parser/pull/189))
and the dyn-123 signed-volume fix ([#188](https://github.com/MadManJohnSmith/catpart-parser/pull/188)),
with the applied Rule 3 volume tolerance now persisted per row.

Measured source: `main` at **ced22e2** plus this branch's additive
instrumentation. The run spans three segments on the same
runner/validator/emitter source: rows 1-980 at `153e6eb`, rows 981-1196
at `fa4e667`, and rows 1197-1381 at `fa4e667`. The final HEAD is recorded
in the run-config CSV's `source_sha`; the segment list is
`source_segments`.

Data committed with this note:

* [`dyn-125-dev-parts.csv`](data/dyn-125-dev-parts.csv) -- one row per
  `dev` part (1,381 rows): status, primary cause, OCCT statuses, solid and
  face counts, the emitter-declared surface and provenance mix, volume /
  mesh-volume / relative error / max vertex distance / **applied volume
  tolerance**, timings, RSS, refusal, `magic_ok`, the wave-5 status/cause
  cells and the payload path.
* [`dyn-125-dev-taxonomy.csv`](data/dyn-125-dev-taxonomy.csv) --
  `status,primary_cause,count,pct,sample_part_ids`, recomputed from the
  parts.
* [`dyn-125-dev-summary.csv`](data/dyn-125-dev-summary.csv) -- the
  denominator table with the wave-5 comparison cells and an explicit
  observational-only comparability cell.
* [`dyn-125-vs-wave5.csv`](data/dyn-125-vs-wave5.csv) -- one row per part
  with the wave-5 and dyn-125 status/cause and the movement label.
* [`dyn-125-volume-strata.csv`](data/dyn-125-volume-strata.csv) -- the
  recorded Rule 3 relative-volume-error strata over the exact rows.
* [`dyn-125-run-config.csv`](data/dyn-125-run-config.csv) -- run
  provenance: source SHA and segments, argv, emitter and validator mode,
  OCP version, manifest and JSONL hashes, batch/timeout/resume, resumed
  rows, memory cap, lock, timestamps, wall, RSS max, tolerance source and
  reconstructability, and payload-identity verification.
* [`scripts/triage/build_exact_step_dyn125_csvs.py`](../../scripts/triage/build_exact_step_dyn125_csvs.py)
  -- deterministic builder from the runtime JSONL.
* [`scripts/triage/check_exact_step_dyn125_csvs.py`](../../scripts/triage/check_exact_step_dyn125_csvs.py)
  (`--selftest`, `--summary`); the CI-safe test is
  [`tests/test_exact_step_dyn125_csvs.py`](../../tests/test_exact_step_dyn125_csvs.py),
  and the checker is wired into `scripts/check.sh`.
* [`scripts/triage/run_exact_step_dyn125_dev.py`](../../scripts/triage/run_exact_step_dyn125_dev.py)
  -- the preflight/launch wrapper for future dyn-125 runs
  ([preflight note](dyn-125-preflight.md)).

Every figure below is a cell or arithmetic over those committed CSVs;
`check_exact_step_dyn125_csvs.py --summary` prints the same numbers.

## Run contract

* `--split dev --manifest manifests/corpus-manifest.csv`: all 1,381
  `dev` `kind=part` rows, including the four `magic_ok=no` rows, the 29
  census export errors and every refusal/error in the denominator.
* `--batch-size 25 --part-timeout-s 300 --resume`, one process under
  `/tmp/catpart-corpus-run.lock`, `ulimit -Sv 8388608` (8 GiB).
* `--emitter exact_step_emitter:emit_exact_step` -- a tuple emitter
  returning the export plus vertices and triangles, so Rule 3 is
  measured on every `exact_ok`.
* The validator resolved to
  `exact_step_validate.validate_exact_step` with
  `catpart.brep.exact_types` importable; the runner's weaker fallback
  metric was **not** used (`fallback_used=no`).
* OCP 8.0.1.1 at `~/.local/share/catpart-occ/bin/python`.

`exact_ok` means Rule 1 **and** Rule 2 **and** Rule 3 **and** no refusal.
Rule 2's gate is at least one valid solid, not exactly one. The surface
and provenance counts are the emitter's declaration, not a re-analysis
of the emitted STEP.

## Resume provenance and payload identity

The run resumed 1,196 rows written earlier in this same instrumented run
family (not a legacy uninstrumented attempt). The strict resume validator
passed on the 1,196-row prefix and on the complete 1,381-row JSONL, and
all 1,381 corpus payloads match their manifest `size_bytes` and
`sha256`. The multi-segment `run.log` was not 1:1 checkable after the
restarts, which is recorded rather than smoothed over.

## Headline result

| population | dyn-125 exact-valid | denominator | rate | wave 5 | wave-5 rate | delta |
|---|---:|---:|---:|---:|---:|---:|
| all `dev` parts | 530 | 1,381 | 38.3780% | 502 | 36.3505% | +28 |
| census closed-shell population | 525 | 992 | 52.9234% | 499 | 50.3024% | +26 |
| 477-part pilot slice | 441 | 477 | 92.4528% | 425 | 89.0985% | +16 |
| band `planar_only` | 88 | 92 | 95.6522% | 87 | 94.5652% | +1 |
| band `planar_cyl` | 353 | 385 | 91.6883% | 338 | 87.7922% | +15 |
| band `unfit_with_bspline_bytes` | 3 | 206 | 1.4563% | 3 | 1.4563% | 0 |
| band `unfit_other` | 81 | 309 | 26.2136% | 71 | 22.9773% | +10 |
| unclassified, decoded ok, no closed shell | 5 | 360 | 1.3889% | 3 | 0.8333% | +2 |
| unclassified, census export error | 0 | 29 | 0.0000% | 0 | 0.0000% | 0 |
| open-shell rescue candidates | 2 | 68 | 2.9412% | 2 | 2.9412% | 0 |
| `magic_ok=no` (kept in the denominator) | 0 | 4 | 0.0000% | 0 | 0.0000% | 0 |

The all-Dev result is **530 / 1,381 (38.3780%)**; the census closed-shell
population is **525 / 992 (52.9234%)** and the pilot slice is
**441 / 477 (92.4528%)**.

The wave-5 column is a **historical observation, not a causal delta**.
Wave 5 predates the dyn-121 Rule 1 boundary, so a part can move for
reasons this run cannot separate. The dyn-123 signed-volume fix should
not change this runner: it supplies an explicitly signed mesh volume, so
no count impact is claimed for it. Movement is recorded without
attribution: 502 retained exact, 28 gained, 0 lost, 851 still failing.

## Rule 3 volume tolerance

`volume_tol_rel` is the tolerance the authoritative validator actually
applied: `1e-6` for all-PLANE solids, otherwise the chord tolerance
passed by the runner. It is now a field of `SolidValidation`, carried
through `to_dict`/`from_dict` and the runner JSONL, so each exact row's
recorded relative volume error can be checked against it. All 530 exact
rows satisfy `rel_volume_err <= volume_tol_rel` and
`max_vertex_dist_mm <= 1e-3`.

Of the 530 exact rows, 88 are all-planar (all with the 1e-6 tolerance)
and 442 are curved (smallest applied tolerance 1e-4). The recorded
relative volume error is at most 1e-6 for 120 rows, in (1e-6, 1e-4] for
75, in (1e-4, 1e-3] for 160, in (1e-3, 1e-2] for 125, in (1e-2, 1e-1] for
47, and above 1e-1 for 3 (max 0.110721). The largest applied tolerance on
an exact row is 8.617412. This is **not** tight volume agreement: a pass
means the row is within its own per-part chord tolerance, and that
tolerance can be loose for coarsely tessellated curved parts.

## Census/fidelity bands are not the whole manifest

The cp-03 ceiling partitions only the 992 parts with at least one closed
manifold shell (92 `planar_only`, 385 `planar_cyl`, 206
`unfit_with_bspline_bytes`, 309 `unfit_other`). It does not classify all
1,381 parts: 360 rows decode ok with no closed shell, and 29 rows are
census export errors. The summary keeps those separate rather than
folding them into one `no_closed_shell` bucket, and it does not claim
that 992 + 389 is a status partition. This is the census/fidelity-band
source, not the format-law H1.

## Classifications

The taxonomy CSV is the full cause table. The largest non-exact classes
are `emitter_refused,no-closed-shell` (311), `emitter_refused,
unfitted-faces` (298) and `emitter_refused,edge-spline-exceeded` (134).
It also records 12 `validation_failed,BRepCheck_CheckFail`, 12
`validation_failed,rule3`, 7 `validation_failed,rule1`, 2
`validation_failed,rule2`, and 5 `error,timeout` rows (300 s emitter
timeouts).

## Limits

* This is the whole-Dev exact-solid track. It says nothing about CATIA
  face fidelity: **TR-1700 / Issue #83 was not rerun**. The committed
  historical verdict (0/9 STEP files over 50% matched faces, strict and
  half-cylinder) remains historical, and the target is at least 5/9.
* Held-out v1 was not opened; held-out v2 was never touched.
* No STEP is retained per part: the emitted STEP and its tolerance
  annotation live only in the runner's temporary directory. Tolerance is
  persisted in the row, but the STEP itself cannot be replayed from
  committed artifacts.
* The wave-5 comparison is observational only.
* No CATIA binaries, emitted STEP files, raw OCCT files or input
  payloads are committed.
* Wave-5 and earlier CSVs are left intact; this family has its own names.

## Reproduction

The completed instrumented continuation was independently preflight-checked
after the corpus process exited. The wrapper verified all selected payloads,
the complete JSONL prefix and persisted tolerances, the authoritative
validator/emitter, OCP version and selftests, then invoked the runner in resume
mode against the already-complete 1,381-row JSONL. That invocation was a
verified no-op; the preflight record is
`~/.local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev-r2/preflight-invocations.jsonl`.

Use the preflight wrapper for future runs
([preflight note](dyn-125-preflight.md)); the historical command is in the
run-config CSV's `argv` cell. To rebuild and check the committed family:

```sh
.venv/bin/python scripts/triage/build_exact_step_dyn125_csvs.py \
  --jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-125-current-rule1-dev-r2/dev-parts.jsonl
.venv/bin/python scripts/triage/check_exact_step_dyn125_csvs.py --summary
```
