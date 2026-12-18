# Wave-5 exact STEP run on the full `dev` split (cp-07f, 2026-12-07)

Second full-`dev` measurement of the pre-registered exact-SOLID metric
([plan §1](../agents/archive/exact-step-coding-plan-2026-12-06.md)), repeating
the wave-4 run ([2026-12-07](2026-12-07-exact-step-wave4-dev-run.md)) on
current `main` after four merges: dyn-23 (edge-spline and OCCT rule-2
fixes), dyn-28 (shell-closure orientation, boundary weld and T-junction
resolution wired into the production emitter adapter; planar caps remain
opt-in and **off**), cp-08a (`CONICAL_SURFACE` fit and emission) and
cp-08b (`SPHERICAL_SURFACE` / `TOROIDAL_SURFACE` fit and emission).

The wave-4 baseline was **409 / 1,381** exact-valid `dev` parts
(29.62% of all `dev`; 41.23% of the 992 closed-shell population; 85.32%
of the 477-part planar-ceiling pilot slice). This note measures the same
denominators and bands on the merged tree, records every moved part, and
attributes the gains where the recorded cause and the emitted surface
mix support an attribution. No threshold, tolerance, taxonomy label or
metric rule was changed for this run.

Data committed with this note:

* [`exact-step-wave5-dev-parts.csv`](data/exact-step-wave5-dev-parts.csv)
  — one row per `dev` part (1,381 rows): H1 ceiling band, status,
  primary cause, OCCT statuses, the emitted surface mix, face/provenance
  counts, timings, refusal, and the embedded wave-4 status/cause cells.
* [`exact-step-wave5-dev-taxonomy.csv`](data/exact-step-wave5-dev-taxonomy.csv)
  — `status,primary_cause,count,pct,sample_part_ids`, recomputed from
  the same runner JSONL.
* [`exact-step-wave5-dev-summary.csv`](data/exact-step-wave5-dev-summary.csv)
  — the denominator table with the wave-4 comparison cells and delta.
* [`exact-step-wave5-vs-wave4.csv`](data/exact-step-wave5-vs-wave4.csv)
  — one row per part: wave-4 and wave-5 status/cause, the
  `retained_exact`/`gained`/`lost`/`still_failing` movement, the
  gain-attribution labels and primary merged ticket, and the loss-rerun
  verdict/evidence for any lost part.
* [`scripts/triage/build_exact_step_wave5_csvs.py`](../../scripts/triage/build_exact_step_wave5_csvs.py)
  — deterministic builder from the runtime JSONL.
* [`scripts/triage/check_exact_step_wave5_csvs.py`](../../scripts/triage/check_exact_step_wave5_csvs.py)
  (`--selftest`, `--summary`) and
  [`tests/test_exact_step_wave5_csvs.py`](../../tests/test_exact_step_wave5_csvs.py)
  — hygiene/arithmetic check, CI-safe.

Every figure below is a cell or arithmetic over those committed CSVs
(plus the committed cp-03 H1 ceiling, the dyn-27 per-part surface
taxonomy, the dyn-28 shell diagnosis and the manifest `size_bytes` where
a part size is quoted); `check_exact_step_wave5_csvs.py --summary`
prints the same numbers.

The measured tree was `origin/main` at **6fb4d93** (the cp-08b merge),
which contains the four tickets above. While the run was in progress,
`origin/main` advanced to **461ba8c** with the unrelated dyn-30
mesh-gap decoder/composite work; the branch merged that tip so it does
not revert the newer work, but the counts in this note are the 6fb4d93
measurement. dyn-30 is outside this ticket's four merges and is not
measured here.

## Scope and split hygiene

Only `--split dev` was opened: all 1,381 `dev` `kind=part` rows of
`manifests/corpus-manifest.csv`, including the 29 parts whose cp-03 H1
census export failed. Held-out v1 was not opened; held-out v2 was never
touched (the runner refuses those paths structurally).

The run was the documented runner with the production emitter and the
same flags as wave 4:

