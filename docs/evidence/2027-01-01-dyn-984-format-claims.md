---
sources:
  - docs/evidence/data/dyn-984-format-claim-rates.csv
  - docs/evidence/data/dyn-984-format-claim-outcomes.csv
---
# dyn-984: the candidate and open format claims, on Dev (2027-01-01)

Issue #798, after [dyn-972](2027-01-01-dyn-972-published-metrics.md). The
ROADMAP gives 121 of 159 format claims as established. This note takes every
other claim and says whether a committed check establishes it, and if not, why.
Base `main @ cb0cb0a9`. Dev only. No page of `docs/format/` was relabelled, so
no published figure changes.

## Method and reproduce

```sh
PYTHONPATH=src python scripts/triage/scan_dyn984_format_claims.py --corpus-root <dir>          # needs Dev
PYTHONPATH=src python scripts/triage/scan_dyn984_format_claims.py --corpus-root <dir> --check
python scripts/triage/build_dyn984_format_claims.py --check                                    # CI
```

The bar is the one of `docs/format/README.md`: a rate of at least 0.98, or no
exception on the stated scope. Payload, vertex-pool, nested-store and edge-walk
measures run the committed decoders' per-file functions on Dev files only.

The outcomes mean:

- `meets-bar`: a Dev measure reaches the bar for the statement in the reason.
- `below-bar`: measured on Dev under the bar, so the row stays as it is.
- `no-oracle`: the row asks what bytes mean. No count over the bytes answers
  that, and no CATIA is available. This is an argument, not a measurement.
- `no-data`: counted, and Dev holds no case that could decide it.
- `superseded`: a later committed decoder makes the row's statistic moot.
- `not-checked`: this run measured nothing for the row. It is not proven out of
  reach.

## Result

The checker's 159 [derived: 121 + 17 + 21] counts table rows only, although it prints the paragraph
claims as "of which". Its candidate and open rows are all below, plus the
paragraph claims that carry one of those labels.

<!-- dyn-984:summary:begin (written by the builder; do not edit) -->
| outcome | claims |
|---|---:|
| no-oracle | 13 |
| not-checked | 10 |
| below-bar | 10 |
| meets-bar | 4 |
| superseded | 2 |
| no-data | 2 |
| **all** | 41 |
<!-- dyn-984:summary:end -->

### Per claim

