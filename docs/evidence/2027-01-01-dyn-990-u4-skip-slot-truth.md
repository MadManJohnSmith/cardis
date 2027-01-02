---
sources:
  - docs/evidence/data/dyn-990-u4-skip-slot-truth.csv
  - docs/evidence/data/dyn-990-u4-twin-positions.csv
  - docs/evidence/data/dyn-990-u4-encoding-parts.csv
  - docs/evidence/data/dyn-981-dup-pin-oracle-dev.csv
  - docs/evidence/data/dyn-974-l2-quality-reasons.csv
---
# dyn-990: the curve-entry (U4) coordinates, checked against data the file itself writes (2027-01-01)

Issue #798.

## Question

A skip slot of the composite point region (a "curve entry", U4) stores no
coordinates. The exporter gives it the point written just before it and calls
those loops inferred (`dup-pin`). Is that the coordinate the file means? Yes
needs agreement with points the file writes out, reached without assuming the
rule. [dyn-981](2027-01-01-dyn-981-dup-pin-oracle-dev.md) found the opposite
sign: its oracle rejected most of the pins it could decide.

## Method and reproduce

Dev parts only. Two tests, both in `scripts/triage/u4_skip_slot_truth.py`:

1. **Encoding.** Every point region is decoded. A written point stores its
   coordinates from the first one that changed. For each write after another,
   is that first stored word different from the previous point's?
2. **Twins.** Two stores are twins when their facet records have the same
   markers, loop counts and loop lengths, and every loop position written in
   both holds the same point after one translation [derived: at least 8 shared
   positions and 6 distinct points; tolerance twice the larger of 2e-3 mm and
   3e-7 of the coordinate]. Where one skips a position and the other writes it,
   the written point is the skip's coordinate. The selection never looks at
   those positions.

```sh
PYTHONPATH=src python scripts/triage/u4_skip_slot_truth.py <corpus-root>
python scripts/triage/build_dyn990_u4_skip_slot_truth.py --check
```

The tolerance only allows for the f32 rounding of a translated copy; no export
tolerance changes.

## Result

<!-- dyn-990:result-table:begin (written by the builder from the CSV; do not edit) -->
| measure | value |
|---|---|
| Dev parts read | 1381 |
| distinct point regions | 1982 |
| points written after another point | 3515557 |
| of them repeating their first stored word | 0 |
| skip slots | 771969 |
| skip slots with no point before them | 3 |
| twin loop positions (skipped in one store, written in its twin) | 833 |
| distinct skip slots among them | 814 |
| parts with such a position | 36 |
| positions with a twin in another part | 386 |
| previous written point matches every twin | 833 |
| next written point matches every twin | 10 |
| point before the previous matches every twin | 12 |
| positions in triangle strips (0x42, 0x4a) | 745 |
| positions in records with no stored normal | 830 |
| dup-pin oracle decides | 417 |
| of them it rejects the confirmed point | 192 |
<!-- dyn-990:result-table:end -->

**U4 is decoded: a skip slot is the previous point repeated.**

- The writer never stores a word it could inherit: no write repeats its first
  stored word. A point equal to its predecessor therefore has one shortest
  form, zero words, which is the skip.
- Where a twin writes the skipped position out, the previous written point is
  that point in every case. The neighbouring candidates match only where two
  points coincide [derived: reading of the `next_ok` and `prev2_ok` rows].
- These positions are mostly in triangle strips with no stored normal, which the
  planarity battery could not test.

**The dup-pin oracle is wrong on these records.** It rejects points the twins
confirm. It assumes that the neighbours of a position in a loop lie on the same
boundary curve; in a triangle strip they alternate between two rails
[derived: strip triangle order], so the assumption does not hold there. This is
the likely cause, not a measured one. The dyn-981 rejections are therefore not
evidence of wrong welded coordinates.

## What this changes

- **Mesh:** nothing. The exporter already emits the previous point.
- **`quality` block and published figures:** not changed. Counting welded loops
  as decoded instead of inferred would move parts into `complete`: the
  [dyn-974](2027-01-01-dyn-974-l2-quality-reasons.md) table lists those that
  welds alone hold back. That is an owner decision.
- **Still declined:** loops the exporter refuses under its manifold guard
  (`curve-entry-loops-unexported`, `curve-entry-triangles-declined`) are a
  topology question, not a coordinate one.

## What this does NOT show

- The twin test reaches a small share of the welded loops, in a subset of the
  parts. The rest rests on the encoding test, which covers every region decoded
  here but not regions that fail to decode.
- The few skips with no point before them are not covered: the exporter leaves
  their loops out. Reading them as the decoder's starting point (the origin) is
  untested.
- Held-out files were not read. No fitness run was made.
- That the oracle fails because of the strip order is an inference.

## Reopen criterion (ADR-0008)

A region with a write that repeats its first stored word, or a twin pair whose
written point differs from the previous written point, would reopen the law.
Rerunning the measurement on more parts produces either.

## Sources

- `docs/evidence/data/dyn-990-u4-skip-slot-truth.csv` (generated)
- `docs/evidence/data/dyn-990-u4-twin-positions.csv` (generated)
- `docs/evidence/data/dyn-990-u4-encoding-parts.csv` (generated)
- `scripts/triage/u4_skip_slot_truth.py`
- `scripts/triage/build_dyn990_u4_skip_slot_truth.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
