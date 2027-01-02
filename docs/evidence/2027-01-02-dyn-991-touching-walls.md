---
sources:
  - docs/evidence/data/dyn-991-touching-walls.csv
  - docs/evidence/data/dyn-991-runs.csv
  - docs/evidence/data/dyn980-dev-taxonomy.csv
---
# dyn-991: two walls that touch along an edge (2027-01-02)

Issue #798.

## Question

Which Dev parts still fail the exact metric with a `BRepCheck_*` status, and
can they pass with no rule or tolerance change?

## Method and reproduce

The parts are the ones dyn-980 lists with a `BRepCheck_*` cause (Dev only). Each
was run with `exact_step_corpus_run.py` (emitter limit 300 s) on `main` at
`415cc39c` and with the change; the rows are in `dyn-991-runs.csv`.

The two `BRepCheck_InvalidWire` parts (`07d3c70bcaa6`, `d665cd12f7be`) already
pass on `main`. The third, `a380a2c5ed10`, has one edge on four faces of its
shell: two wire segments touch along it. The writer gave both the same edge
curve. `_Writer._touching` now gives the second wall its own copy of the curve,
on the same vertices. A wall is the pair of faces that run along the edge in
opposite directions and share the most other edges; with no single best pairing
nothing changes.

`scripts/triage/build_dyn991_touching_walls.py` writes
`docs/evidence/data/dyn-991-touching-walls.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn991_touching_walls.py
python scripts/triage/build_dyn991_touching_walls.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-991:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
| brepcheck_parts_in_dyn980 | 3 |
| parts_run | 3 |
| exact_ok_at_base | 2 |
| exact_ok_with_change | 3 |
| lost | 0 |
<!-- dyn-991:result-table:end -->

With the change the three parts are `exact_ok` and none is lost. Before it, the
part with the four-face edge failed Rule 2 with `BRepCheck_UnorientableShape`.

## What this does NOT show

- `a380a2c5ed10` was removed from the exact count as a false exact because of
  that edge. The STEP now has two coincident edge curves, each on two faces, and
  its vertices are shared: the two walls still touch. Whether such a solid
  should count is the reviewer's call.
- A full Dev run was not made, and no held-out file was read.
- The published exact rate does not move with this note.

## Reopen criterion (ADR-0008)

A Dev part that was `exact_ok` and is not with this change, or a reader that
refuses the two coincident curves.

## Sources

- `docs/evidence/data/dyn-991-touching-walls.csv` (generated)
- `scripts/triage/build_dyn991_touching_walls.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
