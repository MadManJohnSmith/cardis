---
sources:
  - docs/evidence/data/dyn-832-crv08-claims.csv
  - docs/evidence/data/dyn-832-crv08-pairs.csv
  - docs/evidence/data/dyn-832-crv08-forms.csv
  - docs/evidence/data/dyn-832-crv08-files.csv
---
# dyn-832: CRV-08 trim curves adjudicated from the edge p-curve records (N-307, 2026-12-15)

**Status**: evidence delivered. A trimmed curve (CRV-08) is decoded in the E5
store as an edge p-curve form evaluated between the edge-use's own trim
parameters. On the Dev CATParts, an edge-use whose two sibling forms (two
surfaces, two coefficient sets, two parameter pairs) land on the same 3D
points within `1e-6` mm is a verified trim. The swapped-end control never
passes. The claim row `DYN832_crv08_presence_dev` counts the Dev parts
that carry at least one verified trim. The note proposes the CRV-08
registry row move from `documented-open` to `decoded` and does **not**
apply it: L3 moves only through an accepted fitness row (ADR-0001). Issue
#833, map #798, parent #826, built on N-254 (#824). `src/` is untouched.

## Question

CRV-08 ("Trimmed Curve") is `documented-open` in `RESOLUTION_REGISTRY`
(`src/catpart/fitness/l3.py`, claim `C08_trim_curve_ceiling` of
[`br3-curves-claims.csv`](data/br3-curves-claims.csv)). BR3 §7
([note](2026-11-17-br3-curves.md)) worked from the `33 3X` curve families
and found no decoded field that separates a trimmed instance from an
untrimmed one. N-254 ([note](2026-12-13-n254-edge-pcurve-census.md)) has
since measured the E5 edge p-curve records. The issue asks whether those
records decode the construct: a claim row "files carrying ≥ 1 decoded
p-curve" and the registry row to `decoded`, or a negative note.

Geometrically, a trimmed curve is a basis curve plus a parameter range. In
the E5 store, an edge-use (class `0xff`) lists a curve record, two vertices
and two parameter records. The curve record lists one p-curve form per
adjacent face. Each form is a curve in its own surface's (u, v) plane, and
the two parameter records give, per form, the edge's start and end value.
The p-curve is the basis curve and the two values are the trim.

## Sources and scope

- `manifests/corpus-manifest.csv`, Dev CATParts only (`split = dev`,
  `kind = part`). A held-out row is skipped before a path is built; no
  held-out file was opened (ADR-0005).
- Local Dev corpus: all 1,381 Dev CATParts are present and hash to their
  manifest sha256 (`DYN832_files_read`). Seven Dev CATProducts are missing
  locally; they are not read (a product carries no E5 face). This is a
  triage census, not a fitness row: it does not replace the owner's fitness
  run (ADR-0003) and moves no metric.
- L2 status per part: `docs/evidence/data/brep-census-files.csv`, Dev rows.
- Decoder functions read, never changed: `catpart.geometry.e5_planar`
  (`_record_index`, `_references`, `_parameter_map`, `_parameter_entries`,
  `_pcurve96_coeffs`, `_spline_a0`, `_quintic_coeffs`, `_surface_uv_point`).

## Method

`scripts/triage/dyn832_crv08_trim_pcurves.py` walks every edge-use with
five references whose curve record is `0xc0`, `0xbf` or `0xc1` and whose
start and end records are parameter records (`0x0e`). The sibling forms of
one terminal curve (the N-254 grouping rule) are evaluated at the edge's
own trim parameters:

- **0x96** line forms, `(u, v) = (u0, v0) + t·(du, dv)`, with `t` from the
  marker-1 parameter map (`_parameter_map`);
- **0xa0** quintic Hermite spline forms, with `t` from the segment-keyed
  entries (left knot plus local value, `_parameter_entries`, the decoder's
  law), falling back to the marker-1 map, inside the knot range;
- on a plane (`0xc8`), cylinder (`0xc9`), cone (`0xca`) or extrusion
  (`0xd2`), the surfaces `e5_planar` maps. Every other form kind (0x97,
  0x98, 0x9b, 0xaa) is counted, not evaluated.

Each form gets the first stage that stops it (reference token, layout,
unkeyed, surface missing, surface without a map, unbounded parameter,
degenerate range, outside the spline domain, surface basis refused) or
`evaluated`. For every two evaluated siblings, the distance is the larger
of the start–start and end–end 3D distances; a **verified trim** is a pair
within `1e-6` mm (the dyn-140 kind-1 seam tolerance, unchanged). The two
forms share no coefficient, no surface and no parameter value, so one pass
checks the p-curve law, both surface maps and both trim bounds at once.

