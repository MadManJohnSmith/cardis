# N-306: no conic type field in `33 38` records — per-field distributions and an envelope fit (2026-12-13)

**Status**: **negative** (ADR-0008). No field of the `33 38` record
separates an ellipse from a parabola from a hyperbola: of the 77 byte
positions of a canonical record, one takes 2 to 4 distinct values, and that
byte takes the same three values in line and mid-ring records. The fit the
issue asked for points the other way: the 40 bytes that follow the seven
big-endian floats fit the envelope of a **surface of revolution with major
radius `|a|` and minor radius `b`** (a torus envelope) on 15,065 of 15,348
evaluable records within the ADR-0007 residual term, while 6,870 of them
cannot be an elliptic arc with semi-axes `(|a|, b)`. The envelope law stays
`candidate` (below the bar without its largest file) and the torus reading is
an `inference`. CRV-04 and CRV-05 stay documented-open; the L3 registry is
not changed. No `src/` change, so no Python ≡ Rust parity run was needed.
Issue #832, map #798, parent #826; #863 waits on this.

## Question

BR3 left CRV-04 (parabola) and CRV-05 (hyperbola) documented-open: the
decoded layout `(cx, cy, cz, cos t, sin t, a, b)` + 2-B trailer exposes no
eccentricity or type field ([BR3 note](2026-11-17-br3-curves.md) §3). The
issue asks for a dump of every `33 38` record over Dev (record length, all
float fields, any byte that takes 2 to 4 distinct values), a fit of each
record's sampled points to find the field that separates the three conics,
and a field law that classifies at least 95% of records within the ADR-0007
tolerance — or a negative note with the per-field distributions.

## Sources and scope

- `manifests/corpus-manifest.csv`, Dev rows only (parts and products). A
  held-out row is skipped before a path is built; no held-out file was
  opened.
- Local Dev corpus: 1,682 of the 1,751 Dev files are present on this machine
  (`N306_files_present`); the other 69 are missing locally because their
  source changed. All 1,682 hash to their manifest sha256
  (`N306_files_read`). 1,194 of them have a store-body span under the
  BR3/census span law (`decode_brep_curves.locate_span`), and 190 carry at
  least one walked `33 38` record (`N306_files_with_conic`). This is a triage
  measurement, not a fitness row: it does not replace the owner's fitness
  run (ADR-0003) and moves no metric.
- Walker and decoder read, never changed: `catpart.brep.curves`
  (`iter_curve_records`, the BR3 `DIR_TOL`).

## Method

`scripts/triage/n306_conic_type_field.py` writes four CSVs under
`docs/evidence/data/`:

| CSV | rows | content |
|---|---:|---|
| `n306-conic-records.csv` | 15,361 | every walked `33 38` record: header bytes that vary, the 7 BE floats, the trailer, the 10 LE floats of the block, the gap to the next walked record |
| `n306-conic-files.csv` | 190 | per file: records, canonical, evaluable, envelope passes, ellipse misses |
| `n306-conic-fields.csv` | 295 | per-field distributions (below), run facts, header `+0x00` byte per curve family |
| `n306-conic-claims.csv` | 21 | the claims below with ADR-0009 labels |

`--check` needs no corpus: it rebuilds every byte of every canonical record
from its row, recomputes the files, fields and claims CSVs from the records
CSV and compares them byte for byte.

**The block.** In a canonical record the 2-B "trailer" is not a field on its
own: it is the first 2 bytes of a 40-byte block that starts at payload `+28`
and ends where the next record header starts. Read as ten little-endian f32,
the block is `(bx, by, bz, hx, hy, hz, qx, qy, qz, w)`; the first six read
as a box (centre, half-extents) — an inference that the fits below test.
`q` and `w` are not decoded here.

**Fit.** The records carry no sampled points of their own; the box is what
the bytes give. Each record is tested against its own box with the ADR-0007
residual term `max(1e-8 mm, 32·eps·|p|, 1 float32 ULP(|p|))` — the face-fit
term does not apply, these records have no face envelope here — under two
readings:

1. *Ellipse with semi-axes `(|a|, b)` about `c`*: an elliptic arc lies in the
   ball of radius `max(|a|, b)` about `c`, so the farthest face of its tight
   box can be no farther from `c`.
2. *Torus envelope with axis `n`, major radius `|a|`, minor radius `b`*:
   along world axis `i` the solid lies within `|a|·sqrt(1 − n_i²) + b` of
   `c`. The axis is `(0, 0, 1)` for the `(0, 0)` direction sentinel and
   `(cos t, sin t, 0)` for a unit pair (both within the BR3 `DIR_TOL`).
   "Evaluable" = canonical, finite block, zero or unit pair.

