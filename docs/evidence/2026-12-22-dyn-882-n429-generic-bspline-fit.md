---
sources:
  - docs/evidence/data/dyn-882-n429-generic-bspline-fit.csv
  - docs/evidence/data/dyn-882-n429-parts.csv
  - docs/evidence/data/n401-dev-parts.csv
---
# dyn-882: two fits that Rule 1 refuses hid 8 exact parts on Dev (2026-12-22)

Issue #855.

## Question

When no plane, cylinder, cone, sphere or torus explains a face, the exact
exporter fitted a surface of revolution and then a generic B-spline. Rule 1
(ADR-0006) refuses both, and a face that took one was never compared with the
B-spline records of the file. How many Dev parts end that way, how long does it
take, and what happens if the exporter skips both fits?

## Method and reproduce

Two runs of all Dev parts on the build VM, one after the other, with the Rules
1 to 3 validator and the usual limit of 300 s per part [derived: `--part-timeout-s`
in `exact_step_vm_swarm.sh`]:

- **after**: the exporter at `564495c4`, which skips both fits;
- **base**: the same commit with both fits back on, counted and timed
  (`probe_n429_generic_fit.py`). This is the exporter of `415d4ad0`.

No tolerance, rule or limit changed. The seconds are the sum over the parts, and
many parts run at the same time on the VM.

```sh
# on the build VM, from the repo root
export N429_STATS=$PWD/.runtime/n429/stats
TOTAL=1381 OUT=.runtime/n429/after bash scripts/triage/exact_step_vm_swarm.sh
TOTAL=1381 OUT=.runtime/n429/base EMITTER=probe_n429_generic_fit:emit_with_both_fits \
  bash scripts/triage/exact_step_vm_swarm.sh
# then, with the output of both runs
python scripts/triage/build_dyn882_n429_generic_bspline_fit.py --from-run .runtime/n429
python scripts/triage/build_dyn882_n429_generic_bspline_fit.py --check
```

## Result

<!-- dyn-882:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
| Dev parts | 1381 |
| parts with a surface of revolution fit, base | 184 |
| parts with a generic B-spline fit, base | 173 |
| parts with either fit, base | 242 |
| exact_ok among them, base | 0 |
| exact_ok among them, after | 8 |
| exact_ok, base | 696 |
| exact_ok, after | 705 |
| parts gained | 9 |
| parts lost | 0 |
| parts changed | 65 |
| rule1:revolution, base | 9 |
| rule1:revolution, after | 0 |
| rule1:bspline, base | 7 |
| rule1:bspline, after | 0 |
| unfitted-faces, base | 225 |
| unfitted-faces, after | 288 |
| edge-spline-exceeded, base | 142 |
| edge-spline-exceeded, after | 91 |
| timeout, base | 38 |
| timeout, after | 35 |
| seconds in the revolution fit, base | 4121 |
| seconds in the bspline fit, base | 2187 |
| emit seconds, base | 31330 |
| emit seconds, after | 30074 |
| parts without a timeout in either arm | 1343 |
| their emit seconds, base | 19930 |
| their emit seconds, after | 18714 |
<!-- dyn-882:result-table:end -->

- **242 parts took at least one of the two fits, and none of them was exact.**
  Without the fits, 8 of them are exact. No part is lost.
- The table counts 9 gained parts. In the ninth, `89d0279a1f27`, neither fit
  found a surface: it finishes close to the time limit, and it was already exact
  in N-401 (`n401-dev-parts.csv`). It is not a gain of this change.
- The 16 Rule 1 failures are gone. Of those parts, 15 now refuse as
  `unfitted-faces` before the validation, and one is exact.
- `edge-spline-exceeded` falls from 142 parts to 91. Of the parts that leave it,
  44 now show their real cause, `unfitted-faces`, 7 are exact, and one reaches
  the validation and fails Rule 3. One part comes in from `unsupported-surface`.
- Total emit time falls from 31,330 s to 30,074 s, and from 19,930 s to 18,714 s
  over the 1,343 parts without a timeout. That is less than the
  6,308 [derived: 4121 + 2187] s of the two fits, because the later steps now
  have more work. The CSVs do not time those steps one by one.

The exporter now skips both fits (`rule1_only=True` in `refine_face_groups`).
The early refusal that #855 proposed, `fitted-bspline-not-rule1`, is not needed:
the exporter no longer makes such a face.

## What this does NOT show

- It is not the official exact rate. That one moves only with a pre-registered
  run such as N-401, and this run did not repeat the parts that lost their
  validator worker.
- `8e8500b1c062`, one of the 8, needs 289 s and can time out on a slower or
  busier computer.
- Other users of `refine_face_groups` (the fitness runner and the triage scripts)
  keep both fits.
- Dev only. No held-out file was opened (ADR-0005).

## Reopen criterion (ADR-0008)

Measure again if Rule 1 starts to admit a fitted surface of revolution or a
fitted B-spline, or if a part that is exact with both fits on is not exact with
them off.

## Sources

- `docs/evidence/data/dyn-882-n429-parts.csv` (both runs, one row per part)
- `docs/evidence/data/dyn-882-n429-generic-bspline-fit.csv` (generated from it)
- `scripts/triage/build_dyn882_n429_generic_bspline_fit.py`
- `scripts/triage/probe_n429_generic_fit.py`
- Issue #855
