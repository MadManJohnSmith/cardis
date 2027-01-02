---
sources:
  - docs/evidence/data/dyn-994-sweep-profiles.csv
  - docs/evidence/data/dyn-994-sweep-profiles-parts.csv
  - docs/evidence/data/dyn-994-sweep-profiles-exact.csv
---
# dyn-994: Sweep profiles of classes 0x64 and 0x6E (2027-01-02)

Issue #836.

## Question

Do readers for the sweep profile classes `0x64` (a line) and `0x6E` (a curve offset in a plane), and for the surface class `0xFB`, make more Dev parts exact without losing one?

## Method and reproduce

`scripts/triage/build_dyn994_sweep_profiles.py` counts the rows of the per-part CSV. It holds every local Dev part whose E5 records include one of the three classes, with its status in the dyn-980 run and its status on the change, both from the official runner (Rules 1-3, 300 s). The two rows of the parts CSV come from a trace of the stored-solid road.

```sh
python scripts/triage/build_dyn994_sweep_profiles.py
python scripts/triage/build_dyn994_sweep_profiles.py --check
```

The layouts, as read from the two twin parts: `0x64` is a point, a unit direction, 1.0 and a range. `0x6E` names a base curve and holds its range, the word 1, a signed distance, a plane normal and a range; the point is the base point moved by the distance along tangent × normal. It is written as a cubic B-spline within 1e-7 [derived: fit limit] mm of that law. `0xFB` names the surface first, as the other made surfaces do. No tolerance of the metric changes.

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-994:result-table:begin (written by the builder from the CSV; do not edit) -->
| dyn980_status | head_status | parts |
|---|---|---|
| emitter_refused | emitter_refused | 62 |
| emitter_refused | exact_ok | 1 |
| error | exact_ok | 1 |
| exact_ok | exact_ok | 553 |
| validation_failed | exact_ok | 2 |
| validation_failed | validation_failed | 8 |
| total |  | 627 |
<!-- dyn-994:result-table:end -->

- **No exact part lost** among the 553 that were exact in dyn-980.
- **One part gained by this change:** `9b8fc438a6cc`, from `unfitted-faces` to `exact_ok`. The other moves to `exact_ok` in the table (`07d3c70bcaa6`, `30cad0a34553`, `d665cd12f7be`) are also exact on `main` without the change.
- **Its twin `96a08dd2f098` stays `unfitted-faces`.** Its mesh shows sheet faces that belong to no lump of any body, so the stored solids are not the whole part.

## What this does NOT show

This is not the official exact-STEP figure. The layouts are proven only on the records read here. `30cad0a34553` emits close to the 300 s cap: on a loaded machine it timed out, on the change and on `main` alike.

## Reopen criterion (ADR-0008)

Reopen if a part with one of these classes is lost, or when sheet faces can be written beside solids.

## Sources

- `docs/evidence/data/dyn-994-sweep-profiles.csv` (generated)
- `docs/evidence/data/dyn-994-sweep-profiles-parts.csv`
- `docs/evidence/data/dyn-994-sweep-profiles-exact.csv`
- `scripts/triage/build_dyn994_sweep_profiles.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #836
