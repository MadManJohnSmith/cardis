---
sources:
  - docs/evidence/data/dyn-848-n232-section-profiles.csv
  - docs/evidence/data/dyn-848-n232-vertex-records.csv
---
# dyn-848: WT15x54 / WT18x179.5 / C10x15.3 vertex records form closed section profiles, not solids (2026-12-17)

Issue #815 (N-232, parent #813); map #798.

## Question

The seven Dev parts of the #815 list carry `05 08 01` vertex records without an
`01 06` pool. Do those records decode as the structural section outlines named
by the models, making the parts profile-only documented negatives, or are they
a solid whose mesh route is missing? A positive profile answer is a documented
negative with the outline drawn from the decoded vertices; a negative answer
would require a mesh route.

## Method and reproduce

The frame is the seven Dev parts listed in issue #815 (sha256 order), all
sha256-verified against `manifests/corpus-manifest.csv`; held-out v2 is never
opened (ADR-0005). The re-measurement here ran locally on the corpus root
`/home/alan/dev/catpart-corpus`.

`scripts/triage/build_dyn848_n232_section_profiles.py --scan --corpus-root DIR`
locates the `CATStdCont` store with the shipped
`catpart.geometry.store.locate_store` and walks the `05 08 01` records inside
the located body. Each record is `05 08 01` followed by three little-endian
`f32` coordinates (15 bytes). Contiguous runs are grouped; a run of `N`
records whose four preceding bytes are `02 01 04 <N>` is the section-profile
outline. For each profile the builder records planarity (`z` all zero),
closure, bounding box, shoelace area and perimeter, and decodes the record
offsets into the vertex CSV. It writes:

- `docs/evidence/data/dyn-848-n232-section-profiles.csv` (one row per part);
- `docs/evidence/data/dyn-848-n232-vertex-records.csv` (one row per in-body
  vertex record);
- `docs/evidence/data/dyn-848-n232-section-profiles.svg` (the three section
  outlines drawn from the vertex CSV);
- the Result table below.

`--check` reads the committed CSVs only and validates the frame, the metric
recomputation from the vertex CSV, the SVG and the table without corpus
access.

```sh
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn848_n232_section_profiles.py \
    --scan --corpus-root /home/alan/dev/catpart-corpus
PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn848_n232_section_profiles.py --check
```

## Result

<!-- dyn-848:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | model | profile_vertices | extra_vertex_records | node_records | width_mm | height_mm | area_mm2 | perimeter_mm | profile_kind | all_z_zero | closed | verdict | reason |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 4e8feabe34c9 | WT15x54 | 10 | 0 | 13 | 266.065002 | 378.841003 | 10476.092471 | 1267.493547 | tee | yes | yes | documented-negative | profile-only |
| 550e4e2673be | 511.000_NOTE A | 0 | 0 | 236 |  |  |  |  | none |  |  | documented-negative | no-profile-vertices |
| 65564a9bbcaf | WT18x179.5 | 10 | 0 | 13 | 424.941986 | 474.980011 | 34571.366606 | 1766.366292 | tee | yes | yes | documented-negative | profile-only |
| 853788c3cb1f | WT15x54 | 10 | 0 | 13 | 266.065002 | 378.841003 | 10476.092471 | 1267.493547 | tee | yes | yes | documented-negative | profile-only |
| 9fa8cb5a11b7 | WT18x179.5 | 10 | 0 | 13 | 424.941986 | 474.980011 | 34571.366606 | 1766.366292 | tee | yes | yes | documented-negative | profile-only |
| be3ff6914600 | WT15x54 | 10 | 0 | 13 | 266.065002 | 378.841003 | 10476.092471 | 1267.493547 | tee | yes | yes | documented-negative | profile-only |
| e1cef8ab71c5 | C10x15.3 | 12 | 2 | 13 | 65.989197 | 254.000000 | 2962.040517 | 729.984155 | channel | yes | yes | documented-negative | profile-only |
<!-- dyn-848:result-table:end -->

**All seven parts are documented negatives.** Six are `profile-only`; the
seventh, `511.000_NOTE A`, has no profile vertices in its located store body.

### WT15x54 (3 copies)

