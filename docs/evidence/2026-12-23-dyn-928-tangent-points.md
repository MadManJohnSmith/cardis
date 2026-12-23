---
sources:
  - docs/evidence/data/dyn-928-parts.csv
  - docs/evidence/data/dyn-928-times.csv
---
# dyn-928: the points of an edge between two tangent faces (2026-12-23)

Issue #1256, child of #871 (timeouts at 300 s).

**Result: two Dev parts that passed the time limit are exact in less than
80 s, and no exact part is lost.** Not an official figure.

Dev only. No held-out file was opened (ADR-0005). No tolerance moves (ADR-0006,
ADR-0007). `src/catpart/brep/` has no Rust twin.

## The cause

`_project_to_intersection` puts one point of an edge on both of its surfaces. It
ends when both distances are under 1e-13 mm, or after 80 steps.

Where a fillet touches a cylinder, the two surfaces are tangent. Near the line of
contact they have almost the same normal, so no step can take a point nearer to
one without leaving the other. Their distances stop where the two surfaces stop
to agree, about 1e-6 mm. From there each step is cut in half nine times, five
damped steps follow, and the slow search runs after them. One point of the plug
`2ae2751fc4ed` took up to 928 distances to a B-spline.

The steps did not only cost time. They moved the point along the contact, away
from where the mesh has it.

## The change

The search ends when three steps in a row did not halve the residual, and the
residual is already ten times under the tolerance of the edge. A point that
converges halves its residual in each step, so it is not touched. A pair that
does not meet stays over the tolerance, and it is refused as before.

## Result

<!-- dyn-928:result-table:begin (written by the builder from the CSV; do not edit) -->
| | parts |
|---|---:|
| exact parts of dyn-890 that ran | 718 |
| the same STEP file, byte by byte | 677 |
| another STEP file | 41 |
| of those, `exact_ok` with the official runner | 41 |
| exact parts lost | 0 |
<!-- dyn-928:result-table:end -->

The parts whose file is the same did not need the official runner: the same text
gives the same answer.

**Time.** The two parts are the plug and its socket of #1250. Without the change
they pass the 300 s of the runner:

| Part | Writer, with the change |
|---|---:|
| `2ae2751fc4ed` | 74.3 s |
| `c2245d3ad7e7` | 72.4 s |

They need #1227 (the fillets of the file) and #1250 (a body that the writer
drops) too, so they are not gains of `main` with this change alone.

## Method

1. `emit_exact_step` on the 739 exact parts of dyn-890, on `main` at `6296475e`
   and with the change, and the hash of the STEP text of each one. The public
   file of 21 parts changed, so this machine does not have them.
2. `exact_step_corpus_run.py --split dev`, 300 s per part, with OCP 8.0.1.1, on
   each part whose text changed, and on the two parts above with the branch of
   #1250.
3. `scripts/triage/build_dyn928_tangent_points.py --from-run` writes the CSV and
   the table. `--check` compares them.

## What this does not show

- The refused parts of Dev. The change can move one of them, and this run did not
  look.
- The parts that pass the limit for another cause. In most of them the time goes
  to the fits of the faces (#872), not to the edges.
- Times without other work on the machine.

## Sources

- `docs/evidence/data/dyn-928-parts.csv` (one row per exact part)
- `docs/evidence/data/dyn-928-times.csv` (the two parts of the time table)
- `docs/evidence/data/dyn890-dev-parts.csv` (the official run)
