---
sources:
  - docs/evidence/data/dyn-1008-diff-memory.csv
  - docs/evidence/data/dyn-1008-sweep.csv
  - docs/evidence/data/dyn-1008-revisions.csv
  - docs/evidence/data/dyn-1008-flags.csv
---
# dyn-1008: peak memory of `cardis diff` (2027-01-02)

Issue #798.

## Question

`diff` was the command with the highest peak on large parts (dyn-970). Can it
be lowered with the same output? Base `main @ 5786224e8`.

## Method and reproduce

`scripts/triage/dyn1008_diff_memory.py` runs the base tree and this one on the
same pairs and records CPU seconds, peak RSS and a hash of the `--json` output.
`build_dyn1008_diff_memory.py --check` recomputes the table.

```sh
python scripts/triage/dyn1008_diff_memory.py sweep BASE/src OUT.csv
python scripts/triage/dyn1008_diff_memory.py revisions BASE/src OUT.csv CACHE 100
python scripts/triage/build_dyn1008_diff_memory.py --check
```

## Result

<!-- dyn-1008:result-table:begin (written by the builder from the CSV; do not edit) -->
| set | diffs | cpu_s_base | cpu_s_head | peak_mb_base | peak_mb_head | mean_peak_mb_base | mean_peak_mb_head | outputs_differ |
|---|---|---|---|---|---|---|---|---|
| 12 largest parts, each with itself and the next | 24 | 351.7 | 356.4 | 1322 | 980 | 500 | 399 | 0 |
| consecutive revisions | 42 | 16.8 | 16.8 | 123 | 122 | 64 | 64 | 0 |
| consecutive revisions, both options | 42 | 25.4 | 25.6 | 126 | 126 | 64 | 64 | 0 |
| largest part, both options | 2 | 154.0 | 152.6 | 1611 | 1610 | 1515 | 1514 | 0 |
<!-- dyn-1008:result-table:end -->

- The peak was both files held at once on top of the export of one of them.
  `diff_files` lets the first file go while it scans the second, reads it again
  afterwards and checks its SHA-256. A pipe, which cannot be read twice, is
  kept in memory as before.
- With `--byte-attribution` or `--sections` the later passes need both files
  and export them again, so the peak does not move.
- CPU time does not move: nearly all of it is the two name scans of each file.
- A file that is rewritten while it is being compared is now an error
  (`unreadable-file`), where the first snapshot used to be compared.

## What this does NOT show

- One run per arm on a shared cloud machine.
- Only 42 revision pairs of Dev files could be downloaded; they are small
  (up to about 20 MB), so they show identical output, not a memory gain.
- `diff_versions` (the library call) is unchanged: its caller holds the bytes.
- Dev files whose public download no longer exists were not run.
- The Rust port has no `diff`.

## Reopen criterion (ADR-0008)

Reopen if the byte diff and the two opt-in passes can work without holding
both files, or if the export of one side gets smaller.
