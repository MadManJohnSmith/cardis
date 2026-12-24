---
sources:
  - docs/evidence/data/br7-srf08-claims.csv
  - docs/evidence/data/br7-srf08-files.csv
  - docs/evidence/data/br7-srf08-kinds.csv
---
# dyn-853: SRF-08 NURBS surfaces in the shipped store decoders (N-301, 2026-12-17)

Issue #827 (N-301, parent #826, map #798). Status: Dev census complete;
evidence delivered; the proposed registry row is **not applied** (L3 moves
only through an accepted no-regret fitness row, ADR-0001). `src/` is
untouched. On 2026-12-22 the registry took the row (#1232).

## Question

BR5 closed SRF-08 as a documented negative on "zero knot/weight payload
signatures" in the CGMGeom region (`BR5-06d_crv06_srf08_ceiling`). The
shipped `catpart.geometry.surface` decoders now read surface heads with knot
lanes and optional rational weights. Do Dev CATParts carry surface heads that
the shipped decoders accept, whose pole nets and weights are plausible, and
whose `assess()` battery calls them evaluable — and what fraction of Dev
parts, overall and among L2-pass parts, is that?

## Method and reproduce

The frame is the Dev CATParts in `manifests/corpus-manifest.csv`
(`split=dev`, `kind=part`); held-out rows are dropped before a path is built
and no held-out file is opened (ADR-0005). L2 status per part comes from the
committed `docs/evidence/data/brep-census-files.csv`. Every read part is
checked against its manifest sha256; missing and mismatched files carry zero
counts and are reported in `BR7_files_read`.

The builder walks two shipped surface-head families, read-only:

1. **`a5 03 34` marker frames** from `surface.candidate_frames`, decoded with
   `surface.parse_surface_head` (two-lane, patch and compact heads) and
   `surface.pole_data`.
2. **E5 `0x00e7` records** from `surface.e5_surface_frames`, decoded with
   `surface.parse_e5_surface` and `surface.e5_pole_data`.

For every frame the stages are cumulative and use the shipped code unchanged:

- accept: the parser returns a `SurfaceHead`;
- plausible: `surface.plausible_net` and `surface.plausible_weights` accept
  the decoded net and rational weights;
- evaluable: `surface.assess(head, poles, weights).evaluable` is true.

The script writes three CSVs under `docs/evidence/data/`:

- `br7-srf08-claims.csv`: claim rows and ADR-0009 labels;
- `br7-srf08-files.csv`: one row per Dev part, with the stage counts of each
  family/grammar;
- `br7-srf08-kinds.csv`: per family/grammar stage totals and refusal
  arithmetic.

```sh
PYTHONPATH=src .venv/bin/python scripts/triage/census_srf08_store_bsplines.py \
    --manifest manifests/corpus-manifest.csv \
    --corpus-root /home/alan/dev/catpart-corpus \
    --out docs/evidence/data/br7-srf08-claims.csv
python3 scripts/triage/census_srf08_store_bsplines.py --check
python3 scripts/triage/census_srf08_store_bsplines.py --selftest
python3 -m pytest -q tests/test_census_srf08_store_bsplines.py
```

`--check` reads only the committed CSVs and the note: it rebuilds the
family/grammar table, the claims and the Result tables without corpus access.

## Result

<!-- dyn-853:result-table:begin (written by the builder from the CSV; do not edit) -->
### Surface families and grammars
| family | grammar | files | frames | decoded | plausible | evaluable | refused_parse | refused_net | refused_battery |
|---|---|---|---|---|---|---|---|---|---|
| a5-03-34 | two-lane | 25 | 814 | 814 | 718 | 611 | 0 | 96 | 107 |
| a5-03-34 | patch | 49 | 35596 | 35596 | 35459 | 35448 | 0 | 137 | 11 |
| a5-03-34 | compact | 8 | 184 | 184 | 184 | 183 | 0 | 0 | 1 |
| a5-03-34 | unparsed | 25 | 368 | 0 | 0 | 0 | 368 | 0 | 0 |
| e5-0xe7 | e5-compact | 268 | 11554 | 11520 | 11478 | 11316 | 34 | 42 | 162 |

### Claims
| claim | observations | passes | rate | label |
|---|---|---|---|---|
| BR7_files_read | 1381 | 1381 | 1.000000 | fact |
| BR7_a5_head_decode | 36962 | 36594 | 0.990044 | confirmed |
| BR7_a5_net_plausible | 36594 | 36361 | 0.993633 | confirmed |
| BR7_a5_assess_evaluable | 36361 | 36242 | 0.996727 | confirmed |
| BR7_e5_head_decode | 11554 | 11520 | 0.997057 | confirmed |
| BR7_e5_net_plausible | 11520 | 11478 | 0.996354 | confirmed |
| BR7_e5_assess_evaluable | 11478 | 11316 | 0.985886 | confirmed |
| BR7_srf08_a5_evaluable_dev | 1381 | 60 | 0.043447 | confirmed |
| BR7_srf08_a5_evaluable_l2pass_dev | 1033 | 46 | 0.044530 | confirmed |
| BR7_srf08_e5_evaluable_dev | 1381 | 251 | 0.181752 | confirmed |
| BR7_srf08_e5_evaluable_l2pass_dev | 1033 | 190 | 0.183930 | confirmed |
| BR7_srf08_any_evaluable_dev | 1381 | 311 | 0.225199 | confirmed |
| BR7_srf08_any_evaluable_l2pass_dev | 1033 | 236 | 0.228461 | confirmed |
<!-- dyn-853:result-table:end -->

All 1,381 Dev CATParts were read and matched their manifest sha256
(`BR7_files_read`; 1,033 are L2-pass and 83 are L2-fail in the committed
census). Of the 36,962 `a5 03 34` candidate frames, `parse_surface_head`
accepts 36,594 (`BR7_a5_head_decode`), 36,361 of those have a plausible net
and 36,242 are evaluable (`BR7_a5_net_plausible`, `BR7_a5_assess_evaluable`).
The patch grammar carries most of the frames: 35,596 in 49 files, 35,448
evaluable; the two-lane grammar has 814 frames in 25 files (611 evaluable),
the compact grammar 184 frames in 8 files (183 evaluable), and 368 frames in
25 files do not parse. The E5 walk sees 11,554 `0x00e7` records in 268 files:
11,520 decode, 11,478 have a plausible net and 11,316 are evaluable
(`BR7_e5_head_decode`, `BR7_e5_net_plausible`, `BR7_e5_assess_evaluable`).

Presence is measured in two readings. The issue's `parse_surface_head`
reading gives 60 Dev parts (`BR7_srf08_a5_evaluable_dev`: 60 / 1,381 =
0.043447) and 46 of the 1,033 L2-pass Dev parts
(`BR7_srf08_a5_evaluable_l2pass_dev`: 46 / 1,033 = 0.044530). The E5
`0x00e7` reading gives 251 Dev parts (`BR7_srf08_e5_evaluable_dev`: 251 /
1,381 = 0.181752) and 190 of the 1,033 L2-pass Dev parts
(`BR7_srf08_e5_evaluable_l2pass_dev`: 190 / 1,033 = 0.183930). No part
carries both families, so the union is 311 Dev parts
(`BR7_srf08_any_evaluable_dev`: 311 / 1,381 = 0.225199) and 236 of the
1,033 L2-pass Dev parts (`BR7_srf08_any_evaluable_l2pass_dev`: 236 / 1,033
= 0.228461). The `a5` family is concentrated in one repository, but the
claim is a corpus fact, not a general CATIA rate.

## What this means for SRF-08

BR5's negative was scoped to the CGMGeom region and still holds there; the
E5 store and `a5 03 34` surface records that BR5 did not read carry exact
B-spline surfaces under the shipped `surface.py` decoders. Both
`parse_surface_head` and `parse_e5_surface` are already shipped in
`src/catpart/geometry/surface.py`, with `decode_exact_surfaces` normalizing
both families and the Rust twin carrying the same decode. The decoder
therefore meets L3's `decoded` definition (a decoder with validated
structure landed, plus this measured presence claim). The proposal is to
move SRF-08 from `documented-negative` to `decoded`; it is **not applied
here**:

