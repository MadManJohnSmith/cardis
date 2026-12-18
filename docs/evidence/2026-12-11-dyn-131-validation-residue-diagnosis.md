# dyn-131: exact-STEP validation residue diagnosis (phase 1, 2026-12-11)

Phase 1 of dyn-131 diagnoses the **63 `dev` parts** that the dyn-125
full-Dev exact run left in the validation/refit/timeout residue, and
closes the design of the phase-2 fail-closed fixes. It does **not**
touch source, run the corpus or OCCT, or claim a recovery.

Measurement source: [`dyn-125-dev-parts.csv`](data/dyn-125-dev-parts.csv)
and its taxonomies, produced at
`main @ fa4e667` (run-config `source_sha`; the three segments are
`153e6eb` and `fa4e667`, identical runner/validator/emitter source) with
OCP 8.0.1.1, `--split dev`, 300 s per-part cap. Code citations are
against **`main @ bc964da`**, the branch base; that base already contains
dyn-126, which post-dates the dyn-125 run. The two facts are kept
separate throughout.

Committed with this note:

* [`dyn-131-residue-parts.csv`](data/dyn-131-residue-parts.csv) -- one
  row per residue part: the exact dyn-125 status/cause/refusal/OCCT
  statuses, the applied Rule-3 gates, geometry and timings, the
  subcluster, and clearly-labelled joins to the committed dyn-28,
  dyn-40, dyn-52 and dyn-18 families;
* [`dyn-131-residue-clusters.csv`](data/dyn-131-residue-clusters.csv) --
  one row per (taxonomy cluster, subcluster): recomputed arithmetic, the
  measured signature, the correctable/honest-limit classification, code
  citations and the phase-2 action/acceptance;
* [`scripts/triage/build_dyn131_residue_census.py`](../../scripts/triage/build_dyn131_residue_census.py)
  -- the deterministic builder; `--check` rebuilds in memory and compares
  the committed bytes, reading only committed CSVs;
* [`tests/test_dyn131_residue_census.py`](../../tests/test_dyn131_residue_census.py)
  -- the CI-safe test family (no corpus, no OCCT).

## Contract and scope

Plan [§1](../agents/archive/exact-step-coding-plan-2026-12-06.md) is unchanged:
Rule 1's surface/ provenance vocabulary, Rule 2's OCCT validity/free-edge/
positive-volume gate and Rule 3's `1e-3 mm` distance and
`1e-6`-planar/chord volume tolerances. This phase proposes no threshold,
allowlist or cap change; the fixes below are topology corrections plus
fail-closed guards, and the independent validator remains the acceptance
gate.

Only the `dev` split was read; the CSV builder keeps only `corpus/...`
relative paths and asserts no `heldout` path. No corpus payload, STEP or
OCCT process was opened in this phase. No recovery is claimed: the
`correctable` label means a **designed** correction exists, not that it
was measured.

## Population and method

The population is the exact union of eight committed dyn-125 taxonomy
groups, selected from the parts CSV and verified against the taxonomy
counts and its first-five sha256 samples:

| taxonomy group | parts | residue share |
|---|---:|---:|
| `validation_failed,BRepCheck_CheckFail` | 12 | 19.05% |
| `validation_failed,rule3` | 12 | 19.05% |
| `validation_failed,rule1` | 7 | 11.11% |
| `validation_failed,rule2` | 2 | 3.17% |
| `emitter_refused,corner-refit-shift-exceeded` | 18 | 28.57% |
| `emitter_refused,corner-refit-residual-exceeded` | 4 | 6.35% |
| `error,timeout` | 5 | 7.94% |
| `emitter_refused,fit-budget-exceeded` | 3 | 4.76% |
| **total** | **63** | **100%** |

The eight groups are split into 13 fix-relevant subclusters computed from
the measured cells, never from prose. All 63 rows are `dev` parts that
are not `exact_ok`; the 530 `exact_ok` rows are the regression
population.

Three independent committed families are joined as evidence, with their
vintage made explicit in the CSV:

* **dyn-28** (`no-closed-shell-diag.csv`) mesh census: vertices,
  triangles and groups for 10 of the 63 rows. It is a historical decode;
  it can disagree with dyn-125 (see Limits).
* **dyn-40** (`emitter-timeouts-stage-times.csv`) stage profile: the
  wave-5 300 s stage times for four of the rows (one dyn-125 timeout and
  the three fit-budget rows).
