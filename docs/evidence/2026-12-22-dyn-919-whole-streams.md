---
sources:
  - docs/evidence/data/dyn-919-whole-streams.csv
---
# dyn-919: the exact STEP writer reads the rebuilt streams (2026-12-22)

Issue #1233, parent #846.

## Question

Some CATIA files store one stream in several pieces. `catpart.stream_pieces`
puts them together (dyn-884), and the mesh exporters use it. The exact STEP
writer did not: it looked for the stored surfaces in the raw file. Does the
rebuilt file give it more surfaces, and more exact parts?

## What changes

1. **All the readers of the writer get the rebuilt file.** A surface record that
   lies across two pieces is noise in the raw file.
2. **The matcher looks a second time from each knot span.** On a tube that turns
   by more than half, its scan can end on the wrong side, and the face loses
   the surface that it lies on. The seeds of N-476 do not have that fault.
3. **The distance of an edge point uses the same seeds.** Without it, the edge
   between a plane and such a tube does not converge.

No tolerance changes. A match still passes the shipped evaluator at every
vertex, and the seeds only replace an answer that is farther away.

## Result

Official runner with OCCT, before and after, on the parts whose streams move and
that a joined run of nine open PRs still refused with `unfitted-faces`.
**7 of the 169 parts become exact, and 0 are lost.**

58 parts give more surfaces and 0 give fewer.

The gained parts are `03b5adb6c020`, `0eaa4a6d73ec`, `0f0ff88b4bab`,
`4184a863298c`, `abc92ce8f30b`, `c73c54b1b6a7` and `eb8df968f4e0`. In the three
parts `03b5adb6c020`, `4184a863298c` and `c73c54b1b6a7` one more surface
is read. In the other four the surfaces were there, and the matcher missed them.

## Reproduce

```sh
python scripts/triage/build_dyn919_whole_streams.py --check
```

## What this does not show

- The two sides sit on #1227 (stored fillets) and #1212 (wide records), so a
  gain can need those too.
- 14 of the parts [derived: count(before = exact_ok)] were already exact on this base, because of #1227.
- 12 parts [derived: count(before != after) - 7] are refused for another reason than before. 7 [derived: count(after = timeout) - 5]
  now pass the limit of 300 s, and the other five end at the check of the solid
  (3 [derived: count(before = unfitted-faces, after = validation_failed)]), at an edge or at a surface.
- For `abc92ce8f30b` the volume tolerance is 0.757, so the volume part of Rule 3
  says little there. Its vertices are within 0.000053 mm.
- Dev parts only. No held-out file was opened.
