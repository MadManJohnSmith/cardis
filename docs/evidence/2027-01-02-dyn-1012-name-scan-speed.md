---
sources:
  - docs/evidence/data/dyn-1012-name-scan-speed.csv
  - docs/evidence/data/dyn-1012-runs.csv
  - docs/evidence/data/dyn-1012-identity.csv
---
# dyn-1012: byte map and diff CPU, the name scans (2027-01-02)

Issue #798.

## Question

Can the byte map and `cardis diff` use less CPU on the largest Dev parts
with the same output?

## Method and reproduce

A profile showed the spec-tree name scans and the 129-byte record scan at
the top. Three changes, all in Python, skip a candidate earlier:
`framed_names` asks the regex for the length byte, `extended_names` drops a
short run that cannot hold a widened name, and
`parse_129b_transform_records` reads the quaternion window before the other
doubles. Base is `main` at `7f650107`; both sides ran on one core of one
machine, one run each. `runs.csv` has CPU seconds, peak RSS and whether the
output was byte-identical; `diff` compares a file with itself. `identity.csv`
has a digest per local Dev file of the three scans, with two bounded ranges.
`scripts/triage/build_dyn1012_name_scan_speed.py` builds the table from them.

```sh
python scripts/triage/build_dyn1012_name_scan_speed.py
python scripts/triage/build_dyn1012_name_scan_speed.py --check
```

## Result

<!-- dyn-1012:result-table:begin (written by the builder from the CSV; do not edit) -->
| check | parts | base_cpu_s | head_cpu_s | base_max_peak_mb | head_max_peak_mb | different_outputs |
|---|---|---|---|---|---|---|
| byte_map | 12 | 65.51 | 55.61 | 494 | 494 | 0 |
| diff | 12 | 180.25 | 162.07 | 1322 | 1322 | 0 |
| describe | 12 | 846.78 | 836.98 | 925 | 925 | 0 |
| scan digests | 1682 |  |  |  |  | 0 |
<!-- dyn-1012:result-table:end -->

The byte map and `diff` are faster; `describe` barely moves, because its time
is in the geometry export. Peak memory does not change. No output differs.
The Rust and WASM readers are unchanged.

## What this does NOT show

One run per part and side, on a shared machine. Only Dev files present
locally. `diff` between two different files was not timed. `scripts/check.sh`
was not run.

## Reopen criterion (ADR-0008)

A profile where the widened-name pass is still the largest cost of `diff`,
and a way to find its candidates without one Python step per run.

## Sources

- `docs/evidence/data/dyn-1012-name-scan-speed.csv` (generated)
- `scripts/triage/build_dyn1012_name_scan_speed.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
