# Evidence: the `0x00e7` record's 148-byte tail — span counts, size pair,
# constants, reserved region (2026-11-22)

**Date**: 2026-11-22 (W15, marathon wave 4)
**Status**: COMPLETE for the field structure (measured corpus-wide);
**candidate** for the size fields' semantics on the mismatch subset;
**negative** for any clipping role (criterion of the dispatch's
hypothesis 1, with the reopening condition named).
**Target**: the class-table note's open span — "the 148 B tail's content
(limits/params): not interpreted".
**Method**: corpus probe `scripts/triage/probe_e5_surface_tail.py`
(`docs/evidence/data/e5-surface-tail-claims.csv`), streamed over every
sha-valid manifest file, all parsed class-`0x00e7` records
(11,520 parsed records / 11,554 declared; W3's CT-03 base).  Read-only;
no binary committed.

---

## 1. Executive summary

The tail is a fixed 148-byte block with a **u16 pair header, two
per-direction sizes, three constant f64s, and an all-zero reserved
region**.  Nothing in it clips or re-bounds the decoded surface: the
record's own knot lanes are already the face's parameterization (the
pole-polyline arc length matches the knot span in a 1 % band on 89.6 %
of the population, 94.5 % on the size==span subset — and on the size
mismatches the arc length matches the size field on **0** of 955), so
the decoder's evaluation domain is correct as shipped and the tail
carries the face's extents in the *original surface's* parameterization
— provenance metadata, not a trim law.

## 2. The measured layout (plain family, 10,723 records; the probe's CSV rows)

```
+  0  u16  1                      (99.6 %)
+  2  u16  n_v - 1                97.33 %   the v span count (ST-02)
+  4  u16  1                      (99.6 %)
+  6  u16  n_u - 1                97.39 %   the u span count (ST-02)
+  8  f64  0.0                    99.57 %   size pair, offset slot (ST-04)
+ 16  f64  size_v                 74.95 % == kv1 - kv0 exactly (ST-03)
+ 24  f64  0.0                    99.56 %
+ 32  f64  size_u                 92.82 % == ku1 - ku0 exactly (ST-03)
+ 40  f64  1.0                    99.53 %
+ 48  f64  0.0                    99.69 %
+ 56  f64  1.0                    99.56 %
+ 64..147  zeros                  97.28 % of the plain records (ST-05)
```

The tail length is 148 on 98.74 % of the parsed records (11,375/11,520;
142 ×12, 150 ×118, 152 ×15 — `ST-01`).  The rational family (797
records) carries the same layout at the same rates (span counts 98.62 %,
constants 98–99.5 %, reserved zeros 98.62 %).  The header order is
v-first, mirroring the record head (the head's first lane is the v
lane).  The two `1` u16s read as per-block tags; the `+2`/`+6` counts
restate the head's span counts (`n - 1`), consistent with a fixed-size
descriptor written after the variable-length net.

## 3. The size fields (`+16`, `+32`)

- On **92.82 %** of the plain records `f64@+32` equals the u knot span
  exactly (16 digits); on **74.95 %** `f64@+16` equals the v knot span.
  On the `ku0 != 0` subset the match is against the *span*
  (`ku1 - ku0`, 852/1,313), not the absolute end (`ku1`: 8/1,313) — the
  fields are sizes, not limits.
- The mismatch subsets are structural, not noise: the u mismatches (770)
  carry clean fractions of the span (0.5 × 53 records in `Moule1`,
  2/7 × 74, 1/7 × 18, 1/14, 1/9, 1/6...) and the v mismatches carry
  per-geometry ratios (e.g. `ST3215_Servo`'s 0.040573 × 126 records).
  The fractions are consistent with the face covering whole knot spans
  of a *larger* original surface (Moule1 stores the same pole net ×10
  with `ku0 = 0` and `ku0 = span_u` — the same half-surface re-anchored
  as a second face), and the non-fractional ones with an
  original-surface parameterization denser than the face's arc length.
- **Candidate label**: the original-surface reading is inferred from
  these two observations; no record names its original surface, so the
  reading is not closable from the class table alone.

## 4. The negative: the tail does not clip the decoded surface

The dispatch's hypothesis-1 test — do the limits trim or re-bound the
already-decoded surfaces? — comes out **negative**:

- The record's knot lanes are the *face's own* parameterization: the u
  knot span matches the u pole-polyline length within 1 % on 89.6 % of
  the parsed records (v: 90.7 %; `ST-06`) — arc-length-style knots
  written per face.  Restricted to the records whose tail size equals
  the span, the band holds on 94.5 %; and on the 955 mismatch records
  the arc length matches the *size* field on **0** — the knots are
  never rescaled to the tail's parameterization.  The evaluation domain
  the decoder already uses (`knots[0] .. knots[-1]`) is therefore the
  face's real extent.
- The tail's size fields are lengths, not positions: on the `ku0 != 0`
  subset they match the *span* (`ku1 - ku0`, 852/1,313), not the
  absolute end (`ku1`: 8/1,313), and the offset slots (`+8`, `+24`) are
  0.0 on 99.6 % — there is no stored offset to clip with.
- Where the tail sizes disagree with the spans (u: 6.9 %, v: 25.1 %),
  the disagreement is a *parameterization* difference (original-surface
  units — the clean-fraction and per-geometry-ratio patterns of §3),
  not a geometric subset: clipping evaluation to `[0, size]` would cut
  real surface (the face's knots span its full extent).

**Reopening criterion**: a record family whose size fields consistently
exceed the knot spans, or a carrier that pairs the tail with explicit
trim loops — neither exists in this corpus.

## 5. The residue

- Tail lengths 142/150/152 on 145 records (1.26 %): the same near-family
  as the class-table note's tail law residue.
- 2.7 % of the plain records carry active bytes in the `+64..147`
  region that read as garbage f64s (bit patterns of small u16 runs):
  the same records are the `deg (5,5)` sweep/shell family
  (`backshell_F`, `First_Back_Shell`...); their tails do not parse
  under the plain layout.  The records still decode and tessellate (the
  tail is not a closure gate — W3's law), and the plain-family rates
  above are computed over all 10,723 plain records with the constants
  sitting at 99.5 %+ despite them.

## 6. Detector honesty

- The layout is measured from bytes with the reproduction command
  below; the **size-field semantics** (original-surface parameterization)
  are an inference from two measured observations (the span-subset
  fractions, the arc-vs-size zero) and stay **candidate**.
- What the detector does not discriminate: whether `+40`/`+48`/`+56`
  are a third field group (scale pair + shared zero) or part of a
  larger vector — the constants carry no variance to separate readings.
- The `ST-03` inside-span rows are descriptive only (a length compared
  against `[kv0, kv1]` is only a containment test when `kv0 == 0`).

## 7. Reproduce

```bash
cd ~/marathon-wt/w15
.venv/bin/python -B -I scripts/triage/probe_e5_surface_tail.py
```
