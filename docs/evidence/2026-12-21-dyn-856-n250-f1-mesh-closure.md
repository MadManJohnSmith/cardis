---
sources:
  - docs/evidence/data/n250-f1-face-diagnosis.csv
  - docs/evidence/data/n250-f1-blockers.csv
  - docs/evidence/data/n250-f1-kind2-seams.csv
  - docs/evidence/data/n250-f1-kind2-seam-pairs.csv
  - docs/evidence/data/n250-f1-kind3-corners.csv
  - docs/evidence/data/n250-f1-l2-status.csv
---
# dyn-856: N-250 0xf1 family: per-face blockers and kind-2 torus seams (2026-12-21)

Issue #820 (N-250); children #821, #822, #823, #824; map #798.

## Question

For the two 0xf1-family Dev parts, face by face: which surface, which
p-curves, which seam, and does the current parser decode it? For the kind-2
fillet faces, does the torus patch bounded by its edges close against its
neighbours, and with what residual? For kind 3, what must the 0xcb parser
deliver?

## Method and reproduce

Base `origin/main` at `b197f2cc`; Dev split only (both parts are
`split = dev` in `manifests/corpus-manifest.csv`), local corpus root
`~/dev/catpart-corpus`. The winner body is the largest linked body, exactly
as in `scripts/triage/build_dyn129_census.py`. No tolerance is moved: the
residual limit is the ADR-0007 corner law
`max(1e-8, 32 eps |p|, 1 float32 ULP(|p|))` from
`src/catpart/brep/exact_solid.py`.

```
PYTHONPATH=src python3 scripts/triage/n250_f1_face_diagnosis.py \
    --corpus-root ~/dev/catpart-corpus
PYTHONPATH=src python3 scripts/triage/n250_f1_kind2_seams.py \
    --corpus-root ~/dev/catpart-corpus
PYTHONPATH=src python3 scripts/triage/n250_f1_kind2_seams.py \
    --corpus-root ~/dev/catpart-corpus --kind 3
```

`n250_f1_face_diagnosis.py` writes the face CSV, the exploded blocker CSV
and the L2 CSV (one `catpart-export` per part to a temporary PLY).
`n250_f1_kind2_seams.py` writes the kind-2 seam CSV; `--kind 3` writes the
kind-3 corner CSV. Every script has a `--check` that validates the
committed CSV's header and width without the corpus.

## Result

### Both parts still export nothing

`n250-f1-l2-status.csv`: both parts export 0 vertices and 0 triangles with
warning class `no-surface-display`. That is the L2 `empty-mesh` failure of
the dyn-129 census, unchanged.

### Faces and blockers

The winner bodies carry 45 faces (03212512bd13) and 17 (b90b748115f4);
17 and 9 decode today, 28 and 8 do not (`n250-f1-face-diagnosis.csv`).
The exploded blockers (`n250-f1-blockers.csv`, 90 rows):

| blocker | 03212512bd13 | b90b748115f4 |
|---|---:|---:|
| `edge-evaluation` | 17 | 0 |
| `edge-tail-29` | 2 | 8 |
| `edge-tail-2a` | 11 | 4 |
| `loop-tail-100-on-fillet` | 2 | 0 |
| `loop-tail-106-on-fillet` | 9 | 4 |
| `parameter-map` | 14 | 4 |
| `surface-0xf1-kind-1` | 6 | 0 |
| `surface-0xf1-kind-2` | 3 | 4 |
| `surface-0xf1-kind-3` | 2 | 0 |

Neither part is one missing piece away: in b90b748115f4 the `0x29` tail
alone blocks 8 faces, the 4 fillets and 4 plane/cylinder faces; in
03212512bd13, 28 faces are blocked with blockers beyond 0xf1 (edge tails,
loop tail, parameter map, edge evaluation). The 0x97 p-curves were
censused in #824, not evaluated; the only measured 0x97 law is the
arc-keyed cylinder rim, and no parameter record of these parts keys the
0x97 form.

### Kind-2 torus seams

