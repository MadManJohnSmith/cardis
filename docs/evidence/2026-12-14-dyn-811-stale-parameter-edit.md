# dyn-811: does a stale parameter survive our own reader? (N-531) (2026-12-14)

Issue #893 (prep for #86).

## Question

#86 asks whether CATIA V5 accepts a part whose stored geometry and
tessellation are stale relative to its parameters, and regenerates it on
update, or rejects or flags it.  This note asks the same question of our own
reader first: if one byte of a parameter value is changed in a copy of a Dev
part, at a dyn-14 value site
(`docs/evidence/2026-12-06-spec-tree-forensics.md`, the `e6` float64 after
an `fe`-framed parameter name, `src/catpart/parametric/spec_tree.py`
`scan_spec_tree`), does the copy still pass L1 and L2, does the reader
report the new value, and which of our checks flag that the stored geometry
no longer matches the parameter?

## Method and reproduce

A scratch writer (`scripts/triage/n531_stale_parameter_edit.py`), built on
the pattern of N-530 (`scripts/triage/n530_rename_integrity_fields.py`), not
a product change: no file under `src/` changes, every edited copy is written
to a temporary directory, measured and deleted, and nothing is written to
the corpus directory.

Cohort (deterministic).  Manifest rows are filtered to `split == dev` and
`kind == part` before any path is built (no held-out file is opened,
ADR-0005).  Rows are grouped by release (`detected_version` prefix,
`unknown` without a marker), ordered by sha256 inside a group, and taken
round-robin over the groups in release order (R15 first, `unknown` last),
testing the next row of a group until one is eligible, until 10 are chosen.
A part is eligible when:

- `src/catpart/patch.py` (`list_editable_slots`, the shipped write
  primitive) lists a `parameter_f64` slot whose name has a material bbox
  relation in the dyn-21 oracle (`radius`, `diameter` or `extent`,
  `scripts/triage/spec_tree_value_oracle.py` `dimensional_relation`): a
  dimension the solid depends on, so changing it makes the stored geometry
  stale.  The edited site is the first such slot by offset;
- the original is an L1 clean parse and an L2 pass
  (`src/catpart/fitness/runner.py`, `_classify_file` and `_measure_l2`),
  and the site's value fits its dyn-21 bound on the original's own mesh,
  so any flag on a copy is caused by the edit.

Only parts from R15, R16, R17 and `unknown` are eligible: every row of R16
and R18 to R32 was tested and none from R18 on has a material slot
(selection CSV, `no_material_slot`).  No tested row failed the L1, L2 or
bound rule.

Edit.  Each copy changes exactly one byte: byte 6 of the 8-byte
little-endian payload, whose high nibble is the low four bits of the
float64 exponent.  Changing that nibble multiplies the value by a power of
two and touches nothing else.  Two copies per part:

- `double`: exponent + 1, the value x 2 (a realistic design edit);
- `max`: the nibble set to 15, the largest factor this byte can give
  (x 1,024 to x 32,768 here, column `factor` of the raw CSV), kept below
  the dyn-14 plausibility ceiling of 1e7.

The copy is produced by `apply_patches` (`src/catpart/patch.py`), which
re-verifies the patched buffer, and checked byte for byte against the
one-byte edit (`bytes_changed`).

Checks per copy: the patch primitive's verification; the L1 class; the L2
status; whether `scan_spec_tree` and `catpart-describe` report the new value
while every other spec-tree item reads as before (`value_read`); which
`catpart-inspect` report keys differ from the original's; whether the
round-trip writer's plan coverage (`src/catpart/rewrite.py`,
`plan_rewrite`) changed; whether the exported L2 PLY is byte-identical to
the original's (`ply_identical`: the tessellation was not regenerated);
the dyn-21 bound check of the new value on the copy's own mesh
(`check_value`, column `bound` is that bound); the dyn-14 naive suffix rule
(`strict_check`); and the dyn-21 revision-pair verdict of the pair
(original, copy) (`_pair_verdict`).

```sh
python3 -I scripts/triage/n531_stale_parameter_edit.py --corpus-root <dir containing corpus/>
python scripts/triage/build_dyn811_stale_parameter_edit.py
python scripts/triage/build_dyn811_stale_parameter_edit.py --check
```