* **dyn-52** (`topology-refusals-parts.csv`) deep census: sub-mechanism,
  bad-wire/seam/bad-shell counts and the tested experiments for 36 rows;
  **dyn-18** (`corner-refit-diag.csv`) first-failure row supplies the
  measured corner numbers for one further part.

The builder's `--check` output is byte-identical to both committed CSVs;
the test recomputes the same tables, the Rule-3 gates, the first-failing-
rule counters and every join in CI.

## Measured residue, cluster by cluster

Every count below is a cell or arithmetic in
[`dyn-131-residue-clusters.csv`](data/dyn-131-residue-clusters.csv); the
per-part cells are in
[`dyn-131-residue-parts.csv`](data/dyn-131-residue-parts.csv).

### 1. `validation_failed,BRepCheck_CheckFail` -- 12

All 12 rows have `rule1_ok=1`, `rule2_ok=0`, `occt_statuses` exactly
`BRepCheck_CheckFail`, `free_edges=0` and `IsValid=False`. The status
list is the validator's **fallback**: `_occt_facts` synthesizes real
`BRepCheck_Status` names from bound diagnostics and appends
`BRepCheck_CheckFail` when `IsValid()` is false and no diagnostic fired
(`scripts/triage/exact_step_validate.py:1138-1203`).
It is not a kernel-named status.

Two subclusters:

* **`rule3-valid-kernel-invalid` -- 11.** Rule 3 volume and distance pass
  on all 11, so the geometry is faithful; the kernel rejects the B-Rep.
  Surface mix is curved on all 11 (18-374 faces, 1 solid, 9-325 planes
  and 8-53 cylinders per part; three spheres on `04adbcb7d6`). Emit
  47-2,216 ms, validate 63-2,929 ms.
* **`rule3-invalid-negative-volume` -- 1 (`75756ce67e`).** Two solids,
  OCCT total volume `-5.983192359 mm3` against a `2.260608122 mm3` mesh;
  both Rule-3 gates fail. This is an extraction/orientation defect, not a
  wire-only one.

The dyn-52 deep-census rows for these 10 wave-5-identical
`occt-checkfail` parts carry **87 bad wires, 167 seam edges and 0 bad
shells** (the dyn-52 class also has one 0/0 row, so these are the class
totals); the two new
CheckFail rows (`04adbcb7d6`, `75756ce67e`) were wave-5 corner-refit
failures whose relaxed-corner experiments emitted invalid. The stable
signature across two sources -- good volume/distance, bad wire -- points
at face-wire topology. The writer's closure assembly at
`src/catpart/brep/exact_solid.py:3985-3992`
concatenates the chain list and only pops the duplicate last vertex when
it happens to equal the first; an open concatenation is still emitted,
and `_emit_shell`
(`src/catpart/brep/exact_solid.py:4495-4569`)
writes `CLOSED_SHELL` without a final edge-use audit. The missing guard
is a concrete correction path (P2-2). Root-cause grade: **inferred**;
the 87/167 numbers are measured on the prior source, not re-measured
here.

### 2. `validation_failed,rule3` -- 12

All 12 reach Rule 3 (`rule1_ok=1`, `rule2_ok=1`, `rule3_ok=0`) and fail
the distance gate; 11 also fail volume. There is no near-miss:

* **`volume+distance` -- 11.** Relative volume error `0.0145-0.9709`
  (nine rows `>= 0.4837`), maximum vertex distance `0.101-67.0 mm`.
  `8c61ae2c42` is the smallest volume error (`9.880743629e-4` against a
  `1.583339196e-4` tolerance) and still misses the distance gate by
  `5.0 mm`.
* **`distance-only` -- 1 (`2da277016f`).** Volume `0.002258255` is
  inside the loose `0.038019819` curved tolerance, but one tessellation
  vertex is **213.124 mm** from the emitted faces. The solid is still a
  different shape; the loose volume bound is not a pass for the distance.

dyn-52's tested knobs (spline tolerance, corner shift, generic corner
solver) recovered none of the gross rows, and its fix ranking classed
this family as an honest negative: the emitted solid is a different
shape, not a tolerance miss. Root-cause grade: **unknown** (the specific
extraction error is not identified); classification:
**honest_limit**.

### 3. `validation_failed,rule1` -- 7

Every refusal names `SURFACE_OF_REVOLUTION`; the emitter wrote a STEP
with 6-182 faces and a fitted revolution face. Rule 1's allowlist is the
pre-registered §1 list and excludes `SURFACE_OF_REVOLUTION`, while
admitting `B_SPLINE_SURFACE_WITH_KNOTS` only with `decoded` provenance
(`scripts/triage/exact_step_validate.py:403-426`,
`src/catpart/brep/exact_types.py:40-72`).
The emitter's revolution support is real but metric-ineligible by
construction (`src/catpart/brep/exact_solid.py:4336`).

