---
sources:
  - docs/evidence/data/dyn-852-n305-d2-records.csv
  - docs/evidence/data/dyn-852-n305-files.csv
  - docs/evidence/data/dyn-852-n305-chains.csv
  - docs/evidence/data/dyn-852-n305-exact-parts.csv
  - docs/evidence/data/dyn-852-n305-claims.csv
---
# dyn-852: SRF-07 extrusion store records (0xd2): direction, profile chains and exact emitter support (2026-12-17)

Issue #831 (N-305, parent #826; map #798). Related emitter ticket: #861 (N-445).

## Question

Does the Dev E5 store graph carry the SRF-07 extrusion record class `0xd2`,
with one profile-curve reference and a direction vector? For every `0xd2`
record: does its payload close a layout law, which profile chains exist and
evaluate, do profile points lie in one plane, do L2 mesh vertices lie on the
extrusion surface inside the record's `v` window, and does the exact emitter
produce a `SURFACE_OF_LINEAR_EXTRUSION` on the parts that carry `0xd2`?

## Method and reproduce

The frame is the 1381 Dev CATParts in `manifests/corpus-manifest.csv`
(`split=dev`, `kind=part`); each was sha256-verified, none was missing, and
held-out v2 was never opened (ADR-0005). The builder walks the admitted E5
record index (`e5_planar._record_index`) of every part plus the located store
spans (`curve_index._store_spans`), and writes five CSVs under
`docs/evidence/data/`:

* `dyn-852-n305-d2-records.csv` — one row per class-0xd2 record (163 rows);
  layout fields, profile chain/evaluability/refusal reason, shipped
  `_d2_basis` acceptance, planarity deviation and L2 vertex support counts.
* `dyn-852-n305-files.csv` — one row per Dev part read (1381 rows); E5 index,
  located-store record count, face count and `0xd2` face/class counts.
* `dyn-852-n305-chains.csv` — per profile-chain totals and refusal reasons.
* `dyn-852-n305-exact-parts.csv` — exact-path run on the 32 parts with a
  face-referenced `0xd2` record.
* `dyn-852-n305-claims.csv` — claim rows and ADR-0009 labels.

Layout law: the payload remainder after one reference is 80 bytes:
unit direction `d` (`|d·d−1| <= 1e-9`), `(v_min, v_max, 1.0)` with
`v_min < v_max`, `(0, slot_b, u_limit)` with `0 <= slot_b <= u_limit` and
`u_limit > 0`, and tail pair `(1, k)` with `k >= 1`.

Profile evaluation reads the existing parsers read-only: `0x82` / `0x78`
3D curves (`dyn820_crv06_bspline_curves`), `0xaa` / `0xa0` / `0x98` 2D
p-curves on a `0xc8` plane through `c0` wrappers, `e5_planar._spline_a0`,
`e5_planar._ellipse98`, and two builder-local readings that are not shipped:
the 0xa0 trailer-subrange domain and the partial-ellipse `0x98` form
(`dyn826_srf06_revolution_store.ellipse_partial`). Every record is labelled
`evaluable` or with its refusal reason; no parser in `src/` changed.

Planarity samples 128 points over the profile domain and measures the
largest distance to the best plane through the sample set (`<= 1e-6` mm).
Vertex support takes the L2 mesh unique vertices (`export_mesh_with_faces`)
and measures the perpendicular distance to the sampled profile polyline in
the plane perpendicular to unit `d` (`<= 1e-3` mm, `surface_fit.TOL_MM`); a
supporting vertex is in the `v` window when its coordinate along `d` minus
the interpolated profile coordinate lies in `[v_min, v_max]` (slack
`1e-6 * max(1, |v_min|, |v_max|)`).

`--exact` runs the shipped exact path (`export_mesh_with_faces` then
`refine_face_groups`) on the 32 face-referenced `0xd2` parts with a 300 s
per-part cap and records the fitted entity counts. `--scan` and `--exact`
ran on the Build VM; `--check` is corpus-free.

```sh
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py \
    --scan --corpus-root /home/alan/dev/catpart-corpus --jobs 8
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py \
    --exact --corpus-root /home/alan/dev/catpart-corpus --jobs 8
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py --check
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn852_n305_srf07_extrusion_store.py --selftest
```

