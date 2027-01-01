---
sources:
  - docs/evidence/data/parity-unmeasured-29eb7ff7-summary.csv
  - docs/evidence/data/parity-unmeasured-29eb7ff7-dev.csv
---
# Python == Rust on the surfaces not compared before (2027-01-01)

The parity run on `main` `29eb7ff7` listed three things it had not compared:
the byte map of the large parts, the assembly ownership tree and the native
product decoder. This run compares them, on Dev files only.

## Result

| Surface | Compared | Before the fix | After |
|---|---|---|---|
| Byte map, `part` of 3 MB or more | 63 of 77 | same | 63 same |
| Assembly ownership tree, one root per `product` | 363 of 370 | same | 363 same |
| Native product decoder, per `product` | 363 of 370 | 362 differ | 363 same |

The 14 parts and 7 products not compared changed upstream since the manifest.
Rows: `data/parity-unmeasured-29eb7ff7-dev.csv`.

## The difference and the fix

All of it was on the Python side (`read_product_structure`, used by `describe`,
version diff and the assembly graph):

- `detected_version` took the first `V5Rnn` text in the first 32 KiB, not the
  version law that `inspect` and the port use, and said `Unknown` where that law
  reads a version.
- `product_name` stayed `Product` when the pool names none, although the
  identity block does.
- Instances with no override records had no transform and no
  `classification_detail`; the port puts them at the identity and says why.
- `undecodable-placement` was a Rust-only warning.

The earlier product parity script (`scripts/wasm_product_parity.py`) normalises
these fields away or does not compare them, which is why it reported no
difference. It still reports 363 of 363 matches. No `port/` source changed.

## Reproduce

```
cd port && cargo build --release --bin fidelity-cli --example parity_dump
cd .. && PYTHONPATH=src python scripts/triage/parity_unmeasured.py \
    --corpus-root <corpus> --out docs/evidence/data/parity-unmeasured-29eb7ff7-dev.csv
```

## What this does not show

- The tree is compared over the products of one repository folder at a time,
  the set the native command takes. 78 of the walks have rows and 7 nest. The
  name-index lookup of the assembly graph (`resolve_product`) has no Rust twin.
- `undecodable_instances` exists only in the Python product document; the
  comparison counts the listed instances of the native one to check it.
- The native byte map was compared, not a browser one: the WASM build does not
  export it.
