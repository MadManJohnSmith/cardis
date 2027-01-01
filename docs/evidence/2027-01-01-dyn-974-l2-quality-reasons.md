---
sources:
  - docs/evidence/data/dyn-974-l2-quality-reasons.csv
---
# dyn-974: why each Dev part is not `quality` complete (2027-01-01)

Issue #798.

## Question

The results page publishes 556 of 1,381 Dev parts as L2 `quality` complete.
For each of the others: what keeps it from complete on today's `main`, and is
that gap proven to be permanent?

## Method and reproduce

`src/` is that of `main` `e814a16d`. Each Dev part whose file is here (1,319)
was exported and its `quality` block read. The other 62 files changed upstream
or are gone; their rows are copied from the accepted run
`20261226T015858Z-7b6820` and may be out of date. No held-out file was read.
This is not a fitness run, and no published figure moves.

```sh
PYTHONPATH=src python scripts/triage/build_dyn974_l2_quality_reasons.py --measure <corpus-root>
python scripts/triage/build_dyn974_l2_quality_reasons.py --check
```

## Result

<!-- dyn-974:table:begin -->
| class | measured here | not fetched, from the accepted run | all |
|---|---:|---:|---:|
| complete | 609 | 7 | 616 |
| inferred welds only | 641 | 54 | 695 |
| declined geometry and inferred welds | 45 | 0 | 45 |
| declined geometry only | 2 | 0 | 2 |
| no mesh (an L2 failure) | 22 | 1 | 23 |
| **total** | **1319** | **62** | **1381** |

Declined classes on the measured parts (a part can have several):

| warning class | parts |
|---|---:|
| `extended-header-triangles-declined` | 25 |
| `extended-header-geometry-declined` | 19 |
| `primary-loop-manifold-skip` | 15 |
| `curve-entry-loops-unexported` | 14 |
| `curve-entry-triangles-declined` | 7 |
| `composite-reps-unexported` | 2 |
| `composite-relaxed-loops-declined` | 1 |
| `route-records-refused` | 1 |

Welded loops on the measured parts: 331949.
<!-- dyn-974:table:end -->

The per-part rows, with the count of each declined class, are in the CSV.

## What is proven, and what is not

- **Measured:** which parts are not complete, and which warning classes the
  exporter raised on each.
- **Inferred welds (`dup-pin`):** by the exporter's own rule, these loops name
  skip slots whose coordinates it does not read, and it welds each to the
  previous written vertex. That is the reason these parts are not complete.
- **Not proven:** that those coordinates cannot be read. The question (U4, the
  curve records) is open since the
  [curve-entry analysis](2026-11-12-curve-entry-analysis.md). So the welds are
  **open work, not a proven negative**: this note does not close the gap.
- **Declined geometry:** each class names what the exporter refused to emit.
  This note does not show that any of those refusals is unavoidable.

## Reopen criterion (ADR-0008)

A change to the exporter or to its `quality` block makes the measured rows
stale; a decoder for the curve-entry coordinates would change most of them.

## Sources

- `manifests/corpus-manifest.csv`
- `fitness/reports/20261226T015858Z-7b6820.json`
- `docs/results.md`, "What an L2 pass means"
