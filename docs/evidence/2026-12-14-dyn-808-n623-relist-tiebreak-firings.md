# N-623: the #70 relist skip and the #72 tiebreak on the Dev corpus (dyn-808, 2026-12-14)

Issue [#909](https://github.com/MadManJohnSmith/catpart-parser/issues/909)
(parent #80). The laws registry records both routes as "never invoked"
(`docs/evidence/data/phase4-laws-registry.csv`, row "Fase 3 relist skip (#70)
and width tiebreak (#72)"). The issue asks to retire them in Python and Rust
with baseline A byte-identical, or to keep them with a named fixture. This note
measures, on the full Dev corpus, whether each arm runs and whether it changes
an export.

This is a local measurement, not a fitness row. It does not replace the
owner's fitness run (ADR-0003) and moves no L1/L2/L3 scalar (ADR-0001).

## Question

1. Does the #70 relist third pass (`decode_composite_store(..., _relist_skip=True)`
   and the `relist_skip` arm of `_triangulate`) run on any Dev part?
2. Does the #72 raw-vs-flat absorption tiebreak in `_decode_node_mixedwrite`
   run on any Dev part, and does it change the export?

## Method and reproduce

- Code: `main` @ `7582553`. Manifest rows filtered to `split == dev` and
  `kind == part` before any path is built: 1,381 parts, all present under the
  local corpus root. No held-out file was opened, decoded or downloaded
  (ADR-0005).
- Instrumentation, local only and not committed: a copy of `src/` with
  counters added to `src/catpart/geometry/composite.py` at these points, then
  `catpart.geometry.export._export_data` on every part (4 processes), the
  counters read per part:
  - `_triangulate`: the `relist_skip` arm (`relist_forced += 1`) and the
    keep arm (`primary_kept += 1`);
  - `decode_composite_store`: each evaluation of the relist gate
    (`chosen_stats = mesh.mesh_stats(...)`), whether the chosen mesh is not
    manifold, whether `primary_loop_kept` is set, entry into the third pass,
    candidate judged, candidate adopted;
  - `_decode_node_mixedwrite`: each raw claim that reaches the tiebreak
    (`rate >= RAW_FIT_RATE and asc >= RAW_FIT_RATE`), the raw region not
    absorbing its pool, a flat reading existing, and the flip to flat.
- Effect of the tiebreak: the same export on the parts where it flips, once
  with `main` and once with a local copy where the tiebreak's `if` is
  disabled (`if False and not _region_absorbs(pts, poolv)`).
- Check of the counters: on the synthetic fixtures the counters fire as
  expected (`geometry-composite-law-primary-keep-relist`: third pass entered,
  1 forced skip, adopted; `geometry-composite-law-mixedwrite-flat-tiebreak`:
  2 flips), so a zero on the corpus is a zero, not a missed hook.

Data: `docs/evidence/data/dyn-808-n623-relist-tiebreak-firings-dev.csv`, one
row per Dev part (`sha256`, `repo`, export status and the counters above).

## Result

Measured on 1,381 of 1,381 Dev parts (1,352 export, 29 refuse with
`missing-geometry-store` or `empty-geometry-store`, as on `main`).

### #70 relist skip (and L1.1, which lives inside it)

| Counter | Events | Parts |
|---|---:|---:|
| relist gate evaluated (one composite store decoded through the seam) | 1,015 | 1,015 |
| keep arm on the seam-off registry pass (`seam_area=None`) | 16 | 14 |
| chosen mesh not manifold at the gate | 0 | 0 |
| `primary_loop_kept` set at the gate | 0 | 0 |
| third pass entered (`_relist_skip=True`) | 0 | 0 |
| `relist_skip` arm in `_triangulate` | 0 | 0 |
| candidate adopted | 0 | 0 |

The gate needs a not-manifold chosen mesh with a kept primary loop. Neither
half occurs on Dev: the 14 parts (all `povdoigt/SP-02`) with a kept loop on the
seam-off pass keep none on the seam pass, and no gated store is not manifold.
The route does not run on Dev, so retiring it would leave baseline A
byte-identical.

It is kept anyway. Its only measured population is external: the submarine
snapshot (`docs/evidence/2026-11-21-phase3-l3-residue.md`: 117 of 357
not-manifold parts resolved, net +80 L2 there on 2026-11-21). That snapshot is
not on this machine, so whether the route still adopts there on `main` is not
measured here. Removing it without that run would be a blind deletion (#80:
"evaluate; do not delete blindly"). It stays pinned by the existing fixture
`geometry-composite-law-primary-keep-relist` (Python and Rust, N-610 #902),
and the code comment in both twins now names this note and the fixture.

### #72 raw-vs-flat absorption tiebreak

| Counter | Events | Parts |
|---|---:|---:|
| raw claim reaches the tiebreak | 44 | 15 |
| raw region does not absorb its pool | 8 | 2 |
| a flat reading exists | 8 | 2 |
| flip to flat | 8 | 2 |

The 15 parts with a raw claim are in 4 repositories (`Apoloo13/ASE_III` 7,
`SSadayuki/B31CAADoc` 4, `hssnadr/HTBX_01Ressources` 2, `povdoigt/SP-02` 2).
The 8 flips are on 2 parts, both `povdoigt/SP-02`, 4 nodes each.

The tiebreak changes the export of both parts:

| Part (sha12) | Tiebreak | Vertices | Triangles | Boundary edges | Manifold |
|---|---|---:|---:|---:|---|
| `4f3ac4728a38` | on (`main`) | 4,847 | 8,871 | 689 | yes |
| `4f3ac4728a38` | off | 4,711 | 8,743 | 557 | yes |
| `57d4b85846f5` | on (`main`) | 1,618 | 2,429 | 689 | yes |
| `57d4b85846f5` | off | 1,482 | 2,301 | 557 | yes |

So the tiebreak is not dead code. It is kept, and this change adds the named
fixture it had none of:

- `geometry-composite-law-mixedwrite-flat-tiebreak` (`tests/fixtures_gen.py`):
  the raw box store with one stray triple after the region and the trail
  escape after that triple. The raw start rule claims start 52, 12 bytes past
  the flat reading at `counts_end + 4`, and its reading misses the pool corner
  `points[0]`. With the tiebreak the flat reading wins and the closed box
  exports (`identity-mixedwrite-reps`, `rep_laws` flat 1). With the tiebreak
  disabled the same file exports 0 triangles (`no-surface-display`).
- Python: `test_composite_mixedwrite_flat_tiebreak_exports_the_flat_reading`
  and `test_decode_node_mixedwrite_tiebreak_arms`
  (`tests/test_composite_export.py`); both fail with the tiebreak disabled.
- Rust: `mixedwrite_tiebreak_prefers_the_absorbing_flat_reading`
  (`port/src/geometry/composite.rs`, same payload bytes; fails with the
  tiebreak disabled), and the fixture joins the fidelity fixture matrix
  (`scripts/fidelity_run.py`, stage 2): 421/421 rows match.

### Baseline A

`src/` changes only by comments, so the decode is unchanged. Compared locally,
`main` (`7582553`) against this branch, on all 1,381 Dev parts: the SHA-256 of
the `build_inspect_report` JSON (sorted keys), of the `build_export` summary
JSON (sorted keys) or the error class plus the hash of its detail, and of the
PLY bytes.
All 1,381 rows are identical in all three columns (1,352 exports with a PLY,
29 refusals with the same class and detail, 1,381 inspect documents). The two
per-part hash tables are byte-identical files (SHA-256 `5a60c16c…`).

## What this does NOT show

- Nothing about the submarine snapshot or any other external benchmark
  (Audi, Ducati, the Dodge store the #72 comment cites): none is on this
  machine.
- Nothing about held-out v2.
- Whether the tiebreak's choice is the better reading on the 2 Dev parts.
  With it they export 128 more triangles and 132 more boundary edges; both
  readings are manifold. This note does not judge which surface is right.
- The instrumentation covers the export path (`_export_data`), not the
  viewer's face-tracking export; both call the same `decode_composite_store`.

## Corrections to earlier records

- The registry row names the #72 code site as "the width-rank tiebreak
  (composite.py:102-126)". The #72 tiebreak is the raw-vs-flat absorption
  tiebreak in `_decode_node_mixedwrite` (its own comment says "Fase 3 L2
  (#72, the S6 Dodge store anatomy)"); the width-rank tiebreak is a different
  rule.
- `docs/evidence/2026-11-29-phase4-fidelity-and-laws.md` §4 says #72 "rides
  on" the relist skip and is never invoked. It does not ride on it: it runs in
  the mixed-write node decode, on 15 Dev parts, and flips 2.
- The registry files under `docs/evidence/data/` are add-only
  (`docs/agents/protected-paths.txt`), so this change does not edit them. The
  owner decides whether a new registry version records these readings.

## Reopen criterion (ADR-0008)

- Relist: retire it in Python and Rust when the owner's submarine run on
  `main` shows the third pass adopting on 0 parts (`p4_route_firings.py`
  `relist` column, or the `primary-loop-relist-skip` warning).
- Tiebreak: retire it only if a fitness row shows the 2 Dev parts (and any
  benchmark part it flips) export no worse without it.

## Sources

- Code: `src/catpart/geometry/composite.py` (`_triangulate`,
  `decode_composite_store`, `_decode_node_mixedwrite`),
  `port/src/geometry/composite.rs` (twins).
- `docs/evidence/2026-11-21-phase3-l3-residue.md` (the submarine L1 numbers).
- `docs/evidence/2026-11-29-phase4-fidelity-and-laws.md` §4 (the earlier
  firings census, `scripts/triage/p4_route_firings.py`).
- `docs/evidence/data/dyn-808-n623-relist-tiebreak-firings-dev.csv`.
