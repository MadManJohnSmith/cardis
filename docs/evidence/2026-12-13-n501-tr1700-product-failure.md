# N-501: TR-1700 product → exporter-failure join (2026-12-13, #882)

Question (#882, from dyn-144): which part and which exporter failure class
own the **420,361** `missing_solid_export` faces of the nine TR-1700 STEPs?
Done when: at least 90% of those faces are attributed to a part and a cause,
and the remaining share is reported.

## Result

**Not met: 60.07%.** The committed data attributes **252,501** of the 420,361
faces (0.6006765613) to a named part and a measured wave-6 refusal cause. The
remaining **167,860** faces (39.93%) cannot be assigned per part from what is
committed. The 90% bar would need the wave-6 export status of the 503
assignments that no committed CSV covers (see "What would close it").

**The join that the issue asked for returns nothing.** The issue asks to join
each product to "the Dev part" and its dyn-125 `primary_cause`. The TR-1700
CATParts are a separate snapshot (`Submarine-Tr-1700-S42-Catia`, W9). They
are not Dev corpus files. In the builder, **0 of 730** products match a Dev
part of the current frame (`n401-dev-parts.csv`, N-401) or of the dyn-125
frame by CATPart file stem, case-folded. The three TR-1700 CATPart hashes
that are committed (`tr1700-multibody-source-parts.csv`) are absent from
`manifests/corpus-manifest.csv`, and the test checks that. The CSV keeps
`dev_sha256`, `n401_primary_cause` and `dyn125_primary_cause` as columns, so
the join is recorded, and they are empty in every row. The cause that is used
is therefore the **wave-6 (dyn-51) refusal**: that run is the one the 420,361
faces were measured on.

| attribution | products | oracle faces | share of 420,361 |
|---|---:|---:|---:|
| refused part: `no-closed-shell` | 101 | 157,821 | 37.54% |
| refused part: `unfitted-faces` | 50 | 52,852 | 12.57% |
| refused part: `edge-spline-exceeded` | 17 | 40,633 | 9.67% |
| refused part: `loop-role-undecided` | 2 | 1,195 | 0.28% |
| **attributed to part + cause** | **170** | **252,501** | **60.07%** |
| remaining (not attributable) | | 167,860 | 39.93% |

The remaining 167,860 faces are part of three classes. Each class's total is
an upper bound on its share, because the split between paired and unpaired
solids within a product is not committed:

| class | products | oracle faces (bound) | share of 420,361 |
|---|---:|---:|---:|
| part status unknown (failing or exported-unpaired) | 503 | 160,644 | 38.22% |
| exported part (paired + unpaired solids) | 36 | 20,235 | 4.81% |
| product with no CATPart in the join | 21 | 9,288 | 2.21% |

Source: [`n501-tr1700-product-failure-causes.csv`](data/n501-tr1700-product-failure-causes.csv).

## Method

One row per STEP product of the committed oracle join
(`catia-step-oracle-join.csv`, 730 products, 442,668 oracle faces) is written
to [`n501-tr1700-product-failure.csv`](data/n501-tr1700-product-failure.csv).
Its columns are step, product, CATPart stem, oracle solids and faces, the
empty Dev-frame columns, and the wave-6 status, cause and source.

The wave-6 status of a stem comes from the dyn-67 Pareto population
(`tr1700-pareto-blockers-parts.csv`). That population holds every failing
stem of the five target STEPs and the top-25 failing stems of the other four,
all with the dyn-51 refusal. dyn-51 keys a part's status by stem, so:

* `dyn67_failing_row`: the (STEP, stem) row is in the table (122 products);
* `dyn67_failing_stem`: the stem is listed as failing in another STEP
  (48 products, for example the battery banks shared by `MD-Compart-02A-mtu`
  and `MD-Medio-Stern`);
* `wave6_target_complement`: the stem is in a target STEP but not in its
  failing list, so it exported (36 products). The builder asserts that each
  target STEP's failing list has exactly wave-6 `parts_failed` stems and that
  the rest number `parts_exported`.

Attribution rule: when every stem of a product was refused, no solid was
exported for it, so all its oracle faces are `missing_solid_export` faces
owned by that part and cause. The rule reconciles exactly where no status is
unknown. In `BW-Flooding-compartment-sup`, 1,673 refused faces + 6,874
no-CATPart faces = 8,547 missing-export faces, with no exported part.

## Per STEP

[`n501-tr1700-product-failure-steps.csv`](data/n501-tr1700-product-failure-steps.csv)
has one row per STEP and a TOTAL row. A STEP's `missing_export_faces` is
`unmatched − (angle + offset mismatch)`. That is an upper bound, because the
87 `extra_or_missing_face_count`/`frame_unaligned` faces have no per-STEP
split: the STEP rows sum to 420,448, and the TOTAL row is the exact 420,361.

* **All five target STEPs are fully resolved** (0 unknown assignments). The
  faces of exported parts that are still unpaired are then
  `missing − refused − no-CATPart`: 0 (`BW-Flooding`), 264 (`MD-Compart`),
  5,645 (`MD-swbd-panel`), 194 (`VM-vela-Mast`) and 198
  (`submarine-…-vela-Mast`). These are upper bounds too: together they can
  include at most the 87 unsplit faces.
* **The unknown 160,644 faces are in the four other STEPs**:
  `MD-MTU-16V-652-MB81` (all 179 assignments unknown, 133 failed in wave-6),
  `MD-Medio-Stern` (149 unknown, 80 failures unresolved),
  `MD-Control-power-room` (109 unknown, 64 unresolved) and `BW-section-bow`
  (66 unknown, 59 unresolved). Of the 503 unknown assignments, 336 are
  wave-6 failures. Their cause counts are known and their stems are not:
  `no-closed-shell` 178, `unfitted-faces` 80, `edge-spline-exceeded` 70, and
  8 more across five causes (`residual_failed_causes`).

The measured rows correct the uniform estimator of dyn-141 where it was
least reliable. The `loop-role-undecided` assignment in `MD-Compart-02A-mtu`
(`MD-Floor-mtu-battery-Bank-02A-YR`) owns 607 oracle faces, not the 5,820.6
of the per-assignment average.

## What would close it

The 167,860 remaining faces need the dyn-51 per-stem status of the 503
unknown assignments, or a re-export of the TR-1700 snapshot. Neither the
runtime `parts.jsonl` of dyn-51 nor the W9 snapshot is in the repository or
on this machine. With a committed per-stem status CSV as one more input,
this builder would give every failing product its part and cause. Reaching
the bar needs 125,824 more faces (`ceil(0.9 × 420,361)` = 378,325, minus
252,501), which is 78.32% of the 160,644 unknown-status faces. By count, 336
of the 503 unknown assignments (66.80%) are failures, so whether the bar is
reachable depends on which stems failed and cannot be read from the counts.
Reopen criterion (ADR-0008): a committed per-stem wave-6
or later TR-1700 export status for the four non-target STEPs.

## Reproduce

```sh
python3 scripts/triage/n501_tr1700_product_failure.py            # write the 3 CSVs
python3 scripts/triage/n501_tr1700_product_failure.py --check    # byte compare
python3 scripts/triage/n501_tr1700_product_failure.py --selftest
python3 -m pytest -q tests/test_n501_tr1700_product_failure.py
```

Inputs, all committed: `catia-step-oracle-join.csv`,
`tr1700-pareto-blockers-parts.csv`, `tr1700-pareto-blockers-summary.csv`
(`mismatch_step` rows), `issue83-wave6-per-step.csv`,
`issue83-wave6-summary.csv`, `n401-dev-parts.csv`, `dyn-125-dev-parts.csv`.
No corpus file, CATPart, STEP or runtime file is read, and no held-out data
is used. The `--check` is registered in `scripts/triage/checks.toml`.

## Limits

* The cause is the wave-6 (dyn-51) refusal, not today's exporter. A part
  refused then may export now. No TR-1700 part was re-run here.
* Attributing a refused part's faces assumes that no solid of that product
  was paired with another part's export. It reconciles exactly in
  `BW-Flooding-compartment-sup`, and in the other four target STEPs it
  leaves a non-negative exported-unpaired remainder no larger than the faces
  of their exported parts, which the builder asserts.
* The 87 extra/frame mismatch faces have no per-STEP split, so the per-STEP
  missing-export counts are upper bounds.
