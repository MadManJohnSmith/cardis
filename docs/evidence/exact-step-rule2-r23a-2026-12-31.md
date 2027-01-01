# Exact STEP, Rule 2 on Dev: what the 39 failures are (r23-a, 2026-12-31)

Source: the 39 Dev rows with `rule2_ok: false` of the all-Dev run at
`912a8c7c`. Per part: [`exact-step-rule2-r23a-2026-12-31.csv`](exact-step-rule2-r23a-2026-12-31.csv).

## Classes

- **30 are validator timeouts, not kernel verdicts.** The row says
  `worker_timeout` after 60 s and carries `rule2_ok: false`. The kernel facts of
  `exact_step_validate._occt_facts` with no vertices (so no Rule 3 distance
  loop) give, for all 30: valid, no free edge, at least one solid. Their Rule 3
  verdict is **not** known, and none of them is counted as exact.
- **9 are rejected by OCCT.**

For one of the 30 (`ea0022868986`) a run with `--validator-timeout-s 900`
finished: Rule 3 fails (0.0077 mm). No timeout default is changed.

## Fix

A framed or stored solid placed a vertex at the mean of its edge ends, which
carry the rounding of the stored parameters. Two arcs of a planar face that
cross at a slant then cross away from the vertex, and OCCT reads
`BRepCheck_SelfIntersectingWire`. `stored_solid._corner` puts such a vertex on
the crossing.

Corpus runner on the 9 parts at `54617886`: `af75eacb9908` and `e9e06a925d99`
become `exact_ok`; the other 7 keep their refusal.
`dyn126-regression-200` (`ab_run.py --level exact`, base `80f2f9cc`): 200 same,
0 lost, 0 gained.

## Not fixed

The 7 CSV rows with `after = validation_failed`:

- the two gripper parts and the crank: a written B-spline curve does not end at
    its vertex (seen on the crank), and Rule 3 of the
  grippers and the crank fails too;
- the connector `d594d37ad093`: 1 µm steps between edges;
- the nut (`d39149ebbfcc`): a wire of a periodic cylinder face reads as not closed;
- the other two were not diagnosed.