```bash
ulimit -Sv 8388608
flock /tmp/catpart-corpus-run.lock env PYTHONPATH=scripts/triage CARGO_BUILD_JOBS=2 \
  .venv/bin/python scripts/triage/exact_step_corpus_run.py \
  --split dev --manifest manifests/corpus-manifest.csv \
  --corpus-root /home/alan/dev/catpart-corpus \
  --batch-size 25 --part-timeout-s 300 --resume \
  --out-jsonl ~/.local/state/catpart-parser/coding-plan/runs/cp-07f/dev-parts.jsonl \
  --taxonomy-csv ~/.local/state/catpart-parser/coding-plan/runs/cp-07f/dev-taxonomy-raw.csv \
  --summary-json ~/.local/state/catpart-parser/coding-plan/runs/cp-07f/dev-summary.json \
  --emitter exact_step_emitter:emit_exact_step \
  --occ-python ~/.local/share/catpart-occ/bin/python
```

One process at a time under the machine-wide lock, 8 GiB virtual-memory
cap, batch 25, per-part 300 s cap, resume on, JSONL flushed per part.
As in the wave-4 run, the shell `ulimit -Sv` replaced the documented
`MemoryMax` scope. The runtime JSONL, raw taxonomy
and runner summary are under
`~/.local/state/catpart-parser/coding-plan/runs/cp-07f/` and are **not**
committed. CATIA binaries and generated STEP files are not committed.

The production adapter
`exact_step_emitter:emit_exact_step` applies the dyn-28 shell-closure
steps 1–3 (orientation, boundary weld, T-junction) by default before
fitting; the planar-cap step is behind the separate
`emit_exact_step_with_closure` arm and stayed off. The OCCT rules 1–3 in
`exact_step_validate.py` are untouched.

## Headline figures by denominator

| population | wave 5 exact-valid | denominator | rate | wave 4 exact-valid | wave 4 rate | delta |
|---|---:|---:|---:|---:|---:|---:|
| all `dev` parts | 502 | 1,381 | 36.3505% | 409 | 29.6162% | +93 |
| `dev` parts with ≥1 closed manifold shell | 499 | 992 | 50.3024% | 409 | 41.2298% | +90 |
| 477-part planar-ceiling pilot slice | 425 | 477 | 89.0985% | 407 | 85.3249% | +18 |
| band `planar_only` | 87 | 92 | 94.5652% | 87 | 94.5652% | 0 |
| band `planar_cyl` | 338 | 385 | 87.7922% | 320 | 83.1169% | +18 |
| band `unfit_with_bspline_bytes` | 3 | 206 | 1.4563% | 0 | 0.0000% | +3 |
| band `unfit_other` | 71 | 309 | 22.9773% | 2 | 0.6472% | +69 |
| band `no_closed_shell` | 3 | 389 | 0.7712% | 0 | 0.0000% | +3 |
| open-shell rescue candidates | 2 | 68 | 2.9412% | 1 | 1.4706% | +1 |
| H1 export errors | 0 | 29 | 0.0000% | 0 | 0.0000% | 0 |

The all-dev headline is **502 / 1,381 (36.3505%)**, up 93 parts
(6.73 points) from wave 4. The 992-part closed-shell population is
**499 / 992 (50.3024%, +90)**, and the 477-part pilot slice is
**425 / 477 (89.0985%, +18)**.

The all-dev and closed-shell populations no longer nest the way they did
in wave 4. The all-dev count is the 499 closed-shell exact parts **plus
three `no_closed_shell`-band parts** (`bbcf08f010cb`, `f432a0be576c`,
`fec863960e43`), all closed by the dyn-28 orientation/weld/T-junction
steps and then emitted with planes and cylinders only. In wave 4 every
exact part lay inside the 992; with closure wired, the band label
describes the *decoded* mesh, not the emitted solid, so the all-dev
count can exceed the closed-shell count.

The pilot gain is entirely in `planar_cyl` (320 → 338, +18);
`planar_only` is unchanged at 87/92. The other 904 `dev` parts
contributed **75** gains: 69 in `unfit_other`, 3 in
`unfit_with_bspline_bytes` and the 3 `no_closed_shell` parts above.
`unfit_other` is the largest moved band (2 → 71, +69); the three
`unfit_with_bspline_bytes` gains are dyn-23 rule-2 recoveries whose
emitted solids are plane/cylinder only, not a B-spline emitter claim.


