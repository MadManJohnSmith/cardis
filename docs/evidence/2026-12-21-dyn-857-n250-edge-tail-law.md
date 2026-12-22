---
sources:
  - docs/evidence/data/n250-edge-tail-census.csv
  - docs/evidence/data/n250-edge-tail-summary.csv
  - docs/evidence/data/n250-edge-tail-law.csv
  - docs/evidence/data/n250-f1-kind2-seams.csv
  - docs/evidence/data/n250-f1-face-diagnosis.csv
---
# dyn-857: N-250 edge-use tails 0x29/0x2a and the loop bounds on a fillet (2026-12-21)

Issue #820 (N-250), following dyn-856; children #821, #822, #824; map #798.

## Question

The two 0xf1-family parts are blocked on edge-use tail bytes the decoder
does not accept. Across the whole Dev split: what do `0x29` and `0x2a`
carry, which p-curve and surface classes appear, which faces own them and
do those faces decode today? What law do the parameter records follow,
tested against the independent vertex records and the neighbour face?
Does the final 4-f64 bounds block of the `82+6e` loop tail mean the same
on a fillet torus as on an extrusion? And for b90b748115f4, how many of
its 17 faces would decode with laws 1-3 plus the 0xf1 kind-2 dispatch?

## Method and reproduce

Base `origin/main`; Dev split only, local corpus root `~/dev/catpart-corpus`
(synced to the build VM as `$HOME/catpart-corpus`). The census is brute
force over every Dev manifest row and ran on the VM sharded:

```
cloud-build run -- 'bash scripts/triage/n250_edge_tail_census_vm.sh'
cloud-build run --pull .runtime/tail/ -- 'true'
# merge: header + sorted shard rows into docs/evidence/data/n250-edge-tail-*.csv
python3 scripts/triage/n250_edge_tail_law.py
```

`scripts/triage/n250_edge_tail_census.py` writes one row per `0x29`/`0x2a`
edge-use (tail, payload offset, curve and p-curve forms with surface
classes, vertices, parameter-record refs/values/keys, distances against
the vertex truth, owning faces and whether `_decode_face` accepts them) and
a per-part tail summary for the denominator. `n250_edge_tail_law.py` turns
the census into the law-test counts. `n250_f1_kind2_seams.py` also records
each kind-2 loop's `82+6e` bounds and whether the measured corner lies
inside them. No tolerance is moved: the residual limit is the ADR-0007
corner law.

## Result

### The population

The Dev split has 295,793 edge-uses; the census rows are 2,279 `0x29` or
`0x2a` edge-uses in 52 parts (1,009 `0x29`, 1,270 `0x2a`). The dominant
tails stay `0x21` and `0x22` in the per-part summary.
Every owning face of a `0x29`/`0x2a` edge-use fails to decode today
(`face_decodes` is `no` in every census row). Surfaces seen on these edges
include fillet kinds 1, 2, 3 and 4, plane, cylinder, cone, 0xd4, 0xd6, 0xf2
and extrusion; p-curve classes are 0x96, 0x97, 0xa0 and 0x9b.

### Law 1: the parameter records

| law | group | tests | exact | vertex conflict | clean miss |
|---|---|---:|---:|---:|---:|
| keyed form | 0x96 | 1,972 | 1,923 | 49 | 0 |
| keyed form | 0x97 | 66 | 66 | 0 | 0 |
| first form | 0x29 | 1,220 | 1,195 | 23 | 2 |
| first form | 0x2a | 1,113 | 1,067 | 41 | 5 |
| repeated refs | dup-ok | 356 | — | — | 0 |

- A value keyed to its own p-curve form is that form's endpoint parameter:
  no clean counterexample in Dev; the 49 `0x96` non-matches sit at vertices
  whose own parameter forms already disagree beyond the ADR-0007 limit
  (`vertex_conflict`, listed with sha12 and `record_offset` in the census).
- Parameter records may repeat one reference (356 records). Every repeated
  reference carries equal values: 0 conflicts.
- Extrapolating a curve-keyed value to the curve's first form is *not* a
  law: 7 clean counterexamples remain, in `88cd5a9a33b8` (5 rows,
  offsets 304787, 507349, 638781, 648680, 566497; up to 3.8359e-05 mm) and
  `f9dd9ba1cabe` (2 rows, offsets 726504, 728821; 0.212547 mm).
- The `0x97` arc on a plane evaluates as
  `P(s) = C + R (cos(s/R) U + sin(s/R) V)` with `C`, `R` from the record
  and `U`, `V` the plane basis: 66/66 exact.

### Law 2: the `82+6e` loop bounds on a fillet

The final 4 f64 are `(u_min, v_min, u_max, v_max)` on the underlying
surface, as on an extrusion. On the 7 kind-2 fillet faces every measured
corner lies inside the bounds; on the 4 b90b748115f4 faces the bounds equal
the corner rectangle exactly (for example `0x888a`:
`33.532103;4.712389;148.200235;6.283185`). On the 3 03212512bd13 faces the
bounds also supply the side a pole corner cannot intersect.

### Law 3: the missing parameter records in b90b748115f4

The 4 `parameter-map` rows are all parameter records that list one id
twice (`[X, X]`) with two equal values; `_parameter_layouts` refuses them
before reading the layout. The `0x97` case is separate: no record keys a
0x97 form by its own id in these faces; the value is under the curve, and
a lone 0x97 on a plane needs the arc law above.

### What that means for b90b748115f4

15 [derived: 9 + 2 + 4] of the 17 faces decode with laws 1-3 plus the
kind-2 dispatch: the 9 that decode today, the 2 cylinder faces whose
only remaining blocker is the repeated reference, and the 4 kind-2 fillet
faces whose patch is the `(u, v)` rectangle of law 2. The 2 remaining
plane faces (`0x88b2`, `0x891c`) need the `0x97`-on-plane law, which is not
one of laws 1-3 as scoped; counting it gives 17. No `src/` change was made:
landing the decoder route needs the torus patch tessellation shared with
the neighbour faces, the Rust twin, parity and the Dev A/B.

## What this does NOT show

- No mesh was emitted and no L2 metric moved.
- The 0x96 keyed-form law is measured on the 2,279 edge-uses carrying
  `0x29`/`0x2a`, not on every parameter record of every tail.
- The vertex truth excludes nothing from itself: a test whose vertex has a
  single form is self-consistent by construction, and is counted (the
  `truth_ids_*` columns let it be filtered).
- The 7 first-form counterexamples are reported, not explained.
- `0xa0` splines are censused only; no spline form was evaluated here.

## Reopen criterion (ADR-0008)

Reopen when the tail law is proposed for shipping: the route must decode
b90b748115f4 to a closed manifold, keep every seam inside the ADR-0007
limit, and lose no Dev L2 part in the A/B. A torus patch whose seams exceed
the limit, or an A/B loss, refutes it.

## Sources

- `docs/evidence/2026-12-21-dyn-856-n250-f1-mesh-closure.md` (per-face
  blockers and kind-2 corners).
- `docs/evidence/2026-12-13-n251-torus-0xcc.md` (torus map),
  `docs/evidence/2026-12-13-n254-edge-pcurve-census.md` (0x96/0x97 census).
- `src/catpart/geometry/e5_planar.py` (`_EDGE_USE_TAILS`,
  `_parameter_layouts`, `_arc97_cylinder_parameters`).
