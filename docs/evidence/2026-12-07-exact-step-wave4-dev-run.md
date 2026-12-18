# Wave-4 exact STEP run on the full `dev` split (cp-07e, 2026-12-07)

First measured run of the pre-registered exact-SOLID metric
([plan §1](../agents/archive/exact-step-coding-plan-2026-12-06.md)) over the
**whole `dev` split**, after cp-07a (cylinders + analytic curves), dyn-02
(surface-fit speedup), dyn-18 (truncated-SVD corner refit, pilot
266 → 363 of 477), dyn-07 (boundary weld, merged but deliberately not
wired here), dyn-09 (emitter adapter) and cp-07b (`--part-timeout-s`).
Before wave 3 the repo stood at **0 / 1,436** exact STEP solids; the
wave-3 pilot measured 266/477 and dyn-18 363/477 on the 477-part
ceiling slice.

Data committed with this note:

* [`exact-step-wave4-dev-parts.csv`](data/exact-step-wave4-dev-parts.csv)
  — one row per `dev` part (1,381 rows): H1 ceiling band, status,
  primary cause, OCCT statuses, face/provenance counts, timings,
  refusal, and the wave-3 / dyn-18 comparison cells.
* [`exact-step-wave4-dev-taxonomy.csv`](data/exact-step-wave4-dev-taxonomy.csv)
  — `status,primary_cause,count,pct,sample_part_ids`, produced from the
  same runner JSONL (the committed file is byte-identical to the
  runner's raw taxonomy after sorting).
* [`exact-step-wave4-dev-summary.csv`](data/exact-step-wave4-dev-summary.csv)
  — the explicit denominator table.
* [`scripts/triage/build_exact_step_wave4_csvs.py`](../../scripts/triage/build_exact_step_wave4_csvs.py)
  — deterministic builder from the runtime JSONL.
* [`scripts/triage/check_exact_step_wave4_csvs.py`](../../scripts/triage/check_exact_step_wave4_csvs.py)
  (`--selftest`, `--summary`) and
  [`tests/test_exact_step_wave4_csvs.py`](../../tests/test_exact_step_wave4_csvs.py)
  — hygiene/arithmetic check, CI-safe.

The H1 band cells come from the committed
[`exact-step-h1-ceiling.csv`](data/exact-step-h1-ceiling.csv); the
per-part band is joined from the cp-03 runtime census that generated
that CSV (the same procedure as the wave-3 pilot). The pilot comparison
cells come from
[`exact-step-wave3-pilot-parts.csv`](data/exact-step-wave3-pilot-parts.csv)
and
[`corner-refit-before-after.csv`](data/corner-refit-before-after.csv).
Every figure below is a cell or arithmetic over those committed CSVs;
`check_exact_step_wave4_csvs.py --summary` prints the identical numbers.

## Scope and split hygiene

Only `--split dev` was opened: all 1,381 `dev` `kind=part` rows of
`manifests/corpus-manifest.csv`, including the 29 parts whose cp-03 H1
census export failed. Held-out v1 was not opened; held-out v2 was never
touched (the runner refuses those paths structurally).

The run was the documented runner with the production emitter:

```bash
ulimit -Sv 8388608
flock /tmp/catpart-corpus-run.lock env PYTHONPATH=scripts/triage CARGO_BUILD_JOBS=2 \
  .venv/bin/python scripts/triage/exact_step_corpus_run.py \
  --split dev --manifest manifests/corpus-manifest.csv \
  --corpus-root /home/alan/dev/catpart-corpus \
  --batch-size 25 --part-timeout-s 300 --resume \
  --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/cp-07e/dev-parts.jsonl \
  --taxonomy-csv ~/.local/state/catpart-parser/coding-plan/runs/cp-07e/dev-taxonomy-raw.csv \
  --summary-json ~/.local/state/catpart-parser/coding-plan/runs/cp-07e/dev-summary.json \
  --emitter exact_step_emitter:emit_exact_step \
  --occ-python ~/.local/share/catpart-occ/bin/python
```

`systemd-run --user` has no scope bus on this host (the same deviation
the dyn-18 note recorded), so the mandated `MemoryMax=8G` scope was
replaced by the shell `ulimit -Sv 8388608`; the run stayed far below
that. JSONL was flushed per part and `--resume` was ready; the runtime
JSONL, raw taxonomy and runner summary are under
`~/.local/state/catpart-parser/coding-plan/runs/cp-07e/` and are **not**
committed. CATIA binaries and generated STEP files are not committed.

## Headline figures by denominator

The same exact-valid count is a different percentage depending on the
denominator. The all-dev figure is the headline requested by the plan;
the 992 and 477 figures are the pre-registered populations.

| population | exact-valid | denominator | rate |
|---|---:|---:|---:|
| all `dev` parts | 409 | 1,381 | 29.6162% |
| `dev` parts with ≥1 closed manifold shell (H1 `dev_total`) | 409 | 992 | 41.2298% |
| 477-part planar-ceiling pilot slice | 407 | 477 | 85.3249% |
| band `planar_only` | 87 | 92 | 94.5652% |
| band `planar_cyl` | 320 | 385 | 83.1169% |
| band `unfit_with_bspline_bytes` | 0 | 206 | 0.0000% |
| band `unfit_other` | 2 | 309 | 0.6472% |
| band `no_closed_shell` | 0 | 389 | 0.0000% |
| open-shell rescue candidates (H1 rescued) | 1 | 68 | 1.4706% |
| H1 export errors (subset of `no_closed_shell`) | 0 | 29 | 0.0000% |

The all-dev rate is not comparable to the pilot rate without the
denominator: the 477 ceiling parts pass at 85.32%, but the other 904
`dev` parts contribute only 2 exact parts. Of those 904, 515 are
closed-shell `unfit_*` parts (2 exact) and 389 have no closed shell
(0 exact). The 409 exact parts are therefore 407 pilot parts plus the
two `unfit_other` copies of `Deck_TStf_005.1.CATPart`
(`1b1e69cd51e0…`, `c23930b67647…`). All 409 exact parts lie inside the
992 closed-shell population; no part outside it emitted a closed solid.

The 68 open-shell rescue candidates are spread across the four bands
(4 `planar_only`, 9 `planar_cyl`, 41 `unfit_with_bspline_bytes`,
14 `unfit_other` per the committed H1 row); only 1 of the 68 is
exact-valid. The rest fail as 52 `unfitted-faces`, 11 `rule3`,
2 `edge-spline-exceeded` and 2 `corner-refit-shift-exceeded`.

## Comparison with the pilot (parts that moved)

| snapshot | exact-valid | denominator | rate |
|---|---:|---:|---:|
| wave-3 pilot (cp-07c) | 266 | 477 | 55.7652% |
| after dyn-18 corner refit | 363 | 477 | 76.1006% |
| this run, current `main` | 407 | 477 | 85.3249% |

Against wave 3: **+141 gained, 0 lost** (every wave-3 `exact_ok` row is
still `exact_ok`). Against the dyn-18 snapshot: **+46 gained, 2 lost**
(net +44). The 46 gains were 32 parts dyn-18 recorded as
`edge-spline-exceeded`, 13 as `BRepCheck_CheckFail` and 1 as `rule3`.
The 2 losses were dyn-18 `exact_ok` rows that now refuse
`edge-spline-exceeded`:

* `55ca53b026bfffa3102f50f0986ab448d64498d1bb02728e7557b219a10eb2ff`
* `8eb6ba9a993a7a39c22088e843836205500d02ac475b299d59482b8c54902f5a`

This is a cross-snapshot comparison, not a controlled A/B: the current
`main` includes later merges than the dyn-18 measurement (notably the
dyn-09 emitter face-key adapter). **No threshold, tolerance, taxonomy
label or metric was changed in this run**; the two losses are recorded
as-is.

The 70 remaining pilot-slice failures split as 28
`edge-spline-exceeded`, 11 `rule3`, 11
`corner-refit-shift-exceeded`, 10 `BRepCheck_CheckFail`, 5
`BRepCheck_UnorientableShape`, 2 `shell-non-manifold`, 2 `worker` and
1 `BRepCheck_FreeEdge`. The 92 `planar_only` parts are 87/92 exact; the
5 failures are 3 `rule3` (max vertex distances 0.10–67.0 mm, relative
volume errors 0.48–0.97) and 2 `corner-refit-shift-exceeded`
(`346091a9dfba…`, `5cf386c5c471…`). The `planar_cyl` band is 320/385.

## Top rejection causes

The committed taxonomy has 21 rejection rows (22 including `exact_ok`)
over the 972 non-exact parts. The 15 largest raw causes, with the first
committed sample id, are:

| # | status | primary cause (truncated) | count | pct of 1,381 | sample part id |
|---:|---|---|---:|---:|---|
| 1 | `emitter_refused` | `unfitted-faces` | 478 | 34.6126% | `0032f87d64e1…` |
| 2 | `emitter_refused` | `no-closed-shell` | 359 | 25.9957% | `00198dd9de8c…` |
| 3 | `emitter_refused` | `edge-spline-exceeded` | 32 | 2.3172% | `0018baa84f3b…` |
| 4 | `emitter_refused` | `corner-refit-shift-exceeded` | 23 | 1.6655% | `18ad2b498a39…` |
| 5 | `validation_failed` | `BRepCheck_CheckFail` | 22 | 1.5930% | `02ee15440279…` |
| 6 | `emitter_refused` | `export-failed: … missing-geometry-store …` | 19 | 1.3758% | `1d1dfa2ab283…` |
| 7 | `validation_failed` | `BRepCheck_UnorientableShape` | 12 | 0.8689% | `0c2902c77f4a…` |
| 8 | `validation_failed` | `rule3` | 11 | 0.7965% | `2ae2751fc4ed…` |
| 9 | `emitter_refused` | `export-failed: … empty-geometry-store …` | 2 | 0.1448% | `3a6238219bc6…` |
| 10 | `emitter_refused` | `shell-non-manifold` | 2 | 0.1448% | `466dd6e51017…` |
| 11 | `validation_failed` | `worker` | 2 | 0.1448% | `b00df314a597…` |
| 12 | `emitter_refused` | `export-failed: … empty-geometry-store …` | 1 | 0.0724% | `731c6b5f3f20…` |
| 13 | `emitter_refused` | `export-failed: … empty-geometry-store …` | 1 | 0.0724% | `d4115ad2bdeb…` |
| 14 | `emitter_refused` | `export-failed: … empty-geometry-store …` | 1 | 0.0724% | `67b37d06c40d…` |
| 15 | `emitter_refused` | `export-failed: … empty-geometry-store …` | 1 | 0.0724% | `540d2d33d9e9…` |

Labels are shortened in the prose table; the full literals (including
the per-part store body/pool counts that make the `export-failed` rows
distinct) are cells of
[`exact-step-wave4-dev-taxonomy.csv`](data/exact-step-wave4-dev-taxonomy.csv).
The 29 `export-failed:*` rows collapse to one decoder-coverage family.

## Which cause families dominate the non-exact parts

Grouping the raw labels to the runner label prefix gives a clean
ranking over the 972 non-exact parts. “Upper bound” is the count of
parts in that family: the most a fix could add **if every part with that
primary cause became exact and nothing else failed**. The bounds are
not additive (a fixed part can expose the next failure), and several
families need different subsystems.

| cause family | non-exact | share of 972 | upper bound | of all 1,381 | what it needs |
|---|---:|---:|---:|---:|---|
| `unfitted-faces` | 478 | 49.1770% | +478 | 34.6126% | quadric/B-spline surface support; all 478 are the non-pilot closed-shell `unfit_*` parts |
| `no-closed-shell` | 359 | 36.9342% | +359 | 25.9957% | boundary weld / closed-component rescue (dyn-07 is merged but **not wired** here) |
| `BRepCheck_*` (OCCT rule 2) | 35 | 3.6008% | +35 | 2.5344% | topology defects: 22 `CheckFail`, 12 `UnorientableShape`, 1 `FreeEdge` |
| `edge-spline-exceeded` | 32 | 3.2922% | +32 | 2.3172% | S1∩S2 edge-curve fit |
| `export-failed:*` | 29 | 2.9835% | +29 | 2.0999% | decoder coverage (all 29 are the H1 export errors) |
| `corner-refit-*` | 23 | 2.3663% | +23 | 1.6655% | real displacement mismatches (all `corner-refit-shift-exceeded`) |
| `rule3` | 11 | 1.1317% | +11 | 0.7965% | fidelity, not threshold tuning |
| `shell-non-manifold` | 2 | 0.2058% | +2 | 0.1448% | topology |
| `worker` | 2 | 0.2058% | +2 | 0.1448% | 60 s OCCT worker timeouts |
| `timeout` | 1 | 0.1029% | +1 | 0.0724% | 300 s emitter cap on a 190 MB part |

The two dominant families are structural, not tolerance problems:
`unfitted-faces` (478) is the emitter's `PLANE`/`CYLINDRICAL_SURFACE`
limit on the 515 closed-shell `unfit_*` parts, and `no-closed-shell`
(359) is the unwired boundary-weld rescue. Together they are 837 of 972
non-exact parts (86.11%). The largest *fixable-by-refit* family is
`BRepCheck_*` (35), followed by `edge-spline-exceeded` (32) and
`corner-refit-shift-exceeded` (23); `rule3` (11) is the only family that
is a fidelity mismatch rather than a refusal.

## Runtime

Per-part timings from the committed parts CSV (nearest-rank p95):

| metric | n | median | p95 | max |
|---|---:|---:|---:|---:|
| emit | 1,381 | 171.383 ms | 6,796.552 ms | 300,000.108 ms |
| validate | 457 | 78.045 ms | 4,849.076 ms | 60,221.458 ms |

Only 457 parts reached OCCT validation; the other 924 were emitter
refusals (923) or the one emitter timeout. The 300 s max is the runner's
per-part emitter cap, hit once: `13bb5c0c4961…` (`LedStrips_Smooth`,
190 MB, classified `no_closed_shell`). Excluding that row, the slowest
emission was 136,056.182 ms (`ae85fae7b1e6…`, `no-closed-shell`),
followed by 89.1 s, 72.8 s, 65.9 s and 60.9 s. The validation max is the
cp-00 worker's 60 s per-item timeout, hit by the two `worker` rows
(`b00df314a597…`, `f8b23586a2d0…`); the worker restart is recorded as a
validation failure, not an emitter failure. In total: **1 emitter
timeout (300 s) and 2 worker timeouts (60 s)**, all recorded as
failures and not retried.

## Honest negatives and what is not measured

* The all-dev headline is **409/1,381 (29.62%)**, not the pilot's
  85.32%. The 477 ceiling slice is the pre-registered pilot population;
  the remaining 904 parts are mostly out of the current emitter's
  surface set or have no closed shell.
* `unfit_with_bspline_bytes` is **0/206** and `unfit_other` **2/309**:
  the emitter supports `PLANE` and `CYLINDRICAL_SURFACE` only. This run
  does not measure cp-05/cp-08 quadrics or decoded B-spline surfaces.
* `no_closed_shell` is **0/389** (including all 29 H1 export errors).
  dyn-07 is merged but not wired into the emitter, so the 68 open-shell
  rescue candidates yield only **1/68** exact; this ticket deliberately
  does not wire it.
* The 48 `validation_failed` parts are real OCCT rule-2/rule-3
  failures, not threshold artifacts. Three `planar_only` parts still
  show relative volume errors 0.48–0.97 and vertex distances 0.10–67.0
  mm; they are recorded as failures.
* The 141 wave-3 gains include the dyn-18 corner fix; the 46 dyn-18
  gains and 2 losses are a cross-snapshot delta on the later `main`,
  not a controlled A/B. No tolerance was tuned in this run.
* Held-out v1 and held-out v2 are **not** measured here; held-out v2
  was never opened. The 1,436-part metric population is not claimed.
* `worker` (2) and `timeout` (1) are harness limits, not geometry
  results; they are counted as non-exact.

## Reproduction

```bash
# Regenerate the three CSVs from the (uncommitted) runtime JSONL:
.venv/bin/python scripts/triage/build_exact_step_wave4_csvs.py \
  --jsonl ~/.local/state/catpart-parser/coding-plan/runs/cp-07e/dev-parts.jsonl

python scripts/triage/check_exact_step_wave4_csvs.py --selftest
python scripts/triage/check_exact_step_wave4_csvs.py --summary
python scripts/triage/check_exact_step_wave4_csvs.py
.venv/bin/pytest tests/test_exact_step_wave4_csvs.py -q
```

`--summary` prints the denominator table, status split, pilot movement,
runtime statistics, top rejection causes and cause-family ranking above.

## State

The first full-`dev` exact-STEP measurement under the pre-registered
metric is **409/1,381 (29.62%)** of all `dev` parts, **409/992
(41.23%)** of the closed-shell population, and **407/477 (85.32%)** of
the planar-ceiling pilot slice. The pilot slice improved from 266/477
(wave 3) to 407/477, with 141 parts gained and none lost against wave 3;
against the dyn-18 snapshot it is +46/−2, a cross-snapshot delta with
the two losses recorded as `edge-spline-exceeded`. The dominant
non-exact families are `unfitted-faces` (478) and `no-closed-shell`
(359), both requiring surface-set/decoder or boundary-weld work that
this ticket does not wire; the next fixable families are
`BRepCheck_*` (35), `edge-spline-exceeded` (32) and
`corner-refit-shift-exceeded` (23).