## Per-band movement

| band | parts | wave 4 exact | wave 5 exact | retained | gained | lost | still failing |
|---|---:|---:|---:|---:|---:|---:|---:|
| `planar_only` | 92 | 87 | 87 | 87 | 0 | 0 | 5 |
| `planar_cyl` | 385 | 320 | 338 | 320 | 18 | 0 | 47 |
| `unfit_with_bspline_bytes` | 206 | 0 | 3 | 0 | 3 | 0 | 203 |
| `unfit_other` | 309 | 2 | 71 | 2 | 69 | 0 | 238 |
| `no_closed_shell` | 389 | 0 | 3 | 0 | 3 | 0 | 386 |

Every band retained all of its wave-4 exact parts: **0 losses** across
the 1,381 rows. The 5 remaining `planar_only` failures are unchanged
from wave 4 (3 `rule3`, 2 `corner-refit-shift-exceeded`). The 47
remaining `planar_cyl` failures are 15 `edge-spline-exceeded`,
9 `corner-refit-shift-exceeded`, 8 `rule3`, 5 `BRepCheck_CheckFail`,
4 `BRepCheck_UnorientableShape`, 3 `worker`, 2 `shell-non-manifold`
and 1 `rule2`.

The 386 remaining `no_closed_shell`-band parts split as 321 still
`no-closed-shell`, 31 now `unfitted-faces` (closure worked, surface
support did not), 29 `export-failed` decoder rows, 4 emitter timeouts
and 1 `cone-apex-degenerate`. Those 31 newly exposed `unfitted-faces`
parts are exactly the 31 rows missing from the dyn-27 per-part surface
taxonomy, so they have a named next diagnostic step rather than a
guessed surface family.


## Gains, losses and attribution

Against wave 4 the run **retained 409, gained 93 and lost 0** exact
parts (net +93); 879 parts are still non-exact. The primary attribution
uses the wave-4 recorded cause first, then the emitted surface mix:

| primary ticket | gains | label(s) behind it |
|---|---:|---|
| `cp-08a` (cones) | 51 | `cone` 51 |
| `dyn-23` (edge/rule-2) | 34 | `edge` 8, `rule2` 26 |
| `cp-08b` (spheres/tori) | 4 | `torus-sphere` 4 |
| `dyn-28` (shell closure) | 3 | `shell-closure` 3 |
| unattributed | 1 | none |

The label column is not additive: 5 of the 51 cone-primary gains also
carry a torus/sphere surface, so the label counts are `cone` 51,
`rule2` 26, `torus-sphere` 9, `edge` 8 and `shell-closure` 3 — 97 label
incidences over the 92 labelled gains. The single unattributed gain is
`6b39cfe11f29` (wave-4 `rule3` → exact, plane/cylinder only); no cause
or surface label supports a ticket, so it is recorded as unattributed
rather than assigned by guess.

Gains by band and ticket:

| band | gains | `cp-08a` | `cp-08b` | `dyn-23` | `dyn-28` | unattributed |
|---|---:|---:|---:|---:|---:|---:|
| `unfit_other` | 69 | 51 | 4 | 14 | 0 | 0 |
| `planar_cyl` | 18 | 0 | 0 | 17 | 0 | 1 |
| `unfit_with_bspline_bytes` | 3 | 0 | 0 | 3 | 0 | 0 |
| `no_closed_shell` | 3 | 0 | 0 | 0 | 3 | 0 |
| `planar_only` | 0 | 0 | 0 | 0 | 0 | 0 |

**Losses: none.** Every one of the 409 wave-4 `exact_ok` parts is still
`exact_ok`, so there is no loss row to investigate and the delta CSV's
loss-rerun columns are empty. This is the cleanest possible loss result
and is the reason no rerun arm was needed.

The cause flow explains where the new non-exact parts come from. The
wave-4 family counts are on the left; the wave-5 outcome is on the
right (gains, or the new primary family):

