# dyn-829: `01 01` polyline lists on the display route, Python and Rust (N-603, 2026-12-15)

Issue [#900](https://github.com/MadManJohnSmith/catpart-parser/issues/900),
parent [#897](https://github.com/MadManJohnSmith/catpart-parser/issues/897).

`catpart.brep.curves.scan_polyline_lists` existed in Python and nothing in
`src/` called it; the Rust port had no `01 01` scanner. N-603 wires the lists
into `display.scan_part` in both twins as segments through the existing
`curve_segments` channel, which the viewer already draws
(`buildDisplayCarriers`).

**Result: the wiring is in both twins and identical on the fixture, but on
today's Dev frame it draws nothing.** 793 Dev parts carry at least one
`01 01` list, all of them MESH parts, which never reach the display route;
0 of the 101 no-mesh Dev parts carry a list (as dyn-804 found). So no Dev
export changes and L2 is unchanged.

Dev only: the population is filtered to `split=dev` before any file is
opened; no held-out file was read (ADR-0005). Local counts on a cloud
machine; they do not replace the owner's fitness run (ADR-0003).

## The law the segments use

A list record `02 <n> <n refs>` names element-space positions, not
coordinates, so a segment needs a numbering law. The wiring uses only the
committed one:

* In a region whose pool is **clean** (`pool.has_composite_space` false: no
  `01 02` edge group, no `ff` opener) the references are the pool's
  lexicographic ranks: `point = pool[lex_rank_map(pool)[ref]]`. This is the
  law the clean facet path already decodes with (F2), and E2 measured it for
  the edge lists on the box (12/12 edges,
  [composite-space note](2026-11-10-composite-space.md)).
* A record appends its `n` points in reference order and the `n - 1`
  consecutive pairs as segments. It contributes nothing when it has fewer
  than two references, a reference outside the pool, a point outside the
  model envelope or two coincident consecutive points.
* On a **composite** store the references index the merged element space
  (F8), whose numbering is still a candidate law (M1). Those lists are
  counted and never drawn.

The export's `no-surface-display` warning gains one sentence, only on a
part where a record resolved: `; plus N segments from M 01 01 polyline
records whose references are read as the clean pool's lexicographic ranks
(E3 grammar; F2 numbering, a candidate reading for these lists, dyn-829)`.
On every other part the summary is byte-for-byte
what it was. No summary key was added (see "Viewer bundle" below).

## Re-count on Dev

All 1,381 Dev parts were read (`sha_ok=yes` on 1,381). "Display regions"
are `display._regions(data, ())`, the dyn-804 definition.

| Count | All Dev | Dev no-mesh |
| --- | ---: | ---: |
| Parts (MESH / DISPLAY / BLANK) | 1,381 (1,280 / 72 / 29) | 101 (0 / 72 / 29) |
| Parts with >= 1 `01 01` list | 793 (all MESH) | 0 |
| Lists / records | 1,595 / 66,270 | 0 / 0 |
| Parts whose list sits in a clean-pool region | 104 (104 lists, 4,215 records) | 0 |
| Records resolved by the clean-pool law | 4,024 in 103 parts | 0 |
| Segments from those records | 4,036 | 0 |
| ... of which are an edge of the part's exported mesh | 3,892 / 4,036 = 0.9643 | — |
| Segments the export route draws | 0 | 0 |

* The 62,055 records outside clean-pool regions (1,491 lists) are composite
  stores: counted, not drawn. In the clean lists, 191 of 4,215 records fail
  closed (one part, `chicote.CATPart`, resolves none of its 6).
* The mesh-edge column is a check of the lex-rank reading on parts that do
  export a mesh: a segment counts when its two coordinates are the two ends
  of one edge of an exported triangle. 66 of the 103 parts have every
  segment on a mesh edge; the lowest per-part share is 0.3846. This is
  below the house 0.98 bar, so the reading stays a candidate at corpus
  scale; a segment that is not a mesh edge may be a real boundary edge of a
  face the mesh did not triangulate, or a numbering miss. These segments are
  never drawn today: the parts are MESH.
* The 2026-11-20 figure "24 files with `01 01` lists" of #60 was over 279
  no-mesh files, Dev and held-out mixed; today's no-mesh Dev frame has none
  (dyn-804 explains the change of frame).

## Parity

* **Fixture** (`geometry-no-surface-polyline`, new in `tests/fixtures_gen.py`):
  a clean 4-vertex pool and a 4-record list in a `CATPrtCont` block. Python
  draws 5 points and 3 segments (a 3-point strip and a pair; the
  coincident and out-of-pool records are skipped). The fixture-mode
  Fidelity harness gives `match` on both seeds (summary parsed-equal, PLY
  byte-identical), the wasm-bindgen test under Node asserts the same
  points and segments, and a WASM build of this branch matches Python on it.
* **Dev no-mesh** (the 101 parts where the display route runs): Python ≡
  native Rust 101/101 (L2 slice of `scripts/fidelity_run.py`), Python ≡ a
  WASM build of this branch 101/101, and Python ≡ the shipped bundle
  `site/viewer/pkg` 101/101 (same comparison as `scripts/wasm_parity.py`).
* **Dev, all parts** (L2 slice of `scripts/fidelity_run.py --split dev`):
  Python ≡ native Rust on 1,362 of 1,381. The 19 mismatches are not from
  this change: the same 19 parts mismatch with the code of the base commit
  `2676680` (14 parts where only Python emits the `e5_planar_body` key, 5
  with a different `triangle_count`), all 19 are MESH parts and none
  carries a `01 01` list. The published 3,266/3,266 parity figure does not
  hold on today's base; that gap is the E5 planar route and is outside
  this issue.

## Viewer bundle

`port/pkg` and `site/viewer/pkg` are owner-approved paths and were not
regenerated. The shipped bundle therefore has no `01 01` scanner: on the
polyline fixture it still refuses (outcome mismatch against Python), while
on every Dev part it matches, because no Dev part reaches the new code. The
viewer shows polyline segments once the owner refreshes both bundles.

## Detector limits

* `scan_polyline_lists` accepts a list by exact end-alignment on a wrapper
  or the region end; it advances two bytes after each `01 01` candidate, so
  a list that starts one byte after a rejected candidate is not seen (the
  Python behaviour, ported as is).
* A list belongs to the first display region (in sorted order) that finds
  it, and its references resolve against that region's pool. A region that
  holds two stores would mix their pools; no such case is measured here.
* The clean-pool law is E2 (one box) plus this note's 0.9643 mesh-edge
  share; the composite numbering (M1) stays open, so most lists (62,055 of
  66,270 records) are not drawable by design.

## Data

* [`dyn-829-polyline-files.csv`](data/dyn-829-polyline-files.csv): one row
  per Dev part (1,381): the export's open kind and display counts, the
  route's polyline segments, and the list census and law reach.
* [`dyn-829-polyline-summary.csv`](data/dyn-829-polyline-summary.csv): the
  table, per population (`dev-all`, `dev-no-mesh`), split by open kind.

## Commands

Local, 4-core cloud machine (not the Build VM), Dev corpus only, 3 worker
processes, about 8 minutes:

```
python scripts/triage/build_dyn829_n603_polyline_recount.py \
    --corpus-root <dev corpus root> --workers 3
python scripts/triage/build_dyn829_n603_polyline_recount.py --check
```

`--check` is corpus-free (registered in `scripts/triage/checks.toml`): it
checks that the per-file CSV holds the manifest's Dev parts in order, the
per-row invariants (route segments only on DISPLAY rows, resolved plus
skipped records equal the list records, mesh-edge segments only on MESH
rows), and rebuilds the summary from the rows.
