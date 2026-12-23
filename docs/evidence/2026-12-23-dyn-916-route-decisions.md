---
sources:
  - docs/evidence/data/dyn-916-dev-routes.csv
  - docs/evidence/data/dyn-916-benchmark-routes.csv
  - docs/evidence/data/dyn-895-clean-store-dedup.csv
---

# dyn-916: the four routes that change no Dev export stay (2026-12-23)

Issue #80. It closes the last open decision, the stage-15 dedup, and puts the four
routes side by side.

## Question

Four routes of the composite reader change no exported Dev part. #80 asks, for
each one, to retire it or to keep it with a reason. Do the external benchmarks use them?

## Result

**All four stay. The submarine uses three of them, and the fourth has a reason of
its own.**

<!-- dyn-916:table:begin (written by the builder from the CSVs; do not edit) -->
| Corpus | Parts | unordered dedup, called / adopted | relist skip, called / adopted | multi-region decode, called / adopted | point-grid meshing, called / adopted |
|---|---:|---:|---:|---:|---:|
| Dev | 1,319 | 959 / 0 | 0 / 0 | 128 / 0 | 221 / 0 |
| Aston Martin Vulcan | 1 | 1 / 0 | 0 / 0 | 0 / 0 | - / 0 |
| Audi R8 | 1 | 1 / 0 | 0 / 0 | 0 / 0 | - / 0 |
| Dodge Challenger | 1 | 1 / 0 | 0 / 0 | 0 / 0 | - / 0 |
| McLaren Senna | 1 | 0 / 0 | 0 / 0 | 0 / 0 | 1 / 0 |
| Submarine TR-1700 | 757 | 748 / 101 | 357 / 122 | 263 / 263 | - / 0 |
| Ducati Superquadro | 1 | 1 / 0 | 0 / 0 | 0 / 0 | - / 0 |
<!-- dyn-916:table:end -->

| Route | Decision | Reason |
|---|---|---|
| unordered dedup | keep | 101 parts of the submarine export through it |
| relist skip | keep | 122 parts of the submarine; also dyn-808 |
| multi-region decode | keep | 263 parts of the submarine; also dyn-813 |
| point-grid meshing | keep | no part uses it, and two fixtures pin it; the decision and what would change it are in dyn-819 |

**What the dedup does in those 101 parts.** It acts only on a mesh that is not
manifold, and only if the mesh is manifold after it
(`composite._apply_unordered_dedup`). So at that point of the reader, each of the
101 had a mesh that the L2 gate refuses. Since #1196 the clean stores need the same function too:
in dyn-895 it solves 693 synthetic exports that were not manifold.

dyn-812 recommended to retire the dedup because of its time, and asked to look at
the benchmarks first. This is that look. Its cheaper alternative, to reuse a
manifold result that the reader already has, is still open and changes no output.

On Dev, one part reads the multi-region route now without adopting it:
`bad44bdf52f5`. When dyn-813 was written, no part got that far.

## Method and reproduce

`p4_route_firings.py` wraps the entry point of each route and counts it per part.
"Called" is the number of parts where the route ran, and "adopted" the number where
its result is in the export.

- **Dev:** `main` at `eaa7a1a2`. 62 of the 1,381 Dev parts are not on the machine
  that measured, because their public file has changed.
- **Benchmarks:** `main` at `ec05e84c`, on the machine that has the files, in
  [the comment of #80](https://github.com/MadManJohnSmith/cardis/issues/80#issuecomment-7973184816).
  They are `F_ext`, never Dev or held-out. A dash is a number that the run did not print.

```sh
python scripts/triage/build_dyn916_route_decisions.py --measure --corpus-root CORPUS
python scripts/triage/build_dyn916_route_decisions.py --check
```

## What this does NOT show

- What those parts of the submarine export without each route. The run counts
  adoptions. It did not export them again with a route switched off.
- The Cummins engine, the one benchmark that was only a zip.
- Anything about held-out files. None was opened (ADR-0005).

## Reopen criterion (ADR-0008)

A run of `p4_route_firings.py` over the benchmarks where a route is adopted in 0
parts, for the dedup, the relist skip or the multi-region decode. For the point
grid, the criterion of dyn-819.
