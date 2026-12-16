# dyn-805: integrity fields a document_name edit touches (N-530) (2026-12-14)

Issue #892.

## Question

If the save-time `document_name` (the identity block's name2,
`docs/format/payload-blocks.md` 5.2, parsed by `src/catpart/identity.py`)
is replaced by a name of a different length in a copy of a Dev part,
which length, offset and trailer fields go stale, and which of them must
be rewritten for our own reader to keep the copy an L1 clean parse
(`src/catpart/fitness/runner.py`, `_classify_file`)?  Yes = every edited
copy is clean with the listed fields rewritten; the table lists the fields
per file.  Prep for #85; whether CATIA V5 opens such a copy waits for #82.

## Method and reproduce

A scratch writer (`scripts/triage/n530_rename_integrity_fields.py`), not a
product change: no file under `src/` changes, every edited copy is written
to a temporary directory, measured and deleted, and nothing is written to
the corpus directory.

Cohort.  Manifest rows are filtered to `split == dev` and `kind == part`
before any path is built (no held-out file is opened, ADR-0005).  A file
is eligible when it is present locally, is an L1 clean parse, has a
non-null `document_name`, ends with the `CB__END` trailer, has the
ff x 8 header (one tail region), and `src/catpart/rewrite.py`
(`plan_rewrite`) covers every byte with a complete primary catalog walk
on which every stored copy of each region length agrees.  Eligible files
are grouped by release (`detected_version` prefix, `unknown` without a
marker), ordered by sha256 inside a group, and taken round-robin over
the groups in release order until 10 are chosen: R15, R16, R17, R18,
R19, unknown, then R15, R16, R17, R18 again.  No R20+ group was eligible
(the corpus script prints the eligible count per group); payload-blocks.md
5.2 documents the name as null from R20 on.

Edit.  `<stem>.CATPart` becomes `<stem>_N530.CATPart` (delta +5 bytes):
the old name bytes are replaced in place, so every byte after them moves
by +5.  The script lists each field instance the move makes stale, checks
that the original file holds the value it expects there, and rewrites it:

| Family | Field (offset; encoding) | When | Page / law |
|---|---|---|---|
| `identity-name2-len` | tag34 length byte before name2 (u8) | always | payload-blocks.md 5.2, D2 |
| `header-dword8` | tail region start (header +8; u32be) | always (the edit is before the tail) | header.md 1.1, law H1 |
| `trailer-B` | registration block offset (size-32; u32be) | B after the edit | trailer.md 4.1, TR-B-lt-d8 |
| `catalog-X` | xrec X of each catalog entry (entry+85; u32be) | region starts after the edit | tail-catalog.md 2.3 |
| `catalog-Y` | the containing region's length: hdr84 Y (entry+13), xrec Y and its copy (entry+89, +93), the previous entry's fil87 Ynext (entry+113; the entry-0 record +1 for the first named entry; u32be) | region contains the edit | tail-catalog.md 2.3, W2/W3 |
| `trailer-C-D` | trailer C and D (size-28, size-24; u32be) | edit inside the final region [B, B+C) | trailer.md 4.1, TL-trailer-xrec |
| `endblock-Y` | end block Y (size-104; u32be) | edit inside the final region | tail-catalog.md 2.2, TL-endblock |

Header dword12 and trailer G (the tail length, law H1) never change: the
tail itself is not edited, only moved.  The identity block's framing byte
`22 <u8>` (payload-blocks.md 5.1) is recorded (`block_u8_after_22` in the
variants CSV): it reads 12 on all 10 files for names of 12 to 43 bytes,
so it is not a length of the name and is not rewritten.

Variants per file: `none` (the edit alone), `full` (every listed field
rewritten) and `full-minus-<family>` (all but one family).  Each variant
records the L1 class, whether the reader reports the new name, whether the
tail catalog and trailer still name the moved bytes (the copy's catalog
regions equal the original's moved by the edit, every Y copy agrees, and
the registration block parses at trailer B), the round-trip writer's
plan coverage, and which keys of the `catpart-inspect` report differ from
the original's.

```sh
python3 -I scripts/triage/n530_rename_integrity_fields.py --corpus-root <dir containing corpus/>
python scripts/triage/build_dyn805_rename_integrity_fields.py
python scripts/triage/build_dyn805_rename_integrity_fields.py --check
```

