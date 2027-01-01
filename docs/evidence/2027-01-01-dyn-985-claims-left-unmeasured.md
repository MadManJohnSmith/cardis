---
sources:
  - docs/evidence/data/dyn-985-format-claim-rates.csv
  - docs/evidence/data/dyn-985-format-claim-outcomes.csv
---
# dyn-985: the claims dyn-984 did not measure, on Dev (2027-01-01)

Issue #798, after [dyn-984](2027-01-01-dyn-984-format-claims.md). That note
left 10 candidate or open format claims `not-checked` and 13 `no-oracle` (they
ask what bytes mean). This note measures the 10 and tests, for each of the 13,
whether the files alone can decide it. Dev only. No page of `docs/format/` was
relabelled and no published figure changes.

## Method and reproduce

```sh
PYTHONPATH=src python scripts/triage/scan_dyn985_format_claims.py --corpus-root <dir>          # needs Dev, about 2 minutes on 4 processes
PYTHONPATH=src python scripts/triage/scan_dyn985_format_claims.py --corpus-root <dir> --check
python scripts/triage/build_dyn985_format_claims.py --check                                    # CI
```

The scanner runs the committed decoders' own per-file functions. The bar is the
one of `docs/format/README.md`: at least 0.98, or no exception on the scope.

Outcomes: `meets-bar`; `below-bar` (measured, under the bar); `in-part` (part
of the row is decided, the rest named); `no-oracle` (the explanation tested
fails, or the bytes do not vary; the reason says which). A failed test rules out
that one explanation, not every explanation: only `041803` is proven
undecidable from Dev.

## Result

Of the 10 unchecked claims, 3 meet the bar, 1 is decided in part and 6 are
under it. Of the 13 meaning claims, the `ts8` one is decided, `UT-tail-var8` is
half decided, and `041803` cannot be decided from Dev. The two tables below give
every row.

## The 10 claims that were not checked

<!-- dyn-985:unchecked:begin (written by the builder; do not edit) -->
| page | claim | outcome | reason |
|---|---|---|---|
| container-table.md | (field sketch) | below-bar | Rows located by d4: the five constants and d7 == d6 hold together in 0.974 of rows. d0, d2, d9 pass alone; d1, d3, d7 do not. |
| geometry.md | GE-F8-composite (F8) | below-bar | Both shares are under 0.98. The numbering the row calls open is GE-M1. |
| geometry.md | GE-N2N3-countlaw | below-bar | Largest-node reading: size >= max ref + 1 and size == max ref + 1 are both under 0.98. |
| geometry.md | GE-N6b-extent | below-bar | Only one extent ever walks exact (that is the gate of the law), but the independent check, a pool group re-listed, is 60 of 62. Most nodes that fail the greedy skip are not covered by this law. |
| geometry.md | GE-N6c-attr | meets-bar | No exception, and the pool (not used as a gate here) is re-listed in all. Dev holds 8 such nodes; the array's meaning stays open. |
| geometry.md | GE-SB1-countfirst | below-bar | The committed see-body reader takes the form, but its points do not fit their own counts in 4 of 21 nodes; 5 of 21 counts are not u32le. |
| geometry.md | GE-SB2-leadingkeep | meets-bar | The stored plane normal, which the reading does not use, agrees on every triangle that uses the origin. Small sample: 18 triangles. |
| geometry.md | GE-M1-numbering | below-bar | The row's own loop criterion is under 0.98, and its 'lex-sorted' wording holds in only 0.601 of walk-exact stores. |
| validation.md | UT-osmx-cb0001 | meets-bar | Every CB0001 end is a catalog and all but one OSMX end parses as a whole stream. |
| validation.md | UT-strip-semantics | in-part | On composite stores the shipped 0x49 and 0x4a (triangles, strips) and 0x4c (polygon) readings face the stored normal at over 0.98. 0x41 and 0x44 carry no normal and 0x4b and 0x4e were not measured. |
<!-- dyn-985:unchecked:end -->