<!-- dyn-984:claims:begin (written by the builder; do not edit) -->
| page | claim | outcome | reason |
|---|---|---|---|
| container-table.md | (f7) | no-oracle | The claim is the meaning of f7. No byte count gives a meaning. |
| container-table.md | (field sketch) | not-checked | The directory rows are not contiguous (4-byte arrays sit between them) and no committed reader parses them. The laws on d5, d6 and d7 are already established rows. |
| geometry.md | unnamed-bulk | no-oracle | Codec and record meaning are open. tail-catalog.md 2.7 names the bulk as further extents of one stream, which does not decode it. |
| geometry.md | GE-N6a-AE (N6a) | no-oracle | The A/E pairing is measurable and is at the bar; what A and E mark is not. |
| geometry.md | GE-P4-scale (P4/P9) | below-bar | Under 0.98 by parts and by groups. The unit itself has no decoded field. |
| geometry.md | GE-P5-facet (P5/P6) | below-bar | The committed strict parser reads a facet in under 0.98 of the parts that have strip candidates. |
| geometry.md | GE-V7 (V7) | below-bar | Present in few parts: a content tag, as the row says, not a format law. The search here is whole-file, not only CGMGeom regions. |
| geometry.md | GE-F8-composite (F8) | not-checked | The numbering is open in the row itself; no committed check of a numbering exists to run. |
| geometry.md | GE-E1-edge (C6 refinement) | below-bar | The committed edge walk does not land exactly on 0.98 of the edge-carrying stores. |
| geometry.md | GE-E3-unwrapped | below-bar | Under 0.98 of composite stores carry such a list. This is a prevalence, not a law that can fail. |
| geometry.md | GE-N2N3-countlaw | not-checked | The committed audit uses the max-over-all-nodes reading that the row calls superseded. The row's own rates are under 0.98 and were not measured again. |
| geometry.md | GE-N6b-extent | not-checked | The law lives in the composite/see-body decoders; counting the parts that take it needs an instrumented export of all Dev parts, which this run did not do. |
| geometry.md | GE-N6c-attr | not-checked | The law lives in the composite/see-body decoders; counting the parts that take it needs an instrumented export of all Dev parts, which this run did not do. |
| geometry.md | GE-SB1-countfirst | not-checked | The law lives in the composite/see-body decoders; counting the parts that take it needs an instrumented export of all Dev parts, which this run did not do. |
| geometry.md | GE-SB2-leadingkeep | not-checked | The law lives in the composite/see-body decoders; counting the parts that take it needs an instrumented export of all Dev parts, which this run did not do. |
| geometry.md | GE-M1-numbering | not-checked | Anchor-based reading of a global numbering; no committed corpus-wide check of it exists. |
| payload-blocks.md | PL-C1b-join | below-bar | The GUID join is under 0.98 on all of Dev, lower than on the earlier sample. |
| payload-blocks.md | u32le ASCII | no-oracle | A sub-format with no model: there is nothing to test yet. |
| payload-blocks.md | C4 | below-bar | The raw rate is far under 0.98. |
| payload-blocks.md | C4b / PL-C4b-u16le | no-oracle | A framing share, not a law; its driver (content or writer) is not in the bytes of one file. |
| payload-blocks.md | C5 / C5b | below-bar | Under 0.98. |
| tail-catalog.md | TL-walk-ok | superseded | The primary walk is still under 0.98, but decode_extent_catalog (2.7) reads all but a few Dev catalogs. |
| tail-catalog.md | (ts8) | no-oracle | Three time-like values with no meaning to test against. |
| tail-catalog.md | Space flag | below-bar | Both directions are under 0.98, and naming each record by the name before it (2.7) makes the match far worse. |
| tail-catalog.md | TL-emb-before | meets-bar | No exception among bare catalogs for "every region ends before it". Which save wrote the catalog stays open. |
| tail-catalog.md | TL-emb-padding | below-bar | A zero byte follows few embedded catalogs; what the writer claims is not visible in one file. |
| trailer.md | 041803 | no-oracle | The meaning of the code stays open. Which occurrence B targets is the last one (see UT-reg-others). |
| validation.md | TL-walk-ok | superseded | Same statistic as the tail-catalog.md row. |
| validation.md | PL-C4b-u16le | no-oracle | Same driver question as the payload-blocks.md row. |
| validation.md | UT-dual-dwords | no-data | No dual-region Dev file is R19 or R21, so the differential has nothing to compare. The dwords' meaning is open. |
| validation.md | UT-header-28-32 | meets-bar | Bytes 28-31 are zero on every Dev file. |
| validation.md | UT-F-nonzero | no-oracle | Nonzero F is counted; what it means is not in the count. |
| validation.md | UT-reg-tag-meaning | no-oracle | Both tags are common; no meaning follows from the split. |
| validation.md | UT-cnt-high-byte | no-data | Every file with a high byte is over R19's size range, and no R19 file reaches it, so no equal-size comparison exists in Dev. |
| validation.md | UT-tail-var8 | no-oracle | File-dependent bytes with no model to test. |
| validation.md | UT-e0-M-driver | meets-bar | Answered by tail-catalog.md 2.7: M is set by the number of free extents. |
| validation.md | UT-reg-others | meets-bar | What marks the B target is its place: it is the last registration block of the file. |
| validation.md | UT-tag-0x55 | no-oracle | Confirmed to occur only on files with no trailer and unknown version; what the tag means is open. |
| validation.md | UT-osmx-cb0001 | not-checked | No reader for OSMX, so "is every region end a stream header" cannot be asked of it. |
| validation.md | UT-u32le-subformat | no-oracle | Same as the payload-blocks.md u32le row. |
| validation.md | UT-strip-semantics | not-checked | Needs the composite index space (GE-F8), which is open. |
<!-- dyn-984:claims:end -->

### Measured rates

