---
sources:
  - docs/evidence/data/dyn-981-dup-pin-oracle-dev.csv
  - docs/evidence/data/dyn-981-dup-pin-oracle-dev-parts.csv
---
# dyn-981: the dup-pin oracle over the welded Dev parts (2027-01-01)

Issue #798.

## Question

Of the welded (`dup-pin`) loops, which fail an independent check and which
cannot be checked? The [oracle](2026-11-29-dup-pin-oracle.md) had only a
[partial corpus run](2026-11-29-dup-pin-oracle-r11-partial.md).

## Method and reproduce

`src/` is that of `main` `e35e79ac`. The parts are the Dev rows that
[dyn-974](2027-01-01-dyn-974-l2-quality-reasons.md) measured with at least one
welded loop, downloaded and matched by sha256. `scripts/triage/dup_pin_oracle.py`
ran once per part with a 900 s limit [derived: run limit]. A pin is *rejected*
when the written neighbours in the loop lie on boundary curves and the welded
point lies on none of them; it is *undecided* when no neighbour lies on any.

```sh
python scripts/triage/dup_pin_oracle.py --out-dir <dir>/<sha12> <part>
python scripts/triage/collect_dyn981_dup_pin_oracle.py --runs <dir>
python scripts/triage/build_dyn981_dup_pin_oracle_dev.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-981:result-table:begin (written by the builder from the CSV; do not edit) -->
| measure | value |
|---|---|
| parts | 686 |
| parts finished | 685 |
| parts with a rejected pin | 574 |
| parts with no decidable pin | 48 |
| loops | 254634 |
| battery_supported | 254626 |
| summary_dup_pin_loops | 254473 |
| curve_records | 117660 |
| skips_verified | 34770 |
| skips_corner | 44363 |
| skips_violated | 183276 |
| skips_undecided | 643400 |
| slots_consistent | 38952 |
| slots_conflict | 3043 |
| slots_violated | 122383 |
| slots_undecided | 448734 |
| loops_verified | 12772 |
| loops_partial | 20711 |
| loops_violated | 72382 |
| loops_undecided | 148769 |
| loops_unpinnable | 0 |
| pins with a verdict either way | 262409 |
| pins | 905809 |
<!-- dyn-981:result-table:end -->

685 of 686 parts finished. By loop: 72382 have at least one rejected pin, 148769
cannot be checked, 12772 are verified and 20711 are partly checked, out of
254634.

By pin: 643400 of 905809 are undecided. Of the 262409 that get a verdict either
way, 183276 are rejected (70% [derived: 183276 / 262409]). The partial run saw a
similar share on its smaller slice.

So the weld is not confirmed by this check. Where the check can say anything, it
more often says the welded point is off the face's boundary curves.

## What this does NOT show

- A rejection is the oracle's verdict, not a measured wrong coordinate: a skip
  slot has no words in the file. Its limits are in section 2 of the oracle note
  (spherical shell for circles, foreign records). No rejected pin was inspected
  by hand here.
- One part (`13bb5c0c4961`) did not finish within the limit and is not in the
  sums. Dev parts that dyn-974 could not fetch are not in the list.
- On 14 finished parts the battery-supported count differs from the exporter's
  `dup_pin_loops`; the oracle note names manifold-guard refusals for that, and
  this run did not check it.
- The weld, the `quality` block and the published figures are unchanged.

## Reopen criterion (ADR-0008)

A decoder that reads the skip coordinates, or a hand inspection showing that
rejected pins are right, would change the reading of the rejections.

## Sources

- `docs/evidence/data/dyn-981-dup-pin-oracle-dev.csv` (generated)
- `docs/evidence/data/dyn-981-dup-pin-oracle-dev-parts.csv` (generated)
- `scripts/triage/collect_dyn981_dup_pin_oracle.py`
- `scripts/triage/dup_pin_oracle.py`
- `scripts/triage/build_dyn981_dup_pin_oracle_dev.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
