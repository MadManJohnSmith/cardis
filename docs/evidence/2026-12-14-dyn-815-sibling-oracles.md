# dyn-815: free sibling oracles next to the Dev CATParts in their source repos (2026-12-14)

Issue #924 (N-801), parent #923; feeds #912 and #83 under ADR-0010.

## Question

The Dev CATParts were harvested from public GitHub repositories. Some of
those repositories also hold STEP, IGES, STL, OBJ, 3MF, VRML or Parasolid
files with the same base name as a CATPart: exports their authors made, most
likely from CATIA itself. Which Dev parts have such a sibling, and where?

## Method and reproduce

`scripts/triage/build_dyn815_sibling_oracles.py`:

1. reads `manifests/corpus-manifest.csv` and keeps the `split == dev` rows
   before anything else; the 12 repositories of those rows are the only
   ones listed, and only their 1,381 Dev CATParts are matched;
2. lists each repository's git tree at the branch of the rows'
   `source_url`, read-only, one repository per second, with no blob
   downloaded (trees cached under `/tmp`, outside the repo);
3. checks that the tree holds the Dev bytes at the manifest path: the
   tree's blob id must equal the git blob id of the Git LFS pointer
   computed from the manifest's sha256 and size, or of the local Dev file
   (used only when its sha256 matches the manifest);
4. for a part whose bytes match, adds every other `.CATPart` path of the
   tree with the same blob id (the manifest keeps one path per sha256 and
   counts the rest in `copies`);
5. pairs each Dev path with every tree file of extension `.stp .step .stl
   .igs .iges .obj .3mf .wrl .x_t` whose base name (file name without its
   last suffix, case-folded) is the same, and flags whether the sibling sits
   in the same directory (`same_dir`).

Nothing is written about a tree file that does not pair with a Dev CATPart.
The held-out rows are dropped by the split filter, the held-out repository
is not among the 12, and no held-out file or tree was read.

How the trees were read. The issue names the GitHub git trees API through
`gh api`; this session's token can read only this repository (the API
answered 403 for the source repositories). The same tree objects were read
from anonymous blobless, depth-1, bare clones (`git clone --filter=blob:none
--depth 1`, lazy blob fetch switched off before `git ls-tree -r`). That
carries commit and tree objects only, so blob sizes are unknown and
`size_bytes` is empty. `--source api` runs the API route and fills the
sizes where a token can read the repositories; the tree ids in the table
are the same either way.

```sh
python scripts/triage/build_dyn815_sibling_oracles.py --corpus-root /path/to/corpus/root
python scripts/triage/build_dyn815_sibling_oracles.py --source api --corpus-root /path/to/corpus/root
python scripts/triage/build_dyn815_sibling_oracles.py --check
```

The build writes `docs/evidence/data/dyn-815-sibling-oracles.csv` (one row
per (Dev part, sibling) pair: `catpart_sha256`, `repo`, `catpart_path`,
`catpart_via` = `manifest` or `blob-copy`, `catpart_tree_status`,
`sibling_path`, `extension`, `size_bytes`, `same_dir`),
`docs/evidence/data/dyn-815-repo-trees.csv` (one row per repository, with
the tree id) and the tables below. `--check` needs neither network nor
corpus: it validates every pair against the Dev manifest (Dev sha256, same
repository, equal base names, listed extension, `same_dir` recomputed),
recomputes the per-repository pair counts and these tables from the two
CSVs, and writes nothing. It is registered in `scripts/triage/checks.toml`.
Re-listing the trees is the build itself and is not in the gate.

## Result

<!-- dyn-815:result-table:begin (written by the builder from the CSVs; do not edit) -->

Dev parts with at least one sibling: **114 of 1,381**; with a sibling in the same directory: **66**; of those, with the Dev bytes verified at the manifest path (`same-bytes`): **66**. Pairs: 290.

| Repository | Branch | Tree | Dev parts | same-bytes | differs | unverified | absent | Blob copies | Parts with sibling | same dir | Pairs |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `AmedeoPelliccia/Robbbo-T_OLD` | `main` | `ee11a196bf5d` | 1 | 1 | 0 | 0 | 0 | 0 | 1 | 1 | 1 |
| `Apoloo13/ASE_III` | `main` | `d60931bb1f27` | 99 | 37 | 61 | 0 | 1 | 0 | 2 | 2 | 2 |
| `DLR-AMR/t8data` | `main` | `66b04f59e4cd` | 1 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `Dictor/HaneulMyo` | `master` | `192ae2d9b6bf` | 4 | 4 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `HOLYNOTBAD/holydrone` | `main` | `285e0b16a6cf` | 7 | 7 | 0 | 0 | 0 | 0 | 2 | 1 | 4 |
| `SSadayuki/B31CAADoc` | `main` | `1c0721cfd96d` | 534 | 534 | 0 | 0 | 0 | 37 | 0 | 0 | 0 |
| `dolganin/SO_SPIDAR300` | `master` | `05f5ded33871` | 63 | 63 | 0 | 0 | 0 | 2 | 0 | 0 | 0 |
| `engine0751/Parametric-Assembly-Generator-Drawing-Automation-VBA-` | `master` | `ce35b897d3f5` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `hssnadr/HTBX_01Ressources` | `master` | `adb8f9b2aa0f` | 111 | 111 | 0 | 0 | 0 | 1 | 1 | 1 | 1 |
| `huanhuan233/CAAclean` | `main` | `ae1a73277dc6` | 51 | 51 | 0 | 0 | 0 | 1 | 2 | 0 | 2 |
| `povdoigt/SP-02` | `main` | `0e878fcef577` | 472 | 472 | 0 | 0 | 0 | 70 | 106 | 61 | 280 |
| `zhoujason457-stack/CAA_PrjSrc` | `main` | `9a93000679bc` | 38 | 38 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |

