# dyn-816: can a store circle's normal be read from the store? (N-631) (2026-12-14)

Issue [#911](https://github.com/MadManJohnSmith/catpart-parser/issues/911),
parent [#60](https://github.com/MadManJohnSmith/catpart-parser/issues/60).

## Question

`display.py` emits only the centre of a `33 37` / `33 33` circle (`_centre`),
because the record decodes to a centre and a radius and no orientation
(`curves.decode_circle`, `decode_midring`). Sampling the circle into segments
(#60 scope item 1) needs its plane normal. #911 proposes to take the normal
from the surface the circle bounds: the axis of the coaxial pair the circle
belongs to (`curve_index.infer_coaxial_pairs`: two equal-radius circles are
the two ends of a cylinder, whose axis is the line between their centres),
and to test that law on circles whose owning face is a decoded plane.

**Result: the issue's law gives the right normal on 63.9% of the `33 37`
circles owned by a decoded plane (32,042 of 50,166) and 77.1% of the `33 33`
ones (4,429 of 5,746).** When it gives an axis, the axis is right 66.0% of
the time for `33 37` (32,042 of 48,552); of the 16,510 wrong axes, 13,408 lie
in the circle's own plane, i.e. the nearest equal-radius circle is a
neighbour on the same face (a hole pattern), not the other end of the hole.
No store-only variant tried here reaches a precision that would let the
display route draw every circle without drawing about one in five wrong; the
only high-precision variant (`cyl_consensus`, 90.1% for `33 37`, 98.3% for
`33 33`) answers for a fifth to a quarter of the circles. This is recorded as
a negative for unconditional sampling under ADR-0008; whether sampling may
proceed on the `cyl_consensus` subset is the owner's call (see Reading).

Measurement only: nothing under `src/` changed, so there is no Rust parity
duty, and no decoder, display, exporter, tolerance or metric moved. Dev only:
the manifest is filtered to `split == dev` and `kind == part` before any path
is built, and no held-out file was opened (ADR-0005). All 1,381 Dev parts are
on the local corpus and match the manifest's sha256 (1,381 of 1,381); these
are local counts and do not replace the owner's fitness run (ADR-0003).

## Method

Code: the branch head, measured on `main @ 17e0349` (the rebase onto
`a0efcf7` changes no file under `src/`).

**Reference (does not use the law).** A face group of the part's mesh
(`export.export_mesh_with_faces`) is a *decoded plane* when
`surface_fit.fit_plane_group` returns a `PLANE` with provenance `decoded`:
the face record's stored normal, accepted only when it agrees with the
group's fitted normal and reproduces every vertex of the group (the shipped
rule of the exact-STEP face pass). A store circle (centre `c`, radius `r`,
indexed by `curve_index.extract_store_curves`) is *owned* by that plane when
`c` lies in the plane and at least 3 distinct vertices of the group lie on
the circle (in the plane, at distance `r` from `c`), all within 1e-3 mm. A
circle whose centre and three points lie in a plane lies in that plane, so
its normal is the plane's stored normal. The reference reads the mesh and
the face record's normal; the law reads neither. 50 circles owned by two
planes whose normals disagree are left out.

**Laws (read only the part's indexed store circles and lines, so each is
available to the display route, which has no mesh).** For a circle `i`, a
*partner* is another indexed circle at centre distance 1e-3 mm to 5,000 mm
(`DEFAULT_MAX_SEPARATION_MM`) that is either equal-radius (`|dr| <= 1e-3`
mm, the `radius_tol_mm` default) or a cone pair (`atan(|dr| / d)` inside the
seed semi-angle window). These are `infer_coaxial_pairs`' predicates and
constants, evaluated per circle without its dedup by axis line and its seed
cap, which drop a circle's own pair when another pair of the same line was
found first.

* `cyl_nearest`: the axis to the nearest equal-radius partner. This is the
  issue's law and the headline, fixed before the first run.
* `coax_nearest`: the axis to the nearest partner of either kind.
* `cyl_consensus`: the `cyl_nearest` axis, only when every equal-radius
  partner's axis agrees with it within 1e-3 rad (sign folded).
* `cyl_line`: the nearest equal-radius partner joined by an indexed `33 32`
  line running parallel to the pair axis from a point of one circle to a
  point of the other (the cylinder's seam).
* `coax_coplanar`: among the 16 nearest partners, the one whose axis is
  normal to the plane holding the most of the circle's 64 nearest
  neighbour centres (any radius); ties to the nearest.

`cyl_line` and `coax_coplanar` were added after the first run showed the
coplanar-partner failure; they are post-hoc on the same Dev parts and are
reported as such.

**Success, judged independently of the law.** A law axis succeeds on an
owned circle when its angle to the reference normal is at most 1e-3 rad
(sign folded). The 1e-2 rad column shows the threshold barely matters: the
angles are near 0 or near 90 degrees. *Success share* is success over owned
circles; *precision* is success over the owned circles the variant gives an
axis to. The `ceiling` rows read the reference (diagnostic only, never a
law): an owned circle counts when ANY partner of the named kind lies on its
normal, the best any partner-picking rule could do.

## Reproduce

```sh
python scripts/triage/probe_n631_circle_orientation.py --corpus-root <dir containing corpus/> --out-dir docs/evidence/data
python scripts/triage/build_dyn816_circle_orientation.py
python scripts/triage/build_dyn816_circle_orientation.py --check
```

The probe writes the two raw CSVs (one row per Dev part; one row per owned
circle) in about 6.5 minutes on 4 cores; no part timed out or hit the 3 GiB
worker memory cap. An earlier full run (before the `export_error` column
was added) wrote a byte-identical per-circle CSV. The builder reduces them to the summary CSV and the tables
below; `--check` recomputes both from the committed CSVs without the corpus.

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSVs
(ADR-0008 rule 1). -->
<!-- dyn-816:result-table:begin (written by the builder from the CSV; do not edit) -->
`33 37` circles owned by a decoded plane: 50,166 in 843 parts.

The part owning the most, `13bb5c0c4961`, owns 5,820; the last two columns leave it out.

| Variant | Covered | Success (≤ 1e-3 rad) | ≤ 1e-2 rad | Axis in the circle's plane | Success share | Precision | Share w/o it | Precision w/o it |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `cyl_nearest` | 48,552 | 32,042 | 32,052 | 13,408 | 63.9% | 66.0% | 71.7% | 74.4% |
| `coax_nearest` | 50,158 | 40,269 | 40,323 | 8,108 | 80.3% | 80.3% | 77.7% | 77.7% |
| `cyl_consensus` | 9,991 | 9,003 | 9,003 | 884 | 17.9% | 90.1% | 19.8% | 89.9% |
| `cyl_line` | 0 | 0 | 0 | 0 | 0.0% | n/a | 0.0% | n/a |
| `coax_coplanar` | 50,158 | 37,144 | 37,174 | 10,858 | 74.0% | 74.1% | 74.7% | 74.7% |
| ceiling: some equal-radius partner on the normal | | 38,371 | | | | | | |
| ceiling: some partner of either kind on the normal | | 48,571 | | | | | | |

`33 33` circles owned by a decoded plane: 5,746 in 234 parts.

The part owning the most, `e9ca6192a285`, owns 235; the last two columns leave it out.

| Variant | Covered | Success (≤ 1e-3 rad) | ≤ 1e-2 rad | Axis in the circle's plane | Success share | Precision | Share w/o it | Precision w/o it |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `cyl_nearest` | 5,721 | 4,429 | 4,429 | 1,165 | 77.1% | 77.4% | 78.1% | 78.5% |
| `coax_nearest` | 5,746 | 3,976 | 3,976 | 1,504 | 69.2% | 69.2% | 70.6% | 70.6% |
| `cyl_consensus` | 1,542 | 1,516 | 1,516 | 26 | 26.4% | 98.3% | 27.4% | 98.3% |
| `cyl_line` | 0 | 0 | 0 | 0 | 0.0% | n/a | 0.0% | n/a |
| `coax_coplanar` | 5,746 | 4,450 | 4,450 | 959 | 77.5% | 77.5% | 77.7% | 77.7% |
| ceiling: some equal-radius partner on the normal | | 5,395 | | | | | | |
| ceiling: some partner of either kind on the normal | | 5,403 | | | | | | |

| Population | Value |
|---|---:|
| Dev parts probed | 1,381 |
| Parts probed without timeout or memory stop | 1,381 |
| Parts with a decoded plane | 1,087 |
| Decoded planes | 322,169 |
| Parts with an owned circle | 843 |
| Circles left out: two owning planes disagree | 50 |
| Indexed `33 37` circles, all Dev parts | 112,465 |
| Indexed `33 33` circles, all Dev parts | 51,274 |
| No-mesh parts / with an indexed circle / their circles | 101 / 7 / 18 |

| Variant | Axis given, all indexed Dev circles | Axis given, no-mesh circles |
|---|---:|---:|
| `cyl_nearest` | 161,263 | 18 |
| `coax_nearest` | 163,653 | 18 |
| `cyl_consensus` | 28,237 | 14 |
| `cyl_line` | 2 | 0 |
| `coax_coplanar` | 163,653 | 18 |
<!-- dyn-816:result-table:end -->

## Reading

* **The issue's law is wrong a third of the time, almost always in one
  way.** `cyl_nearest` gives a `33 37` circle an axis 48,552 times out of
  50,166 and is right on 32,042 (66.0%); 13,408 of its 16,510 wrong axes lie
  in the circle's own plane. The nearest equal-radius circle is then a
  neighbour of a hole pattern on the same face, so the "axis" is the line
  between two holes. Leaving out the part that owns the most circles
  (`13bb5c0c4961`, 5,820) moves the precision to 74.4%, not past it.
* **The information is in the store; picking it is the problem.** 48,571
  of the 50,166 owned `33 37` circles (96.8%) have some partner on their
  true normal, and 38,371 (76.5%) an equal-radius one. No picking rule tried
  here gets close: taking cone partners too (`coax_nearest`) reaches 80.3%,
  and the coplanar-neighbour vote (`coax_coplanar`) 74.0%.
* **Agreement buys precision, not coverage.** `cyl_consensus` is right on
  9,003 of the 9,991 `33 37` circles it answers (90.1%) and on 1,516 of
  1,542 `33 33` circles (98.3%), but answers only 17.9% and 26.4% of the
  owned circles. 884 of its 988 wrong `33 37` axes lie in the circle's
  plane: every equal-radius partner sits on one line through the circle in
  its own plane (a row of holes), so they agree and are all wrong.
* **Store lines do not join coaxial circles.** `cyl_line` finds a seam line
  for 2 circles in the whole Dev corpus: the indexed `33 32` lines are not
  the seams of the cylinders whose end circles are indexed.
* **The display population is tiny.** Today's 101 no-mesh Dev parts hold
  18 indexed circles in 7 parts (the same 7 files and 18 records as dyn-804).
  `cyl_nearest` gives all 18 an axis and `cyl_consensus` 14, but those parts
  have no mesh, so nothing here measures whether those axes are right.

**For #60 scope item 1.** Sampling every circle with `cyl_nearest` would
draw a wrong circle (rotated into the wrong plane) for about a third of the
plane-owned `33 37` circles on Dev. A restricted rule (sample only where
`cyl_consensus` answers, emit the centre otherwise) would be wrong about one
time in ten for `33 37` and about one in sixty for `33 33`, on Dev mesh parts that
are not the display population. Whether that is good enough to draw is a
decision for the owner, not for this measurement; this note does not change
`display.py`.

## What this does NOT show

* Anything on the no-mesh (display) parts beyond coverage: their circles
  have no reference.
* Circles not owned by a decoded plane: circles on fitted planes, on
  cylinders only, on fillets or on free-form faces were not judged. The
  reference set is biased toward hole rims on planar faces.
* Laws that read anything other than the indexed store circles and lines
  (for example a decoded surface record, or the topology links of
  `33 3X` records, which are not decoded).
* That the reference is free of error: a circle could in principle share
  its centre and radius with another circle in another plane (a sphere's
  great circles); the 50 conflicting circles were left out, and no other
  check was made.
* Held-out parts (ADR-0005), and any L1/L2/L3 or exact-STEP figure
  (ADR-0001, ADR-0006).

## Reopen criterion (ADR-0008)

Reopen when a store-only rule (or a newly decoded field, such as a `33 3X`
record's face or edge link) is proposed that gives an axis to at least as
many owned circles as `cyl_nearest` with a precision the owner accepts for
drawing; rerun the probe with it as a new variant and compare against this
CSV. Also reopen if the display population changes (a new no-mesh route that
carries circles with a mesh or a decoded plane to judge them against).

## Sources

* `docs/evidence/data/dyn-816-circle-orientation-parts.csv` (corpus run)
* `docs/evidence/data/dyn-816-circle-orientation-circles.csv` (corpus run)
* `docs/evidence/data/dyn-816-circle-orientation-summary.csv` (generated)
* `scripts/triage/probe_n631_circle_orientation.py`
* `scripts/triage/build_dyn816_circle_orientation.py`
* `src/catpart/brep/curve_index.py`, `src/catpart/brep/curves.py`,
  `src/catpart/brep/surface_fit.py` (`fit_plane_group`),
  `src/catpart/geometry/display.py`
* `docs/evidence/2026-12-13-dyn-804-n630-display-recount.md` (display
  population)
* `docs/adr/0005-split-hygiene-and-held-out-policy.md`,
  `docs/adr/0008-honest-negative-evidence-policy.md`
* Issues #911, #60
