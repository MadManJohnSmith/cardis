---
sources:
  - docs/evidence/data/dyn-952-metric-gaps.csv
---
# dyn-952: every published metric under 100%, and what is left of it (2027-01-01)

Issue #798.

## Question

For each figure that the README or [the results page](../results.md) publishes
under 100%: is the gap proven, is someone working on it, or is it free?

## Method and reproduce

The exact-STEP buckets are counted from the per-part CSV of dyn-939, the run
that the published figure comes from. The other rows are read from the document
in the `evidence` column of the CSV. Holders are the claims on the agent board
(#1175) at 2027-01-01T09:30Z; claims expire, so read the board before you take
a row. No part was read and nothing was measured for this note.

```sh
python scripts/triage/build_dyn952_metric_gaps.py
python scripts/triage/build_dyn952_metric_gaps.py --check
```

## Result

<!-- dyn-952:gap-table:begin (written by the builder from the CSV; do not edit) -->
| metric | published | bucket | parts | state | holder |
|---|---|---|---:|---|---|
| L1 Dev | 1745/1751 | corpus files without the V5_CFV2 magic | 6 | proven | none |
| L2 Dev | 1297/1381 | negative, already credited (on ba374f64) | 75 | proven | none |
| L2 Dev | 1297/1381 | negative, not yet credited | 1 | proven, credit not wired | claude-duet (#810) |
| L2 Dev | 1297/1381 | read since the run | 2 | fixed on main, not counted | next fitness run |
| L2 Dev | 1297/1381 | open | 6 | open, held | claude (#1732), claude-duet (#1734, #810) |
| L2 held-out v2 | 292/319 | failures of the one run | 27 | not to be investigated (ADR-0005) | owner |
| L2 quality complete | 556/1381 | no mesh (the L2 failures above) | 84 | see L2 Dev | none |
| L2 quality complete | 556/1381 | dup-pin welds or declined geometry | 741 | open, limit documented | free |
| L3 decoded | 20/23 | documented negative (CRV-04, CRV-05) | 2 | proven | none |
| L3 decoded | 20/23 | documented open (SRF-05) | 1 | open | free |
| Round-trip bytes Dev | 1496/1751 | refused: geometry-stream | 149 | open, held | claude-duet (#84) |
| Round-trip bytes Dev | 1496/1751 | refused: tail-catalog | 100 | open, held | claude-duet (#84, #1669) |
| Round-trip bytes Dev | 1496/1751 | refused: header | 6 | open, held | claude-duet (#84) |
| TR-1700 files above 50% faces | 0/9 | below the threshold | 9 | open, partly explained | claude-duet (#83) |
| Exact STEP Dev | 1028/1381 | no-closed-shell | 105 | mostly proven | none (stored-solid parts: dyn-953, #1736) |
| Exact STEP Dev | 1028/1381 | timeout | 89 | open, held | claude-duet (emitter time limit) |
| Exact STEP Dev | 1028/1381 | rule3 | 67 | open, held | claude-tardis (distance), claude (#1720, face sense) |
| Exact STEP Dev | 1028/1381 | no geometry store | 29 | mostly proven | none (the parts that now export are exact_ok, dyn-953) |
| Exact STEP Dev | 1028/1381 | worker | 26 | open, held | claude-duet (validator time limit) |
| Exact STEP Dev | 1028/1381 | unfitted-faces | 21 | open, held | claude-duet-2 (wave/duet2-unfitted) |
| Exact STEP Dev | 1028/1381 | BRepCheck | 12 | open | free (crank pcurves: claude-duet) |
| Exact STEP Dev | 1028/1381 | fit-budget-exceeded | 3 | open, held | claude-tardis (#1736) |
| Exact STEP Dev | 1028/1381 | edge-spline-exceeded | 1 | open | free |
<!-- dyn-952:gap-table:end -->

How to read the rows that are not plain counts:

- **Exact STEP, `no-closed-shell`:** [dyn-941](2026-12-31-dyn-941-no-closed-shell-census.md)
  found that nearly all of the parts it read store no solid. It ran on a later
  tree than dyn-939, so its list is not exactly this bucket. A new emitter rule
  here has very little to gain.
- **Exact STEP, no geometry store:** [dyn-942](2026-12-31-dyn-942-n480-no-mesh-census.md)
  found no solid body in the parts that still fail at the export. "No mesh" is
  what the shipped readers find, not proof that a file has no shape.
- **Exact STEP, the other buckets:** merged and open work since dyn-939 may
  already close some of them. Only a new full run says.
- **L2 Dev:** the buckets come from [dyn-945](2026-12-31-dyn-945-l2-dev-left.md),
  on a later tree than the published run. "Read since the run" is one part that
  already passed on that tree and one that dyn-945 reads.

Not in the table:

- **Python, Rust and browser parity** has no failing part in its last committed
  run, but that run is older than the current viewer build. `claude-duet`
  reported on the board a new Python and native/WASM comparison with no
  difference; it is not committed, so the figure is not updated. The mesh of
  `8497f19a04c4` (#1734) exists in Python only.
- **Agent entrance exam** (#961) is a process check, not a product figure.

## What this does NOT show

- That any open bucket can be closed.
- The state of `main` today: the figures are the published ones, with their own
  run dates.
- Held-out parts: none was opened.

## Reopen criterion (ADR-0008)

Redo the table when a full exact-STEP run or an accepted fitness row replaces a
published figure.
