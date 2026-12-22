---
sources:
  - docs/evidence/data/n1142-clean-facets-census.csv
  - docs/evidence/data/ab-4bf3f40-4b86641-all-dev.csv
  - docs/evidence/data/ab-4bf3f40-4b86641-list-1142.csv
  - docs/evidence/data/ab-4bf3f40-4b86641-dyn126-regression-200.csv
---

# dyn-863: the clean facet route reads every record, in the stored vertex order (2026-12-21)

Issue #1142 (N-262).

## Question

112 Dev parts export through the clean facet route. Which records does the
route not read, and are its vertex references in the right order?

## Method and reproduce

`scripts/triage/n1142_clean_facets_census.py --corpus-root <corpus>` exports
every Dev part twice: with the code of this change, and with the two readings
below switched off ("before"). For each triangle it compares the normal with
the one that the facet record stores. `--check` needs no corpus.

    .venv/bin/python scripts/triage/n1142_clean_facets_census.py --check

The A/B files in `docs/evidence/data/`:

- `ab-4bf3f40-4b86641-all-dev.csv`: L2, 1,381 Dev parts
- `ab-4bf3f40-4b86641-list-1142.csv`: exact STEP, the 112 parts and 33 more
  from the cohort of #845
- `ab-4bf3f40-4b86641-dyn126-regression-200.csv`: exact STEP, the 200 parts of
  the regression sample

## Result

| Over the 112 parts | Before | After |
|---|---|---|
| Triangles | 3,658 | 5,086 |
| Open edges | 1,604 | 20 |
| Closed meshes | 66 | 107 |
| Triangles off the plane of their record | 12 | 0 |
| Exact STEP (`exact_ok`) | 71 | 107 |
| Parts marked `complete` | 112 | 112 |

**Records with a 5- or 6-byte header.** There are 198, in
41 [derived: rows with `long_records` > 0] parts. The route looked only
for 4-byte headers, so it skipped them and still said `complete`.
The composite reader already knew how to read them, and the route now uses it.
No record stays unread. If one does, the quality is now `partial`.

**Vertex order.** The route sorted the vertices by x, y, z and took a
reference as a position in that order. The facet node stores the vertices in
the order that the references use, just before the facet records. The layout is
in `facets.reference_order` (twin: `port/src/geometry/facets.rs`). Each of the
112 stores has a list with exactly the points of its pool. In 110 the stored
order is the one by x, y, z. In `b9b887db0d51` it is by z first, and all 10
triangles that have a stored normal were off their plane. In `6888b9868df8` it
is another order, and both triangles faced the wrong way.

The 5 meshes that stay open are surfaces of 2 triangles, and the exact writer
refuses them.

**Metrics.** Exact STEP gains 36 parts and loses none. All were refused as
`no-closed-shell`, because the skipped records left holes. L2 is the same in
the 1,381 parts: the 112 already passed.

## What this does not show

- `6888b9868df8` and `b9b887db0d51` passed L2 before with the wrong faces, and
  `b9b887db0d51` was also `exact_ok`. L2 does not measure the shape, and the
  exact rules compare the solid with our own mesh.
- `src/catpart/brep/graph.py` and `src/catpart/brep/shell.py` still sort the
  vertices. They feed the B-rep graph (`catpart.brep.step_export`), not the
  mesh export or the exact STEP writer.
- The composite route has its own element order and is not part of this.

## Reopen criterion

Reopen if a part of this route exports a triangle off the plane of its record,
or marks itself `complete` with an unread record.
