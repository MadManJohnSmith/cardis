---
sources:
  - docs/evidence/data/n84-catalog-extents.csv
  - docs/evidence/data/dyn-940-embedded-catalogs.csv
---
# #84: catalog records list extents, and the root record lists the free ones

## Question

After dyn-940, `catpart-rewrite` still refused 32 Dev files. What are the
bytes that no documented span covers?

## Result

The catalog does name them. Each record holds a counted list of extents
(tail-catalog.md 2.7), and the walk of 2.3 reads only records with a count of
one. The uncovered bytes were of four kinds:

- extents of a stream stored in several pieces;
- extents of the last record of a zero-padded catalog, which has no name
  after it;
- extents that lie after the catalog, where the writer expected none;
- free extents, listed by the root record. In 11 of the 32 files they end
  with a JPEG end marker (`ff d9`), like the end of an older, longer preview.

<!-- n84:result-table:begin -->
| Quantity | Value |
| :--- | ---: |
| Dev files measured | 1676 |
| catalogs that decode to the last record | 1676 |
| of which zero-padded after their trailer | 261 |
| streams listed | 71433 |
| streams in more than one extent | 446 |
| streams with no extent | 52 |
| free extents | 935 |
| bytes in free extents | 569737 |
| bytes claimed twice | 0 |
| ff x 8 files | 1530 |
| ff x 8 files with no byte unnamed | 1530 |
| dual-region files | 146 |
| dual-region files whose previous catalog is inside the file | 145 |
| previous catalogs that decode | 145 |
| dual-region files with no byte unnamed, previous catalog counted | 145 |
| streams that start as a JPEG | 1639 |
| of which the name before the record is `CATPreview` | 1639 |
| of which the name after the record is `CATPreview` | 0 |
| files `catpart-rewrite` covered before (dyn-940) | 1644 |
| files `catpart-rewrite` covers now | 1676 |
<!-- n84:result-table:end -->

The no-byte-unnamed rows count only the header area, the catalogs and their
extents. The container, storage-block and embedded-catalog claims of the
rewriter take no part.

## Reproduce

```
python3 scripts/triage/n84_catalog_extents.py --corpus-root <dir with corpus/>
python3 scripts/triage/n84_catalog_extents.py --check
```

Same file set as dyn-940: Dev rows only (ADR-0005), each checked against the
manifest's sha256.

## What this does NOT show

- It is not a full Dev run: 1676 files were available, and N-520 measured
  1744.
- No held-out number; no metric moves (ADR-0001), and it is not a fitness row.
- What a stream or a free extent contains. The span is located and carried.
- That the bytes of a free extent come from an earlier save. It fits the JPEG
  ends, and no pair of saves has tested it.
- Why one dual-region file (`c37da19b98c8`) keeps 94 bytes outside both
  catalogs. The rewriter covers them by the storage-block rule.
- That CATIA opens a rewritten file.
