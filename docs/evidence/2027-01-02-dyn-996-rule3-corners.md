---
sources:
  - docs/evidence/data/dyn-996-rule3-runs.csv
  - docs/evidence/data/dyn-996-reach.csv
  - docs/evidence/data/dyn-996-rule3-classes.csv
---
# dyn-996: the Rule 3 failures of dyn-980, and one fix for corners (2027-01-02)

Issue #871. Dev only. No tolerance, rule or validator change. Not an official
figure.

## Question

Which of the parts that dyn-980 counts as `rule3` can the writer make
`exact_ok`, and why do the others fail?

## Fix

Six parts failed on one vertex each. The ends of the edges of that store vertex
part by micrometres, and the writer put the corner on the majority or the
middle, 0.0012 to 0.0014 mm from the corner of the stored facets. One stored
end is on that corner. The writer now takes it, when the corner it chose is on
no facet vertex and exactly one stored end is, further than Rule 3 away.

This reads the facet vertices to choose among stored ends. No coordinate comes
from the mesh. The writer already reads the mesh to pick bodies and the sense of
closed curves, but Rule 3 measures against the same mesh, so a reviewer should
weigh this.

A move is taken back when it puts two edges in one place: two edges with the
same two corners, one straight and one curved, where the move brings the chord
to within 1e-4 mm of the curve. The first version lacked this, and a review
found six parts that then crossed themselves (PR #1875).

## Method

Base: the runner of `exact_step_corpus_run.py` (300 s and 60 s caps) on the
parts of dyn-980 that are `rule3`, at `415cc39c`. Head: the same with the fix.
For each failing part the bad vertices were split by mesh component: a
component with an edge used by one triangle is open. The six gains were run
again on the head merged with `13967d8`.

Reach: for the exact parts of dyn-980 with a local file, the writer was watched
for a moved corner. Where it moved one, the part ran through the runner.

## Result

<!-- dyn-996:result-table:begin (written by the builder from the CSV; do not edit) -->
Reach: 1098 exact parts checked, 22 with a moved corner, 22 of those still `exact_ok`.

| class | parts |
|---|---|
| already-exact | 1 |
| closed-unlocated | 1 |
| fixed | 6 |
| float32-far | 7 |
| loose-sheet | 8 |
| not-measured | 1 |
| open-component-unlocated | 4 |
| volume-only | 1 |

| sha12 | class | head_status | base_max_dist_mm | base_rel_volume_err | volume_tol_rel |
|---|---|---|---|---|---|
| 002e03ea0325 | loose-sheet | validation_failed | 208.08087163947863 | 0.00040105754895152835 | 0.0012009087169901202 |
| 006395786be0 | fixed | exact_ok | 0.001168911533390586 | 0.0006612753547352557 | 0.003895197456721163 |
| 059d871a5f0b | float32-far | validation_failed | 0.0032359753587860485 | 0.003950338224770405 | 0.004474078113938491 |
| 1adb93005d94 | loose-sheet | validation_failed | 98.811767578125 | 0.0004747421362832378 | 0.011551865587757499 |
| 256e0fd42800 | float32-far | validation_failed | 0.0028761726845886095 | 9.130321533297713e-05 | 0.01584699679085455 |
| 2781081834d8 | loose-sheet | validation_failed | 98.811767578125 | 0.0004747421362832378 | 0.011551865587757499 |
| 341bd488e61d | not-measured | emitter_refused |  |  |  |
| 3ede5b2dcb71 | loose-sheet | validation_failed | 9175.786192903657 | 7.688752603476591e-05 | 0.0002294487664921313 |
| 3fe33236959e | fixed | exact_ok | 0.001168911533390586 | 0.0021231071066094413 | 0.011125560581287544 |
| 45ee97344137 | open-component-unlocated | validation_failed | 0.10099995136260953 | 11.135379669305792 | 1e-06 |
| 545707b9871a | loose-sheet | validation_failed | 46.91774037567847 | 0.8308007893602136 | 0.0008623241789514161 |
| 5a1aadd6757d | fixed | exact_ok | 0.0014024435318523054 | 0.0027665431327988446 | 0.016441325191081543 |
| 5bd16caf5198 | float32-far | validation_failed | 0.003214453730107049 | 0.033623096096376516 | 0.004615246120711252 |
| 62aa3a4f2d11 | loose-sheet | validation_failed | 66.90078871167698 | 0.007348405544447048 | 0.022033709236847145 |
| 6833358e2f84 | fixed | exact_ok | 0.001402096682153057 | 0.00010557970515476405 | 0.0012486791680110909 |
| 75756ce67e47 | open-component-unlocated | validation_failed | 0.9754963104080071 | 0.0036535169911410996 | 0.025625429053876977 |
| 802a113eb42b | fixed | exact_ok | 0.0014024435318523054 | 0.0007565866937540143 | 0.005593293497938514 |
| 8811e2f210dd | float32-far | validation_failed | 0.0033402979973607794 | 0.003196213412642386 | 0.009189778418397281 |
| 8c4f570454f5 | closed-unlocated | validation_failed | 0.0043056016547720465 | 0.1447832115819199 | 0.25 |
| 8c61ae2c42ac | open-component-unlocated | validation_failed | 5.00000051934905 | 5.27354270882134e-05 | 0.00015833391960866987 |
| 90487e0d06f8 | fixed | exact_ok | 0.001402096682153057 | 0.0002315278536588384 | 0.0018443515212309561 |
| 94f3a5d856bd | float32-far | validation_failed | 0.003214453730107049 | 0.033623096096376516 | 0.004615246120711252 |
| a199326ccae2 | float32-far | validation_failed | 0.0032359753587860485 | 0.003950338224770405 | 0.004474078113938491 |
| c101493e2327 | open-component-unlocated | validation_failed | 43.016710600765585 | 0.0006946467588138188 | 0.0021185361730628716 |
| c377cd208546 | loose-sheet | validation_failed | 5.2195350532558065 | 0.024728700102517823 | 0.12392172092873562 |
| c502ce3c1384 | already-exact | exact_ok | 0.00017455561150112747 | 0.0002541250153056937 | 0.009235269652636458 |
| ceee84085a19 | loose-sheet | validation_failed | 55.74181716951672 | 0.011515159927468642 | 0.034516231529605236 |
| dd213a2eb240 | float32-far | validation_failed | 0.003290027397493305 |  | 0.25 |
| ef61cfc2c32c | volume-only | error | 7.584599663529602e-05 | 0.03579428297663801 | 0.013675851973605163 |
<!-- dyn-996:result-table:end -->

## Self-intersection

OCCT `BRepAlgoAPI_Check(shape, True, True)` on the STEP of the 22 exact parts
with a moved corner and of the six gains, at `origin/main` `1b1aef45` and at
head. Each part has the same verdict on both: 16 clean, 8 that already fail on
`main`, and 4 that did not finish in 400 s. The 8 are `0ece01cfa77e`,
`52001b6d9409`, `902e503432d7`, `ae857334925e`, `b2456416ab4c`,
`b9ae7809dfac`, `c594912a9853` and `d594d37ad093`. The 4 are `3e322eab99c6`,
`6193dcab9646`, `d39149ebbfcc` and `ea0022868986`; in them no two edges with
the same corners are within 1e-4 mm of each other, on `main` or at head. That
is a narrower check than the OCCT one.

## The classes that stay

- **loose-sheet.** Every bad vertex is on a mesh component with at least as many
  boundary edges as triangles. Written as a face it has free edges, which Rule 2
  refuses, and owner decision D2 keeps those vertices in Rule 3. With the rules
  as they are, these cannot pass unless the sheet lies on the solid.
- **float32-far.** More than 65 m from the origin two float32 values are
  0.0078 mm apart, so rounding alone can put a vertex 0.0039 mm off, and the
  distances measured are below that. dyn-950 showed this for three of them; for
  the others it fits the numbers and was not traced vertex by vertex.
  `5bd16caf5198` and `94f3a5d856bd` also fail the volume test.
- **open-component-unlocated.** Bad vertices on an open component that is not a
  plain sheet. The STEP does not have those faces; why is not known.
- **closed-unlocated.** `8c4f570454f5`: one vertex is 0.0043 mm from a stored
  B-spline surface.
- **volume-only.** `ef61cfc2c32c` passes the distance and fails the volume.
- **not-measured.** `341bd488e61d`: no file here.

## Limits

- 53 exact parts of dyn-980 have no file here and were not checked.
- For the heavier exact parts only the corner placement ran, not the whole
  emitter.
- `ef61cfc2c32c` passed 300 s in the head run on a loaded machine. It has no E5
  store, so the change does not reach its writer.