## The 13 claims that ask for a meaning

<!-- dyn-985:meaning:begin (written by the builder; do not edit) -->
| page | claim | outcome | reason |
|---|---|---|---|
| container-table.md | (f7) | no-oracle | Tested: fixed by the container name. It is not (0.899). It is a small integer with no field in the file it was found to equal. |
| geometry.md | unnamed-bulk | in-part | Not a CATIA question. 2026-11-19-bulk-stream.md already shows no compression on 128 regions and a frame law; the record meaning is reverse engineering not done here. |
| geometry.md | GE-N6a-AE (N6a) | no-oracle | Tested: E (nonzero) is a start, end or length of one of the store's streams, or equals C. It does not (1 of 83). |
| payload-blocks.md | u32le ASCII | in-part | Not a CATIA question. Tested: the runs are string-pool items of OSMX streams. None is. The sub-format stays undecoded. |
| payload-blocks.md | C4b / PL-C4b-u16le | below-bar | The driver is measurable: a string seen in two or more files keeps one width in 0.952, so content explains most of it, not all. |
| tail-catalog.md | (ts8) | meets-bar | Decided: a Windows FILETIME, low word then high word, each u32be. ts2 is the oldest of the three in 0.99; calling it the creation time is an inference. |
| trailer.md | 041803 | no-oracle | Proven: the code is the same in all 19,603 Dev blocks, so no file differs in a way that could say what it means. |
| validation.md | PL-C4b-u16le | below-bar | Same measure as the payload-blocks.md row. |
| validation.md | UT-F-nonzero | no-oracle | Tested: F is nonzero exactly on dual-region files. It is not (0.907). |
| validation.md | UT-reg-tag-meaning | no-oracle | One file mostly keeps one tag, but the tag does not follow F or the header form. Two values and no byte that predicts them. |
| validation.md | UT-tail-var8 | in-part | Half decided: the second u32be is the file size (1744 of 1745). The first is under dword8 but is no stream boundary. |
| validation.md | UT-tag-0x55 | no-oracle | The 8 files have the same layout as the others (size field, extent records). Nothing in them names what the tag byte stands for. |
| validation.md | UT-u32le-subformat | in-part | Same as the payload-blocks.md u32le row. |
<!-- dyn-985:meaning:end -->

## Found on the way: the tail header is read one byte late

`tail-catalog.md` 2.2 reads `[cntA u16le][cntB u16le][8 B file-dependent]` at
T+24. The same bytes are `[count u16be]` at T+23, `[count + 1 u16be]` at T+25,
then two `u32be` at T+27 and T+31. The second is the file size. The byte that
`UT-cnt-high-byte` calls the high byte of `cntB` is the top byte of the first
`u32be`: it is nonzero exactly when dword8 is 2^24 or more (33 files). dyn-984
left that row `no-data`. The field's meaning (a value under dword8) stays open.

## Measured rates

