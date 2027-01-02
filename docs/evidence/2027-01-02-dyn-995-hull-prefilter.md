---
sources:
  - docs/evidence/data/dyn-995-hull-prefilter.csv
  - docs/evidence/data/dyn-995-head-runs.csv
  - docs/evidence/data/dyn-995-equivalence.csv
  - docs/evidence/data/ab-e0c443e-de49854-dyn126-ncs-100.csv
---
# dyn-995: project only the vertices that can decide a triangle (2027-01-02)

Issue #871.

## Question

Seven of the parts that dyn-971 found past the emitter cap spend their time in
the decoded-guided resplit, which projected every vertex of a group onto up to
sixteen decoded patches. Does skipping the projections that cannot change the
result bring them under 300 [derived: metric emitter cap] s with the same outcome?

## Method and reproduce

`_decoded_guided_partition` now walks the triangles once. A patch is skipped
for a triangle when a vertex is farther than the tolerance from the box of its
control points: a B-spline with positive weights lies inside that box, so the
projected distance would also be above the tolerance. The first vertex out of
tolerance ends the patch, and the first triangle no patch holds ends the call,
which already returned `None` in that case.

Each part was run with
`python scripts/triage/exact_step_emitter.py --part <file> --out-stp <out> --json`
pinned to one core. The earlier walls are the committed rows of dyn-971 and,
for `08ab03c16e7c`, `1f9685813701` and `50c37f72816f`, dyn-986.

```sh
python scripts/triage/build_dyn995_hull_prefilter.py --check
```

## Result

<!-- dyn-995:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | before_wall_s | after_wall_s | after_reason | under_300_s_after |
|---|---|---|---|---|
| 08ab03c16e7c | 8895.8 | 617.4 | unfitted-faces | no |
| 1f9685813701 | 7773.1 | 399.3 | unfitted-faces | no |
| 50c37f72816f | 7202.4 | 539.6 | unfitted-faces | no |
| 6dc601c83817 | 411.5 | 332.1 | unfitted-faces | no |
| 839fb40ca8ec | 1098.7 | 209.1 | unfitted-faces | yes |
| ca090500a25b | 616.3 | 194.8 | unfitted-faces | yes |
| e30385fe62d9 | 1005.1 | 212.1 | unfitted-faces | yes |
<!-- dyn-995:result-table:end -->

Three of the seven parts now end under 300 [derived: metric emitter cap] s. All seven are still refused as
`unfitted-faces`, so no part becomes exact: the change turns a timeout into a
refusal with a reason.

- The L2 and exact A/B on `dyn126-ncs-100` is `same` on all 100 parts, with no
  part lost.
- `ca090500a25b` was also run on the base commit in this session: its JSON
  result is byte for byte the same on both sides.
- The old and new function were run side by side on 96 parts that were not
  `exact_ok` in dyn-939: 67 calls, and none differed. None of those calls
  (`scripts/triage/dyn995_equivalence.py`) found a partition on either side, so this covers the refusing path only; the
  path that partitions is covered by
  `tests/test_adaptive_resplit_and_nearmiss.py`.

## What this does NOT show

- The walls are not a controlled benchmark: the earlier ones come from another
  day, with three parts at a time and a stack sampler, and this machine also had
  other jobs running.
- `stored_solid.py` and the stored-surface road are not touched.
- The walls under the cap are for the emitter only; these parts have no
  STEP, so nothing was validated.
- No full Dev exact run and no `scripts/check.sh`.

## Reopen criterion (ADR-0008)

A part whose exact verdict or STEP bytes differ between the two versions of the
function would show that the skipped projections did matter.

## Sources

- `docs/evidence/data/dyn-995-hull-prefilter.csv` (generated)
- `scripts/triage/build_dyn995_hull_prefilter.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #871
