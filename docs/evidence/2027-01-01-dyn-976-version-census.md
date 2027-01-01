---
sources:
  - docs/evidence/data/dyn-976-version-census.csv
  - docs/evidence/data/dyn-976-version-census-parts.csv
---
# dyn-976: the published version coverage is older than the detector (2027-01-01)

Issue #798.

## Question

dyn-972 gives the 64 KB search window as the reason the CATIA version is
known for 1480 of 1818 files. Is it? For each Dev file the manifest records as
`unknown`: does the current detector find a version in the first 64 KB [derived: search window], and does
the whole file hold one?

## Method and reproduce

The 338 Dev rows with `magic_ok=yes` and `detected_version=unknown` were
downloaded from their `source_url` and matched by sha256.
`scripts/triage/version_census_dyn976.py` runs `detect_version` and then both of
its laws with no window. The builder adds those results to the rows the manifest
already records as detected; those were not run again.

```sh
PYTHONPATH=src python scripts/triage/version_census_dyn976.py --files <dir of files named by sha256[:12]>
python scripts/triage/build_dyn976_version_census.py
python scripts/triage/build_dyn976_version_census.py --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
<!-- dyn-976:result-table:begin (written by the builder from the CSV; do not edit) -->
| rule | detected | of | unknown |
|---|---|---|---|
| manifest column as committed | 1480 | 1818 | 338 |
| current detector, same window | 1739 | 1818 | 79 |
| both laws over the whole file | 1753 | 1818 | 65 |
<!-- dyn-976:result-table:end -->

Mostly no: the window is not the main reason. `detected_version` in the manifest
was written before the pre-R15 law (`docs/evidence/2026-12-14-dyn-807-n602-prer15-version-parity.md`)
and was not backfilled. The current detector finds a version in 259 [derived: 1739 - 1480] of the 338
within the same search window, so coverage is 1739 of 1818, not 1480.

Searching the whole file finds 14 more [derived: 1753 - 1739]; 65 stay unknown.
On 1 file the whole-file answer differs from the windowed one: a marker past the
window takes priority over a pre-R15 string inside it.

## What this does NOT show

- No held-out file was opened; the held-out rows keep their manifest value.
- A pre-R15 string is not checked against another source: the token is the
  leftmost one, and a file can hold tokens of several releases.
- The manifest, `docs/corpus-report.md`, `ROADMAP.md` and the detector are not
  changed. Publishing a new coverage figure is the owner's decision.
- Dev only; the port was not run.

## Reopen criterion (ADR-0008)

If the manifest column is backfilled, the first table row moves to the second
and this note is closed. A whole-file search would need the same change in
`port/src/version.rs` and a timing measurement.

## Sources

- `docs/evidence/data/dyn-976-version-census.csv` (generated)
- `docs/evidence/data/dyn-976-version-census-parts.csv` (generated)
- `scripts/triage/version_census_dyn976.py`
- `scripts/triage/build_dyn976_version_census.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #798
