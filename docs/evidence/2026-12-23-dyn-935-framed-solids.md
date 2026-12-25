---
sources:
  - docs/evidence/data/dyn-935-framed-solids.csv
---
# dyn-935: the solids that the framed records of CATPrtCont store (2026-12-24)

Issue #1283, child of #846.

## Question

#1281 writes the solid that the E5 store of a part describes. A part of an older version has no E5
store, but [dyn-902](2026-12-22-dyn-902-framed-brep-census.md) found its whole B-rep in the
length-framed records of `CATPrtCont`. Do those records say the same as the E5 ones, and how many
parts get an exact STEP from them?

## Result

<!-- dyn-935:result-table:begin (written by the builder from the CSV; do not edit) -->
| in dyn-938 | records | parts | STEP written | not run |
|---|---|---:|---:|---:|
| emitter_refused | ids | 24 [derived: rows] | 7 | 7 |
| emitter_refused | positions | 56 [derived: rows] | 21 [derived: rows] | 21 [derived: rows] |
| error | ids | 6 | 2 | 2 |
| error | positions | 26 [derived: rows] | 10 [derived: rows] | 10 [derived: rows] |
| exact_ok | ids | 48 [derived: rows] | 48 [derived: rows] | 48 [derived: rows] |
| exact_ok | positions | 189 [derived: rows] | 185 [derived: rows] | 185 [derived: rows] |
| validation_failed | ids | 3 | 2 | 2 |
| validation_failed | positions | 8 | 6 | 6 |

| why no STEP | exact in dyn-938 | not exact |
|---|---:|---:|
| `edge-forms-apart` | 1 | 1 |
| `edge-with-too-many-segments` | 0 | 1 |
| `form-0xff` | 0 | 3 |
| `mesh-face-on-no-stored-face` | 0 | 5 |
| `mesh-with-no-body` | 3 | 32 [derived: rows] |
| `no-mesh` | 0 | 10 [derived: rows] |
| `profile` | 0 | 2 |
| `surface-0xff` | 0 | 19 [derived: rows] |
| `timeout` | 0 | 2 |
<!-- dyn-935:result-table:end -->

The verdicts are of `scripts/triage/exact_step_validate.py`, with its own tolerances. **They are not
the official rate**, which changes only with an official run. The parts that are exact in dyn-938 are
the control: the emitter asks this road only after a refusal, so none of them changes.

## The laws

`src/catpart/brep/framed_solid.py` gives each framed record its E5 class and payload, and
`stored_solid.py` writes the solid as it does for #1281.

**Positions.** In the form without ids, the token of a record is a step from the position of the
record before it. The low two bits of the first byte say how the number is written:

| low bits | number |
|---|---|
| `01` | the other six bits, forward |
| `11` | the other six bits and one more, back |
| `00` | the next 1 to 4 bytes, forward |
| `10` | the next 1 to 4 bytes and one more, back |

A reference is the same number, counted back from the record that has it. With this rule every
reference of the control parts lands on a record of the right class.

**Senses.** A loop has one sense, and each of its edges has three. The edge goes on the hand of the
loop times the second and third ones, about the normal of the surface. The early form with ids has
no second one. In the form with positions each sense is one bit. The sense of an edge is about its
curve, so an edge whose parameter goes down is turned round.

**Short forms.** A line on a face, the end of a curve, a plane and a cylinder have a form that leaves
out what another record says, or a number that is 0 or 1. The docstring of each reader has its bits.

**Arc lengths.** An offset of a cylinder or a torus keeps the arc lengths of the first one, so its
parameters are not its own radius times the angle. The record has the ratio (cylinder) or both
lengths (torus).

**Fillets.** The second parameter of a stored fillet goes from 0 to its largest radius, and it is a
share of the angle. The written arc is a rational quadratic, which has another speed. The radius of
a fillet can change along it.

## Why some parts have no STEP, or a wrong one

- `mesh-with-no-body`: the mesh shows something that no stored solid has. Most of these parts are
  sheets.
- `surface-0xff`: a surface of a class that has no reader here. Most are offsets of a patch
  (class `0x31`), which STEP has as `OFFSET_SURFACE`. The metric does not take that entity.
- `rule-3` with a distance of 0.003 mm: these parts are 70 to 120 m away from the origin. The mesh
  has 32-bit coordinates, and there two of them are up to 0.0078 mm apart. The stored plane is at
  x = 110198.247 and the mesh at 110198.25 (`059d871a5f0b`). No tolerance moves for this.

## Reproduce

```sh
python scripts/triage/build_dyn935_framed_solids.py --measure CORPUS_ROOT --batch DIR
# With the Python that has OCCT, for each of the four lists:
python scripts/triage/exact_step_validate.py --batch-jsonl DIR/lote-0.jsonl \
    --out-jsonl DIR/res-0.jsonl --timeout-s 300
python scripts/triage/build_dyn935_framed_solids.py --verdicts DIR
python scripts/triage/build_dyn935_framed_solids.py --check
```

`tests/test_framed_solid.py` writes a cube in both forms, byte by byte, and has each law above.

## What this does NOT show

- The official rate, or any part of the corpus that is not on this machine.
- That the road is right for a part whose mesh is not in the file. Rule 3 compares the solid with the
  mesh of the same file, and both come from the same model.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

A part with a solid from this road that passes the validator and does not have the shape that CATIA
shows, or a framed record whose references land on a wrong class.

## Sources

- `docs/evidence/data/dyn-935-framed-solids.csv`: one row for each Dev part with framed faces.
