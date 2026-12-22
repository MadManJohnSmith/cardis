---
sources:
  - docs/evidence/data/dyn-895-clean-store-dedup.csv
---
# dyn-895: a clean store no longer exports a repeated facet twice (2026-12-22)

Issue #1196, child of #79. It answers row 1 of the table of
[N-611](2026-12-13-n611-triangle-append-sites.md): the clean-store route was the
one route to L2 where nothing looked at the edges before the export.

## Question

Does the stage-15 dedup of the composite route also solve the clean stores
that export a mesh that is not manifold, with no change in the others?

## Result

**Yes, for 596 of the 827 cases that were not manifold.** The other 231 keep
every triangle. In 156 of them the law finds a repeated facet, but the mesh is not
manifold without it either, and the summary says so. In the other 75 no facet repeats.

<!-- dyn-895:result-table:begin (written by the builder from the CSV; do not edit) -->
| variant | exports | not manifold before | solved | declined | no repeated facet | not manifold after |
|---|---:|---:|---:|---:|---:|---:|
| geometry | 135 | 55 | 44 | 2 | 9 | 11 |
| geometry-degenerate-cross | 129 | 56 | 43 | 3 | 10 | 13 |
| geometry-open-shell | 143 | 50 | 45 | 2 | 3 | 5 |
| geometry-othercontainer-behind-empty-stdcont | 130 | 52 | 44 | 3 | 5 | 8 |
| geometry-othercontainer-store | 144 | 60 | 48 | 4 | 8 | 12 |
| geometry-padded-tail | 123 | 47 | 39 | 4 | 4 | 8 |
| geometry-relisted-facet | 132 | 132 | 122 | 10 | 0 | 10 |
| geometry-relisted-facet-fin | 116 | 116 | 0 | 116 | 0 | 116 |
| geometry-second-store-exports | 130 | 62 | 49 | 3 | 10 | 13 |
| geometry-seebody-store | 121 | 44 | 38 | 1 | 5 | 6 |
| geometry-stdcont-precedence | 123 | 22 | 15 | 1 | 6 | 7 |
| geometry-u16be-facets | 148 | 74 | 60 | 4 | 10 | 14 |
| geometry-xdoclink-store | 146 | 57 | 49 | 3 | 5 | 8 |
| **all** | 1720 | 827 | 596 | 156 | 75 | 231 |
<!-- dyn-895:result-table:end -->

The cases are the 10,000 [derived: 100 shards x 100] of the N-612 fuzz. Each row is one synthetic fixture,
and only the exports of the clean-store route count.

## Method and reproduce

The change is in `export._export_store` (Rust: `export.rs`). When the mesh of a clean
store is not manifold, `composite._apply_unordered_dedup` drops the later copy of each
triangle that has the same three points. The result stays only if it is manifold. A
manifold mesh is never touched. The law, its two warnings and its tolerance (none: the
coordinates have to be equal) are the ones of the composite route.

`not manifold before` is not a second run. The law acts only on a mesh that is not manifold, so
a solved case counts as not manifold before.

```sh
python scripts/triage/build_dyn895_clean_store_dedup.py --measure
python scripts/triage/build_dyn895_clean_store_dedup.py --check
```

The measure depends on the list of fixtures, which the fuzz draws from. The CSV belongs
to the commit that adds it. `--check` does not measure again.

`tests/test_clean_store_dedup.py` has one fixture for each result: solved, and declined.
`scripts/fidelity_run.py --fixtures` compares both with the Rust port, byte by byte.

## What this does NOT show

- Any gain on a real part. No Dev part fails L2 as `not-manifold`
  (`docs/evidence/data/ab-ba76c6a-0420bcc-all-dev.csv`), so no Dev part should change.
- Why a file would list a facet twice in a clean store. The composite stores do it.
- Which triangles are wrong when the law declines. L2 still fails those parts.
- Anything about the opt-in pilot `decode_record_sets` (row 20 of N-611). It is not on
  the route to L2, and N-611 leaves it to the owner.

## Reopen criterion (ADR-0008)

A Dev part that fails L2 as `not-manifold` and exports through the clean-store route.

## Sources

- `docs/evidence/data/dyn-895-clean-store-dedup.csv`, written by
  `scripts/triage/build_dyn895_clean_store_dedup.py --measure`
- `docs/evidence/2026-12-13-n611-triangle-append-sites.md`
- Issues #1196, #79