Three of the seven (`98d6d925b4`, `d39500a72c`, `e46a654651`) were
corner-refit-degenerate in wave 5 and now reach emission; the corner
solver improved, but the emitted surface is still outside §1. Root-cause
grade: **proven**; classification: **honest_limit** (a metric boundary,
not a geometry defect). No fitted B-spline may be relabelled `decoded`.

### 4. `validation_failed,rule2` -- 2 (`3d0ec07206`, `81cbaef95e`)

Both emit a STEP with 66-74 faces (curved, 18-51 cylinders each) that
OCCT reads as **0 solids, 3 free edges, `IsValid=True`**. The emitter's
extraction found a closed component -- it wrote a `MANIFOLD_SOLID_BREP` --
so the loss happens at emission/seam topology, not at mesh closure.
dyn-52's deep census measured **3 free edges and a bad shell** on each
part and 52 seam edges in total.

The same missing loop-closure assertion as the BRepCheck family is the
concrete suspect: a 3-edge face whose loop does not close would explain
exactly 3 free edges and an open shell. Root-cause grade: **inferred**
(open shell measured; the dropped face is not committed); classification:
**correctable**, fix P2-2.

### 5. `emitter_refused,corner-refit-*` -- 22

The fixed cp-06 corner shift budget is `2e-3 mm`
(`src/catpart/brep/exact_solid.py:153-156`,
`src/catpart/brep/exact_solid.py:858`); the acceptance
policy refuses when the candidate misses the shift or the incident
fit envelope and the seed is also outside it
(`src/catpart/brep/exact_solid.py:968-995`).

* **`displacement-measured` -- 5.** Actual per-corner shifts
  `2.204621064e-3` to `7.591491017e-3 mm`, all above `2e-3`. The dyn-52
  and dyn-18 50x-shift/generic-solver experiments refused on the same
  parts. Real geometry displacement; **honest_limit**.
* **`displacement-inferred` -- 13.** Stable `corner-refit-shift-exceeded`
  class but no committed per-corner numbers; three of these were
  `corner-refit-degenerate` in wave 5 and now solve to a candidate over
  the shift budget. The class is inferred from the fail-closed policy;
  **honest_limit**.
* **`envelope-boundary-precision` -- 1 (`7d20d4f170`).** The wave-5
  measured candidate residual is `3.765859213e-7 mm` against the
  incident fit envelope `3.765859207e-7 mm`: `6e-16 mm` over, with the
  seed also outside the envelope. A precision boundary, not a
  `2e-3 mm` shift; **honest_limit** (the fail-closed refusal is correct).
* **`residual-over-envelope` -- 3.** One measured row (`d594d37ad0`) is
  `1.6099e-3` against a `6.2043e-4` envelope (`1.61x`); the other two are
  unmeasured. The fitted surfaces cannot represent the corner inside
  their declared envelope; **honest_limit**.

Overall, 7 of the 22 have measured per-corner numbers; 15 are inferred.
No budget widening is proposed: dyn-18 and dyn-52 already measured that
50x budgets and generic solvers do not recover these parts (and some
emit invalid).

### 6. `error,timeout` -- 5 and `emitter_refused,fit-budget-exceeded` -- 3

* **`decoder-bound-profiled` -- 1 (`13bb5c0c49`).** dyn-40 measured
  `mesh-export` at **279.399764 s** of the 300 s cap; no exact-STEP
  topology fix can move it. **honest_limit**.
* **`unprofiled-over-cap` -- 4.** They crossed 300 s in dyn-125 but
  completed in wave 5 in **130.9-261.1 s**; no dyn-125 stage profile is
  committed, so the hot stage is **unknown**. The expanded surface-fit
  ladder is the plausible cause (same source difference as the
  fit-budget rows), but this is not measured. **honest_limit;
  diagnose-first** (profile only, no cap increase, no gain claim).
* **`over-fit-budget` -- 3.** All three exceed the deterministic
  `FIT_BUDGET_TRIANGLES = 475_000`
  (`scripts/triage/exact_step_emitter.py:74-81`)
  with **484,980 / 487,214 / 658,972** triangles and were wave-5 300 s
  timeouts. The cap refuses in **10.1-16.1 s**, before closure and fit.
  dyn-40 measured the wave-5 stage split: `ab1c7b09f5` refine
  `197.6 s` + closure `76.8 s`; `ae85fae7b1` closure `210.1 s`;
  `ccbb7862d8` refine `165.5 s` + closure `108.1 s`. This is the cap
  doing its job; **honest_limit**.

