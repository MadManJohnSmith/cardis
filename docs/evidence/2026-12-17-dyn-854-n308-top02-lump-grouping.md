---
sources:
  - docs/evidence/data/dyn-854-n308-parts.csv
  - docs/evidence/data/dyn-854-n308-kinds.csv
  - docs/evidence/data/dyn-854-n308-multiref.csv
  - docs/evidence/data/dyn-854-n308-claims.csv
---
# dyn-854: TOP-02 lump grouping above shells in the store topology (N-308, 2026-12-17)

Issue #834 (N-308, parent #826, map #798). Status: Dev census complete;
evidence delivered; **documented negative** for a lump/body grouping record
kind above shells. No `src/` change, no tolerance move.

**Opened again on 2026-12-22** by [dyn-914](2026-12-22-dyn-914-stored-lumps.md): the E5 class `0x20d`
is a lump and `0x201` is a cell that names its shells. The registry row of TOP-02 cites dyn-914.

## Question

TOP-02 closed as no lump record class isolated; shell (TOP-01/TOP-03) is
decoded as a derived partition of the exported mesh, not a stored record.
A lump groups shells into one solid region. On Dev CATParts with at least
two closed shells (`dyn-125-dev-parts.csv` `closed_shells >= 2`), which store
topology records reference two or more shell ids, and does any record kind
appear once per closed component? Either a record law with counts or a
negative note listing the record kinds checked answers this.

## Method and reproduce

The frame is the 149 Dev `kind=part` rows of
`docs/evidence/data/dyn-125-dev-parts.csv` whose `closed_shells` is at least
two. Every path comes from `manifests/corpus-manifest.csv` (`split=dev`,
`kind=part`); held-out v2 is never opened (ADR-0005). `closed_shells` in
`dyn-125-dev-parts.csv` is `extraction.closed_count`: the number of solids,
with each solid's outer and void shells grouped, not the raw shell-component
count. The builder records both counts (`closed_solids` and
`closed_shell_components = closed_solids + void_shells`).

`scripts/triage/build_dyn854_n308_lump_grouping.py --scan --corpus-root DIR`
sha256-verifies every part against the manifest and, using the shipped code
unchanged:

1. exports the mesh with `export.export_mesh_with_faces` and partitions it
   with `extract_closed_components`; every shell gets its component id,
   and each decoded mesh face record (`FaceGroup.provenance == "record"`)
   is mapped from its face id to the shell component(s) containing that
   face id.
2. walks the located store spans (`curve_index._store_spans`) and counts
   pool wrapper kinds (`pool.scan_pool_groups`), unwrapped `01 01` polyline
   lists (`curves.scan_polyline_lists`), token-bearing list nodes
   (`composite._scan_token_nodes`) and `04 04 fd ff` node records
   (`store.find_all` with `composite.NODE_MAGIC`).
3. builds the admitted E5 record index with `e5_planar._record_index`,
   counts every record class, parses every leading arity-tag reference list
   with `e5_planar._references`, and lists every record whose direct
   references name two or more class-8 body records in
   `dyn-854-n308-multiref.csv`, including each target body's face count,
   decoded shell count and distinct decoded shell signatures.

The script writes four CSVs under `docs/evidence/data/`:

- `dyn-854-n308-parts.csv`: one row per frame part, including mesh
  triangles, closed solids, void shells, closed shell components, facet
  record faces, multi-shell face records, every store-kind count, E5 class
  counts and verdict fields;
- `dyn-854-n308-kinds.csv`: one row per record kind checked (`records`,
  `parts`, the number of parts whose per-kind count equals the closed-solid
  count and the closed-shell-component count, plus `references_shell_ids`
  and `reference_space`);
- `dyn-854-n308-multiref.csv`: every E5 record referencing two or more
  class-8 bodies;
- `dyn-854-n308-claims.csv`: claim rows and ADR-0009 labels.

