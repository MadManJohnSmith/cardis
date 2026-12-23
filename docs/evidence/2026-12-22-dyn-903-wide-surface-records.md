---
sources:
  - docs/evidence/data/dyn-903-wide-surface-records.csv
---
# dyn-903: the B-spline surfaces in wide framed records (2026-12-22)

Issue #1212, parent #846.

## Question

`catpart.geometry.surface` reads a framed surface record of class `0x34` only
when its header is `a5 03 34`. Other headers have the same class with another
token width or flag. Do they hold surfaces, and do those give more exact parts?

## What the records are

The header is `[a5..a8][03|13|83][34][length, 4 bytes][token, 1 to 4 bytes]`.
Most payloads are the E5 surface of `parse_e5_surface` in a shorter form: the
same fields in the same order, the v lane first. Every `u32` is a packed
integer:

- one byte `(value << 2) | 1`, or
- a tag and the value: `08` and one byte, `18` and two, `38` and three.

The pole marker is one byte, `01` plain or `05` with weights. After the poles
there are 141, 142 or 143 bytes, and the reader accepts a record only when it
ends there. The other records hold the grammars that the reader already knew.

## Result

`build_dyn903_wide_surfaces.py --build` counts the distinct records in all Dev
parts.

| Count | Records | Parts |
|---|---:|---:|
| `frames` with a wide header | 50,099 | 97 |
| `packed`, the form above | 49,786 | 65 [derived: count(packed > 0)] |
| `older`, a grammar known before | 283 | 29 [derived: count(older > 0)] |
| `unread` | 30 | 13 |
| `decoded` as a surface | 49,023 | 94 |

A record that is read but not decoded fails a check that all surfaces have,
such as its largest coordinate.

**An edge across a tube is its circle.** With the surfaces in place, five servo
discs still failed Rule 3: one edge left its circle by 0.43 mm. That edge joins
a fillet and a wall that are tangent, so the projected curve drifts along them.
The line of the fillet surface there is rational, and the writer did not use
rational lines. Now it takes the circle when nine points of the line lie on one
within 1e-9 of its radius. The circle has to pass every vertex of the edge
within the tolerance of before.

With both changes on top of #1209 (joined strips), the official runner with OCCT
says: **12 of the 95 parts become exact, and 0 are lost.**

Six of the 12 are thin bundles where the volume tolerance passes 1, so the
volume part of Rule 3 refuses nothing. For all 12, `n1206_shape_distance.py`
measures the largest distance from the mesh to the solid and back. The two are
within 5 µm of each other, so no piece is missing and none is too many. They are
at most 0.26 mm: that is what the facets cut off the round faces. In four discs
OCCT leaves one face without triangles, so that face is not in the distance back.

## Reproduce

```sh
python scripts/triage/build_dyn903_wide_surfaces.py --check
```

The Rust twin reads the same surfaces: `port/tests/fixtures/exact_surfaces_parity.json`.

## What this does not show

- The mesh route does not use these surfaces, so L2 does not move.
- 92 of the 97 parts were not exact before. The ones that are still refused miss
  other faces, most of them fillets of class `0x32` (#1216).
- Two parts of the table have no run after the change: nothing in them is decoded.
- The class has 30 records that no grammar reads.
- Dev parts only. No held-out file was opened.
