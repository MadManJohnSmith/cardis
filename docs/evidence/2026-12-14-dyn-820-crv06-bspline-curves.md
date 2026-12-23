# dyn-820 (N-302): CRV-06 NURBS curve, reopened on the store curve records (2026-12-14)

Issue #828 (N-302), parent #826, map #798. Sibling of #827 (SRF-08).

**Status**: both halves of the "Done when" are delivered.

- **Negative**, for the record kinds the issue names. No `33 3X` store curve
  record (5 families, 1,554,166 records) and no 0x96 or 0x97 edge p-curve
  record (429,543 records) carries knots or poles. 0xa0 (84,742 records)
  is a B-spline p-curve in Hermite form, but it is a 2D (u, v) curve.
- **Positive**, found by scanning every E5 record class for a knot lane.
  Two reference-free E5 classes are **3D B-spline curves**: 0x82
  (135 records, 49 files) and 0x78 (67 records, 54 files). Both close their
  layouts on 100 % of their records. CAD edge curves (class 0xc0) and
  extrusion surfaces (class 0xd2) reference them.

Claim row for CRV-06: `DYN820_crv06_presence_dev`, **103 / 1,381 Dev parts
(0.074584)**, and `DYN820_crv06_presence_l2pass_dev`, **56 / 1,033 Dev
L2-pass parts (0.054211)**. The proposed registry change is in its own
section below. It is not applied, because L3 moves only through an
accepted fitness row (ADR-0001). `src/` is untouched.

## Question

BR5 closed CRV-06 as a documented negative: "zero knot/weight payload
signatures" in the CGMGeom region (`br5-cgm-nurbs-claims.csv`,
`BR5-06d_crv06_srf08_ceiling`). Since then the exact-STEP work has decoded
store records that BR5 did not read. Issue #826 asks whether that new byte
evidence reopens the construct (ADR-0008). For curves, #828 names two
places to look:

- the `33 3X` store curve records, if any kind in `curves.py` carries knots
  or poles;
- the edge p-curve records of #824 (0x96, 0x97, 0xa0).

## Sources and scope

- `manifests/corpus-manifest.csv`, rows with `split = dev` and
  `kind = part`: 1,381 CATParts. All were present locally and matched
  their manifest sha256 (`DYN820_files_read` 1,381/1,381). Held-out rows
  are dropped before any path is built, so no held-out file was opened.
- The L2-pass flag comes from the committed
  `docs/evidence/data/brep-census-files.csv`. It marks 1,033 Dev parts as
  L2-pass. The 56 held-out parts among the 1,089 L2-pass files and the 61
  held-out parts among the full 1,442 are not measured (ADR-0005). So
  every presence fraction here is a Dev fraction, not the 1,089 / 1,442
  populations of `l3.py`.
- The script only reads these decoders and never changes them:
  `catpart.brep.curves.iter_curve_records`,
  `catpart.brep.curve_index._store_spans` (the same store location as
  `extract_store_curves`), `catpart.geometry.e5_planar` (`_record_index`,
  `_references`, `_parameter_entries`, `_pcurve96_coeffs`, `_spline_a0`,
  the plane, cylinder, cone and 0xd2 maps) and
  `catpart.brep.spline_geometry.curve_evaluate`/`curve_evaluate_2d`.
- This is a triage census, not a fitness row, and it moves no metric. The
  owner's fitness run (ADR-0003) is the authority.

## Method

`scripts/triage/dyn820_crv06_bspline_curves.py` writes six CSVs to
`docs/evidence/data/`:

| CSV | rows | content |
|---|---:|---|
| `dyn-820-crv06-kinds.csv` | 14 | per record kind: records, files, records and files with a knot lane, records that close the class layout, referencing classes |
| `dyn-820-crv06-shapes.csv` | 61 | per curve kind: degree, knot count, pole count → records, files |
| `dyn-820-crv06-vertex.csv` | 22 | vertex agreement per kind, surface, parameter reading and reference kind |
| `dyn-820-crv06-a0-stages.csv` | 8 | the first `_spline_a0` stage that each 0xa0 record fails |
| `dyn-820-crv06-files.csv` | 479 | per Dev part with any curve kind: sha256, L2 status, records and layout passes per kind |
| `dyn-820-crv06-claims.csv` | 19 | the claims below, with ADR-0009 labels |