```sh
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn854_n308_lump_grouping.py \
    --scan --corpus-root /home/alan/dev/catpart-corpus --jobs 8
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn854_n308_lump_grouping.py --check
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn854_n308_lump_grouping.py --selftest
```

`--check` reads only the committed CSVs and the note: it validates the
frame against `dyn-125-dev-parts.csv` and the manifest, recomputes the
kinds table and claims, checks canonical CSV form, and rebuilds the note
Result tables without corpus access.

## Result

<!-- dyn-854:result-table:begin (written by the builder from the CSVs; do not edit) -->
### Record kinds checked

| kind | family | records | parts | parts_count_eq_dyn_solids | parts_count_eq_closed_shells | references_shell_ids |
|---|---|---|---|---|---|---|
| facet-record:0x41 | store-facet | 1804 | 40 | 7 | 6 | no |
| facet-record:0x42 | store-facet | 15184 | 123 | 5 | 6 | no |
| facet-record:0x43 | store-facet | 5326 | 90 | 3 | 3 | no |
| facet-record:0x44 | store-facet | 276 | 18 | 2 | 2 | no |
| facet-record:0x45 | store-facet | 629 | 36 | 7 | 6 | no |
| facet-record:0x46 | store-facet | 290 | 36 | 2 | 2 | no |
| facet-record:0x47 | store-facet | 1691 | 61 | 9 | 10 | no |
| facet-record:0x48 | store-facet | 0 | 0 | 0 | 0 | no |
| facet-record:0x49 | store-facet | 22246 | 31 | 0 | 0 | no |
| facet-record:0x4a | store-facet | 15304 | 129 | 3 | 3 | no |
| facet-record:0x4b | store-facet | 1001 | 84 | 13 | 14 | no |
| facet-record:0x4c | store-facet | 971 | 80 | 6 | 6 | no |
| facet-record:0x4d | store-facet | 511 | 58 | 2 | 3 | no |
| facet-record:0x4e | store-facet | 950 | 81 | 12 | 11 | no |
| facet-record:0x4f | store-facet | 1456 | 101 | 7 | 7 | no |
| facet-record:0x50 | store-facet | 94 | 4 | 1 | 1 | no |
| facet-record:0x51 | store-facet | 157 | 4 | 0 | 0 | no |
| store-edge-list:0101 | store-edge-list | 768 | 118 | 46 | 46 | no |
| store-wrapper:0000 | store-wrapper | 99 | 99 | 0 | 0 | no |
| store-wrapper:0001 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:0062 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:0101 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:0102 | store-wrapper | 611 | 122 | 46 | 44 | no |
| store-wrapper:0106 | store-wrapper | 941 | 145 | 69 | 67 | no |
| store-wrapper:1024 | store-wrapper | 2 | 1 | 0 | 0 | no |
| store-wrapper:4300 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:bc00 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff00 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff01 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff02 | store-wrapper | 7 | 7 | 0 | 0 | no |
| store-wrapper:ff04 | store-wrapper | 3 | 2 | 0 | 0 | no |
| store-wrapper:ff05 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff06 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff07 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff08 | store-wrapper | 6 | 5 | 0 | 0 | no |
| store-wrapper:ff09 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff0a | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff0c | store-wrapper | 3 | 2 | 0 | 0 | no |
| store-wrapper:ff0e | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff0f | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff10 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff11 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ff12 | store-wrapper | 7 | 7 | 0 | 0 | no |
| store-wrapper:ff13 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff14 | store-wrapper | 9 | 8 | 0 | 0 | no |
| store-wrapper:ff15 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff16 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ff18 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ff1a | store-wrapper | 7 | 7 | 0 | 0 | no |
| store-wrapper:ff1c | store-wrapper | 5 | 4 | 0 | 0 | no |
| store-wrapper:ff1e | store-wrapper | 3 | 2 | 0 | 0 | no |
| store-wrapper:ff1f | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff20 | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ff21 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff22 | store-wrapper | 12 | 9 | 0 | 0 | no |
| store-wrapper:ff23 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff24 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff26 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff27 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff28 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff29 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff2a | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff2b | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff2c | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff2d | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff2e | store-wrapper | 4 | 3 | 0 | 0 | no |
| store-wrapper:ff30 | store-wrapper | 11 | 8 | 0 | 0 | no |
| store-wrapper:ff32 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ff33 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff34 | store-wrapper | 41 | 16 | 0 | 0 | no |
| store-wrapper:ff36 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff37 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff38 | store-wrapper | 5 | 4 | 0 | 0 | no |
| store-wrapper:ff3a | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff3c | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff3e | store-wrapper | 6 | 4 | 0 | 0 | no |
| store-wrapper:ff3f | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff40 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff41 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff42 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff43 | store-wrapper | 4 | 1 | 0 | 0 | no |
| store-wrapper:ff44 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ff45 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff46 | store-wrapper | 28 | 11 | 0 | 0 | no |
| store-wrapper:ff48 | store-wrapper | 11 | 10 | 0 | 0 | no |
| store-wrapper:ff49 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff4b | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff4c | store-wrapper | 4 | 3 | 0 | 0 | no |
| store-wrapper:ff4d | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff4e | store-wrapper | 7 | 6 | 0 | 0 | no |
| store-wrapper:ff4f | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff50 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff51 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff52 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ff53 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff55 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff56 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff57 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff58 | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ff59 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff5a | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff5b | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff5c | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff60 | store-wrapper | 11 | 10 | 0 | 0 | no |
| store-wrapper:ff61 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff62 | store-wrapper | 5 | 4 | 0 | 0 | no |
| store-wrapper:ff63 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff64 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff65 | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ff66 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff68 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff69 | store-wrapper | 4 | 1 | 0 | 0 | no |
| store-wrapper:ff6a | store-wrapper | 7 | 7 | 0 | 0 | no |
| store-wrapper:ff6d | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff6e | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff70 | store-wrapper | 10 | 10 | 0 | 0 | no |
| store-wrapper:ff71 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff72 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff74 | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ff76 | store-wrapper | 7 | 5 | 0 | 0 | no |
| store-wrapper:ff78 | store-wrapper | 5 | 3 | 0 | 0 | no |
| store-wrapper:ff7a | store-wrapper | 9 | 6 | 0 | 0 | no |
| store-wrapper:ff7b | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff7c | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ff7d | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff7e | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff80 | store-wrapper | 10 | 9 | 0 | 0 | no |
| store-wrapper:ff81 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff82 | store-wrapper | 5 | 4 | 0 | 0 | no |
| store-wrapper:ff83 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff84 | store-wrapper | 10 | 10 | 0 | 0 | no |
| store-wrapper:ff85 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff86 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ff87 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff88 | store-wrapper | 5 | 4 | 0 | 0 | no |
| store-wrapper:ff89 | store-wrapper | 2 | 1 | 0 | 0 | no |
| store-wrapper:ff8a | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff8c | store-wrapper | 9 | 8 | 1 | 1 | no |
| store-wrapper:ff8d | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff8e | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ff8f | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff90 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff91 | store-wrapper | 5 | 4 | 0 | 0 | no |
| store-wrapper:ff92 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff94 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff97 | store-wrapper | 7 | 3 | 0 | 0 | no |
| store-wrapper:ff98 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ff99 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ff9a | store-wrapper | 6 | 4 | 1 | 1 | no |
| store-wrapper:ff9c | store-wrapper | 4 | 3 | 0 | 0 | no |
| store-wrapper:ff9e | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ff9f | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ffa0 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ffa1 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffa2 | store-wrapper | 7 | 5 | 0 | 0 | no |
| store-wrapper:ffa3 | store-wrapper | 2 | 1 | 1 | 1 | no |
| store-wrapper:ffa4 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ffa7 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffa8 | store-wrapper | 4 | 3 | 0 | 0 | no |
| store-wrapper:ffaa | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffac | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ffad | store-wrapper | 6 | 3 | 0 | 0 | no |
| store-wrapper:ffae | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffaf | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffb0 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffb1 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffb2 | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ffb4 | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ffb5 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffb6 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffb7 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffb8 | store-wrapper | 11 | 8 | 0 | 0 | no |
| store-wrapper:ffb9 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffbc | store-wrapper | 7 | 6 | 0 | 0 | no |
| store-wrapper:ffbd | store-wrapper | 8 | 3 | 0 | 0 | no |
| store-wrapper:ffbe | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffbf | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffc0 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffc2 | store-wrapper | 10 | 8 | 0 | 0 | no |
| store-wrapper:ffc4 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffc5 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffc6 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffc8 | store-wrapper | 6 | 5 | 0 | 0 | no |
| store-wrapper:ffc9 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffca | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:ffcb | store-wrapper | 2 | 1 | 0 | 0 | no |
| store-wrapper:ffcc | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffcd | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffce | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ffcf | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffd0 | store-wrapper | 9 | 9 | 0 | 0 | no |
| store-wrapper:ffd2 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffd3 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffd4 | store-wrapper | 7 | 7 | 0 | 0 | no |
| store-wrapper:ffd5 | store-wrapper | 8 | 7 | 0 | 0 | no |
| store-wrapper:ffd6 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffd7 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffd8 | store-wrapper | 4 | 3 | 0 | 0 | no |
| store-wrapper:ffd9 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffda | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ffdc | store-wrapper | 4 | 3 | 0 | 0 | no |
| store-wrapper:ffde | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ffdf | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffe0 | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:ffe1 | store-wrapper | 8 | 6 | 0 | 0 | no |
| store-wrapper:ffe2 | store-wrapper | 4 | 3 | 0 | 0 | no |
| store-wrapper:ffe3 | store-wrapper | 3 | 2 | 0 | 0 | no |
| store-wrapper:ffe4 | store-wrapper | 7 | 6 | 0 | 0 | no |
| store-wrapper:ffe5 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffe6 | store-wrapper | 3 | 2 | 0 | 0 | no |
| store-wrapper:ffe8 | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ffea | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ffeb | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:ffec | store-wrapper | 5 | 5 | 0 | 0 | no |
| store-wrapper:ffed | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffee | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:ffef | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:fff0 | store-wrapper | 35 | 22 | 1 | 1 | no |
| store-wrapper:fff2 | store-wrapper | 6 | 6 | 0 | 0 | no |
| store-wrapper:fff4 | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:fff5 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:fff6 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:fff7 | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:fff8 | store-wrapper | 3 | 3 | 0 | 0 | no |
| store-wrapper:fffa | store-wrapper | 4 | 4 | 0 | 0 | no |
| store-wrapper:fffb | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:fffc | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-wrapper:fffd | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:fffe | store-wrapper | 1 | 1 | 0 | 0 | no |
| store-wrapper:ffff | store-wrapper | 2 | 2 | 0 | 0 | no |
| store-token-node | store-node | 3693 | 146 | 50 | 48 | no |
| store-node-record:0404fdff | store-node | 9154 | 146 | 1 | 1 | no |
| e5-record:0x00 | e5-topology | 32526 | 78 | 0 | 0 | no |
| e5-record:0x01 | e5-topology | 936 | 78 | 49 | 48 | no |
| e5-record:0x08 | e5-topology | 1484 | 78 | 0 | 0 | no |
| e5-record:0x09 | e5-topology | 34575 | 78 | 0 | 0 | no |
| e5-record:0x0a | e5-topology | 181 | 20 | 2 | 3 | no |
| e5-record:0x0c | e5-topology | 365 | 20 | 0 | 0 | no |
| e5-record:0x0d | e5-topology | 56391 | 78 | 0 | 0 | no |
| e5-record:0x0e | e5-topology | 164171 | 78 | 0 | 0 | no |
| e5-record:0x64 | e5-topology | 324 | 22 | 1 | 1 | no |
| e5-record:0x78 | e5-topology | 1 | 1 | 0 | 0 | no |
| e5-record:0x82 | e5-topology | 16 | 4 | 1 | 1 | no |
| e5-record:0x96 | e5-topology | 142703 | 78 | 0 | 0 | no |
| e5-record:0x97 | e5-topology | 4138 | 61 | 3 | 3 | no |
| e5-record:0xa0 | e5-topology | 27474 | 62 | 0 | 0 | no |
| e5-record:0xaa | e5-topology | 89 | 1 | 0 | 0 | no |
| e5-record:0xbf | e5-topology | 323 | 11 | 0 | 0 | no |
| e5-record:0xc0 | e5-topology | 7319 | 78 | 0 | 0 | no |
| e5-record:0xc1 | e5-topology | 92247 | 72 | 1 | 1 | no |
| e5-record:0xc8 | e5-topology | 17994 | 78 | 0 | 0 | no |
| e5-record:0xc9 | e5-topology | 11614 | 61 | 1 | 2 | no |
| e5-record:0xca | e5-topology | 365 | 16 | 0 | 0 | no |
| e5-record:0xcb | e5-topology | 2081 | 19 | 0 | 2 | no |
| e5-record:0xcc | e5-topology | 2886 | 20 | 0 | 0 | no |
| e5-record:0xd2 | e5-topology | 9 | 2 | 0 | 0 | no |
| e5-record:0xd3 | e5-topology | 1 | 1 | 0 | 0 | no |
| e5-record:0xd4 | e5-topology | 75 | 4 | 0 | 0 | no |
| e5-record:0xd6 | e5-topology | 1 | 1 | 0 | 0 | no |
| e5-record:0xd7 | e5-topology | 1 | 1 | 0 | 0 | no |
| e5-record:0xe7 | e5-topology | 6159 | 53 | 0 | 0 | no |
| e5-record:0xf1 | e5-topology | 72 | 5 | 0 | 0 | no |
| e5-record:0xf3 | e5-topology | 16 | 2 | 0 | 0 | no |
| e5-record:0xf4 | e5-topology | 2477 | 78 | 1 | 0 | no |
| e5-record:0xf6 | e5-topology | 866 | 22 | 0 | 0 | no |
| e5-record:0xfb | e5-topology | 4 | 1 | 0 | 0 | no |
| e5-record:0xfe | e5-topology | 55397 | 78 | 0 | 0 | no |
| e5-record:0xff | e5-topology | 83664 | 78 | 0 | 0 | no |

