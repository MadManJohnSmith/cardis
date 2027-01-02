# Parametric records — the specification tree (format document)

Status: the name framing and the parameter value slot are implemented as
a **typed decoder** (`catpart.parametric.scan_spec_tree`); the record
layout around the value is a **candidate** and the tree links are a
**documented negative**. The identifier framing is confirmed; the
**widened** charset (space, parentheses, UTF-8) is a candidate extension
that only adds names. Evidence:
[`docs/evidence/2026-12-06-spec-tree-forensics.md`](../evidence/2026-12-06-spec-tree-forensics.md)
(dyn-14), [`docs/evidence/2026-12-07-spaced-names.md`](../evidence/2026-12-07-spaced-names.md)
(dyn-42) and their data families
[`docs/evidence/data/spec-tree-*.csv`](../evidence/data/).

Sections 1 to 6 are about names with a value beside them. The framed writer
generation stores values another way: section 7, a second decoder
(`catpart.parametric.scan_typed_values`).

The decoder is stdlib-only (ADR-0002) and lives in
`src/catpart/parametric/spec_tree.py`; its JSON output is
`src/catpart/schema/spec-tree-v1.json`.

## 1. What the decoder emits

`scan_spec_tree(data)` returns an ordered (byte order, by `offset`) list
of items:

```json
{"name": "EdgeFillet_Radius", "kind": "parameter", "tag": "e6",
 "value": 2.5, "offset": 7072, "confidence": "candidate"}
```

| field | meaning |
| :--- | :--- |
| `name` | the framed name (`L = strlen + 1`; identifier charset `[A-Za-z0-9_.-]`, widened to printable UTF-8 with space and parentheses for names in a name table, F-03) |
| `kind` | `feature`, `parameter` or `unknown` |
| `tag` | the value tag that carried `value` (`"e6"`), else `null` |
| `value` | the little-endian float64 of a parameter item, else `null` |
| `offset` | offset of the first name byte (the length byte is at `-1`) |
| `confidence` | the dyn-14 label (`confirmed` / `candidate`) |

Kinds: `feature` = a name matching the measured feature vocabulary
(`Sketch`, `Pad1`, `Sketch.1`, …); `parameter` = an `fe`-marked name
followed by a plausible `e6` float64 before the next framed name;
`unknown` = every other framed name (attribute and class names
included), kept with a `null` value.

**No unit field and no parent link are emitted** (see §4).

## 2. Confirmed

| claim | statement | evidence |
| :--- | :--- | :--- |
| F-01 | name framing `L = strlen + 1` (`L` 4..40), charset `[A-Za-z0-9_.-]`, maximal run; 539,329 names corpus-wide | note §2, `spec-tree-files.csv` |
| F-02 | parameter items are `fe`-marked (`fe` at rel `-2`), 2,269/2,269 | note §2, `spec-tree-record-headers.csv` row `param` |
| V-01 | value tag `e6` + 8-byte float64 **little-endian**: 2,269/2,269 plausible, big-endian control 14/2,269 | note §4.1, `spec-tree-parameter-values.csv` (`be_plausible`) |
| V-04 | bbox cross-check of dimensional values: 78 fit, 0 violate | note §4.3, `spec-tree-parameter-values.csv` (`bbox_ok`) |
| V-05 | revision pairs: same name, different value on 12 groups | note §4.4, `spec-tree-differential-pairs.csv` |

The decoder implements exactly this: the framing law, the `fe` marker,
and the first `e6` + plausible little-endian float64 within 32 bytes and
before the next framed name.

**The widened population (F-03, candidate).** The identifier charset is
not the whole name space. Measured on the dev corpus, the name tables also
carry names with a space (`Shape 1`, `Surface contact.N`), parentheses
(`Face_generated(BCP1)`) and UTF-8 letters (`Pièce1`, `Coïncidence.N`).
The widened law keeps the length-byte law but requires printable UTF-8,
balanced parentheses, at least four identifier bytes and a name-table
context (an adjacent framed item or an `fe` marker); it is applied in
addition to the identifier law, never instead of it. On the dev corpus it
adds 6,138 framed names (586,648 -> 592,786) and 908 describe-visible
constraint items (664 -> 1,572), while the parameter items do not move
(2,705 -> 2,705) and the 80-part regression sample keeps 32,108/32,108
identifier items identical (0 removed, 0 changed). On 7,172,096 uniform
random bytes the widened law fires 0 times against 422 identifier frames.
The charset extension is a candidate, not a confirmed law: a few
binary-derived texts remain in the non-ASCII class.