**Knot-lane detector.** The detector uses the B-spline lane grammar of the
0xe7 exact-surface record (`2026-11-22-e5-class-table.md` §4):

1. five u32 `(degree, a, b, n, q)`, with `1 ≤ degree ≤ 15`,
   `a, b, q ≤ 16` and `2 ≤ n ≤ 512`;
2. `n` strictly increasing finite f64 knots;
3. `n` u32 multiplicities `1 ≤ m ≤ degree + 1`, with
   `sum(m) − degree − 1 ≥ degree + 1` poles.

The detector tries every start offset below 48 bytes of an E5 record body
(the bytes after its references), and below 64 bytes of a `33 3X` payload.

**Class layouts.** These are measured closure laws on the record length:

- **0x82**: lane at offset 0, then the `00 00` marker, then `P` 3D f64
  poles (24 B each), then a 37-byte tail.
- **0xaa**: `00 00`, then the lane, then `P` 2D f64 poles (16 B each),
  then a 37-byte tail. It has one reference, its surface.
- **0x78**: the 3D twin of the 0xa0 quintic Hermite p-curve:
  - a lane with degree 5 and multiplicities `(6, 3, …, 3, 6)`;
  - a u16 `n`;
  - the grouped f64 arrays `x, y, z, dx, dy, dz` at the knots;
  - a u16 flag `1`;
  - the arrays `d2x, d2y, d2z`;
  - the trailer `(0.0, T)`, where `T` is the last knot.

  A C2 quintic with these multiplicities is exactly a degree-5 B-spline
  with `3n` poles per axis.
- **0xa0**: read with `e5_planar._spline_a0`.

**Independent checks.** Two checks use records other than the curve record
itself:

