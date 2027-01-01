---
sources:
  - docs/evidence/data/ab-6a730b6-02401da-all-dev.csv
---
# The early chain of `e0bacb7ff69e` reads: one plane has flag byte 0x81

Issue #810. The part is `CAAMaiToolPathCustomization.CATPart`.

## Question

[dyn-945](2026-12-31-dyn-945-l2-dev-left.md) left it open with "the chain
records do not frame". Which record does not frame?

## Method

Each record of its longest `b3 00` chain was split on its own. One failed: a
plane (class 0x00c8) whose fifth body byte is 0x81; the rule allowed 0x00 and
0x80. The rest of its body has the layout of the other planes. The reader now
allows 0x81 on a plane only, in Python and Rust. L2 then ran on all fetched Dev
parts before and after.

## Result

[A/B](data/ab-6a730b6-02401da-all-dev.csv): 1318 same, 1 gained, 0 lost. The part
meshes as a closed, manifold, oriented shell of
296 [derived: vertex_count of catpart-export] vertices and
608 [derived: triangle_count of catpart-export] triangles, and Python and native Rust write the same
PLY bytes.

A second check used the sibling `43405f84effa`
(`CAAMaiToolEditionCustomization.CATPart`), which another route already meshes
and which this change leaves byte for byte the same. The two meshes have the
same bounding box, and each vertex of either is within 0.5 mm
[derived: point-to-triangle distance between the two PLY files] of the other
surface.

This overturns the `documented-negative` that
[the #810 triage](2026-12-31-n220-remaining-7-triage.md) gave the part.

### `740a5d6654eb` stays open

`fou.CATPart` frames. Its largest body has
36 [derived: e5_planar._linked_bodies on the framed records] faces, of which
10 [derived: 2 + 4 + 4, e5_planar._decode_face on each] (planes, cones and tori) do not decode: their edges are refused
by the edge laws of `e5_planar`. No part of this change touches them.

## What this does NOT show

- The meaning of flag 0x81. It was seen on one record (and on the same chain in
  the sibling).
- That the sibling mesh is exact: it is a second reading, not a reference.
- WASM: `port/pkg` and `site/viewer/pkg` are not rebuilt.
- Parts of Dev that could not be fetched. No held-out part was opened.
