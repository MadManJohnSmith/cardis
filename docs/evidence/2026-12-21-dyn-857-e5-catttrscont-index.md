---
sources:
  - docs/evidence/data/dyn-857-e5-catttrscont-parts.csv
  - docs/evidence/data/dyn-857-e5-catttrscont-containers.csv
  - docs/evidence/data/dyn-857-e5-catttrscont-claims.csv
  - docs/evidence/data/dyn-857-e5-catttrscont-refusals.csv
  - docs/evidence/data/ab-27da570-98bb8e8-all-dev.csv
---
# dyn-857: the E5 index reads CATTTRSCont when CATPrtCont is empty (2026-12-21)

Issue #1144, found while working on #829.
`src/catpart/geometry/grid.py` and `e5_planar.py` change, so the Rust twin
`port/src/geometry/{grid,e5_planar}.rs` changes with them.

## Question

`grid.regions` has only ever read the `CATPrtCont` block, but early files keep
the standard B-rep E5 stream in `CATTTRSCont`. If the E5 record index reads
`CATTTRSCont` when `CATPrtCont` yields no record, how many Dev parts gain an
index, how many gain a planar mesh, and does any part lose its L2 pass? And
why does `89fad3db7102` still not decode after the fallback?

## Method and reproduce

Frame: the Dev CATParts of `manifests/corpus-manifest.csv` (`split=dev`,
`kind=part`); held-out rows are never opened (ADR-0005), every read part is
sha256-checked against the manifest.

The rule: `_record_index` reads `CATPrtCont` first and `CATTTRSCont` only when
that yields no record at all. `_record_index` fails closed on a repeated id,
and merging the two containers could repeat one, so the fallback is never a
merge; the claim table measures that no Dev part carries records in both.

The census walks every storage block of every Dev part, counts admitted
`e5 0d` records per container, and rebuilds the E5 index and the planar mesh
before (`CATPrtCont` only) and after (fallback). The L2 A/B over all Dev parts is `docs/evidence/data/ab-27da570-98bb8e8-all-dev.csv` (R-EXPORT seam, L2 gate), written by `scripts/agents/ab_run.py --base origin/main --head <sha> --sample all-dev --level l2 --runner vm`.

```sh
.venv/bin/python scripts/triage/build_dyn857_e5_catttrscont_index.py --list > /tmp/parts.txt
xargs -P 12 -I{} cb-slot .venv/bin/python scripts/triage/build_dyn857_e5_catttrscont_index.py \
    --part {} --out .runtime/dyn857 < /tmp/parts.txt
.venv/bin/python scripts/triage/build_dyn857_e5_catttrscont_index.py --aggregate --out .runtime/dyn857
.venv/bin/python scripts/triage/build_dyn857_e5_catttrscont_index.py --check
```

`--check` is corpus-free: it re-reads the committed CSVs and re-derives every claim.

The Rust twin has a unit test for the same rule in `port/src/geometry/e5_planar.rs`.

## Result

Container census over the Dev parts:

<!-- dyn-857:containers-table:begin -->
| container | parts | records | unique_ids | parts_index_empty |
|---|---|---|---|---|
| CATPrtCont | 876 | 2526383 | 2526217 | 1 |
| CATCtorProxyCont | 38 | 498 | 498 | 0 |
| CATTTRSCont | 26 | 38514 | 38514 | 26 |
| CATDrwCont | 7 | 351 | 351 | 0 |
| CAT2DLCont | 2 | 264 | 264 | 0 |
<!-- dyn-857:containers-table:end -->

<!-- dyn-857:claims-table:begin -->
| claim | observations | passes | rate | label |
|---|---|---|---|---|
| DYN857_files_read | 1381 | 1381 | 1.000000 | fact |
| DYN857_catttrscont_parts | 1381 | 26 | 0.018827 | fact |
| DYN857_both_containers | 26 | 0 | 0.000000 | negative |
| DYN857_catttrscont_gained_index | 506 | 26 | 0.051383 | fact |
| DYN857_noindex_before | 1381 | 506 | 0.366401 | fact |
| DYN857_other_container_parts | 1381 | 47 | 0.034033 | fact |
| DYN857_mesh_gained | 1381 | 4 | 0.002896 | fact |
| DYN857_mesh_closed_oriented | 4 | 4 | 1.000000 | confirmed |
| DYN857_mesh_lost | 1381 | 0 | 0.000000 | negative |
| DYN857_l2_gained | 1381 | 2 | 0.001448 | fact |
| DYN857_l2_lost | 1381 | 0 | 0.000000 | negative |
<!-- dyn-857:claims-table:end -->

`89fad3db7102` (`online/CAAScdAsmUseCases/samples/NewScrew.CATPart`) gains an
index from `CATTTRSCont` but still decodes no mesh: its index carries
`0xcc` (torus) and `0x97` (arc) records (refusals CSV), and `_decode_face`
accepts only plane, cylinder, cone and extrusion while `_decode_edge`
refuses that arc edge. That is a decoder gap, not a container gap.

## What this does NOT show

* Only `CATTTRSCont` is added to the E5 planar index. `CATCtorProxyCont`,
  `CATDrwCont` and `CAT2DLCont` also carry admitted E5 records in Dev parts
  (container table) and are still not read by this route; the other
  `grid.regions` callers keep the `CATPrtCont` default unchanged.
* An E5 mesh is not an L2 pass: the L2 column of the A/B is the gate's verdict.
* Parts whose file is missing or whose sha256 differs are reported, never run.
* The census is geometry-level for `closed`/`manifold`/`oriented`; it does
  not re-run the exact-STEP metric, and no L1/L2/L3 rate is moved by this note.

## Reopen criterion (ADR-0008)

Re-run the census and the A/B when the manifest or corpus changes, when
another container is added to the index, or when `_decode_face`/`_decode_edge`
gain a form. `--check` fails as soon as a claim changes; any `lost` row in the
A/B reopens the rule.

## Sources

- `docs/evidence/data/dyn-857-e5-catttrscont-parts.csv` (one row per Dev part)
- `docs/evidence/data/dyn-857-e5-catttrscont-containers.csv` (one row per container)
- `docs/evidence/data/dyn-857-e5-catttrscont-claims.csv` (claim rows, ADR-0009 labels)
- `docs/evidence/data/dyn-857-e5-catttrscont-refusals.csv` (record classes of the parts that gain an index from `CATTTRSCont` and do not mesh)
- `docs/evidence/data/ab-27da570-98bb8e8-all-dev.csv` (all-dev L2 A/B)
- `scripts/triage/build_dyn857_e5_catttrscont_index.py`
- `scripts/agents/ab_run.py`
- `manifests/corpus-manifest.csv`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`, `docs/adr/0008-honest-negative-evidence-policy.md`, `docs/adr/0009-semantic-map-confidence-and-no-invention.md`
- Issue #1144