1. **Domain.** The edge-use start and end parameter records (class 0x0e)
   key each curve form with a value. Under the "local" reading (the
   segment's left knot plus the stored value, the e5_planar law), that
   value must fall inside the curve's own knot domain.
2. **Vertex agreement.** Each edge-use (class 0xff: curve, v0, v1, start,
   end) evaluates every form its curve record lists, at the start value
   (→ v0) and the end value (→ v1):
   - 0x96 lines, 0xa0 p-curves and 0xaa p-curves go through their surface
     maps (plane, cylinder, cone, 0xd2);
   - 0x82 and 0x78 curves are evaluated directly in 3D.

   Each spline endpoint is then compared with the nearest point that a form
   of a *different* curve record puts on the same vertex. The pass bar is
   `1e-6` mm, the dyn-140 kind-1 seam tolerance, unchanged. For 0x82 and
   0xaa, the check also tries the "global" reading (the stored value alone)
   to see which reading the bytes support.

The `1e-6` mm bar and the ADR-0009 thresholds (0.98 on ≥ 30 observations)
are the existing ones. No tolerance moved.

## Results

### Kinds the issue names: no knots, no poles

| kind | records | files | records with a knot lane | layout |
|---|---:|---:|---:|---|
| `33 32` line | 506,497 | 1,206 | 0 | 40-B f32 block (`curves.py`) |
| `33 33` mid-ring | 52,288 | 948 | 0 | 6 BE f32 + trailer |
| `33 36` (undecoded) | 867,412 | 1,176 | 0 | canonical `len == 2` |
| `33 37` circle | 112,476 | 1,023 | 0 | 4 BE f32 + trailer |
| `33 38` conic | 15,493 | 215 | 0 | 7 BE f32 + trailer |
| 0x96 line p-curve | 405,170 | 875 | 0 | 48/64-B line (N-254) |
| 0x97 arc p-curve | 24,373 | 729 | 0 | arc |
| 0xa0 spline p-curve | 84,742 | 443 | 84,703 | quintic Hermite = degree-5 B-spline in (u, v) |

- `DYN820_c33_knot_lane`: 0 / 1,554,166, **negative**.
- `DYN820_96_97_knot_lane`: 0 / 429,543, **negative**.

The `33 3X` result also follows from record size. The smallest lane
(`n = 2`) needs 44 bytes before any pole. The canonical `33 3X` payloads are
2 to 30 bytes, plus the 40-byte block of `33 32`. The off-canonical records
that the walker accepts are scanned too, and none of them carries a lane.

**0xa0** is a B-spline curve, but in parameter space. Its own decoder
parses 76,858 / 84,742 records (`DYN820_a0_layout`, 0.906965, candidate).
The stage table explains most of the gap:

| first failing `_spline_a0` stage | records | files |
|---|---:|---:|
| parsed | 76,858 | 431 |
| trailer-subrange: closing `(t0, t1)` is increasing and inside `[0, T]`, but is not `(0, T)` | 7,679 | 150 |
| shape (length/header) | 100 | 26 |
| flag | 62 | 44 |
| references | 17 | 4 |
| trailer-other | 17 | 14 |
| multiplicities | 8 | 8 |
| knots | 1 | 1 |

`DYN820_a0_lane_closure` (parsed or trailer-subrange) is 84,537 / 84,742 =
**0.997581, confirmed**. Inference, not measured: the trailer is the
p-curve's used parameter range, and `_spline_a0` is narrower than the bytes
because it requires the full range `(0, T)`. This is a lead for the 0xa0
decoder, not a CRV-06 input. The `--selftest` fails if the decoder starts
reading sub-range trailers, so the claim gets re-measured then.

### Every E5 class with a knot lane

Only seven classes carry a lane. Their layout closure and the classes that
reference them:

| class | records | files | lane records | layout closes | referenced by (records) | reading |
|---|---:|---:|---:|---:|---|---|
| 0x82 | 135 | 49 | 135 | **135** | 0x0e 189 · 0xc0 100 · 0xd2 31 · 0xd3 8 | **3D B-spline curve** (degrees 1–6, 2–11 knots, non-rational on 135/135) |
| 0x78 | 67 | 54 | 67 | **67** | 0x0e 128 · 0xc0 67 | **3D quintic B-spline curve** in Hermite form (2–4 knots) |
| 0xaa | 588 | 12 | 588 | **588** | 0x0e 994 · 0x09 977 · 0xc0 526 · 0xc1 132 | 2D B-spline p-curve (degrees 1–8) |
| 0xa0 | 84,742 | 443 | 84,703 | 76,858 | 0x0e, 0x09, 0xc1, 0xbf, 0xc0, … | 2D quintic p-curve (see above) |
| 0xe7 | 11,554 | 268 | 11,549 | — | — | exact B-spline surface (#827) |
| 0xd8 | 385 | 27 | 385 | — | — | one-lane record consumed by 0xf1 surfaces (inference) |
| 0xf3 | 38 | 10 | 38 | — | — | a surface: p-curves reference it as their surface (inference) |

The 0xd8 and 0xf3 readings are inferences from the probe, not measured
claims. 0xd8 holds 80 B per pole, and 0xf1 surface records reference it.
0xf3 holds 48 B per pole, and 0xa0/0x96 p-curves reference it as their
surface. Neither is an edge curve, so neither counts for CRV-06.

Layout claims, all **confirmed**:

- `DYN820_82_layout`: 135/135.
- `DYN820_78_layout`: 67/67.
- `DYN820_aa_layout`: 588/588.

### Independent checks

Domain claims, all **confirmed**:

| claim | in domain | rate |
|---|---:|---:|
| `DYN820_82_domain` | 258 / 258 | 1.0 |
| `DYN820_78_domain` | 132 / 132 | 1.0 |
| `DYN820_aa_domain` | 1,330 / 1,330 | 1.0 |

Vertex agreement (`dyn-820-crv06-vertex.csv`):

| kind (surface) | reading | reference | checks | ≤ 1e-6 | ≤ 1e-3 | > 1e-3 | worst (mm) |
|---|---|---|---:|---:|---:|---:|---:|
| 0x82 (3D) | local | 0x82 | 68 | **68** | 0 | 0 | 8.5e-14 |
| 0x82 (3D) | global | 0x82 | 68 | 43 | 0 | 25 | 886 |
| 0xaa (plane) | local | 0x96 / 0xa0 / 0xaa | 1,475 | 1,467 | 8 | 0 | 2.9e-6 |
| 0xaa (cylinder) | local | 0x96 / 0xaa | 74 | 67 | 7 | 0 | 4.4e-6 |
| 0xaa (all) | global | all | 1,549 | 863 | 7 | 679 | 70 |

Vertex claims:

| claim | result | rate | label |
|---|---:|---:|---|
| `DYN820_82_vertex` | 68 / 68 (12 files) | 1.0 | **confirmed** |
| `DYN820_aa_vertex` | 1,534 / 1,549 | 0.990316 | **confirmed** |
| `DYN820_aa_vertex_global` | 863 / 1,549 | 0.557134 | candidate |
| `DYN820_78_vertex` | 0 observations | — | **unknown** |

- 0x82: where two 0x82 edges meet, their endpoints coincide to 1e-13 mm,
  and the global reading misses by up to 886 mm. The check is narrower than
  it looks. Every reference is another 0x82 record (a different record,
  read by the same parser): 27 distinct record pairs, 68 directed checks.
  All 68 parameters sit at an end of the knot domain, where a clamped
  B-spline equals its first or last pole. So the check pins the pole
  offset and stride and the local reading at the ends; it does not test
  the knots, the multiplicities or any interior point.
- 0xaa: the local reading is confirmed, and the global reading is refuted.
- 0x78: no vertex of a 0x78 edge is shared with another evaluable form. A
  manual look at the worked record (`SpatialLoft-4072E`, id 1895) shows why:
  its edge is a lone wire edge whose 0xfe vertices lead only to its own
  parameter records. So 0x78 has the closure law and the domain law (both
  confirmed), but its geometry has no independent point check.
- 0xa0: 0.639807 overall, a candidate (for information; not part of the
  CRV-06 claim). By surface:
  - plane: 28,343 / 29,906 = 0.948 against 0x96;
  - cylinder: 0.540;
  - cone: 0.293.

  The misses on curved surfaces mostly fall under 1e-3 mm (cylinder) or are
  cone-map offsets (N-254 saw the same cone offset).

### Presence (the CRV-06 claim row)

| claim | population | parts with ≥ 1 closing 3D B-spline curve (0x82 or 0x78) | fraction |
|---|---|---:|---:|
| `DYN820_crv06_presence_dev` | Dev parts | 103 / 1,381 | 0.074584 |
| `DYN820_crv06_presence_l2pass_dev` | Dev L2-pass parts | 56 / 1,033 | 0.054211 |
| `DYN820_bspline_curve_presence_dev` | Dev parts, 2D p-curves included | 468 / 1,381 | 0.338885 |

No part carries both 0x82 and 0x78. The population is concentrated
(manifest `repo` column):

- 0x82: 46 of 49 files are in `SSadayuki/B31CAADoc` and 3 in
  `povdoigt/SP-02`.
- 0x78: all 54 files are in `SSadayuki/B31CAADoc` (CAA sample parts:
  harness bundles, lofts).

The presence fraction is a fact about this corpus, not about CATIA in
general.

## What this means for CRV-06

BR5's negative was scoped to the CGMGeom region, and it still holds there.
The E5 store, which BR5 did not read, does carry 3D B-spline curves with
explicit knots, multiplicities and poles. CAD edges and extrusions use
them. That is the "new byte evidence" ADR-0008 asks for.

**Proposed registry row** (not applied; the owner lands it with an accepted
fitness row, as #826 says):

```python
Resolution(
    construct_id="CRV-06",
    outcome=DECODED,
    evidence="docs/evidence/data/dyn-820-crv06-claims.csv",
    claim_id="DYN820_crv06_presence_dev",
    claim_label="confirmed",
    owner="N-302",
    note="E5 0x82/0x78 3D B-spline curves: layout 202/202, 0x82 vertex 68/68",
)
```

Before the owner flips the row, these points need a decision:

1. **No decoder in `src/` yet.** `l3.py` defines `decoded` as "a decoder
   with validated structure landed". The 0x82/0x78 parse lives only in
   this triage script. Moving it into `src/catpart/brep/` is the natural
   follow-up. That path is outside the Python ≡ Rust rule, which covers
   `geometry/`, `version.py` and `containers.py`. Without that move, the
   honest outcome is `candidate`.
2. **0x78 geometry has no independent point check** (`DYN820_78_vertex`:
   0 observations). Only the 0x82 half has one, and it is small: 68
   checks in 12 files, all at curve ends, against other 0x82 records.
3. **The populations differ.** `l3.py` populations are 1,089/1,442 with
   held-out parts. These fractions are Dev-only (ADR-0005).

## Reopen criteria

- **0x78 geometry**: a vertex shared with another evaluable form, or an
  edge whose faces' surfaces are evaluable, gives the point check. Until
  then the reading stays at the closure law plus the domain law.
- **0xa0 trailer**: if `_spline_a0` takes the `(t0, t1)` sub-range, the
  7,679 trailer-subrange records join `DYN820_a0_layout`. The script's
  `--selftest` fails when that happens.
- **Other dialects**: a B-spline curve written in another grammar, for
  example in the `a5`-family frames or with f32 knots, is not looked for
  here. A curve found there would need its own detector.

## Honest limits

- The population is Dev only: 1,381 parts, 1,033 of them L2-pass. No
  held-out part was read, and this is not a fitness row.
- The lane detector finds the E5 lane grammar only.
- A record's role comes from the classes that reference it. That role
  (edge curve, extrusion directrix, sweep data) is an inference.
- Each vertex check counts once per endpoint and reference kind. It covers
  only vertices that another edge also evaluates.
- No metric moves, and `src/` is untouched.

## Reproduction

```
PYTHONPATH=src python3 scripts/triage/dyn820_crv06_bspline_curves.py --corpus-root <corpus-root>
python3 scripts/triage/dyn820_crv06_bspline_curves.py --check
python3 scripts/triage/dyn820_crv06_bspline_curves.py --selftest
python3 -m pytest -q tests/test_dyn820_crv06_bspline_curves.py
```

The full run took 35 s with `--jobs 4`. A rebuild with `--jobs 1` produced
byte-identical CSVs. `--check` needs no corpus: it re-derives the kind
totals, layout counts, stage totals, vertex bins, claim rates and presence
counts from the committed CSVs.

Committed family hashes:

```
a4748244ed02d981a3bf3ffb7399b3355f80abc0f5e0c21400a8bccb78f3cba0  dyn-820-crv06-a0-stages.csv
63e32cad533e52105a6a430387469b6e1a626b27513b65013af937ad58fcfb2c  dyn-820-crv06-claims.csv
61ce51488c9a567a384e892c0392d5d151d13679975c5e671abc968a4ef88bae  dyn-820-crv06-files.csv
f0961d92604f87518a6a0bbd8dd1231aab2f789934b1d6395f16b421789d4bf3  dyn-820-crv06-kinds.csv
015be77f00b87aca79ed3e0fb483c6fe5ccf4d4ca3d0eb0d8e312f946cd82606  dyn-820-crv06-shapes.csv
4dc51b797d0333ab77655f3228b7bf8e089bbb7df895e20b4c38e55887692cc0  dyn-820-crv06-vertex.csv
```

## Update 2026-12-23: the decoder reads trimmed 0xa0 trailers (#1237)

`_spline_a0` takes the `(t0, t1)` sub-range as the native range of the form now, so the
point about the **0xa0 trailer** above is settled. Counted again on the 1,319 of the 1,381
Dev parts that were on disk: 77,073 whole and 7,707 sub-range records parse, 84,780 of
84,989 (0.997541), and the sub-range records are in 153 files. The tables and CSV files
above stay as measured on 2026-12-14. The selftest now pins that a sub-range is read and
that a trailer outside `[0, T]` is not.
