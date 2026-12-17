---
sources:
  - docs/evidence/data/dyn-850-n210-store-topology.csv
  - docs/evidence/data/dyn-850-n210-nodes.csv
---
# dyn-850: Store-present topology-payload parts: no pool in any container and no see-body fallback mesh (2026-12-17)

Issue #808 (N-210, parent #806); map #798.

## Question

The seven Dev `store-ausente` parts of issue #808 carry topology tokens (`04 04 fd ff` node records, no pool, no vertex records) in dyn-151. For each part, can the located span's node records reference a pool in another container, or does any geometry route (store, see-body compact face-GP, face-GP, display carriers) produce a mesh? If not, each part is a documented negative with the exact bytes checked; if geometry is found, it should route through the existing see-body fallback and pass L2 without regression.

## Method and reproduce

The frame is the seven Dev `kind=part` rows of issue #808: the dyn-129 `store-ausente` failures with dyn-151 `evidence_class = topology` (five `empty-geometry-store` and two `missing-geometry-store`). Each payload is sha256-verified against `manifests/corpus-manifest.csv`; held-out v2 is never opened (ADR-0005).

`scripts/triage/build_dyn850_n210_store_topology.py --scan --corpus-root DIR` reads each part and:

1. recomputes the dyn-151 candidate spans (located store bodies, self-named catalogs, outer wrapper), and matches the located sources, pool, vertex and node counts against `docs/evidence/data/dyn-151-store-probes.csv`;
2. walks every `04 04 fd ff` node record in those spans, classifies it with the dyn-842 node classes (`vertex`, `directory`, `list-walk-exact`, `list-template`, `list-other`, `attribute`, `other`), records the offset, size, header floats, id and raw `01 06` token occurrences in `dyn-850-n210-nodes.csv`, and counts valid `01 06` pool groups (`pool.FULL_WRAP` + `POOL_SUBKIND`) over the spans, the `CATSeeBodyCont` block and the whole file;
3. probes every `CATSeeBodyCont` block with `store.locate_store(container=CONTAINER_SEEBODY)` and records its bytes, node records, valid pool groups and bag-rep tokens;
4. runs the shipped exporter (`build_export`) to record the L2 error class and triangle count, and probes `seebody_gp.scan_part`, `face_gp.scan_part`, facet records and the per-part verdict/reopen criterion in `dyn-850-n210-store-topology.csv`.

`--check` reads the two committed CSVs only, validates the frame, the dyn-129/dyn-151 matches, the node rows and the verdicts, and rebuilds the Result table without corpus access.

```sh
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn850_n210_store_topology.py \
    --scan --corpus-root /home/alan/dev/catpart-corpus
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn850_n210_store_topology.py --check
```

## Result

<!-- dyn-850:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | path | census_error_class | spans_located | node_records | located_pool_groups | file_pool_groups | see_body_nodes | see_body_pool_groups | seebody_scan | export_error_class | verdict | reason_class |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 3590d6f9f029 | sample/CAACommonLayoutItf.edu/CNext/resources/graphic/CAACloPspEduIn/WELD-W1.CATPart | empty-geometry-store | 3 | 2 | 0 | 0 | 0 | 0 | none | empty-geometry-store | documented-negative | empty-store-topology-only |
| 540d2d33d9e9 | 3DjiexiCAA/tests/caa_completion/fixtures_manual/gsd_analytic_elements.CATPart | empty-geometry-store | 3 | 18 | 0 | 0 | 0 | 0 | none | empty-geometry-store | documented-negative | empty-store-topology-only |
| 67b37d06c40d | 3DjiexiCAA/tests/caa_completion/fixtures_manual/negative_empty_surface_imported.CATPart | empty-geometry-store | 3 | 14 | 0 | 0 | 0 | 0 | none | empty-geometry-store | documented-negative | empty-store-topology-only |
| 7bd0eeed0006 | online/CAAScdStrUseCases/samples/grille/grid.CATPart | missing-geometry-store | 1 | 35 | 0 | 0 | 35 | 0 | none | missing-geometry-store | documented-negative | missing-store-see-body-no-pool |
| b859a61d1ab6 | 连接关系示例数据/连接关系示例数据/550.000_NOTE A.CATPart | empty-geometry-store | 3 | 43 | 0 | 0 | 0 | 0 | none | empty-geometry-store | documented-negative | empty-store-topology-only |
| e87d1693be70 | sample/CAACommonLayoutItf.edu/CNext/resources/graphic/CAACloPspEduIn/BENDABLE-PIPE-BW-4in.CATPart | empty-geometry-store | 3 | 2 | 0 | 0 | 0 | 0 | none | empty-geometry-store | documented-negative | empty-store-topology-only |
| ed72c188c83a | online/CAAScdInfUseCases/samples/CAAInfReadDocument.CATPart | missing-geometry-store | 1 | 1 | 0 | 0 | 1 | 0 | none | missing-geometry-store | documented-negative | missing-store-see-body-no-pool |
<!-- dyn-850:result-table:end -->

