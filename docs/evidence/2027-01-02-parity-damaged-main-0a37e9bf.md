---
sources:
  - docs/evidence/data/parity-damaged-0a37e9b-dev-totals.csv
  - docs/evidence/data/parity-damaged-0a37e9b-dev-classes.csv
---
# Parity on damaged parts, `main` `0a37e9bf`

Follow-up of [the run on `29eb7ff7`](2027-01-01-parity-damaged-inputs.md).

## Method

`scripts/triage/parity_damaged.py` with seeds 2, 3 and 4, 35 minutes each, on
Dev parts under 1.5 MB. Each diverging input was then read again with Python, and
the native-export cases also with `fidelity-cli` built from PR #1829 merged with
`main` (source conflicts: none).

## Result

85,744 [derived: 29040 + 28384 + 28320] cases, 259 [derived: 93 + 88 + 78]
diverge ([per seed](data/parity-damaged-0a37e9b-dev-totals.csv),
[by class](data/parity-damaged-0a37e9b-dev-classes.csv)).

| class | cases |
|---|---:|
| Python meshes, the port refuses (framed B-rep mesher, no Rust twin) | 149 |
| same mesher, summary key only in Python | 53 |
| WASM vertex within 2.3e-14 mm of Python | 50 |
| bounding box past exact JavaScript integers | 7 |

202 [derived: 149 + 53] of the 259 are the missing Rust twin of the framed B-rep
mesher, reached by damaged files that fall to that route. **With PR #1829 the
native export of all 202 writes the same PLY and summary as Python.**

## What this does NOT show

- The WASM of PR #1829 was not run on these inputs; its package was not rebuilt.
- The 57 [derived: 50 + 7] WASM-only cases are the classes already recorded on
  `29eb7ff7`; they were not fixed.
- Parts of 1.5 MB or more were not read. Held-out parts: none.
