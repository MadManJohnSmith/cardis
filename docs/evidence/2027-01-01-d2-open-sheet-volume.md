---
sources:
  - docs/evidence/data/d2-open-sheets-old-vs-new.csv
---

# Rule 3 volume counts closed shells only (2027-01-01)

Owner decision D2 (2026-12-26, issue #1175): count the volume of closed shells
only, keep the vertex-distance check on every vertex, report the omitted open
sheets, and compare old and new on Dev.

## What changed

`exact_step_validate.py` and `exact_step_corpus_run.py` leave out of the mesh
volume every edge-connected component that has an edge used by one triangle.
Points with equal coordinates count as one. A mesh with no closed shell keeps its
whole volume. The runner writes the count in `open_sheets_omitted`. Tolerances,
Rules 1-3 and the emitter are unchanged.

## Method

The official runner (`exact_step_corpus_run.py`, OCCT 8.0.1.1, 300 s per part,
4 processes, emitter `exact_step_emitter:emit_exact_step`) on `main` `a401b40`
plus this change. A mesh without a loose sheet gets the same triangles as before,
so only the parts with one were run again on `main` `a401b40`.

Not run: Dev files that could not be fetched here, and parts whose emitter had
already refused on an earlier `main` in the same session (a refusal never reaches
Rule 3).

## Result

38 parts have a loose sheet.

| old | new | parts |
|---|---|---|
| `validation_failed` | `exact_ok` | 12 |
| `validation_failed` | `validation_failed` | 21 |
| `exact_ok` | `exact_ok` | 5 |

No part goes from `exact_ok` to anything else. This is an internal measurement,
not the official figure.