The corpus script writes the two raw CSVs (one row per edited copy; one row
per release for the selection); the builder reduces the first to the tables
below and `--check` recomputes them from the committed raw CSV without the
corpus.  Two runs on the local Dev corpus (1,381/1,381 parts present) wrote
byte-identical raw CSVs.

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1).  A negative result is a result: state it. -->
<!-- dyn-811:result-table:begin (written by the builder from the CSV; do not edit) -->
| sha12 | release | param_name | variant | old_value | new_value | bytes_changed | l1 | l2 | value_read | ply_identical | bound | pair_verdict | flagged_by |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2ae2751fc4ed | V5R15 | Prism_EndLimit_Length | double | 78.0 | 156.0 | 1 | clean | pass | yes | yes | 107 | inert | bound strict |
| 2ae2751fc4ed | V5R15 | Prism_EndLimit_Length | max | 78.0 | 79872.0 | 1 | clean | pass | yes | yes | 107 | inert | bound strict |
| 96efc97f39dc | V5R16 | BIWHoleDiameter | double | 25.0 | 50.0 | 1 | clean | pass | yes | yes | 380 | inert | strict |
| 96efc97f39dc | V5R16 | BIWHoleDiameter | max | 25.0 | 102400.0 | 1 | clean | pass | yes | yes | 380 | inert | bound strict |
| 5445c9f48221 | V5R17 | Prism_EndLimit_Length | double | 8.0 | 16.0 | 1 | clean | pass | yes | yes | 43 | inert | - |
| 5445c9f48221 | V5R17 | Prism_EndLimit_Length | max | 8.0 | 65536.0 | 1 | clean | pass | yes | yes | 43 | inert | bound strict |
| 002e03ea0325 | unknown | Prism_EndLimit_Length | double | 20.0 | 40.0 | 1 | clean | pass | yes | yes | 120 | inert | - |
| 002e03ea0325 | unknown | Prism_EndLimit_Length | max | 20.0 | 81920.0 | 1 | clean | pass | yes | yes | 120 | inert | bound strict |
| 877dd2368da2 | V5R15 | EdgeFillet_Radius | double | 5.0 | 10.0 | 1 | clean | pass | yes | yes | 10 | inert | - |
| 877dd2368da2 | V5R15 | EdgeFillet_Radius | max | 5.0 | 81920.0 | 1 | clean | pass | yes | yes | 10 | inert | bound strict |
| e36d6fb91705 | V5R16 | EdgeFillet_Radius | double | 2.0 | 4.0 | 1 | clean | pass | yes | yes | 19.5 | inert | - |
| e36d6fb91705 | V5R16 | EdgeFillet_Radius | max | 2.0 | 65536.0 | 1 | clean | pass | yes | yes | 19.5 | inert | bound strict |
| a60156f7d34e | V5R17 | BIWHoleDiameter | double | 29.0 | 58.0 | 1 | clean | pass | yes | yes | 461.95343 | inert | strict |
| a60156f7d34e | V5R17 | BIWHoleDiameter | max | 29.0 | 118784.0 | 1 | clean | pass | yes | yes | 461.95343 | inert | bound strict |
| 022523b419c2 | unknown | Prism_EndLimit_Length | double | 20.0 | 40.0 | 1 | clean | pass | yes | yes | 60 | inert | - |
| 022523b419c2 | unknown | Prism_EndLimit_Length | max | 20.0 | 81920.0 | 1 | clean | pass | yes | yes | 60 | inert | bound strict |
| c2245d3ad7e7 | V5R15 | Prism_EndLimit_Length | double | 2.0 | 4.0 | 1 | clean | pass | yes | yes | 114 | inert | - |
| c2245d3ad7e7 | V5R15 | Prism_EndLimit_Length | max | 2.0 | 65536.0 | 1 | clean | pass | yes | yes | 114 | inert | bound strict |
| b3e2cdae8932 | V5R17 | Prism_EndLimit_Length | double | 8.0 | 16.0 | 1 | clean | pass | yes | yes | 43 | inert | - |
| b3e2cdae8932 | V5R17 | Prism_EndLimit_Length | max | 8.0 | 65536.0 | 1 | clean | pass | yes | yes | 43 | inert | bound strict |

Copies flagged per check:

| check | double | max | all |
|---|---|---|---|
| patch | 0/10 | 0/10 | 0/20 |
| L1 | 0/10 | 0/10 | 0/20 |
| L2 | 0/10 | 0/10 | 0/20 |
| inspect | 0/10 | 0/10 | 0/20 |
| plan | 0/10 | 0/10 | 0/20 |
| bound | 1/10 | 10/10 | 11/20 |
| strict | 3/10 | 10/10 | 13/20 |
| pair | 0/10 | 0/10 | 0/20 |
<!-- dyn-811:result-table:end -->

`flagged_by` lists the checks whose result on the copy differs from the
original's pass (see the builder's docstring); `-` means no check flags it.

**The stale copy survives our reader on 20/20 copies.**  Every copy differs
from its original in one byte, the patch primitive verifies it, it is an
L1 clean parse and an L2 pass, `scan_spec_tree` and `catpart-describe`
report the new value and nothing else, and no `catpart-inspect` key and no
round-trip plan changes.  The exported tessellation is byte-identical to the
original's on 20/20 copies: the reader shows the old solid next to the new
parameter, and nothing in L1 or L2 compares the two.

