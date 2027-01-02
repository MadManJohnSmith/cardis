---
sources:
  - docs/evidence/data/parity-05c1706-dev-all.csv
  - docs/evidence/data/parity-05c1706-dev-damaged.csv
---
# Parity after the day's merges, `main` `05c17069` (2027-01-02)

Issue #798. Regression repeat of
[the clean-part run on `415cc39c`](2027-01-02-parity-clean-main-415cc39c.md).

## Method

`parity_all_dev.py` (two shards), `parity_damaged.py` seed 21 and
`parity_damaged_surfaces.py` seed 22, 30 minutes each, Dev files only.

## Result

- Clean parts: 1,319 of 1,381 measured; `inspect`, export (native and WASM) and
  byte map match Python on every one; 62 not on this machine
  ([data](data/parity-05c1706-dev-all.csv)).
- Byte map and spec tree on damaged files: 12,608 cases, 0 diverging.
- Export and inspect on damaged parts: 23,896 cases, 71 diverging, all in
  classes already recorded (the Python-only mesher of #1829, and `libm` in WASM)
  ([data](data/parity-05c1706-dev-damaged.csv)).

## What this does NOT show

- The 71 were classified by their message, not re-run one by one.
- Damaged products were not repeated. Held-out parts were not opened.
