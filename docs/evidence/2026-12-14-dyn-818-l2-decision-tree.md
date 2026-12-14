# dyn-818: a depth-3 decision tree on container-table and header features predicts L2 fail (N-807) (2026-12-14)

Issue #930 (N-807), parent #923; map #798.

## Question

Do the container-name table and the 32-byte header alone predict which Dev
parts fail L2?  If a split were clean it would name the format feature
behind a failure family nobody has named yet.  No LLM and no ML library:
the tree is a small deterministic CART written in the builder with the
standard library (scikit-learn is not installed here and nothing was
installed).

## Frame

Labels are `l2.status` of each Dev part in the last accepted fitness
report, `fitness/reports/20261212T020324Z-9a461f.json`: the dyn-129 frame,
L2 Dev 1,280 pass / 101 fail of 1,381 (`fitness/history.jsonl` has no
accepted row after it).  The builder refuses to run if the counts differ.
The dyn-129 disposition (`docs/evidence/data/dyn-129-census.csv`) is copied
next to each failure for reading the leaves; it is never a feature.  The
fail class is 7.3% of Dev, so accuracy alone is misleading: an
always-pass predictor scores 92.69% on all of Dev.  The tables below give
the majority-class baseline and the recall of each class.

Rows: the 1,381 manifest rows with `split == dev` and `kind == part`, read
from a local Dev corpus with all 1,381 parts present and every file
re-hashed against its manifest sha256.  No held-out file is opened
(ADR-0005).  These are local counts on Dev; they do not replace the
owner's fitness run (ADR-0003) and move no metric (ADR-0001).

## Method and reproduce

Features (one row per part, 65 columns,
`docs/evidence/data/dyn-818-l2-tree-features.csv`):

* `file_size` and `release` (the `Rnn` of the manifest `detected_version`,
  -1 for `unknown`);
* the header fields of `catpart.header.parse_header`: `hdr_dword8` (law
  H1: start of the tail catalog, i.e. the body length), `hdr_dword12`
  (tail-region length), `hdr_ff8`, `hdr_dword16`/`hdr_dword20` (-1 on the
  ff x8 generation) and `magic_ok`;
