---
sources:
  - docs/evidence/data/dyn-955-export-peak-memory.csv
  - docs/evidence/data/dyn-955-export-peak-memory-parts.csv
---
# dyn-955: Export peak memory (2027-01-01)

Issue #798.

## Question

Which allocations dominate the peak memory of `catpart-export` on the largest Dev parts, and can
they be removed with byte-identical output?

## Method and reproduce

`scripts/triage/dyn955_export_memory_ab.py` exports each Dev part present locally once with the
base tree (`d52fdc4e`) and once with this change, and records both peak RSS values
(`ru_maxrss`, which includes the mapped input pages) and whether the exit code, stdout, stderr
and PLY bytes are identical. It writes `docs/evidence/data/dyn-955-export-peak-memory-parts.csv`.
`scripts/triage/build_dyn955_export_peak_memory.py` summarises that file into
`docs/evidence/data/dyn-955-export-peak-memory.csv` and the table below.

```sh
git worktree add --detach ../base d52fdc4e
DYN955_JOBS=2 python scripts/triage/dyn955_export_memory_ab.py ../base . docs/evidence/data/dyn-955-export-peak-memory-parts.csv
python scripts/triage/build_dyn955_export_peak_memory.py
```

The two allocations were found with `tracemalloc` and `/proc/self/status`:

- the stream rebuild (`stream_pieces.rebuild_streams`) held the output as a `bytearray` and then
  copied it to `bytes`, once more for a nested file;
- `mesh.mesh_stats` kept two `Counter`s keyed by tuples of vertex indices.

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-955:result-table:begin (written by the builder from the CSV; do not edit) -->
| population | parts | size_mb | base_peak_mb | head_peak_mb | identical |
|---|---|---|---|---|---|
| all Dev parts | 1319 | 2463 | 1132 | 885 | 1319 |
| 17930babf0fd | 1 | 376 | 1132 | 885 | 1 |
| bad44bdf52f5 | 1 | 238 | 756 | 720 | 1 |
| 13bb5c0c4961 | 1 | 190 | 666 | 636 | 1 |
| ccbb7862d8b2 | 1 | 24 | 566 | 494 | 1 |
| 50cd280f35dc | 1 | 175 | 546 | 413 | 1 |
| 38af32267ff7 | 1 | 7 | 504 | 442 | 1 |
| 086a4effaab7 | 1 | 19 | 402 | 353 | 1 |
| ef61cfc2c32c | 1 | 5 | 399 | 399 | 1 |
| 802a6207a709 | 1 | 112 | 368 | 285 | 1 |
| 86205bfb91f1 | 1 | 108 | 356 | 277 | 1 |
<!-- dyn-955:result-table:end -->

All 1319 parts give identical output. On the largest one, `17930babf0fd` (376 MB), the peak
goes from 1132 MB to 885 MB. Not every large peak moves: `ef61cfc2c32c` stays at 399 MB, and its
cause was not looked for.

## What this does NOT show

- The Dev parts that could not be downloaded from their `source_url` are not covered
  (the manifest has more Dev parts than the table's count).
- `inspect` was not changed. In a sweep of the largest parts its memory was the mapped input file,
  not heap; no CSV is committed for that sweep.
- The Rust port was not changed: its rebuild already holds one copy. Its native CLI reads the whole
  file into memory, which was left as is.
- The PLY writer, the decoded point and triangle lists and the element lists of the composite
  decode are now the larger allocations; they were not reduced.
- Peaks are from one Linux machine with CPython; no timing claim is made.

## Reopen criterion (ADR-0008)

A Dev part whose export peak RSS is more than three times its file size plus 500 MB, shown by the
A/B script above [derived: threshold].

## Sources

- `docs/evidence/data/dyn-955-export-peak-memory.csv` (generated)
- `scripts/triage/build_dyn955_export_peak_memory.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
