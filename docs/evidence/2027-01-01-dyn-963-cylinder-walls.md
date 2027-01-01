---
sources:
  - docs/evidence/data/dyn-963-cylinder-walls.csv
---
# dyn-963: the twisted cylinder walls on `fou` are not in the mesh (2027-01-01)

Issue #806, #798. Follows the review of #1732, which fixed twisted cone walls on
`740a5d6654eb` and listed two cylinder strips there (36° and 46°) as open.
`src/` and `port/` are unchanged: no metric moves with this note.

## Question

Do the 36° and 46° cylinder strips put triangles inside their cylinder in the
mesh that the decoder returns? L2 cannot tell: the shell stays closed.

## Results

No. Those angles are the strip that `_triangulate_cylinder_face` builds.
`_crosses_bore` refuses a cylinder wall with a side over two arc steps (30°),
and `_triangulate_cylinder_polygon` then meshes both faces. The cone guard of
#1732 has the same limit.

| face (r = 3 mm) | strip turn | strip depth | mesh turn | mesh depth |
|---|---|---|---|---|
| 23744 | 35.6° | 0.1437 mm | 15.0° | 0.0257 mm |
| 23748 | 46.4° | 0.2423 mm | 15.0° | 0.0257 mm |

0.0257 mm is the sag of one 15° chord on a 3 mm radius.

Over the Dev parts present, no face of the 58 has a mesh triangle that turns
more than 30°. All parts other than `fou` stay within 0.86 % of their radius,
the sag of one arc step.

Two other faces of `fou` keep their strip, under the limit and deeper than one
step: 23618 (25.5°, 0.0740 mm) and 23614 (22.7°, 0.0588 mm). Face 22022
(r = 10 mm) is at 20.8° and 0.1640 mm.

## Method and reproduce

Depth is the radius less the shortest distance from the axis to a triangle's
sides. The 58 faces are the cylinder walls of the bodies that the `e5_planar`
body decoder builds, 9 of 699 Dev parts (the partial local corpus, and `fou`
from its manifest URL).

```sh
python scripts/triage/build_dyn963_cylinder_walls.py --run --corpus-root <root>
python scripts/triage/build_dyn963_cylinder_walls.py --check
```

## Limits

- Only the Dev parts present here were read, not the whole Dev split.
- A plain cylinder wall whose polygon route fails still keeps its strip,
  whatever it turns. None of the 58 faces is such a case.
- Faces of bodies that the decoder refuses are not measured.
