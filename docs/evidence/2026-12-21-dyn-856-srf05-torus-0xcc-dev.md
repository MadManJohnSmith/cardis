---
sources:
  - docs/evidence/data/dyn-856-srf05-claims.csv
  - docs/evidence/data/dyn-856-srf05-control.csv
  - docs/evidence/data/dyn-856-srf05-records.csv
  - docs/evidence/data/dyn-856-srf05-files.csv
---
# dyn-856: SRF-05 torus adjudicated from 0xcc records (N-303, 2026-12-21)

Issue #829 (N-303, parent #826, map #798). Related: #821 (N-251, the 0xcc
parser), #862 (owner decision). `src/` is untouched: this note measures, it
does not wire the torus into the decoder.

## Question

The N-251 note (`docs/evidence/2026-12-13-n251-torus-0xcc.md`) claims that a
class-`0xcc` record is a torus: centre, orthonormal frame, major radius `R`,
minor radius `r`, with the p-curve parameters as arc lengths
(`theta = u/R`, `phi = v/r`). Is that record really a torus, measured on every
Dev part that carries one, with the residual reported per record? SRF-05 was
`documented-open` because "no class is a torus population" at tessellation
level; if `0xcc` is a torus, torus presence is a byte fact.

## Method and reproduce

Frame: the Dev CATParts of `manifests/corpus-manifest.csv`
(`split=dev`, `kind=part`); held-out rows are dropped before a path is built
and no held-out file is opened (ADR-0005). Every read part is sha256-checked
against the manifest.

Per part, `scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py`:

1. builds the admitted E5 record index (`e5_planar._record_index`) and decodes
   every class-`0xcc` record with the shipped `e5_planar._torus_basis`;
2. for every edge-use whose p-curve forms reference that record (directly, or
   through a kind-2 `0xf1` whose `ref0` is the `0xcc`), locates both endpoints
   **independently of every torus**: a sibling plane/cylinder/kind-1 form
   carrying parameters, or the edge vertices located through the parameter
   records they list (`FileContext.vertex_point`, torus truth disallowed);
3. measures the exact point-to-torus distance at each endpoint:
   `|hypot(q - R, w) - r|` with `d = p - C`, `w = d.W`,
   `q = hypot(d.U, d.V)`. The torus is the set of points at distance `r`
   from its centre circle, so this is the true distance, not a fit;
4. tests the parameter map separately (`_torus_point` at the edge-use's own
   `u`, `v`) where both parameters are carried.

Tolerance: the ADR-0007 residual law
`max(1e-8, 32 eps |p|, 1 float32 ULP(|p|))` via
`catpart.brep.exact_solid._corner_residual_limit`, no fit term (the surfaces
are analytic). No tolerance was moved.

Controls: (a) every surface record of another class reached by a p-curve form
is decoded with the same torus layout; (b) wrong-record permutation: each
torus basis measured against another, geometrically distinct torus record's
truth points.

The sweep is one process per part, fanned out on the build VM:

```sh
.venv/bin/python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py --list > /tmp/dyn856-parts.txt
xargs -P 12 -I{} cb-slot .venv/bin/python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py \
    --part {} --out .runtime/dyn856 < /tmp/dyn856-parts.txt
.venv/bin/python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py --aggregate --out .runtime/dyn856
.venv/bin/python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py --check
.venv/bin/python scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py --selftest
```

`--check` is corpus-free: it re-derives the exact flags from residual and
limit, the per-file totals from the record rows, and every claim from the
committed CSVs.

## Result

<!-- dyn-856:claims-table:begin -->
| claim | observations | passes | rate | label |
|---|---|---|---|---|
| DYN856_files_read | 1381 | 1381 | 1.000000 | fact |
| DYN856_l2_pass_dev | 1381 | 1033 | 0.748009 | fact |
| DYN856_e5_index_dev | 1381 | 875 | 0.633599 | fact |
| DYN856_cc_records | 3355 | 3355 | 1.000000 | fact |
| DYN856_cc_decoded | 3355 | 3354 | 0.999702 | confirmed |
| DYN856_cc_presence_dev | 1381 | 106 | 0.076756 | fact |
| DYN856_torus_presence_dev | 1381 | 106 | 0.076756 | fact |
| DYN856_torus_presence_l2pass_dev | 1033 | 83 | 0.080348 | fact |
| DYN856_record_measured | 3355 | 3309 | 0.986289 | confirmed |
| DYN856_record_exact | 3309 | 3308 | 0.999698 | confirmed |
| DYN856_points_exact | 15662 | 15660 | 0.999872 | confirmed |
| DYN856_map_points_exact | 12890 | 12872 | 0.998604 | confirmed |
| DYN856_control_class | 92979 | 0 | 0.000000 | negative |
| DYN856_control_mismatch | 15174 | 20 | 0.001318 | negative |
| SRF-05_torus_store_dev | 1381 | 101 | 0.073135 | fact |
<!-- dyn-856:claims-table:end -->

The independent points agree with the decoded torus surface on the measured
records (the one inexact record still has every parameter-mapped point exact),
and the parameter map agrees wherever it can be tested. The controls show the
test is not vacuous: the torus layout accepts no record of another class, and
a wrong torus record does not pass.

