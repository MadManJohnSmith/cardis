---
sources:
  - docs/evidence/data/dyn-868-n503-exported-unmatched.csv
  - docs/evidence/data/n503-exported-unmatched-products.csv
  - docs/evidence/data/n503-exported-unmatched-solids.csv
  - docs/evidence/data/n503-medio-stern-sample.csv
---
# dyn-868: N-503 why MD-Medio-Stern's exported products still lose faces (2026-12-21)

Issue #884, second half. dyn-860 showed that 26 of the 32 `no-closed-shell`
stems of `MD-Medio-Stern` export today, so the largest remaining class is a
mismatch, not a refusal: 73,376 oracle faces sit on products whose CATPart
emits, and 70,892 of them are still not credited. This note measures that
population product by product with the shipped matcher and its unchanged
`STANDARD` band, and separates what the emitter could fix from what it
cannot.

## Question

Of the 73,376 oracle faces of `MD-Medio-Stern` products whose CATPart
emits, why is each face not credited - solid not paired, placement, surface
type, parameters off by how much, face split/merged differently - and what
is the measured ceiling per cause in faces?

## Method and reproduce

`scripts/triage/diag_n503_exported_unmatched.py` re-runs the shipped
matcher path of the N-502 verdict: the oracle JSONL, the W9 poses and
occurrences, the per-product CATPart ownership (`_allowed_pairs`), then
`pair_solids` per oracle solid and `classify_unmatched` per uncredited
face, all unchanged. For every oracle solid it records the exported solid it
paired with (if any), the worst pair residual, or the first reason it did
not pair; for the first uncredited face it records the reason code, the
nearest same-type exported face and both parameter sets with the measured
angle and distance. For each unpaired solid it also matches the one exported
solid with the closest face count, one face to one face, without the
face-count gate (`ungated_halfcyl`) - report only, the gate itself is not
bypassed. For these solids it probes only face 0, and only against that
exported solid.

One process on the build VM, under `cb-slot`:

```sh
cloud-build run --name "$(basename "$PWD")" --pull .runtime/n503/diag/ -- \
  'cb-slot .venv/bin/python scripts/triage/diag_n503_exported_unmatched.py --run \
     --w9-dir ~/.local/state/catpart-parser/w9-sub/<snapshot> \
     --oracle-jsonl ~/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl \
     --run-dir ~/.local/state/catpart-parser/coding-plan/runs/n502-merged \
     --join-csv docs/evidence/data/n501-tr1700-product-failure.csv \
     --sample-csv docs/evidence/data/n503-medio-stern-sample.csv \
     --out-products .runtime/n503/diag/products.csv \
     --out-solids .runtime/n503/diag/solids.csv'
```

`scripts/triage/build_dyn868_n503_exported_unmatched.py` reads the two
committed CSVs and writes `docs/evidence/data/dyn-868-n503-exported-unmatched.csv`
plus the table under Result; `--check` recomputes both and writes nothing.

## Result

<!-- dyn-868:result-table:begin (written by the builder from the CSV; do not edit) -->
| section | metric | value |
|---|---|---|
| products | rows | 26 |
| solids | rows | 5456 |
| products | oracle_solids | 5456 |
| products | oracle_faces | 73376 |
| products | our_solids | 58 |
| products | our_faces | 292 |
| products | decoded_groups | 258 |
| products | decoded_triangles | 1148 |
| products | solids_paired | 1056 |
| products | faces_credited_halfcyl | 2484 |
| products | faces_unmatched | 70892 |
| solids | paired | 1056 |
| solids | unpaired | 4400 |
| solids | unpaired_oracle_faces | 64928 |
| solids | unpaired_ungated_credited | 2384 |
| solids | paired_unmatched | 5964 |
| cause | count_gate | 62624 |
| cause | extra_or_missing_face_count | 2112 |
| cause | offset_or_radius_mismatch | 3852 |
| cause | zero_face_overlap | 2304 |
| nearest_miss | near_miss_faces | 0 |
| nearest_miss | far_miss_faces | 0 |
| nearest_miss | hopeless_faces | 5964 |
| count_delta | ours_minus_oracle\|-12 | 2688 |
| count_delta | ours_minus_oracle\|-2 | 368 |
| count_delta | ours_minus_oracle\|-4 | 1344 |
| ceiling | emitter_fixable | 0 |
| ceiling | matcher_count_gate | 2384 |
| ceiling | not_fixable | 68508 |
| ceiling | no_counterpart | 62544 |
<!-- dyn-868:result-table:end -->

