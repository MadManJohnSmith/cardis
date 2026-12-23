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

**Yes, for 693 of the 1061 cases that were not manifold.** The other 368 keep every triangle.
In 161 of them the law finds a repeated facet, but the mesh is not manifold without it either,
and the summary says so. In the other 207 no facet repeats, or the law does not run: these are
the 117 cases of `geometry-relisted-facet-extended`.

<!-- dyn-895:result-table:begin (written by the builder from the CSV; do not edit) -->
| variant | exports | not manifold before | solved | declined | no repeated facet | not manifold after |
|---|---:|---:|---:|---:|---:|---:|
| geometry | 132 | 55 | 44 | 2 | 9 | 11 |
| geometry-degenerate-cross | 128 | 56 | 43 | 3 | 10 | 13 |
| geometry-open-shell | 140 | 49 | 44 | 2 | 3 | 5 |
| geometry-othercontainer-behind-empty-stdcont | 129 | 50 | 32 | 4 | 14 | 18 |
| geometry-othercontainer-store | 120 | 46 | 30 | 2 | 14 | 16 |
| geometry-padded-tail | 126 | 50 | 42 | 3 | 5 | 8 |
| geometry-relisted-facet | 128 | 128 | 118 | 10 | 0 | 10 |
| geometry-relisted-facet-extended | 117 | 117 | 0 | 0 | 117 | 117 |
| geometry-relisted-facet-fin | 112 | 112 | 0 | 112 | 0 | 112 |
| geometry-relisted-facet-two-boxes | 141 | 141 | 134 | 7 | 0 | 7 |
| geometry-second-store-exports | 129 | 62 | 49 | 3 | 10 | 13 |
| geometry-seebody-store | 116 | 44 | 36 | 4 | 4 | 8 |
| geometry-stdcont-precedence | 102 | 21 | 17 | 1 | 3 | 4 |
| geometry-u16be-facets | 141 | 71 | 57 | 4 | 10 | 14 |
| geometry-xdoclink-store | 142 | 59 | 47 | 4 | 8 | 12 |
| **all** | 1903 | 1061 | 693 | 161 | 207 | 368 |
<!-- dyn-895:result-table:end -->

The cases are the 10,000 [derived: 100 shards x 100] of the N-612 fuzz. Each row is one synthetic fixture,
and only the exports of the clean-store route count.

## Method and reproduce

The change is in `export._export_store` (Rust: `export.rs`). When the mesh of a clean
store is not manifold, `composite._apply_unordered_dedup` drops the later copy of each
triangle that has the same three point indices. The result stays only if it is manifold. A
manifold mesh is never touched. The law and its two warnings are the ones of the composite
route, with two differences that a review asked for:

- **The key is the index, not the position.** A clean store has one index space. Two closed
  boxes that touch have the same wall at the same positions, and each box needs its own.
- **It does not run when the guard refused an extended record.** The repeat can be the cause of
  that refusal. The mesh without the repeat would be manifold, but with a hole, and L2 would pass.

`not manifold before` is not a second run. The law acts only on a mesh that is not manifold, so
a solved case counts as not manifold before.

```sh
python scripts/triage/build_dyn895_clean_store_dedup.py --measure
python scripts/triage/build_dyn895_clean_store_dedup.py --check
```

The measure depends on the list of fixtures, which the fuzz draws from. The CSV belongs
to the commit that adds it. `--check` does not measure again.

`tests/test_clean_store_dedup.py` has one fixture for each result (solved and declined) and one for
each of the two differences. `scripts/fidelity_run.py --fixtures` compares them with the Rust port, byte by byte.

## What this does NOT show

- Any gain on a real part. No Dev part fails L2 as `not-manifold`
  (`docs/evidence/data/ab-ba76c6a-0420bcc-all-dev.csv`), so no Dev part should change.
- Why a file would list a facet twice in a clean store. The composite stores do it.
- A repeat in an open patch whose edges still have two uses or fewer: that mesh is manifold, so
  the copy stays.
- A sheet that the store lists once from each side, when another facet of the store is a real
  repeat. The law drops the second side too. The composite route does the same.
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