<!-- dyn-856:control-table:begin -->
| control | key | records | decoded | points | exact | worst_mm | note |
|---|---|---|---|---|---|---|---|
| class | 0x96 | 1 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xc8 | 42219 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xc9 | 33000 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xca | 1650 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xcb | 2501 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xd2 | 134 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xd3 | 20 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xd4 | 962 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xd6 | 71 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xe7 | 10365 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xf1 | 1478 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xf2 | 8 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xf3 | 4 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xf4 | 552 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| class | 0xfb | 14 | 0 | 0 | 0 | 0 | the torus layout does not accept this class |
| mismatch | 0xcc | 3220 | 3354 | 15174 | 20 | 916 | each torus basis against another torus record's truth points; records without a distinguishable other torus are skipped |
<!-- dyn-856:control-table:end -->

The parts with the largest residual:

<!-- dyn-856:worst-parts-table:begin -->
| sha256 | l2_status | n_0xcc | n_measured | n_exact | max_residual |
|---|---|---|---|---|---|
| 12b5e050903e0c0419ced7c65b99502ef77e2079275a2116a350699c0b47dff6 | pass | 3 | 3 | 2 | 0.000945362 |
| 02ff71f5b7a33d13eea4006a4e36121f205d40b6e6a4899e3f240525e774792f | pass | 50 | 50 | 50 | 2.73664e-06 |
| 5f63b708f124307ab5dc8ffc008a8dca0c18d2e63b61bf35184cfeff2852b516 | pass | 50 | 50 | 50 | 2.73664e-06 |
| b4629da168fceae6d505d3f9cc50ac659e32accdaef69f9c4b1a86db4d26f1bd | pass | 50 | 50 | 50 | 2.73664e-06 |
| 5e5e9258eeb66d12b421f26be4fd3ffc7ac2cdff749316c9c9aabee14de00b9b | pass | 20 | 20 | 20 | 7.45059e-10 |
| 109bcfe7766e885b72795708aa3868fb8a91a8b722e26de050ea1fc942a84a32 | pass | 4 | 4 | 4 | 4.28463e-10 |
| 42edb95efb9bbb6093821ab0d5b3b70b59d287f44361a6bd2f32eed4af798ee0 | pass | 4 | 4 | 4 | 4.28463e-10 |
| 52ac4219608de1a0ace01a6c891065cf197c248e8f2c414f52b8f7c1ad1019c8 | pass | 4 | 4 | 4 | 3.86486e-10 |
| 586c3ff11d8eeb114e146fd93ad4a810e50f6185b74659fbb3bc094deb7aa50f | pass | 4 | 4 | 4 | 3.86486e-10 |
| 7b0a27674da710149c99b150b050f511dbd0ee2fe191ac625b9c7ce88adda7b8 | pass | 4 | 4 | 4 | 3.86486e-10 |
<!-- dyn-856:worst-parts-table:end -->

## What this does NOT show

* The exported-mesh path: `e5_planar.decode` only triangulates fully planar
  bodies, so a part carrying `0xcc` has no exported E5 mesh to compare with.
  The check uses edge endpoints and vertices instead.
* Points are counted per (edge, form), not as unique vertices; a vertex shared
  by several edges is counted once per edge-use.
* Parts whose E5 record index does not build cannot show a `0xcc` record, and
  the angle-limit words of the record are still not interpreted.
* A pass is geometric evidence that the record is a torus, not a fitness row:
  no L1/L2/L3 rate is claimed or moved here.
* The SRF-05 registry change would not move the L3 headline rate: both
  `documented-open` and `decoded` are resolved outcomes. It changes only the
  outcome split (`by_outcome`) and the `BR6L3-03`/`BR6L3-04` claim rows.

## Reopen criterion (ADR-0008)

Re-run the sweep and compare with `--check` when the manifest or corpus
changes, when `_torus_basis` changes, or when a new surface class is added to
the E5 index. A single measured record outside the ADR-0007 law, or a
`0xcc` record refused by `_torus_basis`, reopens the question; `--check` fails
as soon as a claim rate changes.

## Sources

- `docs/evidence/data/dyn-856-srf05-records.csv` (one row per 0xcc record)
- `docs/evidence/data/dyn-856-srf05-files.csv` (one row per Dev part)
- `docs/evidence/data/dyn-856-srf05-control.csv` (controls)
- `docs/evidence/data/dyn-856-srf05-claims.csv` (claim rows, ADR-0009 labels)
- `scripts/triage/build_dyn856_srf05_torus_0xcc_dev.py`
- `scripts/triage/n251_torus_0xcc.py`, `docs/evidence/2026-12-13-n251-torus-0xcc.md`
- `docs/evidence/data/brep-census-files.csv` (L2 status per part)
- `manifests/corpus-manifest.csv`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`, `docs/adr/0007-fit-aware-tolerance-and-displacement-limit.md`, `docs/adr/0008-honest-negative-evidence-policy.md`, `docs/adr/0009-semantic-map-confidence-and-no-invention.md`
- Issue #829, parent #826
