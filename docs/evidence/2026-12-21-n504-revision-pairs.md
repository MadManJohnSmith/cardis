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

1. **No real pair has a local change.** The smallest one has 3,139 bytes that the
   other save lacks, in 123 separate runs, on a file of 48,759 bytes. So
   the byte size of a change does not show how small the edit was.
2. **18 changed values are located**, in 18 pairs of one repository,
   `tgenovese/hailfire-catia`. In three of them the old and the new value are also
   the end of the exported solid, before and after.

| | Dev | Public, outside the corpus |
| :--- | ---: | ---: |
| Pairs | 511 | 2,891 |
| Measured | 414 | 2,644 |
| Over 3 MB, not fetched | 84 | 191 |
| Commit or file no longer public | 13 | 0 |
| Same content (moved to Git LFS) | 0 | 55 |
| Not a CATIA file | 0 | 1 |
| Under 1 KB | 0 | 2, both synthetic |
| Smallest change of a CATIA save (bytes) | 4,159 | 3,139 |
| Fewest runs of a CATIA save | 142 | 123 |
| Pairs with a readable design parameter | 0 | 108 [derived: rows with parameters_a > 0] |
| Pairs with a changed design parameter | 0 | 18 |

The two pairs under 1 KB are test fixtures of `cadmpeg/cadmpeg`, which its own
code writes. CATIA did not save them.

### The clearest pair

`parts/bounding-box.CATPart`, from `1bcac797` to `48c1ad80`:

- `Prism_EndLimit_Length` is 65.0 at byte 11,361 of the old file and 70.0 at byte
  11,334 of the new one.
- The exported solid ends at z = -65.0 before and at z = -70.0 after. Its x and y do
  not change.

`elec-motors` (5.0 to 3.0) and `frame-elec-holder` (2.5 to 3.0) agree with their solids
in the same way. In `elec-mcu`, `elec-power` and `elec-standard` only the new value is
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
- **Size of a change:** the bytes of one file outside every run of 16 or more bytes that
  the other file also has. Inserted bytes do not shift the rest. Moved and
  repeated bytes count as shared, so the figure is a lower bound.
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

This replaces the partial run of 2026-12-21, which compared bytes at equal offsets. There
one inserted byte makes the rest of the file look different.

## What this does NOT show

- Which bytes hold the design and which are rewritten on every save. That needs two saves
  of a part with no change between them, made on purpose.
- That the located offset is the copy that CATIA reads. The same eight bytes appear up to
  120 times in one file, and `scan_spec_tree` gives its names as candidates.
- Why only `hailfire-catia` has readable changes. The Dev revisions have none.
- Pairs over 3 MB, other branches than the default one, and renamed files.

## Reopen criterion (ADR-0008)

The first half of #885 reopens if someone saves one part twice in CATIA with a single change
and the two files differ by less than 1 KB.
