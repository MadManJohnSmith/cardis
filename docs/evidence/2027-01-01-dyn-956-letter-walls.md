---
sources:
  - docs/evidence/data/dyn-956-ab.csv
  - docs/evidence/data/dyn-956-probe.csv
  - docs/evidence/data/dyn-956-targets.csv
---
# dyn-956: the walls a micrometre high that the store leaves out (2027-01-01)

Exact STEP, the Dev parts that dyn-939 lists with a `BRepCheck_*` cause.

## Cause

A raised letter or pad a micrometre high has walls in the store where both long
sides have their own edge. Where one wall has no face, its two sides are one
edge, on the ground or on the letter. The outline of the other flat face then
goes to that edge and back by two steps of a micrometre. In the plane of that
face the steps have no length, and OCCT reads a wire that crosses itself.

## Change

`stored_solid._Writer` gives that face its own side on its plane, and writes the
missing wall between the two sides: a plane under a straight side, an extruded
B-spline under a curved one. A circle is left as it is. No tolerance and no
check changed. The added faces have the provenance `decoded`: their sides are
the stored edge and the same edge moved to the plane of the face.

## Method and reproduce

`base` is `main` at `29eb7ff7`, `head` is that tree with the change. The corpus
is the partial Dev corpus of one machine. `dyn956_probe.py` runs the two stored
roads on each local Dev part and records whether the new code runs. Where it
does not, the text is the same as before. The parts where it runs were measured
on both arms with `exact_step_corpus_run.py` (Rules 1 to 3, emitter limit
300 s). The target parts that are not local were fetched from their
`source_url`, checked against the manifest digest, and measured the same way.

```sh
python scripts/triage/dyn956_probe.py --corpus-root <dir> > final_probe.jsonl
python scripts/triage/build_dyn956_letter_walls.py --check
```

Separately, the text of the two stored roads of 60 parts where the new code does
not run was compared between the arms, and was byte for byte the same.

## Result

<!-- dyn-956:table:begin (written by the builder from the CSVs; do not edit) -->
| Corpus | Parts read | New code runs | Measured | Gained | Lost | Same |
|---|---:|---:|---:|---:|---:|---:|
| local | 698 | 31 | 31 | 9 | 0 | 22 |
| fetched | 6 | - | 6 | 3 | 0 | 3 |
<!-- dyn-956:table:end -->

The 12 target parts are in
[`data/dyn-956-targets.csv`](data/dyn-956-targets.csv):

- three with a missing wall are `exact_ok` with the change: `4f3ac4728a38`,
  `d594d37ad093`, `2aa2971373a4`;
- the others that are `exact_ok` were so before it;
- `d39149ebbfcc` has no `BRepCheck` cause left and fails Rule 3 on a vertex;
- `c9fdd85256ae`, `58ed8b2875b2` and `f41155d2d1eb` were not measured.

## What this does NOT show

- The Dev parts that are not local, 683 [derived: 1381 - 698] of the manifest
- Held-out parts: none was read
- A run of every local part under OCCT: only the parts where the new code runs
- The published exact rate: it does not move with this note