## Result

<!-- dyn-852:result-table:begin (written by the builder from the CSV; do not edit) -->
### Profile chains
| chain | records | files | face_referenced | layout_ok | evaluable | a0_subrange_variant | ellipse_partial_variant | refused_plane_basis | refused_a0_shape | refused_missing | refused_unsupported | refused_other |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 0x6e>0xc0>0xa0>0xc8 | 8 | 2 | 0 | 8 | 0 | 0 | 0 | 0 | 0 | 0 | 8 | 0 |
| 0x82 | 31 | 1 | 31 | 31 | 31 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 0xa0>0xc8 | 24 | 6 | 22 | 24 | 22 | 6 | 0 | 2 | 0 | 0 | 0 | 0 |
| 0xbf | 1 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 0 |
| 0xc0>0x78 | 18 | 9 | 4 | 18 | 18 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| 0xc0>0x98>0xc8 | 12 | 7 | 12 | 12 | 12 | 0 | 3 | 0 | 0 | 0 | 0 | 0 |
| 0xc0>0xa0>0xc8 | 17 | 13 | 17 | 17 | 14 | 0 | 0 | 1 | 2 | 0 | 0 | 0 |
| 0xc0>0xaa>0xc8 | 51 | 9 | 46 | 51 | 34 | 0 | 0 | 17 | 0 | 0 | 0 | 0 |
| missing | 1 | 1 | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |

### Claims
| claim | observations | passes | rate | label |
|---|---:|---:|---:|---|
| DYN852_files_read | 1381 | 1381 | 1.000000 | fact |
| DYN852_e5_index_dev | 1381 | 875 | 0.633599 | fact |
| DYN852_e5_in_store_spans | 1381 | 0 | 0.000000 | negative |
| DYN852_d2_layout | 163 | 163 | 1.000000 | confirmed |
| DYN852_d2_face_referenced | 163 | 134 | 0.822086 | fact |
| DYN852_d2_slot_b_zero | 163 | 150 | 0.920245 | candidate |
| DYN852_d2_shipped_basis | 163 | 5 | 0.030675 | fact |
| DYN852_d2_profile_evaluable | 163 | 131 | 0.803681 | candidate |
| DYN852_d2_profile_planar | 131 | 131 | 1.000000 | confirmed |
| DYN852_d2_vertex_support | 131 | 77 | 0.587786 | candidate |
| DYN852_d2_presence_dev | 1381 | 32 | 0.023172 | candidate |
| DYN852_d2_presence_l2pass_dev | 1033 | 26 | 0.025169 | candidate |
| DYN852_exact_ran | 32 | 32 | 1.000000 | fact |
| DYN852_exact_extrusion_emitted | 32 | 0 | 0.000000 | negative |
<!-- dyn-852:result-table:end -->

The E5 walk finds 163 class-0xd2 records in the Dev corpus, 134 of them
referenced by a face; 32 Dev parts carry a face-referenced 0xd2 surface and
26 of the 1033 L2-pass Dev parts do (claims `DYN852_d2_presence_dev`,
`DYN852_d2_presence_l2pass_dev`). No class-0xd2 record lives in a located
store span (`DYN852_e5_in_store_spans`: 0 records); the records live in the
CATPrtCont E5 graph.

All 163 records close the 80-byte layout law (`DYN852_d2_layout`, confirmed
163/163); 150 have `slot_b == 0` and 13 carry a nonzero `slot_b` variant with
`0 < slot_b <= u_limit` (`DYN852_d2_slot_b_zero`, candidate). The shipped
`e5_planar._d2_basis` accepts 5 of the 163 records
(`DYN852_d2_shipped_basis`), all in the `0xc0>0x98>0xc8` full-ellipse chain;
the 17 `0xc0>0xaa>0xc8` records refused by a plane basis and the other
chains are outside its closed gate.

