---
sources:
  - docs/evidence/data/parity-wasm-libm-415cc39c.csv
---
# WASM-only differences on damaged parts: math library and number type

The 57 [derived: 50 + 7] WASM-only cases of
[the damaged-input run](2027-01-02-parity-damaged-main-0a37e9bf.md),
`main` `415cc39c`.

## Method

The 50 vertex cases all take the `e5-planar-body-meshed` route. A throwaway
native build replaced every `sin`, `cos` and `atan2` of `e5_planar.rs` and
`torus.rs` with the `libm` crate (the implementation `wasm32` uses) and its
vertices were compared byte by byte with the WASM output. The build is not
committed.

## Result

- With `libm`, native writes the WASM vertex bytes on 50 of 50; with glibc, on
  0 of 50 ([data](data/parity-wasm-libm-415cc39c.csv)). The difference is the
  last bit of `sin`/`cos`/`atan2`: Python and native call glibc, `wasm32`
  calls `libm`. The largest vertex difference in the run was 2.3e-14 mm.
- The bounding box cases are the same doubles: JavaScript prints an integral
  number past 2**53 [derived: binary64 integer limit] as digits, which JSON reads back as an integer. Once read
  as doubles, WASM equals Python on 7 of 7. `parity_damaged.py` now does so.

## Decision

No mesher change. Byte equality would need glibc's `sin`/`cos`/`atan2` inside
the WASM (LGPL code and added size), for a difference below any tolerance the
project uses.

## What this does NOT show

Only these damaged inputs. It does not say that no clean part shows the same
last-bit difference. Native and Python agree because both use this machine's
glibc; another glibc or platform was not tried.
