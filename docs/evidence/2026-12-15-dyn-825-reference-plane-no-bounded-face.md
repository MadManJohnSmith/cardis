# dyn-825: the 44 reference-plane-only parts have no bounded face (2026-12-15)

Issue #807 (N-201), parent #806. A negative-evidence pack (ADR-0008).

## Question

`docs/evidence/data/reference-plane-only-parts.csv` (the 2026-11-29 census,
`scripts/triage/probe_reference_plane_only.py`) gives 44 Dev parts the
verdict `reference-plane-only`: every B-rep face they carry is an unbounded
default reference plane, so the honest L2 outcome is an empty mesh. Is that a
documented negative for each of the 44, part by part, or are some rows only
"the probe could not tell"?

## Frame

The 44 Dev rows of the census with `verdict = reference-plane-only` (filtered
to `split = dev` first; no held-out file was opened, ADR-0005). In today's
dyn-129 frame (`docs/evidence/data/dyn-129-census.csv`) they are the two part
lists of #807:

* `L2/reference-plane-only`: 39 parts, disposition `reference-plane-only`,
  L2 class `empty-mesh`;
* `L2/reference-plane-only(store-row)`: 5 parts, disposition `store-ausente`,
  L2 class `empty-geometry-store`.

All 44 fail L2 in that frame, and they are exactly the 44 rows that
`docs/evidence/data/dyn-810-p50-negative-map.csv` labels
`documented_negative = reference-plane-only` with owner #807. The builder
stops if any of these facts drifts.

## Method

`scripts/triage/build_dyn825_reference_plane_no_bounded_face.py` reads only
committed CSVs and writes
`docs/evidence/data/dyn-825-reference-plane-no-bounded-face.csv`, one row per
part with:

* the census counters: `faces`, `faces_bounded`, `faces_unbounded`,
  `faces_mixed`, `faces_unresolved`, and the two independent face-carrier
  checks of the probe, `ab_face_frames` + `ab_loop_frames` (A/B-family
  `0x5f`/`0x62` frames anywhere in the file) and `fbb_longest_run` (the
  longest stride-8 `(30|b0) 04 04 ff` face-bound run);
* today's frame: dyn-129 disposition, L2 status and class, and its
  `detector_does_not_discriminate` line;
