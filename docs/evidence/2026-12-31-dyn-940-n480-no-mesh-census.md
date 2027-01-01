---
sources:
  - docs/evidence/data/dyn-940-no-mesh-census.csv
---
# dyn-940: the parts that still end in `export-failed` hold no solid to write (2026-12-31)

Issue [#881](https://github.com/MadManJohnSmith/cardis/issues/881). It follows
[the 2026-12-19 note](2026-12-19-dyn-881-n480-export-failed-l2-exact-side.md),
which joined committed CSVs and read no part. Base `main @ 80f2f9cc`. No
change in `src/`.

## Question

Can a change in `src/catpart/brep` or `src/catpart/geometry` take a part out of
`export-failed`?

## Method

`scripts/triage/dyn940_no_mesh_census.py build --root DIR` reads the 29 Dev
parts of the issue and 8 more Dev parts that fail the same way. It asks the
exporter for a mesh. For a part with none it reads the E5 records, the
length-framed records and the stored surfaces, and counts the solid bodies and
the curved surfaces. A part with a mesh is emitted and validated with OCCT.

The parts are not in the repository. 26 of the 29 were fetched from the
manifest `source_url` outside the checkout, and their hashes match the
manifest.

## Result

| Parts | `in_issue_881` | Outcome |
|---|---|---|
| 10 | yes | `empty-geometry-store` |
| 10 | yes | `missing-geometry-store`, 4 of them not CATIA files |
| 3 | yes | now `exact_ok` |
| 6 | yes | now export; Rule 3 volume fails |
| 5 | no | `empty-geometry-store` |
| 3 | no | `missing-geometry-store` |

- 9 of the 29 have a mesh now and are no longer `export-failed`. Their vertices
  are on the faces; the 6 that fail differ only in volume
  (`rel_volume_err`). That is Rule 3 work, not export work.
- 28 parts still fail at the export. None has a solid body, in the E5 records
  or in the framed records.
- 4 of the 28 are not CATIA files.
- Some have framed records with shells but no lump, so no volume. One,
  `05fe6c233d50`, has 2 curved surfaces there.
- Rule 3 (ADR-0006) compares the solid with the mesh that the file stores, and
  fails closed without one. With no mesh and no stored solid, a writer change
  cannot make any of the 28 `exact_ok`.

## Limits

- "No mesh" is what the shipped readers find. It does not prove that a file has
  no shape: dyn-151 names payload evidence in some of these stores, and #806
  owns that work.
- The list of the parts without a geometry store in the full Dev run at
  `912a8c7c` was not available, so the 8 parts outside the issue are the ones
  that a partial local copy of 698 Dev parts has. There can be more.
