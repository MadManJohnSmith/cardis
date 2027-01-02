# Exact STEP progress

**Status snapshot: 2027-01-01 (dyn-980 Dev run) · 2026-12-21 (TR-1700, dyn-859)**

This page is the current guide to the post-v1 exact STEP work. It separates
whole-corpus results from opt-in experiments and from the CATIA fidelity
scoreboard. A successful experimental solid is not automatically part of the
official corpus score or the default mesh export.

## What the project is trying to achieve

There are two related measures:

1. **Exact STEP solids on Dev:** produce a STEP B-rep that passes the
   preregistered OCCT checks for construction eligibility, valid closed solids,
   and mesh-to-solid volume and vertex-distance fidelity. The official Dev
   population is 1,381 parts. Development and tuning use Dev plus the TR-1700
   oracle; held-out v1 stays reserved for the final evaluation, and held-out v2
   is not opened.
2. **CATIA face fidelity on TR-1700 (Issue #83):** match more than 50% of the
   oracle faces on at least 5 of the 9 STEP files. A valid exact solid does not
   by itself establish that its faces are paired to CATIA's oracle.

## Scoreboard

| Track | Latest committed measurement | Current interpretation |
|---|---|---|
| Whole Dev exact STEP | dyn-980: **1,151/1,381 (83.35%)**, measured 2027-01-01 on `main` e814a16d under the current Rule 1 contract. [Parts CSV](evidence/data/dyn980-dev-parts.csv) · [summary CSV](evidence/data/dyn980-dev-summary.csv) · [vs dyn-939](evidence/data/dyn980-vs-dyn939.csv) · [dyn-980 evidence](evidence/2027-01-01-dyn-980-exact-dev.md). Earlier dyn-939: **1,028/1,381 (74.44%)**, measured 2026-12-25 on `main` b22f1561 under the current Rule 1 contract. [Parts CSV](evidence/data/dyn939-dev-parts.csv) · [summary CSV](evidence/data/dyn939-dev-summary.csv) · [vs dyn-938](evidence/data/dyn939-vs-dyn938.csv) · [dyn-939 evidence](evidence/2026-12-25-dyn-939-dev-rerun.md). Earlier dyn-938: 962/1,381 (69.66%), 2026-12-24 · [Parts CSV](evidence/data/dyn938-dev-parts.csv) · [summary CSV](evidence/data/dyn938-dev-summary.csv) · [vs dyn-936](evidence/data/dyn938-vs-dyn936.csv) · [dyn-938 evidence](evidence/2026-12-24-dyn-938-dev-rerun.md). Earlier dyn-936: 938/1,381 (67.92%), 2026-12-23 · [Parts CSV](evidence/data/dyn936-dev-parts.csv) · [summary CSV](evidence/data/dyn936-dev-summary.csv) · [vs dyn-930](evidence/data/dyn936-vs-dyn930.csv) · [dyn-936 evidence](evidence/2026-12-23-dyn-936-dev-rerun.md). Earlier dyn-930: 886/1,381 (64.16%), 2026-12-23 · [Parts CSV](evidence/data/dyn930-dev-parts.csv) · [summary CSV](evidence/data/dyn930-dev-summary.csv) · [vs dyn-890](evidence/data/dyn930-vs-dyn890.csv) · [dyn-930 evidence](evidence/2026-12-23-dyn-930-dev-rerun.md). Earlier dyn-890: 739/1,381 (53.51%), 2026-12-22 · [Parts CSV](evidence/data/dyn890-dev-parts.csv) · [summary CSV](evidence/data/dyn890-dev-summary.csv) · [vs N-401](evidence/data/dyn890-vs-n401.csv) · [dyn-890 evidence](evidence/2026-12-22-dyn-890-dev-rerun.md). Earlier N-401: 609/1,381 (44.10%), 2026-12-13 · [parts CSV](evidence/data/n401-dev-parts.csv) · [N-401 evidence](evidence/2026-12-13-n401-dev-rerun.md). dyn-125: 530/1,381 (38.38%), 2026-12-09 · [parts CSV](evidence/data/dyn-125-dev-parts.csv) · [dyn-125 evidence](evidence/2026-12-09-dyn-125-current-rule1-dev.md) | Current whole-Dev exact-solid score from the dyn-980 run: 124 parts gained and 1 lost (`a380a2c5ed10`, a false exact removed on purpose) against dyn-939. 150 exact parts have more than one solid; the scan for a hole written as a solid was last run for dyn-939 ([note](evidence/2026-12-25-dyn-939-dev-rerun.md#holes-written-as-solids)) and was not repeated. The applied Rule 3 volume tolerance is persisted per row; it is per-part (max 0.250000), so 807 exact rows exceed 1e-4 relative volume error and 163 exact rows carry an applied tolerance above 0.1: a pass is not tight volume agreement. Historical wave 5 was 502/1,381 (36.35%) under the earlier Rule 1 contract; the comparison is observational, not causal. Separate from CATIA face fidelity. |
| Record-set exact STEP probe | Historical bounded probe: the dyn-81 run recorded **92/92 candidates** and **2/2 controls** passing Rules 1–3; 94 rows and **984 emitted faces**. [Detail CSV](evidence/data/dyn81-record-set-exact.csv) · [summary CSV](evidence/data/dyn81-record-set-exact-summary.csv) · [dyn-81 note](evidence/2026-12-08-dyn-81-record-set-exact.md) | A fixed, opt-in run from before the later Rule 1 and signed-volume fixes. The rows use eligible surfaces/names and positive mesh volumes, but the probe has not been rerun. These are decoded record-set territories, not 92 proven CATIA bodies or 92 new corpus parts, and this is not a corpus figure. |
| TR-1700 Issue #83 | Latest committed verdict (dyn-859, 2026-12-21): **0/9** exceeded 50% matched faces under both strict and half-cylinder metrics; half-cylinder matched **16,921/442,668 faces (3.82%)**. [Per-STEP CSV](evidence/data/n502-issue83-rerun-per-step.csv) · [summary CSV](evidence/data/n502-issue83-rerun-summary.csv) · [dyn-859 note](evidence/2026-12-21-dyn-859-n502-issue83-rerun.md). Earlier wave-6 run, 2026-12-07: 14,098 faces (3.18%) · [note](evidence/2026-12-07-issue83-wave6-reeval.md) | Measured under the current contract, and still a negative. 376 of the 710 STEP-part assignments export. In `MD-Medio-Stern`, 26 products that now export still miss 70,892 faces, most of them not in the CATParts ([dyn-868](evidence/2026-12-21-dyn-868-n503-exported-unmatched.md)). The owner keeps the matcher as it is. Target: at least 5/9. |

**Do not combine these rows.** The whole-Dev figure counts Dev parts (wave 5
is historical), dyn-81 counts selected record-set territories and controls,
and Issue #83 counts oracle STEP files.

## What changed on `main`

The following changes are merged and present in the snapshot above:

- **dyn-80 / PR #185:** retry the measured split-table interpretation for
  mixed compact see-body `0x50` records.
- **dyn-77 / PR #187:** add an opt-in export of independent record-set
  components; the default exporter remains unchanged.
- **dyn-121 / PR #189:** restore the preregistered Rule 1 metric boundary.
  Exporter support for `SURFACE_OF_REVOLUTION` remains, but it is not Rule 1
  eligible; a B-spline surface must be byte-decoded to count under the metric.
  Provenance residuals must be finite, nonnegative numeric values.
- **dyn-123 / PR #188:** preserve the sign of a computed mesh volume. An
  inward-wound mesh can no longer pass Rule 3 because its absolute volume was
  substituted for the preregistered signed value.

Merged after dyn-939 and counted by the 1,151 of dyn-980: the changes on `main`
up to `e814a16d`, not listed or credited one by one. The validator changed too:
see the [dyn-980 note](evidence/2027-01-01-dyn-980-exact-dev.md#what-changed-in-the-validator-since-dyn-939).

Merged after dyn-938 and counted by the 1,028 of dyn-939: #1306, #1307 and #1308, in
[Full results](results.md).

Merged after dyn-936 and counted by the 962 of dyn-938: #1290 and #1291, in
[Full results](results.md).

Merged after dyn-930 and counted by the 938 of dyn-936: the two joined PRs in
[Full results](results.md).

Merged after dyn-890 and counted by the 886 of dyn-930: the changes of 2026-12-22
in [Full results](results.md).

Merged between N-401 and dyn-890, so the 739 counts them. Each change
of this list was compared with the code before it, with no exact part lost:

- **N-428 (+2), N-475 (+4), N-472 (+4):** see [Full results](results.md).
- **N-454 (#869), N-453 (#868) and N-452 (#867), +10 together:** the seam of a
  cylinder starts at the vertex of its closed circle, the cap step also closes
  components that the writer left out, and an arc or ellipse that misses its
  corner is moved onto it.
  [N-452](evidence/2026-12-21-n452-kernel-invalid-wires.md) ·
  [N-453 and N-454](evidence/2026-12-21-n453-n454-seam-and-caps.md)
- **N-262 (#1142), +36:** the simplest facet reader skipped records, and the
  holes made the writer refuse the part.
  [dyn-863](evidence/2026-12-21-dyn-863-clean-store-facets.md)
- **Cavities (#1166), +1:** an inner shell is a cavity only when the file stores
  it wound inward. The STEP and the reference volume of Rule 3 now agree on it.
  [ADR-0012](adr/0012-the-file-winding-says-what-is-a-cavity.md) ·
  [dyn-867](evidence/2026-12-21-dyn-867-cavity-reference-volume.md)
- **N-429 (#855), +8:** the exporter no longer fits a surface of revolution or a
  generic B-spline, which Rule 1 refuses. It looks for the B-spline that the
  file stores instead. Measured on all 1,381 parts.
  [dyn-882](evidence/2026-12-22-dyn-882-n429-generic-bspline-fit.md)

Four ideas were measured and ruled out on 2026-12-21, with no part gained:
[N-426](evidence/2026-12-19-n426-h3-close-band-denser-graph-net.md),
[N-441](evidence/2026-12-21-N-441-conditioning-cause.md),
[N-442](evidence/2026-12-21-n442-search-cause.md) and
[N-455](evidence/2026-12-19-n455-budget-refusals.md).

The exact STEP renderer is still an opt-in research path. The default
`catpart-export` command writes a binary PLY mesh and prints a JSON summary.
Faceted STEP output is a separate workflow; it is not produced by
`catpart-export`.

## Next steps

1. Work on what stops the other 230 parts. The largest causes are
   `empty-mesh-no-surface` (54), `no-closed-shell` (35), Rule 3 (29),
   `unfitted-faces` (29), `timeout` (26) and `export-failed` (22).
2. Use the record-set probe as evidence for the opt-in component path, while
   continuing to label the sets as candidates until CATIA body identity is
   established. Any default-path adoption needs its own measured before/after
   result.

## Branch and merge status at this snapshot

The decoder, record-set probe, Rule 1 correction, and signed-volume fix listed
above have all been merged to `main`. The dyn-980 whole-Dev run (2027-01-01,
1,151/1,381, `main` e814a16d) is the current committed measurement; its builder
and checker is `scripts/triage/build_dyn980_exact_dev.py`. The wrapper of the
dyn-939 run (2026-12-25, 1,028/1,381) is
`scripts/triage/run_exact_step_dyn939_dev.py`, pinned to the runner, emitter,
validator and `exact_types.py` at `main` `b22f1561`, and its checker is
`scripts/triage/check_exact_step_dyn939_csvs.py`. It uses the N-401 wrapper and
checker with new hashes and paths. The instrumented dyn-125 whole-Dev run
was measured with the evidence above; the applied Rule 3 volume
tolerance is persisted per row and the strict artifact checker passes. After the active
runner exited, the preflight wrapper validated all 1,381 payload hashes, the
complete manifest-ordered JSONL, source hashes, validator/emitter selection,
OCP version, and selftests. It then resumed the complete JSONL as a no-op and
reconfirmed 530/1,381. A new run must use
`scripts/triage/run_exact_step_dyn939_dev.py --mode fresh` with a new run
directory (or a wrapper re-pinned to the sources of the day: the dyn-125
wrapper refuses the current sources). The wrapper verifies payload hashes,
manifest-ordered resume coverage, Rule 3 tolerance coverage, the authoritative
validator/emitter, and both light selftests before launching the runner. The
CATIA TR-1700 face-fidelity track was measured again under the current contract
on 2026-12-21 (dyn-859) and is still negative, 0 of 9.
Phase 7's 0/1,442 remains a dated 2026-11-18 historical baseline.

The committed evidence and its checkers are the source for the figures above:

```sh
python scripts/triage/check_exact_step_wave5_csvs.py
python scripts/triage/check_exact_step_dyn125_csvs.py
python scripts/triage/check_exact_step_n401_csvs.py
python scripts/triage/check_exact_step_dyn890_csvs.py
python scripts/triage/check_exact_step_dyn930_csvs.py
python scripts/triage/check_exact_step_dyn936_csvs.py
python scripts/triage/check_exact_step_dyn938_csvs.py
python scripts/triage/check_exact_step_dyn939_csvs.py
python -m pytest -q tests/test_dyn125_preflight.py tests/test_n401_preflight.py
python scripts/triage/check_dyn81_csvs.py
python scripts/triage/check_issue83_verdict_csvs.py \
  --per-step docs/evidence/data/n502-issue83-rerun-per-step.csv \
  --summary docs/evidence/data/n502-issue83-rerun-summary.csv
```

The corpus-free test exercises JSONL prefix rejection and command construction.
Before a long run or continuation, the preflight wrapper additionally hashes
all 1,381 Dev/part payloads against the frozen manifest, checks metric source
hashes and the OCCT interpreter, proves delegation and tuple-emitter selection,
runs the runner and evidence-checker selftests, and records the invocation in
`preflight-invocations.jsonl` under the run directory. Use `--check-only` to
run these gates without launching the corpus process.
