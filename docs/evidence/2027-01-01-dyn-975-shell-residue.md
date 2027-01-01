---
sources:
  - docs/evidence/data/dyn-975-residue.csv
  - docs/evidence/data/dyn-975-shell-lumps.csv
  - docs/evidence/data/ab-73b7813-5675709-dyn975-edges.csv
  - docs/evidence/data/dyn-975-ab-reach.csv
---
# dyn-975: the shell residue with a stored solid, and two invalid B-reps (2027-01-01)

Issue [#798](https://github.com/MadManJohnSmith/cardis/issues/798). It follows
[dyn-941](2026-12-31-dyn-941-no-closed-shell-census.md) and
[dyn-953](2027-01-01-dyn-953-rule3-shell-followup.md). No tolerance, validator or
stored-solid reader changed.

## Question

Why did the two parts at offsets 1306 and 1331 of the census give no row? Which Dev parts refused as `no-closed-shell` still store a solid, and why is each
not exact? Why do `07d3c70bcaa6` and `d665cd12f7be` give an invalid B-rep?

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
| same | 45 |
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
face, and OCCT refused the wire. Such an edge now takes the parameter line of the
patch when one verifies; when none does, the curve is the same as before.

### The two parts with no row

`ef61cfc2c32c` and `f4a5df2adceb` were run with the part limit raised. Each gets
a STEP, and then the validator worker passes its own limit, so there is no
verdict: neither is exact under the metric as it is run, and nothing here says
what a longer validation would answer.

## Gains and losses

A change of STEP bytes needs an edge replaced, so each Dev part whose dyn-939
STEP has a B-spline surface was emitted with the new code and counted
(`dyn-975-ab-reach.csv`). The parts with an edge replaced, and the one that hit
the limit of that pass, ran on base and head with the official runner
(`ab-73b7813-5675709-dyn975-edges.csv`). The two invalid parts are gains outside that sample
(`dyn-975-residue.csv`).

## What this does NOT show

* Parts whose dyn-939 STEP has no B-spline surface were not counted.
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
- `docs/evidence/data/ab-73b7813-5675709-dyn975-edges.csv`
- `docs/evidence/data/dyn-975-ab-reach.csv`
- `scripts/triage/build_dyn975_shell_residue.py`