### E5 records referencing >= 2 class-8 bodies

| sha12 | record_id | record_class_hex | ref_count | body_ref_count | target_bodies | decoded_shell_targets | distinct_decoded_shells |
|---|---|---|---|---|---|---|---|
| 02ff71f5b7a3 | 2043 | 0x01 | 4 | 4 | `2044:-1:;6509:4:ffff;6572:4:ffff;6635:25:ffff` | 2 | 2 |
| 02ff71f5b7a3 | 7412 | 0x01 | 8 | 8 | `7413:-1:;12245:4:ffff;12308:4:ffff;12371:9:ffff;12553:5:ffff;12635:9:ffff;12817:5:ffff;12899:6:ffff` | 3 | 3 |
| 5a43f2f9e07e | 190188 | 0xf4 | 3 | 3 | `190189:1:0300;190190:1:0300;190191:1:0300` | 0 | 0 |
| 5a43f2f9e07e | 190321 | 0xf4 | 3 | 3 | `190322:1:0300;190323:1:0300;190324:1:0300` | 0 | 0 |
| 5f63b708f124 | 2043 | 0x01 | 4 | 4 | `2044:-1:;6509:4:ffff;6572:4:ffff;6635:25:ffff` | 2 | 2 |
| 5f63b708f124 | 7412 | 0x01 | 8 | 8 | `7413:-1:;12245:4:ffff;12308:4:ffff;12371:9:ffff;12553:5:ffff;12635:9:ffff;12817:5:ffff;12899:6:ffff` | 3 | 3 |
| abbd842d269b | 78029 | 0xf4 | 3 | 3 | `78030:1:0300;78031:1:0300;78032:1:0300` | 0 | 0 |
| abbd842d269b | 79442 | 0xf4 | 3 | 3 | `79443:1:0300;79444:1:0300;79445:1:0300` | 0 | 0 |
| b4629da168fc | 2043 | 0x01 | 4 | 4 | `2044:-1:;6509:4:ffff;6572:4:ffff;6635:25:ffff` | 2 | 2 |
| b4629da168fc | 7412 | 0x01 | 8 | 8 | `7413:-1:;12245:4:ffff;12308:4:ffff;12371:9:ffff;12553:5:ffff;12635:9:ffff;12817:5:ffff;12899:6:ffff` | 3 | 3 |
| bdf09b287170 | 177674 | 0xf4 | 2 | 2 | `177675:1:0300;177676:1:0300` | 0 | 0 |

