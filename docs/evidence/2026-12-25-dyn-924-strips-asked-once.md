---
sources:
  - docs/evidence/data/dyn-924-strips-asked-once.csv
---
# dyn-924: a strip asks each patch once (2026-12-25)

Issue #1294. It goes on top of dyn-918 (#1254), dyn-929 (#1264) and dyn-933 (#1281).

## Question

What does the writer do twice in the parts that take the longest? And do a faster
nearest point and another cut of closed edges make more parts exact?

## Method and reproduce

**Work done twice.** `_claim_strips` gives a fitted strip to the stored patch
beside it. Two things there had the same answer many times: the edges of a large
face, once for each strip beside it, and a strip that a patch had refused already.
A patch and its sag do not change once they are known, so now each is done once.
The STEP params of a stored patch also keep the same fields each time, so what
comes after knows the patch again.

The run takes the Dev parts that the change can reach and that a cloud machine
with 4 cores has: the exact parts of dyn-938 with a B-spline, and the refused ones
that stop at `shell-wire-unclosed` or `unsupported-surface`. Each part is written
twice, without the change and with it, and the two files are compared.

```sh
B=scripts/triage/build_dyn924_strips_asked_once.py
python $B --emit BEFORE.csv --corpus-root DIR --source-root WITHOUT
python $B --emit AFTER.csv --corpus-root DIR
python $B --build BEFORE.csv AFTER.csv
python $B --check
```

## Result

<!-- dyn-924:result-table:begin (written by the builder from the CSV; do not edit) -->
| end in dyn-938 | parts | STEP file without the change | STEP file with it | same file, byte by byte | seconds without | seconds with |
|---|---:|---:|---:|---:|---:|---:|
| `exact_ok` | 106 | 106 | 106 | 106 | 2,952 [derived: sum of before_s] | 2,958 [derived: sum of after_s] |
| `shell-wire-unclosed` | 1 | 1 | 1 | 1 | 15 [derived: sum of before_s] | 14 [derived: sum of after_s] |
| `unsupported-surface` | 17 | 17 | 17 | 17 | 651 [derived: sum of before_s] | 387 [derived: sum of after_s] |
<!-- dyn-924:result-table:end -->

The STEP files are the same, byte by byte. The gain is processor time, not parts,
and it is in the parts with a large stored face and many strips beside it. The
exact parts of dyn-938 take the same time as before.

## Tried, and left out

**A search with exact derivatives.** `surface_nearest` takes its derivatives as
differences. A search with exact first and second derivatives, where each step
goes downhill, was faster and never ended farther away in made patches. But
`89fad3db7102`, an exact part of dyn-938, ends in `unfitted-faces` with it. In
`7bfee99f85f2` and `f5f7741ebcaa` the STEP file changes, and these are the two that
the longer search of #1254 lost when edges used it. The points of an edge are
chosen with the shorter search, so an edge has to keep it.

**A closed edge cut at its corner.** Two closed edges of one face can share a
corner. They are cut at the vertex with the smallest number and not there, so the
loop of the face does not close. That stopped `ac4684a268ac` in dyn-938. Since
#1281 that part is written from the solid that its file stores, and that file is
exact in OCCT. With the other cut the writer fits the faces first, and gives
another file that nobody has checked. So the cut stays as it is.

## What this does NOT show

- The Dev parts that are not on this machine.
- The times of the official machine.

## Reopen criterion (ADR-0008)

A STEP file that changes with this, or an exact part that needs one of the two
things that were left out.

## Sources

- `docs/evidence/data/dyn-924-strips-asked-once.csv` (generated)
- `scripts/triage/build_dyn924_strips_asked_once.py`
- `_claim_strips` and `_bspline_params` in `src/catpart/brep/surface_fit.py`
- Issues #1294, #1254 and #1281
