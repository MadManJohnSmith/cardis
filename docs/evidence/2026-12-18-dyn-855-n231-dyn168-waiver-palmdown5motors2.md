---
sources:
  - docs/evidence/data/dyn-855-n231-dyn168-waiver-palmdown5motors2-frame.csv
  - docs/evidence/data/dyn-855-n231-dyn168-waiver-palmdown5motors2-palm.csv
  - docs/evidence/data/dyn-855-n231-dyn168-waiver-palmdown5motors2-overedges.csv
  - docs/evidence/data/dyn-855-n231-dyn168-waiver-palmdown5motors2-claims.csv
---
# dyn-855: dyn-168 forced-surplus mixed-write waiver end-to-end on PalmDown5motors2 (2026-12-18)

Issue #814.

## Question

Does shipping the dyn-168 forced-surplus mixed-write waiver make
``PalmDown5motors2.CATPart`` pass L2, and if not, which exact edges or
triangles remain non-manifold after the waiver?  The waiver is defined to
clear a rep's missing set only when ``missing > 0``,
``missing == distinct - elem`` and ``decoded points == elem``; it must
not append, invent or tolerance-match any vertex.

## Method and reproduce

<!-- Inputs (committed CSVs only, or the run that produced them), the cohort,
what build() computes, and any tolerance with the ADR that allows it. -->
`scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py` writes
`docs/evidence/data/dyn-855-n231-dyn168-waiver-palmdown5motors2.csv` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py
python scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-855:result-table:begin (written by the builder from the CSV; do not edit) -->
| claim | statement | scope | observations | passes | rate | label | note |
|---|---|---|---|---|---|---|---|
| DYN855_frame_rows | dyn-855 frame is the 101 dyn-129 L2-fail rows sorted by sha256 | all 101 rows | 101 | 101 | 1.0000 | fact | frame rows equal dyn-129 l2_status=fail count |
| DYN855_frame_parts | 95 of the 101 frame rows are manifest kind=part | frame rows | 101 | 95 | 0.9406 | fact | non-part rows are not decoded |
| DYN855_frame_nonparts | 6 of the 101 frame rows are not-a-catpart or unknown | frame rows | 101 | 6 | 0.0594 | fact | 4 not-a-catpart plus 2 unknown |
| DYN855_waiver_surplus | PalmDown rep 0 has exactly one forced-surplus pool vertex | PalmDown5motors2 | 1 | 1 | 1.0000 | fact | pool_vertices_unabsorbed_surplus |
| DYN855_waiver_applied | the dyn-168 waiver applies to PalmDown rep 0 | PalmDown5motors2 | 1 | 1 | 1.0000 | fact | missing == distinct - elem and decoded pts == elem |
| DYN855_palm_l2_status | PalmDown L2 result after the waiver is degenerate-triangles | PalmDown5motors2 | 1 | 0 | 0.0000 | negative | score_failed_check=degenerate-triangles |
| DYN855_palm_over_edges | raw rep 0 seam=None mesh has 10 undirected edges used 4 times | PalmDown rep 0 | 10 | 10 | 1.0000 | fact | edge uses == 4 |
| DYN855_edgguard_refused | EdgeGuard refuses 16 triangles from raw rep 0 seam=None | PalmDown rep 0 | 16 | 16 | 1.0000 | fact | refused triangle list |
| DYN855_seam_area_refused | primary-emit seam makes rep 0 manifold with 0 EdgeGuard refusals | PalmDown rep 0 | 0 | 0 | 1.0000 | fact | seam_area_mesh_manifold=True |
| DYN855_dropdeg_over_edges | dropping the degenerate loop leaves 10 over-used edges | PalmDown rep 0 | 10 | 10 | 1.0000 | negative | degenerate triangle is not the cause |
| DYN855_loopguard_refused | loop-level EdgeGuard refuses 15 sliver loops | PalmDown rep 0 | 15 | 15 | 1.0000 | fact | admits 127220 triangles |
<!-- dyn-855:result-table:end -->

The waiver is applied only to ``bad44bdf`` among the 101 frame rows.  The
raw rep 0 mesh remains non-manifold on ten edges; the primary-emit seam
resolves them by dropping fifteen sliver loops.  Dropping the one
degenerate triangle changes only the degenerate count and leaves the
over-used edges unchanged, so it is not the cause of the non-manifoldness.

## What this does NOT show

<!-- The limits: parts, versions or splits not covered, effects not measured,
claims a reader might draw that the data does not support. -->
This note measures one part and one store span.  It does not change any
other Dev part, does not widen the small-pool tolerance path, and does not
claim that the seam's fifteen dropped loops are geometrically correct
beyond the shipped manifold rule.

## Reopen criterion (ADR-0008)

<!-- The measured evidence that would reopen this result, and the experiment
that would produce it (ADR-0008 rule 2). -->
Reopen if a waiver variant clears the ten over-used edges without the
primary seam, or if the degenerate triangle is shown to be a parser
artifact rather than stored geometry.

## Sources

- `docs/evidence/data/dyn-855-n231-dyn168-waiver-palmdown5motors2.csv` (generated)
- `scripts/triage/build_dyn855_n231_dyn168_waiver_palmdown5motors2.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #814
