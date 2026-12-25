---
sources:
  - docs/evidence/data/dyn-933-stored-solids.csv
---
# dyn-933: the solid that the E5 store describes, written with no mesh (2026-12-23)

Issue #1281, child of #846.

## Question

For a part that dyn-938 does not have as exact, the file often keeps the whole solid: body, lump,
shell, face, loop and edge, with the surface and the curves of each. How many of these parts does a
STEP file made from those records alone pass?

## Method and reproduce

`catpart.brep.stored_solid` writes the records of the store. It does not fit a surface or find an
edge. All or nothing for each part: one record that does not read, and there is no file. The mesh
only says which body of the store is the part, and the validator of the metric compares the two
afterwards. No tolerance, rule or limit of the metric changes.

The data are of commit `81772258`, on the build VM. The validator ran one part after
another, with the tolerances of `exact_step_validate.py`.

```sh
python scripts/triage/build_dyn933_stored_solids.py --corpus-root DIR --out OUT --jobs 30
python scripts/triage/build_dyn933_stored_solids.py --validate OUT
python scripts/triage/build_dyn933_stored_solids.py --results OUT
python scripts/triage/build_dyn933_stored_solids.py --check
```

## Result

The 419 parts that dyn-938 does not have as exact:

| what the store gives | parts |
|---|---:|
| a STEP file is written | 145 |
| the part has no E5 store | 152 |
| the mesh shows something that no stored solid has | 84 |
| the part has no mesh | 29 |
| a record does not read or does not fit | 9 [derived: 3 + 3 + 2 + 1] |

The validator on the files that are written:

| verdict | parts |
|---|---:|
| `ok`, the three rules pass | 61 |
| `rule3`, a distance or a volume is off | 45 |
| `rule2`, OCCT says that the solid is not valid | 21 |
| `worker`, OCCT passes its time limit | 18 |

Of the 61 that are `ok`, the cause before was `unfitted-faces` in 26, `unsupported-surface` in 16 and
`timeout` in 8.

**These verdicts are not the official rate.** The writer asks the store only after every road from the
mesh ends in a refusal, so a part whose other roads pass the time limit of the runner does not get here.

## What this does NOT show

- The official rate, which changes only with an official run on `main`.
- That the exact parts stay exact: the road runs only after a refusal, and the run on all Dev of the
  pull request measures it.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

A part with a solid from this road that passes the validator and does not have the shape that CATIA
shows.

## Sources

- `docs/evidence/data/dyn-933-stored-solids.csv`: one row for each part.