| wave-4 family | parts | wave-5 outcome |
|---|---:|---|
| `unfitted-faces` | 478 | 365 still unfitted; 55 gained; 40 now `edge-spline-exceeded`; 5 `corner-refit-*`; 4 `BRepCheck_*`; 3 `cone-apex-degenerate`; 3 `shell-non-manifold`; 2 `sphere-pole-degenerate`; 1 `face-degenerate-triangle` |
| `no-closed-shell` | 359 | 321 still no-shell; 31 now `unfitted-faces`; 3 gained; 3 `timeout`; 1 `cone-apex-degenerate` |
| `edge-spline-exceeded` | 32 | 19 still edge; 8 gained; 2 `BRepCheck_*`; 1 `rule2`; 1 `rule3`; 1 `worker` |
| `corner-refit-shift-exceeded` | 23 | all 23 still `corner-refit-*` |

This is why `edge-spline-exceeded` rises from 32 to 59 even though
dyn-23 recovered 8 wave-4 edge parts: 40 parts that used to stop at
`unfitted-faces` now fit their surfaces and reach the projected-edge
stage, where some still refuse. The same reading applies to the 5
`corner-refit-*` and 4 `BRepCheck_*` rows that arrived from
`unfitted-faces`: they are newly exposed, not regressions of previously
exact parts.


## Top rejection causes

| # | status | primary cause (truncated) | count | pct of 1,381 | sample part id |
|---:|---|---|---:|---:|---|
| 1 | `emitter_refused` | `unfitted-faces` | 396 | 28.6749% | `0032f87d64e1` |
| 2 | `emitter_refused` | `no-closed-shell` | 321 | 23.2440% | `00198dd9de8c` |
| 3 | `emitter_refused` | `edge-spline-exceeded` | 59 | 4.2723% | `0018baa84f3b` |
| 4 | `emitter_refused` | `corner-refit-shift-exceeded` | 27 | 1.9551% | `04adbcb7d69e` |
| 5 | `emitter_refused` | `export-failed: … missing-geometry-store …` | 19 | 1.3758% | `1d1dfa2ab283` |
| 6 | `validation_failed` | `rule3` | 11 | 0.7965% | `2ae2751fc4ed` |
| 7 | `validation_failed` | `BRepCheck_CheckFail` | 10 | 0.7241% | `2b7d5e73dd24` |
| 8 | `emitter_refused` | `shell-non-manifold` | 5 | 0.3621% | `2be6b9450a1b` |
| 9 | `emitter_refused` | `cone-apex-degenerate` | 4 | 0.2896% | `1a86d3bb78ed` |
| 10 | `error` | `timeout` | 4 | 0.2896% | `13bb5c0c4961` |
| 11 | `validation_failed` | `BRepCheck_UnorientableShape` | 4 | 0.2896% | `3a3b28609467` |
| 12 | `validation_failed` | `worker` | 3 | 0.2172% | `b00df314a597` |
| 13 | `emitter_refused` | `export-failed: … empty-geometry-store …` | 2 | 0.1448% | `3a6238219bc6` |
| 14 | `emitter_refused` | `sphere-pole-degenerate` | 2 | 0.1448% | `3bceb97f2669` |
| 15 | `validation_failed` | `rule2` | 2 | 0.1448% | `3d0ec07206d0` |

Labels are shortened here; the full literals (including the per-part
store body/pool counts that make the `export-failed` rows distinct) are
cells of
[`exact-step-wave5-dev-taxonomy.csv`](data/exact-step-wave5-dev-taxonomy.csv).
The two dominant families are still structural: `unfitted-faces` (396)
and `no-closed-shell` (321) are 717 of the 879 non-exact parts
(81.57%). The third family, `edge-spline-exceeded` (59), is larger than
in wave 4 even though dyn-23 recovered 8 edge parts, because 40
previously unfitted parts now reach the edge-projection stage.

The dyn-23 families are materially smaller: `BRepCheck_CheckFail` 22 → 10,
`BRepCheck_UnorientableShape` 12 → 4, `BRepCheck_FreeEdge` 1 → 0, and
the two `rule2` refusal rows make 16 OCCT rule-2-family rows versus 35
in wave 4. `corner-refit-*` is 28 (23 retained shift-exceeded + 4 newly
exposed shift-exceeded + 1 newly exposed residual), and `rule3` is 11
(one wave-4 rule3 part became exact, another part moved into the
family). The new surface tickets add four
named fail-closed classes: `cone-apex-degenerate` 4,
`shell-non-manifold` 5 (3 newly exposed), `sphere-pole-degenerate` 2 and
`face-degenerate-triangle` 1. None of these is a threshold change.