## Code anchors (`main @ bc964da`)

The cluster CSV carries the full per-subcluster list; these are the key
anchors for the classification above.

| family | anchors |
|---|---|
| BRepCheck / rule2 wire topology | `scripts/triage/exact_step_validate.py:1099-1203` (status synthesis), `:1569` (Rule 2 tuple); `src/catpart/brep/exact_solid.py:3550` (shell topology), `:3613-3620` (open-shell guard), `:3758` (edge-use count), `:3985-3992` (loop concatenation), `:4495-4569` (`CLOSED_SHELL` emission) |
| rule3 | `scripts/triage/exact_step_validate.py:1582` (tolerance selection), `:1595-1617` (volume/distance gate); `scripts/triage/exact_step_corpus_run.py:954` (primary cause); `src/catpart/brep/exact_solid.py:4119` (shell signed volume), `:4932` (chord bound) |
| rule1 | `scripts/triage/exact_step_validate.py:403-426` (allowlist/provenance); `src/catpart/brep/exact_types.py:40-72` (metric contract); `src/catpart/brep/exact_solid.py:4336` (revolution emission) |
| corner refit | `src/catpart/brep/exact_solid.py:153-156` (2e-3 mm shift), `:858` (shift limit), `:878` (residual limit), `:968-995` (accept/refuse), `:3852` and `:3907` (corner and edge-anchor accept) |
| timeout | `scripts/triage/exact_step_corpus_run.py:273-300` (`SIGALRM` cap), `:647` (timeout row); `scripts/triage/exact_step_emitter.py:439-440` (timeout passes through) |
| fit budget | `scripts/triage/exact_step_emitter.py:74-81` (475,000 cap), `:336-347` (pre-closure refusal), `:346` (metadata); `scripts/triage/exact_step_corpus_run.py:954` (label) |

## Correctable versus honest limit

**13 of 63 (20.63%)** have a designed correction: the 11
`rule3-valid-kernel-invalid` rows and the 2 `open-shell-3-free-edges`
rows. They share one signature -- the mesh component is closed, Rule 3
volume/distance pass (the rule2 rows pass both too), yet the emitted
B-Rep has a bad face wire/open shell -- and one code seam (the missing
loop-closure/edge-use audit at `exact_solid.py:3985-3992` and `:4495`).
This is **1 defect family, 13 parts**, not 13 independent fixes.

**50 of 63 (79.37%)** are honest limits under the pre-registered metric:
7 rule1 metric-ineligible, 12 rule3 gross shape mismatch, 22 corner-refit
real displacement/envelope, 5 timeout cost, 3 fit-budget cost, 1
multi-solid negative-volume outlier. Grouping the outlier with the
honest limits is deliberate: dyn-52's relaxed-corner experiments on that
part emitted invalid, so no safe correction is identified.

**No recovery is measured in this phase.** The correctable fraction is a
design claim with an inferred root cause, not an observed gain. Phase 2
must earn it part by part under the validator.

## Phase-2 closed design

All phase-2 work is measured on the same production adapter
(`exact_step_emitter:emit_exact_step`) and the same validator
(`exact_step_validate.validate_exact_step`) under OCP 8.0.1.1, with the
300 s cap and the corpus lock. The metric constants and allowlists do
not change.

### P2-1 -- name the BRepCheck status (diagnostic prerequisite)

**File:** `scripts/triage/exact_step_validate.py`, `_occt_facts`
(1099-1238).

**Change:** after `BRepCheck_Analyzer(shape)`, request the analyzer's own
`Status()` and, when bound, `Status(subshape)` for each shell/face/edge;
map the returned enum member to its name and append it alongside the
existing synthesized names. `IsValid()` remains the validity authority;
the status list is reporting only. If the OCP 8.0.1.1 binding still
returns an unregistered list, add the already-proven `ShapeAnalysis_Wire`
(`CheckOrder`, `CheckSelfIntersection`, `CheckSmall`) bad-wire count and
the seam-edge count to the worker response for the failing faces, as
dyn-52 did. **Guard:** the Rule-2 tuple is untouched; a part that was
invalid stays invalid.

**Acceptance:** the 12 CheckFail rows now either carry a real
`BRepCheck_Status` name or a measured bad-wire/seam count; rerun is
byte-stable on the 530 exact rows; no status name is invented.

