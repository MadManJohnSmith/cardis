# Exact STEP: the Rule 2 and fit-budget parts left after r23-a (r23-b, 2026-12-31)

Dev only. Base: `wave/r23-a` `e618d1a1`. Per part:
[`exact-step-rule2-r23b-2026-12-31.csv`](exact-step-rule2-r23b-2026-12-31.csv).
**No part became exact.**

## Fixed, without a gain

The nut (`d39149ebbfcc`): a sliver face has two straight sides that leave one
corner together and end 1.05 µm apart. `stored_solid._thin` separated the
corners only when both ends differ, so the two sides were written as one line
twice. OCCT now reads a valid solid (Rule 2 passes). Rule 3 still fails:
a mesh vertex is 0.0094 mm away. The corpus runner's default 60 s validator
timeout was hit once on a loaded machine; with `--validator-timeout-s 500` the
validator took 28 s.

## Not fixed

- `d594d37ad093`, `4f3ac4728a38`: 1 µm high solids whose faces have edges at
  two heights 1 µm apart. OCCT reads the wires as crossing themselves. The
  offset is in the stored data. Both fail Rule 3 on volume too.
- `2aa2971373a4` (mesh writer): two B-spline edges of one face cross on a
  feature 10 µm high. Rule 3 volume fails too.
- `f41155d2d1eb`: the stored edges lie on their patch and do not cross in 3D;
  the written STEP has matching vertices. The invalid state is in the (u, v)
  curves that OCCT builds when it reads a folded B-spline patch (it then splits
  edges and moves a vertex). A fix needs written pcurves.
- `58ed8b2875b2`, `6c6a2e9f3d5f`: they fail Rule 3 by a wide margin
  (volume error 41 % and 44 %, 2.1 and 1.3 mm), so a Rule 2 fix alone gains
  nothing.

## The three fit-budget parts

The budget is a gate and is unchanged. Their only road is the framed solid.
Two (`ae85fae7b1e6`, `ab1c7b09f52a`) are refused there with `surface-0xff`:
their NURBS records with marker `01` have 143 bytes after the poles where
`framed_solid._spline_surface` accepts 141. Accepting 143 makes
`ae85fae7b1e6` emit (an 85 MB STEP), in about 10 minutes, more than the 300 s
part limit; the B-spline gap search of `_volume_tolerance` takes most of it.
So the change is **not** committed: it would turn a named refusal into a
timeout. With a faster volume tolerance it is a one-line change. The third,
`38af32267ff7`, is refused with `mesh-with-no-body`.

Among the 310 parts that are not exact in the all-Dev run of `912a8c7c`, the
143-byte form is also in `19a3c1ccac91`, `5d60f707f853`, `70d6aabc39b6`,
`41e4f9c9cd83` (all time out today) and `c7697f19d643` (`no-closed-shell`
with or without the change).

## Regression

`ab_run.py --level exact --sample dyn126-regression-200`, base `e618d1a1`,
head `003a3fcb`: 200 same, 0 lost, 0 gained
([`data/ab-e618d1a-003a3fc-dyn126-regression-200.csv`](data/ab-e618d1a-003a3fc-dyn126-regression-200.csv)).
