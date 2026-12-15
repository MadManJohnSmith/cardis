---
sources:
  - docs/evidence/data/dyn-840-wireframe-only-detector.csv
---
# dyn-840: a wireframe-only detector (curves present, zero bounded faces) finds no new documented negative (2026-12-15)

Issue #818 (N-235), parent #813, map #798. A negative-evidence pack
(ADR-0008). `src/` is untouched; no metric moves.

**Status**: the detector is built and validated (0 hits among the 1,280 L2
passes once every committed face carrier is walked). Read with decodable
curves, it names **no** open part; read literally (any walked `33 3X`
record), it names 2 open parts whose only "curves" are undecodable
pseudo-records. None of the five parts #818 names is wireframe-only by the
face census, and of the 11 open parts whose embedded preview dyn-837 calls a
wireframe, the census proves none (their faces are A/B frames of unmeasured
extent or mixed E5 faces). The proposal to #801 (below) is to define the
class but credit no part today.

## Question

A part whose only shape is curves has no mesh to export, like a
reference-plane-only part (dyn-825). #818 asks for a detector "at least one
curve record, zero bounded faces", run on all 1,381 Dev parts, with its hits
listed among the 53 open L2 failures and among the 1,280 passes (a hit
among passes is a detector bug), and a proposal to add the class to the
documented-negative set of #801.

## Frame

* Parts: the manifest's 1,381 rows with `split = dev` and `kind = part`.
  No held-out file was opened (ADR-0005).
* L2 status: the pinned accepted fitness run
  `fitness/reports/20261212T020324Z-9a461f.json` (dyn-129's frame; still the
  last accepted row of `fitness/history.jsonl`). A part is `pass` when that
  run passes it at L2.
* Failures: dyn-810's `documented_negative` label
  (`docs/evidence/data/dyn-810-p50-negative-map.csv`): `open`,
  `reference-plane-only` (dyn-825) or `non-catpart-stub`.
* The builder stops unless the frame is 1,280 pass + 53 open + 44
  reference-plane-only + 4 non-CATPart stubs = 1,381.
* Corpus: the local Dev corpus (1,744 of 1,751 files present; all 1,381
  CATParts present and sha-verified). This is a local measurement, not a
  fitness run (ADR-0003).

## Method

`scripts/triage/build_dyn840_wireframe_only_detector.py --measure` reads
every Dev part once and writes one row per part to
`docs/evidence/data/dyn-840-wireframe-only-detector.csv`.

Curve side (`catpart.brep.curves`):

* `curve_records`: every `33 3X` record `iter_curve_records` walks over
  the whole file, split by family (`curve_32` ... `curve_38`);
* `curve_decoded`: the records that also decode under their family's
  shipped decoder (`33 32` canonical `len == 2` with `decode_line`,
  `decode_midring`, `decode_circle`, `decode_conic`). `33 36` has no
  decoder and never counts here.

Face side ("the face census"): every face carrier a committed census walks.

* the E5 face census of `scripts/triage/probe_reference_plane_only.py`
  (`measure()`, the census behind dyn-825): faces bounded / unbounded /
  mixed / unresolved, A/B `0x5f`/`0x62` frames, the longest stride-8
  face-bound (FBB) run;
* `face_gp_subrecords`: CAT3DFaceGP `0x51` and counter-table `0x50`
  sub-record openings (`[20|30] 04 04 ff ff <BGR> [51|50]`) anywhere in
  the file (`catpart.geometry.face_gp._subrecord_positions`), the face
  tessellation the bag-rep (`bagrep-face-gp-meshed`) and compact see-body
  (`seebody-compact-face-gp-meshed`) routes mesh.

`face_evidence` is `bounded` (a bounded or mixed E5 face, a face-GP
sub-record, or an FBB run of 3 or more), `undecided` (none of those, but an
unresolved E5 face or an A/B face/loop frame, whose extent the census does
not measure), `unbounded-only` (E5 faces, all unbounded: reference planes)
or `none`. "Zero bounded faces" means `unbounded-only` or `none`.

Readings (one CSV column each):

