# dyn-126: fail-closed planar-cap rescue for `no-closed-shell` (2026-12-11)

Dyn-126 attacks the largest rejection cohort of the current exact-SOLID
measurement: `emitter_refused,no-closed-shell`, **311 dev parts (22.5199% of
1,381)** in the dyn-125 taxonomy. The pre-registered metric is unchanged:
[plan §1](../agents/archive/exact-step-coding-plan-2026-12-06.md) Rules 1/2/3, the
same validator (`scripts/triage/exact_step_validate.py`, OCP 8.0.1.1) and
the same 1e-3 mm / 1e-6-planar volume tolerances. No tolerance was
relaxed, no triangle face was added and held-out data was not opened.

## What changed

`scripts/triage/exact_step_emitter.py` now runs the pre-dyn-126 no-cap
closure first. Only when that attempt finds **zero** closed components
does it retry once with the existing opt-in planar-cap step
(`close_shells(allow_planar_caps=True)`). The retry is accepted only when
`close_shells` itself added at least one cap and its fail-closed gates
accepted the whole part (every component closed, manifold, consistently
wound and non-zero volume; the through-geometry gate rejects a cap that
passes through existing geometry). If the retry adds no cap, the emitter
refuses without a second fit. A part with an existing closed component
never takes the retry path, so the old exact pipeline is unchanged for
that population; the closed-part test asserts identical STEP text.

`emit_exact_step_no_rescue()` is the explicit `before` arm: the same code
with the retry disabled. It exists so the before/after measurement is
causal at one source HEAD, instead of comparing against the older dyn-125
run whose decoded meshes changed under later geometry merges.

The rescue still emits only analytic/decoded surfaces with provenance
names; the independent OCCT validator is the acceptance gate. Caps are
planar polygons built from existing boundary vertices only, and the
corpus runner marks `exact_ok` only after that validator passes.

## Sample and run contract

The sample is deterministic and outcome-independent (sha256 order, no
cherry-picking):

* **Cohort**: the 311 dyn-125 `emitter_refused,no-closed-shell` part ids,
  sorted by sha256, first **100**.
* **Regression**: the 530 dyn-125 `exact_ok` part ids, sorted by sha256,
  first **200**.

The historical dyn-125 status is only the selector. Both arms run on the
same worktree at `main @ 26544e3` plus this branch, with:

* `--split dev`, 25-part batches, 300 s emitter timeout, `--resume`;
* a subset manifest copied from `manifests/corpus-manifest.csv` (no
  held-out payload is opened);
* the same delegated validator (`exact_step_validate.validate_exact_step`)
  and tuple emitter contract;
* `flock /tmp/catpart-corpus-run.lock` and `ulimit -Sv 8388608`
  (8 GiB address-space cap); JSONL stays under
  `~/.local/state/catpart-parser/coding-plan/runs/dyn-126/` and is not
  committed.

The dyn-125 preflight wrapper is not used for these arms because it pins
the dyn-125 emitter SHA-256; this ticket changes that file by design. The
corpus-runner contract above is the same one the wrapper enforces.

Frozen run-source hashes:

| file | sha256 |
|---|---|
| `scripts/triage/exact_step_emitter.py` | `c9fd93aa78252d07c0e8fc613f3724cabbe82c656ca9bbe00d31112832fd7ee9` |
| `scripts/triage/exact_step_validate.py` | `424231d121b8a0f713e8d72e8bde30d534b0ed52867de3440b384e09e18d3205` |
| `scripts/triage/exact_step_corpus_run.py` | `5fbd61439a863db8ca66261ab9efcbd44b76fd84c485d1ba1799d906919215a7` |
| `src/catpart/brep/exact_solid.py` | `1bcf52601069dd1d3f0af6b0a87dc8b62c3b32c5e1d4d7b27167d236cba789f5` |

## Result

From [`dyn-126-summary.csv`](data/dyn-126-summary.csv):

| population | sample | before exact | after exact | gained | retained | lost | still failing |
|---|---:|---:|---:|---:|---:|---:|---:|
| cohort `no_closed_shell` | 100 | 4 | 10 | **6** | 4 | 0 | 90 |
| regression `exact_ok` | 200 | 200 | 200 | 0 | 200 | **0** | 0 |

The cohort sample therefore contains **6 net exact-STEP gains with zero
losses**, and the 200-part regression sample retains **200/200** exact
parts. Four of the 100 cohort rows were already exact at this HEAD with
the rescue disabled; they are counted as retained, not as gains. One
cohort row had already moved from `no-closed-shell` to
`unsupported-surface` at this HEAD.

All six gains pass Rules 1, 2 and 3 (`rule1_ok=yes`, `rule2_ok=yes`,
`rule3_ok=yes`); each is a validated OCCT solid, not an emitted STEP with
a later validation failure. The six gains, from
[`dyn-126-sample-parts.csv`](data/dyn-126-sample-parts.csv):

| part (sha256 prefix) | accepted caps | solids | rel volume error | volume tolerance | max vertex distance (mm) |
|---|---:|---:|---:|---:|---:|
| `002e03ea0325` | 3 | 3 | 0.0003881965057007236 | 0.001162398186547023 | 1.8343597191120485e-06 |
| `009cc6056fb0` | 2 | 1 | 0.026334049342693667 | 0.0788472446439536 | 6.446816809418528e-10 |
| `1c057c478c24` | 2 | 1 | 6.077224985745188e-16 | 1e-06 | 2.831220578572306e-06 |
| `1ffad5964894` | 1 | 1 | 0.0002060140303353205 | 0.0006176906157181294 | 1.0493048873879442e-06 |
| `34c18f595928` | 1 | 1 | 2.2737367544323206e-16 | 1e-06 | 0.0 |
| `3fe450f171c5` | 22 | 13 | 0.02783482472713074 | 0.08331129186091007 | 1.3035156065654976e-07 |

