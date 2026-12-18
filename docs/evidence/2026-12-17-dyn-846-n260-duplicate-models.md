---
sources:
  - docs/evidence/data/dyn-846-n260-duplicate-models.csv
  - docs/evidence/data/dyn-846-n260-duplicate-model-pairs.csv
---
# dyn-846: Duplicate-model harvest: Dev twins of failing parts (2026-12-17)

Issue #825 (N-260, parent #806).

## Question

Within Dev, for every failing part (L2 failure or non-`exact_ok` exact
run), which parts share a file name and a size within ±2% with another
Dev part, and how many of those failing parts have a twin that passes?
This is a report-only harvest; no metric moves from a twin.

## Method and reproduce

Inputs are committed CSVs only (no corpus bytes are opened; held-out is
excluded before any join, ADR-0005):

- `manifests/corpus-manifest.csv`: the 1,381 Dev `kind=part` rows, sizes
  and paths;
- `docs/evidence/data/dyn-129-census.csv`: Dev `l2_status=fail` parts
  (the 101 failures; a Dev part absent from this failure census passes L2);
- `docs/evidence/data/n401-dev-parts.csv`: the N-401 full Dev exact run
  (609 `exact_ok` of 1,381); a part is exact-failing unless its `status`
  is `exact_ok`.

A part is **failing** when its L2 status is `fail` OR its exact status is
not `exact_ok` (the union).  A **twin** of a failing part is a different
Dev part (`sha256` differs) with the same file basename whose size is
within ±2% of the larger size:

```
abs(failing_size - twin_size) <= 0.02 * max(failing_size, twin_size)
```

`scripts/triage/build_dyn846_n260_duplicate_models.py` recomputes both
CSVs and the Result table from those committed inputs; `--check` compares
without writing.  All candidate pairs (including twins that also fail)
are in the pairs CSV; `twin_status` records both dimensions of the twin,
and `twin_outcome` names the category.

```sh
.venv/bin/python scripts/triage/build_dyn846_n260_duplicate_models.py
.venv/bin/python scripts/triage/build_dyn846_n260_duplicate_models.py --check
```

## Result

<!-- dyn-846:result-table:begin (written by the builder from the CSV; do not edit) -->
| metric | value | note |
|---|---|---|
| dev_parts | 1381 | manifest split=dev kind=part |
| l2_fail | 101 | dyn-129-census l2_status=fail |
| exact_fail | 772 | n401-dev-parts status != exact_ok |
| failing_union | 772 | L2 fail or exact fail; the 101 L2 failures are a subset |
| failing_same_name_any_size | 237 | failing parts with another Dev part of the same basename |
| failing_with_twin_within_2pct | 65 | failing parts with >=1 same-name twin within +/-2% size |
| twin_pairs_within_2pct | 84 | failing-part/twin rows in the pairs CSV |
| failing_with_l2_pass_twin | 56 | failing parts with >=1 twin whose l2_status=pass |
| l2_pass_twin_pairs | 75 | pairs with twin l2_status=pass |
| failing_with_exact_ok_twin | 4 | failing parts with >=1 twin whose exact status=exact_ok |
| exact_ok_twin_pairs | 4 | pairs with twin exact_ok (all also l2 pass) |
| failing_with_both_pass_twin | 4 | failing parts with a twin passing both L2 and exact |
| twin_l2_pass_exact_fail_pairs | 71 | pairs whose twin passes L2 but fails exact |
| twin_both_fail_pairs | 9 | pairs whose twin also fails both dimensions |
| failing_only_failing_twins | 9 | failing parts whose within-2% twins all fail L2 |
<!-- dyn-846:result-table:end -->

**Count of failing parts with a passing twin: 56 (L2 pass twin), of
which 4 also have an `exact_ok` twin.**  The 1381 Dev parts split into
101 L2 failures and 772 exact failures; the union is 772 because every
L2 failure is also an exact failure.  237 failing parts share a basename
with another Dev part at any size, and 65 of them have at least one
within-2% twin (84 pairs).

Twin outcomes differ by dimension:

* 75 pairs have a twin that passes L2: 71 pairs are
  `l2-pass-exact-fail` and 4 are `pass-both`.  They cover 56 failing
  parts; 52 [derived: 56 - 4] failing parts have only L2-pass/exact-fail twins and 4 have
  a twin passing both.
* Only 4 failing parts have an `exact_ok` twin (4 pairs): failing
  `03b5adb6c020` (`lengua_6.CATPart`) has `907d4a076824`; failing
  `137b897fc0c2` and `15b865041e7a` (`Battery6Volts.CATPart`) both have
  `9ed8c3e1e667`; failing `d49a5cff2221` (`PN-27112000-1700.CATPart`)
  has `c2a5696ea55c`.
* 9 failing parts have only failing twins (9 `fail-both` pairs).  The
  remaining failing parts (65 with any twin out of 772) either have no
  same-name Dev sibling or no sibling inside ±2% size.

These are metadata near-twins, not proof of model identity: the pairs
CSV records paths, sizes and statuses for each pair but no byte diff or
geometry comparison was run.

## What this does NOT show

* Same basename and ±2% size is a candidate filter, not a byte-identity
  or geometric proof.  Two same-name files can be different models or
  revisions, and true twins outside the ±2% window are missed.
* The exact status frame is the committed N-401 full Dev run (609
  `exact_ok`); later single-lever exact gains are not merged into this
  per-part status table.  L2 status is from dyn-129.
* No twin was exported, byte-compared or repaired; no metric moves and
  no L2/exact claim is made for any failing part.
* The 56 L2-pass twins are not a gain mechanism by themselves: they show
  metadata near-duplicates that share a name, not that the failing copy
  can be recovered from the passing copy.
* Dev only; held-out v2 was not opened (ADR-0005).

## Reopen criterion (ADR-0008)

Reopen when a byte-level comparison of a candidate pair shows the
failing file differs from the passing twin only in fields a decoder
ignores (or proves them the same model), or when a new full Dev exact
rerun changes the status frame; rerun this builder against the updated
CSV then.  A negative result remains valid while the failing counts and
twin set are reproduced by `--check`.

## Sources

- `docs/evidence/data/dyn-846-n260-duplicate-models.csv` (15 rows, generated)
- `docs/evidence/data/dyn-846-n260-duplicate-model-pairs.csv` (84 rows, generated)
- `scripts/triage/build_dyn846_n260_duplicate_models.py`
- `manifests/corpus-manifest.csv`
- `docs/evidence/data/dyn-129-census.csv`
- `docs/evidence/data/n401-dev-parts.csv`
- `docs/evidence/2026-12-13-n401-dev-rerun.md`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`,
  `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #825
