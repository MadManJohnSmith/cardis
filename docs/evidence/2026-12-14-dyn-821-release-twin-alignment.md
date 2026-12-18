# dyn-821: store-body alignment of same-model twins saved by two CATIA releases (2026-12-14)

Issue #927 (N-804), parent #923. Builds on the natural version pairs of
[2026-12-06-version-pairs.md](2026-12-06-version-pairs.md) and the twin idea
of #825.

## Question

Some Dev models exist twice: the same file name, saved by two different
CATIA releases (`detected_version` differs). If the two store bodies are
lined up record by record, which record kinds change layout between
releases? Is a kind undecoded in one release but decoded in the other?

## Method and reproduce

`scripts/triage/dyn821_release_twin_alignment.py` (stdlib + `catpart.*`, no
`src/` change):

1. `manifests/corpus-manifest.csv` is filtered to `split == dev` and
   `kind == part` before anything else. Twins are grouped with the census's
   own `version_pair_census.group_key` (kind + copy-stripped lowercase
   basename). A pair is kept when both releases are known and differ, and
   the committed census (`docs/evidence/data/version-pairs.csv`) classes it
   `same-design-revision`, so template clones and same-name strangers are
   left out. Side A is the older release. No held-out file was opened.
2. On each side the first store body is located the way the exporter
   locates it (`store.locate_store`, `CATStdCont` first, then the stage-3a
   and stage-12 probe families).
3. The body is cut into records with the shipped grammars: pool wrappers
   (`pool.scan_pool_groups`), short-form facet headers (`facets.STRIP_RE` /
   `scan_facets`), multi-primitive facet headers (`facets.facet_headers` /
   `composite.parse_extended_facet_records`), `33 3X` curve records
   (`curves.parse_curve_records`), scene-graph node magics
   (`composite.NODE_MAGIC`) and admitted E5 records (`grid.e5_records`).
   An undecoded candidate that starts inside a decoded record is dropped.
   Each record owns the bytes up to the next record, and the bytes before
   the first record are `prefix`. So the records of one body cover the
   whole body, and `--check` holds that their sum is `body_a`.
4. A record's *signature* is its layout and nothing that depends on the
   content: the vertex record width of a pool group (`v15`), the header
   length, reference width and normal flag of a facet record (`h4w2n`), and
   the first header byte of a curve record (`a60`). A facet record's loop
   count is content (how the tessellation splits strips), so it is counted
   apart (`loops_fewer_b` / `loops_more_b`) and not used as layout.
5. The two record-label sequences are aligned with
   `difflib.SequenceMatcher`. Each aligned pair is compared for signature,
   extent, loop count and bytes. Changed body bytes are counted two ways:
   anchored on the aligned records (byte by byte when the two extents are
   equal, the whole record otherwise), and with the version differ's
   bounded chunk matcher (`catpart.diff.version_diff._changed_spans`). The
   file-level outcome is `catpart.geometry.export._export_data` (route or
   error class).
6. Every Dev CATPart with a located store is also counted for the curve
   header byte by release. That is the corroboration table at the end of
   the results.

```sh
python scripts/triage/dyn821_release_twin_alignment.py --run --corpus-root /path/to/corpus/root
python scripts/triage/dyn821_release_twin_alignment.py --check
```

The run takes about 18 s and writes the same bytes on every run. It writes
`docs/evidence/data/dyn-821-release-twin-pairs.csv` (one row per pair),
`dyn-821-release-twin-kinds.csv` (one row per pair and record kind, with
the verdict) and `dyn-821-curve-header-by-release.csv`, and splices the
tables below. `--check` needs no corpus. It re-derives the pair list from
the Dev manifest and the census, re-derives every verdict and sum from the
CSVs, and checks that the tables below are the ones the CSVs render. It is
registered in `scripts/triage/checks.toml` (`corpus_free = true`).

