---
sources:
  - docs/evidence/data/dyn-966-srf05-map-points.csv
---
# dyn-966: the 18 torus map points outside the law (2027-01-01)

Issue #829, #798. Follows [dyn-962](2027-01-01-dyn-962-srf05-torus-whole.md),
which left them undiagnosed. `src/`, `port/` and the L3 registry are untouched
and no limit moves.

## Question

Do the 18 points where a torus form's own parameters miss the located point
contradict the parameter map (`theta = u/R`, `phi = v/r`)?

## Findings

They do not contradict it, as far as these 18 points go.

- All 18 are on the circle where the tube touches a plane (`phi` is exactly
  three quarter turns, and the point is in that plane).
- The gap is within that plane: the located point is off the circle by about
  2e-6 mm, outward for the 6 points of `12b5e050903e` and inward for the 12
  of `bc21020dffe9`.
- A gap there is almost invisible to the surface test: it changes the distance
  to the torus only by `gap^2 / 2r` (about 1e-12 and 1e-10 mm). That is why the
  same points pass on the surface and fail on the map.
- The 6 points of `12b5e050903e` lie on the tangent line of the circle, about
  0.0076 mm past the point of touching, which gives the gap `0.0076^2 / 2R`.
- The limit at these points is the float32 step at their size (1.9e-6 mm and
  1.2e-7 mm), and the gap is just above it for the first part and about 14
  times above it for the second.

**Inference, not proven:** CATIA places these corner vertices where the
neighbouring faces meet, within its own tolerance (0.001 mm), and not exactly on
the torus circle. No byte says so. The points stay outside ADR-0007.

## Method and reproduce

The dyn-856 truth points, taken apart in the torus frame, for the records that
dyn-962 lists with a failing map point.

```sh
PYTHONPATH=src python3 scripts/triage/build_dyn966_srf05_map_points.py \
    --run --corpus-root <root>
PYTHONPATH=src python3 scripts/triage/build_dyn966_srf05_map_points.py --check
```

## Result

| claim | value |
|---|---|
| points | 18 |
| parts | 2 |
| truth_sibling | 4 |
| truth_vertex | 14 |
| on_quarter_turn | 18 |
| residual_is_in_tube_tangent_plane | 18 |
| surface_distance_is_second_order | 18 |
| outward | 6 |
| inward | 12 |
| in_tangent_plane | 18 |
| on_tangent_line | 6 |
| excess_is_line_sag | 6 |
| surface_within_law | 18 |
| map_within_1um | 18 |

## What this does NOT show

- Only the parts present here were measured by dyn-962 (1,319 of 1,381 Dev).
- Why the stored vertex is off the circle is not known.
- The parameter map of the left-handed record is still untested.
- It does not move SRF-05 or any published number.

## Reopen criterion (ADR-0008)

Run again when the corpus, `_torus_basis`, `_torus_point` or the vertex truth of
dyn-856 changes. A failing map point that is off the tube's tangent plane, or
above 0.001 mm, reopens the question.

## Sources

- `docs/evidence/data/dyn-966-srf05-map-points.csv` (one row per point)
- `scripts/triage/build_dyn966_srf05_map_points.py`
