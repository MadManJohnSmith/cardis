---
sources:
  - docs/evidence/data/ab-6a730b6-9a30fbd-dyn126-ncs-100.csv
---
# A cosine rim refused for a rounding difference (`6f71ac5eba3f`, 2027-01-01)

Issue #810. `CAA-Rod-Part` was open in
[dyn-945](2026-12-31-dyn-945-l2-dev-left.md): its largest body did not decode
because of one edge with a cosine p-curve.

## Cause

The class-0x9b p-curve on a cylinder repeats the cylinder's `(umin, umax)`. The
reader asked for bit equality with the cylinder record. This file stores `umin`
a few units in the last place apart in the two records. The test now uses a
relative and absolute tolerance of 1e-12, in Python and Rust.

## Result

- The paired forms of the edge, on the plane and on the cylinder, give the same
  end points.
- The part passes L2 with a closed, manifold, oriented mesh; native Rust writes
  the same PLY bytes as Python.
- Of the Dev parts fetched on the measuring machine, only this one reaches the
  new branch of the test, so the export of the others cannot change.
- A/B on the [dyn-126 sample](data/ab-6a730b6-9a30fbd-dyn126-ncs-100.csv):
  no part changed.

## What this does NOT show

- The rebuilt WASM packages were not run in a browser.
- The Dev parts that could not be fetched were not scanned.
- No reference solid was compared with the mesh.