### P2-2 -- loop-closure and shell edge-use audit (the fix)

**File:** `src/catpart/brep/exact_solid.py`, loop assembly
(3985-3992) and `_emit_shell` (4495-4569).

**Algorithm (deterministic, no tolerance change):**

1. When building a loop from `chain_list`, require every consecutive
   chain to be contiguous (`chain_i[-1] == chain_{i+1}[0]`). If the list
   is out of order, reorder it by endpoint matching from the lowest
   vertex index; if no closed ordering exists, raise
   `ExactSolidError("face-loop-unclosed", ...)`.
2. Require `loop_vertices[-1] == loop_vertices[0]` before popping the
   duplicate; otherwise refuse. Today this check is implicit (the pop is
   skipped silently), which can emit an open `EDGE_LOOP`.
3. In `_emit_shell`, build `edge_use[edge_ref]` as the list of
   `ORIENTED_EDGE` senses. Require each edge exactly twice with one
   `.T.` and one `.F.`, and each loop's oriented edges to form a closed
   chain. Otherwise raise `ExactSolidError("shell-wire-unclosed", ...)`.

The emitter already maps `ExactSolidError` to a named refusal
(`scripts/triage/exact_step_emitter.py:439-440`),
so a part that cannot be repaired fails closed instead of emitting an
invalid solid. The repair only reorders existing chains/fixes senses; it
does not move vertices, refit corners or change surface parameters, so
the Rule-3 budgets are untouched.

**Expected sample:** 2 rule2 + 11 BRepCheck = 13 parts. This is a
hypothesis until P2-1/P2-2 measure it; the phase-2 report must show each
part as `exact_ok` (Rules 1/2/3) or a named refusal. **No gain is
claimed before that measurement.**

### P2-3 -- negative-volume outlier (diagnose only)

**File:** `src/catpart/brep/exact_solid.py`, component/void grouping
(2740-2860) and solid emission (5490-5505). Use the validator's
`per_solid_volumes` and `BRepGProp` per solid to identify which of the
two solids is negative and whether the nested shell should be a void.
Accept a repair only if OCCT reads one positive solid (or
`BREP_WITH_VOIDS`) with Rules 2 and 3 passing. If the per-solid diagnosis
does not name a safe correction, record the part as a fail-closed
negative and stop; do not guess.

### P2-4 -- measurement and acceptance

**Samples (deterministic, outcome-independent):**

* targeted: the 13 parts of the correctable family (2 rule2 + 11
  BRepCheck); P2-3's single part separately;
* regression: the 530 dyn-125 `exact_ok` part ids sorted by sha256,
  first **150** (>= 150 required), run through the same emitter and
  validator.

**Run contract:** `--split dev`, a subset manifest copied from
`manifests/corpus-manifest.csv`, `--batch-size 25 --part-timeout-s 300
--resume`, `flock /tmp/catpart-corpus-run.lock`, the dedicated OCCT
interpreter, the tuple emitter; runtime JSONL stays outside git. No
held-out split. Foreground; any background job is collected before the
turn ends.

**Gates:**

1. **150/150 regression rows stay `exact_ok`** (Rules 1/2/3, no
   refusal); zero status flips. This is the non-regression gate.
2. Every targeted part is either `exact_ok` (Rules 1/2/3, no refusal) or
   fails closed with a named refusal; an emitted STEP that fails OCCT
   validation is **never** counted as a gain.
3. Any claimed gain is one row of the new JSONL/CSV, not a prose
   estimate; the per-part CSV is rebuilt by the same deterministic
   pattern.
4. The diff does not change `MAX_VERTEX_DIST_MM = 1e-3`,
   `PLANE_VOLUME_TOL_REL = 1e-6`, the chord-tolerance selection, the
   `2e-3 mm` corner shift budget, `FIT_BUDGET_TRIANGLES = 475_000` or
   `METRIC_ALLOWED_ENTITIES`. A grep/test failure blocks the merge.
5. Still-failing parts keep their specific fail-closed label; no
   conversion of an unknown into `BRepCheck_CheckFail` without the
   measured cells.

**No-go list for phase 2:** do not widen Rule 3 or the corner budgets;
do not add `SURFACE_OF_REVOLUTION` to the allowlist; do not relabel
fitted B-spline as decoded; do not raise the fit cap or the 300 s cap to
manufacture a count; do not touch `geometry/*` before dyn-127/128 land;
re-baseline every citation and re-measure the dyn-126-affected
`no_closed_shell` rows.

