---
sources:
  - docs/evidence/data/dyn-998-seed-scan-speed.csv
  - docs/evidence/data/dyn-998-timing.csv
  - docs/evidence/data/dyn-998-profile.csv
  - docs/evidence/data/dyn-998-synthetic.csv
---
# dyn-998: Seed scan speed (2027-01-02)

Issue #872.

## Question

Can the span-seed scan and `_descend` in `spline_geometry.py` be made faster
with the same output, so that slow Dev parts emit sooner?

## Method and reproduce

One slow Dev part, `6dc601c83817`, was profiled with `cProfile` on `main` at
`43f8d79d`. The lever (`dyn-998-lever.diff`) keeps only the nearest samples of a
per-span scan (`heapq.nsmallest`) and does not refine a second time from the
start already refined. It was compared with the old function on random patches,
and timed on two Dev parts, each side pinned to one core, the two sides at the
same time.

`scripts/triage/build_dyn998_seed_scan_speed.py` writes
`docs/evidence/data/dyn-998-seed-scan-speed.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn998_seed_scan_speed.py
python scripts/triage/build_dyn998_seed_scan_speed.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-998:result-table:begin (written by the builder from the CSV; do not edit) -->
| key | value |
|---|---|
| real_base_cpu_s | 1113.8 |
| real_lever_cpu_s | 1133.0 |
| real_parts_with_differing_output | 0 |
| share_span_seed_nearest_pct | 9.6 |
| share_descend_pct | 1.3 |
| synthetic_calls | 24000 |
| synthetic_differences | 0 |
| synthetic_gain_pct | 9.3 |
<!-- dyn-998:result-table:end -->

Negative result. On random patches the lever gave the same answers and was
faster, but on the two real parts it showed no gain above the run-to-run noise,
and their output was the same. The span-seed retry is a small share of the
emitter's profiled time and `_descend` smaller still. The code is not changed.

## What this does NOT show

- Two parts timed and one profiled; a part with many long patches could differ.
- The STEP of `6dc601c83817` is not written (refused), so only its summary was
  compared.
- No full Dev run.

## Reopen criterion (ADR-0008)

A profile of a Dev part near the emitter cap in which the span-seed retry is the
largest cost.

## Sources

- `docs/evidence/data/dyn-998-seed-scan-speed.csv` (generated)
- `docs/evidence/data/dyn-998-timing.csv`, `dyn-998-profile.csv`, `dyn-998-synthetic.csv`
- `docs/evidence/data/dyn-998-lever.diff`
- `scripts/triage/build_dyn998_seed_scan_speed.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #872
