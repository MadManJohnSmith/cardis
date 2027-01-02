---
sources:
  - docs/evidence/data/dyn-992-name-table-relation-text.csv
  - docs/evidence/data/dyn-992-products.csv
---
# dyn-992: relation text is not an instance name (2027-01-02)

Issue #798.

## Question

The assembly graph of some snapshot-generation products lists instances named
after relation text (`CtorToProd:...`, `#1_*0.5`). Which edges go when the
name table skips that text, and does any other edge change?

## Method and reproduce

`build_assembly_graph(resolve_parts=False)` over the Dev `.CATProduct` files that
could be fetched with a matching sha256 (363 of 370; 2 of them are not CATIA V5
containers), on `main` `13967d83` and on the change. Each product whose edge set
differs is a row of `dyn-992-products.csv`.

`scripts/triage/build_dyn992_name_table_relation_text.py` writes
`docs/evidence/data/dyn-992-name-table-relation-text.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn992_name_table_relation_text.py
python scripts/triage/build_dyn992_name_table_relation_text.py --check
```

## Result

<!-- dyn-992:result-table:begin (written by the builder from the CSV; do not edit) -->
| kind | products | edges_removed |
|---|---|---|
| operand-path | 13 | 94 |
| formula-signature | 12 | 12 |
| formula-body | 12 | 12 |
| all | 23 | 118 |
<!-- dyn-992:result-table:end -->

No edge is added, and no edge with another name, child or transform changes
(`edges_added` is 0 in every row). The total instance count of the graphs does
not move, because none of the removed edges resolved to a file; each one was
also a false `missing-file` record. The product structure
(`read_product_structure`, what `inspect` reports) is the same on `main` and on
the change for all 363 products, as the review of #1873 measured; only the
assembly graph and the owned tree change. So the `match` that
`scripts/wasm_product_parity.py` reports on the changed products, which compares
the structure only, does not exercise this change.

## What this does NOT show

The name table also interns other strings that may not be instances (`Shape 1`,
type words such as `LENGTH`). They are kept: nothing in their text proves it.
Held-out parts were not opened.

## Reopen criterion (ADR-0008)

A `.CATProduct` whose real instance name starts with `CtorToProd:` or holds a
`#<n>_` parameter reference would reopen the rule.

## Sources

- `docs/evidence/data/dyn-992-name-table-relation-text.csv` (generated)
- `scripts/triage/build_dyn992_name_table_relation_text.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
