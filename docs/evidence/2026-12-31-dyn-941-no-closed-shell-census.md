---
sources:
  - docs/evidence/data/dyn-941-no-closed-shell-census-parts.csv
  - docs/evidence/data/dyn-941-no-closed-shell-census.csv
---
# dyn-941: most `no-closed-shell` parts store no solid (2026-12-31)

Issue #838.

## Question

Of the Dev parts the exact-STEP emitter refuses as `no-closed-shell` (full Dev run at
`912a8c7c`), how many store a solid at all? A part with no solid in its file cannot pass
Rules 1-3 as a solid, whatever the emitter does with its mesh.

## Method and reproduce

A solid is a body with a lump in the topology records of the file (E5 store or framed
store). For each part, the builder counts the lump and face records and the vertices of the
exported mesh. A control of exact parts from the same run (a random sample of 80 [derived: 76 + 4]) shows
whether the count finds the solid where there is one.

The per-part CSV needs the corpus; the summary and the table come from it alone.

```sh
python scripts/triage/build_dyn941_no_closed_shell_census.py --measure \
    --corpus-root <root> --cohort <list.csv> --control <list.csv>
python scripts/triage/build_dyn941_no_closed_shell_census.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-941:result-table:begin (written by the builder from the CSV; do not edit) -->
| set | class | parts |
|---|---|---|
| control-exact | stored-solid | 76 |
| control-exact | unknown-no-store | 4 |
| refused | no-mesh-no-solid | 54 |
| refused | stored-solid | 4 |
| refused | surfaces-only | 47 |
| refused | unknown-no-store | 1 |
<!-- dyn-941:result-table:end -->

* 101 [derived: 54 + 47] of 106 [derived: 54 + 47 + 4 + 1] refused parts have a readable store and no lump. 54 of them have no
  mesh either (they hold wireframe, sketches or reference planes) and 47 have only
  surfaces.
* Control: 76 of 76 [derived: 76 exact parts with a store] exact parts with a readable
  store have a lump; 4 have no readable store.
* One refused part has no readable store (`2e1684b0e046`, a mesh of 25 vertices).
* Four refused parts store a solid, and none is a small emitter change:
  * `c7697f19d643` and `f2096cf22029`: the framed reader does not return some surface and
    form records that edges of the stored solid name (`surface-0xff`, `form-0xff`). The
    mesh has open edges too, and Rule 3 compares against that mesh.
  * `f3bf7fb88aa3`: no corner of its largest stored bodies is a vertex of the mesh.
  * `4e6b486b9e25`: the mesh is two open sheets that the stored bodies do not account for.
* No emitter, validator or tolerance changed: 0 gains and 0 losses.

## What this does NOT show

* A missing lump record could be one the readers do not parse. The control only covers
  parts that already work, so it does not rule this out for other layouts.
* It does not say that a surfaces-only or wireframe part could never pass a metric defined
  for sheet bodies; that would be a change of the preregistered metric (ADR-0006).
* Holes in the meshes of solid parts outside this refusal are not covered.
* Held-out parts were not opened.

## Reopen criterion (ADR-0008)

A part of this cohort classed `surfaces-only` or `no-mesh-no-solid` that CATIA or another
reader shows as a solid reopens the classification. The two `surface-0xff` parts reopen
when the framed reader returns the missing records: list the ids that
`read_framed_records` lacks for them and find their frames in the file.

## Sources

- `docs/evidence/data/dyn-941-no-closed-shell-census-parts.csv` (measured)
- `docs/evidence/data/dyn-941-no-closed-shell-census.csv` (generated)
- `scripts/triage/build_dyn941_no_closed_shell_census.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #838
