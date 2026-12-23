---
sources:
  - docs/evidence/data/dyn886-unfitted-causes.csv
  - docs/evidence/data/dyn886-unfitted-parts.csv
  - docs/evidence/data/dyn886-unfitted-faces.csv
---

# dyn-886: why faces of 222 Dev parts get no exact surface (#1192)

| Field | Value |
|---|---|
| Date | 2026-12-22 |
| Issue | #1192 (child of #846, faces without a surface) |
| Scope | The 222 Dev parts of the issue, which miss more than three faces |
| Tree | `e27f415f`, before #1187 (trimmed mesh first), #1188 (streams in several pieces) and #1189 |
| Script | `scripts/triage/n886_unfitted_census.py` |

## Method

The census runs the exact emitter and keeps the faces of the closed solid that have no surface when it stops. It then measures each face and gives it one cause, the first that applies in the order of `classify_face`. No file of `src/` changes.

- **wrong-split**: the face is a piece of a stored face, and the whole stored face fits a family or a stored surface to 1e-3 mm.
- **stored-analytic-unused**, **stored-extrusion-or-revolution**, **stored-bspline-refused**: a surface of the file passes through all the vertices of the face to 1e-3 mm, and the emitter did not use it.
- **fitter-refused-gate**: a family fits to 1e-3 mm, and one guard of the fitter refuses it.
- **mixed-faces-in-one-group**: the group has several edge components, or its parts fit different surfaces.
- **too-few-vertices**: fewer than 12 distinct vertices.
- **near-miss-1e-2**: the best surface is between 1e-3 and 1e-2 mm.
- **no-record-no-family**: no surface that the reader decodes is within 1e-2 mm.
- **unknown**: the measurement stopped at its time limit.

## Result

"Blocked alone" counts the parts in which every face without a surface has that cause.

<!-- dyn-886:result-table:begin (written by the builder from the CSV; do not edit) -->
| cause | faces | parts_with_cause | parts_blocked_alone |
|---|---:|---:|---:|
| no-record-no-family | 777 | 105 | 28 |
| too-few-vertices | 1388 | 61 | 21 |
| wrong-split | 351 | 48 | 20 |
| near-miss-1e-2 | 332 | 74 | 11 |
| stored-analytic-unused | 47 | 12 | 7 |
| mixed-faces-in-one-group | 182 | 41 | 6 |
| unknown | 525 | 22 | 5 |
| stored-extrusion-or-revolution | 12 | 7 | 3 |
| fitter-refused-gate | 7 | 4 | 1 |
| stored-bspline-refused | 0 | 0 | 0 |
<!-- dyn-886:result-table:end -->

## What it says

- **A cause is not yet a gain.** A part that gets all its surfaces can still stop at an edge, a shell or Rule 3. The table orders the work; it does not predict the exact rate.
- **`wrong-split` is the first target.** The surface exists and the split hides it. Most of these stored faces fit a torus. A torus has enough freedom to pass through a small face that is not one (#1199), so a fix must also compare with the stored record or with more vertices.
- **`stored-analytic-unused` is the safest target.** The surface comes from the file and needs no fit. It blocks few parts.
- **`too-few-vertices` has the most faces, and a fit cannot solve it.** With so few points several families pass. Only a surface or a neighbour from the file can decide.
- **`no-record-no-family` blocks the most parts.** It means that the reader finds no surface, not that the file has none. The stored definition of these faces is the open question.
- **`stored-bspline-refused` is empty**: the emitter leaves no decoded B-spline unused on these parts.

## Limits

- 10 parts reached the time limit of the emitter and have no face rows.
- In 34 parts the measurement of the faces stopped early (`diag_truncated`). Their faces can have a cause that a longer run would change, and `unknown` comes from them.
- One face has one cause. A face with few vertices that is also a piece of a split face counts only as `wrong-split`.
- A stored surface can agree with the vertices and not be the surface of that face. The census does not prove identity.

## Reproduce

```sh
python scripts/triage/n886_unfitted_census.py --scan --help
python scripts/triage/n886_unfitted_census.py --build --parts-jsonl PARTS.jsonl
python scripts/triage/n886_unfitted_census.py --check
```

Dev split only (ADR-0005). Gemini Flash wrote the first version of the script; Claude Opus 5.6 corrected it, ran it and wrote this note.