### Claims

| claim | observations | passes | rate | label |
|---|---|---|---|---|
| DYN854_parts_read | 149 | 149 | 1.000000 | fact |
| DYN854_dyn125_solids_reproduced | 149 | 149 | 1.000000 | confirmed |
| DYN854_e5_index_parts | 149 | 78 | 0.523490 | fact |
| DYN854_e5_records_refs_parsed | 748945 | 747734 | 0.998383 | fact |
| DYN854_e5_multi_body_records | 748945 | 11 | 0.000015 | negative |
| DYN854_facet_multi_shell_records | 67890 | 0 | 0.000000 | negative |
| DYN854_record_kinds_once_per_solids | 268 | 0 | 0.000000 | negative |
| DYN854_record_kinds_once_per_shell_components | 268 | 0 | 0.000000 | negative |
| DYN854_record_kinds_referencing_shell_ids | 268 | 0 | 0.000000 | negative |
| DYN854_e5_link_count_matches_solids | 78 | 49 | 0.628205 | fact |
| DYN854_e5_linked_body_count_matches_solids | 78 | 48 | 0.615385 | fact |
| DYN854_e5_body_count_matches_solids | 78 | 0 | 0.000000 | negative |
| DYN854_e5_multiref_class01_records | 11 | 6 | 0.545455 | fact |
| DYN854_e5_multiref_classf4_records | 11 | 5 | 0.454545 | fact |
<!-- dyn-854:result-table:end -->

