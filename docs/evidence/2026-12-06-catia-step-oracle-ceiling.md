# CATIA STEP oracle ceiling + W9 join (cp-01, 2026-12-06)

Oracle catalog of the nine TR-1700 CATIA STEP exports in the W9 snapshot,
with the per-solid ceiling band, the CATIA export conventions, and the
join against the walked W9 CATProduct tree and the CATPart files. The
pre-registered metric this feeds is
[`docs/agents/exact-step-coding-plan-2026-12-06.md`](../agents/archive/exact-step-coding-plan-2026-12-06.md) §1.

Data: [`catia-step-oracle-summary.csv`](data/catia-step-oracle-summary.csv)
(one row per STEP + `TOTAL`) and
[`catia-step-oracle-join.csv`](data/catia-step-oracle-join.csv)
(one row per `(step_file, product_name)`). Every figure in this note is a
cell of those two CSVs or arithmetic on their cells; the `TOTAL` row is
asserted to be the exact column-wise sum of the nine rows by
[`tests/test_step_oracle_catalog.py`](../../tests/test_step_oracle_catalog.py).

## Reproduction

`gallifrey`, 23 GB RAM, under `MemoryMax=8G` (one `.stp` at a time, streaming):

```bash
systemd-run --user --scope -p MemoryMax=8G -p MemorySwapMax=0 \
  .venv/bin/python scripts/triage/step_oracle_catalog.py \
  --steps-dir ~/.local/state/catpart-parser/w9-sub/submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20 \
  --w9-dir    ~/.local/state/catpart-parser/w9-sub/submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20 \
  --out-jsonl ~/.local/state/catpart-parser/exact-step/oracle_solids.jsonl \
  --summary-csv docs/evidence/data/catia-step-oracle-summary.csv \
  --join-csv    docs/evidence/data/catia-step-oracle-join.csv
```

Runtime JSONL (`oracle_solids.jsonl`) is never committed. The reader's own
fixture: `.venv/bin/python scripts/triage/step_oracle_catalog.py --selftest`.
CSV hygiene: `.venv/bin/python scripts/triage/check_catia_step_oracle_csvs.py`.

## The nine STEP exports

`TOTAL`: 20,694 solids (`BREP_WITH_VOIDS`: 25) and 442,668 faces reachable
from their shells. `n_faces` counts faces referenced by the outer/void
shells of a solid, not every `ADVANCED_FACE` line in the file.

| step_file | walk_root | join_scale | unit_clause | uncertainty_value | n_solids | n_brep_with_voids | n_faces |
|---|---|---|---|---|---|---|---|
| BW-Flooding-compartment-sup | BW-Flooding-compartment-sup | — | SI_UNIT(.MILLI.,.METRE.) | 0.005 | 276 | 1 | 8547 |
| BW-section-bow | BW-section-bow | — | SI_UNIT(.CENTI.,.METRE.);SI_UNIT(.MILLI.,.METRE.) | 0.01 | 580 | 0 | 10018 |
| MD-Compart-02A-mtu | MD-Compart-02A-mtu | 1.0 | SI_UNIT(.MILLI.,.METRE.) | 0.005 | 3828 | 2 | 58206 |
| MD-Control-power-room | MD-Control-power-room | 1.0 | SI_UNIT(.MILLI.,.METRE.) | 0.005 | 2857 | 8 | 73468 |
| MD-MTU-16V-652-MB81 | MD-MTU-16V-652-MB81 | 1000.0 | SI_UNIT($,.METRE.) | 1.0E-08 | 1093 | 0 | 68319 |
| MD-Medio-Stern | MD-Medio-Stern | 1.0 | SI_UNIT(.CENTI.,.METRE.);SI_UNIT(.MILLI.,.METRE.) | 0.01 | 10995 | 14 | 196231 |
| MD-swbd-panel-0A1w | MD-swbd-panel-0A1w | 1000.0 | SI_UNIT($,.METRE.) | 1.0E-08 | 647 | 0 | 16510 |
| VM-vela-Mast | VM-vela-Mast | 1.0 | SI_UNIT($,.METRE.) | 1.0E-08 | 263 | 0 | 8222 |
| submarine-Tr-1700-S42-vela-Mast | VM-vela-Mast | — | SI_UNIT($,.METRE.) | 1.0E-08 | 155 | 0 | 3147 |
| TOTAL | nine-step-exports | mixed | mixed | mixed | 20694 | 25 | 442668 |

`join_scale` is the W5/W9 per-export raw→mm scale from `p32_w9_step_oracle_join.py`
(`JOIN_SCALES`); `—` means no absolute-frame check (outlier-polluted cloud or
foreign frame).

## CATIA export conventions

