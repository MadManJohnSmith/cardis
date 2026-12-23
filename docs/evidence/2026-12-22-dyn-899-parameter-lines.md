---
sources:
  - docs/evidence/data/dyn-899-parameter-lines.csv
---
# dyn-899: strips of one stored patch are one face (2026-12-22)

Issue #1206, parent #857.

## Question

The edge between two faces is computed where their surfaces cross. When both
faces are on one smooth surface, or on two halves of a tube, the surfaces are
tangent along the edge and the crossing has no stable solution. Which parts does
that stop, and can the edge be avoided or read from the file?

## What the parts have

A see-body mesh cuts each half of a tube into strips. Each strip was matched to
the same stored B-spline patch, but `_merge_compatible` never joined two
B-spline groups, so the emitter looked for an edge between a surface and itself.
A short strip was worse: its few vertices also fit a plane, or a cylinder of
another radius, so it got that surface, and that surface crosses the tube.

## Method and reproduce

* Adjacent groups on the same decoded patch, with the same sense, are one face
  (`surface_fit.py`). A strip with a fitted surface takes the decoded patch
  beside it when all its vertices are on that patch, every triangle of it faces
  the same way, and a chord that both share leaves the patch: a real face of
  another surface would meet the patch along that chord. A flat cut into
  a dome also has its rim on it, so the strip may leave the patch between its
  vertices by no more than four times what the strips beside it do.
* When the crossing still refuses an edge, or needs the relaxed bound, the line
  of constant `u` or `v` through the edge is tried (`exact_solid.py`). Every
  vertex of the edge must be on the line, in order, and the samples between them
  on both surfaces.
* A corner that the refit refuses is measured again from one seed per knot span.
  On a long tube the coarse scan ends on the far side and reads the diameter.

No tolerance changes: each test uses the bound that the emitter already had.

The CSV has the parts whose mesh changed route in dyn-891, the slow parts of
#872 and the parts that `main` refuses with `edge-spline-exceeded`. Before is
the official run of `main` in dyn-890. After is the official runner with OCCT on
this change, with the same limit of 300 s per part.

`n1206_shape_distance.py` checks the shape of the gained parts without the
volume. It measures the largest distance from the mesh to the solid, on a grid of
points on each triangle, and from the solid to the mesh. Facets cut a
round face, so neither distance is zero. A solid with a piece too many has a
second distance as long as that piece. The control shows it: it is that second
distance when the mesh loses the last tenth of its length.

```sh
python scripts/triage/build_dyn899_parameter_lines.py --check
```

## Result

**Read the row of the volume tolerance first.** In those parts Rule 3 compares
the volumes with a relative tolerance of 1 or more, so that check cannot refuse
them. Their proof is the distance of every mesh vertex to the solid (Rule 3 as
well, limit 0.001 mm) and the second table, which does not use the volume.

<!-- dyn-899:result-table:begin (written by the builder from the CSV; do not edit) -->
| 136 Dev parts | parts |
|---|---:|
| `exact_ok` before | 19 |
| `exact_ok` after | 35 |
| gained | 16 |
| lost | 0 |
| gained, and the volume check of Rule 3 cannot refuse it (tolerance of 1 or more) | 13 [derived: gained rows with volume_tol_rel >= 1] |