**All seven parts are documented negatives; none produced geometry and no source change ships.** The five `empty-geometry-store` parts each locate a shipped `CATStdCont` store (plus the self-named catalog and outer wrapper) and carry 2, 18, 14, 43 and 2 node records; the two `missing-geometry-store` parts (`grid.CATPart` and `CAAInfReadDocument.CATPart`) have only the `outer:trimmed` span and carry 35 and 1 node records in `CATSeeBodyCont`. Across all seven, the node CSV has 115 rows: 70 `attribute`, 16 `other`, 14 `vertex`, 11 `list-template` and 4 `directory`. The node payloads contain 18 raw `01 06` byte pairs, but there is no valid pool group (`FULL_WRAP` plus `POOL_SUBKIND`) in any located span, `CATSeeBodyCont` block or whole file: `located_pool_groups = 0`, `see_body_pool_groups = 0` and `file_pool_groups = 0` on every row, so no node record can reference a pool in another container.

Every part has one `CATSeeBodyCont` block (728, 782, 758, 4552, 1524, 730 and 4550 bytes). None of those blocks locates a store (`see_body_store_located = no`), and none carries a valid pool group; `grid.CATPart` has 35 see-body nodes and 41 bag-rep tokens and `CAAInfReadDocument.CATPart` has 1 see-body node, yet `seebody_gp.scan_part` returns no mesh on both. All seven have zero facet records, `face_gp_scan = none`, `seebody_scan = none` and `export_triangles = 0`; the exporter returns exactly the dyn-129 error class for each part (five `empty-geometry-store`, two `missing-geometry-store`). Because no geometry was found, the see-body fallback was not changed and no L2 pass is claimed.

## What this does NOT show

* The node rows classify the `04 04 fd ff` records with the shipped dyn-842 classes and list their offsets, sizes, header floats, ids and raw `01 06` token counts. Unknown node payloads are counted as `other` and not decoded into geometry; raw `01 06` token hits are not valid pool groups (the valid pool-group check is 0 across every file).
* The probe checks the dyn-151 candidate spans, every `CATSeeBodyCont` block and the whole file for valid pool groups, and runs the shipped exporter, see-body and face-GP scans. It does not exhaustively scan arbitrary `CGMGeom` bytes for an unknown geometry framing; the open criterion names a new carrier there.
* No decoder/exporter code changed and no fitness row moves; only the seven Dev parts are in frame and no held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Reopen if a later part or re-measurement shows a valid store locator hit in a container, a valid `01 06` pool group, or a documented node/see-body/face-GP law that turns these node records into a mesh; re-run the builder against the updated manifest and compare the committed CSVs with `--check`. The node classification is a census of the shipped node classes, not a decoder for unknown node payloads.

## Sources

- `docs/evidence/data/dyn-850-n210-store-topology.csv` (7 rows, generated)
- `docs/evidence/data/dyn-850-n210-nodes.csv` (all node records, generated)
- `scripts/triage/build_dyn850_n210_store_topology.py`
- `docs/evidence/data/dyn-129-census.csv`
- `docs/evidence/data/dyn-151-store-probes.csv`
- `docs/evidence/data/dyn-151-store-probes-blocks.csv`
- `manifests/corpus-manifest.csv`
- `docs/evidence/2026-12-12-dyn-151-l2-store-probes.md`
- `docs/evidence/2026-12-15-dyn-842-no-e5-topology-verdicts.md`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`, `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #808
