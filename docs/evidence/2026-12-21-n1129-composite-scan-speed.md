---
sources:
  - docs/evidence/data/n1129-composite-scan-speed.csv
---

# N-462 follow-up: the composite decoder looked at every accepted record again for each new one (2026-12-21)

Issue [#1129](https://github.com/MadManJohnSmith/catpart-parser/issues/1129). Dev only; no held-out
file was opened (ADR-0005). No decoding law, tolerance or metric changed: only how the decoder
searches.

## Question

`13bb5c0c4961` (LedStrips) spent most of its export in `vote_ref_width` and in the composite record
scans. Can that cost go down with the same mesh?

## What was slow

Three searches grew with the number of records already accepted, so the total grew with the square of
the records in one store:

1. Each strip, `0x41` and extended candidate was compared with every accepted span. The offsets are
   visited in ascending order and an accepted span always ends after it starts, so only the end of the
   last accepted span matters. That is now one comparison.
2. The skip-slot test of the width vote built a set of the skip positions for each record. It now
   looks at the slot itself.
3. The checks "is this offset inside a header or a claimed span" and "where is the next record bound"
   were linear. They are now a binary search over sorted spans.

The Rust twin has the same three changes.

## Result

**All 1,381 Dev parts give the same result, and the CPU time of the whole set is cut by half**: from
1,000 [derived: sum of cpu_s_before, rounded] to 483 [derived: sum of cpu_s_after, rounded] seconds.
"The same
result" is an equal digest of the full output of `export_mesh_with_faces` (vertices, triangles and
face groups, in order). The 29 [derived: rows whose digest is an error text] parts that the exporter
refuses give the same error text on both sides.

| part | triangles | CPU s before | CPU s after |
|---|---:|---:|---:|
| `13bb5c0c4961` | 270,136 | 343.46 | 15.39 |
| `bad44bdf52f5` | 187,180 | 164.37 | 24.99 |
| `ae85fae7b1e6` | 658,972 | 29.64 | 29.39 |
| `38af32267ff7` | 465,526 | 19.74 | 18.17 |

The gain is in two parts with very many records in one store. The other parts stay as they were: the
largest increase on one part is 0.24 s, which is inside the noise of a shared machine.

## Limits

- Each part was timed once per side, in CPU seconds, on a shared 32-core VM. The digests do not
  depend on that; the small time differences do.
- "Before" is `b4e58cda`. This branch is based on a later commit, but nothing under
  `src/catpart/geometry/` or `port/` changed between the two.
- `ae85fae7b1e6` is now the slowest part. Its time is not in these searches.

## Reproduce

```bash
python scripts/triage/mesh_digest.py --checkout <worktree of one side> --corpus-root <corpus> <sha12> ...
```

Run it for the 1,381 Dev parts on both sides and join by `sha12`.
