---
sources:
  - docs/evidence/data/dyn-955-n461-per-design-speed.csv
---
# dyn-955: N461 per design speed (2027-01-01)

Issue #872.

## Question

<!-- One or two sentences: what is measured, on which parts, and what answer
would count as yes or no.  Write the question before the result. -->
TODO

## Method and reproduce

<!-- Inputs (committed CSVs only, or the run that produced them), the cohort,
what build() computes, and any tolerance with the ADR that allows it. -->
`scripts/triage/build_dyn955_n461_per_design_speed.py` writes
`docs/evidence/data/dyn-955-n461-per-design-speed.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn955_n461_per_design_speed.py
python scripts/triage/build_dyn955_n461_per_design_speed.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-955:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
<!-- dyn-955:result-table:end -->

TODO

## What this does NOT show

<!-- The limits: parts, versions or splits not covered, effects not measured,
claims a reader might draw that the data does not support. -->
TODO

## Reopen criterion (ADR-0008)

<!-- The measured evidence that would reopen this result, and the experiment
that would produce it (ADR-0008 rule 2). -->
TODO

## Sources

- `docs/evidence/data/dyn-955-n461-per-design-speed.csv` (generated)
- `scripts/triage/build_dyn955_n461_per_design_speed.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #872