## Remaining families and upper bounds

Grouping the raw labels to the runner family prefix gives the ranking
over the 879 non-exact parts. “Upper bound” is the number of parts in
that family: the most a fix could add if every part with that primary
cause became exact and nothing else failed. The bounds are not additive
(a fixed part can expose the next failure).

| cause family | non-exact | share of 879 | upper bound |
|---|---:|---:|---:|
| `unfitted-faces` | 396 | 45.0512% | +396 |
| `no-closed-shell` | 321 | 36.5188% | +321 |
| `edge-spline-exceeded` | 59 | 6.7122% | +59 |
| `export-failed:*` | 29 | 3.2992% | +29 |
| `corner-refit-*` | 28 | 3.1854% | +28 |
| `BRepCheck_*` (OCCT rule 2) | 14 | 1.5927% | +14 |
| `rule3` | 11 | 1.2514% | +11 |
| `shell-non-manifold` | 5 | 0.5688% | +5 |
| `cone-apex-degenerate` | 4 | 0.4551% | +4 |
| `timeout` | 4 | 0.4551% | +4 |
| `worker` | 3 | 0.3413% | +3 |
| `rule2` | 2 | 0.2275% | +2 |
| `sphere-pole-degenerate` | 2 | 0.2275% | +2 |
| `face-degenerate-triangle` | 1 | 0.1138% | +1 |

`unfitted-faces` remains the largest lever (396). The committed dyn-27
per-part taxonomy names the surface families still present on those
parts; 31 of the 396 are the newly exposed `no_closed_shell`-band →
`unfitted-faces` rows and have no dyn-27 diagnosis yet, so the family
counts above cover 365 parts. One part can carry several families; the
counts are optimistic per-family upper bounds, not additive.

| remaining surface family | parts carrying it | sample part id |
|---|---:|---|
| `none` | 252 | `006395786be0` |
| `bspline` | 177 | `026d67260073` |
| `cone` | 173 | `0032f87d64e1` |
| `torus` | 160 | `02ff71f5b7a3` |
| `revolution` | 115 | `02ff71f5b7a3` |
| `sphere` | 91 | `0032f87d64e1` |
| `cylinder` | 12 | `2bfc85fd0179` |
| `plane` | 6 | `3f10e1687b02` |

The `cone`/`torus`/`sphere` rows are **remaining parts that still carry
that dyn-27 family**, not a claim that the fitters are absent: the
production ladder already fits many cone/torus/sphere faces, and these
parts still have at least one group the ladder could not fit (Occam
gate, near-cylinder/plane, or a mixed group). `none` (252) is the
largest single family and is the face-splitting/coarser-criterion
problem the dyn-27 note already named; `bspline` (177) and `revolution`
(115) are outside the current emitter surface set.

The 321 parts still refusing `no-closed-shell` join the committed
dyn-28 diagnosis with no missing rows:

| remaining no-shell root-cause class | parts | reading |
|---|---:|---|
| `sheet-body-not-solid` | 116 | genuine sheets; no topology to close |
| `decoder-empty-mesh` | 103 | decoder coverage, not closure |
| `weldable-crack` | 50 | the fixable closure residue (80 → 50) |
| `open-nonplanar` | 31 | no single planar cap; would fabricate geometry |
| `planar-cap-hole` | 20 | caps stay **off**; not claimed |
| `decode-failed` | 1 | decoder coverage |

The honest closure upper bound is therefore the 50 `weldable-crack`
parts plus the 20 cap-hole parts only if caps were adopted (they are
not). The 116 sheets, 103 empty meshes, 31 non-planar rims and 1 decode
failure are structural negatives; the 29 `export-failed` no-shell-band
parts are counted in the `export-failed:*` cause family instead.


## Runtime

Per-part timings from the committed parts CSV (nearest-rank p95):

