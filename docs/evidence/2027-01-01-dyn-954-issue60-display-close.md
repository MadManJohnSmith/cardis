---
sources:
  - docs/evidence/data/dyn-954-issue60-display.csv
---
# dyn-954: #60 item 2 (circles as segments) closes as a negative (2027-01-01)

Issue [#60](https://github.com/MadManJohnSmith/cardis/issues/60). Acceptance
items 1, 3 and 4 landed in `33597e3`. Item 2 ("at least the 77 circle-bearing
files emit real segments") stayed open.

**Result: item 2 cannot be met under the display law, and no code changes.**

* A `33 37` record holds a centre and a radius: no normal and no trim
  (`src/catpart/brep/curves.py`).
* No store-only rule gives the normal reliably: measured in
  [dyn-816](2026-12-14-dyn-816-n631-circle-orientation.md) (the proposed
  cylinder-pair law is right on 63.9% of the circles owned by a decoded plane;
  the best restricted rule is still wrong about one time in ten and answers
  for a fifth of them).
* On the parts that still need it, there is nothing to check a plane against
  either: none of their 18 circles has a displayed point on it (table below).

The 77 files of 2026-11-20 counted Dev and held-out before L2 rose; today
7 Dev files without a mesh hold a circle, all structural profiles (`WT`, `W`
and `C` sections). That their circles are fillet arcs, so that a full circle
would draw geometry the part does not have, is an inference from their
positions, not a measurement.

Decision (taken under the owner's 2026-12-31 instruction to decide and record
it): keep the law in `display.py` (a circle contributes its centre, never a
guessed polyline), and close #60.

## Result: today's counts (Dev only)

Population: the 101 parts without a mesh in
[dyn-804](2026-12-13-dyn-804-n630-display-recount.md), `main` `32371e9a`.
One is not measured: its upstream file no longer matches the manifest.

| Count | Value |
| --- | ---: |
| No-mesh Dev parts in dyn-804 | 101 |
| of them on disk with the manifest's sha256 | 100 |
| meshed today | 19 |
| still without a mesh | 81 |
| of those, DISPLAY / BLANK | 54 / 27 |
| files [records] with a `33 37` circle | 7 [18] |
| files [circles] with a displayed point on the circle | 0 [0] |
| files [records] with a `33 32` line | 0 [0] |
| files [segments] already drawn from `33 32` | 0 [0] |
| files [records] with a `33 38` conic | 0 [0] |
| files [lists] with a `01 01` polyline list | 0 [0] |

`33 32` lines, `33 38` conics and `01 01` lists have no file left to act on
here, so the other levers #60 named are empty too.

## Reproduce

```sh
python scripts/triage/build_dyn954_issue60_display_close.py --corpus-root <dir containing corpus/>
python scripts/triage/build_dyn954_issue60_display_close.py --check
```

Data: [`dyn-954-issue60-display.csv`](data/dyn-954-issue60-display.csv).

## What this does NOT show

Anything on held-out parts (never opened, ADR-0005), on the part that changed
upstream, or on parts that never were in dyn-804's no-mesh set. No L1, L2, L3
or exact-STEP figure moves: display segments are not a mesh.

## Reopen when (ADR-0008)

A newly decoded field links a circle record to its plane or face, or a store
rule gives the normal with a precision the owner accepts for drawing.