**Units.** The length clause is not uniform: `MD-MTU-16V-652-MB81`,
`MD-swbd-panel-0A1w`, `VM-vela-Mast` and `submarine-Tr-1700-S42-vela-Mast`
declare `SI_UNIT($,.METRE.)`; `MD-Compart-02A-mtu` and
`MD-Control-power-room` declare `SI_UNIT(.MILLI.,.METRE.)`;
`BW-section-bow` and `MD-Medio-Stern` carry both `.CENTI.` and `.MILLI.`
metre clauses; `BW-Flooding-compartment-sup` carries `.MILLI.` only. This
matches the W5 finding that the writer's unit clauses are inconsistent and
the per-file scale has to be recorded rather than trusted.

**Uncertainty.** `UNCERTAINTY_MEASURE_WITH_UNIT` is 0.005 mm for
`BW-Flooding-compartment-sup`, `MD-Compart-02A-mtu` and
`MD-Control-power-room`; 0.01 mm for `BW-section-bow` and `MD-Medio-Stern`;
1.0E-08 mm for `MD-MTU-16V-652-MB81`, `MD-swbd-panel-0A1w`, `VM-vela-Mast`
and `submarine-Tr-1700-S42-vela-Mast` (several values can coexist in one
file; the CSV keeps every distinct value).

**Cylinders: one 360° face vs two 180° faces.** Across the nine exports the
catalog records 18,700 single-face 360° cylinders and 19,468 co-cylindrical
two-face groups. The convention is per export, not global:
`MD-Medio-Stern` (17,215 single / 261 paired) and `BW-section-bow`
(1,485 / 19) mostly export whole cylinders as one face, while
`MD-Compart-02A-mtu` (0 / 7,174), `MD-MTU-16V-652-MB81` (0 / 6,732),
`MD-Control-power-room` (0 / 3,174), `MD-swbd-panel-0A1w` (0 / 761),
`BW-Flooding-compartment-sup` (0 / 665), `VM-vela-Mast` (0 / 525) and
`submarine-Tr-1700-S42-vela-Mast` (0 / 157) export only split halves.

## Oracle ceiling by surface band

Cumulative bands, exactly one per solid: `planar_only` (planes only) →
`planar_cyl` (+ cylinders) → `five_analytic` (+ cones/spheres/tori) →
`analytic_plus_bspline` (+ `B_SPLINE_SURFACE_WITH_KNOTS`) →
`other_surface` (any other surface entity).

Face totals: 336,675 `PLANE` (76.0559%), 95,483 `CYLINDRICAL_SURFACE`
(21.5699%), 3,555 `CONICAL_SURFACE` (0.8031%), 359 `SPHERICAL_SURFACE`
(0.0811%), 4,031 `TOROIDAL_SURFACE` (0.9106%), 1,886
`B_SPLINE_SURFACE_WITH_KNOTS` (0.4261%) and 679 other (0.1534%).

| step_file | n_plane | n_cylindrical | n_conical | n_spherical | n_toroidal | n_bspline | n_other_surface | cyl_single_360_faces | cyl_paired_180_groups |
|---|---|---|---|---|---|---|---|---|---|
| BW-Flooding-compartment-sup | 4311 | 3306 | 268 | 47 | 382 | 135 | 98 | 0 | 665 |
| BW-section-bow | 4876 | 2998 | 105 | 45 | 1416 | 565 | 13 | 1485 | 19 |
| MD-Compart-02A-mtu | 43756 | 14450 | 0 | 0 | 0 | 0 | 0 | 0 | 7174 |
| MD-Control-power-room | 62258 | 10743 | 396 | 62 | 8 | 1 | 0 | 0 | 3174 |
| MD-MTU-16V-652-MB81 | 34163 | 30036 | 2224 | 144 | 1592 | 160 | 0 | 0 | 6732 |
| MD-Medio-Stern | 168144 | 27652 | 266 | 36 | 109 | 24 | 0 | 17215 | 261 |
| MD-swbd-panel-0A1w | 13818 | 2552 | 120 | 20 | 0 | 0 | 0 | 0 | 761 |
| VM-vela-Mast | 4067 | 3011 | 146 | 5 | 288 | 396 | 309 | 0 | 525 |
| submarine-Tr-1700-S42-vela-Mast | 1282 | 735 | 30 | 0 | 236 | 605 | 259 | 0 | 157 |
| TOTAL | 336675 | 95483 | 3555 | 359 | 4031 | 1886 | 679 | 18700 | 19468 |

Band totals: `planar_only` 6,601 (31.8981%), `planar_cyl` 12,686
(61.3028%), `five_analytic` 961 (4.6439%), `analytic_plus_bspline` 333
(1.6092%), `other_surface` 113 (0.5461%) — the five bands sum to 20,694.

