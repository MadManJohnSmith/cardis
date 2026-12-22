---
sources:
  - docs/evidence/data/n806-public-catpart-repos.csv
---
# N-806: public CATPart repositories not in the corpus manifest (2026-12-21, #929)

## Question

Which public GitHub repositories hold `.CATPart` files and are not in
`manifests/corpus-manifest.csv`? This is only a candidate list: nothing is
added to the corpus or to `manifests/`, which the owner decides under ADR-0005.

## Method and reproduce

Read-only `gh api` / `gh search` with the existing login.

1. Code search: `gh api 'search/code?q=extension:CATPart&per_page=100&page=N'`
   (4 pages; 370 hits, 14 repositories, 13 of them already in the manifest).
2. Repository search, the Phase-0 queries: `gh search repos <q> --limit 100
   --json fullName,defaultBranch,pushedAt,license` for `catia`, `catpart`,
   `catia v5`, `catproduct`, `catia model`, `catia design` (287 unique
   repositories).
3. Tree listing of every repository not already excluded:
   `gh api 'repos/<owner>/<repo>/git/trees/<branch>?recursive=1'`, counting
   blobs whose path ends in `.catpart` (case-insensitive) and summing their
   sizes; metadata from `gh api repos/<owner>/<repo>`.

Excluded, and why:
- the 13 repositories of the corpus manifest (they are already ours);
- all 54 repositories of the held-out v2 candidate pool
  (`docs/evidence/data/phase4-heldout-candidates-census.csv`, the pool that
  `docs/design/heldout-v2.md` froze into held-out v2, reserve and over-cap)
  and the owners named there (SheydaKarimabadi, papucsebastian,
  vigneshravi-design, SimonLhoest), plus `Guilherme115/Motor-V6` (the
  current held-out). None of their files was opened, listed or decoded here.

## Result

| repo | CATPart files | total CATPart bytes | licence | default branch | last push | found by |
| :--- | ---: | ---: | :--- | :--- | :--- | :--- |
| vishnubalu1757-spec/CATIA-Models | 19 | 5258181 | none | main | 2026-12-13T02:48:34Z | repository search + tree |
| RiyanJamy/PyCatia | 1 | 362311 | none | main | 2024-12-03T08:52:20Z | repository search + tree |
| MLYengineering/catre | 2 | 127545 | Apache-2.0 | main | 2026-12-21T20:49:14Z | repository search + tree |
| kaiolafketelhut/oeneye-suite | 1 | 55 | none | master | 2026-12-03T10:12:17Z | code search |

The CSV has one row per repository.

## What this does NOT show

- No file was downloaded, opened or decoded, so nothing is known about their
  versions, validity or parameter content; the 55-byte `mains/main.catpart`
  of `oeneye-suite` is almost certainly not a CATPart.
- Code search only sees indexed files of default branches: repositories whose
  CATParts live on other branches, are over the indexing size limit or are
  Git-LFS pointers can be missed.
- Counts and sizes are the default-branch tree at scan time, not a pinned
  commit; they can change.
- Licence is the repository's declared licence (`none` when GitHub reports
  none), not a per-file statement.

## Reopen criterion (ADR-0008)

Reopen when the owner wants a repository admitted to the corpus (ADR-0005),
or when a new code-search query or indexing change surfaces a repository not
in this list.

## Sources

- `docs/evidence/data/n806-public-catpart-repos.csv` -- the four candidates.
- `scripts/triage/n806_tree_scan.sh` -- the tree scan as run.
- `manifests/corpus-manifest.csv` -- the repositories excluded as ours.
- `docs/evidence/data/phase4-heldout-candidates-census.csv` -- the excluded
  held-out v2 pool.