The population is 26 products: 5,456 oracle solids and 73,376 oracle faces,
served by 58 exported solids with 292 faces (the CATParts are shared across
product instances). Only 1,056 of the 5,456 oracle solids pair, and 2,484
faces are credited (every half-cylinder credit here is a strict pair);
70,892 faces stay unmatched.

**Largest cause: no counterpart (62,544 faces).** 4,400 oracle solids stay
unpaired and carry 64,928 faces. Matched one face to one face with the
exported solid of the closest face count, only 2,384 of them would be
credited without the face-count gate. Face 0 was the only face probed for a
nearest miss: for 3,056 of the solids that exported solid has no face of its
type, and for the other 1,344 the nearest one is in the hopeless band. The count direction
is our solid carrying fewer faces:
2,688 solids differ by -12, 1,344 by -4 and 368 by -2. This is a content
gap, not a parameter gap. Worked example 1: `1d32095376dc`, oracle solid
59678, face 0 is a `PLANE` with `normal=(-0.707106781,0.707106781,0)`,
`origin=(-2208.80535,-66.6715124,-436.158394)`; the nearest exported face
is a `PLANE` with `normal=(1,0,0)`, `origin=(-2281.39868,0,0)`, angle
0.785398163 rad and distance 766.68 mm. The battery-bank CATParts decode to
13 face groups in total while the STEP product holds 848 solids of 8, 10 or
18 faces each: the CATPart cannot supply the faces the STEP model has, so
the emitter cannot fix this from these files.

**Second cause: mismatch inside paired solids (5,964 faces).** The solids
pair, but a face is still not credited, and again its nearest same-type
face is hopeless. Worked example 2: `1d32095376dc`, oracle solid 59038,
face 0 is a `CYLINDRICAL_SURFACE` with `axis=(0,-1,0)`,
`origin=(-2289.20624,-29.6380826,-422.209777)`, `radius=3`,
`angular=(270,360)`; the paired exported solid has no cylindrical face at
all, so there is no parameter set to compare. Not fixable by band or
parameter work either.

**What the face-count gate holds back (2,384 faces measured, against the
exported solid with the closest face count only).** Worked example 3: `a4036955f415`, oracle solid 62458 has 10 faces
and the best exported solid has 8; without the count gate the unchanged
matcher credits 8 faces with a worst distance of 1.44e-5 mm. Relaxing the
gate is a matcher change and the user's decision, so it is reported, not
applied.

Fixable in the emitter today: none of the causes above; the CATParts do not
carry the missing faces. Decidable by the owner (matcher gate): at least
2,384 faces. Not fixable without a different CATPart revision or a different
solid grouping: up to 68,508 faces.

## What this does NOT show

- The cause labels come from the matcher's own `classify_unmatched` codes
  and the nearest same-type face; a "no counterpart" face could still be a
  counterpart of another surface type that the matcher never compares.
- The count-gate figure is a lower bound: it is a strict match against one
  exported solid per oracle solid, not against all the solids of the product
  and without the half-cylinder credit that `pair_solids` gives.
  `not_fixable` and `no_counterpart` are what is left after it, so both are
  upper bounds.
- Only products with at least one emitting stem are in scope, and only
  solids the W9 join owns; repeated instances of one CATPart share the
  export, so per-solid numbers are instance counts, not distinct geometry.

## Owner decision (2026-12-22)

The face-count gate of the matcher stays as it is, so the faces that it
holds back are not credited. No emitter change can win the other faces from these CATParts.
Issue #884 closes as a documented negative (ADR-0008).

## Reopen criterion (ADR-0008)

Reopen when the CATPart of a product in this population carries the faces
its STEP model has (decoded group count close to the oracle per-solid face
count), or when a STEP crosses the 50% bar of issue #83.

## Sources

- `docs/evidence/data/dyn-868-n503-exported-unmatched.csv` (generated summary)
- `docs/evidence/data/n503-exported-unmatched-products.csv` (one row per product)
- `docs/evidence/data/n503-exported-unmatched-solids.csv` (one row per oracle solid)
- `docs/evidence/data/n503-medio-stern-sample.csv` (which stems emit)
- `docs/evidence/data/n501-tr1700-product-failure.csv` (the #882 join)
- `scripts/triage/diag_n503_exported_unmatched.py`
- `scripts/triage/build_dyn868_n503_exported_unmatched.py`
- `docs/evidence/2026-12-21-dyn-860-n503-medio-stern.md` (the class census)
- `docs/evidence/2026-12-07-issue83-verdict.md` (the oracle and matcher)
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #884