| step_file | solids_planar_only | solids_planar_cyl | solids_five_analytic | solids_analytic_bspline | solids_other |
|---|---|---|---|---|---|
| BW-Flooding-compartment-sup | 4 | 164 | 74 | 14 | 20 |
| BW-section-bow | 3 | 133 | 302 | 132 | 10 |
| MD-Compart-02A-mtu | 1138 | 2690 | 0 | 0 | 0 |
| MD-Control-power-room | 1188 | 1603 | 65 | 1 | 0 |
| MD-MTU-16V-652-MB81 | 264 | 477 | 332 | 20 | 0 |
| MD-Medio-Stern | 3699 | 7187 | 103 | 6 | 0 |
| MD-swbd-panel-0A1w | 301 | 326 | 20 | 0 | 0 |
| VM-vela-Mast | 2 | 76 | 56 | 72 | 57 |
| submarine-Tr-1700-S42-vela-Mast | 2 | 30 | 9 | 88 | 26 |
| TOTAL | 6601 | 12686 | 961 | 333 | 113 |

`planar_only` + `planar_cyl` = 19,287 solids (93.2009% of 20,694) need only
planes and cylinders; the exact-solid work for the remaining 1,407 solids
(6.7991%) needs at least one cone, sphere, torus, B-spline or other surface.

## W9 join: products, CATParts and walk instances

730 `(step_file, product_name)` rows, covering all 20,694 solids and
442,668 faces. 709 rows (97.1233%) resolve to at least one CATPart; 714
have an exact-name instance in the W9 walk.

| step_file | products | catpart_found | walk_instances | solids | faces |
|---|---|---|---|---|---|
| BW-Flooding-compartment-sup | 10 | 4 | 9 | 276 | 8547 |
| BW-section-bow | 68 | 66 | 66 | 580 | 10018 |
| MD-Compart-02A-mtu | 10 | 10 | 10 | 3828 | 58206 |
| MD-Control-power-room | 151 | 151 | 151 | 2857 | 73468 |
| MD-MTU-16V-652-MB81 | 180 | 179 | 179 | 1093 | 68319 |
| MD-Medio-Stern | 211 | 209 | 209 | 10995 | 196231 |
| MD-swbd-panel-0A1w | 33 | 33 | 33 | 647 | 16510 |
| VM-vela-Mast | 40 | 30 | 30 | 263 | 8222 |
| submarine-Tr-1700-S42-vela-Mast | 27 | 27 | 27 | 155 | 3147 |
| total | 730 | 709 | 714 | 20694 | 442668 |

CATPart matching is exact stem first, then separator-delimited prefix
(`-`/`_`) because CATIA part files carry suffixes the STEP product name
lacks (`-YL`, `-YR`, `-G`); several matches are semicolon-joined in
`catpart_stem`.

**OCCT volume.** `occt_volume_status` is `occt_unavailable` for eight
exports and `skipped_size` for `MD-Medio-Stern` (the 314 MB export exceeds
the 200 MB cap); the `TOTAL` row reads `occt_unavailable;skipped_size`.
`~/.local/share/catpart-occ/bin/python` did not exist in this run (the
parallel `cp-00` preflight owns it), so the catalog did not fail and did
not compute volumes.

## What each detector does NOT discriminate

Per the `dispatch-recipes.md` rule, one explicit line per detector:

- **Product ownership** (ABSR → SR → SDR → PDS → PD → formation → PRODUCT) does NOT discriminate solids when an ABSR is not linked into that chain (they would get `product_name` empty), does NOT distinguish two `PRODUCT` entities that reuse a name, and says nothing about assembly placement.
- **Unit/uncertainty reader** does NOT convert coordinates and does NOT choose a scale: it records the declared `SI_UNIT` clauses and every distinct `UNCERTAINTY_MEASURE_WITH_UNIT` value verbatim; inconsistent clauses in one file stay listed together.
- **360° cylinder detector** (a closed circle edge, or two circle edges whose union closes on the same vertex pair in one face) DOES NOT discriminate the angular extent of a single open arc (a 90° and a 180° face both read as partial), does NOT see two half faces as one 360° face, and does NOT inspect a face whose circle edges are in different loops.
- **Paired-180 grouping** (co-cylindrical faces grouped by `(origin, axis, radius)` rounded to 1e-6, group size exactly 2, both non-full) DOES NOT verify that each face is exactly 180° nor that the two arcs are complementary, ignores groups of 3 or more (quarter splits), and rounding could merge coincident but distinct surfaces.
- **Ceiling band** is a surface-entity-name classification: it does NOT measure geometric validity, face area, orientation or whether a surface is correctly parameterized, and it folds `RATIONAL_B_SPLINE_SURFACE_WITH_KNOTS`, `SURFACE_OF_REVOLUTION` and `SURFACE_OF_LINEAR_EXTRUSION` into `other_surface`.
- **Join** (CATPart by exact stem or separator-delimited prefix; walk by exact instance name) does NOT resolve which of several CATPart matches is the intended one (all are kept), does NOT fuzzy-match renamed parts, and `walk_instances` counts exact-name walk rows only, so sub-product leaves outside the name-table walk read as zero.
- **OCCT volume** does NOT run when the OCCT interpreter is absent or the export exceeds the size cap; a row with `occt_unavailable`/`skipped_size` carries no volume, not a zero volume.
