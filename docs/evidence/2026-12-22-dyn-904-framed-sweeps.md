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
[dyn-900](2026-12-22-dyn-900-stored-surface-retry.md). The payload of the two classes starts
the same way: the number `n` of knots, the degree 5, `n` again, a byte, the `n` knots, and then a
table with the columns of the section. For each column and each knot there is a value, a first
and a second derivative. Between two knots each column is the polynomial of degree 5 with those
ends, so nothing is fitted.

- **Class `0x32`, a rolling-ball fillet.** Ten columns: the point where the ball touches the
  first wall, the point where it touches the second one, the centre of the ball, and the angle
  between the two points. The end of the record has the radius.
- **Class `0x39`, a ruled surface.** Six columns: a point, and another point at 1 mm on the same
  line. The end of the record says from where to where each line goes.

**The law.** In a fillet, at every knot, both contact points are at one radius from the centre,
and the angle is the one that the three points give, within 1e-6. In a ruled surface the two
points are at 1 mm, within 1e-6. A record that breaks its law is not read.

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

Then the parts with a sweep went through the emitter. That tree is this branch joined with #1209
(faster projection), because without it many of these parts take more than ten minutes. The
limit was 600 s for each part. The parts that finished ran again in the same tree without the
sweeps.

## Result

<!-- dyn-904:result-table:begin (written by the script from the CSV; do not edit) -->
| class | parts | records | follow the law | control |
|---|---:|---:|---:|---:|
| `0x32` fillet | 68 | 56889 | 56439 | 0 |
| `0x39` ruled | 20 | 702 | 693 | 0 |

Largest error of the radius between two knots: 3.5e-05 mm in `d7ed0772bd39`, and under 1e-4 mm in 68 parts.

| official run on `main` | with the sweeps | parts |
|---|---|---:|
| `unfitted-faces` | `not run` | 29 |
| `unfitted-faces` | `unfitted-faces` | 14 |
| `timeout` | `not run` | 5 |
| `timeout` | `timeout` | 5 |
| `unfitted-faces` | `emitted` | 5 |
| `no-closed-shell` | `not run` | 4 |
| `edge-spline-exceeded` | `emitted` | 3 |
| `exact_ok` | `not run` | 2 |
| `edge-spline-exceeded` | `edge-spline-exceeded` | 1 |
| `edge-spline-exceeded` | `not run` | 1 |
| `no-closed-shell` | `timeout` | 1 |
| `timeout` | `unfitted-faces` | 1 |
| `unfitted-faces` | `timeout` | 1 |

Emitted with the sweeps and not without them, in the same tree: 5 parts, `2e6108a2cf51`, `3a0f71e84397`, `4436caff13c9`, `6b05e15dfe31`, `745b831d78fa`.
<!-- dyn-904:result-table:end -->

`emitted` means that the writer reached its end. It is not `exact_ok`, because Rules 1 to 3
need OCCT, and this machine does not have it.

## What this does not show

- No gain of exact STEP is proven here. The official runner has to say it.
- **The threads of the nuts are not in these two classes.** `M4_Nut.CATPart` has no ruled record.
  The flanks are in class `0x34`, which #1212 reads. Without them the ladder gives a small
  cylinder to each strip of a thread, and an edge of it then ends in `edge-spline-exceeded`. So
  the nuts need the two readers together.
- The records that have the head of a sweep and break the law are not explained. They are
  counted in the CSV, in the difference between `records` and `read`.
- The meaning of the smaller multiplicities that some records list is not used. The values and
  the derivatives already say how smooth the sweep is.