The corpus script writes the two raw CSVs (one row per rewritten field
instance; one row per file and variant); the builder reduces them to the
table below and `--check` recomputes it from the committed raw CSVs
without the corpus.

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1).  A negative result is a result: state it. -->
<!-- dyn-805:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | release | size_bytes | edit_region | delta | identity-name2-len | header-dword8 | trailer-B | catalog-X | catalog-Y | trailer-C-D | endblock-Y | fields_total | l1_edit_only | l1_full | name_full | catalog_full | l1_needs | name_needs | catalog_needs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1d467b803be0 | V5R15 | 130724 | CATIA1 | 5 | 1 | 1 | 1 | 51 | 4 | 0 | 0 | 58 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | trailer-B catalog-X catalog-Y |
| 335031e79838 | V5R16 | 137775 | CATIA1 | 5 | 1 | 1 | 1 | 55 | 4 | 0 | 0 | 62 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | trailer-B catalog-X catalog-Y |
| 144cad57c830 | V5R17 | 194644 | (trailer xrec) | 5 | 1 | 1 | 0 | 2 | 1 | 2 | 1 | 8 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | catalog-X catalog-Y trailer-C-D endblock-Y |
| 086b9dd927f8 | V5R18 | 71005 | (trailer xrec) | 5 | 1 | 1 | 0 | 2 | 1 | 2 | 1 | 8 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | catalog-X catalog-Y trailer-C-D endblock-Y |
| 0018baa84f3b | V5R19 | 224039 | (trailer xrec) | 5 | 1 | 1 | 0 | 2 | 1 | 2 | 1 | 8 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | catalog-X catalog-Y trailer-C-D endblock-Y |
| 03c6788852ef | unknown | 145147 | Indexe | 5 | 1 | 1 | 1 | 44 | 4 | 0 | 0 | 51 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | trailer-B catalog-X catalog-Y |
| 3e1d955acc86 | V5R15 | 42087 | Indexe | 5 | 1 | 1 | 1 | 30 | 4 | 0 | 0 | 37 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | trailer-B catalog-X catalog-Y |
| 498edddda534 | V5R16 | 347607 | Indexe | 5 | 1 | 1 | 1 | 39 | 4 | 0 | 0 | 46 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | trailer-B catalog-X catalog-Y |
| 1528c0d92f26 | V5R17 | 79081 | CATIA1 | 5 | 1 | 1 | 1 | 46 | 4 | 0 | 0 | 53 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | trailer-B catalog-X catalog-Y |
| 1d97a49d80ed | V5R18 | 65532 | (trailer xrec) | 5 | 1 | 1 | 0 | 2 | 1 | 2 | 1 | 8 | missing-invariant (tail-region-chain) | clean | yes | yes | header-dword8 | identity-name2-len | catalog-X catalog-Y trailer-C-D endblock-Y |
<!-- dyn-805:result-table:end -->

Columns: one count per field family (field instances rewritten), the L1
class of the edit-only copy and of the fully patched copy, whether the
patched copy reports the new name (`name_full`) and still has a
consistent catalog (`catalog_full`), and, per check, the families whose
omission alone breaks it (`*_needs`).  `edit_region` is the catalog
region that contains the identity block; `(trailer xrec)` is the final
region [B, B+C) the trailer names.

**Yes on all 10 files.** Every fully patched copy is an L1 clean parse,
reports `<stem>_N530.CATPart` as `document_name`, and its catalog and
trailer name the moved bytes; 339 field instances were rewritten in all
(column `fields_total`).  The `catpart-inspect` report of each patched
copy differs from the original's only in `document_name`, `file_size`,
`header_dword` and `trailer` (variants CSV, `report_diff_keys`).

- **L1 needs one field: header dword8.** The edit alone fails L1 on 10/10
  files with `tail-region-chain` (dword8 + dword12 != file size, law H1);
  rewriting every field except dword8 fails the same way; omitting any
  other family keeps the copy clean.
- **The reader's `document_name` needs the name2 length byte.** Without
  it the copy stays L1 clean but the name walk fails and the field reads
  null (10/10): `document_name` carries no invariant, so L1 does not see
  the stale name.
- **Everything else is invisible to L1 but not to the format.** trailer B
  (6 files), the catalog X of every region after the edit (2 to 55 per
  file) and the Y copies of the containing region (4 per file, or 1 plus
  trailer C, D and the end block Y when the identity block sits in the
  final region, 4 files) leave the copy L1 clean when omitted, but the
  catalog then names unmoved bytes (`catalog_needs`).  Our round-trip
  writer's plan still covers every byte of those copies (storage-block
  sections cover what the stale regions miss), so plan coverage is not a
  test of catalog consistency either.
- The identity block sits in three different catalog regions across the
  cohort: `CATIA1` (3 files), `Indexe` (3) and the final region (4), so
  the set of stale Y copies depends on the file, not on the field.

## What this does NOT show

- That CATIA V5 opens an edited copy: no CATIA session was used, and the
  CATIA acceptance of #85 waits for #82.  The listed fields are the ones
  the documented models name; a consistent copy under those models can
  still be rejected by CATIA.
- That no other field depends on the moved bytes.  Only documented
  structures were followed.  Undocumented pointers inside payload blocks,
  the `Indexe`/`Data` directory regions, the recursive sub-catalogs
  (tail-catalog.md 2.4, open) or the stream territory were not searched,
  and the 8 file-dependent bytes of the tail header (TL-header-constants,
  open) were left as they were.
- The rest of the Dev corpus.  The cohort is 10 parts from R15-R19 and
  `unknown` with a complete catalog walk; files with a dual-region header
  (dword16 would be one more offset), without a trailer, with an
  incomplete walk, products, or R20+ files (the name is null there) were
  not edited.
- A shorter name, or a same-length name (delta 0 would make only the name
  bytes change).  Only delta +5 was measured.
- No L1/L2/L3 scalar moves (ADR-0001); this is not a fitness row and does
  not replace the owner's fitness run (ADR-0003).

## Reopen criterion (ADR-0008)

Reopen when a CATIA V5 session (#82) rejects a fully patched copy, or
opens a copy with one of these families left stale: either result changes
which fields count as required.  Also reopen if a documented claim lands
for a length or offset field inside the identity block or its region
(payload-blocks.md 5.1) or for the tail header's 8 open bytes; rerun the
corpus script with that field added.

## Sources

- `docs/evidence/data/dyn-805-rename-integrity-fields.csv` (generated)
- `docs/evidence/data/dyn-805-rename-fields-raw.csv` (corpus run)
- `docs/evidence/data/dyn-805-rename-variants-raw.csv` (corpus run)
- `scripts/triage/build_dyn805_rename_integrity_fields.py`
- `scripts/triage/n530_rename_integrity_fields.py`
- `docs/format/payload-blocks.md`, `docs/format/header.md`,
  `docs/format/trailer.md`, `docs/format/tail-catalog.md`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #892
