---
sources:
  - docs/evidence/data/n806-public-catpart-repos.csv
  - docs/evidence/data/n806-public-parts.csv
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
4. **20 of those 22 are real parts**, and `n806-public-parts.csv` pins them to a commit
   and a blob: 19 of `vishnubalu1757-spec/CATIA-Models` and 1 of `RiyanJamy/PyCatia`.
   The other two are of `MLYengineering/catre`, and its Python generator writes them.

The decision covers only those parts. The rest of the 451 repositories are candidates, and
nothing of them enters the corpus without a new decision.

## Next step, on the corpus machine

```
python scripts/triage/n806_public_parts.py --corpus-root ~/dev/catpart-corpus
cardis-fitness --manifest manifests/corpus-v2-manifest.csv \
    --corpus-root ~/dev/catpart-corpus --fitness-dir fitness/corpus-v2
```

The first command fetches the 20 parts, checks each blob, skips a file that the corpus or
held-out v2 already has, and writes `manifests/corpus-v2-manifest.csv`. The second one is
the new baseline (ADR-0005). It does not replace the official rates.

`manifests/corpus-manifest.csv` stays as it is. With 20 invented rows added to it, 123 of
the 440 registry checks fail, because the committed evidence counts its rows.

## Method and reproduce

```
python scripts/triage/n806_public_search.py search --work DIR
python scripts/triage/n806_public_search.py list --work DIR
```

1. `search` runs 26 repository searches (the script has the list) and keeps up to 1,000
   hits of each: 4,029 repositories. The first list read 100 hits of six searches.
2. `list` leaves out the 136 repositories of owners in the corpus, in held-out v2 or in
   its candidate pool, before it clones anything. It reads the tree of the other 3,893
   from a clone without blobs. Two of them were not readable.
3. The blob ids of each tree and history are compared with the held-out v2 manifest. This
   compares ids and opens no file.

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

N-504 (#885) read files of 49 of these repositories to measure their revisions. They are the
ones in `n504-public-pairs.csv`, and they can no longer be a held-out set.

## Reopen criterion (ADR-0008)

Reopen when the owner wants more of these repositories in the corpus or in a new held-out
set.
