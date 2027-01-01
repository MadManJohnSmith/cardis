---
sources:
  - docs/evidence/data/dyn-972-refused-census.csv
  - docs/evidence/data/dyn-972-refused-census-run.csv
  - docs/evidence/data/dyn-972-early-chain-ab.csv
  - docs/evidence/data/ab-e814a16-7be2946-dyn126-regression-200.csv
---
# dyn-972: the exact-STEP refusals with no surface, an open sheet or no geometry store (2027-01-01)

Issues #810, #1175. Base: the all-Dev exact run at `d52fdc4eb`. Head: `e814a16d`
plus the change below. Dev only.

## Question

For each part that run refused as `empty-mesh-no-surface`,
`open-sheet-not-solid` or with no geometry store: does the file store a solid?

## Method and reproduce

The parts were run again with the official runner on the head. A part that is
still refused takes its verdict from a committed census: no lump in the topology
records (dyn-941), no model face (dyn-948), or a file that is not a CATIA one
(dyn-942, dyn-948). Those censuses are not repeated here. The builder fails if a
part has none.

```sh
python scripts/triage/build_dyn972_refused_census.py --measure \
    --base-jsonl <base run>/*.jsonl --head-jsonl <head run>/*.jsonl
python scripts/triage/build_dyn972_refused_census.py --check
```

## Result

<!-- dyn-972:result-table:begin (written by the builder from the CSV; do not edit) -->
| cohort | verdict | proof | parts |
|---|---|---|---:|
| empty-geometry-store | no-solid-stored | dyn-948 | 15 |
| empty-geometry-store | open-stores-a-solid | dyn-949 | 1 |
| empty-mesh-no-surface | no-solid-stored | dyn-948 | 54 |
| missing-geometry-store | exact-ok-now | dyn-972-run | 5 |
| missing-geometry-store | no-solid-stored | dyn-948 | 3 |
| missing-geometry-store | not-a-catia-file | dyn-948 | 4 |
| open-sheet-not-solid | no-solid-stored | dyn-941 | 15 |
| open-sheet-not-solid | open-stores-a-solid | dyn-941 | 1 |
| **all** | | | 98 |
<!-- dyn-972:result-table:end -->

## The two parts that store a solid and are still refused

- `8497f19a04c4` (`unfitted-faces`): [dyn-949](2027-01-01-dyn-949-stored-solid-mesh.md)
  meshes it. Two fillets have arcs wider than the STEP writer takes. In a trial with
  that limit raised by one degree the solid was read, but OCCT then found
  self-intersecting wires (Rule 2). The limit was not changed.
- `f3bf7fb88aa3` (`open-sheet-not-solid`): the file has lumps, but
  [dyn-941](2026-12-31-dyn-941-no-closed-shell-census.md) found no corner of the
  largest stored bodies in the mesh, which is an open sheet.

## What changed

`740a5d6654eb` is an early-V5 part: its B-rep is in the record chain that
[the early B-rep note](2026-12-21-c810-early-brep.md) describes. The mesh export
read that chain; the exact emitter did not look for surfaces there, and refused
the part as `unfitted-faces`. `read_stored_surfaces` now reads the chain when a
file has no E5 stream. No tolerance, gate or mesh changes; the Rust port has no
exact emitter.

A/B of the official runner on every Dev part that has such a chain and no E5
stream, so every part that the change can reach
([rows](data/dyn-972-early-chain-ab.csv)): no part is lost and one is gained.
Rule 3 accepts its volume under the chord bound that its export declares; the
volume differs from the mesh by 0.7 % [derived: rel_volume_err 0.00703].

`ab_run.py --runner local` on `dyn126-regression-200`: all 200 parts are the
same and none is lost ([rows](data/ab-e814a16-7be2946-dyn126-regression-200.csv)).

## What this does NOT show

- The proofs have the limits of the censuses that they come from. A record that
  the readers do not parse would not be seen.
- The other refusal classes of the run are not covered.
- No published figure moves. Held-out parts were not opened.

## Reopen criterion (ADR-0008)

A part classed `no-solid-stored` that a reader shows as a solid.
