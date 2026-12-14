# N-622: the T1/T2 point-grid route on the Dev corpus (dyn-819, 2026-12-14)

Issue [#908](https://github.com/MadManJohnSmith/catpart-parser/issues/908)
(parent #80). The laws registry row "T1/T2 point-grid meshing"
(`docs/evidence/data/phase4-laws-registry.csv`) says: "grid scan ran on 232
parts; candidates on 1 part, which the gate refused (grid-candidates-refused);
meshed on 0". The issue asks to inspect that refused candidate and to retire
the route (`grid.scan_part`, `grid._relaxed_triangles`, the export's
`_grid_fallback`, in Python and Rust) with baseline A byte-identical, or to
keep it with the reason.

This is a local measurement, not a fitness row. It does not replace the
owner's fitness run (ADR-0003) and moves no L1/L2/L3 scalar (ADR-0001).

## Decision

**Kept.** Retiring it would leave every Dev export byte-identical, but the
evidence that it changes nothing outside Dev is missing, so the decision waits
for the owner's run. The route stays pinned by its existing named fixtures.

## Question

1. On how many Dev parts does the export reach `grid.scan_part`, and on how
   many does it find a shaped candidate, refuse one, call
   `_relaxed_triangles`, or emit the grid mesh?
2. Where is the census's one refused candidate?
3. How many Dev parts carry grids at all, whatever rung owns their export?

## Method and reproduce

- Code: `main` @ `17e0349`. Manifest rows filtered to `split == dev` and
  `kind == part` before any path is built: 1,381 parts, all present under the
  local corpus root. No held-out file was opened, decoded or downloaded
  (ADR-0005).
- Route firings, local only and not committed: in one process per worker,
  `grid.scan_part`, `grid._admit` and `grid._relaxed_triangles` are wrapped
  (the same entry points as `scripts/triage/p4_route_firings.py`), then
  `catpart.geometry.export._export_data` runs on every part (4 processes).
  Per part: whether the scan ran, its `shaped` / `meshed` / `refused` /
  `relaxed` counts, the `_relaxed_triangles` calls, and whether the summary
  carries `point-grid-meshed` or `grid-candidates-refused`.
- Latent grids, local only: `grid.scan_part` and `surface.scan_part` called
  directly on every part's bytes, outside the export's rung order. This shows
  which parts carry grids that the route would mesh if it were reached.
- Check of the hooks: on the fixtures the wrappers fire as expected
  (`geometry-point-grid`: 1 scan, 2 shaped, 1 meshed, 1 refused, 1 relaxed,
  1 `_relaxed_triangles` call, `point-grid-meshed` in the summary;
  `geometry-point-grid-stalled`: 1 shaped, 1 refused, 1 relaxed, 16
  triangles). A zero on the corpus is a zero, not a missed hook.

Data: `docs/evidence/data/dyn-819-n622-grid-route-firings-dev.csv`, one row
per Dev part: export status, the summary's route blocks (`export_blocks`), the
route counters inside the export (`grid_scan_reached`, `reached_shaped`,
`reached_refused`, `relaxed_calls`, the two warnings) and the latent census
(`latent_*`, `surface_candidates`).

## Result

Measured on 1,381 of 1,381 Dev parts (1,352 export, 29 refuse with
`missing-geometry-store` or `empty-geometry-store`, as on `main`).

### Inside the export (the route as it runs)

| Counter | Parts |
|---|---:|
| export reaches `grid.scan_part` | 223 |
| … with at least one point run (`carriers > 0`) | 145 |
| … with a shaped (`>= 3x3`) grid | **0** |
| a candidate refused by a gate | 0 |
| `_relaxed_triangles` called | 0 |
| `point-grid-meshed` in the summary | 0 |
| `grid-candidates-refused` in the summary | 0 |

The 223 reached parts are in 7 repositories. 194 of them export through a
later rung (`seebody_gp` 94, the display route 86, `bagrep_face_gp` 14) and
29 refuse. On every one the scan returns an empty census, and an empty census
adds nothing to any later rung's summary: the `grid-candidates-refused`
warning and the display block's `grid_shaped` / `grid_refusals` are written
only when `has_candidates` is true. So the route does not change any Dev
export on `main`, and retiring it would leave baseline A byte-identical on
Dev.

### The census's refused candidate

It does not recur on Dev. The registry figure is from
`p4_route_firings.py` on `98ca056` (`src/` = `e18e832`) over all 1,442 parts,
Dev and held-out; this note sees 223 Dev scans, none with a candidate. The
candidate part is therefore either one of the 61 held-out parts (not opened
here, ADR-0005), or a Dev part that a change after `e18e832` moved to an
earlier rung. `98ca056` is not in this clone's history (the history was
squashed), so the old run cannot be replayed to tell which. The issue's "inspect
the 1 refused candidate" cannot be done on Dev.

### Latent grids (outside the rung order)

129 Dev parts in 8 repositories carry at least one shaped grid
(`SSadayuki/B31CAADoc` 80, `povdoigt/SP-02` 34,
`zhoujason457-stack/CAA_PrjSrc` 5, `hssnadr/HTBX_01Ressources` 4,
`huanhuan233/CAAclean` 2, `Apoloo13/ASE_III` 2, `Dictor/HaneulMyo` 1,
`dolganin/SO_SPIDAR300` 1): 1,087 shaped grids, 608 admitted, 319 refused
(stalled stations 197, stalled columns 86, degenerate cells 24,
non-monotone 6, non-uniform 6), 251 recovered by the relaxation, 160
duplicates. The route would mesh 119 of these parts (52 with at least one
relaxed grid). None reaches it: 110 export a store or composite mesh first, and
19 export through the a5/E5 surface route (`surface_tessellation`). That
matches `docs/evidence/data/e5-surface-ab.csv`, where the former grid
adopters (`07d3c70b`, `0f0ff88b`, `153a33fb`, …) moved from
`point-grid-meshed` to `bspline-surface-tessellated`.

So the route is a last-rung fallback that today has no Dev part to catch, not
code that has nothing to read.

## Why it is kept

- **Outside Dev is unmeasured.** The census's one candidate is not on Dev at
  `main`. If it is a held-out part that still reaches the scan, its summary
  carries `grid-candidates-refused` and the display block's `grid_shaped` /
  `grid_refusals`, and retiring the route would change that export. Only the
  owner's run can measure held-out (a new baseline-B row). The benchmarks
  (Audi, Ducati, the submarine), which #80 asks about, are not on this machine
  either.
- **Ambiguous means keep.** #80 says "evaluate; do not delete blindly". A
  retirement that is byte-identical on Dev and unmeasured elsewhere is that
  case.
- **It is already pinned.** The two named fixtures exercise both arms:
  - `geometry-point-grid`: one meshable 4x5 net and one stalled 5x5 net, so
    the admitted arm and the relaxation arm both run (`point-grid-meshed`,
    `grid-candidates-refused`, 48 triangles). In the fidelity export matrix.
  - `geometry-point-grid-stalled`: the stalled net alone, recovered by the
    relaxation (16 triangles, 15 vertices). In the fidelity matrix.
  - Python: `tests/test_grid_meshing.py` (scan, relaxation unit laws and both
    exports). Rust: `port/src/geometry/grid.rs` unit tests
    `scan_part_meshes_the_synthetic_grid` and
    `stalled_station_rows_relax_to_the_real_grid`.

This change adds no fixture. It names this note and the fixtures in the
`scan_part` comment of both twins (`src/catpart/geometry/grid.py`,
`port/src/geometry/grid.rs`). `src/` changes by comments only.

## Baseline A

`main` (`17e0349`) against this branch, locally, on all 1,381 Dev parts: the
SHA-256 of the `build_inspect_report` JSON (sorted keys), of the
`build_export` summary JSON (sorted keys) or the error class plus the hash of
its detail, and of the PLY bytes.
All 1,381 rows are identical in all three columns (1,352 exports with a PLY,
29 refusals with the same class and detail, 1,381 inspect documents). The two
per-part hash tables are byte-identical files (SHA-256 `8d256b5d…`).

## What this does NOT show

- Which part holds the census's refused candidate, or whether it is held-out.
- Anything about held-out v2 or the external benchmarks.
- Whether any of the 129 latent grid parts would export better through the
  grid route than through the rung that owns it today.
- The instrumentation covers the export path (`_export_data`), not the
  viewer's face-tracking export; both call the same `_grid_fallback`.

## Corrections to earlier records

- The comment on `geometry-point-grid-stalled` in `tests/fixtures_gen.py`
  still says the fixture raises `untriangulable-grid`. Since the T1
  relaxation (#59, 2026-11-20) it exports 16 triangles
  (`test_stalled_grid_relaxes_instead_of_staying_blank`). This change leaves
  that comment alone (out of scope).
- The registry files under `docs/evidence/data/` are add-only
  (`docs/agents/protected-paths.txt`), so this change does not edit the grid
  row. On `main`, the Dev part of its "232 scans, 1 candidate" reads 223
  scans and 0 candidates.

## Reopen criterion (ADR-0008)

Retire the route in Python and Rust together (`scan_part`'s mesh branch,
`_admit`, `_triangulate`, `_relaxed_triangles`, `GridScan`, the export's
`_grid_fallback` and the `grid_scan` threading into the later rungs, the two
fixtures and their parity rows; keep `regions`, `_records`, `iter_runs` and
`fit_shape`, which `display`, `surface`, `e5_planar`, `face_gp` and the
`brep` modules use) when the owner's run of `p4_route_firings.py` on `main`,
over all 1,442 parts and the benchmarks, shows grid candidates on 0 parts.

## Sources

- Code: `src/catpart/geometry/grid.py` (`scan_part`, `_admit`,
  `_relaxed_triangles`), `src/catpart/geometry/export.py` (`_grid_fallback`
  and the later rungs that read `grid_scan`), `port/src/geometry/grid.rs`,
  `port/src/geometry/export.rs` (twins).
- `docs/evidence/2026-11-19-grid-meshing.md`,
  `docs/evidence/2026-11-20-t1-grid-relaxation-t2-display.md`.
- `docs/evidence/2026-11-29-phase4-fidelity-and-laws.md` §4 (the earlier
  firings census, `scripts/triage/p4_route_firings.py`).
- `docs/evidence/data/e5-surface-ab.csv`.
- `docs/evidence/data/dyn-819-n622-grid-route-firings-dev.csv`.
