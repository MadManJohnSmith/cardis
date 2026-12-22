---
sources:
  - docs/evidence/data/dyn-904-framed-sweeps.csv
---
# dyn-904: the file stores its fillets and ruled surfaces, classes 0x32 and 0x39 (2026-12-22)

Issue #1216, child of #846. The second try that uses these surfaces is the one of #1202.

## Question

After #1202, many refused parts still have faces with no exact surface, and most of them are
fillets of variable direction. Does the file store the surface of a fillet, and is it exact?

## The records

They are length-framed records of `CATPrtCont`, like the ones of
[dyn-900](2026-12-22-dyn-900-stored-surface-retry.md), and records of the E5 store. Each one
has the degree, always 5, the knots, and a table with the columns of the section. For each
column and each knot there is a value, a first and a second derivative. Between two knots each
column is the polynomial of degree 5 with those ends, so nothing is fitted.

- **Class `0x32`, or `0xd8` in the E5 store, a rolling-ball fillet.** Ten columns: the point
  where the ball touches the first wall, the point where it touches the second one, the centre
  of the ball, and the angle between the two points. The end of the record has the radius.
- **Class `0x39`, or `0xf3` in the E5 store, a ruled surface.** Six columns: two points of each
  line. The end of the record gives the parameters of the two points, and from where to where
  each line goes.

**The head has four forms,** and the values and the end are the same in all of them:

- the number of knots, the degree and the number of knots again, in integers of four bytes;
- the same with packed integers. A value under 64 is one byte, `4 v + 1`. A larger one is the
  byte `0x08`, `0x18` or `0x38` and then one, two or three bytes;
- the byte `0x80` and a lane of knots like the ones of the B-spline surfaces, with packed
  integers. `claude` found this one with the reader of #1212;
- the same with integers of four bytes, in the E5 store.

**The law of a fillet.** At every knot, both contact points are at the radius from the centre,
and the angle is the one that the three points give, within 1e-6. At an end of the sweep the
angle can be 0, where the two walls meet.

**The law of a ruled surface.** The distance between the two points is the difference of their
parameters, within 1e-6. When the lines go exactly from one point to the other, the parameter
is not a length, and there is no law to check.

A record that breaks its law is not read.

**The STEP entity.** The arc of a fillet is a rational quadratic, and a line is a line. Both
sweeps are B-spline surfaces of degree 5 along the sweep, with the poles computed from the
stored derivatives. A fillet whose centre runs along a line or a circle is written as the
cylinder or the torus that it is.

## Method

`scripts/triage/build_framed_fillets.py --census` read all the public Dev parts of the machine,
1,319 of 1,381. Two checks do not use the law that the reader uses:

- **The control:** the same record with its numbers moved by one place. If the law passed there,
  it would say nothing.
- **Between two knots:** the file has no value there. The radius of the ball is measured again
  in the middle of each space. It is right only if the derivatives and the degree are.

## Result

<!-- dyn-904:result-table:begin (written by the script from the CSV; do not edit) -->
| class | parts | records | follow the law | control |
|---|---:|---:|---:|---:|
| `0x32` fillet | 110 [derived: rows with fillet_read over 0] | 58017 | 57720 | 0 |
| `0x39` ruled | 42 [derived: rows with ruled_read over 0] | 789 | 783 | 35 |

Largest error of the radius between two knots: 4.3e-04 mm in `6a92634b42b9`, and under 1e-4 mm in 108 [derived: rows of between_knots_mm] parts.

| form of the record | parts | records that follow the law |
|---|---:|---:|
| framed, integers of four bytes | 75 | 57314 |
| framed, packed integers | 2 | 171 |
| framed, as the B-spline surfaces | 18 | 588 |
| E5 store | 34 | 430 |
<!-- dyn-904:result-table:end -->

- **Fillets:** no record passes the control.
- **Ruled surfaces:** the control passes in the records whose lines go from one point to the
  other, because those have no law. A face still has to pass every vertex to take one.

What this does to the exact STEP is in the `ab-*.csv` of the pull request.

## What this does not show

- **The threads of the nuts are not in these two classes.** `M4_Nut.CATPart` has no ruled record.
  The flanks are in class `0x34`, which #1212 reads. Without them the ladder gives a small
  cylinder to each strip of a thread, and an edge of it then ends in `edge-spline-exceeded`. So
  the nuts need the two readers together.
- **Fillets of variable radius are not read.** Two parts have one that goes from 4 mm to 3 mm.
  Neither is an arc that goes past the two walls, which one record has.
- The other records that break the law are not explained. They are the difference between
  `records` and `read` in the CSV. In the ones that I opened, the first knots are right and the
  end of the record is not.
- The meaning of the smaller multiplicities that some records list is not used. The values and
  the derivatives already say how smooth the sweep is.
