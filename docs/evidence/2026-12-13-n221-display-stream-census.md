# N-221: do the 16 no-geometry parts carry a display stream? (2026-12-13)

**Status**: census delivered; answer **no display stream above 1 KB in any
of the 16 parts**. Under the rule fixed before the run, 2 parts answer
"yes" only because each holds a `CATCGRCont` block of 898 and 907 bytes;
that block is in 98.6% of all Dev parts with a median of 376 bytes, so it
is the ordinary CGR container stub, not a tessellation. No decoder changed,
no metric moved. Issue #811, parent #810 (N-220), map #798.

## Question

#811 asks whether the 16 parts that L2 classes as `probado-sin-geometria`
keep a tessellated display stream apart from the exact B-rep (container
names with `CGR`, `Vis` or `Graphic`): list every container per part with
its size, flag the large ones, and say yes or no per part.

## Sources and scope

- `manifests/corpus-manifest.csv`, Dev part rows only. A held-out row is
  skipped before its path is built; no held-out file was opened.
- All 1,381 Dev parts were present and matched their manifest sha256
  (the 69 Dev files that changed at their source were recovered byte-exact
  from that repository's history). The 16 target parts are the three lists
  in #811.
- Decoder read, never changed: `scripts/triage/decode_container_payloads.py`
  (`scan_file`: the container-name table and the `CATStorageProperty`
  storage blocks, each with its payload region and size).

## Method

`scripts/triage/n221_display_stream_census.py --corpus-root <corpus>`
writes three CSVs under `docs/evidence/data/`:

- `n221-display-containers.csv`: every table record and every storage
  block of the 16 parts, with region start, size, boundary kind and the two
  flags below.
- `n221-display-parts.csv`: one row per part with the yes/no answer.
- `n221-dev-block-names.csv`: for every block name, how many of the 1,381
  Dev parts carry it and its size range, so "rare" has a measured meaning.

Rules, written into the script before the run:

- `display_name`: a record or block whose name contains `CGR`, `Vis` or
  `Graphic`, any size.
- `rare_over_1kb`: a block larger than 1,024 bytes whose name is carried
  by fewer than 5% of Dev parts.
- A part answers "yes" when any of its rows has either flag.

`--check` re-derives every flag and per-part answer from the CSVs without
the corpus; `--selftest` runs the census on synthetic blocks.

## Results

| Parts | Answer | Why |
|---|---|---|
| 14 | no | no `CGR`/`Vis`/`Graphic` name; no block over 1 KB with a rare name |
| 2 (`cab3b6f2e49a`, `e2e24efd2331`) | yes (by name only) | one `CATCGRCont` block each, 907 and 898 bytes |

- **Display-named blocks are small and ordinary.** `CATCGRCont` is in 1,361
  of 1,381 Dev parts, size median 376 bytes, max 45,922. The two hits sit
  below the issue's 1 KB floor. Applying that floor to the name rule, the
  answer is no for all 16.
- **No rare block over 1 KB.** The only names in these parts carried by
  fewer than 5% of Dev parts are `CATCameraContainer` (9 parts) and
  `CATStrBehaviourCont` (9 parts); neither is over 1 KB here.
- **The large blocks are the usual ones.** 69 blocks exceed 1 KB:
  `CATPart` (15), `CATProdCont` (13), `CATIA` (12), `CATTTRSCont` (11),
  `CGMGeom` (11), `CameraStartupContainer` (3), `CATSeeBodyCont` (3),
  `CATPrtCont` (1).
- **A lead, not a claim:** 13 of the 16 carry a `CGMGeom` block of
  440–6,942 bytes, below the Dev median of 7,151. These parts are
  `missing-geometry-store` in L2, so the block exists but holds little.
  What it holds is not decoded here.
- **The 2 table-less parts** (`cab3b6f2e49a`, `e2e24efd2331`, the
  `CAAMaiUdfForMfgHole*` pair of #812) have no container-name table but do
  have storage blocks (11 and 10), which the census lists.
- **Sizes not measured for 11 blocks in 3 parts.** For `ca047ae9ad9e`
  (all 8 blocks; the file holds its block run twice), `c807a7adb074` and
  `6f71ac5eba3f`, the decoder's region ends at the header dword8 tail,
  which lies before the block, so the CSV records a negative size. Those
  blocks count by name only; none of their names is a display name.

## What this does NOT show

- A "no" covers storage blocks and table records. Bytes outside storage
  blocks are not inspected, so a tessellation stored elsewhere would not be
  seen.
- A "yes" is a name and a size, not a decoded mesh.
- This is a triage census, not a fitness row (ADR-0003): it moves no L1,
  L2, L3 or exact-STEP number.

## For N-220 (#810)

#811 reports: no candidate display stream above 1 KB in any of the 16
parts. #812 (the point-run scan) is the other input the owner decision
waits on.
