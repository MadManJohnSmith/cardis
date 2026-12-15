# dyn-830: lossless parse of the `CATIA_V5 CB0001\0` tail catalog (2026-12-15)

Issue #890 (N-521), parent #84, plan #798. Done when: parse -> serialise is
byte-identical on all Dev files that have the tail; `docs/format/tail-catalog.md`
moves from "documented, not parsed" to "parsed".

## Question

`docs/format/tail-catalog.md` documents the tail region (the bytes
`dword8..EOF`) as a named-region catalog, but no module parsed it: the
round-trip writer (N-520) only walked it to locate regions and carried the
tail as one opaque span. Can the documented structures be parsed into fields
and written back byte-identically, and how much of the tail stays opaque?

## Frame

Dev only (`split = dev`, `magic_ok = yes`, 1,745 files; ADR-0005: no
held-out file was opened). Local corpus: 7 Dev `.CATProduct` files are
absent from this machine and are recorded as not measured; every file read
was sha256-verified against the manifest. The figures below are over
1,738/1,745 Dev files and do not replace the owner's fitness run (ADR-0003).
No metric (L1/L2/L3, exact-STEP) moves: the parse feeds no schema field.

## Method

`src/catpart/tail_catalog.py` parses a tail image into:

* the 64-byte preamble (magic, tail header fields `tag`, `1000`, `64`, `12`,
  `cntA`, `cntB`, the 8 open bytes);
* entry 0: `[u32be M][u32be seq]`, the M-quantum body (open, carried), the
  72-byte root record `[01][X0][u32be 0][ts8 x3][000][12][35 zeros]` and
  the name0 field;
* the catalog entries `[hdr84][xrec13][fil87][name]` read by the primary walk
  (W1) and, past a walk stop, by the resync of TL-walk-ok (entries flagged
  `resync`; skipped bytes kept as opaque items);
* the 81-byte end block, the 36-byte trailer record, and any trailing bytes.

Each fixed record keeps its decoded fields plus a residue (the record's bytes
outside every field, i.e. the documented zero runs). The serialiser rebuilds
each record from residue + fields and each name field from its form
(storage / property with marker 3|5), UTF-16 text and NUL slot, so the
round trip is a re-encoding, not a copy. The walk is the same one the N-520
writer uses (`catpart.rewrite.walk_catalog`); the measurement checks that
both read the same entry list on every file.

`scripts/triage/measure_dyn830_tail_catalog_lossless.py --corpus-root DIR`
writes `docs/evidence/data/dyn-830-tail-catalog-lossless.csv` (one row per
Dev `magic_ok` file) and the table below; `--check` re-derives the table from
the committed CSV (no corpus) and fails on any measured row that does not
round-trip.

## Result

<!-- dyn-830:result-table:begin (written by the measurer from the CSV; do not edit) -->
| Quantity | Value |
|---|---|
| Dev `magic_ok` files in the manifest | 1745 |
| absent from the local corpus (not measured) | 7 |
| sha mismatch (not measured) | 0 |
| no `CATIA_V5 CB0001\0` tail at dword8 | 0 |
| **tails measured** | **1738** |
| **parse -> serialise byte-identical** | **1738/1738** |
| entry list == the N-520 rewrite walk | 1738/1738 |
| primary walk complete | 1036/1738 |
| tails with resync entries | 482 |
| end block parsed | 1469/1738 |
| trailer record parsed | 1476/1738 |
| catalog entries (primary + resync) | 60855 + 11272 |
| tail bytes | 17955074 |
| bytes carried opaque (entry-0 body + resync skips + trailing) | 1134427 (0.0632) |
| of which entry-0 M-quantum body | 183466 |
| of which trailing | 548187 |
| nonzero bytes in documented zero runs | 0 |
| entries with markers `6a`@+2, `12`@+48, `01`@+84, `12`@+148 | 70027/72127 |
| fil87 u8@+112 == next entry's space u8 (primary pairs) | 59117/59117 |
<!-- dyn-830:result-table:end -->

Reading the table:

* **1,738/1,738 measured tails round-trip byte-identically.** The 7 absent
  `.CATProduct` files are the only Dev tails not covered here.
* **Zero nonzero bytes in the documented zero runs** over 1,738 preambles,
  1,738 entry-0 records, 72,127 entries, 1,469 end blocks and 1,476
  trailers: the field layout below accounts for every nonzero byte of those
  records.
* The four skeleton markers are fields, not residue, so a zero where a
  marker is expected also round-trips: 2,100 of 72,127 entries miss at least
  one marker (S1 reports the same order, 0.967 per entry).
* **What stays opaque (6.3% of tail bytes)**: the entry-0 M-quantum body
  (TL-e0-laws: what sets M is open), the bytes the resync skips (the nested
  sub-catalogs and the 20-65 KB blobs of tail-catalog.md 2.5; 334,538 bytes
  on the 440 trailer files whose primary walk stops, 68,236 on the 262
  trailer-less files) and the trailing bytes (547,600 on the 262 trailer-less
  files: the zero tail end of the no-trailer generation and the dual-region
  tails; 587 on the 7 walk-complete files whose 81-101 bytes before the
  trailer fail the end-block markers, cf. TL-endblock 1089/1096).

### Layout correction (fil87)

The fil87 skeleton in tail-catalog.md 2.3 (`[11 zeros][u8][000][u8][00]
[Ynext]...`) sums to 88 bytes and puts `Ynext` at entry +115; the bytes
put it at +113. Measured layout (entry-relative): zeros +97..+104; u8 at +104 (0 or 1, open); zeros
+105..+108; u8 at +108 (open); zeros +109..+112; u8 at +112 equal to the
next entry's hdr84 space u8 (+12) on every consecutive primary pair (see
table); `Ynext` u32be at +113 (W3 reads it there:
`scripts/triage/decode_tail_region.py` uses `base + 113`); zeros
+117..+121; three ts8 at +121/+129/+137; zeros +145..+148; marker `12` at
+148 (S1's "fil+64" counts from the xrec start: entry +84 + 64 = +148 =
fil +51); 35 zeros. The entry-0 root
record extends TL-e0-laws' `[01][X0][u32be 0][ts8]` to its full 72 bytes:
`[01][X0 u32be][u32be 0][ts8 x3][000][12][35 zeros]`. The page is corrected
to this layout.

## Limits

* Lossless is a property of parse + serialise, not of understanding: the
  opaque bytes are located, not decoded, and the open fields (ts8, the 8
  header bytes, M's driver, the fil87 u8 slots at +104/+108, the cntB high
  byte) are carried as decoded values without semantics.
* Resync entries keep their `candidate` standing (TL-walk-ok); the parse
  does not validate the corpus laws, it reports them.
* The tail image is `dword8..EOF`, as the walk reads it; on the 5 Dev files
  where `dword8 + dword12 != size` (all `unknown`-version, no CB__END) the
  extra bytes are part of the trailing span.

## Reopen criterion (ADR-0008)

A Dev tail whose parse -> serialise differs from its bytes, or a nonzero
byte in a documented zero run, in a later run of the measurer.
