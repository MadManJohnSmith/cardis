---
sources:
  - docs/evidence/data/dyn-991-road-identity.csv
  - docs/evidence/data/dyn-991-runner.csv
---
# dyn-991: the face boxes of the stored solids are found by slabs (2027-01-02)

Issue #871.

## Question

dyn-986 left one lever: `stored_solid._box_of` walks every face box for every
face of the mesh, and `13bb5c0c4961` has 32730 of both. Is that cost real, can
it go with the same output, and does any part pass the metric because of it?

## Change

`_FaceBoxes` cuts each axis into slabs and keeps one bit per box in each slab.
The boxes that share a slab with every sampled vertex come back in their old
order, so the first box still wins a tie and the patches still come last. Two
sets of slabs:

- `whole`, from the box itself. A box that is left out is one where
  `distance` is infinite. For the vertices of `_shown_bodies` and the gaps.
- `near`, from the part of the box where `distance` can be at most
  `CORNER_TOL_MM`, which is where `_box_of` starts its search. A plane and a
  torus are thin along their axis, and that is what removes the work: with
  `whole` alone, more than a thousand boxes of thin rings held each vertex of
  `13bb5c0c4961`.

There is no Rust twin: the exact writers are Python only.

## Method and reproduce

`scripts/triage/dyn991_identity.py --base 415cc39c --corpus-root DIR --out CSV`
gives both writers the same mesh and records of each Dev part, from the E5
store and from the framed records, and compares the refusal, the STEP text, the
tolerance, the shown bodies, the box of every call of `_box_of` and every gap
of `_loose_gap`. The rows come from an earlier copy of this script with the
same comparison, except those of `13bb5c0c4961` and `17930babf0fd`.

`dyn-991-runner.csv` is the official runner at its default caps (300 s, 60 s)
on `415cc39c` (base) and `c321d42e` (head), for the parts where the writer got
much faster. OCCT is `cadquery-ocp` 8.0.1.2.0, because the pinned 8.0.1.1.0 was
withdrawn from PyPI. All times are wall-clock on a 4-core cloud machine with up
to four runs at once.

## Result

The writer runs on 1,319 Dev parts, and both versions agree on every one (1,151
of them end in a STEP text). Of the other Dev parts, 39 have no such records,
22 have no mesh, and `17930babf0fd` has no row (see the limits). Together those
parts take 10043.4 s before and 3334.1 s after, and nearly all of the saving is in
seven parts:

| sha12 | `_box_of` calls | writer before | writer after | `_box_of` before | `_box_of` after |
|---|---|---|---|---|---|
| `13bb5c0c4961` | 32,730 | 2023.11 s | 531.14 s | 1461.21 s | 49.54 s |
| `c83d970d5066` | 25,678 | 945.95 s | 47.89 s | 891.66 s | 3.84 s |
| `86205bfb91f1` | 25,181 | 907.95 s | 41.28 s | 855.99 s | 4.09 s |
| `802a6207a709` | 25,204 | 901.9 s | 38.67 s | 848.46 s | 3.73 s |
| `ac9483aa1f30` | 25,203 | 876.43 s | 22.79 s | 844.31 s | 4.05 s |
| `341bd488e61d` | 22,173 | 687.72 s | 40.23 s | 643.93 s | 3.81 s |
| `28a7585a1d91` | 22,116 | 676.79 s | 20.48 s | 646.72 s | 2.84 s |

One part changes its verdict under the official caps. `341bd488e61d` fails
Rule 3 on the mesh road (0.00135 mm against 0.001), and the runner then tries
the stored solids with a new cap of the same length. Before, that try ran out of time.
Now it ends, and the part is `exact_ok` in 3 of 3 runs: 4 solids, 22,173 faces,
all decoded, 0.00026 mm at most.

The other parts in `dyn-991-runner.csv` keep their verdict.

## What this does NOT show

- Nothing about the official Dev figure. The gain is one part on one machine,
  and the runner was not run on all of Dev.
- `17930babf0fd` (67,264 faces) was compared on one in 20 of its mesh faces only:
  the same box in all 3,364, in 1 s against 303 s. Its whole writer was not.
- The gain passes Rules 1 to 3. No other check of the solid was made, such as
  faces that cross each other.
- `13bb5c0c4961` is still over the 300 s of the emitter: 2268 s before and 873 s
  after for the whole emitter in one run each, with the same STEP text. What is left is mostly
  `_patch_gap`, the search of the nearest place on a patch (403 s of the 529 s
  of this writer in one run).
- The writer runs in the emitter only after the mesh road is refused, or after
  a failed validation. Most parts in the table are `exact_ok` before that, so
  their time in the official run does not change.

## Reopen criterion (ADR-0008)

For `13bb5c0c4961`: a faster `_patch_gap` with the same numbers.

## Sources

- `docs/evidence/data/dyn-991-road-identity.csv`
- `docs/evidence/data/dyn-991-runner.csv`
- `scripts/triage/dyn991_identity.py`
- `docs/evidence/2027-01-02-dyn-986-four-parts.md`
