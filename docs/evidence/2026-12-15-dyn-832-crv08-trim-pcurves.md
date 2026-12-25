---
sources:
  - docs/evidence/data/dyn-832-crv08-claims.csv
  - docs/evidence/data/dyn-832-crv08-pairs.csv
  - docs/evidence/data/dyn-832-crv08-independence.csv
  - docs/evidence/data/dyn-832-crv08-null.csv
  - docs/evidence/data/dyn-832-crv08-forms.csv
  - docs/evidence/data/dyn-832-crv08-files.csv
---
# dyn-832: CRV-08 trim curves adjudicated from the edge p-curve records (N-307, 2026-12-15)

**Status**: evidence delivered. A trimmed curve (CRV-08) is decoded in the E5
store as an edge p-curve form evaluated between the edge-use's own trim
parameters. On the Dev CATParts, an edge-use whose two sibling forms land on
the same 3D points within `1e-6` mm, while sharing no form bytes, no surface
record, no surface bytes and no trim pair, is a verified trim. A null
control that pairs forms of different edges agrees almost never. The claim
row `DYN832_crv08_presence_dev` counts the Dev parts that carry at least one
verified trim. The note proposes the CRV-08 registry row move from
`documented-open` to `decoded` and does **not** apply it: L3 moves only
through an accepted fitness row (ADR-0001). Issue #833, map #798, parent
#826, built on N-254 (#824). `src/` is untouched.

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
of the start–start and end–end 3D distances; a pair **agrees** when that
distance is within `1e-6` mm (the dyn-140 kind-1 seam tolerance,
unchanged).

**Independence.** The two forms of an edge-use are read from one parameter
record pair and may share inputs, so an agreement does not always test
every input. Each pair is filed under the first input it shares:

| level | the two forms share | what their agreement does not test |
|---|---|---|
| `duplicate-form` | byte-identical form records (same coefficients, same surface reference) | anything: the pair compares a form with itself |
| `same-surface` | one surface record | the surface map |
| `same-surface-bytes` | two surface records with byte-identical payloads | the surface map |
| `same-trim` | the same `(t start, t end)` pair, compared exactly | the trim values: two forms that trace one 3D curve with one parametrisation agree at any `t` |
| `independent` | none of the above | — |

An **independent** pair checks both p-curve laws, both surface maps and
both trim parameter pairs at once; a **verified trim** is an edge-use with
at least one independent pair that agrees. Each claim row states the level
it needs:

| claim rows | pairs or forms used |
|---|---|
| `DYN832_files_read`, `DYN832_e5_index_dev`, `DYN832_pcurve_files_dev` | none (file counts) |
| `DYN832_pairs_shared_*` | all pairs, one row per shared input (the flags overlap) |
| `DYN832_pairs_independent_near_trim` | independent pairs (a sensitivity count) |
| `DYN832_trim_pair_*` (the law rows) | independent pairs only |
| `DYN832_crv08_presence_*`, `DYN832_verified_edge_uses` | independent pairs only (`_trim_apart_` also drops near-equal trims) |
| `DYN832_crv08_evaluated_presence_dev` | single forms, no pair |
| `DYN832_trim_null_cross_edge` | forms of two different edges (below) |
| `DYN832_sanity_swapped_ends` | non-duplicate pairs whose forms are open |

**Null control.** For each file, the non-duplicate pairs are listed in
record order; the first form of pair `i` is compared with the second form
of pairs `i+1 … i+8` (cyclic), skipping any two forms that come from one
edge-use, share a curve record or are byte-identical. Two forms of
different edges agree only if the two edges coincide in 3D, so the null
rate is the chance that an agreement says nothing about one edge. The
labels use ADR-0009's bar: the null is `negative` when its rate is at most
`1 − 0.98`.

**Sanity check (not a null).** On every non-duplicate pair whose forms are
both open (own ends more than `1e-3` mm apart), the ends of one form are
swapped. A pair that agrees cannot also agree swapped (triangle
inequality), so this check cannot measure chance agreement; it only shows
whether any miss is a reversed orientation. No row relies on it.

Six CSVs under `docs/evidence/data/`:

| CSV | content |
|---|---|
| `dyn-832-crv08-files.csv` | per Dev CATPart: status, L2 status, p-curve record counts, edge-uses, evaluated forms, pairs (all and independent), independent pairs with near-equal trims, verified edges (any non-duplicate pair, independent pair, independent plane–plane pair, independent pair with trims more than `1e-9` apart), swap sanity, null pairs |
| `dyn-832-crv08-forms.csv` | per form kind, surface class and stop stage: forms, files |
| `dyn-832-crv08-pairs.csv` | per form pair, surface pair and independence level: residual bins, rate, worst, swap sanity |
| `dyn-832-crv08-independence.csv` | per shared input (overlapping flags, `none` = independent): pairs, files, agreeing pairs |
| `dyn-832-crv08-null.csv` | per form pair and surface pair of the null pairs: pairs, files, agreeing pairs |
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

### What the two forms share