All 149 frame parts matched their manifest sha256 (`DYN854_parts_read`), and
the recomputed `extract_closed_components` solid count equals the dyn-125
`closed_shells` value on all 149 parts (`DYN854_dyn125_solids_reproduced`):
the frame carries 1,151 solids, 28 void shells and therefore 1,179 closed
shell components (`closed_solids`, `void_shells`, `closed_shell_components`
in `dyn-854-n308-parts.csv`). The routes are 142 `composite`, 4 `seebody-gp`
and 3 `store-facet`; 146 parts locate a store span and 78 parts carry an
admitted E5 record index.

The E5 index covers 748,945 records, of which 747,734 parse a leading
arity-tag reference list (`DYN854_e5_records_refs_parsed`). Only 11 E5
records reference two or more class-8 body records
(`DYN854_e5_multi_body_records`; listed in `dyn-854-n308-multiref.csv`):
6 are class-`0x01` links in three ST3215 servo files (4 or 8 body targets,
decoding to 2 or 3 distinct closed shells) and 5 are class-`0xf4` records in
three panel files (2 or 3 single-face body targets, none decoding to a
closed shell). Those de-duplicate or group body records, not shell ids: E5
has no shell record class, and the class-`0x01` link count equals the
closed-solid count in only 49 of 78 E5-index parts, while the distinct
linked-body count matches in 48 of 78 and the class-8 body count in 0 of
78 (`DYN854_e5_link_count_matches_solids`,
`DYN854_e5_linked_body_count_matches_solids`,
`DYN854_e5_body_count_matches_solids`).