## 3. Candidate

| claim | statement | evidence |
| :--- | :--- | :--- |
| V-02 | the record skeleton is `80 <u16> <enum> 00 e8 <u8> 07 01` (dominant family, 1,225 nine-byte prefixes; skeleton matches 1,194/2,269) and the second family `81 e9 <u16> <u16> 04 01` | note §3, `spec-tree-record-headers.csv`, `spec-tree-contexts.csv` |
| V-03 | parameter vocabulary: 151 names on 344 files | note §4.2, `spec-tree-parameter-vocabulary.csv` |
| V-07 | widened name charset: space, parentheses and UTF-8 in name-table context; 6,138 names admitted, control 0 on uniform bytes | `docs/evidence/2026-12-07-spaced-names.md`, `spaced-names-classes.csv`, `spaced-names-before-after.csv` |

The decoder does **not** decode the `<u16>` id, the enum or the record
lengths: the skeleton is candidate, so a parameter item is labelled
`candidate` even though its value slot is confirmed (V-01). Feature items
are `confirmed` (the framing is the only claim they rest on).

## 4. Documented negatives

| claim | statement | evidence |
| :--- | :--- | :--- |
| V-06 | **no unit** is stored in the value record: 0 framed unit tokens; the unit is carried by the parameter name (`Hole_Diameter`, `Chamfer_Angle`) | note §3, `docs/format/payload-blocks.md` 5.3 |
| L-02 | **no parent/child tree**: the `e8`/`e9` ids group attributes into semantic families (6,415 multi-owner ids vs 83.20 birthday-expected), not instance pointers; no tested model passes | note §5.1, §5.5, `spec-tree-links.csv` |

The decoder therefore returns the flat ordered item list and never a
guessed parent or unit. A future id model that passes the reopen
criterion of note §5.5 would be a new ticket, not an extension by
guesswork.

## 5. Acceptance

On every dev part of `spec-tree-files.csv` (the corpus-gated test
`tests/test_spec_tree.py::test_corpus_parameter_values_match_forensics_csv`,
one file at a time), the decoder's `(offset, name, value)` parameter
sites equal `spec-tree-parameter-values.csv` exactly:

