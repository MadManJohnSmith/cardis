# dyn-817: the composite UV elements evaluated on the decoded surfaces (N-707) (2026-12-14)

Issue #922 (N-707), parent #50.

## Question

#50 closed 12 Dev composite parts at the Phase-4 close. Most of them are
the "UV family", whose element semantics were left open because "the
coordinates [are] not in the payload; a surface evaluation would be
required" (`docs/evidence/2026-11-12-mixedwrite-reps.md`, "The UV family").
`src/catpart/geometry/surface.py::evaluate` now evaluates decoded B-spline
surfaces. So, for each of the 12 parts: if the UV elements are evaluated on
the decoded surfaces of the same part, do the points reproduce the stored
coordinates, and do they form a manifold mesh?

## Population

The 12 parts are the Dev rows with `family == composite-failclosed` in
`docs/evidence/data/stage13-membership.csv`. These are #50's "12 composite"
and the `composite-uv` class of dyn-810. #50's other 4 rows of that family
are held-out (`219c099e`, `38d65967`, `a722b491`, `abacf110`). They are
filtered out before any file is read, and none was opened (ADR-0005).
Each Dev file was sha256-verified against the manifest before it was parsed.
The local Dev corpus holds all 12.

By what the bytes carry, the 12 split three ways (column `p50_subfamily`):

* **uv-attribute, 8 parts.** The single list node carries the dyn-30
  attribute header `01 00 01 0k` and `element_count * k` f32 values per
  element (`docs/evidence/2026-12-07-mesh-gap-fix.md`). k = 2 on 7 parts
  and k = 1 on `12dc542e`. These are the 7 Dev UV-family stores of the
  stage-8 note plus `c6eaac5e`.
* **stage12-recovered, 3 parts** (`416d14fd`, `434d4bb4`, `4902c650`). These
  are composites the stage-12 locator recovered. None carries an attribute
  header, so they have no UV elements.
* **bad44bdf-residue, 1 part.** It is a W17 container with no attribute
  header and no UV elements.

## Method and reproduce

`scripts/triage/probe_dyn817_uv_surface_eval.py` is probe code only and
changes nothing under `src/`. Per part:

1. It decodes the UV list node with the shipped attribute-table walk
   (`composite._attribute_table_decode`): written elements (stored xyz),
   skip slots (curve entries, no xyz) and the per-element attribute
   values. It decodes the part's exact surfaces with
   `surface.decode_exact_surfaces` (`a5 03 34` and E5 `0x00e7`).
2. For every written element p with pair (u, v), the candidate surfaces are
   the ones whose control-point bbox holds p within the tolerance. Each
   candidate S is evaluated with `surface.evaluate` under four readings:
   raw (u, v), swapped (v, u), and both mapped from [0, 1] onto the
   surface's knot domain. The element matches S when
   `|S(u, v) - p| <= 1e-3 * diag(S)` (the tessellator's chord tolerance,
   `surface.TOLERANCE_FRACTION`).
3. A loop of the store's facet records (short and extended, the shipped
   parsers) binds to S when every written element of the loop matches S.
   Its skip slots are then placed at S(u, v). Every loop whose references
   are all placed is triangulated with the shipped strip/fan law
   (`composite._loop_triangles`) and tested with `mesh.mesh_stats`. The
   loops of written elements only are the reference mesh.
4. Positive control: `surfaces_corner_ok` counts surfaces on which
   `evaluate`, wired this way, reproduces the first control point at the
   domain corner.
5. Diagnostic, not a surface evaluation: per facet record with at least 4
   distinct written references, not collinear, is each attribute component
   an exact affine function of the written xyz (max residual <= 1e-6)?
   Records whose attributes are constant are counted apart.

```sh
PYTHONPATH=src python scripts/triage/probe_dyn817_uv_surface_eval.py --corpus-root DIR
PYTHONPATH=src python scripts/triage/probe_dyn817_uv_surface_eval.py --corpus-root DIR --check
```

The run takes about 10 s. `--check` recomputes the CSV from the corpus,
compares it with the committed file and prints the figures below.

## Result

Per part: `docs/evidence/data/dyn-817-uv-surface-eval.csv` (12 rows).

| part (sha8) | subfamily | L2 today | k | elements / skip | surfaces (a5 + E5) | written matched | loops bound | verdict |
|---|---|---|---|---|---|---|---|---|
| 12dc542e | uv-attribute | pass | 1 | 1,870 / 530 | 0 | — | 0 | no-decoded-surface |
| 17dca565 | uv-attribute | pass | 2 | 1,646 / 235 | 0 | — | 0 | no-decoded-surface |
| 1b0eef98 | uv-attribute | pass | 2 | 1,312 / 110 | 0 | — | 0 | no-decoded-surface |
| 416d14fd | stage12-recovered | pass | — | — | 4 (E5) | — | — | no-uv-elements |
| 434d4bb4 | stage12-recovered | pass | — | — | 4 (E5) | — | — | no-uv-elements |
| 4902c650 | stage12-recovered | pass | — | — | 0 | — | — | no-uv-elements |
| 58ed8b28 | uv-attribute | pass | 2 | 8,792 / 1,598 | 394 | 0 / 3,386 | 0 | uv-not-surface-parameters |
| 6c6a2e9f | uv-attribute | pass | 2 | 10,626 / 2,007 | 636 | 0 / 2,931 | 0 | uv-not-surface-parameters |
| 8e8500b1 | uv-attribute | pass | 2 | 4,201 / 983 | 349 | 0 / 415 | 0 | uv-not-surface-parameters |
| bad44bdf | bad44bdf-residue | fail | — | — | 0 | — | — | no-uv-elements |
| c6eaac5e | uv-attribute | pass | 2 | 792 / 150 | 0 | — | 0 | no-decoded-surface |
| e42e3805 | uv-attribute | pass | 2 | 3,128 / 360 | 0 | — | 0 | no-decoded-surface |

