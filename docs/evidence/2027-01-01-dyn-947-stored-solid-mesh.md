---
sources:
  - docs/evidence/data/dyn-947-stored-solid-mesh.csv
---
# dyn-947: a mesh from the exact reader, and the two records that it lacked (2027-01-01)

Issue #810, child of #813.

## Question

`cachete_soporte_mirror` (`8497f19a04c4`) keeps one closed body in the framed records of
`CATPrtCont` ([dyn-896](2026-12-22-dyn-896-last-two-parts-of-813.md),
[dyn-902](2026-12-22-dyn-902-framed-brep-census.md)).
[dyn-945](2026-12-31-dyn-945-l2-dev-left.md) left it `open`: no route read its faces.
Can the exporter mesh it with no law that the file does not show?

## Result

Yes. The part passes L2.

<!-- dyn-947:result-table:begin (written by the builder from the CSV; do not edit) -->
| measure | value |
|---|---:|
| faces of the largest body | 609 |
| of them, faces that e5_planar reads | 403 |
| of them, faces on a moved surface (0x3d) | 36 |
| of them, faces on an arc too wide for the STEP writer | 2 |
| edge ends with a place on a moved surface and on another one | 192 |
| of them, ends in one place | 192 |
| farthest of them (mm) | 8.6e-07 |
| control, rows for columns: ends in one place | 0 |
| vertices | 8966 |
| triangles | 18096 |
| closed, manifold and oriented | true |
| faces with the hand of the file | 609 |
| volume (mm3) | 138687.1 |
| volume with steps of half the angle (mm3) | 138538.7 |
<!-- dyn-947:result-table:end -->

`e5_planar` cuts each kind of face its own way and stops the body at the first one that it
does not know. The exact reader, `catpart.brep.stored_solid`, already had most of these
surfaces and forms. `catpart.brep.stored_mesh` cuts every face on those, in the same way:
one chain of points for each edge, and a Delaunay triangulation that keeps the loops in the
(u, v) plane. `framed_brep.decode` asks it only after `e5_planar` gives no mesh.

## What was missing

- **`0x3d` is a moved surface.** One reference to a surface, four limits, four packed ones,
  and 12 numbers: the images of the x, y and z axes and of the origin. (u, v) is the one of
  the surface before the move. The evidence is the edges: each has a second form, on a face
  that does not use `0x3d`, and the two forms end at the same place. The control reads the
  same nine numbers as rows. Only moves that keep the hand were seen, so a mirror is refused.
- **`0x0e` is a line in space:** a point, a unit direction, a 1.0 and two limits. It is the
  profile of the revolutions behind some of the `0x3d` records, so the same edges test it. The
  reader gives it as the B-spline of degree 1 that it is.
- **Two fillets have arcs over 175 degrees.** One rational quadratic does not write them, and
  that limit of the STEP writer stays. The mesh takes the points of the arc itself.

Two laws of the store that the mesh needs, both already in the exact reader:

- An end of an edge can give only the parameter of the curve. That is the one of its first
  form. When it does not give the place on another form, the corner does: the closest place.
- A loop can be listed against its senses, and then its order is turned, not its senses.

## Checks that do not use the mesh

- **The two sides of each edge:** every point of an edge is at most 0.05 mm from both of its
  surfaces, the limit that the exact reader has (`VERTEX_TOL_MM`). No tolerance changes.
- **The hand of each face:** the file says on which side of each face the solid is. The mesh
  turns whole faces until the shell agrees, without these senses, and they agree on all faces.
- **The volume** moves about 0.1 % with steps of half the angle.

## Other parts

On the 83 Dev files of the machine that ran this, the other 82 give the same PLY and the same
summary, byte by byte, as `47a9c21f`. An all-Dev A/B has not run.

## Reproduce

```sh
python scripts/triage/build_dyn947_stored_solid_mesh.py --measure cachete_soporte_mirror.CATPart
python scripts/triage/build_dyn947_stored_solid_mesh.py --check
```

`tests/test_stored_mesh.py` has a round bar, the same bar with its round side behind a move,
and a framed cube with one plane behind a `0x3d` record.

## What this does NOT show

- **The Rust port.** It has no twin of `stored_mesh`, so the site and the WASM still refuse
  this part.
- **Exact STEP.** The part is still refused there, at the two wide fillets.
- **A second copy of the shape.** The file has none, so nothing outside the B-rep was compared.
- **What the four ones of `0x3d` say**, or its limits. Other values are refused.
- **The `0x1d` forms.** Four edges on the spheres have one, and its bytes are not read. The
  sphere gives (u, v) for their points.
- **Bodies with a cavity or with more than one shell.** They are refused.
- **Held-out files.** None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

A `0x3d` record whose edges do not meet the ones of the next face.

## Sources

- `docs/evidence/data/dyn-947-stored-solid-mesh.csv`, written by
  `scripts/triage/build_dyn947_stored_solid_mesh.py --measure`
- Issues #810, #813

## A/B on all Dev

L2 on all 1,381 Dev parts, `47a9c21f` against `24076c99`
([rows](data/ab-47a9c21-24076c9-all-dev.csv)): 1,380 same, 1 gained, 0 lost.

Exact STEP on `dyn126-regression-200`, same commits
([rows](data/ab-47a9c21-24076c9-dyn126-regression-200.csv)): 200 same, 0 lost.
