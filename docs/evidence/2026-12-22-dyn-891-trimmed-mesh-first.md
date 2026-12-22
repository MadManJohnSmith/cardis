---
sources:
  - docs/evidence/data/dyn-891-trimmed-mesh-first.csv
---
# dyn-891: the trimmed see-body mesh goes before the untrimmed surface patches (2026-12-22)

Issue #1143.

## Question

A part can have a trimmed mesh in its see-body node and B-spline surfaces
without a trim. The export used the surfaces first. What changes when the
trimmed mesh goes first, and when the display sidecar reads points only from a
real record frame?

## Method and reproduce

**Route.** `_surface_fallback` (`export.py`, and its Rust twin) still builds the
surface patches. When some of them have no trim, it also reads the see-body
mesh, and that one wins if it has no open edge. If it has open edges, it wins
only when every declared face was read and it has fewer open edges than the
patches. The rule looks at the two meshes and never at a list of parts.

**Display points.** `_bagrep_arrays` parses the header of the array and does not
try the 17 byte offsets after the count any more. It refuses a table of colours.
With a header, the count alone says where the array ends. This matters in
`Cube` (`b00e31c89c8b`), where a zero word follows the array: its 17 points are
now the corners of the box of dyn-845, with no float of shift.
`_f32_point_runs` asks for the frame `52 00 <n> 01` right before the run and
refuses a table of exponents.

`scripts/triage/n263_route_census.py` measures one checkout, and the builder
joins two runs: before is `main` with #1182, after adds this change.

```sh
python scripts/triage/build_dyn891_trimmed_mesh_first.py --check
```

The CSV has the Dev parts that the change can reach: the ones that the audit of
2026-12-21 found on the surface or the display route, the ones with a see-body
mesh and the ones that failed L2. One of them, `8497f19a04c4`, was not
available on the machine of this run.

## Result

<!-- dyn-891:result-table:begin (written by the builder from the CSV; do not edit) -->
| 240 Dev parts | before | after |
|---|---:|---:|
| parts that pass L2 | 154 | 154 |
| parts whose mesh is untrimmed surface patches | 31 | 6 |
| open edges of the 25 parts that change route | 16896 | 996 |
| of those parts, closed meshes | 0 | 20 |
| bag-rep arrays read as points | 29 | 5 |
| parts whose points come from f32 runs | 8 | 1 |
| points in the display sidecar | 4533 | 3821 |
<!-- dyn-891:result-table:end -->

No part gains or loses L2, and no other part that passes changes its route.

The parts that failed before still fail. The ones that failed with
`empty-mesh` only because of points that are not points now say what is
missing: `empty-geometry-store` or `missing-geometry-store`.

## Limits

* Five of the parts that change route keep open edges: `07d3c70bcaa6`,
  `4d28b245678f`, `5e75b5fbdf9e`, `6895b2eee44d` and `c377cd208546`. All their
  declared faces were read, and they have fewer open edges than before.
* `989d0dbbdf54` loses its display points. Its arcs are real, but their record
  has another frame, which this reader does not know. Its mesh does not change.
* `89fad3db7102` keeps fewer points because the old run started inside the
  frame and every coordinate was shifted.
* The see-body mesh against the planar bodies (`4360727601d9`,
  `c98bce652d28`, `d5fe542dd694`, see dyn-883) is not part of this change.
