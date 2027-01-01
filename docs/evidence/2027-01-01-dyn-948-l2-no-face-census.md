---
sources:
  - docs/evidence/data/dyn-948-l2-no-face-census.csv
---
# dyn-948: do the Dev parts that fail L2 hold a model face? (2027-01-01)

Issue #810, child of #813. Base `main @ 47a9c21f`. Dev only.

## Question

For each Dev part that ends L2 with no mesh: does the file hold a surface of
the model, or is there nothing to mesh?

## Method

The files were read again with new scanners, not only with the exporter: every
stream of the catalog, both byte orders, the E5, early-chain, framed and
length-framed records, facets, vertex pools and zlib data. The readers of
`wave/l2-b` were also run. The scanners are one-off scripts
and are not committed, so the per-part evidence in the CSV is a record of that
reading, not something CI recomputes.

## Result

<!-- dyn-948:result-table:begin (written by the builder from the CSV; do not edit) -->
| verdict | parts |
|---|---:|
| reference planes only | 41 |
| points or curves, with reference planes | 27 |
| unused construction surfaces only | 4 |
| not a CATIA file | 4 |
| model solid | 1 |
| **all** | 77 |
<!-- dyn-948:result-table:end -->

The part with a model solid is `8497f19a04c4`; [dyn-947](2027-01-01-dyn-947-stored-solid-mesh.md)
meshes it.

The 4 parts with construction surfaces are the combined-curve samples. Each
has two extrusion records that no face names: they only carry a curve. A mesh
of them would draw sheets 2 m wide that the display store does not draw.

## What this does NOT show

- The specification tree was not evaluated. `bfe200216bef` defines a loft
  there and stores no result of it.
- The `CGMGeom` blocks that the display store docs name were searched for
  numbers, not decoded field by field. A surface in an unknown encoding would
  not be seen.
- Some parts hold finite squares that belong to axis systems. They are datum
  geometry and are not counted as model faces.
- `bad44bdf52f5` (one degenerate facet) is not in this census.
- Held-out parts: none was opened. No published figure changes.

## Reopen criterion (ADR-0008)

A face that ends in one of these files, on any surface, that is not a
reference plane or an axis-system plane.
