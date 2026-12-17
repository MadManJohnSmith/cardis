---
sources:
  - docs/evidence/data/dyn-849-n240-no-link-shadow.csv
  - docs/evidence/data/dyn-849-n240-e5-classes.csv
  - docs/evidence/data/dyn-849-n240-duplicate-pairs.csv
  - docs/evidence/data/dyn-849-n240-pass-controls.csv
---
# dyn-849: E5 bodies with no class-1 link: class 0xf4 owner, identical duplicate E5 graphs, and a no-op largest-body shadow rule (2026-12-17)

Issue #819 (N-240, parent #806); map #798.

## Question

The ten Dev `e5-candidate-no-link` parts carry E5 records and class-8 body records but zero class-1 links. Do the duplicate-model pairs differ only in names or timestamps? On `1cb43c32e512` (`Sample_Part`), which E5 classes are present and which class owns a class-8 body when class 1 is absent? Does the shadow rule "largest closed body wins" (ignoring the class-1 link) turn any of the ten into a manifold mesh, and does it change any of the 1,280 Dev L2 passes? A positive shadow result would be a candidate law; a zero-gain result is a documented negative.

## Method and reproduce

The frame is the ten Dev `kind=part` rows of issue #819, matched against `manifests/corpus-manifest.csv`, `docs/evidence/data/dyn-129-census.csv` (`disposition == e5-candidate-no-link`), and the pinned accepted report `fitness/reports/20261212T020324Z-9a461f.json` (empty-mesh failure). No held-out file is opened (ADR-0005).

`scripts/triage/build_dyn849_n240_no_link_shadow.py --scan --corpus-root DIR` sha256-verifies each report/manifest payload and:

1. indexes the E5 records with the shipped `catpart.geometry.e5_planar._record_index` law, writes every class present per part to `dyn-849-n240-e5-classes.csv`, and counts incoming references to each class-8 body ID by referencing record class (identifying the owner class when class 1 is absent);
2. evaluates the shadow rule over every class-8 body, without the class-1 link, using the shipped `e5_planar._decode_body` closure/manifold/orientation checks; the largest face-count body wins, with the existing tie law (all tied largest bodies must decode to the same mesh signature); the per-part result is in `dyn-849-n240-no-link-shadow.csv`;
3. byte-compares the two duplicate-model pairs with `catpart.diff.version_diff.diff_versions(mesh=True)` and by comparing their ordered and multiset E5 record payloads; the result is in `dyn-849-n240-duplicate-pairs.csv`;
4. applies the same shadow rule to every Dev `kind=part` L2 pass of the pinned accepted report and records the per-part current-vs-shadow result in `dyn-849-n240-pass-controls.csv` (1,280 rows).

`--check` reads the four committed CSVs only, validates the frame, class sums, owner references, shadow and pair invariants, the 1,280 control rows and zero changes, and rebuilds the four Result tables without corpus access.

```sh
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn849_n240_no_link_shadow.py \
    --scan --corpus-root /home/alan/dev/catpart-corpus
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn849_n240_no_link_shadow.py --check
```

## Result