* the container table of `catpart.containers.parse_container_table`:
  `n_records`, `n_names`, rows per table id `0x00040001`/`0x00050001`,
  `weight_sum`, `max_stream_id`, and one `w_<name>` column for each of the
  51 container names present in at least 5 Dev parts.  The table carries
  no byte length per container; the f2 weight is its per-row size column
  (law D2, the directory's cumulative counter), so `w_<name>` is that
  row's f2, 0 when the container is absent.  The 5-part filter counts all
  Dev parts, the held-back fold included; it reads no label, and a column
  with fewer than 5 non-zero training rows cannot make a split with 5 parts
  per leaf, so counting the training folds alone gives the same five trees.

Tree: CART, binary splits `x <= t` at midpoints between consecutive
distinct values, gini impurity, depth 3, at least 5 parts per leaf, a leaf
predicts `fail` only when its fails outnumber its passes.  Scores are exact
fractions and ties keep the first feature in column order and the lowest
threshold, so the tree is deterministic.  Evaluation: fold
`int(sha256[:8], 16) % 5 == 0` is held back (302 parts, 26 fail), the tree
is trained on the other 1,079, and the same is repeated with each of the
five folds held back in turn.

`scripts/triage/build_dyn818_l2_decision_tree.py` writes the CSV (with
`--corpus-root`) and the block under Result from the CSV; `--check`
recomputes the labels from the committed report and census, the tree and
every table from the committed CSV, and writes nothing (corpus-free,
registered in `scripts/triage/checks.toml`).

```sh
PYTHONPATH=src python scripts/triage/build_dyn818_l2_decision_tree.py --corpus-root /path/to/corpus/root
python scripts/triage/build_dyn818_l2_decision_tree.py --check
```

## Result

<!-- dyn-818:result:begin (written by the builder from the CSV; do not edit) -->
Features: 65 columns (14 base + 51 `w_<container>` columns); depth 3, min leaf 5, gini.

Held-back fold 0 (`int(sha256[:8], 16) % 5 == 0`): train 1079 parts (75 fail), test 302 parts (26 fail).

Tree (trained on the four other folds):

```text
split n=1079 pass=1004 fail=75
  if hdr_dword8 <= 40510.5:
    split n=52 pass=20 fail=32
      if release <= 18.5:
        split n=28 pass=2 fail=26
          if file_size <= 49322:
            leaf n=22 pass=0 fail=22 -> fail
          else (file_size > 49322):
            leaf n=6 pass=2 fail=4 -> fail
      else (release > 18.5):
        split n=24 pass=18 fail=6
          if hdr_dword12 <= 9800:
            leaf n=17 pass=17 fail=0 -> pass
          else (hdr_dword12 > 9800):
            leaf n=7 pass=1 fail=6 -> fail
  else (hdr_dword8 > 40510.5):
    split n=1027 pass=984 fail=43
      if w_CATCGRCont <= 5.5:
        split n=12 pass=2 fail=10
          if n_records <= 9.5:
            leaf n=7 pass=0 fail=7 -> fail
          else (n_records > 9.5):
            leaf n=5 pass=2 fail=3 -> fail
      else (w_CATCGRCont > 5.5):
        split n=1015 pass=982 fail=33
          if w_CATElectricalExtCont <= 6.5:
            leaf n=1004 pass=977 fail=27 -> pass
          else (w_CATElectricalExtCont > 6.5):
            leaf n=11 pass=5 fail=6 -> fail
```

| set | parts | accuracy | majority baseline (all pass) | recall pass | recall fail | fail caught / fail |
|---|---|---|---|---|---|---|
| train (folds 1-4) | 1079 | 96.57% | 93.05% | 99.00% | 64.00% | 48 / 75 |
| held-back fold 0 | 302 | 95.70% | 91.39% | 99.28% | 57.69% | 15 / 26 |

Held-back confusion (true -> predicted): pass->pass 274, pass->fail 2, fail->fail 15, fail->pass 11.

Leaves of this tree over all 1,381 Dev parts, with the dyn-129 disposition of the failures:

| leaf | path | predicts | pass | fail | fail dispositions |
|---|---|---|---|---|---|
| 0 | hdr_dword8 <= 40510.5 and release <= 18.5 and file_size <= 49322 | fail | 0 | 31 | reference-plane-only:20 store-ausente:10 no-e5-geometry:1 |
| 1 | hdr_dword8 <= 40510.5 and release <= 18.5 and file_size > 49322 | fail | 2 | 4 | e5-candidate-no-link:1 no-e5-geometry:1 reference-plane-only:1 store-ausente:1 |
| 2 | hdr_dword8 <= 40510.5 and release > 18.5 and hdr_dword12 <= 9800 | pass | 19 | 0 | - |
| 3 | hdr_dword8 <= 40510.5 and release > 18.5 and hdr_dword12 > 9800 | fail | 1 | 6 | reference-plane-only:3 store-ausente:3 |
| 4 | hdr_dword8 > 40510.5 and w_CATCGRCont <= 5.5 and n_records <= 9.5 | fail | 0 | 10 | store-ausente:4 stub:4 no-e5-geometry:2 |
| 5 | hdr_dword8 > 40510.5 and w_CATCGRCont <= 5.5 and n_records > 9.5 | fail | 2 | 4 | store-ausente:4 |
| 6 | hdr_dword8 > 40510.5 and w_CATCGRCont > 5.5 and w_CATElectricalExtCont <= 6.5 | pass | 1249 | 38 | no-e5-geometry:17 reference-plane-only:14 e5-candidate-no-link:4 e5-candidate-0xf1:2 store-ausente:1 |
| 7 | hdr_dword8 > 40510.5 and w_CATCGRCont > 5.5 and w_CATElectricalExtCont > 6.5 | fail | 7 | 8 | e5-candidate-no-link:5 store-ausente:2 reference-plane-only:1 |

Each fold held back in turn (a new tree per row; root split shown):

| held back | test parts | test fail | accuracy | baseline | recall pass | recall fail | root split |
|---|---|---|---|---|---|---|---|
| 0 | 302 | 26 | 95.70% | 91.39% | 99.28% | 57.69% | `hdr_dword8 <= 40510.5` |
| 1 | 269 | 22 | 94.80% | 91.82% | 99.19% | 45.45% | `hdr_dword8 <= 40510.5` |
| 2 | 251 | 15 | 96.02% | 94.02% | 99.15% | 46.67% | `file_size <= 49545` |
| 3 | 283 | 20 | 97.17% | 92.93% | 100.00% | 60.00% | `file_size <= 47850.5` |
| 4 | 276 | 18 | 97.46% | 93.48% | 100.00% | 61.11% | `file_size <= 49545` |
| pooled | 1381 | 101 | 96.23% | 92.69% | 99.53% | 54.46% | - |

Two features the tree uses, over all 1,381 Dev parts:

| feature | value | pass | fail | fail dispositions |
|---|---|---|---|---|
| CATCGRCont row | absent | 2 | 20 | store-ausente:13 stub:4 no-e5-geometry:3 |
| CATCGRCont row | present | 1278 | 81 | reference-plane-only:39 no-e5-geometry:18 store-ausente:12 e5-candidate-no-link:10 e5-candidate-0xf1:2 |
| CATElectricalExtCont row | absent | 1273 | 93 | reference-plane-only:38 store-ausente:23 no-e5-geometry:21 e5-candidate-no-link:5 stub:4 e5-candidate-0xf1:2 |
| CATElectricalExtCont row | present | 7 | 8 | e5-candidate-no-link:5 store-ausente:2 reference-plane-only:1 |

Failures by manifest repo: `SSadayuki/B31CAADoc` 76, `zhoujason457-stack/CAA_PrjSrc` 11, `huanhuan233/CAAclean` 5, `povdoigt/SP-02` 5, `Apoloo13/ASE_III` 2, `AmedeoPelliccia/Robbbo-T_OLD` 1, `Dictor/HaneulMyo` 1.
Parts with a CATElectricalExtCont row by repo: `SSadayuki/B31CAADoc` 15.
<!-- dyn-818:result:end -->

## Reading

* **The tree beats the baseline, but only on half the failures.** On the
  held-back fold it scores 95.70% against 91.39% for always-pass, with
  pass recall 99.28% and fail recall 57.69% (15 of 26).  Over the five
  rotations, fail recall is 45-61% (pooled 54.46%).  Train fail recall
  (64.00%) is close to test, so depth 3 is not memorising.
* **The root split is a size split, not a new format feature.**  Two
  rotations split first on `hdr_dword8` (the body length before the tail
  catalog) and three on `file_size` near 48-50 KB; they cut nearly the
  same small parts (63 with `hdr_dword8 <= 40510.5`, 59 with
  `file_size <= 49545`, 56 in both).  Small parts that fail are the known
  empty families: leaf 0 is 31/31 fail, `reference-plane-only` 20 and
  `store-ausente` 10.  Those dispositions already say the part carries no
  usable solid geometry; a small file is the same fact seen from its size.
* **The absent `CATCGRCont` row is the one near-clean container feature.**
  20 of the 22 Dev parts without it fail: 13 `store-ausente`, the 4
  non-CATPart stubs (no table and no `V5_CFV2` magic) and 3 `no-e5-geometry`.
  It is a container-level marker of parts that carry no geometry store,
  that is, a family dyn-129 already names (`store-ausente`), seen from the
  table.  It covers only 13 of the 25 `store-ausente` parts, so it is not
  the cause of that family.
* **`CATElectricalExtCont` is a repo artefact, not a family.**  All 15
  parts with that row come from one repo (`SSadayuki/B31CAADoc`), and 8 of
  them fail (5 `e5-candidate-no-link`).  That repo also holds 76 of the
  101 failures, so any feature that singles it out looks predictive.
* **Most failures look like passes from the table and header.**  Leaf 6
  holds 1,249 passes and 38 failures (17 `no-e5-geometry`, 14
  `reference-plane-only`): at depth 3 nothing in the container table or
  the header separates them.

So the answer is negative for the issue's hope: the tree rediscovers
"small or storeless part" and one repository, and names no failure family
that is not already named.  The open families (`no-e5-geometry`,
`e5-candidate-no-link`, most `reference-plane-only`) are not visible from
container names, f2 weights or header dwords.

## What this does NOT show

* Nothing about held-out parts; no fitness number moves (ADR-0001).
* Not that size or a missing container causes a failure: the features are
  correlates in a corpus where one repo holds 75% of the failures.
* Not what a deeper tree, other features (directory table, storage blocks,
  stream contents) or another learner would find.  Per-container byte
  lengths are not available from the parsed table; the directory table is
  documented but not parsed by `src/`.

## Reopen criterion (ADR-0008)

Rerun the builder when an accepted fitness row replaces
`20261212T020324Z-9a461f` (the builder stops on the changed counts), or
when the directory table (container byte spans) is parsed and can be added
as features.

## Sources

* `fitness/reports/20261212T020324Z-9a461f.json`, `fitness/history.jsonl`
* `docs/evidence/data/dyn-129-census.csv`
* `docs/format/header.md` (law H1), `docs/evidence/2026-11-07-container-table-and-trailer.md` (laws D1-D2)
* `src/catpart/header.py`, `src/catpart/containers.py` (read only)
