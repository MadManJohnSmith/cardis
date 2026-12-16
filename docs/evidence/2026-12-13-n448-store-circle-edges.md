# N-448: decoded store circles as the fallback of the exact edge stage (2026-12-13)

Issue [#864](https://github.com/MadManJohnSmith/catpart-parser/issues/864).
`src/catpart/brep/curve_index.py` indexes the decoded `33 3X` store curves
of a part, but nothing used it. N-448 offers the indexed curves to the exact
emitter's edge stage and measures the change on every N-401 Dev part that
refused with `edge-spline-exceeded`.

**Result: 1 of the 104 cohort parts becomes exact, 0 exact parts are lost.**
The fallback closes 89 of the 1,375 failing edges it could observe; most
failing edges sit on a face whose fitted surface is not the true one, and a
store curve cannot repair that. This is mostly a negative result, kept as
evidence under ADR-0008.

No tolerance, rule or threshold changed (ADR-0006, ADR-0007). Dev only; no
held-out file was opened (ADR-0005).

## What changed

* `exact_solid._build_edge_curve` first runs the unchanged surface
  intersection ladder (now `_build_edge_curve_ladder`). Only when the ladder
  refuses with `edge-spline-exceeded` does it try the part's store circles
  (`_store_circle_edge`):
  * a circle is a candidate when every chain vertex is within 1e-3 mm of
    its sphere;
  * it is re-anchored so that both `VERTEX_POINT`s lie on it exactly (the
    existing 1e-6 mm anchor law for conics);
  * it is accepted only when every chain vertex is on it within the pair's
    analytic edge tolerance (the same bound the plane/cylinder conic uses),
    the vertices cover one arc, and 16 samples of that arc lie on both
    surfaces within the same bound.
  Without a verified circle the original refusal is raised again.
* `render_exact_solid_step(..., store_circles=())` carries the circles to
  the edge stage. The default `()` is the historical emitter.
* `exact_step_emitter.emit_exact_step` indexes the circles with
  `extract_store_curves` while the part's bytes are mapped
  (`use_store_circles=True`). `emit_exact_step_no_store_curves` is the A/B
  "before" arm.

Store lines and ellipses are not wired. No failing edge in the cohort has a
store line that matches both of its vertices (0 of 1,375).

## Measurements

Data committed with this note (all under [`data/`](data/)):

* [`n448-cohort.csv`](data/n448-cohort.csv): one row per cohort part, with
  the failing edges before and after the change and the OCCT result after.
* [`n448-edge-pairs.csv`](data/n448-edge-pairs.csv): failing edges per
  surface pair, the edges with a store circle within 1e-4 mm of every chain
  vertex, and the edges the fallback closes.
* [`n448-identity.csv`](data/n448-identity.csv): the STEP digest of every
  N-401 `exact_ok` part with and without the fallback.
* [`build_n448_csvs.py`](../../scripts/triage/build_n448_csvs.py) builds
  them from the run outputs;
  [`check_n448_csvs.py`](../../scripts/triage/check_n448_csvs.py)
  re-derives every figure below (registered in `checks.toml`).

Commands, run on a 4-core cloud machine at the branch head, with the Dev
corpus at `/home/user/corpus`:

1. **All failing edges.** The emitter stops at a part's first failing edge.
   [`diag_n448_store_circles.py`](../../scripts/triage/diag_n448_store_circles.py)
   `--arm before|after` replaces each failing edge with a placeholder chord
   so the loop reaches every edge, and records each failure. It never
   validates or writes the placeholder STEP. One part
   (`8269ca4e5257`, `TouchRows_Strips`) hit the 600 s probe cap in both
   arms, so its partial lists are left out of the edge totals.
2. **OCCT, Rules 1 to 3.** `exact_step_corpus_run.py --split dev` with a
   104-row manifest of the cohort, emitter
   `exact_step_emitter:emit_exact_step`, default batch size and 300 s part
   cap. The runner process had no 8 GiB address-space cap (the N-401
   wrapper sets one). The "before" side is the N-401 row of each part,
   measured at the same emitter source apart from this change.
3. **No losses.** [`n448_step_identity.py`](../../scripts/triage/n448_step_identity.py)
   emits each of the 609 N-401 `exact_ok` parts with and without the
   fallback and compares the SHA-256 of the STEP text.

| | Value |
|---|---|
| Cohort parts (N-401 `edge-spline-exceeded`) | 104 |
| Parts with a complete probe | 103 |
| Failing edges before | 1,375 |
| Failing edges with a store circle within 1e-4 mm | 619 |
| Failing edges with a matching store line | 0 |
| Failing edges after | 1,286 |
| Edges closed by the fallback | 89 |
| Parts with no failing edge after | 5 |
| OCCT after: `exact_ok` | 1 |
| OCCT after: `validation_failed` | 3 |
| OCCT after: still refused | 100 |
| N-401 `exact_ok` parts with identical STEP | 609 of 609 |

The five parts that clear the edge stage:

* `e64d07139808` (`Base superior RPI2`): 17 cylinder seam edges closed,
  now `exact_ok` (Rules 1 to 3 pass).
* `5ec5c865235e`: Rule 2 fails with `BRepCheck_InvalidWire`.
* `842b5557792c` and `f9dd9ba1cabe`: Rule 1 fails because a fitted B-spline
  face is not admitted.
* `eb536f05f702`: now refuses later, with `corner-refit-shift-exceeded`.

## Why so few edges close

425 of the 426 failing cone/cylinder edges have a store circle through all
their vertices, yet none closes. In the parts inspected, the fitted cone and
cylinder are not coaxial (for example a cone fitted with its axis along X on
a hole whose cylinder runs along Z), so the true circle is not on the fitted
cone. The same holds for many plane/cylinder edges, where the fitted
cylinder has the wrong axis or radius. The arc sample check rejects these
circles, as it must: an edge that leaves its face would fail Rule 2.

The edges that do close are mostly seams between two fits of one cylinder
(46 cylinder/cylinder edges), where the two surfaces nearly coincide and
the intersection ladder cannot converge.

So the remaining store-circle signal points at the face fits, not the edges.
`curve_index.infer_coaxial_pairs` already builds cylinder and cone seeds
from pairs of store circles; using them to correct the fitted axes is the
natural next lever, and is out of scope here.

## What this does not show

* The Dev headline stays at 609 of 1,381 until the next full run. Only
  cohort parts can change, the 609 exact parts are byte-identical, and the
  cohort gains one part, so the next full run should read 610 (44.17%)
  unless a part that timed out or lost its worker in N-401 behaves
  differently.
* The "86 residual" named in the issue is a dyn-125 population; this note
  measures the N-401 cohort (104 parts) instead.
* Nothing here measures held-out parts.