* cross-checks: the dyn-810 label and owner, and for the 39 `empty-mesh`
  rows the dyn-822 render check (#931): float-triple runs longer than 50
  points and the manual "shape visible" verdict. dyn-822 did not cover the
  5 store rows (their L2 class is not `empty-mesh`), so those cells are empty;
* `outcome`:
  * `documented-negative`: at least one face, every face unbounded,
    `faces_bounded = faces_mixed = faces_unresolved = 0`, no A/B frame, no
    face-bound run of 3 or more;
  * `unresolved, not a documented negative`: `faces_unresolved > 0`, no
    face, or a face that is neither bounded, unbounded nor mixed (manual
    follow-up);
  * `bounded face found: reopen`: `faces_bounded > 0`, `faces_mixed > 0`, an
    A/B frame or a face-bound run of 3 or more;
* `reopen_criterion`: the ADR-0008 criterion for the row's part list (below).

The census counters are from 2026-11-29. To check they still hold, the
builder's `--remeasure` mode re-ran the probe's `measure()` with the code of
`main @ ed0c5bf` on the 44 local Dev files (all 44 sha-verified against the
manifest): 0 counters and 0 verdicts moved. That run writes nothing and is not
part of `--check`; it needs the corpus.

```sh
python scripts/triage/build_dyn825_reference_plane_no_bounded_face.py          # write the CSV and the tables below
python scripts/triage/build_dyn825_reference_plane_no_bounded_face.py --check  # compare, write nothing
PYTHONPATH=src python scripts/triage/build_dyn825_reference_plane_no_bounded_face.py \
    --remeasure --corpus-root /path/to/corpus/root
```

`tests/test_dyn825_reference_plane_no_bounded_face.py` re-derives the CSV from
the census and compares it with the committed file.

## Result

**All 44 are documented negatives; no row is flagged.** Every one of the 146
faces of the 44 parts is unbounded; the bounded, mixed and unresolved counters
are 0 on every row, and neither face-carrier check fires on any row. Of the
39 `empty-mesh` rows, dyn-822 found float-triple runs in one (`BEAM`,
498edddda534: two distinct points repeated, a fill pattern) and a shape in
none.

<!-- dyn-825:result-table:begin (written by the builder from the CSV; do not edit) -->
| part list | parts | faces | unbounded | bounded | mixed | unresolved | A/B 0x5f+0x62 frames | max FBB run | dyn-822: covered / runs > 50 / shape | documented-negative | unresolved, not a documented negative | bounded face found: reopen |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| L2/reference-plane-only | 39 | 131 | 131 | 0 | 0 | 0 | 0 | 0 | 39 / 1 / 0 | 39 | 0 | 0 |
| L2/reference-plane-only(store-row) | 5 | 15 | 15 | 0 | 0 | 0 | 0 | 0 | 0 / 0 / 0 | 5 | 0 | 0 |
| total | 44 | 146 | 146 | 0 | 0 | 0 | 0 | 0 | 39 / 1 / 0 | 44 | 0 | 0 |

| faces per part | part list | parts |
|---|---|---|
| 3 | L2/reference-plane-only | 31 |
| 3 | L2/reference-plane-only(store-row) | 5 |
| 4 | L2/reference-plane-only | 5 |
| 5 | L2/reference-plane-only | 1 |
| 6 | L2/reference-plane-only | 1 |
| 7 | L2/reference-plane-only | 1 |

Rows flagged `unresolved, not a documented negative` or `bounded face found: reopen`: none.

| part list | reopen criterion (CSV column `reopen_criterion`) |
|---|---|
| L2/reference-plane-only | new committed byte evidence of a bounded face in the part: probe_reference_plane_only.measure() at a later main gives faces_bounded>0, faces_mixed>0, an A/B 0x5f/0x62 frame or a face-bound run >=3; or a face carrier the probe does not walk is decoded with finite extent (an E5 face reached through a class-1 link #819, a parsed 0xf1 face #820); or an accepted fitness row passes the part at L2. Not a reopen: a move of the 1e6 infinity sentinel without its own ticket, or meshing the planes (that invents extent) |
| L2/reference-plane-only(store-row) | new committed byte evidence of a bounded face in the part: probe_reference_plane_only.measure() at a later main gives faces_bounded>0, faces_mixed>0, an A/B 0x5f/0x62 frame or a face-bound run >=3; or a face carrier the probe does not walk is decoded with finite extent (an E5 face reached through a class-1 link #819, a parsed 0xf1 face #820); or an accepted fitness row passes the part at L2. Not a reopen: a move of the 1e6 infinity sentinel without its own ticket, or meshing the planes (that invents extent); for this store row also: a located store (or a nested CATSeeBodyCont/CATXDocLinkCont stream the store probes do not bound, #808/#809) that carries a bounded face |
<!-- dyn-825:result-table:end -->

## What the detector does not decide

The census reads loop parameters, not intent. For the 39 rows, dyn-129 says
it cannot tell whether an unbounded face is semantically a reference plane or
a bounded surface whose trim was lost; for the 5 store rows, it inspects only
the located store body, so geometry in an unlocated nested
`CATSeeBodyCont`/`CATXDocLinkCont` stream would not be seen (#809). Both
lines are in the CSV column `detector_does_not_discriminate`. These are the
limits of the negative, not open rows: each limit is a reopen condition below.

## Reopen criterion (ADR-0008)

A row reopens only on new measured evidence, with its own ticket:

* new committed byte evidence of a bounded face in the part:
  `probe_reference_plane_only.measure()` at a later `main` gives
  `faces_bounded > 0`, `faces_mixed > 0`, an A/B `0x5f`/`0x62` frame or a
  face-bound run of 3 or more (`--remeasure` prints any such move);
* a face carrier the probe does not walk, decoded with finite extent: an E5
  face reached through a class-1 link (#819) or a parsed `0xf1` face (#820);
* an accepted fitness row that passes the part at L2;
* for the 5 store rows also: a located store, or a nested
  `CATSeeBodyCont`/`CATXDocLinkCont` stream the store probes do not bound
  (#808, #809), that carries a bounded face.

Not a reopen: moving the `1e6` infinity sentinel without its own ticket, or
meshing the reference planes (that invents extent, ADR-0009).

## What this does not change

No metric moves. L2 stays where the last accepted fitness row put it
(ADR-0001); this note only makes the 44 negatives auditable row by row. The
re-measure used the local Dev corpus (1,744 of 1,751 files present; all 1,381
CATPart files and all 44 parts here); it is not a fitness run (ADR-0003).