| Gained part | Before | Seconds | Faces | Largest vertex distance, mm | Volume against the mesh | Volume tolerance |
|---|---|---:|---:|---:|---:|---:|
| `0e4bc645f64c` | `timeout` | 104.7 | 4 | 3.84e-05 | 0.0321 | 16.4 |
| `153a33fb45e2` | `no-closed-shell` | 132.7 | 6 | 3.08e-05 | 0.0147 | 62.8 |
| `18bb4ca6a3e1` | `timeout` | 123.0 | 4 | 6.33e-05 | 0.0217 | 16.4 |
| `1a81ce1bc194` | `edge-spline-exceeded` | 31.6 | 8 | 3.39e-06 | 0.0184 | 0.169 |
| `42f48ec172b3` | `edge-spline-exceeded` | 29.4 | 4 | 1.47e-05 | 0.0372 | 17.7 |
| `5abff0b101e4` | `no-closed-shell` | 106.8 | 8 | 5.24e-05 | 0.0261 | 20 |
| `5e75b5fbdf9e` | `no-closed-shell` | 33.7 | 4 | 1.17e-05 | 0.0431 | 17.5 |
| `827c5b7ab5cf` | `no-closed-shell` | 55.3 | 6 | 6.21e-05 | 0.0272 | 8.31 |
| `84037f7a16cc` | `no-closed-shell` | 53.2 | 4 | 2.52e-05 | 0.0274 | 8.78 |
| `92b9ef170a57` | `timeout` | 145.6 | 4 | 6.63e-05 | 0.00261 | 16.4 |
| `9d5344e98ba2` | `timeout` | 95.4 | 4 | 4.9e-05 | 0.0185 | 16.3 |
| `b03ad04a6ec3` | `edge-spline-exceeded` | 23.4 | 8 | 3.39e-06 | 0.0184 | 0.169 |
| `cb6454b50f3a` | `no-closed-shell` | 193.9 | 14 | 8.17e-05 | 0.0252 | 15.3 |
| `d3027997ef2f` | `timeout` | 95.3 | 6 | 3.49e-05 | 0.0235 | 11.5 |
| `f32351260640` | `edge-spline-exceeded` | 129.7 | 4 | 5.44e-05 | 0.0179 | 16.4 |
| `ff716a8865e0` | `edge-spline-exceeded` | 36.7 | 4 | 6.01e-05 | 0.00939 | 0.0786 |

| Gained part | Mesh to solid, mm | Solid to mesh, mm | Control, mm |
|---|---:|---:|---:|
| `0e4bc645f64c` | 0.269 | 0.27 | 92.3 |
| `153a33fb45e2` | 0.544 | 0.725 | 63.5 |
| `18bb4ca6a3e1` | 1.03 | 0.847 | 350 |
| `1a81ce1bc194` | 0.197 | 0.199 | 17 |
| `42f48ec172b3` | 0.228 | 0.211 | 51.2 |
| `5abff0b101e4` | 0.481 | 0.681 | 130 |
| `5e75b5fbdf9e` | 0.192 | 0.195 | 17.9 |
| `827c5b7ab5cf` | 0.44 | 0.716 | 69.1 |
| `84037f7a16cc` | 0.211 | 0.212 | 28.9 |
| `92b9ef170a57` | 0.749 | 0.718 | 39.2 |
| `9d5344e98ba2` | 0.263 | 0.265 | 107 |
| `b03ad04a6ec3` | 0.197 | 0.199 | 17 |
| `cb6454b50f3a` | 0.558 | 0.831 | 267 |
| `d3027997ef2f` | 0.254 | 0.256 | 89.9 |
| `f32351260640` | 0.293 | 0.369 | 32.4 |
| `ff716a8865e0` | 0.227 | 0.229 | 32.6 |

| Still not exact, after | Parts |
|---|---:|
| `bspline-degenerate` | 1 |
| `edge-spline-exceeded` | 90 |
| `no-closed-shell` | 2 |
| `unfitted-faces` | 6 |
| `unsupported-surface` | 1 |
| `validation_failed` | 1 |
<!-- dyn-899:result-table:end -->

## Limits

* The volume tolerance of Rule 3 grows with the area over the volume, and a thin
  tube has a lot of area. This change does not touch that rule.
* The second table compares the solid with the mesh, not with CATIA. It cannot
  see a piece that both of them lack.
* The parts of dyn-891 also have another mesh than in dyn-890: #1187 closed it.
  Part of their gain comes from there.
* Before and after ran on different machines. The seconds are of this run only.
* A line whose weights differ along it is not used, and neither is an edge that
  crosses a patch diagonally.