<!-- dyn-849:primary-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | path | e5_records | link_records | body_records | body_incoming_classes | largest_body_faces | largest_body_ties | shadow_manifold | shadow_reason | verdict_reason |
|---|---|---|---|---|---|---|---|---|---|---|
| 17aee4b024b1 | online/CAAScdPspUseCases/samples/BENDABLE-PIPE-BW-4in.CATPart | 409 | 0 | 9 | 244:9 | 3 | 2 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| 1cb43c32e512 | online/CAAScdMaiUseCases/Sample_Part.CATPart | 266 | 0 | 5 | 244:5 | 3 | 2 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| 258b2f1b47a8 | online/CAAScdDmuUseCases/samples/piston_wireframe.CATPart | 159 | 0 | 4 | 244:4 | 1 | 4 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| 4f0dcd4a52d2 | sample/CAAGeometryVisualization.edu/InputData/CAAProperty.CATPart | 338 | 0 | 6 | 244:6 | 1 | 6 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| 61765d51d3d7 | sample/CAAPlantShipInterfaces.edu/CNext/resources/graphic/BENDABLE-PIPE-BW-4in.CATPart | 409 | 0 | 9 | 244:9 | 3 | 2 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| 8b4ff4016014 | online/CAAScdDmuUseCases/samples/rod_wireframe.CATPart | 208 | 0 | 5 | 244:5 | 1 | 5 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| 94c525cd7c08 | sample/CAAMechanicalModeler.edu/InputData/CAAAxisSystemBRep.CATPart | 267 | 0 | 6 | 244:6 | 3 | 1 | no | largest-unlinked-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| 989d1329852d | online/CAAScdPspUseCases/samples/WELD-W1.CATPart | 573 | 0 | 13 | 244:13 | 3 | 2 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| b1f88de57714 | sample/CAAPlantShipInterfaces.edu/CNext/resources/graphic/WELD-W1.CATPart | 573 | 0 | 13 | 244:13 | 3 | 2 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
| e7bc62593f30 | online/CAAScdPspUseCases/samples/StringParts/BENDABLE-PIPE-BW-2in.CATPart | 409 | 0 | 9 | 244:9 | 3 | 2 | no | tied-largest-body-not-closed | no-class1-link-and-largest-unlinked-body-not-closed |
<!-- dyn-849:primary-table:end -->

**All ten parts are documented negatives for the largest-class-8-body shadow rule.** Every part has `link_records = 0`; the class-8 body record counts run from 4 (`piston_wireframe.CATPart`) to 13 (`WELD-W1.CATPart`), and every class-8 body carries the `03 00` tail stamp (`body_tail_03_count` equals `body_records`; `body_tail_01_count` is `0`), not the `01 00` linked-body stamp. The largest class-8 bodies have 1 or 3 faces and either tie at that size or are a unique 3-face body; under the shadow rule `shadow_manifold` is `no` on all ten and no part reaches a manifold mesh (`shadow_triangles = 0`). The shadow rule changes none of the 1,280 Dev L2 passes, so no law ships and the ten stay documented negatives for this route.

### `Sample_Part` (`1cb43c32e512`) E5 classes

<!-- dyn-849:classes-table:begin (written by the builder from the CSV; do not edit) -->
| class_hex | class_dec | records | refs_to_body |
|---|---|---|---|
| 0x00 | 0 | 9 | 0 |
| 0x08 | 8 | 5 | 0 |
| 0x09 | 9 | 9 | 0 |
| 0x0a | 10 | 1 | 0 |
| 0x0c | 12 | 1 | 0 |
| 0x0d | 13 | 29 | 0 |
| 0x0e | 14 | 62 | 0 |
| 0x64 | 100 | 6 | 0 |
| 0x96 | 150 | 36 | 0 |
| 0xc0 | 192 | 31 | 0 |
| 0xc8 | 200 | 9 | 0 |
| 0xf4 | 244 | 7 | 5 |
| 0xf6 | 246 | 1 | 0 |
| 0xfe | 254 | 29 | 0 |
| 0xff | 255 | 31 | 0 |
<!-- dyn-849:classes-table:end -->

`Sample_Part.CATPart` has 15 E5 classes (all ten parts give 152 class rows in the classes CSV). The class-8 body record has 5 body IDs; only class `0xf4` (244) references those IDs, with 5 body references (its other 2 records point at class `0xf6` and class `0x0c`). No class-1 link exists. So when class 1 is absent, class `0xf4` is the class that owns the class-8 bodies in the record graph; all ten parts have the same owner pattern (`body_incoming_classes = 244:<bodies>`) and zero bodies without an incoming reference (`body_owner_missing = 0`).

### Duplicate-model byte comparison

<!-- dyn-849:pairs-table:begin (written by the builder from the CSV; do not edit) -->
| model | sha12_a | sha12_b | size_a | size_b | size_delta | manifest_version_a | manifest_version_b | diff_version_a | diff_version_b | changed_bytes | e5_payload_multiset_equal | features_renamed | params_changed | verdict_reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BENDABLE-PIPE-BW-4in | 17aee4b024b1 | 61765d51d3d7 | 88185 | 89652 | 1467 | V5R17SP1HF0 | unknown | V5R17SP1HF0 | V5R14 | 146681 | yes | 0 | 0 | sizes and unexplained bytes differ while the E5 payload multiset is identical |
| WELD-W1 | 989d1329852d | b1f88de57714 | 96675 | 96639 | -36 | V5R17SP1HF0 | unknown | V5R17SP1HF0 | V5R14 | 134179 | yes | 0 | 0 | sizes and unexplained bytes differ while the E5 payload multiset is identical |
<!-- dyn-849:pairs-table:end -->

