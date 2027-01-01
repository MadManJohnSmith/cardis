---
sources:
  - docs/evidence/data/parity-damaged-4bd747c-dev.csv
  - docs/evidence/data/parity-damaged-4bd747c-dev-totals.csv
---
# Python, native Rust and WASM on damaged Dev parts (2027-01-01)

Issue #798. Companion to the parity run on unchanged parts (#1753).

## Question

Do `inspect` and the mesh export still agree across the three builds when the
input is truncated or damaged?

## Method and reproduce

`scripts/triage/parity_damaged.py 1 40 <corpus root> <work dir>`, seed 1, on
`main` `29eb7ff7`. Dev parts under 1.5 MB that are on disk (1,206), each read
unchanged and then damaged seven ways (truncation, bit flips, dwords, zeroed,
cut or repeated span). Compared: the inspect document, the export summary, the
PLY bytes (native) or the vertex and triangle buffers (WASM), and the error
class. Keys that are `None` in Python are absent in the JavaScript object.

## Result

27,256 cases (3,407 part visits). 30 cases diverged; none of them was an
unchanged file.

| Class | Cases | State |
|---|---|---|
| WASM vertex that should be zero differs by at most 2.3e-14 mm (native equals Python) | 17 | open; inferred cause: the WASM math library rounds differently |
| Inputs of a few dozen bytes: the port panics where Python refuses `missing-geometry-store` | 5 | fixed on `wave/duet2-fuzz`, not merged |
| Python export over the one-minute limit (one truncated part) | 5 | 6.6 s on `wave/duet2-fuzz` for the one case rerun, not merged |
| Bounding box reaches infinity: Python writes `-Infinity`, the port `null` | 1 | open |
| `composite.node_bytes` counted the gap over an undecoded node in the port | 1 | fixed with this note |
| Integer too large for an exact JavaScript number | 1 | harness artefact, values equal |

After the fix and the WASM rebuild, the 30 inputs were run again: the
`node_bytes` case matches in the three builds, and the other classes are as
before, also after merging `main` `eeeea07c`.

## What this does NOT show

- One seed, one kind of damage per case; parts of 1.5 MB or more are not read.
- STEP, the byte map and assemblies are not compared.
- The browser itself was not run: the WASM ran in Node.
- Held-out parts were not opened.

## Reopen criterion (ADR-0008)

A change under `port/src/` or to the Python decoder makes these rows stale.

## Sources

- [Diverging cases](data/parity-damaged-4bd747c-dev.csv)
- [Totals](data/parity-damaged-4bd747c-dev-totals.csv)
- [`scripts/triage/parity_damaged.py`](../../scripts/triage/parity_damaged.py)
