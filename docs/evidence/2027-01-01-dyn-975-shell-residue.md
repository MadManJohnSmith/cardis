---
sources:
  - docs/evidence/data/dyn-975-residue.csv
  - docs/evidence/data/dyn-975-shell-lumps.csv
  - docs/evidence/data/ab-dbb4759-00b50ee-dyn975-border-lines.csv
---
# dyn-975: the shell residue with a stored solid, and two invalid B-reps (2027-01-01)

Issue [#798](https://github.com/MadManJohnSmith/cardis/issues/798). It follows
[dyn-941](2026-12-31-dyn-941-no-closed-shell-census.md) and
[dyn-953](2027-01-01-dyn-953-rule3-shell-followup.md). No tolerance, validator or
stored-solid reader changed.

## Question

Which Dev parts refused as `no-closed-shell` still store a solid, and why is each
not exact? Why did the two parts at offsets 1306 and 1331 of the census give no
row? Why do `07d3c70bcaa6` and `d665cd12f7be` give an invalid B-rep?

## Method

The official runner on `main` `e814a16d` over the parts of the dyn-939
`no-closed-shell` cohort that it finds locally, then the lump count of dyn-941 on
those still refused for a shell (`dyn-975-shell-lumps.csv`).
`f2096cf22029` was outside that cohort (a timeout in dyn-939) and was run with
the part limit raised.

## Result

<!-- dyn-975:result-table:begin (written by the builder from the CSV; do not edit) -->
| part | group | before | now |
|---|---|---|---|
| `c7697f19d643` | stored-solid | no-closed-shell | exact_ok |
| `4e6b486b9e25` | stored-solid | no-closed-shell | no-closed-shell |
| `f3bf7fb88aa3` | stored-solid | no-closed-shell | open-sheet-not-solid |
| `f2096cf22029` | stored-solid | timeout | no-closed-shell |
| `07d3c70bcaa6` | invalid-brep | validation_failed | exact_ok |
| `d665cd12f7be` | invalid-brep | validation_failed | exact_ok |
| `ef61cfc2c32c` | no-row | no row | validation_failed |
| `f4a5df2adceb` | no-row | no row | validation_failed |

| A/B change | parts |
|---|---|
| gained | 2 |
| same | 52 |
<!-- dyn-975:result-table:end -->

### Stored solids

The reason and the measure of each part are in `dyn-975-residue.csv`.

* `4e6b486b9e25`: a mesh vertex that no triangle uses lies off every surface of
  the store that was read. Rule 3 measures every vertex, so no solid built on
  those surfaces can pass it.
* `f3bf7fb88aa3`: the mesh is flat, and many of its vertices are on no face of
  any stored body, so no choice of bodies passes the vertex distance of Rule 3.
* `f2096cf22029`: the stored road stops at an offset of a B-spline surface, which
  Rule 1 does not admit; the mesh road ends with no closed shell.

### The invalid B-reps

Two edges of each part lie between a cylinder and a decoded patch. A patch is
measured along its normal, so a point that slid sideways past the border of the
patch measured as on it. The written curves left the patch, crossed on a thin
face, and OCCT refused the wire.

A first version replaced such an edge at once. Its review
([the review of its pull request](https://github.com/MadManJohnSmith/cardis/pull/1823)) found that 14
parts kept `exact_ok` and lost decoded faces: their first attempt now passed, so
the stored-solid fallback, which writes decoded faces only, never ran. The border
line is now the last road of that fallback. The first attempt and the stored
solids are as on `main`, and a part takes a border line only when both fail.

### The two parts with no row

`ef61cfc2c32c` and `f4a5df2adceb` were run with the part limit raised. Each gets
a STEP, and then the validator worker passes its own limit, so there is no
verdict: neither is exact under the metric as it is run, and nothing here says
what a longer validation would answer.

## Gains and losses

`ab-dbb4759-00b50ee-dyn975-border-lines.csv` runs the official runner on base
and head over the parts the first version reached, the parts the review named and
the two invalid parts. Its `detail` columns hold the provenance of the faces, and
`same` asks also for the same face count, surfaces, volume and vertex distance. `d34ca0d8b315` hit the emitter cap on both sides on
this loaded host.

## What this does NOT show

* A part outside the A/B keeps its first attempt and its stored solids by
  construction; only a part that fails both can differ, and those were not all
  run, so there may be further gains.
* The last road emits a failing part once more, which costs its emit time again.
* `all-dev` was not run; the build VM was not used and this host was loaded.
* `2e1684b0e046` has no readable store, so nothing here says it stores a solid or
  not.
* The parts were not opened in CATIA. Held-out parts were not opened.

## Reopen criterion (ADR-0008)

`4e6b486b9e25`, `f3bf7fb88aa3`: the reader finds a mesh or a surface that holds
the vertices listed above. `f2096cf22029`: the file is found to hold an exact
B-spline form of its offset faces, or the metric admits offset surfaces.

## Sources

- `docs/evidence/data/dyn-975-residue.csv`
- `docs/evidence/data/dyn-975-shell-lumps.csv`
- `docs/evidence/data/ab-dbb4759-00b50ee-dyn975-border-lines.csv`
- `scripts/triage/build_dyn975_shell_residue.py`