## Proven / inferred / unknown

| family | measured (proven) | inferred | unknown |
|---|---|---|---|
| BRepCheck rule3-valid, 11 | status `BRepCheck_CheckFail`, `IsValid=False`, `free_edges=0`, Rule 3 pass; 10 prior rows carry 87 bad wires / 167 seam edges / 0 bad shells | bad face wire from the missing loop-closure/edge-use guard | current per-face wire counts on the dyn-125 source |
| BRepCheck negative-volume, 1 | 2 solids, total volume negative, Rule 3 fail | orientation/void grouping | which solid is negative and why |
| rule3, 12 | two/one gross Rule-3 gates, ranges | -- | specific extraction defect |
| rule1, 7 | refusal entity `SURFACE_OF_REVOLUTION`, §1 allowlist | -- | whether a future decoded B-spline path exists |
| rule2, 2 | 0 solids, 3 free edges, `IsValid=True`, prior bad shell | open 3-edge loop from the missing closure guard | the exact dropped face |
| corner shift, 18 | 5 measured shifts 2.2-7.6e-3 > 2e-3 | 13 from the fail-closed policy | 13 per-corner numbers |
| corner residual, 4 | 2 measured envelope ratios (6e-16 over; 1.61x) | 2 from the same policy | 2 per-corner numbers |
| timeout, 5 | 13bb mesh-export 279.4 s; all 300 s | 4 from wave-5 130.9-261.1 s completions | 4 dyn-125 stage profiles |
| fit-budget, 3 | 484,980 / 487,214 / 658,972 > 475,000; 10.1-16.1 s refusal; dyn-40 stages | -- | -- |

## Limits and honesty notes

* **No corpus/OCCT run this phase.** The residue is measured from the
  committed dyn-125 cells; the fix is designed, not tested. The 13-part
  "correctable" figure is a design classification with an inferred root
  cause, not a recovery.
* **Source vintage.** dyn-125 ran at `fa4e667`; the cited code is
  `main @ bc964da`, which already includes dyn-126. The no_closed_shell
  band rows in this residue did not take dyn-126's planar-cap rescue
  (they had closed components after the weld path and reached
  refit/render), but the emitter code changed. Phase 2 must re-baseline.
* **Historical census cells.** The `census_*`/`closed_shells` columns
  are wave-5 cells; `dyn28` is the dyn-28 decode. They are not current
  geometry. Two explicit disagreements: `2da277016f` is an empty mesh in
  dyn-28 but a 4-face solid in dyn-125; `e42e380569` is empty in dyn-28
  but reaches corner refit in dyn-125. The CSV boxes these cells as
  `dyn28_*`, and the cluster signature says `surface_mix=...` separately.
* **BRepCheck statuses are collapsed.** The OCP 8.0.1.1 binding returns
  an unregistered `NCollection_List` for `BRepCheck_Result.Status()`, so
  the current synthesis can only say `BRepCheck_CheckFail` when
  `IsValid()` is false and no shell/free-bound diagnostic fired. The
  87/167 wire/seam evidence is dyn-52's wave-5 census on the same 10
  parts, not a dyn-125 re-measurement.
* **Rule 3 is not a near-miss family here.** 11 of 12 rule3 rows fail
  volume and distance grossly; the twelfth is a 213 mm distance miss.
  The loose curved volume tolerance is the per-row chord bound, not a
  pass for a different shape.
* **Per-corner numbers are missing for 15 of 22** corner rows; their
  class is inferred from the fail-closed policy and the stable taxonomy,
  not measured in this phase.
* **Timeout stage is unmeasured for 4 of 5**: 13bb has a dyn-40 profile
  (decoder); the other four only have wave-5 wall-clock completions.
* **No STEP is retained** by dyn-125, so the emitted B-Rep cannot be
  replayed from committed artifacts; phase 2 must regenerate it under
  the lock.
* **No gain is claimed.** The last line of the phase-1 report is
  `0/63 proven recoveries; 13/63 designed corrections (root cause
  inferred); 50/63 honest limits`.

## Reproduction

```sh
python scripts/triage/build_dyn131_residue_census.py --check
.venv/bin/python -m pytest -q tests/test_dyn131_residue_census.py
.venv/bin/ruff check scripts/triage/build_dyn131_residue_census.py \
  tests/test_dyn131_residue_census.py
```

`--check` prints `dyn-131 residue census: OK (63 parts / 13
subclusters)` and exits non-zero on a single changed byte.
