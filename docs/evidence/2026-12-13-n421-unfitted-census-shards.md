# N-421 to N-424: census of the 162 uncensused `unfitted-faces` parts (2026-12-13)

Issues [#847](https://github.com/MadManJohnSmith/catpart-parser/issues/847),
[#848](https://github.com/MadManJohnSmith/catpart-parser/issues/848),
[#849](https://github.com/MadManJohnSmith/catpart-parser/issues/849) and
[#850](https://github.com/MadManJohnSmith/catpart-parser/issues/850), parent
[#846](https://github.com/MadManJohnSmith/catpart-parser/issues/846).

dyn-127 ([note](2026-12-11-dyn-127-exact-unfitted-faces-fit.md)) classified
every unfitted face group of a 99-part sample of the dyn-125
`unfitted-faces` cohort. On the N-401 frame that cohort is 244 parts, 82 of
which dyn-127 censused. This note runs the same census, unchanged, on the
other 162, in the four shards the issues name.

**Result: all 162 parts analysed (0 timeouts, 0 errors), 5,233 unfitted
groups.** 4,202 (80.3%) are far above tolerance, 922 (17.6%) are near
misses, 106 get no candidate even at the open probe gate, 3 are search
misses and none is a B-spline control-cap or disjoint-component group. 19
parts have only near-miss or search-miss groups inside their solids.

Measurement only: no emitter, runner, validator or tolerance changed
(ADR-0006, ADR-0007). Dev only; no held-out file was opened (ADR-0005).

## Population and shards

The list is every N-401 Dev part whose primary cause is `unfitted-faces`
([`n401-dev-parts.csv`](data/n401-dev-parts.csv)) and whose sha256 is not in
[`dyn-127-unfitted-parts.csv`](data/dyn-127-unfitted-parts.csv): 162 parts,
sorted by sha256. The shards are the issues' row ranges: 1 to 41, 42 to 82,
83 to 122 and 123 to 162.
[`n421-coverage.csv`](data/n421-coverage.csv) lists all 244 N-401
`unfitted-faces` parts with the census that measured each one: 82 dyn-127,
41, 41, 40 and 40 for the shards.

## Data

All under [`data/`](data/), in the dyn-127 columns (built by that module's
own row builders):

* `n421-unfitted-face-census-shard-K.csv`: one row per unfitted group;
* `n421-unfitted-parts-shard-K.csv`: one row per part;
* `n421-unfitted-census-summary-shard-K.csv`: the dyn-127 summary metrics;
* `n421-coverage.csv`: the 244-part frame.

[`build_n421_census_shards.py`](../../scripts/triage/build_n421_census_shards.py)
builds them from the census JSONL;
[`check_n421_census_shards.py`](../../scripts/triage/check_n421_census_shards.py)
re-runs the dyn-127 `--check` arithmetic on each shard, checks that each
shard holds exactly its rows of the list, and rebuilds the coverage frame
(registered in `checks.toml`).

## Commands

Local, on a 4-core cloud machine (not the Build VM), Dev corpus only, at
`main @ 92c9366`, two shards at a time under an 8 GiB address-space cap:

```
diag_unfitted_faces_dyn127.py --parts-csv <the 162 N-401 rows> \
  --corpus-root <dev corpus> --sample 162 --offset O --limit L \
  --part-timeout-s 240 --resume --out-jsonl shard-K.jsonl
build_n421_census_shards.py --jsonl-dir <run dir>
check_n421_census_shards.py --summary
```

With `--sample 162` the dyn-127 even-spaced sampler returns the whole list
in sha256 order, so `--offset`/`--limit` select the shard rows.

## Results

| Shard | Rows | Parts | Groups | In solids | Search miss | Near miss | Far above | Probe gate |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1–41 | 41 | 1,888 | 1,888 | 1 | 303 | 1,553 | 31 |
| 2 | 42–82 | 41 | 1,724 | 1,606 | 2 | 321 | 1,377 | 24 |
| 3 | 83–122 | 40 | 750 | 731 | 0 | 134 | 594 | 22 |
| 4 | 123–162 | 40 | 871 | 852 | 0 | 164 | 678 | 29 |
| All | 1–162 | 162 | 5,233 | 5,077 | 3 | 922 | 4,202 | 106 |

No group in any shard is classed `bspline-control-cap` or
`disjoint-components`. The extended graph net (up to 20 controls) ran on
1,576 groups and reached 1e-3 mm on none.

Best production family per group: cylinder 1,629, B-spline 1,202, cone
1,194, torus 785, revolution 238, sphere 79, none inside the probe gate
106.

Per part: the median part has 6 unfitted groups inside its solids, the
largest 799. 12 parts have exactly one (8 far above tolerance, 4 near
misses). 19 parts have only near-miss or search-miss groups inside their
solids; those are the parts where a better seed, as in N-428 (#854), could
still turn the whole part.

## Comparison with dyn-127

dyn-127's 2,450 groups were 76.8% far above tolerance, 15.5% near misses,
5.4% search misses and 4 B-spline control-cap groups. These shards are
close on the first two and have almost no search misses (3 of 5,233). The
two censuses ran on different code (dyn-127 at the dyn-125 emitter, these
on `main @ 92c9366`), so this note does not say why the search misses
dropped.

## What this does not show

* No part was emitted or validated, so this note moves no metric.
* 5 parts (`49b5981a0a13`, `505a36f64a44`, `530674d3eb8b`,
  `8811e2f210dd`, `ae857334925e`) have no closed solid in the census
  (`n_solids = 0`), so none of their groups counts as inside a solid,
  although N-401 refused them for an unfitted face. The census closes
  shells with `planar_caps=False`, while the emitter can retry with planar
  caps; whether that explains these 5 is not measured here.
* The classes are dyn-127's, with its limits (see that note); a "far above
  tolerance" group may still be fittable by a family the ladder lacks.