<!-- dyn-985:rates:begin (written by the builder; do not edit) -->
| claim | measure | passed | of | rate |
|---|---|---:|---:|---:|
| (corpus) | Dev files with the V5_CFV2 magic | 1745 | 1745 | 1.000 |
| GE-F8-composite | composite stores: facet references exceed the pool | 794 | 889 | 0.893 |
| GE-F8-composite | parts with a store: it is composite (edge group or ff opener) | 889 | 1007 | 0.883 |
| GE-M1-numbering | composite stores with a list node: the table walk is exact | 772 | 889 | 0.868 |
| GE-M1-numbering | loops with all points written: coplanar with the stored normal | 20639 | 24096 | 0.857 |
| GE-M1-numbering | loops: coplanar, skip-ref or multi-plane (the row's criterion) | 39833 | 41457 | 0.961 |
| GE-M1-numbering | walk-exact stores: every pool vertex is re-listed | 631 | 772 | 0.817 |
| GE-M1-numbering | walk-exact stores: the written points are in (x, y, z) order | 464 | 772 | 0.601 |
| GE-N2N3-countlaw | stores with references: element_count == max ref + 1 | 713 | 863 | 0.826 |
| GE-N2N3-countlaw | stores with references: element_count >= max ref + 1 | 805 | 863 | 0.933 |
| GE-N6a-AE | stores with E != 0: E equals the trailer length C | 1 | 83 | 0.012 |
| GE-N6a-AE | stores with E != 0: E is a stream start, end or length of the store | 1 | 83 | 0.012 |
| GE-N6b-extent | nodes where some extent walks exact: only one does | 62 | 62 | 1.000 |
| GE-N6b-extent | nodes with a zero block where the greedy skip fails: some extent walks exact | 62 | 2004 | 0.031 |
| GE-N6b-extent | one-extent walks in a store with a pool: a pool group is re-listed | 60 | 62 | 0.968 |
| GE-N6c-attr | exact walks in a store with a pool: a pool group is re-listed | 8 | 8 | 1.000 |
| GE-N6c-attr | nodes with the 01 00 01 0k header: the walk after the array is exact | 8 | 8 | 1.000 |
| GE-SB1-countfirst | nodes of the form ff ff 00: the float count is escaped u32le | 16 | 21 | 0.762 |
| GE-SB1-countfirst | see-body nodes of the form 04 04 fd ff .. ff ff 00: the points fit their counts | 17 | 21 | 0.810 |
| GE-SB1-countfirst | see-body nodes of the form ff ff 02 00: the points fit their counts | 132 | 132 | 1.000 |
| GE-SB2-leadingkeep | planar triangles that use the origin: parallel to the stored normal | 18 | 18 | 1.000 |
| GE-SB2-leadingkeep | planar triangles that use the origin: same sense as the normal | 18 | 18 | 1.000 |
| PL-C4b-u16le | strings framed in two or more files: always the same width | 12751 | 13395 | 0.952 |
| TB-f7 | records: f7 is the commonest value of their container name | 16677 | 18541 | 0.899 |
| TB-field-sketch | rows: d0 high u16 is 0x00bf | 17910 | 18236 | 0.982 |
| TB-field-sketch | rows: d0, d1, d2, d7, d9 all as sketched | 17768 | 18236 | 0.974 |
| TB-field-sketch | rows: d1 is 0x2e | 17816 | 18236 | 0.977 |
| TB-field-sketch | rows: d2 is 0 | 17914 | 18236 | 0.982 |
| TB-field-sketch | rows: d3 is 0xe7000200 (the sketch says usually) | 17786 | 18236 | 0.975 |
| TB-field-sketch | rows: d7 equals d6 | 17779 | 18236 | 0.975 |
| TB-field-sketch | rows: d9 is 0 | 17924 | 18236 | 0.983 |
| TB-field-sketch | tables: one row found for each record, k = 1..N | 1686 | 1737 | 0.971 |
| TL-ts8 | entries with three values: ts1 is not older than ts2 | 70126 | 70640 | 0.993 |
| TL-ts8 | entries with three values: ts3 is not older than ts2 | 69878 | 70640 | 0.989 |
| TL-ts8 | files: the latest ts8 year is not before 1998 + release - 1 | 876 | 1407 | 0.623 |
| TL-ts8 | nonzero ts8 values: a FILETIME (low, high as u32be) in 1998-2027 | 429173 | 430754 | 0.996 |
| TR-041803 | registration blocks whose code is 041803 | 19603 | 19603 | 1.000 |
| UT-F-nonzero | F is nonzero exactly on dual-region files | 1345 | 1483 | 0.907 |
| UT-cnt-high-byte | catalogs: u16be at T+25 equals u16be at T+23 plus 1 | 1745 | 1745 | 1.000 |
| UT-cnt-high-byte | files with dword8 of 2^24 or more: the byte at T+27 is nonzero | 33 | 33 | 1.000 |
| UT-cnt-high-byte | nonzero byte at T+27: dword8 is 2^24 or more | 33 | 33 | 1.000 |
| UT-osmx-cb0001 | CB0001 region ends: a catalog with its own end marker starts there | 3131 | 3131 | 1.000 |
| UT-osmx-cb0001 | OSMX region ends: a version byte and a header chunk follow | 3132 | 3132 | 1.000 |
| UT-osmx-cb0001 | OSMX region ends: a whole stream parses there | 3131 | 3132 | 1.000 |
| UT-reg-tag-meaning | files: every registration block has the same tag | 1703 | 1737 | 0.980 |
| UT-reg-tag-meaning | files: the tag is M exactly on dual-region files | 658 | 1480 | 0.445 |
| UT-reg-tag-meaning | files: the tag is M exactly when F is nonzero | 520 | 1480 | 0.351 |
| UT-strip-semantics | composite 0x49 triangles: face the stored normal | 18658 | 18662 | 1.000 |
| UT-strip-semantics | composite 0x4a triangles: face the stored normal | 55181 | 55210 | 0.999 |
| UT-strip-semantics | composite 0x4c triangles: face the stored normal | 24251 | 24278 | 0.999 |
| UT-tag-0x55 | tag 0x55 files: the catalog decodes to its end (2.7) | 8 | 8 | 1.000 |
| UT-tag-0x55 | tag 0x55 files: the second u32be is the file size | 8 | 8 | 1.000 |
| UT-tail-var8 | catalogs: the first u32be is a stream extent boundary | 0 | 1740 | 0.000 |
| UT-tail-var8 | catalogs: the first u32be is under dword8 | 1742 | 1745 | 0.998 |
| UT-tail-var8 | catalogs: the second u32be of the 8 bytes is the file size | 1744 | 1745 | 0.999 |
| UT-u32le-subformat | u32le ASCII runs inside an OSMX string pool | 0 | 243942 | 0.000 |
<!-- dyn-985:rates:end -->

## Should change (not changed here)

- Relabel `UT-osmx-cb0001` (validation.md), `GE-N6c-attr` (layout only) and
  `GE-SB2-leadingkeep` (geometry.md) to established, and `(ts8)`
  (tail-catalog.md) with the FILETIME reading as its claim. With the four of
  dyn-984 the ROADMAP count would go from 121 to 129 [derived: 121 + 4 + 4] of
  159 [derived: 121 + 17 + 21].
- `UT-tail-var8`: split the row. The file-size half meets the bar.
- tail-catalog.md 2.2, `TL-header-constants` and `TL-cnt-law`: rewrite the
  header layout as above. `UT-cnt-high-byte` then has its answer. The
  parser's `cnt_a`, `cnt_b` fields use the old offsets.
- `GE-M1-numbering`: drop "globally lex-sorted", or say which stores it holds
  on.
- `UT-strip-semantics`: narrow it to `0x41`, `0x44`, `0x4b`, `0x4e`.

## What this does NOT show

- Dev only, so rates differ in scope from rows taken on the whole corpus.
- `(field sketch)`: rows are located by d4, so some misses may be false
  locations, not rows that break the sketch.
- `UT-strip-semantics`: the shipped reader uses the normal's plane to choose
  the index width of some records, so parallel triangles are partly selected.
  The sense (front or back) is not used by that choice. Loops that use a point
  that is not written are left out.
- `UT-u32le-subformat` and C4b use the 114-file decoder's string rows, capped
  per file, with text cut at 60 characters.
- The checker `check_format_claims.py` and `dyn-984`'s files were not changed.

## Reopen criterion (ADR-0008)

A decoder that reads `0x4b` or `0x4e` loops or the u32le sub-format, a file
with another registration code, or a Dev file that moves a measure across 0.98.
