# dyn-814: template library index, 20 Dev parts for pad, pocket and hole (N-532) (2026-12-14)

Issue #894, prep for #87 (create files from templates).

## Question

Which 20 small Dev CATParts form the first template library for #87,
covering at least three feature types (pad, pocket, hole) as the reader
sees them today: by feature name and by decoded parameter name?  The
deliverable is an index (descriptions + sha256), not the binaries:
`docs/evidence/data/dyn-814-template-library-index.csv`.  The bytes stay
in the corpus; resolve a row with `grep ^<sha256> manifests/corpus-manifest.csv`.

## Method and reproduce

```sh
python scripts/triage/build_dyn814_template_library_index.py --corpus-root <dir containing corpus/>
```

The script reads the manifest, the committed fitness report of the last
accepted run (`fitness/reports/20261212T020324Z-9a461f.json`) and the
Dev files, decodes each candidate with the typed spec-tree decoder
(`catpart.parametric.scan_spec_tree`, dyn-19) and writes the CSV.  No
file under `src/` changes and nothing is written to the corpus.

Selection rule (deterministic):

1. Manifest rows are filtered to `split == dev` and `kind == part` before
   any path is built.  No held-out file is opened (ADR-0005).
2. Known-good: the part is L1 `clean` with L2 `pass` in run
   `20261212T020324Z-9a461f`.  #87 starts from a known-good file and its
   generated parts must round-trip L1/L2, so a template must pass both.
3. The file's sha256 must equal the manifest's (none differed).
4. A part covers a type when both hold: a decoded feature item has that
   type by name (`Pad`, `Pad.1`, `Pad1`; the decoder's feature law) and a
   decoded parameter name of the type's family is present (`Prism_` for
   pad and pocket, `Hole_` for hole; `docs/evidence/data/spec-tree-parameter-vocabulary.csv`).
   The second condition keeps only parts with a value a later edit could
   target.
5. Round-robin over pad, pocket, hole, in that order: each turn takes the
   smallest covering part (`size_bytes`, then `sha256`) not yet chosen,
   until 20 are chosen.  "Small" is this order: each type's turns take
   its smallest eligible parts.

## Result

The script prints the cohort (all Dev CATParts were present locally,
1,381/1,381, and every sha256 matched the manifest):

| | pad | pocket | hole |
|---|---|---|---|
| known-good parts with the feature name | 569 | 285 | 126 |
| ... and a decoded family parameter (eligible) | 73 | 17 | 31 |
| index rows picked for the type (`picked_for`) | 7 | 7 | 6 |
| index rows covering the type (`feature_types`) | 17 | 7 | 6 |

Known-good Dev parts: 1,280.  All 20 rows are L1 clean / L2 pass,
55,308 to 156,007 bytes.  Every pocket row except one
(`PartWithPlaneAndSketchForSectionView.CATPart`) and 4 of the 6 hole rows
also cover pad under rule 4, so pad coverage (17) exceeds its 7 turns.  The decoded
family parameters on the 20 rows are `Prism_EndLimit_Length` (all pad and
pocket rows), `Prism_ThickThin2` (3 rows) and `Hole_Depth`,
`Hole_Diameter`, `Hole_DiameterThread`, `Hole_THDepth` (every hole row).

CSV columns: `rank`, `sha256`, `repo`, `path`, `size_bytes`,
`detected_version`, `picked_for`, `feature_types` (the types the part
covers under rule 4), `feature_items` (decoded feature-name items per
type), `parameter_names` (every distinct decoded parameter name),
`fitness_run`, `l1_classification`, `l2_status`, `description` (generated
from the other columns).

`tests/test_dyn814_template_library_index.py` reads only the CSV and the
manifest, so it runs in CI without the corpus: every sha256 is a Dev
CATPart of the manifest with the same repo, path and size; the index has
20 distinct rows and covers pad, pocket and hole.

## What this does NOT show

- That CATIA opens or updates any of these parts, or an edit of them:
  no CATIA session was used (#82 is the oracle).
- Which feature a parameter belongs to.  The decoder emits no parent/child
  link (L-02), and `Prism_` is shared by pad and pocket, so on a part with
  both a pad and a pocket `Prism_EndLimit_Length` is not attributed to the
  pocket.  `feature_items` counts framed names, not feature instances.
- Release spread: 18 of the 20 rows have `detected_version` `unknown`
  (CAA sample files); the other two are V5R15 and V5R17.  The rule ranks
  by size only and does not balance releases or repositories: all 20
  rows come from two repositories of CAA documentation samples (18 from
  `SSadayuki/B31CAADoc`, 2 from `zhoujason457-stack/CAA_PrjSrc`).
- Anything about the held-out split.
