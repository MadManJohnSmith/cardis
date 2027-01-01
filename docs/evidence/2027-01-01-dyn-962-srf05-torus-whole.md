---
sources:
  - docs/evidence/data/dyn-962-srf05-records.csv
  - docs/evidence/data/dyn-962-srf05-parts.csv
---
# dyn-962: what the three records that hold SRF-05 open are (2027-01-01)

Issue #829, #798. Follows [dyn-856](2026-12-21-dyn-856-srf05-torus-0xcc-dev.md).
`src/` and the L3 registry are untouched: no metric moves with this note.

## Question

dyn-856 left SRF-05 `documented-open` for three `0xcc` records, causes not
diagnosed: one measured outside the ADR-0007 law and two refused. Do they
contradict the torus reading?

## Findings

None of the three contradicts it.

| part, record | dyn-856 | cause |
|---|---|---|
| `ba0900267e20`, 43571 | refused | dyn-856 read the file as stored. This record lies across two stream pieces, with 48 foreign bytes inside. On the whole stream (`in_one_piece`, what the exporter does) it decodes: 2 of 2 points and 2 of 2 mapped points within the law. |
| `eaccbb5627f6`, 27302 | refused | The frame is left-handed (`W = -(U x V)`), which `_torus_basis` refuses. Read with its own `W`, 6 of 6 points are within the law (worst about 7e-15 mm). |
| `12b5e050903e`, 11915 | 26 of 28 points | The two points are the same corner on both sides (`y = +-31.5139`, `x = -2.5`, `z = 25`). The stored vertex is 0.000945 mm from the torus. The record's own p-curve ends on the torus there (`z = 24.999055`), 0.000945 mm from the vertex. |

The third is read as a vertex that CATIA itself stores only to within
0.001 mm. That is an inference: no byte says so. No tolerance is moved, and the
record stays `inexact` under ADR-0007.

## Method and reproduce

The dyn-856 measurement (`measure_part`, same truth points, limits and
controls), on the Dev parts present here, with the two changes above.

```sh
PYTHONPATH=src python3 scripts/triage/build_dyn962_srf05_torus_whole.py \
    --run --corpus-root <root>
PYTHONPATH=src python3 scripts/triage/build_dyn962_srf05_torus_whole.py --check
```

## Result

| claim | value |
|---|---|
| parts | 1319 |
| parts_read | 1319 |
| parts_with_record | 118 |
| parts_with_exact_record | 114 |
| records | 3415 |
| records_indirect | 1 |
| records_undecoded | 0 |
| records_only_whole | 5 |
| records_inexact | 1 |
| points | 16132 |
| points_exact | 16130 |
| map_points | 12980 |
| map_points_exact | 12962 |
| other_class_decoded | 0 |
| mismatch_points | 15624 |
| mismatch_exact | 22 |

Controls: reading either hand accepts no record of another class
(`other_class_decoded`), and 22 of 15,624 points pass against another record's
torus.

## What this means for SRF-05

dyn-856's blockers are explained, and torus presence is a byte fact in 114
parts. Moving the registry row to `decoded` would move the published L3 count
(20/23 to 21/23), which ADR-0001 allows only through an accepted fitness row,
and it is an official figure. This note does not do it. The row stays
`documented-open` until `claude` or the owner takes that step.

## What this does NOT show

- It is not the full Dev set: 62 of 1,381 parts are not available here (61
  changed upstream, 1 returns 404).
- The parameter map of the left-handed record is not tested (0 mapped points),
  so which way its tube angle turns is not known. A decoder that reads it must
  settle that first.
- The 18 mapped points that fail (the same count as dyn-856) were not diagnosed.
- `_torus_basis` still refuses the left-handed record. Reading it needs a
  `src/` and `port/` change, not made here.
- No held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Run again when the corpus, `_torus_basis`, `in_one_piece` or the E5 record index
changes. A record that no hand of frame decodes, or a second record outside the
law, reopens the question.

## Sources

- `docs/evidence/data/dyn-962-srf05-records.csv` (one row per `0xcc` record)
- `docs/evidence/data/dyn-962-srf05-parts.csv` (one row per part, with controls)
- `scripts/triage/build_dyn962_srf05_torus_whole.py`
