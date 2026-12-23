---
sources:
  - docs/evidence/data/dyn-920-wire-direction.csv
  - docs/evidence/data/dyn-920-parts.csv
---
# dyn-920: corners past a line of contact, and circles that run the wrong way (2026-12-22)

Issue #1236, child of #865 (parts that write a STEP and fail the last check).

**Result: two more Dev parts are exact, `161c93cab0ca` and `b4011ed92ecc`, and
this change loses none of the 718 exact parts that could run.** Not an official
figure.

Dev only. No held-out file was opened (ADR-0005). No tolerance moves (ADR-0006,
ADR-0007). `src/catpart/brep/` has no Rust twin.

## Result

<!-- dyn-920:result-table:begin (written by the builder from the CSVs; do not edit) -->
| key | value |
|---|---|
| parts, STEP written, last check failed | 7 |
| exact_ok before, STEP written, last check failed | 0 |
| exact_ok after, STEP written, last check failed | 2 |
| parts, edge-spline-exceeded | 94 |
| exact_ok before, edge-spline-exceeded | 0 |
| exact_ok after, edge-spline-exceeded | 0 |
| parts, exact in dyn-890 | 718 |
| exact_ok before, exact in dyn-890 | 718 |
| exact_ok after, exact in dyn-890 | 716 |
<!-- dyn-920:result-table:end -->

"Before" is the official run (dyn-890, `main` at `4b950a4f`). "After" is `main`
at `c97b5d39` with this change, with the same runner and its Rules 1 to 3.

Two of the exact parts of dyn-890 are refused after it, `343b75614cc4` and
`f23efa7773a9`. That is not from this change: `main` refuses both since #1187
(trimmed meshes first).

## The two faults

Both are in `src/catpart/brep/exact_solid.py`.

**1. A corner past the line where a plane touches a cylinder.** The mesh stores
its vertices in float32. In `161c93cab0ca` (an electric motor) the side of the
base touches a cylinder of radius 254 mm along a line, and the corner is
1.4e-5 mm [derived: 393.700012207 - 393.699998565] past it. A plane and a
cylinder have the same normal on that line, so the three surfaces of the corner
do not fix its place across it, and the corner stayed where the mesh had it.
The arc then folds back over the straight edge, and OCCT cuts it in two and
reports a wire that crosses itself.

`_solve_tangent_corner` adds the plane through the axis of the cylinder, along
the common normal. The three real surfaces and this one fix the corner. It is
used only where the usual solve leaves the corner free in some direction, and
only when the result meets the budgets of ADR-0007 on the real surfaces.
Otherwise the solve is the one of before.

**2. A closed circle always ran the same way.** `_curve_to_edge_geometry` wrote
every closed circle and ellipse in the direction of its axis. When the circle is
a whole wire, OCCT turns the wire itself. In `0a769a61cfbc` (a connecting rod)
the rod touches both ends of a ring, so two circles share a wire with two arcs.
OCCT cannot turn the circles alone, so it turned the arcs, and the volume of
the solid was negative. `_with_closed_conic_sense` takes the direction from the
mesh vertices of the edge, when they go once around.

With both, the volume of that part is right, and it still fails: near the point
of contact the spline of the arc goes a little past the circle, so its wire
crosses itself. That needs a spline with the exact tangent at its ends.

## The other parts of the first list

| Part | Why it still fails |
|---|---|
| `0a769a61cfbc` | the spline of an arc passes the circle that it touches |
| `358626639832` | thin rounded edges written inside out, #1222 |
| `6523a7144def` | a hole touches the outer edge of its face in one point |
| `94c6d66e729f` | a stored B-spline patch is not where its mesh face is |
| `346091a9dfba` | 240 planes, and the volume misses the limit by less than one percent |

The seven parts are a choice, not all of that kind. 26 parts of the official run
end in `validation_failed`, and two of them are stopped workers. The seven are
the ones that this work took. The rest did not run here.

Two more parts of the official run fail there because they have loose sheets
beside the solid (`ceee84085a19`, `62aa3a4f2d11`). The volume check counts the
sheets. That is a decision about the metric, and this note does not touch it.

## Method

1. `exact_step_corpus_run.py --split dev`, emitter
   `exact_step_emitter:emit_exact_step`, 300 s per part, on the seven parts
   above, on the parts that end in `edge-spline-exceeded` in #860, and on the
   exact parts of dyn-890.
2. `scripts/triage/build_dyn920_wire_direction.py --from-run` writes the CSVs
   and the table. `--check` compares them.

It ran on a cloud machine with 4 cores. The public file of 21 of the 739 exact
parts changed, so they are not in the last sample.

## What this does not show

- The parts of Dev outside the three samples.
- Times. Other runs shared the machine.

## Sources

- `docs/evidence/data/dyn-920-parts.csv` (one row per part and sample)
- `docs/evidence/data/dyn-920-wire-direction.csv` (the table above)
- `docs/evidence/data/dyn890-dev-parts.csv` (the official run)