Two null tests guard the torus fit: each record against the box of the next
`33 38` record of the same file (cyclic), and the unit-pair records with the
axis forced to `z`.

What this does NOT discriminate: a parabola or hyperbola arc is unbounded in
principle, so no containment test can refute it; containment in the torus
envelope is necessary, not sufficient; the box reading of the block rests on
these fits alone.

## Per-field distributions

| field | distribution (`n306-conic-fields.csv`) |
|---|---|
| payload length | 30 B: 15,350; 11 others (2, 7, 10, 22, 116, 121, 237 B) are walker pseudo-records (`N306_canonical_length`) |
| block | finite on 15,350/15,350 (`N306_block_finite`); the next walked record starts after it on 15,334/15,350 (`N306_block_no_overlap`), right after it (gap 77 B) on 12,223 |
| bytes taking 2–4 values | 1 of 77 positions (`N306_low_cardinality_bytes`): header `+0x00` (position −7): `1` 13,334, `255` 1,973, `0` 43 |
| header `+0x00` in other families | `33 32`: `1` 296,085, `255` 150,295, `0` 1,221; `33 33`: `1` 25,770, `255` 22,806, `0` 525 — all 15,350 canonical values occur there too (`N306_hdr0_shared`) |
| trailer (2 B) | 1,526 distinct values: low halves of LE floats, as the block reading predicts |
| direction pair | zero sentinel 7,681; unit 7,667; other 2 |
| sign of `a` | negative 5,358; positive 9,992; zero 0 (`N306_sign_a_negative`) |
| `b` | positive on every canonical record (min 0.0099677192, median 0.100000001, max 50) |
| `\|a\|` vs `b` | `\|a\|` > `b` 14,896; equal 166; `\|a\|` < `b` 288 |
| header `+0x00` × sign of `a` | `1`: 4,945 negative / 8,389 positive; `255`: 402 / 1,571; `0`: 11 / 32 |

Min / median / max / zero / sign-bit counts of all 17 float fields are in the
fields CSV.

## Result 1: no type field (negative)

A parabola/hyperbola discriminator would have to be a field that takes at
least three classes over `33 38` records and nowhere else. The only
low-cardinality byte, header `+0x00`, takes the same three values in `33 32`
line records and `33 33` mid-ring circles, which cannot be parabolas; it is
a record-header flag, not a conic type. The sign of `a` is the only other
discrete split, and it has two values. `N306_conic_type_field`: 0 of 15,350
canonical records are classified by a decoded field.

## Result 2: the envelope fit

