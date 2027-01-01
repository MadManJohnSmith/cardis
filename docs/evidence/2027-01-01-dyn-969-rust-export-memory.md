---
sources:
  - docs/evidence/data/dyn-969-rust-export-memory.csv
  - docs/evidence/data/dyn-969-runs.csv
---
# dyn-969: peak memory and time of export in the Rust port and WASM (2027-01-01)

Issue #798.

## Question

Does the Rust export (native and WASM) hold more copies of a large part than it needs, as the Python export did before #1758? Yes if peak memory holds the rebuilt file more than once beside the input.

## Method and reproduce

`scripts/triage/dyn969_measure.py` runs `fidelity-cli export` (release build) on every fetched Dev part, then the shipped WASM (`port/pkg`) and `catpart-export` on the parts with the highest native peak, one process each, pinned to one core. Native and Python peaks are max RSS; the WASM peak is its linear memory, which never shrinks.

```sh
taskset -c 0 python scripts/triage/dyn969_measure.py <fidelity-cli> corpus docs/evidence/data/dyn-969-runs.csv
python scripts/triage/build_dyn969_rust_export_memory.py
python scripts/triage/build_dyn969_rust_export_memory.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-969:result-table:begin (written by the builder from the CSV; do not edit) -->
| group | parts | size_bytes | native_bytes | wasm_bytes | python_bytes | native_over_size | max_native_seconds |
|---|---|---|---|---|---|---|---|
| 17930babf0fd | 1 | 375670078 | 813318144 | 808976384 | 929947648 | 2.16 | 1.22 |
| bad44bdf52f5 | 1 | 237851950 | 546758656 | 535494656 | 759918592 | 2.30 | 1.65 |
| 13bb5c0c4961 | 1 | 190164863 | 484114432 | 479526912 | 667586560 | 2.55 | 2.14 |
| 50cd280f35dc | 1 | 175046681 | 369815552 | 368115712 | 434057216 | 2.11 | 0.58 |
| 802a6207a709 | 1 | 111687695 | 238219264 | 235143168 | 299573248 | 2.13 | 0.34 |
| 86205bfb91f1 | 1 | 107815681 | 230506496 | 227409920 | 291483648 | 2.14 | 0.34 |
| 6a92634b42b9 | 1 | 95236817 | 212049920 | 210698240 | 272515072 | 2.23 | 0.41 |
| ccbb7862d8b2 | 1 | 23870252 | 140345344 | 142868480 | 518389760 | 5.88 | 1.78 |
| all native runs | 1319 | 2463002123 | 813318144 |  |  |  | 2.14 |
<!-- dyn-969:result-table:end -->

No change to the code. On the seven largest parts the native peak is 2.11 to 2.55 times the file: the input buffer plus one rebuilt copy (`stream_pieces::rebuild_streams` borrows the input and writes one new buffer). That is already what #1758 brought Python to, and on every part in the table the native and WASM peaks are below the Python peak. The slowest native run takes 2.14 seconds. The small part `ccbb7862d8b2` is different: its peak is bound by the mesh, not the file (5.88 times its size). Dropping below two copies would mean rebuilding in place in an owned buffer, or reading the pieces without rebuilding.

## What this does NOT show

Only Dev parts that could be fetched; no held-out file. One run per part on a shared cloud machine, so times are indicative. The browser itself (JavaScript buffers, rendering) was not measured, only the WASM memory under node. `inspect` was not measured. Reading of the code, not an allocation profile, supports the two-buffer explanation.

## Reopen criterion (ADR-0008)

A part whose export fails or nears the 4 GiB WASM limit for lack of memory, or an in-place rebuild measured to lower the peak with identical output on all Dev parts.

## Sources

- `docs/evidence/data/dyn-969-rust-export-memory.csv` (generated)
- `scripts/triage/build_dyn969_rust_export_memory.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
