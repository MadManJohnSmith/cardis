# dyn-804: #60's display-route counts on today's Dev frame (N-630, 2026-12-13)

Issue [#910](https://github.com/MadManJohnSmith/catpart-parser/issues/910),
parent [#60](https://github.com/MadManJohnSmith/catpart-parser/issues/60).

#60's figures are from 2026-11-20, over the 279 no-mesh files of 1,442
parts (Dev and held-out together): the B-rep store located in 154 (140
DISPLAY + 14 BLANK), 77 files with `33 37` circles, 85 with `33 32` lines,
24 with `01 01` polyline lists (5 strips) and 4 with `33 38` conics. This
note measures the same table again with today's code, Dev only, on the 101
L2 failures of the dyn-129 census and on all 1,381 Dev parts.

**Result: today's no-mesh Dev population is exactly the 101 dyn-129 rows
(72 DISPLAY + 29 BLANK), and the curve carriers #60 counted are almost gone
from it.** 7 files carry `33 37` circles (18 records), 1 file carries `33 32`
lines, and no file carries a `01 01` list or a `33 38` conic. The store is
located in 63 files (53 DISPLAY + 10 BLANK).

Measurement only: no decoder, exporter, display, tolerance or metric
changed. Dev only; the population is filtered to `split=dev` before any file
is opened, and no held-out file was read (ADR-0005). These are local counts
on a cloud machine; they do not replace the owner's fitness run (ADR-0003).

## Frame

* Code: `main @ c450940`.
* Population: the manifest's 1,381 Dev rows with `kind=part`. All 1,381 are
  on the local corpus and every file's sha256 matches the manifest
  (`sha_ok=yes` on 1,381 rows), so no count here is on a partial corpus.
* The 101 rows: `l2_status=fail` in
  [`dyn-129-census.csv`](data/dyn-129-census.csv) (the pinned accepted run
  `20261212T020324Z-9a461f`, still the last accepted row of
  `fitness/history.jsonl`).
* Today's export agrees with that run on every Dev part: 1,280 `pass` rows
  are MESH, the 72 `empty-mesh` rows are DISPLAY, and the 29 store-error
  rows (19 `missing-geometry-store`, 10 `empty-geometry-store`) are BLANK.

## Definitions

#60's probe was never committed, so each count is restated here as shipped
code (`build_dyn804_n630_display_recount.py` module docstring):

* **open kind**: the shipped export seam with the `probe_open_rate.py`
  classifier (triangles > 0 is MESH; else points or segments in
  `no_surface_display` is DISPLAY; else BLANK). **No-mesh** = DISPLAY or
  BLANK.
* **store located**: `display._located_store_regions` finds a store body
  (the container-probing law the display route uses).
* **records**: walked by `curves.iter_curve_records` over
  `display._regions(data, ())`, the regions the display route walks.
  "Decoded" is the shipped decoder accepting the record
  (`decode_circle`, `decode_conic`); a `33 32` "segment" is a record
  `display._line` turns into a segment (both G2 laws, model-scale
  endpoints, non-zero length).
* **`01 01` lists**: `curves.scan_polyline_lists` over the same regions; a
  "strip" list holds at least one record with more than two references
  (the CRV-07 reading). The 2026-11-20 "(5 strips)" had no written
  definition; this is the closest shipped one.

## Table

Files carrying each family (record totals in brackets):

| Count | #60, 2026-11-20 (279 no-mesh, Dev + held-out) | 101 dyn-129 rows (= Dev no-mesh today) | All Dev (1,381) |
| --- | ---: | ---: | ---: |
| Files | 279 | 101 | 1,381 |
| MESH / DISPLAY / BLANK | 0 / 223 / 56 (a) | 0 / 72 / 29 | 1,280 / 72 / 29 |
| Store located | 154 (140 D + 14 B) | 63 (53 D + 10 B) | 1,256 (1,193 M + 53 D + 10 B) |
| `33 37` circles, decoded | 77 | 7 [18] | 986 [111,631] |
| `33 32` lines, any record | 85 | 1 [177,256] | 1,161 [506,103] |
| `33 32` lines, display segment | | 1 [7,818] | 736 [42,003] |
| `01 01` polyline lists | 24 | 0 [0] | 793 [1,595] |
| `01 01` lists with a strip | 5 | 0 [0] | 680 [1,301] |
| `33 38` conics, decoded | 4 | 0 [0] | 207 [15,480] |

(a) The "Before" column of
[`2026-11-20-t1-grid-relaxation-t2-display.md`](2026-11-20-t1-grid-relaxation-t2-display.md)
(223 + 56 = 279); #60 itself gives only the 279.

Raw `33 37` / `33 38` records before decoding: 7 [18] and 0 [0] files in
the 101; 988 [111,645] and 216 [15,503] on all Dev. Every `33 37` record in
the 101 has the 18-byte payload (18/18), and so do 111,621 of 111,645 on all
Dev, so the 2026-11-20 negative (no orientation field) still describes the
population.

On all Dev, 1,160 of the 1,161 `33 32` files, all 793 `01 01` files, all
216 `33 38` files and 981 of the 988 `33 37` files are MESH parts: the
families are common, but almost only where a mesh already exists.

## Where the remaining carriers are

* `33 37` (7 files, 18 circles, all DISPLAY `empty-mesh`): the structural
  profile parts `WT15x54` (3 copies), `WT18x179.5` (2), `W10x30` and
  `C10x15.3`. Each shows 2 to 43 points today; the circle centres are
  among them.
* `33 32` (1 file): `model/PalmDown5motors2.CATPart`, 177,256 records, of
  which 7,818 already pass the line law and are drawn as the 7,818 display
  segments it shows today.

## What this means for #60's remainder

* A circle orientation law (#911) can reach at most 7 no-mesh Dev files and
  18 circles today, against 77 files on 2026-11-20.
* A `01 01` polyline scanner on the display route (#900) has no no-mesh Dev
  file to act on: 0 of the 101 carry a list.
* `33 38` conics: 0 of the 101.
* Display segments do not move L2 (#60 thread, 2026-12-13).

The drop from 279 to 101 is the frame, not a detector change: #60 counted
Dev and held-out, and L2 Dev has since risen from 1,113 to 1,280, so most
of the old no-mesh parts are MESH today. This note does not attribute the
drop part by part; the 2026-11-20 per-file probe output is not in the
repository.

## Detector limits

* The record walker is a census walker: it does not discriminate store
  sections or which topology uses a record, and a `33 3X` byte pair behind
  a plausible header is counted (curves module docstring).
* `scan_polyline_lists` accepts a list by exact end-alignment on a wrapper;
  it does not decide what the references index.
* The "strip" and "store located" definitions are this note's restatement,
  not #60's unwritten probe; the 2026-11-20 column is copied from #60 and
  is not recomputed.

## Data

* [`dyn-804-display-files.csv`](data/dyn-804-display-files.csv): one row
  per Dev part (1,381), with the dyn-129 flag, the pinned report's L2 class,
  the open kind and every count above.
* [`dyn-804-display-summary.csv`](data/dyn-804-display-summary.csv): the
  table, per population (`dyn129-l2-fail`, `dev-no-mesh`, `dev-all`), with
  the per-open-kind splits and record totals.

## Commands

Local, 4-core cloud machine (not the Build VM), Dev corpus only, 2 worker
processes, about 12 minutes:

```
python scripts/triage/build_dyn804_n630_display_recount.py \
    --corpus-root <dev corpus root> --workers 2
python scripts/triage/build_dyn804_n630_display_recount.py --check
```

`--check` is corpus-free (registered in `scripts/triage/checks.toml`): it
checks that the per-file CSV holds the manifest's Dev parts in order, that
the dyn-129 flags are the census' 101 failures, that the L2 classes match
the pinned report, and rebuilds the summary from the per-file rows.
