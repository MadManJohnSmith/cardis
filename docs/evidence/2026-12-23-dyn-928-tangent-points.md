---
sources:
  - docs/evidence/data/dyn-928-parts.csv
  - docs/evidence/data/dyn-928-times.csv
---
# dyn-928: the points of an edge between two tangent faces (2026-12-23)

Issue #1256, child of #871 (timeouts at 300 s).

**Result: four Dev parts are exact only with this change, and no exact part is
lost.** Two of the four passed the time limit of 300 s before. Not an official
figure.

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

The search ends when three steps in a row each take off less than a tenth of the
residual, and the residual is already ten times under the tolerance of an edge
sample (5e-5 mm). A pair that does not meet stays over the tolerance, and it is
refused as before.

Two limits of this rule come from parts that a first version lost:

- `e2378a63b87b`: the first version asked each step for a half and not for a
  tenth. A search that still came nearer ended too soon, and one vertex went to
  0.0010010 mm. The limit of Rule 3 is 0.001 mm.
- `baf02c0b48fa`: the first version took the tolerance of the caller. For the
  corner of three faces that is up to 0.001 mm, so a point stopped 0.18 mm from
  the crossing that the full search finds, and a wire crossed itself.

Both have a test. The numbers of those first versions, and the 928 distances above, were read
while the cause was looked for. They are not in the CSVs.

## Result

<!-- dyn-928:result-table:begin (written by the builder from the CSV; do not edit) -->
| | parts |
|---|---:|
| parts that write a STEP file | 909 |
| the new end of the search changes nothing | 742 |
| the others, through the official runner | 167 |
| exact without the change | 158 [derived: exact_ok in dyn-930 or on main] |
| exact with the change | 162 |
| exact without the change and lost | 0 |
| exact only with the change | 4 |
<!-- dyn-928:result-table:end -->

The parts where the new end changes nothing did not need the official runner. The
search never takes it there, or the STEP text is the same byte by byte.

The parts that are exact only with the change:

| Part | `main` | With the change |
|---|---|---|
| `2ae2751fc4ed` (plug) | over 300 s | `exact_ok` |
| `c2245d3ad7e7` (socket) | over 300 s | `exact_ok` |
| `7e4cccc888d7` | `validation_failed` | `exact_ok` |
| `e3e2c140c9f0` | `validation_failed` | `exact_ok` |

**Time.** Without the change the writer passes the 300 s of the runner on the
plug and its socket:

| Part | Writer, with the change |
|---|---:|
| `2ae2751fc4ed` | 57.1 s |
| `c2245d3ad7e7` | 54.6 s |

## Method

1. `emit_exact_step` on 909 Dev parts: the 881 of the 915 that write a STEP file
   in dyn-930 and are on this machine, and 28 that dyn-930 refused or timed out
   on and that `main` writes now. The public file of the other 34 changed. For
   384 parts, the hash of the STEP text on `main` at `99b6f9d6` and with the
   change. For the others, a count of how many times the search takes its new end.
2. Both runs of step 1 used the tolerance of the caller. The final rule ends the
   search in fewer cases, so the parts that step 1 found the same stay the same.
3. `exact_step_corpus_run.py --split dev`, 300 s per part, with OCP 8.0.1.1 and
   the final rule, on each part that changed or that takes the new end.
4. The same runner on `main` at `99b6f9d6`, on the parts of step 3 that are exact
   and were not in dyn-930. `main` has nine more PRs than dyn-930, so most of them
   are gains of those PRs.
5. `scripts/triage/build_dyn928_tangent_points.py --from-run` writes the CSV and
   the table. `--check` compares them.

## What this does not show

- The parts that write no STEP file. The change can move one of them, and this
  run did not look. The 34 parts that this machine does not have are open too.
- The parts that pass the limit for another cause. In most of them the time goes
  to the fits of the faces (#872), not to the edges.
- Times without other work on the machine.

## Sources

- `docs/evidence/data/dyn-928-parts.csv` (one row per part)
- `docs/evidence/data/dyn-928-times.csv` (the two parts of the time table)
- `docs/evidence/data/dyn930-dev-parts.csv` (the official run)
