# dyn-822: "Is it really empty?" render check for the 72 empty-mesh parts (2026-12-14)

Issue #931 (N-808), parent #923; leads go to #813.

## Question

Today's 72 Dev L2 failures of class `empty-mesh` export zero triangles.
Do the float-triple runs in their bytes (the dyn-151 point-run heuristic)
draw a recognisable shape when plotted, i.e. is there geometry the decoder
does not read? One manual verdict per part: shape visible yes/no.

## Frame

The 72 rows of `docs/evidence/data/dyn-810-p50-negative-map.csv` with
`l2_class_today = empty-mesh` (dyn-129 frame, pinned run
`20261212T020324Z-9a461f`): 39 `reference-plane-only`, 21 `no-e5-geometry`,
10 `e5-candidate-no-link`, 2 `e5-candidate-0xf1`. All 72 are Dev rows of
`manifests/corpus-manifest.csv` (the script filters `split == dev` first);
no held-out file was opened. dyn-151 measured point runs for the 21
`no-e5-geometry` parts only, and only inside located store spans; this
note scans every byte of all 72 files.

## Method

`scripts/triage/build_dyn822_empty_mesh_render_check.py --scan`:

* a point is the dyn-151 `_is_point` predicate: three finite little-endian
  float32 values, each `1e-2 < |v| < 1e5`; runs are maximal at a 12-byte
  stride, found at every byte offset (checked equal to dyn-151's
  `point_run` on sample files);
* a run longer than 50 points is kept; a run whose bytes overlap a longer
  kept run by half or more (the same array read at another float phase) is
  dropped as a phase duplicate (372 dropped);
* a run with half or more of its points on `x ~ y ~ z` (within 5%) is a
  monotone scalar array read as triples; it stays in the run CSV with
  `plotted = no` and is left out of the plot (127 runs, all in
  `PalmDown5motors2`);
* the other runs are drawn as three orthographic projections (XY, XZ, YZ),
  one PNG per part, plus a sheet of the 12 longest runs for a part with
  more; PNGs went to `/tmp/n808-png/` and are not committed.

Each PNG was then looked at by eye; `shape_visible` and `description` in
the part CSV are that manual judgement. `--check` re-derives nothing
from it: it checks the CSV columns, that the part list is the 72 dyn-810
rows, that each verdict is `yes`/`no` with a description, and that the run
counts agree between the two CSVs.

```sh
PYTHONPATH=src python scripts/triage/build_dyn822_empty_mesh_render_check.py \
    --scan --corpus-root /path/to/corpus/root --png-dir /tmp/n808-png
python scripts/triage/build_dyn822_empty_mesh_render_check.py --check
```

A rescan keeps the judgement columns already in the CSV.

## Result

**3 of 72 show a shape; 67 do not.** 67 parts have no run longer than 50
points at all (all 12 `e5-candidate-*` parts, 38 of 39
`reference-plane-only`, 17 of 21 `no-e5-geometry`); 5 have runs.

| sha12 | part | runs > 50 (plotted) | longest | shape visible | what the plot shows |
|---|---|---|---|---|---|
| 314092359a7c | `CAAMaiDumpToolPath123` | 1 (1) | 87 | yes | 4 corners of a 270 x 150 rectangle at z=20 and a ~24-point circle (r ~25) at z=10 and z=20: a plate with a round pocket |
| 89fad3db7102 | `NewScrew` | 2 (2) | 81 | yes | half of a revolved screw: shank r ~4 along X -30..60, head r ~20 at X 60..74 about Y=0, Z=120; run 2 is the same shape with permuted axes |
| bad44bdf52f5 | `PalmDown5motors2` | 176 (49) | 9,305 | yes | dense vertex clouds of finger-segment and palm shells, 40-170 mm: a robotic hand |
| 498edddda534 | `BEAM` | 2 (2) | 437 | no | 2 distinct points repeated: a fill pattern |
| cab3b6f2e49a | `CAAMaiUdfForMfgHoleInstance` | 2 (2) | 93 | no | points on the planes x=-32 and x=-8, scattered in Y and Z, no outline |

All three "yes" parts are `no-e5-geometry` rows owned by #813 in dyn-810;
`PalmDown5motors2` is already dyn-151's strong case (pool, #814). Text of
the three decoder leads for #813 (not filed; for the owner):

1. `CAAMaiDumpToolPath123` (314092359a7c): an 87-point float32 vertex list
   at byte 46,583 (not 4-aligned), in a part where dyn-151 located only the
   outer-wrapper trimmed span. The 16 bytes before it hold 0.2 and
   0.785398 (pi/4) as float32, plausibly tessellation sag and angle; the
   bytes after it continue with points whose z is 0 (-120, 60, 0), which the
   `|v| > 1e-2` predicate cuts, so the real array is probably longer. Lead: find the
   record that frames this array and its facet/index list.
2. `NewScrew` (89fad3db7102): two runs at bytes 29,520 (81) and 30,512
   (78), separated by points with a near-zero coordinate (~1e-15) that the
   predicate cuts; the span sits between two `00 ff e3 01` markers (at
   29,512 and 31,456). Lead: read the whole span between the markers
   as one vertex array and look for its index list.
3. `PalmDown5motors2` (bad44bdf52f5): 46 of the 49 spatial runs (93,337
   points) lie inside the dyn-151 `CATStdCont` store body
   (213,136,251..237,822,102), 3 runs (1,503 points) before it. The vertex
   arrays draw hand-shell geometry, which suggests the pool #814 tracks
   holds real vertex data rather than noise. Lead: look for the failure
   downstream of store location, in how these arrays are framed and
   indexed.

## Honest limits

* A visual judgement by one reader on 2D projections; "no" means no
  recognisable shape in runs of more than 50 dyn-151 points, not that the
  part has no geometry. Points with any coordinate at or below `1e-2`
  (e.g. on a coordinate plane), float64 arrays and big-endian data are not
  seen by this predicate.
* The scalar-sequence cut (`diag_fraction >= 0.5`) is a plotting filter;
  every run is still in `dyn-822-point-runs.csv`.
* The `PalmDown5motors2` overview PNG is stretched by a few 1e5 outliers;
  the verdict is from the 12-longest-runs sheet.
* No decode, no `src/` change, no metric moves; the local corpus count
  does not replace the owner's fitness run (ADR-0003).

## Data

* `docs/evidence/data/dyn-822-render-check.csv`: 72 part rows with run
  counts, the dyn-151 `point_run` where dyn-151 measured one, and the
  manual `shape_visible`/`description`.
* `docs/evidence/data/dyn-822-point-runs.csv`: 183 kept runs with offset,
  point count, distinct points, `diag_fraction`, `plotted` and bounding box.