Neither duplicate pair is byte-identical, and neither pair differs only in names or timestamps. The `BENDABLE-PIPE-BW-4in` pair differs by 1467 bytes in size and 146681 changed bytes, and the `WELD-W1` pair differs by 36 bytes in size and 134179 changed bytes; all changed bytes are unexplained by the version diff (`explained_bytes = 0`). Their detected versions are `V5R17SP1HF0` against `V5R14` per `catpart-diff` (the manifest records the second copy as `unknown`). Both pairs have the same E5 record count (409 and 573), the same E5 class set, and an identical multiset of E5 record payloads, while the ordered E5 record sequence differs; features and parameters report zero added, removed, renamed or changed items and both meshes have 0 triangles. The pairs are therefore the same E5 record graph in different wrapper/serialization bytes, not names or timestamps alone; the duplicate copy adds no new E5 graph for the shadow test.

### Shadow-rule control on the Dev L2 passes

<!-- dyn-849:controls-table:begin (written by the builder from the CSV; do not edit) -->
| rows | current_decoded_rows | shadow_decoded_rows | changed_rows |
|---|---|---|---|
| 1280 | 175 | 175 | 0 |
<!-- dyn-849:controls-table:end -->

The shadow rule changes 0 of the 1280 Dev L2 pass parts. Of those rows, 175 currently decode through `e5_planar.decode` (all with matching shadow output) and 175 decode under the shadow rule after the current route; `changed_rows` is 0. No part gains or loses a mesh or a triangle count.

## What this does NOT show

* This is a negative for the "largest class-8 body wins without class 1" shadow rule, not a claim that the ten parts contain no geometry in any other container or record form. The class-`0xf4` owner records and the non-body classes are counted and their references to class-8 bodies are measured; their payloads are not decoded into geometry.
* The shadow rule uses the shipped `e5_planar._decode_body` law (class-0 faces, bounded surface records, p-curves, edge-use vertex IDs, closed manifold shell). It does not invent a new body or face decoder, ignore face/loop errors, or accept a 1- or 3-face open body.
* The 1,280-pass control compares `e5_planar.decode` against the shadow rule, the only route a law would change; it does not re-run the full exporter/fitness pipeline over the pass rows and commits no fitness row, so no L2/L3/exact-STEP scalar moves.
* The duplicate-pair comparison uses `catpart-diff` version diff plus E5 record payload comparison; it does not recover CATIA feature history or prove which save produced the wrapper-byte differences.
* Only the ten Dev `e5-candidate-no-link` parts and the pinned accepted report's 1,280 Dev L2 passes were measured; no held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Reopen if a class-1 link appears in one of the ten files (the frame changes), if a class-8 body in the ten decodes under a documented record law (the shadow rule then needs a new measurement), or if any of the 1,280 Dev L2 pass parts changes under the shadow rule; re-run the builder against the updated manifest/report and compare the committed CSVs with `--check`. The duplicate pairs are compared as bytes and E5 payload multisets only, not as CATIA feature history.

## Sources

- `docs/evidence/data/dyn-849-n240-no-link-shadow.csv` (10 rows, generated)
- `docs/evidence/data/dyn-849-n240-e5-classes.csv` (all classes present, generated)
- `docs/evidence/data/dyn-849-n240-duplicate-pairs.csv` (2 rows, generated)
- `docs/evidence/data/dyn-849-n240-pass-controls.csv` (1,280 rows, generated)
- `scripts/triage/build_dyn849_n240_no_link_shadow.py`
- `docs/evidence/data/dyn-129-census.csv`
- `manifests/corpus-manifest.csv`
- `fitness/reports/20261212T020324Z-9a461f.json`
- `docs/evidence/2026-12-11-e5-planar-body.md`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`, `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #819
