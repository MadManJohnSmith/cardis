---
sources:
  - docs/evidence/data/dyn-922-declared-records.csv
  - docs/evidence/data/dyn-922-no-closed-shell.csv
---

# dyn-922: the file says how many facet records it has, and some never reached the mesh (2026-12-23)

Issue #1241 (child of #845).

## Question

In the joined run of 2026-12-22 (#1175), 122 Dev parts ended in
`no-closed-shell`. Does the file hold the faces that close them, or is the
surface open in the file?

## Two causes, and two rules

**1. Records that no reader took.** The readers of `composite.py` look for the
header of a record, and take a reading that ends on another header. They left
out:

- triangle lists with one-byte references (`0x49`),
- headers whose first count takes more than one byte (`01 47 ff`),
- counts of two bytes each (`0x4c`),
- records whose references hold a false header.

The file says how many records there are. `02 0a` and the count, a byte or `ff`
and four bytes, stand before the first record, and the records follow one
another. `_records_declared` uses that: when the readers leave bytes before,
between or after their records, those bytes have to be the missing records, as
many as the count asks for, and in one way only. If not, nothing changes. What
the readers took before stays as it was.

**2. A sliver that two curved faces share.** Each face has its own triangles.
Three points of the arc between two faces can make a flat triangle in both, seen
from one side in one face and from the other side in the other. Together they
put four uses on the chord, and the second face was refused as a whole.
`_without_shared_folds` takes the two slivers out, because they are a fold with
nothing inside, and the faces then meet along the chord. It asks for the
opposite winding, for a record with no stored normal (a flat face drawn on both
sides keeps its two sides), and for the rest of the face to fit.

No tolerance changes, and the Rust port has the same rules.

## Method and reproduce

`scripts/triage/dyn922_open_shells.py` exports each Dev part with and without the
two rules, and counts in how many stores the records are as many as the file
declares. It gives each of the 122 parts one reason, from the columns beside it.

```sh
python scripts/triage/dyn922_open_shells.py --corpus-root <corpus>
python scripts/triage/dyn922_open_shells.py --check
```

The run had 1,319 of the 1,381 Dev parts. The other 62 are `missing`: their
public source no longer serves the bytes that the manifest names.

## Result

**The count is right.** Of the 2,168 stores with records, 2,162 have a count
where the rule expects it. Before, 2,054 stores had as many records as the count
says, and now 2,158 have.

**44 parts change, and 23 of them now have no open edge.** The rules read 813
more records, and join faces in two parts. No part loses triangles, and no edge
gets a third use. Some of the 44 were already exact STEP, like `5445c9f48221`
and `90c36006ccb8`: planar caps stood in the place of the missing faces, and now
the faces are the ones of the file.

One part gains open edges: `c56ec82ab9b4` had no open edge, and now it has 8.
Its two new records are two loose rectangles that touch nothing.

The 122 parts, by reason:

| Reason | Parts |
|---|---:|
| `no-surface`: the file has no surface to show | 55 |
| `open-in-file`: every record is read and placed, and the surface is open | 23 |
| `flat-sheet`: every open component lies in one plane | 16 |
| `no-facet-record`: the mesh comes from another record | 12 |
| `closed-now`: closed with these two rules | 8 |
| `record-left-out`: a record or a loop still does not fit | 6 |
| `not-measured`: the part is not public any more | 2 |

With the official runner and OCCT, on the 44 parts, three of the eight are exact
STEP on their own: `137b897fc0c2`, `f95e2dd32c28` and `75e35973cad8`. The other
five close and stop at the next step, a surface that no fit or record gives.

## What this does not show

- `open-in-file` is about the facets. It does not say that the solid of the part
  is open: its B-rep can be in another record, as #1232 found.
- The six parts in `record-left-out` have loops that push an edge past two uses,
  or that are off the plane of their normal. In `d7050095fb35` a stored point of
  the loop is 0.035 mm off that plane, and the loop is the missing cap.
- Four stores with a count still have another number of records:
  `03c6788852ef`, `086a4effaab7`, `aed33a663178` and `c49381c2f038`.

Reopen this if a part in `open-in-file` shows a closed shell in its B-rep.
