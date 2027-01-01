---
sources:
  - docs/evidence/data/dyn-953-rule3-shell-followup.csv
---
# dyn-953: six dyn-942 parts already pass Rule 3; one dyn-941 part waits on #1736 (2027-01-01)

Issue [#798](https://github.com/MadManJohnSmith/cardis/issues/798). It follows
[dyn-942](2026-12-31-dyn-942-n480-no-mesh-census.md) and
[dyn-941](2026-12-31-dyn-941-no-closed-shell-census.md). No change in `src/`,
the emitter, the validator or a tolerance.

## Question

Why do six parts of dyn-942 fail the Rule 3 volume test, and why are the four
parts of dyn-941 that store a solid refused as `no-closed-shell`?

## Method

`scripts/triage/build_dyn953_rule3_shell_followup.py build` runs the official
runner (`exact_step_corpus_run.py`) and the emitter on each part, on `main` at
`dfbbf360`, and on `c7697f19d643` also on the branch of PR
[#1736](https://github.com/MadManJohnSmith/cardis/pull/1736) at `360f01a6`.
`--check` needs no part.

## Result

| Part | Cohort | Outcome at `dfbbf360` | Cause |
|---|---|---|---|
| `1d1dfa2ab283` | dyn-942 | `exact_ok` | none: false failure |
| `24173b9c1a4a` | dyn-942 | `exact_ok` | none: false failure |
| `5983e0b638d3` | dyn-942 | `exact_ok` | none: false failure |
| `c807a7adb074` | dyn-942 | `exact_ok` | none: false failure |
| `f826165a255c` | dyn-942 | `exact_ok` | none: false failure |
| `fb489a7efbfd` | dyn-942 | `exact_ok` | none: false failure |
| `c7697f19d643` | dyn-941 | refused | spline records not read; #1736 reads them |
| `f2096cf22029` | dyn-941 | not exact | offset of a B-spline surface |
| `f3bf7fb88aa3` | dyn-941 | refused | the stored mesh is flat |
| `4e6b486b9e25` | dyn-941 | refused | the stored mesh is open |

### The Rule 3 failures were a measurement error

dyn-942 took the verdict of `exact_step_emitter.py --validate`. That path calls
the validator without the chord tolerance that the export declares, so a curved
solid is held to the flat default. The official runner passes the declared
value, and each of the six is inside it (`rel_volume_err` and `volume_tol_rel`
in the CSV). The difference in volume is the faceting of the stored mesh:
`1d1dfa2ab283` is a cylinder, and its error is the one of a prism with 24 [derived: 2 * 12] sides
[derived: (2*pi/24) / sin(2*pi/24) - 1]. The dyn-939 full Dev run already
counts all six `exact_ok`.

The emitter's `--validate` is unchanged here, and `START.md` still lists it for
one part: it can report a failure that the metric does not have.

### The stored solids

- `c7697f19d643`: the edges of its stored solid name seven [derived: distinct
  ids asked for and absent] surface records that the reader on `main` does not
  return. They are B-spline records (framed class `0x34`). The reader of #1736
  returns all of them, and the part is then `exact_ok` with no other change.
  This is a gain of #1736, not of this note; it was not in its count. The
  manifest bytes are at commit `423aae4` of the source repository; its current
  head has other bytes.
- `f2096cf22029`: the stored faces include offsets of B-spline surfaces
  (`surface-0xd7`). The reader offsets planes and other simple surfaces only.
  Rule 1 does not admit an offset surface, and an offset of a B-spline is in
  general not a B-spline, so writing one would take a fit under the name of
  decoded data. Left refused. #1736 does not change it. The emitter runs near
  the 300 [derived: 5 * 60] s part limit, and under load the runner ends in a timeout.
- `f3bf7fb88aa3`: every vertex of the stored mesh has the same height
  (`mesh_z_extent_mm` is zero), so the mesh encloses nothing for Rule 3 to
  compare a solid with.
- `4e6b486b9e25`: the stored mesh has open edges, and its sheets do not close.
  Rule 3 needs the volume of a closed mesh.

## Gains and losses

None on `main`: no product code changed, so no A/B was run. The dyn-939 run has
1,028 exact Dev parts [derived: rows of dyn939-dev-parts.csv with status
exact_ok], of which 509 [derived: of those, in the local partial corpus] are
available here and 519 [derived: 1028 - 509] are not.

## What this does NOT show

* `c7697f19d643` was measured on the head of an open PR, not on `main`.
* It does not say that no rule could ever admit an offset surface; that is a
  change of the preregistered metric (ADR-0006).
* The four dyn-941 parts were not checked in CATIA.
* Held-out parts were not opened.

## Reopen criterion (ADR-0008)

`f2096cf22029`: an exact B-spline form of its offset faces is found in the file,
or the metric admits offset surfaces. `f3bf7fb88aa3` and `4e6b486b9e25`: the
reader finds a closed mesh in the file.

## Sources

- `docs/evidence/data/dyn-953-rule3-shell-followup.csv`
- `scripts/triage/build_dyn953_rule3_shell_followup.py`
- `docs/evidence/data/dyn939-dev-parts.csv`
- `docs/adr/0006-preregistered-occt-exact-step-metric.md`
