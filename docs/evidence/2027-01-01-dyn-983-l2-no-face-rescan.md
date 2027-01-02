---
sources:
  - docs/evidence/data/dyn-983-l2-no-face-scan.csv
  - docs/evidence/data/dyn-948-l2-no-face-census.csv
---
# dyn-983: the dyn-948 verdicts read again with committed scanners (2027-01-01)

Issue #798, after [dyn-972](2027-01-01-dyn-972-published-metrics.md), which
reported that the scripts behind
[dyn-948](2027-01-01-dyn-948-l2-no-face-census.md) were never committed. They
were not found, so these are new scanners, not the old ones. Base
`main @ cb0cb0a9`. Dev only.

## Question

Can each of the 77 per-part verdicts be computed again by committed code?

## Method and reproduce

```sh
PYTHONPATH=src python scripts/triage/scan_dyn983_l2_no_face.py --corpus-root <dir>          # needs Dev
PYTHONPATH=src python scripts/triage/scan_dyn983_l2_no_face.py --corpus-root <dir> --check
python scripts/triage/build_dyn983_l2_no_face.py --check                                    # CI
```

Only the sha12 list comes from dyn-948. Each file is read with the three
committed record readers (E5, length-framed, early chain), keeping the one that
finds the most faces. A face is not a model face when it is a plane with four
straight p-curves and edges that are all at least 2e6 mm long (reference
plane), or all 1e5 or 1e6 mm long, three to a system (axis square). Anything
else, and any face that does not read, counts as a model face. The exporter is
run too, and zlib blocks are searched for record marks.

## Result

**The statement that matters reproduces.** 76 [derived: 72 + 4] of the 77 parts hold no model
face: 72 CATIA files whose face records are all reference planes or axis
squares, and 4 files that are not CATIA files. The other one, `8497f19a04c4`,
holds a solid, as dyn-948 says. No zlib block with a record mark was found.

**The split into five verdicts does not reproduce for 28 parts.**

<!-- dyn-983:match:begin (written by the builder; do not edit) -->
| dyn-948 verdict | this scan | parts |
|---|---|---:|
| model solid | model solid | 1 |
| not a CATIA file | not a CATIA file | 4 |
| points or curves, with reference planes | points or curves, with reference planes | 24 |
| points or curves, with reference planes | unused construction surfaces only | 3 |
| reference planes only | points or curves, with reference planes | 25 |
| reference planes only | reference planes only | 16 |
| unused construction surfaces only | unused construction surfaces only | 4 |
| **all** | | 77 |
<!-- dyn-983:match:end -->

One rule is applied to all parts here: unused extrusion or revolution supports
give "unused construction surfaces only"; else any stored wire or point gives
"points or curves"; else "reference planes only". Under it:

- 25 parts that dyn-948 calls "reference planes only" store a wire or a point.
  dyn-948's own evidence text counts those points and wires in most of them.
- 3 parts that dyn-948 calls "points or curves" have two unused extrusion
  supports, which its evidence text also reports, and that it classed as
  "unused construction surfaces only" in 4 other parts.

No rule was found that gives dyn-948's split, so its two labels appear to have
been assigned by different rules in different batches (an inference).

<!-- dyn-983:differ:begin (written by the builder; do not edit) -->
| sha12 | dyn-948 | this scan | wires | points | unused sweeps |
|---|---|---|---:|---:|---:|
| `00198dd9de8c` | reference planes only | points or curves, with reference planes | 4 | 0 | 0 |
| `01bd888df54c` | reference planes only | points or curves, with reference planes | 3 | 3 | 0 |
| `05fe6c233d50` | points or curves, with reference planes | unused construction surfaces only | 6 | 9 | 2 |
| `15930c8204f1` | reference planes only | points or curves, with reference planes | 9 | 3 | 0 |
| `17aee4b024b1` | reference planes only | points or curves, with reference planes | 2 | 2 | 0 |
| `1cb43c32e512` | reference planes only | points or curves, with reference planes | 1 | 1 | 0 |
| `208612794397` | reference planes only | points or curves, with reference planes | 1 | 3 | 0 |
| `258b2f1b47a8` | reference planes only | points or curves, with reference planes | 2 | 1 | 0 |
| `2d2548d77191` | reference planes only | points or curves, with reference planes | 2 | 2 | 0 |
| `2fb90153f6db` | reference planes only | points or curves, with reference planes | 1 | 2 | 0 |
| `2ffd6590fa1d` | reference planes only | points or curves, with reference planes | 3 | 2 | 0 |
| `396483c4a9f7` | reference planes only | points or curves, with reference planes | 0 | 2 | 0 |
| `3ae4e86ff118` | reference planes only | points or curves, with reference planes | 2 | 2 | 0 |
| `3b9452edecb4` | reference planes only | points or curves, with reference planes | 3 | 3 | 0 |
| `3e1d955acc86` | reference planes only | points or curves, with reference planes | 0 | 1 | 0 |
| `4302e0c5b1bc` | reference planes only | points or curves, with reference planes | 0 | 1 | 0 |
| `471bd72ce5bf` | reference planes only | points or curves, with reference planes | 0 | 1 | 0 |
| `498edddda534` | reference planes only | points or curves, with reference planes | 1 | 3 | 0 |
| `4e8feabe34c9` | reference planes only | points or curves, with reference planes | 5 | 1 | 0 |
| `51ea9ac1fe6b` | reference planes only | points or curves, with reference planes | 3 | 3 | 0 |
| `599fff1393e6` | reference planes only | points or curves, with reference planes | 1 | 2 | 0 |
| `61765d51d3d7` | reference planes only | points or curves, with reference planes | 2 | 2 | 0 |
| `94c525cd7c08` | reference planes only | points or curves, with reference planes | 2 | 1 | 0 |
| `989d1329852d` | reference planes only | points or curves, with reference planes | 4 | 4 | 0 |
| `b1f88de57714` | reference planes only | points or curves, with reference planes | 4 | 4 | 0 |
| `c207374d6def` | points or curves, with reference planes | unused construction surfaces only | 6 | 11 | 2 |
| `e7bc62593f30` | reference planes only | points or curves, with reference planes | 2 | 2 | 0 |
| `fab1f40d1070` | points or curves, with reference planes | unused construction surfaces only | 2 | 1 | 2 |
<!-- dyn-983:differ:end -->

## Figures that should change (not changed here)

- dyn-948's verdict table: 41 / 27 / 4 becomes 16 / 49 / 7. "not a CATIA file"
  (4) and "model solid" (1) stand.
- No published figure depends on the split: dyn-972 uses only "no model face".

## What this does NOT show

- These scanners share their readers with the exporter. A surface in an
  encoding that no reader knows (the `CGMGeom` blocks that are not decoded
  field by field) would be missed here as it was in dyn-948.
- A model face that is a square of exactly 1e5 or 1e6 mm, three of them, would
  be taken for an axis system.
- The dyn-948 evidence strings (byte offsets, catalog tiling, preview images,
  feature tree) were not checked one by one.
- Point and wire counts differ from dyn-948's text on some parts; only their
  presence is used. Held-out parts: none was opened.

## Reopen criterion (ADR-0008)

A record reader that finds, in one of these files, a face that is not a
reference plane or an axis square.
