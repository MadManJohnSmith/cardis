---
sources:
  - docs/evidence/data/parity-damaged-products-415cc39-dev.csv
  - docs/evidence/data/parity-damaged-products-415cc39-clean.csv
---
# Python, Rust and WASM on damaged products (2027-01-02)

## Method

`scripts/triage/parity_damaged_products.py` on the Dev `.CATProduct` files,
each unchanged once and then damaged with the kinds of `parity_damaged.py`.
Compared: inspect, mesh export, product decoder (native and WASM) and ownership
tree (native).

## Result

Per run: [data](data/parity-damaged-products-415cc39-dev.csv). No crash, no
panic and no timeout in any diverging case. Every difference was in the product
decoder or the tree, and all came from Python's reading of the name pool or the
transform records:

- a payload with control bytes was read as a name; the port treats it as binary;
- a description block with a damaged `name:N` took it anyway; the port takes the
  next name;
- the instance shapes accepted non-ASCII digits and a trailing newline;
- a transform record starting inside a connector record was counted; the
  port skips the connector record whole.

Python now reads these as the port does. Rerunning the diverging inputs gives no
difference. The clean Dev products still match on the product decoder and tree
(`parity_unmeasured.py`, product and tree checks; [rows](data/parity-damaged-products-415cc39-clean.csv)).

## What this does NOT show

- `version_diff` reads the same name pool, so on a damaged file it now sees the
  binary marker where it saw control bytes; no clean file was compared for it.
- The WASM has no ownership tree.
- Held-out parts: none.
