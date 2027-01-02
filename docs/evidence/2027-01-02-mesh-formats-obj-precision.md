---
sources:
  - docs/evidence/data/mesh-formats-415cc39c.csv
---
# Mesh export formats against PLY: OBJ lost precision

## Method

The clean Dev `.CATPart` files on the machine were exported with each writer,
and every coordinate and index was read back and compared as float32 with the
mesh in memory. Python: PLY, STL, OBJ and GLB from `catpart.export`. Browser:
STL, OBJ and GLB from `site/viewer/export.js` in Node, fed by the WASM decoder.
The comparison script is a one-off and is not committed.

## Result

STL, GLB and all face indices matched. OBJ did not
([data](data/mesh-formats-415cc39c.csv)):

- Browser OBJ wrote 7 significant digits: 1140 of 1243 meshes had a coordinate
  that did not read back, by up to 0.05 mm. It now writes 9. What still differs
  is on purpose: values under 1e-12 mm are written as `0`.
- Python OBJ printed 9 digits of the double, not of the float32: 19 of 1297
  meshes read back one float32 step away from PLY. It now rounds to float32
  first, and 0 differ.

## What this does NOT show

Only part exports, not assemblies. The browser count is lower than Python's
because the WASM decoder refuses some parts that Python meshes.