* `hit_e5_ab_fbb`: a curve record and zero bounded faces, face-GP left out
  (the #807 face census alone);
* `hit_literal`: a curve record and zero bounded faces (#818's wording);
* `hit_decoded`: a decodable curve record and zero bounded faces;
* `candidate_if_ab_unbounded`: a decodable curve record, faces `undecided`
  only through A/B frames (what `hit_decoded` would add if every A/B face
  were unbounded).

Cross-checks carried per row: `l2_face_gp_route`, the face-GP route
warning the pinned run records for the part, and `dyn837_preview_shows`,
dyn-837's manual verdict on the part's embedded preview image (#925; the
72 `empty-mesh` parts only, `docs/evidence/data/dyn-837-empty-mesh-previews.csv`).
The preview is a picture of the part as CATIA last drew it: it says what a
viewer saw, not which bytes carry it.

```sh
PYTHONPATH=src python scripts/triage/build_dyn840_wireframe_only_detector.py \
    --measure --corpus-root /path/to/corpus/root --jobs 4   # needs the corpus
python scripts/triage/build_dyn840_wireframe_only_detector.py          # re-derive CSV columns + tables
python scripts/triage/build_dyn840_wireframe_only_detector.py --check  # compare, write nothing
```

The default and `--check` modes read committed files only;
`tests/test_dyn840_wireframe_only_detector.py` re-derives the CSV and the
tables and pins the rules on synthetic rows and buffers.

## Result

<!-- dyn-840:result-table:begin (written by the builder from the CSV; do not edit) -->
| population | parts | curves_present | decoded_curves_present | zero_bounded_faces | hit_e5_ab_fbb | hit_literal | hit_decoded | candidate_if_ab_unbounded |
|---|---|---|---|---|---|---|---|---|
| pass | 1280 | 1246 | 1229 | 0 | 17 | 0 | 0 | 19 |
| open | 53 | 16 | 7 | 20 | 2 | 2 | 0 | 6 |
| reference-plane-only | 44 | 14 | 1 | 44 | 14 | 14 | 1 | 0 |
| non-catpart-stub | 4 | 0 | 0 | 4 | 0 | 0 | 0 | 0 |
| total | 1381 | 1276 | 1237 | 68 | 33 | 16 | 1 | 25 |

| population | bounded | undecided | unbounded-only | none |
|---|---|---|---|---|
| pass | 1259 | 21 | 0 | 0 |
| open | 16 | 17 | 0 | 20 |
| reference-plane-only | 0 | 0 | 44 | 0 |
| non-catpart-stub | 0 | 0 | 0 | 4 |

Passes hit by `hit_literal`: none.

| sha12 | name | curve_records | face_gp_subrecords | l2_face_gp_route |
|---|---|---|---|---|
| 18a5e736be72 | Ehi_BundleSegment3_2 | 6 | 3 | seebody-compact-face-gp-meshed |
| 43405f84effa | CAAMaiToolEditionCustomization | 6 | 17 | bagrep-face-gp-meshed |
| 4a3f8ef2bd1f | Crankshaft | 49 | 122 | seebody-compact-face-gp-meshed |
| 505a36f64a44 | Ehi_Support2 | 128 | 45 | seebody-compact-face-gp-meshed |
| 5122a961966c | Ehi_BundleSegment4_2 | 6 | 15 | seebody-compact-face-gp-meshed |
| 57b5c1dd0c31 | Ehi_FConnector | 45 | 16 | seebody-compact-face-gp-meshed |
| 6523a7144def | Ehi_clamp1 | 92 | 27 | seebody-compact-face-gp-meshed |
| 822815ea745e | Ehi_Support1 | 68 | 25 | seebody-compact-face-gp-meshed |
| 9c14d692c9e1 | CAAMaiUserToolDatabaseCustomization | 6 | 17 | bagrep-face-gp-meshed |
| ad895d409c73 | Ehi_BundleSegment1_2 | 6 | 5 | seebody-compact-face-gp-meshed |
| b0b76dc355b2 | Ehi_Equipment | 127 | 54 | seebody-compact-face-gp-meshed |
| b4e58796023f | Ehi_BundleSegment1_1 | 6 | 7 | seebody-compact-face-gp-meshed |
| cc8288bcdba7 | Ehi_BundleSegment2_2 | 6 | 3 | seebody-compact-face-gp-meshed |
| d8c1bbc27d9f | Ehi_Structure | 207 | 55 | seebody-compact-face-gp-meshed |
| ea2c21b75376 | Ehi_MConnector | 57 | 22 | seebody-compact-face-gp-meshed |
| eaccbb5627f6 | SimpleCrank | 81 | 22 | seebody-compact-face-gp-meshed |
| fec863960e43 | Ehi_EConnector | 45 | 16 | seebody-compact-face-gp-meshed |

| dyn-837 preview | open | reference-plane-only |
|---|---|---|
| blank | 8 | 3 |
| no-preview | 3 | 1 |
| reference-only | 2 | 12 |
| shaded | 9 | 0 |
| wireframe | 11 | 23 |

| sha12 | name | population | curve records (family:count) | decoded | face carriers | face_evidence | dyn-837 preview | literal / decoded / if A/B unbounded |
|---|---|---|---|---|---|---|---|---|
| 05fe6c233d50 | CAAV5V6ExtCombinedCurve | open | 36:3 | 0 | ab_face_frames=3 ab_loop_frames=3 | undecided | wireframe | no / no / no |
| 258b2f1b47a8 | piston_wireframe | open | 36:2 | 0 | faces_unbounded=3 faces_mixed=1 | bounded | wireframe | no / no / no |
| 8b4ff4016014 | rod_wireframe | open | 36:3 | 0 | faces_unbounded=3 faces_mixed=2 | bounded | wireframe | no / no / no |
| 94c525cd7c08 | CAAAxisSystemBRep | open | - | 0 | faces_bounded=3 faces_unbounded=5 | bounded | no-preview | no / no / no |
| d6aa6e71a25e | curva_ejemplo | open | - | 0 | ab_face_frames=10 ab_loop_frames=10 | undecided | no-preview | no / no / no |
| 24173b9c1a4a | sheet | open | 33:1 | 0 | - | none | - | yes / no / no |
| 2e1684b0e046 | CAAGsiCreateJoinSurface | open | - | 0 | - | none | wireframe | no / no / no |
| 4e8feabe34c9 | WT15x54 | open | 36:10 37:2 | 2 | ab_face_frames=4 ab_loop_frames=4 | undecided | wireframe | no / no / yes |
| 550e4e2673be | 511.000_NOTE A | open | 36:48 | 0 | ab_face_frames=3 ab_loop_frames=3 | undecided | wireframe | no / no / no |
| 65564a9bbcaf | WT18x179.5 | open | 36:10 37:2 | 2 | ab_face_frames=4 ab_loop_frames=4 | undecided | wireframe | no / no / yes |
| 853788c3cb1f | WT15x54 | open | 36:10 37:2 | 2 | ab_face_frames=4 ab_loop_frames=4 | undecided | wireframe | no / no / yes |
| 9fa8cb5a11b7 | WT18x179.5 | open | 36:10 37:2 | 2 | ab_face_frames=4 ab_loop_frames=4 | undecided | wireframe | no / no / yes |
| be3ff6914600 | WT15x54 | open | 36:10 37:2 | 2 | ab_face_frames=4 ab_loop_frames=4 | undecided | wireframe | no / no / yes |
| e0bacb7ff69e | CAAMaiToolPathCustomization | open | 33:6 | 0 | - | none | - | yes / no / no |
| e1cef8ab71c5 | C10x15.3 | open | 36:11 37:4 | 4 | ab_face_frames=4 ab_loop_frames=4 | undecided | wireframe | no / no / yes |
<!-- dyn-840:result-table:end -->

Tables in order: hits by population; face evidence by population; the
passes `hit_literal` fires on; the passes the #807 face census alone
(`hit_e5_ab_fbb`) fires on; dyn-837's preview verdict by population; the
five named parts, then every open part any reading names or whose preview
dyn-837 calls a wireframe.

1. **The #807 face census alone is not enough.** Without the face-GP
   carrier the detector fires on 17 passes. Every one of them meshes through
   a face-GP route (15 `seebody-compact-face-gp-meshed`, 2
   `bagrep-face-gp-meshed` in the pinned run) and carries face-GP
   sub-records, so the census was blind to their faces, not the detector
   wrong about their shape. With the face-GP carrier, `hit_literal` and
   `hit_decoded` fire on 0 passes, which meets #818's validation bar.
2. **Literal reading: 2 open hits, both pseudo-curves.** `sheet`
   (24173b9c1a4a) and `CAAMaiToolPathCustomization` (e0bacb7ff69e) carry no
   face carrier at all and only `33 33` records with a 1-byte payload, which
   no decoder accepts (`curve_decoded = 0`). The six records of
   e0bacb7ff69e sit at the same byte offsets as the six in its passing
   sibling `CAAMaiToolEditionCustomization` (43405f84effa), which meshes
   through `bagrep-face-gp-meshed`: they are bytes of the shared CAA
   resource template, not curves of the part. Both rows are CB0001-catalog
   `store-ausente` parts owned by #810.
3. **Decoded reading: 0 open hits.** No open part has a decodable curve and
   zero bounded faces.
4. **The five named parts are not wireframe-only by the census.**
   `piston_wireframe` and `rod_wireframe` carry mixed E5 faces (finite and
   sentinel loop parameters), `CAAAxisSystemBRep` 3 bounded E5 faces, and
   `CAAV5V6ExtCombinedCurve` and `curva_ejemplo` A/B face frames of
   unmeasured extent. None has a decodable curve record; their `33 36`
   records are the 2-byte form that also occurs in reference-plane-only
   parts.
5. **Six open structural profiles are candidates, not hits.** The `WT*` /
   `C10x15.3` rows (#50's wireframe stores) carry decodable `33 37` circles
   and 4 A/B face + 4 loop frames. They would be hits if those A/B faces were
   unbounded; but the same shortcut would also fire on 19 passes, so "A/B
   frame = unbounded" is not a valid rule and the 6 stay undecided.
6. **Overlap with reference-plane-only: 14 rows.** The literal reading fires
   on 14 of the 44 dyn-825 parts (among them `driver_wireframe`,
   `fix_wireframe`, `CAACombinedCurve` and `CAAExtendedCombinedCurve`). They
   are documented negatives already: a wireframe part whose only faces are
   the three reference planes is credited today as reference-plane-only.

7. **The visual oracle sees wireframes the byte census cannot confirm.**
   dyn-837 calls the preview of 11 open parts a wireframe. The detector
   names none of them: 8 are `undecided` (A/B face frames), 2 are `bounded`
   (the mixed E5 faces of `piston_wireframe` and `rod_wireframe`), and
   `CAAGsiCreateJoinSurface` has no face carrier but no curve record
   either. So the class is real in pictures (and 23 of dyn-825's parts show
   a wireframe preview too), but the bytes measured here do not yet prove a
   single open member. In the other direction, 3 open parts whose preview
   is `shaded` read `none`: a face carrier the census does not walk.

## What the detector does not decide

* The curve walker does not discriminate store sections or roles (the
  `catpart.brep.curves` honesty line): a walked `33 3X` record is not proof
  of a curve, which is why the decodable reading exists. Even a decodable
  record is not proof of a 3D wireframe element (a circle record may belong
  to a sketch or an annotation).
* The face census cannot measure the extent of an A/B face (`0x5f`) or of an
  unresolved E5 face; such parts are `undecided`, never hits.
* A face carrier no committed census walks (an E5 face reached only through
  a class-1 link #819, a `0xf1` face #820, a payload in an unlocated store
  #808/#809) is invisible here; a part can hold one and still read `none`
  (finding 7 measures 3 such parts with a shaded preview).
* A mixed E5 face (finite and sentinel loop parameters) is counted as
  bounded; whether the wireframe parts' mixed faces are sketch supports or
  trimmed surfaces is not decided.

## Proposal for #801 (owner decision)

Add a documented-negative disposition `wireframe-only` to the set #801
credits, defined from this CSV and never from a hard-coded list:

* member: `population = open` and `hit_decoded = yes` (a decodable curve
  record, no bounded, mixed, unresolved, A/B, FBB or face-GP face);
* precedence: `reference-plane-only` first, so the 14 overlap rows keep
  their current label and nothing is credited twice;
* not members: `hit_literal`-only rows (pseudo-curves, finding 2) and
  `candidate_if_ab_unbounded` rows (finding 5).

dyn-837's previews (finding 7) say the class has real members among the
open parts; the bytes do not prove one yet. Membership today is **0**, so the adjusted L2 of #801 stays 1,328/1,381
and its "Done when" figures do not change. Adding the empty class now only
fixes the rule; it credits a part only after a new committed census moves a
row (below). The alternative is to leave #801's set as it is until a member
exists. Either way, no metric moves here.

## Reopen criterion (ADR-0008)

A row reopens with its own ticket on new measured evidence:

* an A/B-dialect counterpart of `classify_face` that measures the extent of
  `0x5f` faces: any of the 6 candidates (or `CAAV5V6ExtCombinedCurve`,
  `curva_ejemplo`) whose A/B faces all measure unbounded becomes a
  `hit_decoded` row; re-run `--measure` and re-check the 0-pass bar;
* a reading of the mixed E5 faces of `piston_wireframe` / `rod_wireframe`
  that shows them unbounded in extent (a support plane, not a surface);
* a decoder for the `33 36` family, or a curve carrier the walker does not
  read (an E5 curve record, the stage-13 `05 08 01` / `03 02 01` profile
  tables), that gives an open part a decodable curve;
* a face carrier the census does not walk (#819, #820, #808/#809) decoded
  in a part, which can turn `none` into `bounded`;
* an accepted fitness row that passes a part at L2.

Not a reopen: counting `33 36` or 1-byte `33 33` records as curves, or
reading A/B frames as unbounded wholesale (both measured above to be
unsafe).

## What this does not change

No metric moves (ADR-0001). The pinned L2 frame stays 1,280/1,381 raw and
#801's adjusted 1,328/1,381 is not touched. The measurement used the local
Dev corpus, not a fitness run (ADR-0003).
