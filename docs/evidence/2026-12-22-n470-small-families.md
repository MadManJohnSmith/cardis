---
sources:
  - docs/evidence/data/n470-small-families-counts.csv
  - docs/evidence/data/n470-small-families.csv
---

# N-470: where the small refusal families stand (2026-12-22)

Issue #874 (small refusal families), the parent of #875 to #880. Each
sub-issue took one refusal cause of the exact STEP writer. All six are closed.
This note counts their parts again in the official run on all of Dev (dyn-890),
so that the parent can close too.

**Result: four of the six causes refuse no Dev part any more, and
`loop-role-undecided` refuses one.** The last one, `unsupported-surface`,
refuses 13 parts, all of them harness tubes and lofts.

No code changes here. Dev only. No held-out file was opened (ADR-0005).

## Result

<!-- n470:families:begin (written by the builder from the CSVs; do not edit) -->
| Issue | Family | Parts | `exact_ok` now | Still refused for this cause |
|---|---|---:|---:|---:|
| #875 | `cone-apex-degenerate` | 6 | 6 | 0 |
| #876 | `shell-non-manifold` | 7 | 5 | 0 |
| #877 | `sphere-pole-degenerate` | 2 | 2 | 0 |
| #878 | `face-degenerate-triangle` | 1 | 0 | 0 |
| #879 | `loop-role-undecided` | 11 | 5 | 1 |
| #880 | `unsupported-surface` | 26 | 1 | 13 |
|  | all | 53 | 19 | 14 |
<!-- n470:families:end -->

"Now" is the official run of dyn-890, on `main` at `4b950a4f`. In that run, no
other Dev part has one of these six causes. The title of the issue has a lower
count, because the sub-issues took their lists from the later run N-401.

The parts that are not exact end for these causes now:

<!-- n470:left:begin (written by the builder from the CSVs; do not edit) -->
| Cause now | Parts |
|---|---:|
| `unsupported-surface` | 13 |
| `edge-spline-exceeded` | 9 |
| `timeout` | 6 |
| `unfitted-faces` | 3 |
| `corner-refit-shift-exceeded` | 2 |
| `loop-role-undecided` | 1 |
<!-- n470:left:end -->

## What each fix did

| Issue | Cause of the refusal | Fix | Note |
|---|---|---|---|
| #875 | a guard refused a cone with its tip inside the face | guard removed, OCCT reads the face | `2026-12-14-n471-cone-apex.md` |
| #876 | two faces cut the same closed ring at other vertices | both cut it at the same ones | `2026-12-14-n472-closed-chain-split.md` |
| #877 | a whole ball has no boundary for its face | the ball gets a seam | `2026-12-14-n473-closed-sphere.md` |
| #878 | a cylinder fit with no inside and no outside | that fit is not a candidate | `2026-12-14-n474-cylinder-sense.md` |
| #879 | the outer loop of a B-spline face read as a hole | loops use the area vector of the face | `2026-12-14-n475-bspline-loops.md` |
| #880 | the nearest point search missed on long patches | a second search in every knot span | `2026-12-14-n476-bspline-containment.md` |

## What is left, and where it goes

- `unsupported-surface`: 12 `SpatialLoft` parts and one `Multi-branchable1`,
  where the nearest point search still misses on a long patch. The note of #880
  tried a denser search on one of them (`80e3a7c17de2`). It gets past this
  refusal and stops at `corner-refit-shift-exceeded`, which is #866.
- `edge-spline-exceeded` is #857, `unfitted-faces` is #846, the timeouts are
  #871, and `corner-refit-shift-exceeded` is #866.
- `loop-role-undecided`: one part, `FlangeForVirtualUsage`. The note of #879 gives its
  cause, a sphere face.

**Reopen when** a new official run refuses a part for one of the first five
causes that is not in the CSV of this note.

## Method

`scripts/triage/build_n470_small_families.py` joins the part list of each
sub-issue (`ab-n471-parts.csv` to `ab-n476-parts.csv`) with
`dyn890-dev-parts.csv`. `--check` compares its output with the committed CSV
and with the two tables above. No part was run again.

## Sources

- `docs/evidence/data/n470-small-families.csv` (one row per part)
- `docs/evidence/data/n470-small-families-counts.csv` (the counts of the tables)
- `docs/evidence/data/dyn890-dev-parts.csv` and
  `docs/evidence/2026-12-22-dyn-890-dev-rerun.md` (the official run)