Pairs by sibling extension (parts = distinct Dev sha256):

| Extension | Pairs | Parts | same-dir pairs | same-dir parts |
|---|---:|---:|---:|---:|
| `.stp` | 148 | 49 | 38 | 28 |
| `.step` | 1 | 1 | 1 | 1 |
| `.stl` | 125 | 80 | 38 | 38 |
| `.igs` | 1 | 1 | 1 | 1 |
| `.3mf` | 15 | 13 | 9 | 9 |

`size_bytes` is empty: the trees came from blobless clones (`--source git`).

No pair for: `.iges`, `.obj`, `.wrl`, `.x_t`.

<!-- dyn-815:result-table:end -->

Reading the tables:

* **66 Dev parts have a sibling in the same directory**, the strong
  pairing: 61 in `povdoigt/SP-02` (all under `CATIA/`, `.stp`, `.stl` and
  `.3mf`), 2 `.stp` molds in `Apoloo13/ASE_III`, 1 `.step` in
  `AmedeoPelliccia/Robbbo-T_OLD`, 1 part with both `.igs` and `.stp` in
  `HOLYNOTBAD/holydrone`, and 1 `.stl` in `hssnadr/HTBX_01Ressources`.
  Every one of the 290 pairs has `catpart_tree_status = same-bytes`: the
  CATPart next to the sibling is the Dev bytes today.
* **48 more parts pair only across directories** (114 in all). These are
  weaker: in `povdoigt/SP-02` most cross-directory siblings sit under other
  `CATIA5`/`CATIA6`/`CATIA7` snapshot folders or under `IMPRESSION/`, and may
  export another revision of the part. The two `huanhuan233/CAAclean` pairs
  are the exception worth a look: their `.stp` files sit in a folder named
  `catia_r21_exported`, i.e. labelled as CATIA exports of these test parts.
* `Apoloo13/ASE_III` holds other bytes than the Dev file at 61 of its 99
  manifest paths and no blob at one (the source changed after the harvest);
  none of the 290 pairs comes from those parts.
* No `.iges`, `.obj`, `.wrl` or `.x_t` sibling exists for any Dev part.
* Sizes are unknown here, so whether a sibling is stored through Git LFS
  (`HOLYNOTBAD/holydrone`, `Apoloo13/ASE_III`, `hssnadr/HTBX_01Ressources`,
  `dolganin/SO_SPIDAR300`, `Dictor/HaneulMyo` and `DLR-AMR/t8data` serve LFS
  CATParts) is not known; a raw download of an LFS-tracked sibling would
  return a pointer.

## What these pairs are (ADR-0010)

ADR-0010 lists the substitutes the project uses because CATIA is not
available. These siblings are a further substitute of the same kind, with
its limits stated here:

* For **#912** (STEP references in `benchmark_ground_truth.py`): the
  same-directory `.stp`/`.step`/`.igs` siblings (29 distinct parts) are
  candidate STEP references, and the `.stl`/`.3mf` ones (38 parts; one part
  has both kinds) candidate mesh references for `area_ratio`/Chamfer/Hausdorff.
* For **#83** (exact geometry): a same-directory STEP sibling is a
  candidate exact-geometry reference on parts already in Dev. ADR-0010's
  consequences measure #83 against the nine TR-1700 exports only, so
  counting a sibling there is an extension of that ADR for the owner to
  accept, not something this note establishes.
* What the pairing does not establish: that the sibling was exported from
  these bytes (a name match is not provenance; a newer or older revision
  can share the name), which CATIA release or settings wrote it, its units,
  or that it is not an LFS pointer. ADR-0010 asks every substitute oracle
  to state what it does not discriminate; each pair is a lead until the
  file is fetched, read with OCCT and checked against the part's bbox. No
  sibling was downloaded or opened here.
* All pairs are Dev. Any number measured on them is a Dev number and moves
  no fitness metric (ADR-0001, ADR-0003).
