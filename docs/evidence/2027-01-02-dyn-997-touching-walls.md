---
sources:
  - docs/evidence/data/dyn-997-touching-walls.csv
  - docs/evidence/data/dyn-997-runs.csv
  - docs/evidence/data/dyn-997-selfintersect.csv
  - docs/evidence/data/dyn980-dev-taxonomy.csv
---
# dyn-997: two walls that touch along an edge (2027-01-02)

Issue #798.

## Question

Which Dev parts still fail the exact metric with a `BRepCheck_*` status, and
can they pass with no rule or tolerance change?

## Method and reproduce

The parts are the ones dyn-980 lists with a `BRepCheck_*` cause (Dev only). Each
was run with `exact_step_corpus_run.py` (emitter limit 300 s) on `main` at
`415cc39c` and with the change; the rows are in `dyn-997-runs.csv`.

The two `BRepCheck_InvalidWire` parts (`07d3c70bcaa6`, `d665cd12f7be`) already
pass on `main`. The third, `a380a2c5ed10`, has one edge on four faces of its
shell: two wire segments touch along it. The writer gives both the same edge
curve. The lever tried here gave the second wall its own copy of the curve, on
the same vertices (commit `b19dc831`). It was run, rejected in review and
reverted; no code changes with this note.

`scripts/triage/build_dyn997_touching_walls.py` writes
`docs/evidence/data/dyn-997-touching-walls.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn997_touching_walls.py
python scripts/triage/build_dyn997_touching_walls.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-997:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
| brepcheck_parts_in_dyn980 | 3 |
| parts_run | 3 |
| exact_ok_at_base | 2 |
| exact_ok_with_rejected_change | 3 |
| lost_with_rejected_change | 0 |
<!-- dyn-997:result-table:end -->

Negative result. With the change the three parts were `exact_ok`, but for
`a380a2c5ed10` that was a false exact: OCCT's boolean argument check
(`BRepAlgoAPI_Check`) accepts the solid `main` writes and reports
`BOPAlgo_SelfIntersect` on the one with two coincident edge curves
(`dyn-997-selfintersect.csv`). The walls still touch; splitting the entity only
hid the contact from the orientation check. Rules 1 to 3 do not test for
coincident edges.

So `a380a2c5ed10` stays not exact. Proven reason: its two walls touch along an
edge in the stored model, and a closed manifold shell cannot hold that contact.
Counting it would change the metric's definition, which is the owner's decision.

## What this does NOT show

- The boolean check was run on this part only; it is not part of the metric, and
  the review found another `exact_ok` part (`c7697f19d643`) that fails it on
  `main`.
- A full Dev run was not made, and no held-out file was read.
- The published exact rate does not move with this note.

## Reopen criterion (ADR-0008)

A writer that gives a solid for `a380a2c5ed10` which passes Rules 1 to 3 with no
self-intersection, or an owner decision that touching walls count.

## Sources

- `docs/evidence/data/dyn-997-touching-walls.csv` (generated)
- `docs/evidence/data/dyn-997-selfintersect.csv`
- `scripts/triage/build_dyn997_touching_walls.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
