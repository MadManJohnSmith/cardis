---
sources:
  - docs/evidence/data/dyn-907-stored-extrusions.csv
---
# dyn-907: the file stores its extruded walls, classes 0xd2 and 0x2c (2026-12-22)

Issue #861 (N-445), child of #836. The second try that uses these surfaces is the one of #1202.

## Question

The wall of a pad with a spline or an ellipse in its sketch is not a plane or a cylinder, and the
writer had no exact surface for it. Does the file store that wall, and is it exact?

## The records

An extrusion is a curve that moves along a straight line. Its record has one reference to the
curve, the unit direction, two limits along it, the number 1, and the two ends of the curve
parameter. The law of the E5 form is the one of [dyn-852](2026-12-17-dyn-852-n305-srf07-extrusion-store.md).

**The same numbers come in three forms:**

- class `0xd2` of the E5 store, where a reference is the id of a record;
- class `0x2c`, a length-framed record of `CATPrtCont`, with ids;
- the same class with no ids. **There a reference counts records.** A byte with `01` in its low
  two bits goes back by the rest of the byte. One with `11` goes forward by the rest and one more.
  The bytes 4, 8, 12 and 16 go back by the integer of one to four bytes that comes after them. The
  count needs the rebuilt stream of #1147, because a split stream has records missing.

**The curve** is a B-spline, or a spline of degree 5 with values and derivatives at its knots, in
space or on a plane, or an ellipse on a plane. Each one is a B-spline with no error, so the wall is
a B-spline of degree 1 along the direction. Nothing is fitted.

- **The plane of the counted form leaves out the zeros.** After its origin there is one byte. Its
  low six bits say which of the six numbers of the two axes are zero and not there, bit 6 is
  always set, and bit 7 says that the four limits are not there either.
- **The ellipse, class `0x98`:** after the two half axes there are the tilt of the first axis on
  its plane, and the two ends of the parameter. The parameter is the angle from the first axis
  times `hypot(a, b)`. `e5_planar._ellipse98` reads the tilt as the first angle. For a circle this
  is the same. For an ellipse it is another curve. This note does not change that function.

## Why the STEP has a B-spline and not `SURFACE_OF_LINEAR_EXTRUSION`

Rule 1 of ADR-0006 has a closed list of entities, and that one is not in it. A B-spline of degree 1
along the direction is the same set of points, and a decoded B-spline is in the list.

## Two changes in how the writer uses them

- **Short spans.** The writer looks for the nearest point of a surface from the middle of each
  span. In a span that turns like a U, that can end on the far leg. A span that turns more than
  30 degrees gets a knot in its middle, which does not change the curve.
- **The wall ends on its own lines.** An edge of an extrusion is the curve at a limit, or a
  straight line at an end of the curve. The writer tries those lines of the patch before the
  projected spline, which can leave the wall in a loop. A line is taken only when every vertex of
  the edge is on it, in order, and it is on both faces.

No tolerance changes.

## Method

`scripts/triage/build_dyn907_n445_extrusions.py --census` read the public Dev parts of the machine,
1,319 of 1,381. The mesh does not take part in the reading, so it is the check: a face counts when
every one of its vertices is on an extrusion within 1e-3 mm, the limit of the writer.

The exact STEP is the official runner, `exact_step_corpus_run.py`, on every part with an
extrusion that is refused in [dyn-890](2026-12-22-dyn-890-dev-rerun.md), before and after this
change. Before is the branch of #1233. The parts that did not end in 400 s, before or after, have an
empty column in the CSV and are not in the table. The 718 parts of dyn-890 that are exact and are
on this machine ran again after the change: all of them are still exact. Two of them passed the
60 s of the OCCT check while the machine was full, and passed when they ran alone.

## Result

<!-- dyn-907:result-table:begin (written by the script from the CSV; do not edit) -->
| form of the record | parts | records | read |
|---|---:|---:|---:|
| `0xd2`, E5 store, ids | 40 | 164 | 133 |
| `0x2c`, framed, ids | 22 | 182 | 173 |
| `0x2c`, framed, references that count records | 35 | 1865 | 703 |

| check | right | control |
|---|---:|---:|
| references that count records and name a curve record, and the record after it | 950 | 141 |
| mesh faces on an extruded ellipse, and with the angles of `_ellipse98` | 17 | 2 |

675 mesh faces of 50 [derived: rows with faces over 0] parts have every vertex on an extrusion. The worst vertex is at 6.5e-04 mm, in `17930babf0fd`.

| exact STEP of the parts with an extrusion | before | after |
|---|---:|---:|
| `exact_ok` | 5 | 21 |
| `no-closed-shell` | 15 | 15 |
| `unfitted-faces` | 31 | 11 |
| `rule3` | 2 | 5 |
| `worker` | 0 | 5 |
| `edge-spline-exceeded` | 2 | 1 |
| `rule2` | 3 | 1 |
| `timeout` | 1 | 0 |

Gained, 16: `1806b46f94cc`, `3d9e3fe61afd`, `482a129f7ee3`, `49634184566d`, `626a954f522f`, `77645787e3e5`, `7e3a4e216954`, `842294f4694f`, `91084cfa4cea`, `9253a265661b`, `a9dc37110191`, `acdbeae229a3`, `b1984dff1fe4`, `bdc4d328cd13`, `c8de3cb0eb02`, `ee8b7579e49f`.

Lost, 0: none.
<!-- dyn-907:result-table:end -->

## What this does not show

- **An offset of an extrusion is not read.** Two parts have a wall at 40 mm from another one
  (`3f72f37af40d`, `ddb5df3a75c6`). STEP has an entity for it, and Rule 1 does not have it.
- **The count of records is not the whole law.** In the parts with a logo every reference lands on
  a curve record. In others, like `50cd280f35dc` or `a24fad697156`, most references land on a
  record of another class, so some records there do not count, and I do not know which. These
  extrusions are dropped, because the class has to be right.
- The other records that are not read are the difference between `records` and `read` in the CSV.
- `f92a08b7d6e5` has every wall now and is still refused. Its curve passes close to itself, and
  the nearest point of one vertex is on the other branch.
- The meshes of 62 Dev parts are not on this machine.
