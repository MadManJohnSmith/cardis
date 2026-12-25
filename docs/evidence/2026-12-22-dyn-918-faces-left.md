---
sources:
  - docs/evidence/data/dyn-918-faces-left.csv
  - docs/evidence/data/dyn-918-exact-parts.csv
---
# dyn-918: the Dev parts that are still not exact, and three faults that kept a stored surface out (2026-12-22)

Issue #1254, child of #846.

## Question

After the nine PRs of #1271, what stops the parts that are not exact yet? And does a face that lies
on a surface of the file always get it?

## Three faults of the writer

1. **A large face.** `match_decoded_bspline_group` makes its second, denser search only on faces
   of 512 points or fewer. That is a limit of work. On a spring or a long sheet the first scan ends
   on the wrong turn, so a face of 700 to 9,000 points got nothing, with every vertex on the
   surface. Now a large face makes the dense search too, and only when no surface fits. A surface
   that is not the one of the face goes out at its first points.
2. **The nearest point of a long patch.** `surface_nearest` takes at most eight steps, and it limits
   both parameters by the longer side of the domain. On a patch 0.08 by 1500, a step across the
   short side can go from border to border and stop there. One or two vertices of a face were then
   0.004 mm to 4 mm "off" a surface that they are on, and the writer said `unsupported-surface`.
   Now, when the search with one start per span is still off, a damped descent goes on from its
   starts. Each of its steps ends closer or is not taken. The new point counts only when it is more
   than 1e-4 mm nearer, so **a distance can only get smaller**, and the last digits of the others stay.
3. **Revolutions.** The file stores a surface of revolution in class `0xd3` of the E5 store
   ([dyn-826](2026-12-15-dyn-826-srf06-revolution-store.md)) and in the framed class `0x2d`. The second
   try reads them now, as a rational B-spline, because Rule 1 does not have
   `SURFACE_OF_REVOLUTION`.

No tolerance, no limit of time and no rule changes.

## Method

`exact_step_corpus_run.py`, the official runner with OCCT, on the Dev parts that are not `exact_ok`
in [dyn-930](2026-12-23-dyn-930-dev-rerun.md), stop at the writer or at the check, and are on this
machine. Parts with no closed shell or with no geometry are not in it, because nothing here can
change them, and neither are the 52 that passed the 300 s there. After is `main` at `99b6f9d6` with
this change. Before is that `main` alone, and it ran on the parts that are exact after.

The exact parts of dyn-930 on this machine wrote their STEP file twice, with the change and with its
three parts off. When the two texts are not the same, the official runner read the new one.

The parts that are not exact ran with a first version of this change. It also moved a point that was
less than 1e-4 mm nearer. The parts that are exact after ran again with the version of this commit.

For a part that ends in `unfitted-faces`, `build_dyn918_faces_left.py --measure` takes the faces
with no surface, the 12 largest, and looks for the closest surface that the file stores. A part goes
in the worst group of its faces.

## Result

<!-- dyn-918:result-table:begin (written by the script from the CSV; do not edit) -->
| what stops the part | parts |
|---|---:|
| a face has no exact surface (`unfitted-faces`) | 127 [derived: rows of the CSV] |
| … every face is on a stored surface within 1e-3 mm | 0 [derived: rows of the CSV] |
| … the mesh is up to 0.02 mm away from its stored surface | 44 [derived: rows of the CSV] |
| … no stored surface that a reader knows | 57 [derived: rows of the CSV] |
| … no face to measure | 26 [derived: rows of the CSV] |
| the writer passes its time limit (`timeout`) | 22 [derived: rows of the CSV] |
| an edge of two exact faces does not close (`edge-spline-exceeded`) | 18 [derived: rows of the CSV] |
| a vertex of the mesh is more than 1e-3 mm from the solid (`rule3-distance`) | 18 [derived: rows of the CSV] |
| OCCT passes its time limit (`worker`) | 13 [derived: rows of the CSV] |
| the volume is not the one of the mesh (`rule3-volume`) | 11 [derived: rows of the CSV] |
| OCCT says that the solid is not valid (`rule2`) | 5 [derived: rows of the CSV] |
| nothing says which border of a face is the outer one (`loop-role-undecided`) | 2 [derived: rows of the CSV] |
| a corner of two exact faces has no point (`corner-refit-degenerate`) | 1 [derived: rows of the CSV] |
| the part has too many triangles for the fits (`fit-budget-exceeded`) | 1 [derived: rows of the CSV] |
| the border of a face does not close (`shell-wire-unclosed`) | 1 [derived: rows of the CSV] |
| **parts left** | 219 [derived: rows of the CSV] |

Gained, 12: `0520840350b4`, `25122b070f39`, `4436caff13c9`, `4902c6507a31`, `6b05e15dfe31`, `9c313c5fc016`, `adc0b404f024`, `b0b76dc355b2`, `c631705964eb`, `d4a6712936b0`, `d696356b0f57`, `d9ad440e027b`.

Lost, 0: none.
<!-- dyn-918:result-table:end -->

**The exact parts stay exact.** 854 [derived: rows of dyn-918-exact-parts.csv] parts of dyn-930 are
`exact_ok` and are on this machine. 852 [derived: its rows with two equal hashes] of them write the
same STEP file byte for byte. `49b5981a0a13` and `505a36f64a44` write another one, and both are
still `exact_ok`.

**On the `main` of dyn-938, five parts are gained.** It is `515494d1`, with #1284 and #1291. Six
of the twelve are exact there already, by another way: `adc0b404f024`, `4436caff13c9`,
`6b05e15dfe31`, `9c313c5fc016`, `b0b76dc355b2` and `d4a6712936b0`. This change adds `25122b070f39`,
`4902c6507a31`, `c631705964eb`, `d696356b0f57` and `d9ad440e027b`. `0520840350b4` gets its surface, and stops at
a vertex 0.057 mm from an edge. The table is the one of `99b6f9d6`, and the parts it counts are the ones left there.

**Changed after these runs.** On the `main` of dyn-938 two exact parts were lost, `7bfee99f85f2` and
`f5f7741ebcaa`, with a vertex 0.124 mm away: the descent also moved a point of an edge. They were not
exact in dyn-930, so the control above does not have them. Now only the check of a face asks for the
descent (`descend=True`), and both are `exact_ok` again with the official runner. The rows of the
CSV files are from before that change.

## What this does not show

- **In the second group the file disagrees with itself.** The mesh of the thread of a `SP02` nut is
  0.003 mm to 0.01 mm away from the surface that the same file stores. The STEP can have the
  stored surface or the mesh, and Rule 3 asks for 0.001 mm between them. No reader can fix that.
- **A part in `worker` has its STEP file, and nobody knows if it is right.** The five springs
  of `SP-02` are there, with models of teeth of many thousands of faces. `4ae0392d45b1`
  passes the three rules when OCCT has 203 s in place of 60 s.
- The surface that a face of the third group needs is not named here. The measure looks only at the
  12 largest faces of a part.
- 62 Dev parts are not on this machine.
