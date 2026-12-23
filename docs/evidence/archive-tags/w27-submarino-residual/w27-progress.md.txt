# W27 marathon progress (the Submarino residual after W10/W17) — round v1

Branch `marathon/w27-submarino-residual`, base 4b1f35d (W10's
multi-region + seam laws, W17's container + U4-split laws included).
Worker W27, 2026-11-22. Bench state dir (not committed):
`~/.local/state/catpart-parser/w27/`. Every figure traces to the
committed probes (`scripts/triage/probe_w27_residual_deep.py`,
`scripts/triage/probe_w27_corpus_sweep.py`) and the evidence CSVs named
below.

## The 757-part head measurement (the brief's step 1)

The Submarino snapshot is back on-host (757 `.CATPart`s,
`/home/alan/bench-submarine/snapshot/`). The W1 probe
(`/home/alan/bench-submarine/baseline_probe.py`, same metric as the
683/703 rows) over the full snapshot at base 4b1f35d, 1 process,
streaming, 0 timeouts:

| metric | W10 head (11a7230) | 4b1f35d (W10+W17) | W27 head |
|---|---|---|---|
| L2 pass | 703/757 (92.87 %) | **715/757 (94.45 %)** | **734/757 (96.97 %)** |
| not-manifold | 20 | **8** | 4 |
| degenerate-triangles | 19 | 19 | 2 |
| empty-mesh | 13 | 13 | 13 |
| l2_status=fail rows | 2 | 2 | 2 |
| timeouts | 0 | 0 | 0 |

**W17's container front: +12 measured, all 6 single-node parts
included.** The 12 recovered at 4b1f35d vs W10's residue rows
(`docs/evidence/data/marathon-w10-tail-claims.csv`): LS-Valv-75 (the
projected head-record recovery), BW-Proa-A01B75, LS-Muzzle,
BW-chain-vertical (the container family), **and the 6 "single-node
brute-force negative" parts (MB-handwell-trpcgK, VM-Hydraulic_25,
MD-charging generator-A1/A3/B2/B4) — W10's unnamed family WAS the
container family** (their failing nodes decode under no
`(element_count, shift)` because they are `00 00 00 01` containers,
not table walks), plus BW-mechanisms-muzzle-YL and MB-hatch-tapa-MDC.
W17's projection (its progress note's "Reopening criteria" 1) is
measured, not projected anymore.

## The residual at 4b1f35d, measured (the brief's step 2)

The deep-dive probe (`probe_w27_residual_deep.py` — captures every
`decode_composite_store` call in the entry cascade, the adopted mesh's
edge-use histogram, the coordinate-duplicate census and the
degenerate-carrying loops by marker) over the 8 not-manifold + 19
degenerate-triangles parts:

