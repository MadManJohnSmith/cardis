---
sources:
  - docs/evidence/data/dyn-940-embedded-catalogs.csv
  - docs/evidence/data/n520-rewrite-roundtrip.csv
---
# dyn-940: the body holds more `CB0001` catalogs (#84)

## Question

N-520 refused 249 Dev files because of bytes no documented span covers. What
are those bytes?

## Result

Most gaps start at, or are named by, another `CATIA_V5 CB0001\0` catalog in
the body. Each one is self-delimiting: its `CB__END` trailer's `G` is the
distance from its own magic to the end of the marker, and
`catpart.tail_catalog` reads and writes it back byte for byte. There are two
kinds (tail-catalog.md 2.6).

<!-- dyn-940:result-table:begin -->
| Quantity | Value |
| :--- | ---: |
| Dev files measured | 1676 |
| covered before this change (N-520) | 1427 |
| covered with established claims only | 1496 |
| covered with established and candidate claims | 1644 |
| files with an embedded catalog | 1270 [derived: rows with nested + bare > 0] |
| nested-document catalogs | 1113 |
| nested-document: every region ends before the catalog | 1113 |
| nested-document: last region ends where the catalog starts | 1113 |
| bare catalogs | 226 |
| bare: every region ends before the catalog | 226 |
| bare: last region ends where the catalog starts | 143 |
<!-- dyn-940:result-table:end -->

A nested document has its own `V5_CFV2` header whose dword8 points at the
catalog, and its regions count from that header. A bare catalog has none; its
regions are read as absolute offsets and stay `candidate`, as does the zero
run after a catalog.

## Reproduce

```
python3 scripts/triage/dyn940_embedded_catalogs.py --corpus-root <dir with corpus/>
python3 scripts/triage/dyn940_embedded_catalogs.py --check
```

The corpus files were fetched from each manifest row's `source_url` into a
directory outside the repository and checked against the row's sha256. Only
`split == dev` rows were fetched (ADR-0005).

## What this does NOT show

- It is not a full Dev run: 1676 files were available, and N-520 measured
  1744. The others have changed or gone upstream.
- No held-out number; no metric moves (ADR-0001), and it is not a fitness row.
- That a bare catalog is the directory of an earlier save. It fits, and no
  pair of saves has tested it.
- That CATIA opens a rewritten file. A carried span is located, not decoded.