- 2,269 expected sites, 2,269 decoded sites;
- **0 mismatches** (the value is compared as the CSV's `%.12g` text);
- 0 held-out files read (the manifest is filtered to `split == "dev"`
  before any path is built).

The widened law is accepted on the same terms plus the regression check:
on the seeded 80-part sample every identifier item is bit-identical (only
additions allowed), and the class table's admitted total equals the
widened items of the per-file table (`spaced-names-regression.csv`,
`spaced-names-classes.csv`, both checked by
`scripts/triage/check_spaced_names_csvs.py`).

The corpus-free tests pin the framing anchors, the value decode
(little-endian accepted, big-endian rejected, bounded by the next name),
truncation and seeded-random robustness, and schema validation with the
package's stdlib validator (`catpart.schema.validate`).

## 6. Reproduction

```bash
# corpus-free (CI-safe)
.venv/bin/python -m pytest -q tests/test_spec_tree.py -k "not corpus"

# corpus-gated acceptance (dev split; ~1-2 min, 4 GB scope)
systemd-run --user --scope -p MemoryMax=4G -p MemorySwapMax=0 -- \
  .venv/bin/python -m pytest -q tests/test_spec_tree.py -k corpus
```

## 7. Framed object streams: typed values

Evidence:
[`docs/evidence/2027-01-01-typed-parameter-values.md`](../evidence/2027-01-01-typed-parameter-values.md).
Decoder: `src/catpart/parametric/typed_values.py`, Python only. It does not
change `scan_spec_tree`, so the Rust twin and the WASM packages are untouched.

A stream starts with `OSMX <version>` and is a chain of chunks
`7c <kind> <u32 length>`, where the length includes the six header bytes:

| chunk | content |
| :--- | :--- |
| `03` or `0c` | stream header; `0c` is the newer one, whose objects end with an identifier |
| `04` | object table: `05` chunks back to back, then `de` |
| `05` | one object: form byte (`02` = literal), a `06` header chunk, a `07` attribute chunk, then the literal |
| `08` | link records: one `09` chunk per object, in the same order |
| `0b` | a directory, not decoded; `fe` follows it |
| `02` | string pool: count, then `<u8 n+1> <n bytes>` or `00 <u32 n> <n bytes>` |

Tokens:

| token | meaning |
| :--- | :--- |
| `80 <i32>`, `81`..`d0`, `d1`..`e4 <u8>`, `e8 <u16>`, `e9 <u24>` | integer; `81` is 0 and `d1 00` is 0 |
| `e6 <f64>`, `e7`, `e8`, `e9` | real; the last three are 1, 0 and -1 |
| `34`..`fd` | string: pool item `b - 0x34` |
| `32 <u32 n>` | string: pool item `n - 1` |
| `fe` | absent value, or the end of a record |

```
attribute = <name string> <id int> <type word int> <type string> <value | fe> [limits] <fe | string>
literal   = <flags int> <code int> <is_set int> <type string | fe> <value>
```

The second byte of the type word, and the code of a literal, is the type:

| code | type | label |
| :--- | :--- | :--- |
| `07` | real | established |
| `08` | truth value (0 or 1, attributes only) | established |
| `11` | enumeration, `Boolean` included (literals only) | established; the meaning of each number is open |
| `12` | string | established |
| `15` | magnitude: a real with a magnitude name such as `LENGTH` (literals only) | established; its unit is a candidate |
| `1c` | integer | established |

Bit `20` of the type word marks a list: a count, `81`, then the items. Bit
`10000` adds the limits block. An object with the string attributes `body` and
`param` is a relation: its expression and its signature.

### Owners

Evidence:
[`docs/evidence/2027-01-01-typed-value-owners.md`](../evidence/2027-01-01-typed-value-owners.md).

Record *n* of chunk `08` belongs to object *n* of chunk `04`. It names its owner by
the id in the owner's header chunk `06`. Headers by stream version:

```
31 and up  = <flags u8 u8> <type string> <name string> ea <id u32> <seal> [number int] ...
before 31  = <name string> <int> <int> <int> <seal> <flags u8 u8> [number int] ea <id u32> ...
seal       = <int> <u8>  |  fe f6 <16 bytes>
```

The instance number is there when bit `08` of the second flag byte is set (from
version 31), or bit `01` of the first (before). -1 is no number.

```
record = 7c 09 <u32 length> <bits u8> <fields> 7c 0a <u32 length> <other links> fe
link   = <id int>  |  fe  |  e5 <u32 n> <n bytes> <int>  |  f6 <16 bytes> <int>
```

The `e5` and `f6` forms name no object of the stream (candidate: another
document or catalogue). Fields, in this order:

| field | versions 30 to 32 | version 35 and up | versions 27 and 28 |
| :--- | :--- | :--- | :--- |
| class, by name | bit `01`: string | bit `01`: string | high half 0: `fe <link> <string>` |
| class, by number | bit `02`: int | bit `04`, then `01 <int>` | high half, or `fd <int>` if it is 0 |
| a link, open | bit `04` | bit `04`, then `00 <link>`; no `00` after a name | bit `01` |
| a number, open | bit `08`: int | bit `08`: int | bit `02`: int |
| **owner** | bit `10`: link | bit `10`: link | always: link |
| a second id, open | bit `40`: link | bit `40`: link | bit `04`: link |

Versions 29, 33 and 34 do not occur in the corpus.

Open: the flags, the second id, and the older inline layout, which uses the same
type codes.