| test | observations | passes | rate | label |
|---|---:|---:|---:|---|
| `N306_torus_envelope` (ADR-0007 term) | 15,348 | 15,065 | 0.981561 | candidate |
| `N306_torus_envelope_without_top_file` | 6,948 | 6,778 | 0.975533 | fact |
| `N306_torus_envelope_without_top_file_4tol` | 6,948 | 6,923 | 0.996402 | fact |
| `N306_torus_envelope_4tol` | 15,348 | 15,323 | 0.998371 | fact |
| `N306_torus_envelope_1e-3mm` | 15,348 | 15,348 | 1.000000 | fact |
| `N306_torus_envelope_files` (all evaluable records pass) | 185 | 163 | 0.881081 | fact |
| `N306_null_shifted_block` (next record's box) | 15,345 | 3,244 | 0.211404 | fact |
| `N306_null_z_axis` (unit pairs, axis forced to z) | 7,667 | 92 | 0.011999 | fact |
| `N306_envelope_signed_a` (a < 0, signed radius) | 5,356 | 6 | 0.001120 | negative |
| `N306_ellipse_ball` (box inside `max(\|a\|, b)`) | 15,348 | 8,478 | 0.552385 | negative |

- The box of every evaluable record lies inside its torus envelope within
  1e-3 mm, and within one float32 ULP on 15,065. One file
  (`13bb5c0c4961`) carries 8,402 of the 15,361 records; without it the rate
  at the ADR-0007 term is 6,778/6,948 = 0.975533, below the 0.98 bar, so the
  envelope law is `candidate`, not confirmed. Within four ULPs it is
  6,923/6,948.
- The fit belongs to each record's own block: against the next record's box
  it drops to 3,244/15,345, and forcing the axis to `z` for the unit pairs
  drops it to 92/7,667, so `(cos t, sin t)` is read here as the axis
  direction in the `xy` plane.
- `|a|` is the radius: with the signed `a` only 6 of 5,356 negative records
  fit. The sign is a separate flag whose meaning is `unknown`.
- 6,870 evaluable records (15,348 − 8,478), in 155 of the 185 files, reach
  farther from `c` than `max(|a|, b)`: if the block is the tight box of the
  geometry, they cannot be elliptic arcs with semi-axes `(|a|, b)` about `c`.

**Worked example** (`995383c2e6aa`, offset 2,772,187, from the records
CSV): `c = (−18.1737003, 2.69239998, −3.38160372)`, pair `(0, 0)`,
`a = 1.26999998`, `b = 1.4224`; box centre `(−19.5199013, 4.03859997,
−4.09280396)`, half-extents `(1.34619999, 1.34619999, 0.711199999)`. Along
`x` and `y` the box reaches `1.3462 + 1.3462 = 2.6924 = |a| + b` from `c`;
along `z` it reaches `0.7112 + 0.7112 = 1.4224 = b`. Each face touches the
envelope: the box is one quarter (`x ≤ cx`, `y ≥ cy`, `z ≤ cz`) of a torus
with major radius 1.27 and minor radius 1.4224. The ellipse ball has radius
`max(1.27, 1.4224) = 1.4224 < 2.6924`.

**Inference, not a decoded law** (`N306_torus_reading`): a `33 38` record is
a torus-like surface of revolution — centre, axis, major radius `|a|`, minor
radius `b` — such as a fillet around a circular edge, not a planar conic.
Promoting it needs a cross-check against an independent torus source (see
the reopen criteria). Until then `decode_conic` keeps its BR3 layout reading
and this note changes no decoder.

## What this means for CRV-03, CRV-04, CRV-05 and #863

- CRV-04 and CRV-05 stay documented-open with their carrier ceilings; the
  L3 registry (`src/catpart/fitness/l3.py`) is not changed. L3 moves only
  through an accepted fitness row (ADR-0001); nothing here is decoded.
- CRV-03 ("Ellipse", decoded from `C03_conic_decode_ok`) rests on the layout
  and direction law, which still hold. The semantic "ellipse with semi-axes
  `a`, `b`" is contradicted for 6,870 records; whether CRV-03 keeps its
  label is the owner's decision, not this note's.
- For #863 (STEP writer has no `PARABOLA`/`HYPERBOLA`): `33 38` records give
  no parabola or hyperbola to emit. If the torus reading holds, they map to
  toroidal surfaces, not to conic curves.
- The format dictionary entry `curve_record.conic_33_38` ("semi-axes a and
  b") is left as is; it would take the same owner decision to relabel it.

## Reopen criteria

- **Type field**: a `33 38` byte or bit, outside the record header, that
  takes three or more values and separates records whose independent
  geometry (pool vertices on the curve, or a CGM conic payload, BR3's other
  recovery path) is measured as elliptic, parabolic or hyperbolic. Any such
  field reopens CRV-04/CRV-05 with its own ticket.
- **Torus reading**: re-measure against the 0xcc torus surface records once
  #821 decodes them; a `33 38` record that matches a torus surface's centre,
  axis and radii in the same file promotes `N306_torus_reading`, and a
  systematic mismatch refutes it.
- **Envelope law**: promoted to confirmed only by a rate ≥ 0.98 at the
  ADR-0007 term both overall and without the largest file, or by a
  residual model that accounts for the f32 rounding of the summed terms;
  a wider tolerance needs its own ADR-0007 case.
- **Sign of `a`**: a measured meaning (for example the side of the tube the
  face covers) would turn `N306_sign_a_negative` from `unknown` into a law.

## Honest limits

- 1,682 of 1,751 Dev files (69 missing locally); not a fitness row, the
  owner's fitness run is the authority.
- The box reading of the block and the torus reading of the record are
  inferences from containment, not decodes; `q` and `w` are undecoded.
- Parabola and hyperbola arcs cannot be refuted by containment; the
  negative is "no field", not "no parabola".
- One file carries 55% of the records; the without-top-file rows are the
  check on that skew.

## Reproduction

```
PYTHONPATH=src python3 scripts/triage/n306_conic_type_field.py --corpus-root <corpus-root> --jobs 4
python3 scripts/triage/n306_conic_type_field.py --check
python3 scripts/triage/n306_conic_type_field.py --selftest
python3 -m pytest -q tests/test_n306_conic_csvs.py
```

A rebuild with `--jobs 1` and `--jobs 4` produced byte-identical CSVs.
