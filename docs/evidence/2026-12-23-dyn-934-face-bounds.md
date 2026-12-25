---
sources:
  - docs/evidence/data/dyn-934-parts.csv
---
# dyn-934: faces with no outer bound, a hole that touches a border, and flat sides in pieces (2026-12-23)

Issue #1282, child of #865 (parts that write a STEP file and fail the last
check, or stop just before it).

**Result: five more Dev parts are exact, and no exact part that these rules
touch is lost.** Not an official figure.

Dev only. No held-out file was opened (ADR-0005). No tolerance moves (ADR-0006,
ADR-0007). `src/catpart/brep/` has no Rust twin.

## Result

<!-- dyn-934:result-table:begin (written by the builder from the CSV; do not edit) -->
| Rule | Parts where it acts | Exact before | Exact after | Lost |
|---|---|---|---|---|
| a sphere with only holes | 1 | 0 | 1 | 0 |
| a tube with a ring at each end | 6 | 5 | 6 | 0 |
| a circle that touches a border | 4 | 3 | 4 | 0 |
| a cylinder with a rim in two halves | 40 | 36 | 39 | 0 |
| a corner of one flat side in pieces | 1 | 0 | 1 | 0 |
| **all** | 52 | 44 | 51 | 0 |
<!-- dyn-934:result-table:end -->

"Before" is the official run (dyn-936, `main` at `8fbe223d`). "After" is `main`
at `515494d1` with this change, with the same runner and its Rules 1 to 3.

Two of the gains in the table are not from this change: `7e4cccc888d7` and
`e3d0bbc7e51b` are exact on `main` since #1291 (nut threads and tangent fillets).
The one part that is not exact, `84cbee894d09`, fails Rule 3 before and after.

## The five rules

All are in `src/catpart/brep/exact_solid.py`. In each part the surfaces and the
edges were right, and the bounds of one face were not.

**1. A sphere with only holes.** `34e031c0aa25` is a flange with a ball cut by
two planes. Both loops of the sphere run around a hole, so the writer found two
loops of the same sign and stopped with `loop-role-undecided`. A sphere closes
on itself: when every loop is a hole, the face is the ball without them, and no
loop is the outer one. Two loops around material are still refused, because they
are two faces.

**2. A tube with a ring at each end.** `4dfef8f2d50b` is a pipe swept along a
curve, and its wall is one B-spline patch that closes on itself. The writer knew
this case for cylinders, cones and tori, and not for B-splines.
`_rings_of_a_tube` asks whether a loop runs right round the patch.

**3. A circle that touches a border.** In `6523a7144def` (a clamp) a hole of
radius 4.545 mm touches the straight border of its face at one point. The fitted
radius is 3.2e-8 mm [derived: 4.54500010834076 - 4.54500007629395] longer than
the distance from the center to that point. So the circle crossed the border
twice, 0.0008 mm apart, and OCCT refused four faces. A full circle that touches
a straight edge at its own vertex now has the radius that reaches the vertex,
when the difference is at most 1e-6 mm.

**4. The seam of a cylinder with a rim in two halves.** `8be9434a877f` (an
audio jack) has a cylinder with a notch in one rim, and the other rim in two
halves. The seam ran through a vertex of each rim, and OCCT read the face with
one rim missing. Since #869 the seam goes to the vertex of a rim that is one
closed edge. Now, with no such rim, it goes to a vertex of the rim in two halves:
the one farther from the vertices of the other rims. Two rims in halves keep the
default seam, as before.

**5. One flat side in many pieces.** In `18d5ae4f7385` (a diode) one flat side
has many records, and the normals differ by noise. Where only those pieces meet,
no single point is fixed by their planes, and the refit stopped with
`corner-refit-degenerate`. The decoded vertex lies on all the planes within the
budget, so it stays.

## The other parts of the list

These were in the same list, and nothing here changes them.

| Part | State |
|---|---|
| `62aa3a4f2d11`, `ceee84085a19` | one or two loose flat sheets beside the solid, and the volume check counts them |
| `545707b9871a` | two closed bodies, and three open sheets that are not written |
| `346091a9dfba` | 240 planes, and the volume misses the limit by less than one percent |
| `c56ec82ab9b4` | two vertices of a rim are on the chord of the mesh and not on the arc, 0.011 mm inside |
| `e3e2c140c9f0` | it does not fail any more: #1291 (tangent fillets) made it exact |
| `0a769a61cfbc` | an opening that is tangent to both rims of its cylinder. A more exact curve does not help: OCCT refuses the wire also with a curve that is 1e-6 mm off |

## Method

`scripts/triage/build_dyn934_face_bounds.py --touched` renders each Dev part that
was exact in dyn-936, or that stopped at one of these checks, and writes the
parts where a rule acts. The official runner reads that list. The parts with
other refusals stop before these rules.

This machine has 950 of the 988 Dev parts of that kind. The other 38 are in a
public repository that is not there any more, so they did not run here. The next
official run covers them. The list was made on `main` at `0ad7143f`. The parts
that #1291 changed were rendered again after it, and one of them came in,
`e3d0bbc7e51b`.

```sh
python scripts/triage/build_dyn934_face_bounds.py --corpus-root DIR --touched OUT.csv
python scripts/triage/exact_step_corpus_run.py --manifest OUT.csv --corpus-root DIR \
    --emitter exact_step_emitter:emit_exact_step --out-jsonl RUN.jsonl
python scripts/triage/build_dyn934_face_bounds.py --from-run OUT.csv RUN.jsonl
python scripts/triage/build_dyn934_face_bounds.py --check
```
