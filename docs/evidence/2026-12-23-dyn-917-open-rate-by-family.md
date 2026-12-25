---
sources:
  - docs/evidence/data/dyn-917-open-rate-by-family.csv
  - docs/evidence/data/dyn-810-p50-negative-map.csv
---

# dyn-917: open rate and coverage of each family that failed L2 in #50 (2026-12-23)

Issue #50. It was opened again on 2026-11-19 with this condition: "a measured open rate and
coverage per family, not a documented ceiling".

## Question

How many parts of each family open today, as a mesh or as points and curves, and
how much surface do their meshes have?

## Result

<!-- dyn-917:tables:begin (written by the builder from the CSV; do not edit) -->
| Family of #50 | Parts | Measured | Mesh | Display | Blank | Open rate | Pass L2 | Median area density | Median used vertices |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| no-pool | 128 | 127 | 67 | 45 | 15 | 88.19% | 67 | 1.086 | 1.000 |
| missing-locator | 125 | 125 | 101 | 10 | 14 | 88.80% | 101 | 1.071 | 1.000 |
| composite-uv | 12 | 12 | 12 | 0 | 0 | 100.00% | 11 | 0.692 | 1.000 |
| empty-mesh | 58 | 57 | 57 | 0 | 0 | 100.00% | 57 | 0.460 | 1.000 |
| not-manifold | 25 | 23 | 23 | 0 | 0 | 100.00% | 23 | 1.150 | 1.000 |
| passed | 1,033 | 975 | 975 | 0 | 0 | 100.00% | 975 | 1.000 | 1.000 |
| **all** | 1,381 | 1,319 | 1,235 | 55 | 29 | 97.80% | 1,234 | 1.007 | 1.000 |

The 85 measured parts that fail L2:

| Family of #50 | L2 class | dyn-810 | Opens as | Parts |
|---|---|---|---|---:|
| no-pool | `empty-geometry-store` | open | blank | 10 |
| no-pool | `empty-geometry-store` | reference-plane-only | blank | 5 |
| no-pool | `empty-mesh` | open | display | 15 |
| no-pool | `empty-mesh` | reference-plane-only | display | 30 |
| missing-locator | `empty-mesh` | open | display | 1 |
| missing-locator | `empty-mesh` | reference-plane-only | display | 9 |
| missing-locator | `missing-geometry-store` | non-catpart-stub | blank | 4 |
| missing-locator | `missing-geometry-store` | open | blank | 10 |
| composite-uv | `degenerate-triangles` | open | mesh | 1 |
<!-- dyn-917:tables:end -->

- **Two families are over.** Every measured part of `empty-mesh` and `not-manifold`
  passes L2 now.
- **`composite-uv` has one part left**, `bad44bdf52f5`. It has a mesh, and it
  fails only because its file writes one triangle with a repeated vertex.
- **The meshes that came later are not thin shells.** Their median area density is close to
  the one of the parts that always passed, and the median part uses all its
  vertices. `empty-mesh` has the lowest value.
- **A blank part has no triangle, point or curve that the reader finds.** Nine of
  the blank parts are documented negatives of dyn-810: four files that are not
  CATIA parts, and five with only reference planes.

The parts that still fail are the work of #810 (no geometry) and of the other
children of #806. #50 has no work of its own left.

## Method and reproduce

Each Dev part goes through `build_export`, as `catpart-export` does.

- **Family:** the class that the part had in #50, from the censuses that dyn-810 reads.
- **Mesh, display, blank:** the three kinds of `probe_open_rate.py`. A display part
  has no triangle, but it has points or curves.
- **Area density:** the area of the triangles over the square of the diagonal of the box
  (#78, dyn-823). It has no reference, so it compares families and proves nothing
  about one part.

```sh
python scripts/triage/build_dyn917_open_rate_by_family.py --measure --corpus-root CORPUS
python scripts/triage/build_dyn917_open_rate_by_family.py --check
```

The code is `main` at `eaa7a1a2`.

## What this does NOT show

- A rate for the official report. This is one local run, and L2 moves only with a
  fitness run (ADR-0001).
- That a mesh is complete. No Dev part has a reference to compare with.
- The parts that the table counts as not measured. Their public file has changed, and only the
  owner's corpus has them.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

An accepted fitness row where a part of `empty-mesh`, `not-manifold` or `composite-uv`
that passes here fails again. For the other two families, the criterion per part is the
column `p50_reopen_criterion` of dyn-810.
