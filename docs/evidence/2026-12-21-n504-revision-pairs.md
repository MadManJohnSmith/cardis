---
sources:
  - docs/evidence/data/n504-revision-pairs.csv
  - docs/evidence/data/n504-public-pairs.csv
  - docs/evidence/data/n504-parameter-changes.csv
---
# N-504: revision pairs of public CATParts (#885)

Started on 2026-12-21, finished on 2026-12-22.

## Question

Issue #885 asks for two things among the revisions of one public `.CATPart`:

1. at least 30 pairs whose change is local, under 1 KB;
2. one pair where a changed parameter value is located.

## Result

1. **No measured pair of CATIA saves has a local change.** The smallest one needs 1,466
   deleted and 1,466 inserted bytes, on a file of 36,695 bytes. This is the exact minimum. It
   covers the 3,068 [derived: 427 + 2,644 - 3 synthetic] measured pairs, not the
   275 [derived: 84 + 191] that are too large.
2. **18 changed values are located**, in 18 pairs of one repository,
   `tgenovese/hailfire-catia`. In four of them the old and the new value are also
   an end of the exported solid, before and after.

| | Dev | Public, outside the corpus |
| :--- | ---: | ---: |
| Pairs | 511 | 2,855 |
| Measured | 427 | 2,644 |
| Over 3 MB, not measured | 84 | 191 |
| Same content (moved to Git LFS) | 0 | 19 |
| Not a CATIA file | 0 | 1 |
| Under 1 KB | 0 | 2, both synthetic |
| Smallest change of a CATIA save (bytes) | 2,048 or more | 1,466 |
| Pairs with a readable design parameter | 0 | 108 [derived: rows with parameters_a > 0] |
| Pairs with a changed design parameter | 0 | 18 |

The two pairs under 1 KB are test fixtures of `cadmpeg/cadmpeg`, which its own
code writes. CATIA did not save them. The third pair of that repository, of 1,045
bytes, is of the same kind and does not count as the smallest change either.

### The clearest pair

`parts/bounding-box.CATPart`, from `1bcac797` to `48c1ad80`:

- `Prism_EndLimit_Length` is 65.0 at byte 11,361 of the old file and 70.0 at byte
  11,334 of the new one.
- The exported solid ends at z = -65.0 before and at z = -70.0 after. Its x and y do
  not change.

`elec-motors` (5.0 to 3.0) and `frame-elec-holder` (2.5 to 3.0) agree with their solids
in the same way, and so does `Sense` in `diabolo` (11.75 to 11.85). In `elec-mcu`, `elec-power` and `elec-standard` only the new value is
an end of the solid. The commit of these three says "Shorter standoffs", and each
value gets smaller. The first located `Prism_EndLimit_Length` of a file can belong to
another pad.

## Method and reproduce

- **Dev pairs:** the consecutive revisions of one path in the Dev rows of
  `manifests/revision-manifest.csv`.
- **Public pairs:** every commit that changes a `.CATPart` in the 451 repositories of
  N-806 (#929), each pair of blobs once. A repository is left out whole if any of its
  blobs, in the tree or in the history, is in `manifests/heldout-v2-manifest.csv`. That
  leaves out six repositories; none of their files was opened.
- **Size of a change:** the smallest edit that turns one file into the other by deleting and
  inserting bytes at any place, from their longest common subsequence. The size is the larger of
  the two counts. A moved block counts as deleted and inserted. Counts under 2,048 bytes are
  exact. For the rest the CSV has only a lower bound, `at_least`.
- **Parameters:** `scan_spec_tree`. `viewAngle`, `focus` and `zoom` are left out: they are
  the camera of the saved view, and most pairs with a readable value change them. Values
  are compared to 9 digits, because a save also moves the last bits.
- **Second reading:** the extents of the exported mesh, before and after.

```
python scripts/triage/n504_revision_pairs.py fetch --cache DIR
python scripts/triage/n504_revision_pairs.py measure --cache DIR
python scripts/triage/n806_public_search.py search --work DIR
python scripts/triage/n806_public_search.py list --work DIR
python scripts/triage/n504_public_pairs.py measure --work DIR
```

The Dev files went to a cache outside the repository. The public files were read in memory
and not stored. The registry runs `--check` of both `n504` scripts.

This replaces two earlier measures. The run of 2026-12-21 compared bytes at equal offsets, where
one inserted byte makes the rest of the file look different. The first version of this note
counted scattered edits several times: it gave 3,139 bytes for a pair that needs 1,550. The
review of `claude` on #1183 found that.

A Git LFS pointer is compared with the held-out v2 list before its file is downloaded. No pair
had a held-out file.

## What this does NOT show

- Which bytes hold the design and which are rewritten on every save. That needs two saves
  of a part with no change between them, made on purpose.
- That the located offset is the copy that CATIA reads. The same eight bytes appear up to
  120 times in one file, and `scan_spec_tree` gives its names as candidates.
- Why only `hailfire-catia` has readable changes. The Dev revisions have none.
- The pairs with a file over 3 MB, other branches than the default one, and public files
  that were renamed.

## Reopen criterion (ADR-0008)

The first half of #885 reopens if someone saves one part twice in CATIA with a single change
and the two files differ by less than 1 KB.