The six gains account for 31 accepted caps. The largest observed gain is
the 13-solid part `3fe450f171c5`; all 13 solids validate, and its mesh
has 22 planar boundary loops closed by caps. The maximum vertex distance
over the gains is `2.831220578572306e-06 mm` (gate: `1e-3 mm`), and every
relative volume error is at or below its row's applied tolerance.

## Root-cause breakdown of the 100-part cohort sample

From [`dyn-126-causes.csv`](data/dyn-126-causes.csv) and the per-part
mesh counts:

* **29** rows decoded to an empty triangle pool
  (`rescue_triangle_count=0`); no cap can create a solid from no mesh.
* **56** rows had a non-empty mesh with no accepted cap (the 4 already
  exact rows never reached the rescue). Of these,
  **4** were already exact at this HEAD and are retained; **51** stayed
  `no-closed-shell`; **1** had already moved to `unsupported-surface`.
* **8** rows accepted caps but were refused by a later surface/topology
  stage: 4 `unfitted-faces`, 1 `edge-spline-exceeded`, 1
  `loop-role-undecided`, 1 `corner-refit-residual-exceeded`, 1
  `cone-apex-degenerate`.
* **1** row hit the 300 s emitter cap in the after arm (`error,timeout`);
  its before arm had refused as `no-closed-shell`. It is not an exact
  loss, but it is a real runtime cost of attempting caps on a very large
  open mesh.
* **6** rows became exact (the table above).

After the rescue, 80 of the 100 remain `no-closed-shell`; the other
non-exact rows are the later refusals and the timeout listed above. The
4 `unfitted-faces` rows are the surface-fit boundary: the cap geometry is
closed, but one or more faces cannot be fitted under the existing
tolerance. Fixing those belongs to `surface_fit.py` / the geometry
tickets that own it; this ticket does not touch those files.

## Fail-closed checks

`tests/test_exact_no_closed_shell_rescue.py` proves, on synthetic meshes:

* a box missing one planar face and a box missing two opposite planar
  faces are rescued and pass real OCCT Rule 1/2/3;
* a flat zero-volume sheet is **not** capped into a solid;
* a non-planar boundary loop is refused (no invented plane);
* the explicit no-rescue arm still refuses `no-closed-shell`;
* an already closed part takes the old path byte-for-byte (same STEP
  text, no rescue metadata).

`tests/test_exact_step_dyn126_csvs.py` runs
`scripts/triage/check_exact_step_dyn126_csvs.py` over the committed CSVs:
it enforces the minimum samples (100 >= 60, 200 >= 150), the exact
Rule 1/2/3 cells and numeric gates on every exact row, at least one gain,
zero losses, the rescue metadata on every gain, and the causes/summary
arithmetic.

## Limits

* This is a **sample**, not a new full-dev rate. The historical dyn-125
  baseline remains **530 / 1,381 (38.3780%)**; no full-dev run is claimed
  for this patch.
* One 300 s timeout is a performance regression on a non-exact part. The
  per-part cap remains the fail-closed backstop, so a slow rescue cannot
  become an invalid exact row.
* The retry adds surface the decoded bytes did not carry, but only planar
  caps built from existing loop vertices; the existing `close_shells`
  gates and the OCCT validator both have to accept them.
* `surface_fit.py` and `src/catpart/geometry/*` were not modified. The
  4 `unfitted-faces` cap rows document that boundary.
* Held-out v1 was not opened; held-out v2 was never touched. No CATIA
  binary, emitted STEP or runtime JSONL is committed.

## Reproduction

The sample arms:

```sh
RUN="$HOME/.local/state/catpart-parser/coding-plan/runs/dyn-126"
# Runtime-only setup (not committed): select the same sha256-order prefixes
# from dyn-125-dev-parts.csv, copy their manifest rows, then run both arms.
PYTHONPATH=scripts/triage:src .venv/bin/python \
  scripts/triage/exact_step_corpus_run.py \
  --split dev --manifest "$RUN/sample-cohort.csv" \
  --corpus-root /home/alan/dev/catpart-corpus --batch-size 25 \
  --part-timeout-s 300 --resume --out-jsonl "$RUN/cohort-before.jsonl" \
  --emitter exact_step_emitter:emit_exact_step_no_rescue \
  --occ-python "$HOME/.local/share/catpart-occ/bin/python"
```

The after arm is the same command with
`--emitter exact_step_emitter:emit_exact_step`; the regression arms use
`sample-regression.csv`. The runtime manifests and JSONLs stay under the
`RUN` directory shown above. The committed builder and checker are:

```sh
.venv/bin/python scripts/triage/build_exact_step_dyn126_csvs.py
.venv/bin/python scripts/triage/check_exact_step_dyn126_csvs.py --summary
```

## Artifacts

* [`dyn-126-sample-parts.csv`](data/dyn-126-sample-parts.csv) -- 300
  per-part rows with both arms, outcomes, OCCT cells, and rescue metadata.
* [`dyn-126-summary.csv`](data/dyn-126-summary.csv) -- population counts
  recomputed from the parts.
* [`dyn-126-causes.csv`](data/dyn-126-causes.csv) -- cause counts by
  population and arm.
* [`build_exact_step_dyn126_csvs.py`](../../scripts/triage/build_exact_step_dyn126_csvs.py)
  and
  [`check_exact_step_dyn126_csvs.py`](../../scripts/triage/check_exact_step_dyn126_csvs.py).
