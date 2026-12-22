---
sources:
  - docs/evidence/data/archive-tags.csv
  - docs/evidence/data/archive-tags-retest.csv
---
# Review of the `archive/` tags before they are deleted (2026-12-22)

## Question

The repository has 1,007 `archive/` tags: the branches retired on 2026-11-29 and on 2026-12-16. The owner wants to delete them. Does any of them hold work that `main` lacks and that is still useful?

## Method and reproduce

1. **Is it in `main`?** Two independent ways. By history: ancestor of `main`, `git cherry`, and the state of the PR whose head is the tag. By content: every blob that the tag changes from its merge base is looked up among all the blobs of the history of `main`.

   ```sh
   git merge-base --is-ancestor <commit> origin/main
   git cherry origin/main <commit>
   git diff --raw --no-renames --no-abbrev "$(git merge-base origin/main <commit>)" <commit>
   git rev-list --objects origin/main
   ```

2. **Is the rest useful?** The code of each branch that is not in `main` ran on Dev parts, and `main` at e27f415f ran on the same parts. The 381 parts are all that downloaded with the right sha256 out of a seeded random draw of 200 plus the parts under 4 MB that the branches name (w18 and w11: all of them). For w24 the pairs are the Dev parts with an STL of the same name in the same directory (dyn-815).

3. **Is the record complete?** Every file that a tag has and that `main` never had is listed, and `git grep` looks for its name in `main`. This is how the four files of w16 were found: `main` had the code and cited notes and tables that it did not have.

Only Dev rows were read. No held-out v2 file or manifest row was opened.

## Result

`docs/evidence/data/archive-tags.csv` has one row per tag.

| State | Tags | Meaning |
|---|---:|---|
| `ancestor` | 887 | the commit is in the history of `main` |
| `squash-merged` | 77 | the head of a merged PR |
| `patch-equivalent` | 22 | every patch is in `main` under another commit |
| `merged-as` | 4 | the code is in `main`, rebased or merged with another branch; for w16 and w7b the notes were not, and they are saved here |
| `superseded` | 9 | `main` has another version that does the same or more |
| `discarded` | 1 | only regenerated CSVs |
| `not-in-main` | 7 | tested below |

All 960 tags of 2026-12-16 are in `main`. For 97 [derived: 120 commits outside the history of `main` minus the 23 with a blob that `main` never had] of the 120 [derived: 1007 - 887] commits outside its history, every changed file exists byte for byte in it.

### The seven branches that are not in `main`

| Branch | What it does | Test on Dev today | Decision |
|---|---|---|---|
| `marathon/w24-gt-normalization` | `--ref-scale auto` for `scripts/benchmark_ground_truth.py`: multiplies the reference by 1 or 10 | 38 pairs: factor 1 in 35, refused in 3, factor 10 in none | not needed |
| `marathon/w18-halfread-wider` | a gate on the wider reference width | the 5 parts that it studies pass L2 without it | not needed |
| `marathon/w11-analytic-surfaces` | a scanner for analytic surfaces in the 10 parts of class `undecoded-variant` | finds none; the 10 parts are `empty-geometry-store` in `main` | negative, kept here |
| `marathon/w19-stream-version` | a census of compressed streams and stream headers | 0 compressed streams in 381 parts | negative, kept here |
| `marathon/w26-empty-mesh-clusters` | clusters of the parts with an empty mesh | 141 of the 205 parts that downloaded pass L2 now | out of date |
| `marathon/w21-visual-qa` | three scripts for a visual review | the sampler finds no parts outside the host it was written on; no verdict was ever recorded | unfinished |
| `wip/marathon/w15-e5-tail` | probes of the `148`-byte tail and of the id graph of E5 surfaces | 1,550 of 1,587 records have the `148`-byte tail | figures corrected in `docs/evidence/marathon/w15-progress.md` |

- **w24:** where the factor is 1, the metrics equal those of `main`. The 3 refusals are pairs whose sizes differ by more than the tolerance of the branch, and there the branch gives no number. `main` gives one for two of them; for the third, `a7237029f4ac`, its run hit the time limit of the test. The only pair with a unit mismatch on record is the external Dodge file, which w20 already ruled out as a reference.
- **w19:** the original census found 0 verified compressed streams in 1,438 [derived: rows of the archived note] parts. It answers the "codec unknown" inference of `docs/evidence/2026-11-07-container-triage.md`: high entropy there is not compression by zlib, gzip, bzip2 or xz. It does not cover streams stored in several pieces (#1147).
- **w15:** on the same 381 parts, 188 [derived: 18 + 170 + 0] references miss inside their own region and 0 of them resolve at file level. The archived run, on more files, also resolved 0 (`docs/evidence/archive-tags/w15-e5-tail/e5-id-graph-claims.csv`).
- **w27** is `superseded`, not one of the seven, but its code is not in `main` line by line. It renames the skipped triangles of a strip so that the gate does not count them. `main` solved the same external snapshot in another way and passes more of it (dyn-146). One Dev part, `bad44bdf52f5`, still fails L2 for a skipped triangle; the code of w27 gives it no mesh at all.

### Notes and tables saved from the tags

Some branches had notes and tables that never reached `main`, even where the code did. They are in `docs/evidence/archive-tags/`, one directory per branch, byte for byte as in the tag. The `saved` column of `docs/evidence/data/archive-tags.csv` says which tag has a copy.

- **w16 (`w16-u4-curve-loops`)** is the one that `main` cites: `src/catpart/geometry/curves.py`, `docs/evidence/marathon/w17-progress.md` and dyn-189 name its note, its progress file and its two tables. They measure three external files (Motor, Audi R8, Aston Martin Vulcan), **not Dev parts**, so none of their figures is a rate of this project. They do not support the claim that dyn-189 found without a source: its two counts are not in these tables.
- **`w7b-head-ia`** explains the four patches that `main` took in 11c3b815, and **`b2-b3-variant-parts`** the reader that `main` has from 5c2640e9. `docs/evidence/2026-11-19-fidelity-close.md` cites the second one.
- **`corpus-routes`** is the source that `docs/corpus-report.md` names.
- **The others** (w11, w15, w18, w19, w26, w27, `b2-flat-pool`) are negatives or measurements of a version that is gone.

The notes have the extension `.md.txt` because they are old records and not evidence of today: they cite probes and tables that `main` does not have, and their figures were not measured again. That code, and the per-part tables of those branches, are only in the git bundle.

## What this does NOT show

- Nothing about the figures of the saved notes: they were copied, not checked.
- Nothing about commits that existed only on the owner's machine and were never tagged.
- The w11, w19 and w15 probes ran on the 381 parts, not on all of Dev. The figures of the original notes come from runs of 2026-11-22 and were not repeated in full.
- w24 was tested with STL references only.

## Reopen criterion (ADR-0008)

- **w24:** a Dev part whose reference is in other units. The factor must then cover inches too, which the branch does not.
- **w11, w19:** a part whose store holds an analytic surface record or a stream that a standard codec opens.

## Sources

- `docs/evidence/data/archive-tags.csv`: tag, commit, batch, state, PR and evidence
- `docs/evidence/data/archive-tags-retest.csv`: one row per part or claim
- `docs/evidence/archive-tags/`: the saved notes and tables
- `docs/BRANCH-ARCHIVE.md`
