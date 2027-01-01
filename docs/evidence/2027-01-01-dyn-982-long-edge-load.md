---
sources:
  - docs/evidence/data/dyn-982-long-edge-load.csv
---
# dyn-982: load time of the STEP of the thread parts (2027-01-01)

Issue #798.

## Question

The eight Dev parts of the CSV rows `timeout-8` run out of the 60 s of the validator since dyn-950. Can the emitter write a STEP that OCCT loads fast enough, with the same fit tolerance?

## Cause

OCCT finds no pcurve for the edges of the thread faces and projects each edge onto a long B-spline surface (`ShapeFix_Edge::FixAddPCurve`). The number of points grows with the segments of the edge, and the cubic fit of these edges has many.

Pcurves do not solve it. In a prototype, OCCT kept the pcurves of one face and computed again those of the other, where the 3D curve is about 0.005 mm from the surface. claude-duet measured no gain on a file that OCCT itself wrote with pcurves (#1175).

## Change

A fitted edge of a B-spline surface with more than `LONG_CUBIC_SEGMENTS` cubic segments is written with degree `LONG_EDGE_DEGREE`, with the same `CURVE_TOL_MM`. Every other edge is written as before.

## Method and reproduce

- Which parts can change: every Dev part of the manifest was read for an edge that meets the condition above. A part with no such edge writes the same STEP.
- A/B: the parts with such an edge whose STEP changed or was empty, and the one whose emission did not end, through `scripts/triage/exact_step_corpus_run.py` at `e814a16d` and at this change, with default timeouts. The parts that wrote a STEP with no long edge were left out.
- `timeout-8`: the same runner at this change. `base_status` is the state reported for them in #1175.
- `load_before_s` is the load time reported in #1175, measured on another commit with other processes running. `load_after_s` is `STEPControl_Reader` wall time here, also with other processes running. The two columns are not one controlled comparison.

## Result

- None of the eight `timeout-8` parts gets a verdict inside the limit: all are still `worker_timeout`.
- On the other rows `base_status` and `head_status` agree part by part, with equal `head_max_vertex_dist_mm` where there is one. No `exact_ok` part is lost and none is gained.
- `e5ba9c67be57` passed once as `exact_ok` on this machine with low load and timed out in the run of the CSV. It is not counted.

## Limits

The load of the machine changed the times by a factor of two or more. The distance part of the validator was not changed here.