- **The only check that flags staleness is a plausibility bound, and only
  when the edit is large.**  The dyn-21 bound check (new value against the
  copy's own mesh box) flags 10/10 `max` copies but 1/10 `double` copies
  (`2ae2751fc4ed`, 156 against a bound of 107); the dyn-14 naive rule flags
  10/10 `max` and 3/10 `double`.  A doubled dimension that still fits
  inside the part's box is invisible to every check.
- **The revision-pair check reads staleness as "not a driver".**  The dyn-21
  pair verdict of (original, copy) is `inert` on 20/20 copies, the verdict
  dyn-21 uses for a material value whose change leaves the mesh unchanged
  ("not a shape driver").  The pair check therefore cannot tell a stale
  file from a parameter that does not drive the shape.
- **L1 and L2 cannot flag it by construction.**  L1 checks container
  invariants (header, trailer, tail chain, kind) and L2 checks the exported
  mesh (non-empty, manifold, finite box, no degenerate triangles); neither
  reads a parameter value, and a value site is not covered by any length,
  offset or checksum field the reader checks.

### The open question for CATIA, restated (#86)

Our reader accepts a part whose parameter and stored geometry disagree, so
its acceptance says nothing about CATIA's.  The question #86 must answer in
a CATIA V5 session (#82) is, for these 20 copies (10 parts, two edits each,
one byte changed at the dyn-14 value site of the parameter named in the
table; the file offset is `byte_offset` in the raw CSV):

1. Does CATIA open the copy at all, or report it as damaged?  Our reader
   finds no length, offset or checksum field over the value site; an
   undocumented integrity field would make CATIA reject it.
2. If it opens, does it show the stored (old) solid with the new parameter,
   and does it mark the part as needing an update?
3. On Update, does it regenerate the solid from the new value, and does the
   result match the same edit made in CATIA (the acceptance of #86)?  If the
   solid does not change, the `e6` site is a stored copy and not the value
   CATIA drives from: the dyn-14 association is a candidate law (dyn-14
   §3), and dyn-21 found no Dev revision pair in which a material parameter
   changed (O-08, `revision_drivers` 0 in
   `docs/evidence/data/spec-tree-oracle-summary.csv`), so the corpus holds
   no example of a material parameter change and its regenerated geometry.

## What this does NOT show

- Anything about CATIA V5: no CATIA session was used.  #86 and its CATIA
  session (#82) remain the only way to answer the question.
- That the `e6` site is the value CATIA regenerates from.  The association
  of the site with the parameter is the dyn-14 candidate law; the edited
  byte is the one our reader reports, not necessarily the one CATIA reads.
- That no other stored copy of the value exists.  Only the first material
  slot per part was edited; another copy of the same value elsewhere in the
  file (a formula, a constraint, a cached result) was not searched for, and
  a second, unchanged copy would itself be a staleness signal CATIA may use.
- The rest of the Dev corpus.  The cohort is 10 parts from R15, R16, R17 and
  `unknown`; no part from R18 on has an editable material slot, so newer
  releases were not edited.  Non-material sites (angles, offsets, camera
  values) and products were not edited.
- Edits other than a power-of-two factor on one byte: a sign change, a
  mantissa-only change or a multi-byte value were not measured.
- No L1/L2/L3 scalar moves (ADR-0001); this is not a fitness row and does
  not replace the owner's fitness run (ADR-0003).

## Reopen criterion (ADR-0008)

Reopen when a CATIA V5 session (#82, #86) opens or rejects one of these
copies: rejection means an integrity field our reader does not check
exists over the value site; regeneration to the new value means a
staleness check against regenerated geometry becomes possible.  Also reopen
if a check lands that compares a decoded parameter with the decoded B-rep
or tessellation (it would be the first check able to flag a `double`
copy), or if a second stored copy of a parameter value is documented
(rerun the corpus script editing one copy only).

## Sources

- `docs/evidence/data/dyn-811-stale-parameter-edit.csv` (generated)
- `docs/evidence/data/dyn-811-stale-parameter-edit-raw.csv` (corpus run)
- `docs/evidence/data/dyn-811-stale-parameter-selection-raw.csv` (corpus run)
- `scripts/triage/build_dyn811_stale_parameter_edit.py`
- `scripts/triage/n531_stale_parameter_edit.py`
- `scripts/triage/n530_rename_integrity_fields.py` (pattern)
- `scripts/triage/spec_tree_value_oracle.py` (dyn-21 checks)
- `docs/evidence/2026-12-06-spec-tree-forensics.md` (dyn-14)
- `docs/evidence/2026-12-07-spec-tree-value-oracle.md` (dyn-21)
- `docs/evidence/data/spec-tree-oracle-summary.csv`
- `src/catpart/patch.py`, `src/catpart/fitness/runner.py`,
  `src/catpart/fitness/invariants.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issues #893, #86