The verdict of a (pair, kind) row is the first that applies: `only-in-a` /
`only-in-b`; `layout-changed` (an aligned decoded pair has different
signatures, or the two sides' signature sets are disjoint); `decode-flip`
(decoded on one side, never on the other); `extent-changed`;
`bytes-changed`; `identical`; `count-changed`.

The figures are for the full local Dev corpus (1,381 CATParts, all
present). They do not stand in for the owner's fitness run (ADR-0003), and
no metric moves.

## Results

<!-- dyn821:tables:start -->
| selection step | count |
|---|---:|
| Dev CATParts (split filter first) | 1,381 |
| same-name twin pairs (distinct sha256) | 660 |
| ... whose detected_version differs | 249 |
| ... classed same-design-revision by the census | 69 |
| ... with both releases known (kept) | 19 |

Twin pairs: **19** kept, **19** with a store body located on both sides (aligned).

| pair | name | release A -> B | body A / B (bytes) | changed A: token-anchored / chunk matcher | tokens A / B | aligned (identical) | export A / B |
|---|---|---|---:|---:|---:|---:|---|
| rt-001 | `battery6volts.catpart` | V5R16SP0HF0 -> V5R19SP5HF0 | 10,906 / 13,805 | 8,020 / 10,778 | 132 / 134 | 129 (9) | ok:composite / ok:composite |
| rt-002 | `bendable-pipe-bw-4in.catpart` | V5R17SP1HF0 -> V5R21SP0HF0 | 683 / 696 | 636 / 619 | 3 / 3 | 3 (1) | ok:display / error:empty-geometry-store |
| rt-003 | `connector_f.catpart` | V5R17SP5HF0 -> V5R19SP5HF0 | 8,029 / 8,667 | 5,336 / 8,029 | 71 / 71 | 71 (46) | ok:composite / ok:composite |
| rt-004 | `connector_f.catpart` | V5R16SP0HF0 -> V5R17SP5HF0 | 6,096 / 8,029 | 3,837 / 5,840 | 71 / 71 | 71 (19) | ok:composite / ok:composite |
| rt-005 | `connector_f.catpart` | V5R16SP0HF0 -> V5R19SP5HF0 | 6,096 / 8,667 | 2,297 / 6,096 | 71 / 71 | 71 (23) | ok:composite / ok:composite |
| rt-006 | `connector_m.catpart` | V5R17SP5HF0 -> V5R19SP5HF0 | 12,730 / 13,291 | 3,141 / 12,730 | 177 / 177 | 177 (120) | ok:composite / ok:composite |
| rt-007 | `connector_m.catpart` | V5R16SP0HF0 -> V5R17SP5HF0 | 10,095 / 12,730 | 5,633 / 9,647 | 177 / 177 | 177 (38) | ok:composite / ok:composite |
| rt-008 | `connector_m.catpart` | V5R16SP0HF0 -> V5R19SP5HF0 | 10,095 / 13,291 | 6,156 / 9,839 | 177 / 177 | 177 (24) | ok:composite / ok:composite |
| rt-009 | `flange-wn-rfbw-150-4in.catpart` | V5R17SP1HF0 -> V5R21SP0HF0 | 7,499 / 7,512 | 712 / 7,435 | 32 / 32 | 32 (27) | ok:composite / ok:composite |
| rt-010 | `gasket-rf-150-4in.catpart` | V5R17SP1HF0 -> V5R21SP0HF0 | 4,259 / 4,272 | 489 / 4,195 | 22 / 22 | 22 (17) | ok:composite / ok:composite |
| rt-011 | `multi-branchable1.catpart` | V5R15SP1HF0 -> V5R17SP0HF0 | 27,100 / 16,834 | 26,994 / 27,036 | 24 / 36 | 18 (1) | ok:composite / ok:composite |
| rt-012 | `nozzle-150-04.00in.catpart` | V5R17SP1HF0 -> V5R21SP0HF0 | 6,950 / 6,963 | 557 / 6,886 | 34 / 34 | 34 (29) | ok:composite / ok:composite |
| rt-013 | `p_ve_6b52067b_1c44_419bd454_4adf.catpart` | V5R16SP0HF0 -> V5R21SP0HF0 | 175,007 / 174,738 | 46,136 / 175,007 | 22 / 22 | 22 (3) | ok:composite / ok:composite |
| rt-014 | `p_ve_6b52067b_1c44_419bd478_5560.catpart` | V5R16SP0HF0 -> V5R21SP0HF0 | 175,007 / 174,738 | 46,136 / 175,007 | 22 / 22 | 22 (3) | ok:composite / ok:composite |
| rt-015 | `pip_6b52067b_1c44_419bd4dd_2208c.catpart` | V5R15SP3HF0 -> V5R21SP0HF0 | 20,088 / 20,053 | 6,871 / 20,024 | 36 / 36 | 36 (23) | ok:composite / ok:composite |
| rt-016 | `pip_6b52067b_1c44_419bd510_2359f.catpart` | V5R15SP3HF0 -> V5R21SP0HF0 | 20,088 / 20,053 | 6,871 / 20,024 | 36 / 36 | 36 (23) | ok:composite / ok:composite |
| rt-017 | `rectangularconnector-mx10.catpart` | V5R17SP5HF0 -> V5R20SP2HF0 | 27,971 / 26,992 | 16,275 / 27,971 | 469 / 469 | 446 (4) | ok:composite / ok:composite |
| rt-018 | `v-globe-fl-hw-rf-150-4in.catpart` | V5R16SP0HF0 -> V5R21SP0HF0 | 22,558 / 22,493 | 10,454 / 22,558 | 72 / 72 | 72 (48) | ok:composite / ok:composite |
| rt-019 | `weld-w1.catpart` | V5R17SP1HF0 -> V5R21SP0HF0 | 635 / 648 | 588 / 571 | 3 / 3 | 3 (1) | ok:display / error:empty-geometry-store |

Pairs per record kind and verdict:

| kind | pairs | only-in-a | only-in-b | layout-changed | decode-flip | extent-changed | bytes-changed | identical |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `node` | 19 | 0 | 0 | 0 | 0 | 11 | 8 | 0 |
| `prefix` | 19 | 0 | 0 | 0 | 0 | 16 | 2 | 1 |
| `curve:3337` | 17 | 1 | 0 | 5 | 0 | 0 | 4 | 7 |
| `wrap:0106` | 17 | 0 | 0 | 0 | 0 | 1 | 4 | 12 |
| `curve:3333` | 16 | 0 | 0 | 0 | 0 | 0 | 8 | 8 |
| `curve:3336` | 16 | 0 | 0 | 5 | 0 | 0 | 10 | 1 |
| `facet4:42` | 16 | 0 | 0 | 0 | 0 | 12 | 1 | 3 |
| `curve:3332` | 15 | 0 | 0 | 0 | 0 | 1 | 6 | 8 |
| `wrap:0102` | 14 | 0 | 0 | 0 | 0 | 6 | 1 | 7 |
| `facet4:4a` | 12 | 0 | 0 | 1 | 1 | 4 | 3 | 3 |
| `facet6:4f` | 10 | 1 | 0 | 0 | 0 | 5 | 2 | 2 |
| `facet5:46` | 9 | 0 | 1 | 0 | 0 | 5 | 2 | 1 |
| `wrap:0001` | 9 | 1 | 0 | 0 | 0 | 8 | 0 | 0 |
| `wrap:0000` | 8 | 1 | 1 | 0 | 0 | 0 | 0 | 6 |
| `facet5:43` | 5 | 1 | 0 | 0 | 0 | 4 | 0 | 0 |
| `facet5:4b` | 5 | 0 | 0 | 0 | 0 | 1 | 2 | 2 |
| `facet5:4e` | 5 | 1 | 1 | 0 | 0 | 2 | 1 | 0 |
| `facet4:41` | 2 | 1 | 0 | 0 | 0 | 0 | 0 | 1 |
| `facet4:4c` | 2 | 0 | 1 | 0 | 1 | 0 | 0 | 0 |
| `facet4:4d` | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 2 |
| `facet6:47` | 2 | 1 | 0 | 0 | 0 | 1 | 0 | 0 |
| `curve:3338` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `facet4:49` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `facet5:45` | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0 |
| `wrap:0062` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |
| `wrap:00ff` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| `wrap:3f01` | 1 | 0 | 1 | 0 | 0 | 0 | 0 | 0 |

Layout changes (`layout-changed` rows: **11**):

| pair | releases | kind | aligned | sig diff | signatures A | signatures B |
|---|---|---|---:|---:|---|---|
| rt-001 | V5R16SP0HF0 -> V5R19SP5HF0 | `curve:3336` | 26 | 26 | a60:26 | a52:26 |
| rt-001 | V5R16SP0HF0 -> V5R19SP5HF0 | `curve:3337` | 36 | 36 | a60:36 | a52:36 |
| rt-004 | V5R16SP0HF0 -> V5R17SP5HF0 | `curve:3336` | 10 | 10 | a60:10 | a52:10 |
| rt-004 | V5R16SP0HF0 -> V5R17SP5HF0 | `curve:3337` | 22 | 22 | a60:22 | a52:22 |
| rt-005 | V5R16SP0HF0 -> V5R19SP5HF0 | `curve:3336` | 10 | 10 | a60:10 | a52:10 |
| rt-005 | V5R16SP0HF0 -> V5R19SP5HF0 | `curve:3337` | 22 | 22 | a60:22 | a52:22 |
| rt-007 | V5R16SP0HF0 -> V5R17SP5HF0 | `curve:3336` | 70 | 70 | a60:70 | a52:70 |
| rt-007 | V5R16SP0HF0 -> V5R17SP5HF0 | `curve:3337` | 26 | 26 | a60:26 | a52:26 |
| rt-008 | V5R16SP0HF0 -> V5R19SP5HF0 | `curve:3336` | 70 | 70 | a60:70 | a52:70 |
| rt-008 | V5R16SP0HF0 -> V5R19SP5HF0 | `curve:3337` | 26 | 26 | a60:26 | a52:26 |
| rt-017 | V5R17SP5HF0 -> V5R20SP2HF0 | `facet4:4a` | 83 | 1 | h4w2n:83;h4w1n:3 | h4w2n:87;h4w1n:2 |

Decode flips (a kind decoded in one release and not in the other; rows: **2**):

| pair | releases | kind | n A / B | decoded A / B | aligned flips A-only / B-only | verdict |
|---|---|---|---:|---:|---:|---|
| rt-001 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet4:4c` | 1 / 1 | 0 / 1 | 0 / 1 | decode-flip |
| rt-011 | V5R15SP1HF0 -> V5R17SP0HF0 | `facet4:4a` | 1 / 2 | 0 / 2 | 0 / 1 | decode-flip |

Loop-table changes (aligned decoded facet records whose loop count differs; rows: **24**):

| pair | releases | kind | aligned | B has fewer loops | B has more loops |
|---|---|---|---:|---:|---:|
| rt-001 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet4:42` | 18 | 12 | 0 |
| rt-001 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet4:4a` | 6 | 6 | 0 |
| rt-003 | V5R17SP5HF0 -> V5R19SP5HF0 | `facet4:42` | 10 | 0 | 6 |
| rt-003 | V5R17SP5HF0 -> V5R19SP5HF0 | `facet6:4f` | 2 | 0 | 2 |
| rt-005 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet4:42` | 10 | 0 | 6 |
| rt-005 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet6:4f` | 2 | 0 | 2 |
| rt-006 | V5R17SP5HF0 -> V5R19SP5HF0 | `facet4:42` | 10 | 0 | 2 |
| rt-006 | V5R17SP5HF0 -> V5R19SP5HF0 | `facet5:46` | 6 | 0 | 2 |
| rt-006 | V5R17SP5HF0 -> V5R19SP5HF0 | `facet5:4e` | 1 | 0 | 1 |
| rt-006 | V5R17SP5HF0 -> V5R19SP5HF0 | `facet6:4f` | 1 | 0 | 1 |
| rt-008 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet4:42` | 10 | 0 | 2 |
| rt-008 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet5:46` | 6 | 0 | 2 |
| rt-008 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet5:4e` | 1 | 0 | 1 |
| rt-008 | V5R16SP0HF0 -> V5R19SP5HF0 | `facet6:4f` | 1 | 0 | 1 |
| rt-011 | V5R15SP1HF0 -> V5R17SP0HF0 | `facet5:43` | 2 | 2 | 0 |
| rt-013 | V5R16SP0HF0 -> V5R21SP0HF0 | `facet4:42` | 2 | 2 | 0 |
| rt-014 | V5R16SP0HF0 -> V5R21SP0HF0 | `facet4:42` | 2 | 2 | 0 |
| rt-015 | V5R15SP3HF0 -> V5R21SP0HF0 | `facet4:42` | 4 | 4 | 0 |
| rt-015 | V5R15SP3HF0 -> V5R21SP0HF0 | `facet4:4a` | 2 | 2 | 0 |
| rt-016 | V5R15SP3HF0 -> V5R21SP0HF0 | `facet4:42` | 4 | 4 | 0 |
| rt-016 | V5R15SP3HF0 -> V5R21SP0HF0 | `facet4:4a` | 2 | 2 | 0 |
| rt-017 | V5R17SP5HF0 -> V5R20SP2HF0 | `facet4:4a` | 83 | 83 | 0 |
| rt-018 | V5R16SP0HF0 -> V5R21SP0HF0 | `facet4:42` | 6 | 6 | 0 |
| rt-018 | V5R16SP0HF0 -> V5R21SP0HF0 | `facet4:4a` | 3 | 3 | 0 |

Corroboration over every Dev CATPart with a located store: header byte `a` of the `33 36` + `33 37` curve records, by release (parts / records):

| release | `a` = 0x60 | `a` = 0x52 | other `a` (records) |
|---|---:|---:|---:|
| V5R15 | -- | 11 / 1,008 | 1 |
| V5R16 | 46 / 3,080 | 48 / 1,329 | 16 |
| V5R17 | 23 / 552 | 14 / 636 | 18 |
| V5R18 | 11 / 8,951 | 7 / 193 | 26 |
| V5R19 | 506 / 129,116 | 24 / 964 | 9 |
| V5R20 | 141 / 369,791 | 10 / 550 | 36 |
| V5R21 | 231 / 124,465 | 19 / 2,711 | 373 |
| V5R23 | 3 / 108 | 9 / 200 | 6 |
| V5R24 | 10 / 328,597 | 1 / 4 | 15 |
| V5R25 | 1 / 72 | -- | -- |
| V5R26 | 2 / 24 | -- | -- |
| V5R28 | 1 / 480 | -- | -- |
| V5R32 | 1 / 180 | -- | -- |
| unknown | 2 / 68 | 96 / 4,267 | 47 |
<!-- dyn821:tables:end -->

## Reading

* **Done-when.** The report covers 19 cross-release twin pairs; the
  criterion asks for at least 5. Each pair has a store body located on
  both sides and aligned record by record. The pairs are 15 model names,
  all from one repository (`SSadayuki/B31CAADoc`), and span V5R15 to
  V5R21.
* **Alignment works on records, not on chunks.** On these bodies the
  shipped chunk matcher marks nearly all of side A as changed. Its 64-byte
  chunks are tied to offsets, so an insertion that is not a multiple of 64
  bytes shifts every later chunk. Anchored on the aligned records, about a
  third of the bytes change (pair table, column 5). `_changed_spans` also
  returns a span past the end of the buffer when it skips the match for
  size (rt-013 / rt-014: 175,040 against a 175,007-byte body); the probe
  clamps it. A fix belongs in `src/` and is outside this issue.
* **Most record kinds keep their layout.** Pool groups (`wrap:0106`),
  every facet family except one record, and the `33 32` / `33 33` curve
  records show no signature change in any aligned pair. The `01 02` edge
  groups, nodes and the prefix carry no signature, and they change only
  in extent or bytes. Where records differ, they differ in extent or
  bytes, and that is content.
* **The one layout change that repeats is the first header byte of the
  `33 36` / `33 37` curve records.** It is 0x60 on the V5R16 side and 0x52
  on the V5R17 / V5R19 side in all five V5R16 pairs of the `connector_f`,
  `connector_m` and `battery6volts` models (rt-001, rt-004, rt-005, rt-007,
  rt-008), on every aligned record. **It is not a law of the release.** The
  other three V5R16 pairs (rt-013, rt-014, rt-018) write 0x52 on both
  sides. In the corroboration table both values occur in every release
  from V5R16 to V5R24, and in V5R19, V5R20, V5R21 and V5R24 0x60 is the
  large majority: the opposite direction to these twins (V5R23 leans to
  0x52, 9 parts against 3). The byte tells these files apart, not the
  releases.
* **The facet `4a` change in rt-017 is one record in 83.** One aligned
  record has reference width u16 on one side and u8 on the other, a choice
  made by the tiling tie-break. It is weak evidence of a layout change.
* **Loop tables are where the tessellation changes.** Aligned facet
  records with a different loop count appear in 12 pairs (loop-table
  table). The direction is not consistent. In eight pairs (rt-001, rt-011,
  rt-013 to rt-018) the newer save writes fewer loops per record. In the
  four `connector_f` / `connector_m` pairs that differ (rt-003, rt-005,
  rt-006, rt-008) it writes more. The
  record layout is the same; the strip split differs.
* **Decode flips: two in the store, two at file level.** Inside the store
  body, a short-form facet record that the shipped grammar rejects on the
  older side is accepted on the newer side twice: `facet4:4c` in rt-001
  (V5R16 -> V5R19) and `facet4:4a` in rt-011 (V5R15 -> V5R17). Each is
  one record. At file level, `bendable-pipe-bw-4in` (rt-002) and `weld-w1`
  (rt-019) export through the display route on the V5R17 side
  (`ok:display`) and fail with `empty-geometry-store` on the V5R21 side.
  Both store bodies of both pairs hold only nodes and the prefix, so this
  flip is not a store record kind: the V5R17 display points come from
  carriers outside the store body. Which carrier the V5R21 save lacks is
  not measured here.
* **Kinds on one side only** (`only-in-a` / `only-in-b`, 17 rows) sit in
  three pairs: rt-001, rt-011 and rt-017. They are single wrappers with an
  unknown sub-kind (`wrap:0000`, `wrap:0001`, `wrap:0062`, `wrap:00ff`,
  `wrap:3f01`), one `33 38` curve record and the rarer facet markers. The
  census groups rt-011 as one design, but its two bodies differ in size
  (27,100 B against 16,834 B) and only 1 of its 18 aligned records is
  identical, so rt-011 is the weakest pair in the report.

## Negative results

* No record kind changes layout as a function of the release in this
  population. The only systematic signature change (the curve header
  byte) is refuted as a release law by the corpus-wide count.
* No record kind is undecoded in one release and decoded in the other as
  a whole kind. The two in-store flips are single records, and the two
  file-level flips lie outside the store body.
* The shipped bounded chunk matcher cannot align bodies across releases,
  because it is tied to offsets (see Reading).

## Limits

* Only the first located store of each file is aligned. The 19 pairs come
  from one repository, and several share a model (three `connector_f`
  pairs, three `connector_m` pairs), so they are not independent.
* "Decoded" means accepted by the shipped grammar for the record kind (the
  short-form facet law, the extended law, the pool walk), not that the
  record reaches the exported mesh. The file-level outcome is recorded
  separately.
* Nodes, unknown wrappers and the prefix carry no layout signature, so
  they cannot be classed `layout-changed`. Their changes show as extent or
  byte changes.
