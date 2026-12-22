---
sources:
  - docs/evidence/data/n504-pair-summary.csv
  - docs/evidence/data/n504-revision-pairs.csv
  - docs/evidence/data/n504-revision-pairs-raw.csv
---
# N-504: revision pairs of public CATParts, byte diff (2026-12-21)

Issue #885. Incomplete: no pair with a located parameter change was produced.

## Question

Among consecutive revisions of one public `.CATPart`, which pairs change only
a localised part of the file, and does one pair change a parameter value?

## Method and reproduce

- Sources: the Dev split of the committed `manifests/revision-manifest.csv`
  (176 `.CATPart` paths, 511 consecutive pairs), plus the new repositories of
  the N-806 harvest (#929). Each new repository's `.CATPart` paths were
  queried with `gh api repos/<repo>/commits?path=<path>`; every one of the 23
  paths has a single commit, so it contributes no pair.
- Selection: pairs whose two blob sizes differ by under 5% and at most 64 KB,
  with both blobs at most 900 KB, ordered by relative size delta.
- Download: `scripts/triage/n504_pair_diff.py` fetches both blobs with
  `gh api -H 'Accept: application/vnd.github.raw'`, verifies each sha256
  against the manifest, and byte-diffs them in a temporary directory under
  `/tmp` (deleted per pair; no file entered the repository). A git-LFS
  pointer blob and an unreachable commit are recorded, not measured.
- `scripts/triage/filter_revision_pairs.py` keeps the measured `.CATPart`
  rows; `scripts/triage/n504_path_probe.py` probed one revision per path.

## Result

`docs/evidence/data/n504-pair-summary.csv`:

- 176 Dev `.CATPart` paths form 511 consecutive revision pairs; 315 were
  selected and downloaded, and 163 were measured (22 of them `.CATPart`).
- Of the 22 measured `.CATPart` pairs, 0 have under 1 KB of differing bytes
  and 1 has under 5% (`huanhuan233/CAAclean`,
  `fta_orphan_invalid_scaffold.CATPart`: 3098 differing bytes, changed share
  0.041876, changed span 71714 over 1099 runs).
- 115 pairs returned a git-LFS pointer (its oid equals the manifest sha256)
  and 37 returned HTTP 404 for the commit.
- 0 new-repository `.CATPart` paths have two or more commits.
- No parameter-change pair was located: the downloaded bytes were deleted
  after measuring, and the session closed before any pair was parsed with
  `catpart-describe`, `catpart-diff` or the spec-tree value reader.

## What this does NOT show

- No pair with a parameter change, old value, new value or byte offsets.
- The stream-splitting warning (a CATIA stream stored in separated pieces can
  make a raw diff look large) is not measured here; the high diff runs of the
  measured pairs are consistent with it but do not prove it.
- The LFS-backed CATParts could not be fetched through `gh api` (the contents
  API returns the pointer); their real revisions are unmeasured.
- Pairs above 900 KB per blob were not downloaded.

## Reopen criterion (ADR-0008)

Reopen when an LFS-free pair with a localised diff is found, or when a
CATPart repository with several commits per path appears.

## Sources

- `docs/evidence/data/n504-pair-summary.csv`
- `docs/evidence/data/n504-revision-pairs.csv`
- `docs/evidence/data/n504-revision-pairs-raw.csv`
- `scripts/triage/n504_pair_diff.py`
- `scripts/triage/filter_revision_pairs.py`
- `scripts/triage/n504_path_probe.py`
