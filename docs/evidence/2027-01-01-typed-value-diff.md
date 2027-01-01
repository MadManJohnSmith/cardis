---
sources:
  - docs/evidence/data/typed-diff-pairs.csv
  - docs/evidence/data/n504-parameter-changes.csv
---
# Typed-value changes in `cardis diff` between real saves (#81, #83)

## Question

`cardis diff` now reads the typed values of the framed object streams. What
does that section report between real saves, and does it find the 18 known
changes of N-504?

## Result

It finds none of the 18, because none of those 18 pairs has a framed stream:
they are of the older inline layout, which the `parameters` section reads
(n504-diff-recall). The two readers cover different files, so neither checks
the other. On the Dev revisions the typed section does report changes.

<!-- typed-diff:result-table:begin -->
| Quantity | Dev revisions | Known public changes |
| :--- | ---: | ---: |
| pairs | 511 | 18 |
| file not fetched (over 3 MB or not public) | 90 | 0 |
| no framed stream on one side | 0 | 18 |
| compared | 421 | 0 |
| compared pairs with no typed change | 56 | 0 |
| pairs with values changed | 346 [derived: rows with changed > 0] | 0 [derived: rows with changed > 0] |
| values changed | 5707 | 0 |
| pairs with values added | 174 [derived: rows with added > 0] | 0 [derived: rows with added > 0] |
| values added | 41248 | 0 |
| pairs with values removed | 115 [derived: rows with removed > 0] | 0 [derived: rows with removed > 0] |
| values removed | 10327 | 0 |
| pairs with a stored literal changed | 65 | 0 |
| stored literals changed | 182 | 0 |
| known change found | 0 | 0 |
<!-- typed-diff:result-table:end -->

The changed values include stored lengths and radii of sketch constraints and
`Prism_EndLimit_Length` of pads. Much of the rest is the objects' own
bookkeeping (data blocks, resolve scopes, update stamps, the camera). The
section lists stored literals first and does not filter the rest.

## Reproduce

```
python scripts/triage/n504_revision_pairs.py fetch --cache DEV
python scripts/triage/typed_diff_census.py measure --dev-cache DEV --public-cache PUBLIC
python scripts/triage/typed_diff_census.py --check
```

Dev rows only. Both caches stay outside the repository.

## What this does NOT show

- Recall: no Dev pair has an independently known change.
- That an added or removed value is a design edit. A renamed or renumbered
  owner moves every value under it to another path.
- Anything about files without framed streams.
