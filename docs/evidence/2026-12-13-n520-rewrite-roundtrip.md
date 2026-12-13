# N-520: round-trip writer v0 over the local Dev corpus (2026-12-13)

Issue [#889](https://github.com/MadManJohnSmith/catpart-parser/issues/889).
`catpart-rewrite FILE -o OUT` (`src/catpart/rewrite.py`) writes a document
back from a span plan: the outer header (bytes 0-24), every container-name
table record and the trailer with its registration block are
**re-serialised** from the parsed models; every other byte is **carried**
as an opaque span tagged with the `docs/format/` page that documents it.
The writer refuses, and writes nothing, when any byte is not covered by a
documented span.

**Result: 1,489 of 1,744 measured Dev files round-trip sha256-equal
(R0 dev rate 0.8538).** 0 files differ after writing: every refusal is a
coverage refusal or a non-CATIA input, and the four re-serialisers were
lossless on every file the writer accepted.

This is a local measurement, not a fitness row. It does not replace the
owner's fitness run (ADR-0003) and moves no L1/L2/L3 scalar (ADR-0001).

## Scope and split hygiene

- Manifest rows filtered to `split == dev` before any path is built; no
  held-out file was opened, decoded or downloaded (ADR-0005).
- 1,751 Dev rows; 1,744 present under the local corpus root and measured.
  Not measured (file absent locally), 7 Apoloo13/ASE_III products:
  `126c9fda3c42`, `2107dc0a37e4`, `90cac80cff9d`, `91fe0d674f7c`,
  `9a9d8a85ae5e`, `a1c2956cfa09`, `c75525329d87` (rows with
  `status = not-measured` in the CSV).
- Every output was written to a fresh temporary directory, hashed and
  deleted; nothing was written to the corpus directory.

## Coverage model (what counts as a documented span)

| Span kind | Mode | Bytes | Page / claim |
|---|---|---|---|
| `header` | re-serialised | 0-24 | header.md 1.1 (HDR-magic, HDR-dword8, HDR-d8-plus-d12, HDR-ff8) |
| `header_reserved` | carried | 24-32 | header.md HDR-zeros-24-28 (28-32 open) |
| `header_area` | carried | 32-64 | tail-catalog.md 2.1 / TL-R1-min64 |
| `container_record` | re-serialised | each record minus f7 | container-table.md 3.1 (T1/T2/T3) |
| `container_record_f7` | carried | S+24..S+28 | container-table.md 3.1 (f7, open, not reported) |
| `registration_block` | re-serialised | [B, B+41) | trailer.md 4.2 |
| `trailer` | re-serialised | last 36 | trailer.md 4.1 |
| `tail_catalog` | carried | [dword8, dword8+dword12) when TL-magic holds | tail-catalog.md 2.2 |
| `storage_block` | carried | block start to the next block / `OSMX` / `CB0001` / dword8 | payload-blocks.md 5.1 PL-C2 |
| `catalog_region` | carried | each (X, Y) the catalog walk reads, inside [64, dword8) | tail-catalog.md 2.3 (resync entries: candidate) |

Two judgment calls the owner may want to revisit:

1. **Bytes 32-64.** Their extent is documented (tail-catalog.md 2.1: the
   64-byte header area no catalog region claims, law R1), their content is
   not (only 1 of the 1,741 measured files of 64 bytes or more has them
   all zero). The writer counts the
   extent as a documented span. Without that call every measured file
   would be refused.
2. **Resync entries.** The catalog walk is the documented B2 walk plus the
   TL-walk-ok resync continuation; its entries are bit-for-bit those of
   `scripts/triage/decode_tail_region.py` + `decode_geometry_payloads.py`
   (`catalog_with_resync`) on all 1,738 files both read. Resync entries
   are labelled candidate. Without them, 1,153 of the 1,489 equal files
   stay covered (column `covered_without_resync`).

Uncovered bytes are classified by where they lie: inside a stream
territory (after an `OSMX`/`CB0001` boundary of a storage block region,
before the next block) is `geometry-stream`; any other body byte is
`tail-catalog` (outside the property sections only the catalog names it).

## Failures by structure

| Status | Structure (first gap) | Error class | Files | Catalog walk complete / incomplete |
|---|---|---|---|---|
| refused | geometry-stream | uncovered-bytes | 149 | 25 / 124 |
| refused | tail-catalog | uncovered-bytes | 100 | 13 / 87 |
| refused | header | not-a-catia-container | 6 | - |
| differs | (any) | round-trip-mismatch | 0 | - |
| refused | container-table, trailer-registration | (any) | 0 | - |

- Files with any uncovered geometry-stream bytes: 223 (74 of the 100
  tail-catalog-first files also have some). Uncovered geometry-stream bytes
  per file: 2,490 to 13,602 (median 4,096).
- Uncovered tail-catalog bytes per file: 1 to 273,591 (median 2,703).
- The 6 header refusals are the non-CATIA misfits (3 files below 64 bytes,
  2 `# CATIA` text placeholders, 1 HTML page): the same 6 Dev files the
  latest accepted fitness report
  (`fitness/reports/20261212T020324Z-9a461f.json`) classifies as not clean.
- 211 of the 249 coverage refusals have an incomplete catalog walk: the
  gaps follow the walk's decoder stops (TL-walk-ok: flag checks on R16,
  name-parse stops on R19-R21), not a model violation. The other 38 have
  a complete walk and a residual tiling gap (TL-tiling-full: the recursive
  sub-catalogs, undocumented beyond their bytes).

Per release (equal / measured): R15 27/29, R16 18/86, R17 56/62, R18
53/54, R19 631/649, R20 168/174, R21 288/290, R23 14/17, R24 33/33,
R25-R32 6/6, unknown 195/344. R16 and `unknown` carry most refusals,
matching TL-walk-ok's per-release walk coverage (0.24 on R16).

The nine Dev files above 100 MB all round-trip equal. In the largest,
`17930babf0fd` (375 MB), a single `CATPrtCont` property section covers
337 MB: no `OSMX`/`CB0001` boundary falls inside that block region, so the
PL-C2 rule gives the stream bulk to the block (geometry.md GE-Z1:
"attributed to `CATPrtCont` by the region rule"). The writer carries the
bulk; it does not decode it.

## Data and reproduction

- `docs/evidence/data/n520-rewrite-roundtrip.csv`:
  one row per Dev manifest row (`sha12`, `local_path`, then status, error
  class, structure, uncovered bytes per structure, walk completeness,
  resync entries, re-serialised/carried bytes, `covered_without_resync`).
- `python3 -I scripts/triage/n520_rewrite_roundtrip.py --corpus-root
  <dir containing corpus/>` (single process, about 15 s with a warm page
  cache for the 3.4 GB of local Dev files).

## What this does not show

- It does not show that CATIA V5 opens a rewritten file (no CATIA
  session); byte identity is the only claim.
- A carried span is located, not understood: header bytes 24-64, each
  record's f7, the tail catalog and every payload/stream byte are copied.
  The re-serialised share is small (header, records, registration,
  trailer): 1,512,367 of 3,374,016,977 bytes (0.045%) of the 1,489 equal
  files, median 0.73% per file (CSV columns `reserialised_bytes`,
  `carried_bytes`). The rate measures how much of each file documented
  spans cover, not how much is decoded.
- 7 Dev files were not measured, and no held-out number exists: held-out
  rows are reported only by the owner's fitness run.
