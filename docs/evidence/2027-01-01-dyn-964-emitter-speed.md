---
sources:
  - docs/evidence/data/dyn-964-emitter-speed.csv
  - docs/evidence/data/dyn-964-slow.csv
  - docs/evidence/data/dyn-964-identity.csv
---
# dyn-964: faster exact emitter, same bytes (2027-01-01)

Issue #872. Numbered dyn-959 on its branch; renumbered in wave claude-aw because
dyn-959 was already the Rule 3 face-order note.

## Question

Can the exact emitter end more of the Dev parts that pass its 300 s cap, and
write the same bytes?

## Method and reproduce

The parts are the timeouts of the base side of dyn-929, less `13bb5c0c4961`
(its time is in the mesh export, dyn-148). Each part ran once on each side, on
one core for each side of a 4-core cloud machine, with a 520 s stop and no
validator. Base is `main` `29eb7ff7`, head is `b55b4588`. The times are CPU
seconds, because other work ran on the machine. Identity compares the SHA-256
of the STEP text, of the mesh and of the metadata. The sample is Dev parts under
1.5 MB in a fixed random order; it compares `main` `79e6d03b` with the merge of
this change on it. The three changes are in `src/catpart/brep`: the dense
projection keeps basis values it already computed, the ranking of store pairs
and their full check stop at the first point that rules a pair out, and the
distance to a stored quadric or torus does less work for each point.

`scripts/triage/build_dyn964_emitter_speed.py` writes
`docs/evidence/data/dyn-964-emitter-speed.csv` and the table under Result from
the two run files; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn964_emitter_speed.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-964:result-table:begin (written by the builder from the CSV; do not edit) -->
| measure | base | head |
|---|---|---|
| slow parts run | 13 | 13 |
| slow parts under the emitter cap, CPU time | 1 | 6 |
| CPU s of the slow parts that ended on both sides | 3053.8 | 2503.2 |
| slow parts with the same STEP, mesh and metadata |  | 9 |
| sample parts with the same output |  | 478 |
| sample parts with another output |  | 0 |
| sample parts stopped before they ended |  | 6 |
<!-- dyn-964:result-table:end -->

More of the slow parts end inside the cap, and no compared output changes.
No part is shown to become exact. Three of the parts that now end in time
(`64d646b1dbf7`, `f4a5df2adceb`, `086a4effaab7`) stop the OCCT validator at its
own time limit, and `50cd280f35dc` fails Rule 3. The refused parts with framed
sweeps got no faster.

## What this does NOT show

No full Dev run and no exact count. Each side of a part was timed once, on a
machine that is not the one that makes the published figures. A part with an
empty time was stopped at 520 s. The peak memory was not measured.

## Reopen criterion (ADR-0008)

A Dev part whose STEP text, mesh or metadata differs between the two sides.

## Sources

- `docs/evidence/data/dyn-964-emitter-speed.csv` (generated)
- `scripts/triage/build_dyn964_emitter_speed.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #872