| metric | n | median | p95 | max |
|---|---:|---:|---:|---:|
| emit | 1,381 | 252.024 ms | 16,586.353 ms | 300,000.095 ms |
| validate | 532 | 83.4345 ms | 5,475.512 ms | 60,259.905 ms |

The run is slower than wave 4: the committed wave-4 cells were
171.383 ms median / 6,796.552 ms p95 for emit and 78.045 ms /
4,849.076 ms for validate. The 532 validated parts are the 502 exact
plus 30 validation failures; the other 849 were emitter refusals or
errors.

**Four emitter timeouts (300 s cap), versus one in wave 4:**

| part | wave-5 | wave-4 cell | reading |
|---|---:|---:|---|
| `13bb5c0c4961` | timeout | timeout (300,000.108 ms) | 190 MB open mesh; already capped in wave 4 |
| `ab1c7b09f52a` | timeout | 72,811.646 ms, `no-closed-shell` | 74 MB open mesh; new timeout |
| `ccbb7862d8b2` | timeout | 89,068.297 ms, `no-closed-shell` | 24 MB open mesh; new timeout |
| `ae85fae7b1e6` | timeout | 136,056.182 ms, `no-closed-shell` | 231 MB open mesh; new timeout |

The three new timeouts are all large open meshes that refused
`no-closed-shell` in wave 4 and are still non-exact here, so they are
**not metric losses**. They are a real runtime regression on this
class, consistent with the newly wired closure work on large open
meshes; this run did not isolate the exact closure stage with an A/B.
The slowest non-timeout emissions were `086a4effaab7` (261.1 s,
`no-closed-shell`), `4d1b6c35efc8` (177.3 s, `unfitted-faces`),
`38af32267ff7` (160.8 s, `unfitted-faces`) and `41e4f9c9cd83` (146.7 s,
`unfitted-faces`).

**Three worker timeouts (60 s OCCT worker cap), versus two in wave 4:**
`b00df314a597`, `b5e5546d27e6` and `f8b23586a2d0`, all
`validation_failed`/`worker`. Their wave-4 emit cells were 1.5 s, 4.1 s
and 1.8 s; the worker restart is recorded as a validation failure and
is not retried to manufacture a pass. All three were non-exact in
wave 4, so they are not metric losses. The memory gate stayed well
above 3 GiB MemAvailable; no OOM occurred and the batch size was not
changed.


## Honest negatives and what is not measured

* The all-dev headline is **502/1,381 (36.35%)**, not the pilot's
  **425/477 (89.10%)**. The 992 closed-shell population is **499/992
  (50.30%)**; the 3 exact `no_closed_shell`-band parts are outside it,
  so the all-dev count and the closed-shell count no longer nest.
* `unfit_with_bspline_bytes` is **3/206 (1.46%)** and `unfit_other` is
  **71/309 (22.98%)**. The emitter supports plane, cylinder, cone,
  sphere and torus; 396 parts still refuse `unfitted-faces`, and 252 of
  them carry a dyn-27 `none` family. This run does not measure a
  B-spline or revolution emitter.
* `no_closed_shell` is **3/389 (0.77%)**. 321 parts still refuse
  `no-closed-shell`; 50 of those are `weldable-crack` residue, 20 are
  cap-hole parts (caps off), and the other 251 are structural
  negatives (116 sheets, 103 empty meshes, 31 non-planar, 1 decode).
* 31 of the 396 remaining `unfitted-faces` parts are the newly exposed
  `no_closed_shell`-band → `unfitted-faces` rows. They are exactly the 31
  rows missing from the dyn-27 per-part taxonomy, so their surface
  families are **not diagnosed** and the surface-family table above
  covers 365 parts, not 396.
* The run is slower and has more harness timeouts: 4 emitter timeouts
  (1 in wave 4) and 3 worker timeouts (2 in wave 4). The three new
  emitter timeouts are large open meshes that were non-exact in wave 4;
  they are not metric losses, but they are a real runtime regression.
* `edge-spline-exceeded` rises from 32 to 59 and `corner-refit-*` from
  23 to 28 even with 8 edge and 0 corner gains: 40 formerly unfitted
  parts now reach the edge stage. The raw failure-family counts are
  therefore not monotone in the exact-valid count, and the 93 gains are
  not 93 new surface supports: 34 are dyn-23 edge/rule-2, 3 dyn-28
  closure, 55 surface (51 cone + 4 torus/sphere), and 1 unattributed.