Across the 67,890 decoded mesh face records, no record face id lands in two
or more closed shell components (`DYN854_facet_multi_shell_records`): a
store facet record references vertex/element geometry indices, not a
shell id. The 268 record kinds checked (`dyn-854-n308-kinds.csv`) include
every facet marker, pool wrapper kind, `01 01` polyline list, token-bearing
list node, `04 04 fd ff` node record and E5 record class seen in the frame.
None carries a shell-id reference field
(`DYN854_record_kinds_referencing_shell_ids`), and no kind has a per-part
count equal to the closed-solid count or the closed-shell-component count
on all 149 parts (`DYN854_record_kinds_once_per_solids`,
`DYN854_record_kinds_once_per_shell_components`). The closest per-kind
matches are partial: for example `store-token-node` matches the closed-solid
count on 50 parts and the shell-component count on 48, and the
`store-edge-list:0101` count matches both on 46 parts; the full counts and
per-part values are in the two CSVs.

## What this means for TOP-02

There is no stored shell record and no lump/body grouping record class in
the checked store kinds. Shell is a derived partition of the exported mesh;
a lump would be a record kind referencing two or more shell ids, or a
record kind appearing once per closed component. Across the frame, every
checked kind fails the shell-id reference and/or once-per-component tests,
and the only multi-body E5 records reference class-8 body records rather
than shell ids. TOP-02 therefore stays a documented negative on a lump or
body grouping above shells; this note does not propose a registry move.

