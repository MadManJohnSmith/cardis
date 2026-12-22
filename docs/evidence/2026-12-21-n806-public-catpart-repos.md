---
sources:
  - docs/evidence/data/n806-public-catpart-repos.csv
  - docs/evidence/data/n806-public-parts.csv
  - docs/evidence/data/n806-reserved-repos.csv
---
# N-806: public CATPart repositories outside the corpus (#929)

Started on 2026-12-21, finished on 2026-12-22.

## Question

Which public GitHub repositories have `.CATPart` files and are not in
`manifests/corpus-manifest.csv`, and which of them does the owner admit?

## Result

1. **The candidate list has 451 repositories with 15,980 `.CATPart` files.** The first
   list, of 2026-12-21, had four repositories.
2. **Six of the 451 must stay out.** They hold copies of held-out v2 files (44, column
   `heldout_blobs`). The other 445 have 9,917 files, and 65 of the 445 declare a licence that
   GitHub recognises.
3. **The owner admitted the parts of the first list on 2026-12-22**, with or without a
   licence, up to 22, on the corpus machine only and never published. This follows the
   rule of 2026-11-29 for held-out v2 (`docs/design/heldout-v2.md`, section 4).
4. **20 of them are real parts**, and `n806-public-parts.csv` pins them to a commit and a blob:
   19 of `vishnubalu1757-spec/CATIA-Models` and 1 of `RiyanJamy/PyCatia`. The files of
   `MLYengineering/catre` stay out, because its Python generator writes them. There were two in
   the first list, and there are three at the pinned commit.
5. **The owner set the unopened repositories aside on 2026-12-22**, for a future held-out set.
   The reserve is `n806-reserved-repos.csv`: 385 repositories with 7,411 files. **Do not open,
   decode or inspect a file of them.**

The other 66 repositories of the list are not in the reserve:

- the six with held-out v2 copies;
- 52 with files that were read, here or for N-504 (#885);
- six whose owner also has a repository that was read, because held-out sets are split by
  owner (`docs/design/heldout-v2.md`, section 4);
- two with copies of files that were read.

Nothing outside the 20 pinned parts enters the corpus without a new decision.

## Next step, on the corpus machine

```
python scripts/triage/n806_public_parts.py --corpus-root ~/dev/catpart-corpus
cardis-fitness --manifest manifests/corpus-v2-manifest.csv \
    --corpus-root ~/dev/catpart-corpus --fitness-dir fitness/corpus-v2
```

The first command fetches the 20 parts, checks each blob, skips a file that the corpus or
held-out v2 already has, and writes the new manifest. The second one is the new baseline
(ADR-0005). It does not replace the official rates.

`manifests/corpus-manifest.csv` stays as it is. With 20 invented rows added to it, 123 of
the 440 registry checks fail, because the committed evidence counts its rows.

## Method and reproduce

```
python scripts/triage/n806_public_search.py search --work DIR
python scripts/triage/n806_public_search.py list --work DIR
python scripts/triage/n806_public_search.py reserve --work DIR
```

1. `search` runs 26 repository searches (the script has the list) and keeps up to 1,000
   hits of each: 4,029 repositories. The first list read 100 hits of six searches.
2. `list` leaves out the 136 repositories of owners in the corpus, in held-out v2 or in
   its candidate pool, before it clones anything. It reads the tree of the other 3,893
   from a clone without blobs. Two of them were not readable.
3. The blob ids of each tree and of every change in its history, also of deleted files, are
   compared with the held-out v2 manifest. This compares ids and opens no file.
4. `reserve` keeps the repositories that share no owner and no blob with one that was read or
   that has a held-out copy. The reserve is frozen: the script does not write over it, and
   `list` and `n504_public_pairs.py` skip its owners. `--check` fails if one of them appears
   among the read ones.

`kaiolafketelhut/oeneye-suite`, of the first list, came from a code search. Its only
`.catpart` has 55 bytes of text.

## What this does NOT show

- That the files are CATIA saves. `cadmpeg/cadmpeg`, for example, has synthetic fixtures.
- How many are copies of a corpus part: the corpus manifest has no blob ids. The 9,917
  files have 9,428 different blobs inside their repositories.
- Repositories that no search returned, other branches than the default one, and held-out
  copies stored in Git LFS, whose blob id is the one of the pointer.
- The licence of each file. The column has the licence that GitHub reports for the
  repository.

- That the reserved files are good test parts. Nobody has looked at them, so their versions and
  sizes are unknown.

N-504 read files of 49 repositories, the ones in `n504-public-pairs.csv`. Its script now skips
the reserve.

## Reopen criterion (ADR-0008)

Reopen when the owner wants more of these repositories in the corpus or in a new held-out
set.
