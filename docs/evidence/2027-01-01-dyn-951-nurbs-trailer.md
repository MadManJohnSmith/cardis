---
sources:
  - docs/evidence/data/dyn-951-nurbs-trailers.csv
  - docs/evidence/data/dyn-951-nurbs-trailer-faces.csv
---
# dyn-951: the 143-byte trailer of a packed B-spline surface (2027-01-01)

Issue #1175. `ab1c7b09f52a` and `ae85fae7b1e6` were refused with `surface-0xff`:
the framed reader took a packed class-`0x34` surface only with 141 bytes after
its poles.

## What the two bytes are

In the records joined from their stream pieces, every record with 141 or 143
bytes after the poles has this form:

| Bytes | Content |
|---:|---|
| 4 | `05 n 05 m` |
| 64 | eight f64 |
| 3 | `01 01 01` or `05 05 01` |
| 64 | eight f64 |
| 2 + | a packed number and an option, first direction |
| 2 + | a packed number and an option, second direction |
| 2 | `07 07` |

An option is `00`, or `01` and a packed number. With both options `00` the
trailer is 141 bytes. In the 143-byte records both are `01 0d`: one byte more in
each direction. So the two extra bytes are after the poles, and the knots and
poles are read as in the 141-byte records.

The layout is proven by the records. What the numbers **mean** to CATIA is not.

## Result

`--build` reads the two parts and the 20 parts of the partial Dev corpus that
have such records. Form is the three flags, then the bytes from the first number.

| Bytes | Form | Records | Parts |
|---:|---|---:|---:|
| 141 | `010101-010001000707` | 30955 | 19 |
| 141 | `010101-090009000707` | 1682 | 5 |
| 141 | `010101-09000d000707` | 156 | 2 |
| 141 | `010101-090011000707` | 28 | 2 |
| 141 | `010101-090019000707` | 14 | 2 |
| 141 | `010101-0d0009000707` | 178 | 2 |
| 141 | `010101-0d000d000707` | 114 | 2 |
| 141 | `010101-0d0011000707` | 14 | 2 |
| 141 | `010101-110009000707` | 28 | 2 |
| 141 | `010101-110011000707` | 1 | 1 |
| 141 | `010101-15000d000707` | 14 | 2 |
| 141 | `050501-090009000707` | 40 | 1 |
| 141 | `050501-09000d000707` | 10 | 1 |
| 141 | `050501-0d0009000707` | 9 | 1 |
| 141 | `050501-0d000d000707` | 13 | 1 |
| 141 | `050501-0d0011000707` | 1 | 1 |
| 141 | `050501-11000d000707` | 2 | 1 |
| 141 | `050501-110011000707` | 1 | 1 |
| 143 | `010101-09010d09010d0707` | 14 | 2 |
| 143 | `010101-09010d0d010d0707` | 14 | 2 |
| 143 | `050501-09010d09010d0707` | 1 | 1 |

The surfaces with the longer trailer, against data that does not come from their
record. "Neighbour points" are seven points of each edge of a face, taken from
the forms on the surface on the other side of the edge. "Mesh" is the group of
the exported mesh that lies on the surface.

| Part | Faces | Neighbour points | Max, mm | Faces with mesh | Max, mm |
|---|---:|---:|---:|---:|---:|
| `ab1c7b09f52a` | 21 | 364 | 2.5e-11 | 11 | 4.6e-06 |
| `ae85fae7b1e6` | 15 | 273 | 3.0e-11 | 3 | 4.3e-06 |

A face without a mesh group has none wholly on its surface, so for it only the
neighbour points are a check.

## End to end

One part at a time, `exact_step_emitter.py --part … --validate` on a desktop.

| Part | `main` | This change |
|---|---|---|
| `ab1c7b09f52a` | `fit-budget-exceeded`, framed road `surface-0xff`, 50 s | STEP, 1175 faces, 585 s |
| `ae85fae7b1e6` | `fit-budget-exceeded`, framed road `surface-0xff`, 142 s | STEP, 3091 faces, 490 s |

Neither STEP has a Rule 2 or 3 verdict: the validator worker passed its default
60 s limit. Run again on the `ab1c7b09f52a` STEP alone with `--timeout-s 2400`, it
passed that limit too. So it is not known whether either STEP is exact.

No part is gained: both take longer than the 300 s of the corpus run. The
fit-budget gate and the tolerances are unchanged. The time limit is what is left;
r23-b measured that most of it is the B-spline gap search in
`_volume_tolerance`, which this change does not touch.

## Reproduce

The two parts are not in the partial corpus, and their upstream files have
changed since the manifest. Use a copy with the manifest's sha256.

```sh
python scripts/triage/build_dyn951_nurbs_trailer.py --build <parts>
python scripts/triage/build_dyn951_nurbs_trailer.py --check
```

## What this does not show

- No A/B and no whole Dev run. The partial corpus has no 142- or 143-byte record,
  so the change reads nothing new there.
- 142 bytes (one option) follows from the layout and was seen in no record.
- The Rust twin `port/src/geometry/framed_brep.rs` (`tail_spline_surface`) still
  takes only 141. It needs the same change.
- `catpart.geometry.surface.PACKED_TAILS` accepts 141 to 143 by length alone, on
  raw bytes. Some of those records have other records' bytes inside their net.
  This change does not touch that reader.
- Dev parts only. No held-out file was opened.
