---
sources:
  - docs/evidence/data/dyn-933-stored-solids.csv
  - docs/evidence/data/dyn-933-control-parts.csv
---

# dyn-933: the STEP file of the solid that the store describes (2026-12-23)

Issue #1281. It uses the readers of #1232 (solids, revolutions, extrusions and
B-spline curves of the E5 store).

## Question

The writer starts from the mesh: it fits a surface to each face and looks for the
edges between them. Many parts stop there, with a face that no surface fits, or
an edge that no curve follows. The E5 store has the solid itself: its shells,
faces, loops, edges and vertices, and an exact surface and curve for each one.
How many of the refused Dev parts can be written from it?

## The rule

`stored_solid_step` in `src/catpart/brep/stored_solid.py` writes the bodies of the
store that the mesh shows. The emitter asks for them only when every road from
the mesh ends in a refusal, so a part that `main` writes does not change.

The mesh stays as the file has it. Rule 3 then compares two readings of the file:
the vertices of the mesh, and a solid that never saw them. No tolerance changes.

What the records say, beyond dyn-926:

- **The parameter of a curve is the one of its first form.** The other forms, on
  the other faces, have their own numbers for the ends of an edge.
- **An edge ends at an offset inside a segment**, and a fifth-degree form says in
  its header which knot starts segment 1.
- **A plane leaves out the components of its axes that are zero**, and a byte
  after the origin says which. A chamfer can have a left-handed frame.
- **The direction of an edge in a loop needs three signs:** the one of the loop,
  the own sense of the face, and its sense in the shell. With the three, each edge
  has two uses in opposite directions: 188,647 edges of the Dev parts that the store
  describes whole, and no exception.
- **The store joins two corners that are 0.001 mm apart.** The side of a letter of
  that height has two edges between the same two vertices. There the corners go
  apart, with an edge between them. It has to have exactly two faces, or the part
  is refused.

An edge is a line, a circle, the border of a patch as its exact curve, or a cubic
that follows the stored form within 1e-5 mm.

A part is refused, with the reason, when a record does not read, when two forms of
an edge are apart, when a vertex of the mesh is on no stored face, or when a body
that the mesh shows is missing.

The declared volume tolerance is the one of the other writer. A patch has no
radius to say how far a chord is from it, so there the gap is measured.

## Method and reproduce

```sh
python scripts/triage/build_dyn933_stored_solids.py --corpus-root <corpus> --out <dir>
python scripts/triage/build_dyn933_stored_solids.py --validate <dir>   # needs OCCT
python scripts/triage/build_dyn933_stored_solids.py --results <dir>
python scripts/triage/build_dyn933_stored_solids.py --check
```

The parts are the 419 of dyn-938 that are not exact.

The data are of commit `81772258` (code of PR #1299 / PR #1306), on the build VM, with all 419 parts. The
validator ran one part after another.

## Result

The writer gives a STEP file for 145 parts, and **61 of them are exact**: the
official validator accepts them with every rule. By what stopped each one before:

| Before, in dyn-938 | Exact now |
| --- | ---: |
| `unfitted-faces` | 26 |
| `unsupported-surface` | 16 |
| `timeout` | 8 |
| Rule 2 | 4 |
| `no-closed-shell` | 2 |
| lost worker of the validator | 2 |
| `edge-spline-exceeded` | 1 |
| Rule 3 | 1 |
| `shell-wire-unclosed` | 1 |

The emitter asks the store only after a refusal. The 8 of `timeout` and the 7 that
the validator stopped do not get there yet, so
46 [derived: 61 - 8 - 7] of the 61 can count in a run on all Dev.

The other 84 files:

- **45 stop at Rule 3.** 11 of them differ in the volume only. The others have a
  vertex of the mesh too far away: in 5 it is more than 3 mm. In the
  others it is 0.0011 to 0.0103 mm, in the ones that I looked at on the edge of a
  fillet.
- **18 end the worker of the validator**, by its time limit or a crash.
- **21 are not valid for OCCT.** 20 of them have the letters that are 0.001 mm
  high. The corners are apart in the file, and OCCT refuses the solid all the
  same. Why is not known.

The store gives no file for the rest: 152 have no E5 store, 84 have no body in it
that makes the mesh, 29 have no mesh, and 9 have a record that is not read, two
forms of an edge that are apart, or a face of the mesh that is on no stored face.

**Control.** 497 exact parts of dyn-930 went through OCCT with an older version of
the code (`3cd7acb0`), and 476 were exact from the store too. They keep the road of
the mesh.

## What this does NOT show

- The official rate. That is a run on all Dev with the merged code.
- Held-out files. None was opened (ADR-0005).
- That the mesh and the store agree in the parts that Rule 3 stops.

## Next

- A part that ends in the validator, or in the 300 s of the runner, never asks the
  store. Asking it first would need a proof that no exact part is lost.

## Reopen criterion (ADR-0008)

A part with a solid from this road that passes the validator and does not have the
shape that CATIA shows.

## Sources

- `docs/evidence/data/dyn-933-stored-solids.csv`, written by
  `scripts/triage/build_dyn933_stored_solids.py`
- `docs/evidence/data/dyn-933-control-parts.csv`: the official validator on the
  exact parts of dyn-930, with the older code
- `docs/evidence/data/dyn938-dev-parts.csv`
- Issues #1281, #1232, #1283