| shared input (flags overlap) | pairs | files | agree ≤ 1e-6 | rate |
|---|---:|---:|---:|---:|
| byte-identical form records | 2 | 2 | 2 | 1.000000 |
| one surface record | 79 | 31 | 79 | 1.000000 |
| byte-identical surface records | 4,407 | 104 | 4,404 | 0.999319 |
| the same trim pair | 28,257 | 284 | 28,025 | 0.991790 |
| nothing (independent) | 52,191 | 352 | 48,794 | 0.934912 |

Of the 80,486 pairs, about a third share an input. Pairs that share one
agree more often than independent pairs, which is what a shared input
predicts: part of their agreement is automatic. Every law and presence row
below uses the independent pairs only.

### The trim law, independent pairs

| form pair | surface pair | pairs | files | ≤ 1e-6 | ≤ 1e-5 | ≤ 1e-4 | ≤ 1e-3 | > 1e-3 | rate ≤ 1e-6 | worst (mm) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0x96–0x96 | 0xc8–0xc8 | 30,011 | 261 | 29,907 | 77 | 11 | 13 | 3 | 0.996535 | 2.45e53 |
| 0x96–0x96 | 0xc8–0xc9 | 8,970 | 177 | 8,737 | 53 | 15 | 165 | 0 | 0.974025 | 6.98e-4 |
| 0x96–0x96 | 0xc9–0xc9 | 8,209 | 184 | 6,602 | 938 | 276 | 381 | 12 | 0.804239 | 3.16e-3 |
| 0x96–0x96 | 0xc9–0xca | 14 | 2 | 10 | 0 | 0 | 0 | 4 | 0.714286 | 23.1 |
| 0x96–0xa0 | 0xc8–0xc9 | 1,045 | 72 | 987 | 34 | 24 | 0 | 0 | 0.944498 | 7.93e-5 |
| 0x96–0xa0 | 0xc9–0xc9 | 220 | 28 | 0 | 3 | 0 | 30 | 187 | 0.000000 | 4.44e-3 |
| 0x96–0xa0 | 0xc8–0xc8 | 4 | 3 | 4 | 0 | 0 | 0 | 0 | 1.000000 | 1.22e-9 |
| 0x96–0xa0 | 0xc8–0xca | 4 | 1 | 4 | 0 | 0 | 0 | 0 | 1.000000 | 8.45e-7 |
| 0xa0–0xa0 | 0xc9–0xc9 | 2,718 | 91 | 1,738 | 427 | 433 | 120 | 0 | 0.639441 | 2.01e-4 |
| 0xa0–0xa0 | 0xc8–0xc9 | 935 | 41 | 793 | 0 | 130 | 12 | 0 | 0.848128 | 4.28e-4 |
| 0xa0–0xa0 | 0xc9–0xca | 45 | 6 | 12 | 12 | 0 | 0 | 21 | 0.266667 | 25.4 |
| 0xa0–0xa0 | 0xc8–0xca | 16 | 5 | 0 | 1 | 1 | 0 | 14 | 0.000000 | 23.9 |

| claim | observations | passes | rate | label |
|---|---:|---:|---:|---|
| `DYN832_trim_pair_law` (all independent pairs) | 52,191 | 48,794 | 0.934912 | candidate |
| `DYN832_trim_pair_96_96` | 47,204 | 45,256 | 0.958732 | candidate |
| `DYN832_trim_pair_96_a0` | 1,273 | 995 | 0.781618 | candidate |
| `DYN832_trim_pair_a0_a0` | 3,714 | 2,543 | 0.684707 | candidate |
| `DYN832_trim_pair_plane_plane` (any form kinds) | 30,015 | 29,911 | 0.996535 | confirmed |

- Summed over the independence levels, the 0x96–0x96 rows of the pairs CSV
  are N-254's pair table: plane–plane and plane–cylinder unchanged,
  cylinder–cylinder differing only by the Dev file set.
- Plane–plane trims meet ADR-0009's 0.98 bar on independent pairs, for both
  form kinds together. The 2.45e53 worst case is the non-unit 48-byte
  payload N-254 names.
- Every other surface pair with at least 30 independent pairs is below the
  bar (the two rows with 4 pairs are too small to label), as it was before
  the independence split; restricting to independent pairs changes no label.
  The cylinder misses sit mostly between `1e-6` and `1e-3` mm, the size of
  a modeller edge tolerance rather than of a wrong map. This is an
  inference: no edge tolerance was measured and no tolerance was moved.
- 0x96–0xa0 on two cylinders never agrees (0/220, most above `1e-3` mm),
  and the cone rows of 0xa0 miss by up to 25.4 mm. Neither is explained
  here; both are listed as open below.

### Null control and sanity check

| claim | observations | passes | rate | label |
|---|---:|---:|---:|---|
| `DYN832_trim_null_cross_edge` | 641,334 | 12 | 0.000019 | negative |
| `DYN832_sanity_swapped_ends` | 80,482 | 0 | 0.000000 | negative |

