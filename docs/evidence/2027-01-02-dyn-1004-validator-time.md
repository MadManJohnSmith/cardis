---
sources:
  - docs/evidence/data/dyn-1004-validator-time.csv
  - docs/evidence/data/dyn-1004-validator-runs.csv
---
# dyn-1004: validator time on the parts at the 60 s cap (2027-01-02)

Issue #871.

## Question

Can the validator, with the same verdicts, caps, rules and tolerances, bring
`25aeb5a0fa3d` and `f4a5df2adceb` under the 60 s cap and widen the margin of
`17930babf0fd`? It would count as yes if the time outside OCCT's STEP load were
large enough to close the gap.

## Method and reproduce

<!-- Inputs (committed CSVs only, or the run that produced them), the cohort,
what build() computes, and any tolerance with the ADR that allows it. -->
`scripts/triage/dyn1004_measure.py --sha <sha12> --work <dir>` emits a part as
the runner does and times `_occt_facts` on each STEP it would validate. Its
output is `dyn-1004-validator-runs.csv`: one run per STEP, on a 4-core cloud
machine with `cadquery-ocp` 8.0.1.1.0, three parts at once on one core each.
`distance_s` there excludes `probes_s`. `17930babf0fd` has two STEPs, the
primary one and the stored-solid one.

`scripts/triage/build_dyn1004_validator_time.py` writes
`docs/evidence/data/dyn-1004-validator-time.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn1004_validator_time.py
python scripts/triage/build_dyn1004_validator_time.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-1004:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | step | step_mb | pcurves | load_s | rest_s | total_s | load_share_pct |
|---|---|---|---|---|---|---|---|
| 25aeb5a0fa3d | 0 | 12.6 | 0 | 153.2 | 20.3 | 173.5 | 88 |
| f4a5df2adceb | 0 | 12.6 | 0 | 153.0 | 15.9 | 168.9 | 91 |
| 17930babf0fd | 0 | 77.5 | 0 | 30.2 | 16.5 | 46.7 | 65 |
| 17930babf0fd | 1 | 69.7 | 0 | 25.8 | 15.3 | 41.1 | 63 |
<!-- dyn-1004:result-table:end -->

No, for the two parts over the cap. `25aeb5a0fa3d` and `f4a5df2adceb` write the
same STEP bytes (compared with `cmp`), and loading it takes about 153 s [derived:
load_s], above the 60 s [derived: metric cap] cap before any rule is checked. Removing all the other
work would not bring either under the cap. The STEP holds no PCURVE record, so
OCCT builds them while it loads; that this is where the load time goes is an
inference from the profile claude-tardis reported on #1175 for other parts
(`ShapeFix_Edge::FixAddPCurve`), not measured here. A change there belongs to the
writer of the STEP, not to the validator.

For `17930babf0fd` the load is also the largest share. The validator's own vertex
distance and probe preparation are a few seconds, and the rest is OCCT. In a
separate run with three free cores, `BRepCheck_Analyzer` in parallel mode
answered `True` as before and took 6.3 s and 6.5 s against 7.5 s and 9.6 s
[derived: two repeats each, not in the CSV]. That gain needs idle cores, which a
multi-process corpus run does not have, so no code changes.

No part newly passes, so there is no new self-interference finding to report.


## What this does NOT show

- Each STEP was timed once in this CSV, on a shared machine.
- Other reader settings (for example no shape healing) were not tried: they
  would change what Rules 2 and 3 measure.
- A writer that stores PCURVE records was not tried.
- Parts other than these three were not timed.

## Reopen criterion (ADR-0008)

A STEP for these parts that OCCT loads in well under 60 s with the same
verdicts: write the PCURVE records in the emitter, then run
`dyn1004_measure.py` again and the official runner with the caps unchanged.

## Sources

- `docs/evidence/data/dyn-1004-validator-time.csv` (generated)
- `docs/evidence/data/dyn-1004-validator-runs.csv` (measured)
- `scripts/triage/dyn1004_measure.py`
- `scripts/triage/build_dyn1004_validator_time.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #871