("written matched" = written elements matched under the best of the four
readings / written elements with at least one bbox candidate.)

**Negative: the UV elements are not parameters on the decoded surfaces.**

* 3 of the 8 UV parts carry decoded surfaces: 1,379 `a5 03 34` surfaces,
  and the corner control holds on all 1,379. They have 19,031 written
  elements, and 6,732 of them lie inside some surface's bbox. Under all
  four readings, 0 match. The median best relative distance is 1.02 to
  1.95 surface diagonals (`median_rel_dist_best`), so an evaluated point
  lands about a whole surface away from the stored one.
* 0 of the 9,177 loops on those parts bind (3,177 of them carry skip
  slots), and no skip slot is placed. The "evaluated" mesh is the
  written-only mesh: it is manifold and not closed on all 8 UV parts, with
  no gain from evaluation.
* The other 5 UV parts carry no decoded surface (0 `a5 03 34` and 0 E5
  surfaces decode), so they cannot be evaluated. The 2 parts that do carry
  E5 surfaces (`416d14fd`, `434d4bb4`) have no UV elements.
* bad44bdf has neither UV elements nor surfaces. It is the only one of the
  12 that fails L2 today. Its open owner is #813/#814 (dyn-810), not this
  family.

The surface route therefore yields no decoder law, and no decoder issue
or fixture is proposed for it.

**What the attribute is instead (diagnostic, candidate).** Over the 8 UV
parts, 808 records are testable. In 655 of them each attribute component
is an exact affine function of the written xyz (residual <= 1e-6), and in
151 the attributes are constant over the record. Only 2 records (on
`17dca565`) fit neither. The median linear gain is 0.01 per model unit on
6 parts (0.23 on `c6eaac5e`; `affine_scale_median`). In other words, the pair
behaves like a per-face planar projection, offset to about 0.5 (texture-
style coordinates), not like a B-spline parameter. On `12dc542e` (k = 1)
and on most of `17dca565`'s records the attribute is constant per record.
Of the 5,973 skip slots on the 8 parts, 4,496 sit in records whose
attribute is affine (`skip_slots_in_affine_records`).

## What this does NOT show

* It does not show that the UV pairs place the skip slots. Inverting a
  per-record affine projection back onto the record's plane is a different
  law, and it is not tested here. That is the next experiment below, not a
  claim.
* It measures membership and evaluation, not L2. 11 of the 12 already pass
  L2 in today's frame (dyn-129). Through the dyn-30 attribute-table walk,
  their skip slots are exported under the dup-pin weld. L2 moves only
  through an accepted fitness row (ADR-0001). The written-only and
  evaluated meshes here are the probe's own reconstruction, not the
  exporter's emission.
* "Same store" is read as the same part file. None of the 1,379 decoded
  surfaces sits inside the composite store span the exporter visits
  (`surfaces_in_store_span` = 0 on all three parts). They are in the
  part's surface block.
* The held-out UV stores are not covered.

## Reopen criterion (ADR-0008)

The surface-evaluation reading of the UV family reopens only when
committed evidence binds UV elements to decoded surfaces. That means a
part where written elements match `surface.evaluate` at their stored
pair under a stated reading, which is 0 of 6,732 candidates here, or a
newly decoded surface family on the 5 surface-less UV parts.

Next experiment, a candidate that needs its own issue, an owner decision
and no `src/` change until measured: on the 655 affine records, invert
each record's projection on the plane of its written points. Then test
whether the 4,496 skip slots land on the dup-pin positions the exporter
uses today, or elsewhere, and whether the loops then close. That probe
would measure the fidelity of today's dup-pin weld. It would not move L2.

## Sources

- `docs/evidence/data/dyn-817-uv-surface-eval.csv` (generated)
- `scripts/triage/probe_dyn817_uv_surface_eval.py`
- `docs/evidence/data/stage13-membership.csv`
- `docs/evidence/data/dyn-129-census.csv`
- `docs/evidence/2026-12-14-dyn-810-p50-negative-map.md`
- `docs/evidence/2026-11-12-mixedwrite-reps.md`
- `docs/evidence/2026-12-07-mesh-gap-fix.md`
- `docs/evidence/2026-11-13-phase4-close.md`
- `src/catpart/geometry/surface.py` (`evaluate`, `decode_exact_surfaces`)
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`,
  `docs/adr/0008-honest-negative-evidence-policy.md`
- Issues #50, #922