- The 12 null agreements fall in three surface pairs: 5 of 352,581
  plane–plane, 6 of 121,346 plane–cylinder and 1 of 103,756
  cylinder–cylinder null pairs, all 0x96–0x96. They are edges that
  coincide in 3D, not chance.
- At the null rate, the 52,191 independent pairs would hold about one
  agreement by chance (0.98 [derived: 12 / 641,334 × 52,191]), against
  48,794 measured.
- The swapped-end sanity check finds no reversed orientation among the
  misses. It is not a null control and no label rests on it.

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
| `DYN832_crv08_presence_dev` | 1,381 | 349 | 0.252715 | confirmed |
| `DYN832_crv08_presence_l2pass_dev` | 1,033 | 328 | 0.317522 | confirmed |
| `DYN832_crv08_presence_plane_plane_dev` | 1,381 | 260 | 0.188269 | confirmed |
| `DYN832_crv08_presence_trim_apart_dev` | 1,381 | 344 | 0.249095 | confirmed |
| `DYN832_crv08_evaluated_presence_dev` | 1,381 | 780 | 0.564808 | candidate |
| `DYN832_verified_edge_uses` | 295,242 | 48,650 | 0.164780 | candidate |

- `DYN832_crv08_presence_dev` is the row the issue asks for: Dev parts
  carrying at least one decoded p-curve, where decoded means an
  independent two-form trim check that passed. It is `confirmed` under
  ADR-0009's hard-invariant clause, not under the 0.98 bar (it is a count,
  not a rate of a law): every counted part holds an edge whose two
  independent evaluations agree within `1e-6` mm, and the cross-edge null
  is a measured negative. Counting every non-duplicate pair instead would
  give 386 [derived: files rows with verified_edges_nondup > 0] parts; the
  pairs that share a surface or a trim pair are what separates the two.
- `DYN832_crv08_presence_plane_plane_dev` is the strictest reading: only
  edges whose independent pair lies on two planes, the one surface pair
  whose law meets the bar. It is the floor to cite if the owner wants
  every counted edge to sit in a confirmed law.
- Both presence rows are **floors**, not the construct's prevalence: 875
  Dev parts carry p-curve records, and a part counts only if one of its
  edges has two evaluable, keyed, independent forms that agree.
- `DYN832_crv08_presence_trim_apart_dev` also leaves out the independent
  pairs whose trim pairs differ but lie within `1e-9` of each other at both
  ends (`DYN832_pairs_independent_near_trim`: 10,254 of 52,191 independent
  pairs). Those are filed as independent because `same-trim` compares
  exactly; dropping them moves the presence floor from 349 to 344 parts.
- `DYN832_crv08_evaluated_presence_dev` is the wider reading (one form that
  evaluates at its trim parameters, no second form). It checks the layout
  and the surface map, not the trim, so it stays `candidate`.
- `DYN832_verified_edge_uses` is a coverage figure: about one edge-use in
  six carries a verified independent trim.

## Proposed registry row (not applied)

**On 2026-12-22 the registry took this row**, with the plane-plane presence claim of open point 2
(#1232).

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
        "edge-use's trim parameters; two independent forms agree at 1e-6 mm, "
        "cross-edge null control negative (dyn-832)"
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

1. The presence row is a Dev floor (349 of 1,381 parts; 260 if only
   plane–plane edges count). The held-out parts are not measured, and the frozen vocabulary count for CRV-08
   (1,280) has no generator, so the two cannot be compared.
2. Only plane–plane pairs meet the 0.98 bar as a law. The cylinder and
   cone pairs, and every pair with a 0xa0 on a cylinder or cone, stay
   `candidate`. A part counted only through a cylinder or cone edge rests
   on that edge's own independent agreement, not on a confirmed law; the
   plane–plane presence row is the alternative citation.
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
- **Exact trim equality.** `same-trim` compares the two trim pairs
  exactly; the `1e-9` reading is reported as a sensitivity row
  (`DYN832_crv08_presence_trim_apart_dev`), not adopted as a level, because
  the parameter units differ by form. The law rows are not re-split by it.
- **The null is one design.** Eight cyclic shifts in record order, forms of
  different edges and curve records. Its agreements are coincident edges;
  a null that kept two edge-uses of one curve record would count those as
  chance too and give a higher rate.
- **No tolerance moved.** `1e-6` mm and the `1e-3` mm open-span threshold
  of the sanity check are fixed in the script; the bins show what a looser
  bar would admit, and no bar was chosen from them.
- **No registry change, no `src/` change**, so no Python ≡ Rust parity run.

## Reopen criteria

- **Cylinder and cone pairs**: promoted to `confirmed` only by a pair rate
  ≥ 0.98 at `1e-6` mm, or by a measured per-edge tolerance that explains
  the misses (its own ADR-0007 case).
- **0x96–0xa0 on cylinders**: a parameter-origin or scale law that brings
  the 220 pairs within `1e-6` mm, measured on independent pairs with the
  cross-edge null.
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
file totals against the pair, independence and null totals, and every claim
row from the files, pairs, independence and null CSVs. A rebuild with
`--jobs 1` and `--jobs 4` produced byte-identical CSVs.