## What this does NOT show

- Dev only: held-out v2 was never opened (ADR-0005). The frame is only the
  149 Dev parts of `dyn-125-dev-parts.csv` with `closed_shells >= 2`.
- No tolerance moved, no decoder or exporter code changed, and no L1/L2/L3
  metric or fitness row moves. No Python ≡ Rust parity run was needed.
- The store scan walks the checked record kinds (`facets` wrappers,
  `01 01` polyline lists, token-bearing list nodes, `04 04 fd ff` node
  records) in the located store spans, and the admitted E5 graph via
  `e5_planar._record_index`. Unknown payload bytes and non-admitted E5 runs
  are not decoded into geometry.
- `closed_shells` in `dyn-125-dev-parts.csv` counts solids, not raw closed
  shell components; both counts are reported, and the once-per-component
  test is run against both.
- Faces of a decoded mesh face record are mapped by mesh face id; the
  builder does not claim a stored face-to-shell field where the record only
  carries vertex/element geometry indices.

## Reopen criterion (ADR-0008)

Re-run the builder and compare against `--check` when the manifest,
`dyn-125-dev-parts.csv`, the exporter/component extraction or the store/E5
record walkers change. Reopen if a later part or re-measurement shows a
record kind with shell-id references at two or more shells or a record kind
whose per-part count equals the closed component count on all frame parts;
a new record carrier needs its own census and the note's checked-kind list
must be extended.

## Sources

- `docs/evidence/data/dyn-854-n308-parts.csv` (149 frame rows, generated)
- `docs/evidence/data/dyn-854-n308-kinds.csv` (record kinds checked, generated)
- `docs/evidence/data/dyn-854-n308-multiref.csv` (multi-body E5 records, generated)
- `docs/evidence/data/dyn-854-n308-claims.csv` (claims, generated)
- `scripts/triage/build_dyn854_n308_lump_grouping.py`
- `docs/evidence/data/dyn-125-dev-parts.csv`
- `manifests/corpus-manifest.csv`
- `docs/evidence/2026-11-17-br6-shell.md`
- `docs/agents/br6-graph-design.md`
- `docs/evidence/2026-11-22-e5-class-table.md`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- `docs/adr/0009-semantic-map-confidence-and-no-invention.md`
- Issue #834, parent #826