**Control.** On every open pair (both forms' own ends more than `1e-3` mm
apart) the ends of one form are swapped and compared again (start against
end). A law that matched by accident would pass there too.

Four CSVs under `docs/evidence/data/`:

| CSV | content |
|---|---|
| `dyn-832-crv08-files.csv` | per Dev CATPart: status, L2 status, p-curve record counts, edge-uses, evaluated forms, pairs, verified edges, control |
| `dyn-832-crv08-forms.csv` | per form kind, surface class and stop stage: forms, files |
| `dyn-832-crv08-pairs.csv` | per form pair and surface pair: residual bins, rate, worst, control |
| `dyn-832-crv08-claims.csv` | the claims below with ADR-0009 labels |

## Result

### Population

| claim | observations | passes | rate | label |
|---|---:|---:|---:|---|
| `DYN832_files_read` | 1,381 | 1,381 | 1.000000 | confirmed |
| `DYN832_e5_index_dev` | 1,381 | 875 | 0.633599 | confirmed |
| `DYN832_pcurve_files_dev` | 1,381 | 875 | 0.633599 | confirmed |

Every Dev part with an E5 record index carries at least one 0x96, 0x97 or
0xa0 record; the 506 parts with no E5 index carry no p-curve statement in
either direction.

### The trim law, per pair

| form pair | surface pair | pairs | files | ≤ 1e-6 | ≤ 1e-5 | ≤ 1e-4 | ≤ 1e-3 | > 1e-3 | rate ≤ 1e-6 | worst (mm) | control passes / open pairs |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 0x96–0x96 | 0xc8–0xc8 | 44,866 | 271 | 44,737 | 88 | 12 | 25 | 4 | 0.997125 | 2.45e53 | 0/44,864 |
| 0x96–0x96 | 0xc8–0xc9 | 16,203 | 209 | 15,846 | 55 | 39 | 263 | 0 | 0.977967 | 6.98e-4 | 0/16,203 |
| 0x96–0x96 | 0xc9–0xc9 | 13,634 | 234 | 12,012 | 950 | 276 | 381 | 15 | 0.881033 | 3.46 | 0/13,634 |
| 0x96–0x96 | 0xc9–0xca | 14 | 2 | 10 | 0 | 0 | 0 | 4 | 0.714286 | 23.1 | 0/14 |
| 0x96–0x96 | 0xca–0xca | 4 | 2 | 4 | 0 | 0 | 0 | 0 | 1.000000 | 1.28e-14 | 0/4 |
| 0x96–0xa0 | 0xc8–0xc9 | 1,045 | 72 | 987 | 34 | 24 | 0 | 0 | 0.944498 | 7.93e-5 | 0/1,045 |
| 0x96–0xa0 | 0xc9–0xc9 | 220 | 28 | 0 | 3 | 0 | 30 | 187 | 0.000000 | 4.44e-3 | 0/220 |
| 0x96–0xa0 | 0xc8–0xc8 | 4 | 3 | 4 | 0 | 0 | 0 | 0 | 1.000000 | 1.22e-9 | 0/4 |
| 0x96–0xa0 | 0xc8–0xca | 4 | 1 | 4 | 0 | 0 | 0 | 0 | 1.000000 | 8.45e-7 | 0/4 |
| 0xa0–0xa0 | 0xc9–0xc9 | 3,378 | 120 | 2,398 | 427 | 433 | 120 | 0 | 0.709888 | 2.01e-4 | 0/3,378 |
| 0xa0–0xa0 | 0xc8–0xc9 | 964 | 47 | 822 | 0 | 130 | 12 | 0 | 0.852697 | 4.28e-4 | 0/964 |
| 0xa0–0xa0 | 0xc9–0xca | 89 | 9 | 12 | 12 | 0 | 0 | 65 | 0.134831 | 30.6 | 0/89 |
| 0xa0–0xa0 | 0xc8–0xca | 43 | 7 | 3 | 1 | 1 | 0 | 38 | 0.069767 | 29.0 | 0/43 |
| 0xa0–0xa0 | 0xc8–0xc8 | 16 | 2 | 16 | 0 | 0 | 0 | 0 | 1.000000 | 3.55e-15 | 0/16 |
| 0xa0–0xa0 | 0xc8–0xd2 | 2 | 1 | 2 | 0 | 0 | 0 | 0 | 1.000000 | 1.42e-14 | 0/2 |

