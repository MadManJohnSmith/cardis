# Wave-3 exact STEP pilot on the `dev` ceiling bands (cp-07c, 2026-12-06)

First measured run of the pre-registered exact-SOLID metric
([plan §1](../agents/archive/exact-step-coding-plan-2026-12-06.md)) over real
`dev` parts after cp-07a wired `PLANE` + `CYLINDRICAL_SURFACE` with
exact `LINE`/`CIRCLE`/`ELLIPSE`/`B_SPLINE_CURVE` edges and periodic 360°
faces. Before this run the repo stood at **0 / 1,436** exact STEP solids.

Data committed with this note:

* [`exact-step-wave3-pilot-parts.csv`](data/exact-step-wave3-pilot-parts.csv)
  — one row per attempted part: status, primary cause, OCCT status,
  face/provenance counts, timings, refusal, H1 ceiling class.
* [`exact-step-wave3-pilot-taxonomy.csv`](data/exact-step-wave3-pilot-taxonomy.csv)
  — `status,primary_cause,count,pct,sample_part_ids`, produced by the
  corpus runner from the same JSONL.
* The per-part classes and the population total are cross-checked
  against [`exact-step-h1-ceiling.csv`](data/exact-step-h1-ceiling.csv)
  (`dev_total`: 92 `planar_only` + 385 `planar_cyl`).
* Hygiene/arithmetic:
  [`scripts/triage/check_exact_step_wave3_csvs.py`](../../scripts/triage/check_exact_step_wave3_csvs.py)
  (with `--selftest` and `--summary`) and
  [`tests/test_exact_step_wave3_csvs.py`](../../tests/test_exact_step_wave3_csvs.py).

Every figure below is a cell of those two pilot CSVs or arithmetic over
their cells; `--summary` prints the identical numbers.

## Scope and split hygiene

The pilot ran only `--split dev`, one part at a time, with
`--batch-size 25`, `--resume`-ready JSONL flushed per part, under
`systemd-run --user --scope -p MemoryMax=8G -p MemorySwapMax=0` and
`CARGO_BUILD_JOBS=2`. Held-out v1 was not opened; held-out v2 was never
touched (the runner refuses those paths structurally).

The `dev` ceiling population is the 477 parts that cp-03 classified as
`planar_only` (92) or `planar_cyl` (385). The **committed** H1 CSVs are
aggregate-only, so the per-part selection came from the cp-03 script's
runtime JSONL (`h1_dev_census.jsonl`) joined to the manifest by
`local_path`/`sha256`; `ceiling_class` is carried per part in
`exact-step-wave3-pilot-parts.csv`, so the selection is reproducible
from the committed CSV. All 477 rows were attempted; no export errors
aborted the run.

The documented runner command was exercised end to end before the
pilot on a 10-part dev slice (smallest `planar_only` parts) and then on
the 477-part slice:

```bash
PYTHONPATH=scripts/triage .venv/bin/python scripts/triage/exact_step_corpus_run.py \
  --split dev --manifest <dev-ceiling-manifest>.csv \
  --corpus-root /home/alan/dev/catpart-corpus \
  --batch-size 25 --part-timeout-s 300 --resume \
  --out-jsonl <runtime>/pilot.jsonl \
  --taxonomy-csv docs/evidence/data/exact-step-wave3-pilot-taxonomy.csv \
  --summary-json <runtime>/pilot-summary.json \
  --emitter exact_step_emitter:emit_exact_step \
  --occ-python ~/.local/share/catpart-occ/bin/python
```

Runtime JSONL (`pilot.jsonl`) and the summary JSON live under
`~/.local/state/catpart-parser/coding-plan/runs/cp-07c/` and are not
committed.

## Result

| band | attempted | exact-valid | pass rate |
|---|---:|---:|---:|
| `planar_only` | 92 | 87 | 94.57% |
| `planar_cyl` | 385 | 179 | 46.49% |
| **total** | **477** | **266** | **55.77%** |

Run status split (parts CSV): 266 `exact_ok`, 204 `emitter_refused`,
7 `validation_failed`, 0 `error`. The 266 exact parts carry 3,398
faces, 2,782 `PLANE` and 616 `CYLINDRICAL_SURFACE`.

Against the H1 prediction, the `planar_only` band behaves as predicted
(87/92); the `planar_cyl` band does not: 179/385, i.e. 206 cylindrical
parts that H1 considered surface-fit still fail downstream (topology
refit, edge curves, OCCT rule 3). The ceiling prediction was about
surface fitting, not about closed-shell topology surviving the exact
writer, and this run separates the two.

