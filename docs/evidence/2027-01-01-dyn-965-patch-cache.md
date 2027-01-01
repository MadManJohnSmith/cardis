---
sources:
  - docs/evidence/data/dyn-965-patch-cache.csv
  - docs/evidence/data/dyn-965-slow.csv
  - docs/evidence/data/dyn-965-trials.csv
---
# dyn-965: keep the projections of spline patches that leave the cache (2027-01-01)

Issue #872.

## Question

After #1791 and #1787, can a second round bring more of the slow Dev parts under
the 300 s emitter cap with the same output?

## Method and reproduce

A part with more than 128 spline patches builds each patch again when it comes
back to it, and projects the same points again. The change keeps the projections
and scan samples of a patch that leaves the cache, up to a fixed number of
entries. Base is `main` `a2fde907`, head is `2807e752`. The parts are the slow
parts of dyn-964, less `13bb5c0c4961` and `19be2c11ec1b`. Each ran once on each
side on one core of a 4-core cloud machine, with a 660 s stop and no validator.
Identity compares the refusal, the face count and the SHA-256 of the STEP text,
the mesh and the metadata. `dyn-965-trials.csv` holds the earlier trials of the
cache size, against the head of #1791.

```sh
python scripts/triage/build_dyn965_patch_cache.py --check
```

## Result

<!-- dyn-965:result-table:begin (written by the builder from the CSV; do not edit) -->
| measure | base | head |
|---|---|---|
| slow parts run | 12 | 12 |
| slow parts under the emitter cap, CPU time | 6 | 6 |
| CPU s of the parts that ended on both sides | 3188.5 | 2899.1 |
| largest peak memory, MB | 3752 | 3752 |
| parts that ended on both sides | 10 | 10 |
| of them, same STEP, mesh and metadata |  | 10 |
<!-- dyn-965:result-table:end -->

No slow part crosses the cap, so this is a negative result for the cap. The
parts with framed screw threads end sooner, and `e48e2ee05ca5` ends on head and
not on base; those parts are refused (`unfitted-faces`), so no exact part is
gained. A cache of sixteen times as many whole patches was faster still but took several GB, and
was rejected. The A/B on `dyn126-ncs-100`
(`docs/evidence/data/ab-a2fde90-2807e75-dyn126-ncs-100.csv`) is all `same` at
L2 and exact.

## What this does NOT show

No full Dev run. Each side of a part was timed once, with other work on the
machine. A part with an empty time was stopped.

## Reopen criterion (ADR-0008)

A slow part that the cache brings under the cap, or a Dev part whose output
differs between the two sides.

## Sources

- `docs/evidence/data/dyn-965-patch-cache.csv` (generated)
- `scripts/triage/build_dyn965_patch_cache.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #872