```python
Resolution(
    construct_id="SRF-08",
    outcome=DECODED,
    evidence="docs/evidence/data/br7-srf08-claims.csv",
    claim_id="BR7_srf08_any_evaluable_dev",
    claim_label="confirmed",
    owner="N-301",
    note=(
        "a5 03 34 (two-lane/patch/compact) and E5 0x00e7 B-spline surface "
        "heads: 311/1,381 Dev parts evaluable; stage laws >= 0.985 (dyn-853)"
    ),
),
```

A dry run of `score_l3` with this row substituted for the current SRF-08 row
accepts the citation (`claim_label` matches the claim's `confirmed` label)
and gives L3 resolved 23/23 with `by_outcome` decoded moving from 14 to 15
and documented-negative from 3 to 2. If the owner prefers the literal
`parse_surface_head`-only reading, cite `BR7_srf08_a5_evaluable_dev`
instead; it carries the same `confirmed` label. The registry row is not
changed here because L3 moves only through an accepted no-regret fitness row
(ADR-0001), and this census is Dev-only, not a fitness run (ADR-0003).

## What this does NOT show

- Dev only: held-out v2 was never opened (ADR-0005). The issue's 1,089
  L2-pass / 1,442 full-corpus denominators include held-out files; the
  committed fractions are Dev-only over the 1,033 L2-pass Dev parts and the
  1,381 Dev CATParts.
- The census checks decoder self-consistency (`plausible_net`,
  `plausible_weights`, `assess().evaluable`), not a CATIA kernel comparison.
  No tolerance moved.
- Only the two shipped surface-head families are walked: `a5 03 34` frames
  in the located `CATPrtCont` region and admitted E5 `0x00e7` records. Other
  records (BR3 `33 3X`, CGM bulk, non-admitted E5 runs) are not scanned.
- Tessellation, export, exact-STEP emission and L1/L2/L3 metrics are not run
  here. No `src/` file changed, so no Python ≡ Rust parity run was needed.
- The registry row in the next section is a proposal only; the owner's
  accepted fitness row decides whether L3 moves.

## Reopen criterion (ADR-0008)

Re-run the builder and compare against `--check` when the manifest, the
committed L2 census, or either shipped surface decoder changes. `--check`
fails if the CSV family, the claims, or the note tables drift. A new
surface-head family or a widening of the `candidate_frames` /
`e5_surface_frames` walks would need its own census. If the owner applies the
proposed registry row, update `BR7_srf08_any_evaluable_dev`'s citation only
through an accepted no-regret fitness row (ADR-0001).

## Sources

- `docs/evidence/data/br7-srf08-claims.csv` (generated)
- `docs/evidence/data/br7-srf08-files.csv` (generated)
- `docs/evidence/data/br7-srf08-kinds.csv` (generated)
- `scripts/triage/census_srf08_store_bsplines.py`
- `src/catpart/geometry/surface.py`
- `docs/evidence/2026-11-19-surface-head.md`
- `docs/evidence/2026-11-21-surface-compact-head.md`
- `docs/evidence/2026-11-22-e5-class-table.md`
- `docs/evidence/2026-11-17-br5-cgm-nurbs.md`
- `docs/evidence/2026-12-14-dyn-820-crv06-bspline-curves.md`
- `docs/evidence/2026-12-15-dyn-826-srf06-revolution-store.md`
- `docs/evidence/2026-12-17-dyn-852-n305-srf07-extrusion-store.md`
- `manifests/corpus-manifest.csv`
- `docs/evidence/data/brep-census-files.csv`
- `docs/adr/0001-fitness-protocol.md`
- `docs/adr/0003-local-fitness-gh-pages.md`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- `docs/adr/0009-semantic-map-confidence-and-no-invention.md`
- Issue #827, parent #826