| claim | observations | passes | rate | label |
|---|---:|---:|---:|---|
| `DYN832_trim_pair_law` (all pairs) | 80,486 | 76,857 | 0.954911 | candidate |
| `DYN832_trim_pair_96_96` | 74,721 | 72,609 | 0.971735 | candidate |
| `DYN832_trim_pair_96_a0` | 1,273 | 995 | 0.781618 | candidate |
| `DYN832_trim_pair_a0_a0` | 4,492 | 3,253 | 0.724176 | candidate |
| `DYN832_trim_pair_plane_plane` (any form kinds) | 44,886 | 44,757 | 0.997126 | confirmed |
| `DYN832_trim_control_swapped` | 80,484 | 0 | 0.000000 | negative |

- The 0x96–0x96 rows reproduce N-254's pair table: the plane–plane and
  plane–cylinder rows are identical, and cylinder–cylinder differs only by
  the Dev file set (N-254 read
  1,682 [derived: N254_files_read in n254-pcurve96-claims.csv] Dev files
  of all kinds).
- Plane–plane trims meet the 0.98 bar for both form kinds together. The
  2.45e53 worst case is the non-unit 48-byte payload N-254 names.
- Every pair that is not plane–plane is below the bar. The cylinder misses
  sit mostly between `1e-6` and `1e-3` mm (bins above), which is the size
  of a modeller edge tolerance, not of a wrong map. This is an inference:
  no edge tolerance was measured and no tolerance was moved.
- 0x96–0xa0 on two cylinders never agrees (0/220, most above `1e-3` mm),
  and the cone rows of 0xa0 miss by up to 30.6 mm. Neither is explained
  here; both are listed as open below.
- The control passes on none of the open pairs. A `1e-6` mm agreement at
  both ends does not happen by chance between two forms of one edge.

### Coverage of the forms

| form kind | evaluated | main stops (forms) |
|---|---:|---|
| 0x96 | 248,282 [derived: sum of the 0x96 `evaluated` rows of the forms CSV] | unkeyed 132,698 [derived: sum of the 0x96 `unkeyed` rows]; surface without a map 26,815 [derived: sum of the 0x96 `surface-unparsed` rows]; unbounded parameter 23,645 [derived: sum of the 0x96 `unbounded-parameter` rows]; basis refused 16,661 [derived: sum of the 0x96 `surface-basis` rows] |
| 0xa0 | 57,871 [derived: sum of the 0xa0 `evaluated` rows] | unkeyed 10,971 [derived: sum of the 0xa0 `unkeyed` rows]; layout 8,220 [derived: sum of the 0xa0 `layout` rows]; surface without a map 6,291 [derived: sum of the 0xa0 `surface-unparsed` rows]; basis refused 5,656 [derived: sum of the 0xa0 `surface-basis` rows] |

The forms CSV counts sibling forms per edge-use, so a form listed by two
edge-uses counts twice. "Unkeyed" means the edge's parameter records carry
no value for that form: the edge is driven through another sibling (often
a 0x97 arc, whose values are on the arc's own scale and are not compared
here). The surfaces without a map are the ones N-254 lists (0xe7, 0xcc,
0xcb, 0xd4, 0xf1, 0xf4, …).

### The claim rows

| claim | observations | passes | rate | label |
|---|---:|---:|---:|---|
| `DYN832_crv08_presence_dev` | 1,381 | 387 | 0.280232 | confirmed |
| `DYN832_crv08_presence_l2pass_dev` | 1,033 | 348 | 0.336883 | confirmed |
| `DYN832_crv08_evaluated_presence_dev` | 1,381 | 780 | 0.564808 | candidate |
| `DYN832_verified_edge_uses` | 295,242 | 76,684 | 0.259733 | candidate |

- `DYN832_crv08_presence_dev` is the row the issue asks for: Dev parts
  carrying at least one decoded p-curve, where decoded means a two-surface
  trim check that passed. It is `confirmed` under ADR-0009's hard-invariant
  clause: every counted part holds an edge whose two independent
  evaluations agree within `1e-6` mm, and the control is a measured
  negative. It is a **floor**, not the construct's prevalence: 875 Dev
  parts carry p-curve records, and a part counts only if one of its edges
  has two evaluable, keyed forms that agree.