* The gains are a cross-snapshot delta against the committed wave-4 CSV,
  not a controlled A/B on the same tree. Current `main` includes later
  merges, and the four tickets can interact (a shell that now closes can
  expose a face the surface set still cannot fit), so the attribution is
  observational, not causal. The delta CSV's `attribution` labels can
  overlap, and the one unattributed gain (`6b39cfe11f29`, `rule3` →
  exact) is left unassigned.
* Gain labels overlap. A wave-4 `no-closed-shell` part that now closes
  and emits a cone is counted under `dyn-28` in the primary-ticket table
  and appears in both the `shell-closure` and `cone` label counts. The
  delta CSV carries both the `attribution` labels and the
  `primary_ticket`, so the overlap is visible per part.
* `n_other_surfaces` is every emitted entity outside
  `PLANE`/`CYLINDRICAL_SURFACE`/`CONICAL_SURFACE`/`SPHERICAL_SURFACE`/
  `TOROIDAL_SURFACE` (for example a projected B-spline or another
  contract entity). The run makes no claim that the B-spline or
  revolution families are supported; those parts stay in the remaining
  `unfitted-faces` population.
* Planar caps remain **off** in the production adapter. This run does
  not claim the cap-arm gains from dyn-28, and no cap was used to close
  a part.
* `worker` and `timeout` rows are harness limits (OCCT worker restart
  and the 300 s emitter cap), not geometry results. They are counted as
  non-exact. No run was retried to manufacture a pass; the loss-rerun
  columns are empty because there were no losses.
* No threshold, tolerance, taxonomy label, band definition or metric
  rule was changed for this run.
* Held-out v1 and held-out v2 are **not** measured here; held-out v2 was
  never opened. The full held-out metric population is not claimed.

## Reproduction

```bash
# Regenerate the four CSVs from the (uncommitted) runtime JSONL:
.venv/bin/python scripts/triage/build_exact_step_wave5_csvs.py \
  --jsonl ~/.local/state/catpart-parser/coding-plan/runs/cp-07f/dev-parts.jsonl

python scripts/triage/check_exact_step_wave5_csvs.py --selftest
python scripts/triage/check_exact_step_wave5_csvs.py --summary
python scripts/triage/check_exact_step_wave5_csvs.py
.venv/bin/python -m pytest tests/test_exact_step_wave5_csvs.py -q
```

`--summary` prints the denominator table (wave 5 and wave 4), status
split, movement by population and band, gain attribution by ticket and
label, the losses and their rerun verdicts, runtime statistics, the
top rejection causes, the cause-family ranking, the wave-4 → wave-5
cause flow, the remaining unfitted surface families and the remaining
no-shell root-cause classes.

## State

The full-`dev` exact-STEP count on current `main` is **502 / 1,381
(36.3505%)**, **499 / 992 (50.3024%)** of the closed-shell population
and **425 / 477 (89.0985%)** of the pilot slice. Against wave 4 that is
**+93 gained, 0 lost** (409 retained), with the pilot contributing
+18. The gains are 51 cone, 4 torus/sphere, 34 dyn-23 edge/rule-2,
3 dyn-28 closure and 1 unattributed; the three exact `no_closed_shell`
parts mean the all-dev count is no longer a subset of the 992.

No previously exact part regressed, but the run is not free: 4 emitter
timeouts (3 new, all large open meshes) and 3 worker timeouts (1 new)
record a real runtime regression, and the raw `edge-spline-exceeded`
family grew from 32 to 59 because 40 formerly unfitted parts now reach
the edge stage. The remaining levers are `unfitted-faces` (396, with
`none` 252 and `bspline` 177 the largest surface families and 31 rows
still undiagnosed), `no-closed-shell` (321, of which 50 weldable-crack
and 20 cap-hole; caps stay off), and the edge/corner projection
families (59 + 28). No threshold, tolerance, taxonomy label or metric
rule changed; held-out v1/v2 were not opened.