All three WT15x54 files (`4e8feabe34c9`, `853788c3cb1f`, `be3ff6914600`)
decode to the same ten-vertex closed `z=0` tee outline (`same_profile_as_first
= yes`): width `266.065002`, height `378.841003`, area `10476.092471`,
perimeter `1267.493547`. The run prefix is `02 01 04 0a` in each file, and the
outline has the wide bottom flange, narrow web and two tapered fillet
transitions. Each part has 10 profile vertices, 0 extra vertex records and 13
node records.

### WT18x179.5 (2 copies)

Both WT18x179.5 files (`65564a9bbcaf`, `9fa8cb5a11b7`) decode to the same
ten-vertex closed `z=0` tee outline (`same_profile_as_first = yes`): width
`424.941986`, height `474.980011`, area `34571.366606`, perimeter
`1766.366292`. The run prefix is again `02 01 04 0a`; each has 10 profile
vertices, 0 extra vertex records and 13 node records.

### C10x15.3 (1 copy)

C10x15.3 (`e1cef8ab71c5`) decodes to a twelve-vertex closed `z=0` channel
outline with run prefix `02 01 04 0c`: width `65.989197`, height `254.000000`,
area `2962.040517`, perimeter `729.984155`. The channel shows a full-height
back web, top and bottom flanges and two inner transition bevels. It also
carries two extra vertex records with the different prefix `00 01 04 02`,
repeating the first two channel endpoints; they are not part of the profile
outline and are marked `extra` in the vertex CSV. It has 12 profile vertices, 2
extra vertex records and 13 node records.

### 511.000_NOTE A (1 copy)

`511.000_NOTE A` (`550e4e2673be`) has no profile: its located `CATStdCont`
body carries zero `05 08 01` vertex records and 236 `04 04 fd ff` node records.
The 25 raw `05 08 01` matches in the file lie outside the located store body
(`raw_vrec_hits_file` versus `raw_vrec_hits_body`); its verdict is
`documented-negative` with reason `no-profile-vertices`.

The outlines in `dyn-848-n232-section-profiles.svg` are drawn directly from the
profile vertices. The vertex CSV has 64 rows: 62 profile vertices plus 2 extra
records, all with `z = 0`. The six profile runs in the seven parts have the
`02 01 04 <N>` count prefix matching their run length (`02 01 04 0a` for the
ten-vertex tees and `02 01 04 0c` for the twelve-vertex channel).

## What this does NOT show

* It decodes only the `05 08 01` vertex records in the located `CATStdCont`
  body. It does not decode faces, loops or a solid topology; the fact that the
  six outlines are closed planar profiles is evidence that these parts carry a
  sketch/profile, not proof that no other container hides a solid.
* The `511.000_NOTE A` body's 236 `04 04 fd ff` node records are counted but
  not classified; the `25` file-wide `05 08 01` hits outside the body are
  byte-pattern matches, not profile vertices.
* No exporter or decoder code changed and no L2/L3/exact-STEP rate moves; no
  mesh route was attempted for the profile outlines.
* Only the seven Dev parts are in frame; held-out v2 was not opened (ADR-0005).
* The structural-section names are the file names; no external steel-section
  table is used to fit or validate the dimensions.

## Reopen criterion (ADR-0008)

Reopen if a later part in the family carries a vertex record whose run is not a
closed planar profile, or if a decoder builds a solid from a `02 01 04 <N>`
profile run; re-run the builder against the updated manifest/corpus and
compare the committed CSVs with `--check`. A new member of the family also
reopens the frame if it has a different vertex-run structure.

## Sources

- `docs/evidence/data/dyn-848-n232-section-profiles.csv` (7 rows, generated)
- `docs/evidence/data/dyn-848-n232-vertex-records.csv` (64 rows, generated)
- `docs/evidence/data/dyn-848-n232-section-profiles.svg` (generated outlines)
- `scripts/triage/build_dyn848_n232_section_profiles.py`
- `docs/evidence/data/dyn-151-store-probes.csv`,
  `docs/evidence/data/dyn-151-store-probes-blocks.csv`,
  `docs/evidence/data/dyn-129-census.csv`
- `manifests/corpus-manifest.csv`
- `docs/evidence/2026-12-12-dyn-151-l2-store-probes.md`
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`,
  `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #815
