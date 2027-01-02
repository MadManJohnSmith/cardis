---
sources:
  - docs/evidence/data/dyn-1007-inspect-cost.csv
  - docs/evidence/data/dyn-1007-runs.csv
---
# dyn-1007: time and peak memory of inspect (2027-01-02)

Issue #798.

## Question

Is `inspect` (Python, native Rust, WASM) disproportionate in time or memory on
the largest or slowest local Dev files?  "Yes" would be a run far above the cost
of reading the file once.  The byte map, which `inspect` does not run, is timed
beside it because it is the slowest reader of the document.

## Method and reproduce

`scripts/triage/dyn1007_inspect_cost.py` runs one process per measurement: Python
`inspect` on every local Dev file, and native, WASM and the byte map on the 8
largest.  Wall time, peak RSS from `wait4`.  One run each, pinned to one core of
a shared machine.  The builder summarises `dyn-1007-runs.csv`.

```sh
python scripts/triage/dyn1007_inspect_cost.py --cli port/target/release/fidelity-cli
python scripts/triage/build_dyn1007_inspect_cost.py
python scripts/triage/build_dyn1007_inspect_cost.py --check
```

## Result

<!-- dyn-1007:result-table:begin (written by the builder from the CSV; do not edit) -->
| surface | files | failed | max_seconds | max_peak_mb | largest_file_bytes |
|---|---|---|---|---|---|
| python | 1682 | 1 | 0.541 | 388 | 375670078 |
| native | 8 | 0 | 0.383 | 360 | 375670078 |
| wasm | 8 | 0 | 0.494 | 765 | 375670078 |
| byte-map | 8 | 0 | 16.865 | 458 | 375670078 |
<!-- dyn-1007:result-table:end -->

No, and no code changes.  No `inspect` run on any surface reaches 1 s
[derived: max_seconds column].  Peak memory follows the input: Python maps the
file, native Rust reads it whole, and WASM holds it twice (the JavaScript buffer
and its copy in linear memory).  The one Python failure is a file too small to be
a CATIA container.  The byte map (used by `describe`, `diff` and `edit`) reaches
16.865 s on the largest file.  A profile of that file puts most of it in the
widened-name scan of `parametric/spec_tree.py`, where iterating the regex matches
alone costs about half of the scan; no change was made.

## What this does NOT show

Held-out files, Dev files with no local copy, the browser itself, a cold disk
cache, or repeated timings.  WASM was run under node.  The profile and the
regex-iteration figure are observations that the CSV does not hold.

## Reopen criterion (ADR-0008)

An `inspect` run well above 1 s on a Dev file, or a user need for a faster byte
map: then prototype a prefilter for the widened-name regex and compare its output
on every Dev file.

## Sources

- `docs/evidence/data/dyn-1007-inspect-cost.csv` (generated)
- `docs/evidence/data/dyn-1007-runs.csv`
- `scripts/triage/dyn1007_inspect_cost.py`
- `scripts/triage/build_dyn1007_inspect_cost.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