- **19 degenerate-triangles parts are MANIFOLD meshes failing ONLY the
  counted degenerates** (the L2 gate checks manifold first — they
  passed it). Their adopted meshes carry 0 over-used edges (verified
  on Clock-485, reloj-rt8, MB-Unit-Air-Compss: `over-edges=0`); the
  degenerates come from PRIMARY strips/fans (0x42/0x4A/0x4C loops —
  the writer's strip convention), the same artifact class the extended
  family's member-filter law (2026-11-21, the Audi R8 forensics)
  already names instead of counting.
- **2 of the 8 not-manifold parts carry merged multi-region readings
  blocked ONLY by counted degenerates**: MD-Gear train-A1
  (`manifold=True, degenerate=32`) and MB-Torpedo-rail-Bow-YR
  (`manifold=True, degenerate=16`) — the adoption gate's
  `degenerate == 0` was the only blocker.
- **6 of the 8 not-manifold parts are the real-surface over-use
  family** (their merged readings carry `manifold=False` — kept
  over-use real surface: MB-chair-A, MB-tapis-H, MB-toilet-01,
  MD-filters-A1, VM-Door-cummins, motor-hp).

## The law landed: the primary-loop member filter (unit 1)

The extended family's member-filter law applied to the PRIMARY strips
and fans (`_triangulate.emit`): a degenerate member of a primary loop
is the writer's strip convention — the G3 F7 skip convention ALREADY
excludes it from the emission (`_loop_triangles` never appends it) —
so it is NAMED in `primary_loop_members_filtered` /
`primary-loop-members-filtered` and never counts as the L2 anomaly.
The W16 A4 split (`_loop_triangles_split` / port `loop_triangles_split`)
is the same enumeration, so **the emitted triangles are byte-identical
on every part whose emission the law does not re-route**; only the
counters and the gates that read them change (the merged reading's
adoption gate, the L1 relist candidate's degenerate condition).

- Python: `composite.py` `emit()` + the stat plumbing (the per-rep
  merge tuples in `_decode_reps`, `_decode_mixedwrite`,
  `_decode_per_rep`) + the export warning class + the schema enum.
- Port twin: `composite.rs` `emit()` (gated on `guard` — the extended
  lineage's counting enumeration stays: its record-level member filter
  reads `rec_st.degenerate`), `EmitState`/`Triangulation`/
  `CompositeInfo` fields, the info key skips None, the port warning.
- Tests: the strip/fan filter at the `_triangulate` level, the
  multi-region adoption unblocked by the filter
  (`test_composite_multiregion_primary_degenerate_member_is_filtered_
  not_blocking` — red under the pre-law counting), the b912cbef dedup
  fixture re-pinned under the new law (the pre-law pin
  `degenerate_triangle_count == 1` recorded as a dated correction);
  port twin `primary_degenerate_member_is_filtered_not_counted` (with
  the extended lineage's counting enumeration pinned unchanged).

## The route-order correction (unit 2) — the A/B caught it

The first A/B (`ab-post/`, +21 → 736/757) exposed a fidelity
regression the class census alone hid: **33 PASSING multi-period
parts changed their exported mesh** (BW-tank-ballast-bow-YL
110,038 → 5,574 triangles). Mechanism: on those bodies the base pass
ran registry → armed → dedup → relist → multi-region; the relist
candidate was declined at base ONLY by L1.1's `rel_degenerate == 0`
(the misresolved single-rep reading carried 6,108 counted degenerates
on BW-tank-ballast-bow-YL); with the filter zeroing that counter the
relist adoption (the skin of the MISRESOLVED single-rep reading) fired
BEFORE the multi-region route and pre-empted the designed per-period
reading. All 33 carry the multi-period signature (the
`composite-multiregion` warning at base; verified 33/33).

The correction keeps every committed condition and restores the
designed route: **the multi-region second chance now runs BEFORE the
L1 relist pass** (both twins). The relist pass's premises are
unchanged (still post-dedup, still only on the not-manifold residue,
all four conditions verbatim); when it adopts on a residue the
multi-region route already declined, the decline name
(`multiregion_declined`) rides the adopted emission's info. The
member-filter's L1.1 note: the trade's downside (an L2 gate failure)
no longer exists — the candidate's counted degenerates are zero and
its named members ride the new stat.

## Measured effect (the definitive A/B, 757 parts, route order fixed)

(Numbers from `ab-post2/` — the post-reorder probe; the class census
and per-part rows are committed as
`docs/evidence/data/marathon-w27-tail-claims.csv`.)

- **L2 pass 715 → 734 (+19), rate 94.45 % → 96.97 %**
- not-manifold 8 → 4; degenerate-triangles 19 → 2; empty-mesh 13
  unchanged; the 2 error rows unchanged; 0 timeouts
- the class census over all 757 rows: 17 designed
  degenerate-triangles → pass flips, 4 designed not-manifold → pass
  recoveries (MB-Torpedo-rail-Bow-YR and MD-Gear train-A1 through the
  DESIGNED multi-region adoption — the route-order correction moved
  MD-Gear train-A1 from the relist skin (2,574 tris, the first A/B) to
  the merged 3-rep reading (8,136 tris)), **0 class changes on the
  715 passers, 0 tri-count changes on same-class rows (the 33
  multi-period passers are back to their base emission)**
- the 2 remaining degenerate-triangles parts (BW-head-tubes-02/06,
  192 counted each) are the B-spline SURFACE route's tessellation
  skips (`bspline-surface-tessellated` — `surface/`, W15's module,
  outside W27's file scope): reopened named
- the 4 remaining not-manifold parts (MB-chair-A, MB-toilet-01,
  MD-filters-A1, VM-Door-cummins) are the real-surface over-use
  family: their merged readings carry `manifold=False` with the
  counted degenerates gone (0 counted, named members on the info), the
  kept over-use is real surface, and the relist/dedup candidates
  decline on the committed conditions — reopened named (a structural
  decode law for the fin/baffle family is the prerequisite, W10's
  negative shape)

## Parity, tests, gates

- Parity PLY byte-identical Py=Rust (the release `fidelity-cli export`
  vs `build_export`, sha256): the touched cohort (Clock-485,
  MB-Unit-Air-Compss, MD-Gear train-A1, MB-Torpedo-rail-Bow-YR,
  motor-hp) + 2 W1-B controls — (the run's rows in the bench state
  dir; the port's fixture-mode fidelity gate passes in-tree).
- Gates: ruff clean; pytest 979 passed / 22 skipped (1 process); cargo
  test 246 passed; fmt/clippy clean (the check.sh gate); the wasm32
  build compiles (plain cargo, NOT wasm-pack).
- Corpus A/B (Dev/Held-out): the full sweep of every corpus file
  <= 2 MB (1,838 of 1,956) + the 7 failing hit files + W17's 2
  designed-gain controls at base vs head — 0 class regressions, 0
  same-class PLY byte changes (the sweep CSVs in the bench state dir).

## Reopening criteria

1. The 4 real-surface not-manifold parts: a structural law
   distinguishing fin/baffle over-use from skin re-lists — the relist
   vertex-coverage signature cannot (it holds on both); the
   multi-region readings are declined fail-closed and named.
2. The 2 surface-route degenerate parts: the tessellation skip law is
   `surface/`'s (W15) — not W27's file scope.
3. The 13 empty-mesh + 2 error rows: unchanged since W10 (W1-era
   classifications), untouched here.