- `DYN832_crv08_evaluated_presence_dev` is the wider reading (one form that
  evaluates at its trim parameters, no second form). It checks the layout
  and the surface map, not the trim, so it stays `candidate`.
- `DYN832_verified_edge_uses` is a coverage figure: about a quarter of the
  edge-uses carry a verified trim.

## Proposed registry row (not applied)

The proposed change to `RESOLUTION_REGISTRY` in `src/catpart/fitness/l3.py`
is one row:

```python
Resolution(
    construct_id="CRV-08",
    outcome=DECODED,
    evidence="docs/evidence/data/dyn-832-crv08-claims.csv",
    claim_id="DYN832_crv08_presence_dev",
    claim_label="confirmed",
    owner="N-307",
    note=(
        "edge p-curve forms (0x96 line, 0xa0 quintic) evaluated at the "
        "edge-use's trim parameters; two-surface pair check at 1e-6 mm, "
        "swapped-end control negative (dyn-832)"
    ),
),
```

A dry run of `score_l3` with this row in place of the current one accepts
the citation (the claim id is unique in its CSV, so no `claim_scope` is
needed, and the label matches `claim_label`). The headline stays at 23
resolved of 23, because `documented-open` already counts as resolved; the
`by_outcome` split would move one construct from `documented-open` to
`decoded`. It is not applied here: L3 moves only through an accepted
no-regret fitness row (ADR-0001), and the owner's fitness run decides.

Open points the owner should weigh before accepting it:

1. The presence row is a Dev floor (387 of 1,381 parts). The held-out
   parts are not measured, and the frozen vocabulary count for CRV-08
   (1,280) has no generator, so the two cannot be compared.
2. Only plane–plane pairs meet the 0.98 bar as a law. The cylinder and
   cone pairs, and every pair with a 0xa0 on a cylinder or cone, stay
   `candidate`.
3. BR3's `33 3X` reading is not contradicted: the trim lives in the E5
   edge-use parameter records, not in a field of the `33 3X` records, which
   are not touched here.

## What this does NOT show

- **Dev only, local corpus.** All 1,381 Dev CATParts were read; held-out
  parts were never opened. The counts are not a fitness row (ADR-0003).
- **3D curve not checked.** The curve record (`0xc0`/`0xc1`) is only the
  list of forms; no 3D curve law is evaluated or compared.
- **Single-form edges.** An edge with one evaluable form, or whose values
  are keyed by a 0x97 arc, cannot be verified; the arc-keyed conversion of
  `e5_planar._arc97_cylinder_parameters` is not used here.
- **0xa0 on curved surfaces.** The 0x96–0xa0 cylinder misses and the 0xa0
  cone misses are not explained. Spline forms are fits of one edge, so a
  residual near `1e-5` mm may be the writer's approximation; that is an
  inference, not a measurement.
- **No tolerance moved.** `1e-6` mm and the `1e-3` mm open-span threshold
  of the control are fixed in the script; the bins show what a looser bar
  would admit, and no bar was chosen from them.
- **No registry change, no `src/` change**, so no Python ≡ Rust parity run.

## Reopen criteria

- **Cylinder and cone pairs**: promoted to `confirmed` only by a pair rate
  ≥ 0.98 at `1e-6` mm, or by a measured per-edge tolerance that explains
  the misses (its own ADR-0007 case).
- **0x96–0xa0 on cylinders**: a parameter-origin or scale law that brings
  the 220 pairs within `1e-6` mm, measured with the control.
- **Coverage**: re-run after a new surface map lands (0xe7, 0xcc, 0xcb,
  0xd4, 0xf1, 0xf4) or after a 0x97-keyed comparison is added; either can
  only raise the presence floor.
- **Registry**: if the owner's fitness run rejects the `decoded` row, the
  construct stays `documented-open` on `C08_trim_curve_ceiling`, and this
  note stands as the measured floor beside that ceiling.

## Reproduction

```
PYTHONPATH=src python3 scripts/triage/dyn832_crv08_trim_pcurves.py --corpus-root <corpus-root> --jobs 4
python3 scripts/triage/dyn832_crv08_trim_pcurves.py --check
python3 scripts/triage/dyn832_crv08_trim_pcurves.py --selftest
python3 -m pytest -q tests/test_dyn832_crv08_trim_pcurves.py
```

`--check` needs no corpus: it re-derives every pair-bin sum and rate, the
file totals against the pair totals, and every claim row from the files
and pairs CSVs. A rebuild with `--jobs 1` and `--jobs 4` produced
byte-identical CSVs.