`n250-f1-kind2-seams.csv` has 48 corner rows over the 7 kind-2 fillet
faces (4 in b90b748115f4, 3 in 03212512bd13): 46 exact under ADR-0007 and
2 not evaluable (a corner whose neighbouring forms are not keyed). Every
evaluable corner is exact: worst torus-vs-vertex-truth residual
1.25852e-07 mm, worst torus-vs-torus residual 1.24211e-07 mm, limit
3.8147e-06 mm. The whole seam agrees too: `n250-f1-kind2-seam-pairs.csv`
samples the 4 shared edges between kind-2 faces at 9 points each and every
sample is exact (worst distance 1.24211e-07 mm).

The patch geometry is fully determined by the 0x96 lines alone: each
kind-2 face's boundary is a rectangle in the underlying torus `(u, v)`,
two `u = const` lines and two `v = const` lines (for example
`0x888a`: `u` in `[33.532103, 148.200235]`, `v` in
`[4.712389, 6.283185]`). So the kind-2 law (0xf1 kind 2 is the ref0 0xcc
torus, `theta = u/R`, `phi = v/r`) fits the seams. It is not wired: the
decoder has no 0xf1 surface dispatch, no torus branch in
`_pcurve96_points`, no torus patch triangulation, and refuses the long
`82+6e` loop tail on a fillet surface.

### Kind-3 corners and what #822 must deliver

`n250-f1-kind3-corners.csv` has 12 corner rows over the 2 kind-3 faces:
8 corners with an independent vertex truth, and 4 pole corners where the
two `u = const` 0x96 lines are parallel (`v` native range `[0, π]`), so the
corner is the pole `v = π`, not a line intersection. Every truth corner is
2.0 mm from the first three f64 of the 0xcb payload (the head point), and
the pole truth is the head point displaced 2.0 mm along +z (head z 50.0,
pole z 52.0).

The 0xcb map must send, for face `0xacd1`:
`P(9.234279, 0) = (-14.425, -12.118771, 50)` and
`P(11.709672, 0) = (-13.078947, -14.008838, 50)`;
for face `0xace9`: `P(0.856698, 0) = (13.078947, -14.008838, 50)` and
`P(3.332092, 0) = (14.425, -12.118771, 50)`;
and in both faces `P(u0, π) = P(u1, π) = head + (0, 0, 2)`.
That is a radius-2 patch centred on the head point, `v` a polar angle and
`u` an arc length on the patch: exactly what a corner-fillet patch should
be. #822 owns the field layout; this note only fixes the map it must
reproduce.

## What this does NOT show

- No mesh was built and no face was emitted: the blockers above are
  decoder gaps, and the 0x29/0x2a edge-use tail law is still unmeasured.
- The kind-2 residuals are at boundary corners only; the patch interior is
  not tessellated or checked.
- The kind-3 map is constrained at 12 corners, not derived: the 0xcb field
  layout is #822's deliverable.
- No L2/L3 metric moves: `src/` is untouched by this note.

## Reopen criterion (ADR-0008)

Reopen when the `0x29`/`0x2a` edge-use tail law and the 0xf1 kind-2 surface
dispatch (torus p-curve evaluation + patch triangulation) land, or when
#822 delivers the 0xcb map. Re-run the two scripts; the part reopens only
if the export is a closed manifold whose seams stay inside the ADR-0007
limit, and a kind-3 residual above it refutes the corner-patch law.

## Sources

- `docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md` and
  `docs/evidence/data/dyn-129-census.csv` (the two 0xf1 rows).
- `docs/evidence/2026-12-13-n251-torus-0xcc.md` (torus layout and map).
- `docs/evidence/2026-12-13-n254-edge-pcurve-census.md` (0x96 law, 0x97
  census only).
- `docs/evidence/2026-12-13-dyn-276-0xf1-kind2-research.md` (kind-2/3
  negative).
- `docs/evidence/2026-12-15-dyn-827-f1-kind4-seams.md` (kind 4).
- `src/catpart/geometry/e5_planar.py`, `port/src/geometry/torus.rs`,
  `tests/test_e5_torus.py`.
