---
sources:
  - docs/evidence/data/dyn-972-published-metrics.csv
  - docs/evidence/data/dyn-972-parts.csv
  - docs/evidence/data/dyn-972-parts-summary.csv
---
# dyn-972: every published metric, and which misses have a proven reason (2027-01-01)

Issue #798. It follows [dyn-952](2027-01-01-dyn-952-metric-gaps.md), which
counted buckets. This note adds the figures that dyn-952 left out and joins
each missed Dev part to the record that explains it.

## Question

For each figure published in the READMEs, `docs/` and `site/`: what is it, how
is it produced, and for what is missing from 100% is there a proven reason per
item, on record?

## Method and reproduce

Committed files only. No part was opened, nothing was measured again, and
held-out v2 was not touched.

```sh
python scripts/triage/build_dyn972_published_metrics.py
python scripts/triage/build_dyn972_published_metrics.py --check
```

**proven** means a committed record says why the item cannot pass as the metric
is defined: not a CATIA file, no model face, no solid stored, or a defect in the
stored bytes. **read since** means a later committed record shows the item
passing, on a later commit; the published figure does not count it. **label
only** means the run gave a failure class and nothing read here proves it.

## Result

### Published figures

<!-- dyn-972:metrics:begin (written by the builder; do not edit) -->
| metric | value | of | published in | source | command | reason for the rest |
|---|---:|---:|---|---|---|---|
| L1 clean-parse, Dev | 1745 | 1751 | README*, results, ROADMAP, supported-formats, site | fitness report 20261226T015858Z-7b6820 | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | yes, per file: parts CSV |
| L1 clean-parse, held-out v1 | 73 | 73 | results, ROADMAP | same report | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | at 100% |
| L2 mesh, Dev | 1297 | 1381 | README*, results, supported-formats, site | same report | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | yes, per part: parts CSV |
| L2 mesh, held-out v1 | 61 | 61 | README*, results, ROADMAP, site | same report | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | at 100% |
| L2 mesh, held-out v2 | 292 | 319 | README*, results, site | fitness/heldout-v2/history.jsonl | one read-only run, never repeated (docs/design/heldout-v2.md) | no, by rule ADR-0005: failure classes only |
| L2 adjusted, Dev | 1345 | 1381 | site/grind.html | same report, field adjusted | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | yes, per part: parts CSV |
| L2 ceiling stated for Dev | 1333 | 1381 | README*, results, ROADMAP, site/results | docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md | dyn-129 census | bound not tight: dyn-948 finds more parts with no model face |
| L2 quality complete, Dev | 556 | 1381 | results, site/results | same report, per-file quality | count files[].l2.quality in the report | no: dup-pin and declined geometry have no per-part proof |
| dup-pin rule, share right on checkable loops (%) | 95.6 | 100 | results | docs/evidence/2026-11-12-curve-entry-analysis.md | curve-entry analysis | no |
| dup-pin welded loops that can be checked (%) | 9.6 | 100 | results | docs/evidence/2026-11-12-curve-entry-analysis.md | curve-entry analysis | no |
| Audi reference area covered (%) | 99.98 | 100 | results, site | docs/evidence/2026-11-29-phase4-fidelity-and-laws.md | reference comparison of that note | no: the missing reference triangles are counted, not explained per triangle |
| L2 R18 pass, Dev | 14 | 29 | README*, results, site | same report | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | yes, per part: parts CSV (L2) |
| TR-1700 submarine parts exported (2026-11 snapshot) | 742 | 757 | site/grind.html | docs/evidence/2026-11-25-unsynthesized-findings.md | historical snapshot | no: dated history, the two snapshots were never reconciled |
| L3 decoded constructs | 20 | 23 | README, results, site | same report | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | CRV-04, CRV-05 yes (dyn-913); SRF-05 open, claim of claude-duet-2 |
| L3 corpus rate | 21659 | 33166 | ROADMAP | docs/evidence/2026-11-18-phase7-close.md | docs/agents/br6-vocabulary-provenance.md (some cells have no generator) | no |
| Exact STEP, Dev | 1028 | 1381 | README*, results, exact-step-progress, supported-formats, site | docs/evidence/data/dyn939-dev-parts.csv | python scripts/triage/run_exact_step_dyn939_dev.py --mode fresh | part of the parts only: parts CSV |
| Parity Python and Rust, full corpus | 3266 | 3266 | README*, results, site | fitness/baselines.json | python scripts/fidelity_run.py | at 100%, dated 2026-11-29 |
| Parity Python and browser WASM, parts | 1442 | 1442 | README*, results, site | fitness/baselines.json | python scripts/wasm_parity.py | at 100%, dated 2026-11-29 |
| Parity Python and WASM, Dev | 1381 | 1381 | README*, results, site | fitness/baselines.json | python scripts/wasm_parity.py --split dev | at 100%, dated 2026-12-25 |
| Round-trip byte identity, Dev | 1496 | 1751 | results | same report, per-file roundtrip | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | fixed on main: docs/evidence/2027-01-01-n84-full-dev-roundtrip.md |
| Round-trip byte identity, held-out v1 | 73 | 73 | results | same report | python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness | at 100% |
| TR-1700 files above half of faces matched | 0 | 9 | results, exact-step-progress, site | docs/evidence/data/n502-issue83-rerun-summary.csv | python scripts/triage/step_oracle_fidelity.py (dyn-859 note) | no: one of the files explained (dyn-868) |
| TR-1700 faces matched | 16921 | 442668 | results, exact-step-progress, site | docs/evidence/data/n502-issue83-rerun-summary.csv | same run | no, except MD-Medio-Stern (dyn-868) |
| TR-1700 STEP-part assignments that export | 376 | 710 | results, exact-step-progress, site | docs/evidence/2026-12-21-dyn-859-n502-issue83-rerun.md | same run | no: failure labels only (n501 CSVs) |
| Record-set probe | 92 | 92 | results, exact-step-progress, site | docs/evidence/data/dyn81-record-set-exact-summary.csv | python scripts/triage/check_dyn81_csvs.py | at 100%, not a corpus figure |
| Format claims established | 121 | 159 | ROADMAP | docs/format/*.md | python scripts/triage/check_format_claims.py | no: each row is labelled candidate or open, not proven out of reach |
| Files with a detected CATIA version | 1480 | 1818 | corpus-report, ROADMAP | manifests/corpus-manifest.csv | python -I scripts/triage/backfill_version.py | no: marker searched in the first 64 [derived: search window] KB only |
| Files with the V5_CFV2 magic | 1818 | 1824 | corpus-report, ROADMAP | manifests/corpus-manifest.csv | corpus scan | yes, per file: docs/corpus-report.md |
<!-- dyn-972:metrics:end -->

Left out: run-to-run history (earlier exact-STEP and L2 figures), phase
acceptance bars that are closed, corpus composition, and the observation rates
inside `docs/format/` rows, which describe the corpus and are not targets. The
per-release L2 table is covered by the L2 Dev parts. Held-out parts have no
per-part rows here.

### Missed Dev parts

<!-- dyn-972:parts:begin (written by the builder; do not edit) -->
| metric | label in the published run | proven | read since | label only | all |
|---|---|---:|---:|---:|---:|
| L1 | missing-invariant | 5 | 0 | 0 | 5 |
| L1 | not-catia-container | 1 | 0 | 0 | 1 |
| L2 | empty-mesh | 54 | 0 | 0 | 54 |
| L2 | empty-geometry-store | 15 | 1 | 0 | 16 |
| L2 | missing-geometry-store | 7 | 6 | 0 | 13 |
| L2 | degenerate-triangles | 1 | 0 | 0 | 1 |
| exact | no-closed-shell | 101 | 1 | 3 | 105 |
| exact | timeout | 0 | 9 | 80 | 89 |
| exact | rule3 | 0 | 18 | 49 | 67 |
| exact | export-failed | 22 | 2 | 5 | 29 |
| exact | worker | 0 | 5 | 21 | 26 |
| exact | unfitted-faces | 0 | 0 | 21 | 21 |
| exact | BRepCheck | 0 | 0 | 12 | 12 |
| exact | fit-budget-exceeded | 0 | 0 | 3 | 3 |
| exact | edge-spline-exceeded | 0 | 0 | 1 | 1 |
| L1 | all | 6 | 0 | 0 | 6 |
| L2 | all | 77 | 7 | 0 | 84 |
| exact | all | 123 | 35 | 195 | 353 |
<!-- dyn-972:parts:end -->

Limits of the "proven" rows:

- [dyn-948](2027-01-01-dyn-948-l2-no-face-census.md) used one-off scanners that
  are not committed, so CI cannot recompute its verdicts.
- [dyn-941](2026-12-31-dyn-941-no-closed-shell-census.md) counts a missing lump
  record; a record that the readers do not parse would look the same.
- "read since" mixes several commits. It is not a new figure, and a later merge
  can have undone a row (board #1175 reports longer STEP load times after
  #1775).

## Next queue: figures that still lack a reason

1. Exact STEP: every part in the "label only" column, by label in the table.
   `timeout`, `worker`, `rule3`, `unfitted-faces` and the emitter errors have
   claims on board #1175; the rest of each label needs a per-part record from
   the next full run.
2. L2 quality complete: the parts that pass with `dup-pin` welds or declined
   geometry. No record says why the skip slots cannot be read.
3. `dup-pin` accuracy: the welded loops that fail the check, and those that
   cannot be checked.
4. TR-1700: the unmatched faces outside `MD-Medio-Stern`, and the STEP-part
   assignments that do not export.
5. Audi: the reference triangles that the export lacks.
6. L3: SRF-05 (claimed), and the corpus rate, which has no per-loop reason.
7. Format claims that are `candidate` or `open`.
8. Files with no detected CATIA version: search the whole file, not the first
   64 KB.
9. Held-out v2 failures: ADR-0005 forbids looking at them. Only the owner can
   decide whether the rule itself counts as the reason.
10. The L2 ceiling and the credited negatives are looser than dyn-948 supports.
    Changing either changes a published figure: owner's call.
11. The submarine history on `site/grind.html` has two snapshots that were never
    reconciled.

## Changed with this note

- `docs/ROADMAP.md`: the L2 status row showed the accepted run of 2026-12-12 as
  current; it now shows the run of 2026-12-26.
- `docs/results.md`: added the later round-trip measurement and the dyn-948
  census beside the dated figures. No published figure changed.

## What this does NOT show

- The state of `main`: figures keep their own run dates.
- That any open item can be closed.
- The official exact figure, L3 and gh-pages were not changed.

## Reopen criterion (ADR-0008)

Redo the tables when a full exact-STEP run or an accepted fitness row replaces a
published figure.