Profile evaluation succeeds on 131 of the 163 records
(`DYN852_d2_profile_evaluable`, candidate), including 6 `0xa0` trailer
subrange readings and 3 partial-ellipse readings. The chain table shows the
refusals: 20 plane-basis refusals (17 `0xc0>0xaa>0xc8`, 2 `0xa0>0xc8`,
1 `0xc0>0xa0>0xc8`), 2 `0xa0` shape variants, 9 unsupported chains
(8 `0x6e>0xc0>0xa0>0xc8` and 1 `0xbf`) and 1 missing target. Every
evaluable profile is planar within `1e-6` mm (`DYN852_d2_profile_planar`,
confirmed 131/131). The extrusion surface passes vertex support on 77 of
the 131 evaluable records (`DYN852_d2_vertex_support`, candidate); the CSV
sums 6088 vertices on the surface and 5564 inside the `v` window.

On the 32 face-referenced parts the exact path finished in 32/32
(`DYN852_exact_ran`) and emitted `SURFACE_OF_LINEAR_EXTRUSION` on 0/32
parts (`DYN852_exact_extrusion_emitted`, negative). `surface_fit` has no
extrusion fitter and `exact_types.ALLOWED_ENTITIES` does not include the
entity; the exact emitter support is tracked by #861.

## What this does NOT show

* Dev only (1381 CATParts; 0 missing locally) and only the admitted E5 runs;
  parts whose E5 index does not build (506/1381) cannot show a 0xd2 record,
  and records outside the E5 runs (a5-family frames, BR3 `33 3X`, CGM bulk)
  are not looked at. The located-store spans carry no admitted e5 0d record.
* Refused chains are not decoded: 8 `0x6e` wrapper, 1 `0xbf` circle/composite
  chain, 1 missing target, 2 `0xa0` shape variants and 20 plane-basis
  refusals leave 32 records without support measurements. The 0xa0
  trailer-subrange and partial-ellipse readings are builder-local evidence,
  not shipped parser changes.
* The 2D profile chains lie on a plane by construction; planarity is an
  independent check only for the 3D `0x82` / `0x78` chains. Vertex support
  counts vertices per record, so a vertex may be counted for more than one
  record and the CSV sums are not unique vertices. It checks the sampled
  polyline at `1e-3` mm, not exact curve distance.
* The `slot_b` meaning, the tail `k` and the `direction`/window semantics
  beyond the measured point formula are not decoded. The exact cross-check
  stops at `refine_face_groups`; no STEP is emitted or validated, no fitness
  row moves and no L2 pass is claimed. No `src/` file changed, so Python ≡
  Rust parity is not re-run.

## Reopen criterion (ADR-0008)

Re-run the builder and compare with `--check` when an updated manifest or
corpus adds a 0xd2 layout outside the 80-byte law, a profile chain that this
census refuses, or a changed `e5_planar._d2_basis` acceptance; the claims and
chain rows must be regenerated. When #861 lands an extrusion fitter or
`ALLOWED_ENTITIES` admits `SURFACE_OF_LINEAR_EXTRUSION`, rerun `--exact`:
`DYN852_exact_extrusion_emitted` is the measured gate and `--check` fails
until its claim is updated.

## Sources

- `docs/evidence/data/dyn-852-n305-d2-records.csv` (163 records, generated)
- `docs/evidence/data/dyn-852-n305-files.csv` (1381 Dev parts, generated)
- `docs/evidence/data/dyn-852-n305-chains.csv` (profile chains, generated)
- `docs/evidence/data/dyn-852-n305-exact-parts.csv` (32 exact rows, generated)
- `docs/evidence/data/dyn-852-n305-claims.csv` (14 claims, generated)
- `scripts/triage/build_dyn852_n305_srf07_extrusion_store.py`
- `scripts/triage/dyn820_crv06_bspline_curves.py`
- `scripts/triage/dyn826_srf06_revolution_store.py`
- `docs/evidence/2026-12-15-dyn-826-srf06-revolution-store.md`
- `docs/evidence/2026-12-14-dyn-820-crv06-bspline-curves.md`
- `docs/evidence/2026-12-11-e5-planar-body.md`
- `manifests/corpus-manifest.csv`
- `docs/adr/0001-fitness-protocol.md`, `docs/adr/0005-split-hygiene-and-held-out-policy.md`, `docs/adr/0008-honest-negative-evidence-policy.md`, `docs/adr/0009-semantic-map-confidence-and-no-invention.md`
- Issue #831, parent #826, emitter issue #861
