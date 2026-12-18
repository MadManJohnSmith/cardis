---
sources:
  - docs/evidence/data/dyn-831-figure-provenance-summary.csv
  - docs/evidence/data/dyn-831-figure-provenance.csv
---
# dyn-831: figure provenance for new evidence notes (2026-12-15)

Issue #947 (N-931), parent #932. Process evidence, no corpus file read.

## Question

`docs/agents/dispatch-recipes.md` and ADR-0008 rule 1 require that every
figure in a note's prose comes from a committed artifact, and until now a
reviewer checked that by hand. #947 asks for a mechanical check: a note
declares its committed CSVs in front matter (`sources:`), and
`scripts/agents/check_note_figures.py` checks every integer of 10 or more,
every fraction `a/b` and every percentage in the note's Result section
against them; any other figure carries `[derived: <formula>]`.

Before the check may block, #947 asks how many false positives it raises
on the 20 most recent notes without "recount" in the name, and sets the
bar: block only if under 10%.

## Method and reproduce

**The checker.** `scripts/agents/check_note_figures.py` reads the sections
whose heading starts with "Result" (with their subsections), skipping
fenced code, HTML comments, code spans and link targets, and numbers glued
to a word, an id or a date (`dyn-825`, `#807`, `L2`, `0x5f`, a date). A
figure passes when the sources account for it:

* an integer: a numeric cell, a row count, the rows carrying one value in
  one column (or one value in each of two low-cardinality columns), the
  non-empty cells of a column, or a sum of a numeric column (over all rows
  or over the rows sharing one value of a low-cardinality column);
* a fraction: a cell `a/b`, or `a` and `b` both passing as integers;
* a percentage: a percentage cell, a cell of a `pct`/`share`/`rate`/
  `ratio`-style column, a cell `a/b`, or `100 * a / b` for two integers that
  pass, rounded to the decimals shown.

A low-cardinality column has at most 50 distinct values
(`GROUP_LIMIT`). The model without the grouped sums and two-column counts
is the "strict" model below; the shipped checker uses the "grouped" one.

**The notes.** The 20 `docs/evidence/*.md` notes git added last whose name
lacks "recount", at `main @ 2676680`, pinned in the builder's `NOTES`. None
declares `sources:`, so the builder infers each note's sources: every
committed CSV the note names anywhere in its text.

**The unit.** Chosen before the run: the false-positive rate is flagged
figures over checked figures, and every flag on these notes counts as a
false positive. All 20 notes were reviewed and merged, so this is an upper
bound: a flag that is a real provenance gap is counted against the checker
too. Notes with no Result section are counted apart; they have no figures
to flag but would fail the gate.

**Discrimination.** For each figure that passes the grouped model, the
builder also judges the same figure plus one (`a + 1`, or one percentage
point) and records whether that drift would be flagged.

`scripts/triage/build_dyn831_figure_provenance.py` writes one row per
figure to `docs/evidence/data/dyn-831-figure-provenance.csv`, the rates to
`docs/evidence/data/dyn-831-figure-provenance-summary.csv`, and the table
below. Its `--check` rebuilds the summary and the table from the per-figure
CSV and does not re-measure (so a later change to the checker or to one of
the notes does not turn it red); the plain run re-measures.

```sh
python scripts/triage/build_dyn831_figure_provenance.py          # about 20 s
python scripts/triage/build_dyn831_figure_provenance.py --check
python scripts/agents/check_note_figures.py docs/evidence/2026-12-15-dyn-831-figure-provenance.md
```

## Result

<!-- dyn-831:result-table:begin (written by the builder from the CSV; do not edit) -->
| metric | value |
|---|---:|
| notes measured | 20 |
| notes without a Result section | 5 |
| notes with a Result section | 15 |
| figures checked | 870 |
| integers | 757 |
| fractions | 40 |
| percentages | 73 |
| figures flagged, strict model | 73 |
| flag rate, strict model | 8.4% |
| figures flagged, grouped model (shipped) | 47 |
| flag rate, grouped model (shipped) | 5.4% |
| notes with a Result section and a flag, grouped model | 10 |
| notes that would fail the gate (a flag or no Result section) | 15 |
| figures that pass, grouped model | 823 |
| of those, a +1 drift is flagged | 281 |
| +1 drift catch rate | 34.1% |
| decision (block when the shipped flag rate is under 10%) | block new notes |
<!-- dyn-831:result-table:end -->

