---
sources:
  - docs/evidence/data/dyn-1002-dev-current-verdicts.csv
  - docs/evidence/data/dyn-1002-runs.csv
  - docs/evidence/data/dyn-1002-occt-check.csv
---
# dyn-1002: current verdict of the parts dyn-980 left in timeout, worker and five single causes (2027-01-02)

Issue #836.

## Question

Of the Dev parts that dyn-980 recorded as `timeout`, `worker` or one of five
single causes, what does each one get on `main` `56e559d5`, and does any pass
within the caps (emitter 300 s, validator 60 s) that was not exact there?

## Method and reproduce

The parts with a local file ran with the official runner, three runners on a
4-core cloud machine. Those that ended in `worker_timeout` ran again with
`--validator-timeout-s 1500`, and `50cd280f35dc` ran alone with
`--part-timeout-s 580`. Every run is a row of
[dyn-1002-runs.csv](data/dyn-1002-runs.csv). The parts exact within the caps were
emitted again and checked with `BRepAlgoAPI_Check`
([findings](data/dyn-1002-occt-check.csv),
`scripts/triage/dyn1002_occt_check.py <folder of STEP files>`).

```sh
python scripts/triage/exact_step_corpus_run.py --manifest <rows of the parts> \
    --corpus-root . --split dev --emitter exact_step_emitter:emit_exact_step \
    --part-timeout-s 300 --out-jsonl <out>.jsonl
```

`scripts/triage/build_dyn1002_dev_current_verdicts.py` writes
`docs/evidence/data/dyn-1002-dev-current-verdicts.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn1002_dev_current_verdicts.py
python scripts/triage/build_dyn1002_dev_current_verdicts.py --check
```

## Result

<!-- dyn-1002:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
| exact within the caps with an OCCT self-intersection finding beyond vertex/vertex | 7 |
| exact within the official caps | 8 |
| over 300 s, verdict with the cap raised in dyn-971 or dyn-986: emitter_refused | 3 |
| over 300 s, verdict with the cap raised in dyn-971 or dyn-986: exact_ok | 1 |
| over 300 s, verdict with the cap raised in dyn-971 or dyn-986: no record | 1 |
| over 300 s, verdict with the cap raised in dyn-971 or dyn-986: rule3 | 1 |
| over 300 s, verdict with the cap raised in dyn-971 or dyn-986: unfitted-faces | 5 |
| parts | 45 |
| verdict: emitter over 300 s | 10 |
| verdict: exact | 8 |
| verdict: exact in a solo rerun, emit 286 s, after a timeout in the loaded run | 1 |
| verdict: exact only with the validator cap lifted | 2 |
| verdict: not run: file not available | 6 |
| verdict: refused: edge-spline-exceeded | 1 |
| verdict: refused: fit-budget-exceeded | 1 |
| verdict: refused: no-closed-shell | 1 |
| verdict: refused: unfitted-faces | 4 |
| verdict: rule2 failed | 1 |
| verdict: rule3 failed | 9 |
| verdict: validator gave no verdict at 1500 s | 1 |
<!-- dyn-1002:result-table:end -->

* Within the caps, 8 parts are exact. One of them, `086a4effaab7`, was not in the
  earlier re-measurements on the board as far as we found; it emitted in 288 s,
  so a slower or loaded machine loses it.
* `50cd280f35dc` timed out in the loaded run and passed alone in 286 s.
* `25aeb5a0fa3d` and `f4a5df2adceb` pass Rules 1 to 3 only with the validator cap
  lifted. This is not a metric gain.
* `6489ed166ecf` now finishes emitting and fails Rule 3 with a vertex 163.8 mm
  from the mesh. Its cause was not traced here (issue #1895 is about edges far
  from their face and may be related; not checked).
* 7 of the 8 exact parts have an OCCT self-intersection finding beyond
  vertex/vertex. A finding is not proof of a false exact: #1853 classes such
  findings, and the rule question is with the owner.

## What this does NOT show

* Six parts have no local file and were not run.
* One run per part per cap, on a shared cloud machine; times near a cap depend on
  the machine. This is not the official figure and changes none.
* The verdicts at raised caps for the parts still over 300 s come from dyn-971 and
  dyn-986, measured on older heads; they were not repeated.
* `bad44bdf52f5` has no validator verdict even at 1500 s.

## Reopen criterion (ADR-0008)

A full Dev run on the owner's machine that gives a different verdict for a part
listed here, or a change to the emitter or validator after `56e559d5`.

## Sources

- `docs/evidence/data/dyn-1002-dev-current-verdicts.csv` (generated)
- `scripts/triage/build_dyn1002_dev_current_verdicts.py`
- `docs/evidence/data/dyn-1002-runs.csv`, `docs/evidence/data/dyn-1002-occt-check.csv`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #836