<!-- dyn-984:rates:begin (written by the builder; do not edit) -->
| claim | measure | passed | of | rate |
|---|---|---:|---:|---:|
| (corpus) | Dev files with the V5_CFV2 magic | 1745 | 1745 | 1.000 |
| C4 | non-tag34 ASCII runs that are length-prefixed | 1036374 | 30010935 | 0.035 |
| C5 | UTF-16 runs that match a formula | 61461 | 111956 | 0.549 |
| GE-E1-edge | edge-carrying stores whose edge walk lands exactly | 753 | 849 | 0.887 |
| GE-E3-unwrapped | composite stores with un-wrapped edge lists | 643 | 889 | 0.723 |
| GE-N6a-AE | stores where A = 0 exactly when E != 0 | 1047 | 1068 | 0.980 |
| GE-N6a-AE | stores with A = 1 | 970 | 1068 | 0.908 |
| GE-P4-scale | parts with all pool groups at most 1e5 | 970 | 995 | 0.975 |
| GE-P4-scale | pool groups with all components at most 1e5 | 2033 | 2090 | 0.973 |
| GE-P5-facet | parts with strip candidates where a facet parses strictly | 612 | 962 | 0.636 |
| GE-V7 | parts with a 2-0 or 2X-0 tag | 25 | 1377 | 0.018 |
| PL-C1b-join | non-identity blocks whose GUID joins a name record | 14356 | 16067 | 0.894 |
| PL-C4b-u16le | framed ASCII runs that are u16le | 32702 | 987181 | 0.033 |
| TL-emb-before | bare catalogs: every entry region ends before it | 225 | 225 | 1.000 |
| TL-emb-before | bare catalogs: the last region ends at it | 143 | 225 | 0.636 |
| TL-emb-padding | embedded catalogs followed by a zero byte | 180 | 1401 | 0.128 |
| TL-space-flag | files where every Cont_ entry has space 1, name after the record | 1362 | 1745 | 0.781 |
| TL-space-flag | files where every Cont_ entry has space 1, name before the record (2.7) | 33 | 1745 | 0.019 |
| TL-space-flag | files where every space-1 entry has a listed name, name after the record | 1553 | 1745 | 0.890 |
| TL-space-flag | files where every space-1 entry has a listed name, name before the record (2.7) | 33 | 1745 | 0.019 |
| TL-walk-ok | extent decoder reads every record | 1740 | 1745 | 0.997 |
| TL-walk-ok | primary walk completes | 1043 | 1745 | 0.598 |
| UT-F-nonzero | trailer F is 0 | 1305 | 1483 | 0.880 |
| UT-cnt-high-byte | R19 files that are over 18.6 MB | 0 | 649 | 0.000 |
| UT-cnt-high-byte | cntB high byte is zero | 1712 | 1745 | 0.981 |
| UT-cnt-high-byte | files with a high byte that are over 8.9 MB | 33 | 33 | 1.000 |
| UT-dual-dwords | dual-region headers that are not R19 or R21 | 146 | 146 | 1.000 |
| UT-e0-M-driver | catalogs that keep the M law of tail-catalog.md 2.7 | 1740 | 1745 | 0.997 |
| UT-header-28-32 | header bytes 28-31 are zero | 1745 | 1745 | 1.000 |
| UT-reg-others | the file has one registration block only | 0 | 1480 | 0.000 |
| UT-reg-others | the trailer's B target is the first registration block | 0 | 1480 | 0.000 |
| UT-reg-others | the trailer's B target is the last registration block | 1475 | 1480 | 0.997 |
| UT-reg-tag-meaning | registration tag is M | 785 | 1480 | 0.530 |
| UT-tag-0x55 | tag 0x55 files of unknown version | 8 | 8 | 1.000 |
| UT-tag-0x55 | tag 0x55 files that have no trailer | 8 | 8 | 1.000 |
| UT-tag-0x55 | tail tag is 0x4e | 1737 | 1745 | 0.995 |
<!-- dyn-984:rates:end -->

## Should change (not changed here)

- Relabel `UT-header-28-32`, `UT-e0-M-driver` and `UT-reg-others` in
  validation.md and `TL-emb-before` in tail-catalog.md (its first statement
  only) to established. The ROADMAP count would go from 121 to 125 [derived:
  121 + 4] of 159 [derived: 121 + 17 + 21].
- `UT-e0-M-driver` is open in validation.md, and tail-catalog.md already
  answers it.
- tail-catalog.md 2.7 says every Dev catalog decodes to its end. A few of the
  current Dev catalogs do not (see the `TL-walk-ok` measure); all are of
  unknown version.
- `PL-C1b-join`: the earlier sample gave 0.972; all of Dev gives less.
- `GE-N6a-AE`: its text has every A = 0 store paired with E != 0 and three
  other exceptions; the current Dev stores have more exceptions.

## What this does NOT show

- A Dev rate is not a corpus rate: held-out files were not opened, so measures
  whose row was taken on the whole corpus differ in scope.
- The rows marked `not-checked` may well be establishable.
- `UT-reg-others` says where the B target is, not why.
- The checker `check_format_claims.py` was not changed.

## Reopen criterion (ADR-0008)

A decoder or an oracle that answers a `no-oracle` or `not-checked` row, or a
Dev file that moves a measure across 0.98.