## Rejection taxonomy

The taxonomy has five distinct rejection causes (fewer than ten; all
are listed). Counts and percentages are the committed taxonomy cells;
the per-band split is arithmetic over `exact-step-wave3-pilot-parts.csv`.

| status | primary_cause | count | pct of 477 | `planar_only` | `planar_cyl` | sample part id |
|---|---|---:|---:|---:|---:|---|
| `emitter_refused` | `corner-refit-exceeded` | 185 | 38.7841% | 2 | 183 | `dcd7535d97bfae5335907152a460afc76c3db09e7a2852d940f3482243f41996` |
| `emitter_refused` | `edge-spline-exceeded` | 17 | 3.5639% | 0 | 17 | `b84047eea80a47450ce877af2d4cd194fdbbe319df0e5bf2d01dc11080302b2c` |
| `validation_failed` | `rule3` | 6 | 1.2579% | 3 | 3 | `62aa3a4f2d11665ac8dcc2b1e3af8bb6cac440ba9c189efe211edc133ccedbfa` |
| `emitter_refused` | `shell-non-manifold` | 2 | 0.4193% | 0 | 2 | `466dd6e51017a0c3dbc8e897f448b1237231261e25ca5392b768ee5e2ad39d73` |
| `validation_failed` | `worker` | 1 | 0.2096% | 0 | 1 | `b00df314a597de2a058aa3c1d2e0eeaa6616c36833df1e79ddc797ea24fd93cf` |

What dominates the failures: **`corner-refit-exceeded` alone is
185/211 non-exact parts (87.68%)**. It is an emitter topology refusal
(the analytic S1∩S2∩S3 corner refit moved a vertex beyond the declared
threshold), concentrated in `planar_cyl` (183 of 185). The second cause,
`edge-spline-exceeded` (17), is the S1∩S2 edge-curve refit failing to
converge within budget. Both are downstream of successful surface
fitting, so the bottleneck has moved from `surface_fit` to
`exact_solid` topology/curve refit. The six `rule3` rows are real
fidelity mismatches, not threshold tuning: three curved-face parts show
relative volume errors 0.49–0.96 with vertex distances 55.7–109 mm,
and three planar-only parts show 0.48/0.97/0.96 volume errors with
0.10/67.0/49.5 mm distances. They are recorded as failures as-is.

The one `worker` row is the cp-00 OCCT worker's 60 s per-item timeout
(recorded as `worker restart after timeout/crash`), not an emitter
timeout. The runner's new per-part emitter cap (`--part-timeout-s 300`)
was not hit by any part; the slowest emission was 135,318.921 ms on a
`planar_cyl` part that ultimately refused with
`corner-refit-exceeded`. Mean emission time over all 477 rows is
816.662 ms; the 60 s validation timeout is the only timeout row.

## Honest negatives and what is not measured

* This is **not** the full `dev` split: it covers the 477 pre-registered
  ceiling parts, not the 1,381 `dev` rows or the 1,436-part metric
  population. The 55.77% is the exact-valid rate on this pilot band.
* The 92 `planar_only` parts are not 100%: two emitter refusals and
  three rule-3 mismatches remain, and are not retried or tuned here.
* `unfit_with_bspline_bytes`, `unfit_other`, open-mesh rescue and
  held-out v1 are out of scope for this ticket; `heldout-v2` was never
  opened.
* No thresholds, tolerances or taxonomy labels were changed to raise
  the pass rate. The only runner change is the per-part wall-clock cap
  (`--part-timeout-s`, default 300 s; `timeout` becomes an explicit
  `error` primary cause instead of hanging) plus its test.

## Reproduction

```bash
python scripts/triage/check_exact_step_wave3_csvs.py --selftest
python scripts/triage/check_exact_step_wave3_csvs.py --summary
python scripts/triage/check_exact_step_wave3_csvs.py
.venv/bin/pytest tests/test_exact_step_wave3_csvs.py -q
```

`--summary` prints the 477 / 266 (55.77%) totals, the two band rates and
the taxonomy table above.

## State

First non-zero exact-STEP measurement on `dev` under the plan §1 metric:
266/477 (55.77%) of the pre-registered ceiling bands, with `planar_only`
at 87/92 (94.57%) and `planar_cyl` at 179/385 (46.49%). The dominant
follow-up is cp-07d forensics of the 185 `corner-refit-exceeded` rows
(plus the 17 `edge-spline-exceeded`), not more surface fitting.