The shipped (grouped) model flags 47 of the 870 figures, 5.4%, under the
10% bar of #947, so the check blocks new notes (see Decision). The strict
model flags 73, 8.4%.

The per-note view is much worse: 10 of the 15 notes with a Result section
carry at least one flag, and 5 notes have no Result section at all, so 15
of the 20 notes, written before the rule, would fail the gate as they
stand. Each flag costs its author one `[derived: ...]` tag or one more
source; a note without a Result section needs a heading renamed.

The check is lenient: of the 823 figures that pass, a drift of plus one is
caught for 281 (34.1%). Most notes cite large CSVs whose cells and group
counts cover many integers, so a figure that passes is often not tied to
the cell it came from.

## Reading

The flags cluster. dyn-808 carries 16 of them: its table of vertex,
triangle and boundary-edge counts for two parts, with the tiebreak on and
off, is in no CSV the note cites. A grep of `docs/evidence/data/` finds the
tiebreak-on vertex and triangle counts in
`docs/evidence/data/spec-tree-oracle-files.csv`, which the note does not
cite, and does not find the tiebreak-off rows. That is the kind of gap the
rule exists for, counted here as a false positive. The other flags are
mostly of three kinds:
figures quoted from another note or run (dyn-813 and dyn-808 quote the
`scripts/fidelity_run.py` parity count, dyn-819 the total Dev part count),
measured values that are not counts (byte positions in dyn-822, the split
thresholds of the dyn-818 tree, an id and a coordinate), and group counts
of a cut the model does not form (dyn-815's per-extension table).

The notes without a Result section are the fix notes of the N-47x lane and
dyn-823, which name their sections "Measurements" or by number.

## Decision

Block new notes. `tests/test_check_note_figures.py` runs the checker in CI
(`pytest`, so also in `scripts/check.sh`) on every `docs/evidence/*.md` note
whose file name starts with a date on or after `NEW_NOTES_FROM` in the
checker (2026-12-16), and on every older note that declares `sources:`,
this one included. Notes written before the rule are not judged.
`scripts/agents/new_note.py` now scaffolds the front matter with the note's
CSV, so a scaffolded note passes as written. No workflow changed: the gate
rides on the existing `pytest` job.

## What this does NOT show

* That a figure that passes is right. The check proves only that the
  sources can produce the number; with large sources a plus-one drift
  passes about two times in three. It narrows the hand review, it does not
  replace it.
* Figures outside the Result sections, decimals without `%`, and the truth
  of a `[derived: ...]` formula are not checked.
* The false-positive rate is an upper bound on 20 notes written without the
  rule; no flag was adjudicated, and at least the dyn-808 cluster is a real
  gap. Notes written for the rule will be tagged and should fail less.
* The inferred sources (every CSV a note names) are wider than what an
  author would declare, which lowers the flag rate here; declared sources
  may flag more.
* A pull request opened before this merges and adding a note dated
  2026-12-16 or later passes its own CI and fails `main` after merge,
  until the note declares its sources.

## Reopen criterion (ADR-0008)

Reopen the blocking decision when, over the first 20 notes the gate checks,
the share of figures their authors had to tag `[derived: ...]` reaches 10%,
or a reviewer finds a prose figure that passed the check but disagrees with
its source cell. The experiment: run the builder's `measure()` on those
notes with their declared sources and compare with this table.

## Sources

- `docs/evidence/data/dyn-831-figure-provenance.csv` (generated)
- `docs/evidence/data/dyn-831-figure-provenance-summary.csv` (generated)
- `scripts/triage/build_dyn831_figure_provenance.py`
- `scripts/agents/check_note_figures.py`
- `tests/test_check_note_figures.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #947
