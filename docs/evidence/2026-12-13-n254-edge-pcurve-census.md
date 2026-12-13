# N-254: edge p-curve records 0x96, 0x97, 0xa0 — census and the 0x96 decode against its surface (2026-12-13)

**Status**: census delivered; the most frequent kind (0x96) is measured
against its owning face's surface. Result: the existing 0x96 decoder law is
**confirmed** on its own terms (layout, unit direction, owning surface,
plane–plane pairs), and its **coverage gap is a documented negative**: 91,500
of 405,170 records cannot be evaluated because the decoder reads no basis
for their surface. Plane–cylinder (0.977967) and cylinder–cylinder
(0.881485) pairs are below the 0.98 bar and stay `candidate`: they are not
decoded laws. No decoder was added; `src/` is untouched, so no
Python ≡ Rust parity run was needed. Issue #824, map #798, parent #820.

## Question

dyn-129 names `edge-pc-0x96`, `edge-pc-0x97` and `edge-pc-0xa0` as the
first face blockers of the two 0xf1-family parts (#820). The issue asks for
a census of the three record classes over Dev (count, files, size
distribution) and a decode of the most frequent one against its owning
face's surface, or a negative note.

## Sources and scope

- `manifests/corpus-manifest.csv`, Dev rows only. A held-out row is skipped
  before a path is built; no held-out file was opened.
- Local Dev corpus: 1,682 of the 1,751 Dev files (the `split = dev` rows
  of the manifest) are present on this machine; the other 69 Dev files
  are missing locally because their source changed. Every figure below is
  over those 1,682 files, each checked against its manifest sha256
  (`N254_files_read`: 1,682/1,682). This is a triage census, not a fitness
  row: it does not replace the owner's fitness run (ADR-0003) and moves no
  metric.
- Decoder functions read, never changed: `catpart.geometry.e5_planar`
  (`_record_index`, `_references`, `_pcurve96_coeffs`, `_plane_point`,
  `_cylinder_basis`/`_cylinder_point`, `_cone_basis`/`_cone_point`,
  `_d2_basis`/`_d2_point`, `_parameter_map`).

## Method

`scripts/triage/n254_edge_pcurve_census.py` builds six CSVs under
`docs/evidence/data/`:

| CSV | rows | content |
|---|---:|---|
| `n254-edge-pcurve-summary.csv` | 3 | per class: records, files, size min/median/max, top size |
| `n254-edge-pcurve-sizes.csv` | 111 | per class and payload size: records, files |
| `n254-edge-pcurve-files.csv` | 875 | per file: counts of the three classes, 0x96 evaluable, 0x96 pairs |
| `n254-pcurve96-status.csv` | 30 | per owning-surface class and stop stage: records, files, 48/64-byte form, unit direction, unbounded native range |
| `n254-pcurve96-pairs.csv` | 5 | per surface pair: paired-form residuals in decade bins |
| `n254-pcurve96-claims.csv` | 11 | the claims below with ADR-0009 labels |

The 0x96 decode against its surface has three independent checks:

1. **Stop stage** per record: reference token (`_references` fails), layout
   (`_pcurve96_coeffs` fails), surface missing, surface class without an
   evaluator, surface basis refused, else `evaluable` (the point at `t = 0`
   evaluates finite on the referenced surface).
2. **Owning face**: every face-loop entry `(p-curve, edge-use)` whose
   p-curve is a 0x96 is checked for "the p-curve references the face's own
   surface".
3. **Paired forms**: an edge-use whose curve record lists two evaluable 0x96
   forms (siblings of one terminal curve record), both keyed in the
   edge-use's start and end parameter records, is evaluated twice — once per
   form on its own surface — and the start points and end points are
   compared. Agreement within `1e-6` mm (the dyn-140 kind-1 seam tolerance,
   unchanged) is the pass.

What the census does NOT discriminate: `evaluable` means the surface map
accepts the record's (u, v) line, not that a trimmed edge is right; the
pair test covers only edges with two keyed 0x96 sibling forms; 0x97 and
0xa0 records are counted and sized, never evaluated here.

## Census (all three classes)

| class | records | files | distinct sizes | size min / median / max (B) | top size (records) | `_references` fails |
|---|---:|---:|---:|---|---|---:|
| 0x96 | 405,170 | 875 | 8 | 50 / 52 / 69 | 52 (282,065) | 261 |
| 0x97 | 24,373 | 729 | 8 | 58 / 68 / 69 | 68 (14,019) | 24 |
| 0xa0 | 84,742 | 443 | 95 | 164 / 286 / 2,687 | 166 (14,471) | 17 |

0x96 is the most frequent kind by a factor of 4.8 over 0xa0. Every one of
the 875 files that carries any of the three classes carries 0x96.

## 0x96 decode against its owning surface

### The law (confirmed)

| claim | observations | passes | rate | label |
|---|---:|---:|---:|---|
| `N254_96_layout`: 48-byte `(u0 v0 du dv t0 t1)` or 64-byte form (sentinel `-6.637e302`, 1.0 marker) | 405,170 | 404,907 | 0.999351 | confirmed |
| `N254_96_unit_direction`: `\|(du, dv)\| = 1` within `1e-9` | 404,907 | 404,881 | 0.999936 | confirmed |
| `N254_96_owning_face`: the p-curve references its face's surface (face-loop entries) | 412,075 | 412,074 | 0.999998 | confirmed |

A 0x96 record is a straight line in the owning surface's (u, v) plane,
`(u, v) = (u0, v0) + t·(du, dv)`, with a unit direction, so `t` is arc
length in parameter space; the 48-byte form carries 378,855 records and the
64-byte form 26,052. 25,111 parsed records carry an unbounded native range
(`|t0|` or `|t1| ≥ 1e6`); their extent comes from the edge-use parameter
records, as the decoder already does.

### Paired forms (the independent check)

| surface pair | pairs | files | ≤ 1e-6 | ≤ 1e-5 | ≤ 1e-4 | ≤ 1e-3 | > 1e-3 | rate ≤ 1e-6 | worst (mm) | label |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 0xc8–0xc8 (plane–plane) | 44,866 | 271 | 44,737 | 88 | 12 | 25 | 4 | 0.997125 | 2.45e53 | confirmed |
| 0xc8–0xc9 (plane–cylinder) | 16,203 | 209 | 15,846 | 55 | 39 | 263 | 0 | 0.977967 | 6.98e-4 | candidate |
| 0xc9–0xc9 (cylinder–cylinder) | 13,686 | 234 | 12,064 | 950 | 276 | 381 | 15 | 0.881485 | 3.46 | candidate |
| 0xc9–0xca (cylinder–cone) | 14 | 2 | 10 | 0 | 0 | 0 | 4 | 0.714286 | 23.1 | unknown |
| 0xca–0xca (cone–cone) | 4 | 2 | 4 | 0 | 0 | 0 | 0 | 1.000000 | 1.28e-14 | unknown |

- Plane–plane meets the 0.98 bar. Its 2.45e53 worst case is one of the 5
  pairs that involve a non-unit record (`nonunit_pairs` = 5, all 5 miss):
  those payloads have the 48-byte length but subnormal words, so they are
  not the line form even though `_pcurve96_coeffs` accepts them.
- Plane–cylinder sits just under the bar (0.977967) and has no residual
  above `1e-3` mm: the misses are small, not a wrong map.
- Cylinder–cylinder is below the bar (0.881485). The misses are
  concentrated: over all pairs, 2,112 pairs miss in 73 files, and the three
  files with the most misses carry 616 of them (`n254-edge-pcurve-files.csv`,
  `n96_pairs − n96_pairs_le_tol`). Inference, not measured: the sampled
  misses are edges between two distinct cylinders of equal radius in
  threaded and helical parts, which points at modeller edge tolerance rather
  than at the coefficient law; a measured edge tolerance would be needed to
  promote the claim.
- Cylinder–cone: 4 of 14 pairs miss by more than `1e-3` mm (worst 23.1 mm).
  Inference, not measured: an offset that size points at a cone
  parameter-origin convention rather than at the line law; with 14 pairs
  the claim is `unknown`.

### Coverage (documented negative)

| stop stage | records | main surface classes |
|---|---:|---|
| evaluable | 313,670 | 0xc8 204,624; 0xc9 108,031; 0xca 990; 0xd2 25 |
| surface class without an evaluator | 68,605 | 0xe7 45,086; 0xcc 7,414; 0xf1 5,947; 0xcb 3,871; 0xd4 3,586; 0xf4 2,110 |
| surface basis refused | 21,756 | 0xc8 14,392; 0xca 6,821; 0xd2 465; 0xc9 78 |
| surface missing from the index | 876 | — |
| reference token | 261 | recovered surfaces: 0xc9 122, 0xc8 77, 0xf1 20, 0xcb 17, 0xcc 16, 0xd4 8; unresolved 1 |
| layout | 2 | — |

`N254_96_evaluable` = 313,670/405,170 (0.774169, a coverage figure, not a
law). The 91,500 non-evaluable records are blocked by the **surface**, not
by the 0x96 record: 68,605 reference a surface class the decoder has no
map for, 21,756 a plane, cone or 0xd2 payload whose basis
`_plane_basis`/`_cone_basis`/`_d2_basis` refuses. 869 of the 875 files
carry at least one evaluable 0x96 and 367 carry at least one paired edge
that agrees within `1e-6` mm (`n254-edge-pcurve-files.csv`).

**Reference-token lead (candidate, not applied).** All 261 records that
`_references` cannot tokenise come from 10 files (claim note). 260 start with tag
`0x28`; read as a byte-presence mask like the measured tags (`0x08` → b0,
`0x10` → b1, `0x18` → b0 b1, `0x30` → b1 b2, `0x38` → b0 b1 b2), `0x28`
carries b0 and b2 and the value is `b0 | b2 << 16`. Read that way, 260/261
resolve to a surface record with a 48- or 64-byte remainder
(`N254_96_token28`, 0.996169); the last record carries tag `0x14`.
`e5_planar._reference_token` still fails these records closed; the
`--selftest` fails if it starts reading `0x28`, so this claim gets
re-measured then.

## What this means for the dyn-129 blockers

Inference, from a manual look at the two parts and not a committed
measurement: the `edge-pc-0x96` blockers of the 0xf1-family parts are not a
0x96 layout problem. They sit on edges whose sibling form references a 0xf1
surface (no evaluator) or whose parameter records are keyed by the curve
record and the other face's form, so the decoder never drives the planar or
cylindrical 0x96 form with values of its own. If that holds, unblocking them
needs the 0xf1 surface work of #820's other children, not a new 0x96
reader; a per-edge census of those two parts would turn this into a
measurement.

## Reopen criteria

- **Coverage**: re-run this census after any new surface evaluator lands
  (0xe7, 0xcc torus #821, 0xcb #822, 0xd4, 0xf4, or a wider
  `_plane_basis`/`_cone_basis`). Each of those moves records from
  `surface-unparsed`/`surface-basis` to `evaluable`; the pair table then
  gets new surface pairs.
- **Cylinder pairs**: the 0xc9–0xc9 and 0xc8–0xc9 claims are promoted to
  confirmed only by a pair rate ≥ 0.98 at `1e-6` mm, or by a measured
  per-edge tolerance that explains the misses; a tolerance move needs its
  own ADR-0007 case.
- **Token 0x28**: applying the law in `_reference_token` (with the Rust
  mirror and green parity) and running the pair test on the 10 files would
  promote `N254_96_token28`.
- **Non-unit 48-byte payloads**: 26 parsed records fail the unit-direction
  law; a layout that separates them from the line form would let
  `_pcurve96_coeffs` refuse them.

## Honest limits

- 1,682 of 1,751 Dev files (69 missing locally because their source
  changed); not a fitness row, the owner's fitness run is the authority.
- No metric moves: no `src/` change, no L1/L2/L3 or exact-STEP figure is
  claimed.
- 0x97 and 0xa0 are censused only; their evaluation in `e5_planar` is not
  re-measured here.
- The pair test needs two keyed 0x96 siblings; edges with one 0x96 form and
  a 0x97/0xa0 sibling are not checked.

## Reproduction

```
PYTHONPATH=src python3 scripts/triage/n254_edge_pcurve_census.py --corpus-root <corpus-root>
python3 scripts/triage/n254_edge_pcurve_census.py --check
python3 scripts/triage/n254_edge_pcurve_census.py --selftest
python3 -m pytest -q tests/test_n254_edge_pcurve_csvs.py
```

`--check` needs no corpus: it re-derives every summary total, size median,
pair bin sum and claim rate from the committed CSVs. A rebuild with
`--jobs 1` and `--jobs 4` produced byte-identical CSVs.
