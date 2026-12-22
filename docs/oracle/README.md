# CATIA oracle: scripted A/B pairs

Part of #82, issued as #888 (N-512). `scripts/oracle/catia_pair_generator.py`
takes a seed model and one change spec and writes an A/B pair: the CATPart
before the change and the CATPart after it, plus CATIA's own report.

This is for a machine with a licensed CATIA V5 seat (Windows) and
[pycatia](https://github.com/evereux/pycatia). pycatia is **not** a
dependency of this project; install it in the seat's own environment. The
dry run imports nothing outside the standard library.

## Pinned release

First seat: **CATIA V5 R28** (`V5R28`), the release pycatia 0.11.1's
interfaces were generated from. The actual release, service pack and
version are read from CATIA and written into every report, so a result from
another release is never mistaken for R28.

## Seeds

No CATPart binary is committed. Each seed is built from nothing by the same
script (`--make-seed <seed>`):

| seed | bodies and features | parameters |
| --- | --- | --- |
| `plate` | `PartBody`: `Base` (pad 60x40x10), `Cut` (pocket r5x10) | `Thickness` (length 10), `HoleRadius` (length 5), `Label` (string "plate"), `Count` (integer 1), `Ratio` (real 0.5) |
| `stacked` | `PartBody`: `Base` (pad 50x50x8), `Riser` (pad 20x20x12), `Cut` (pocket r3x4) | `Height` (length 8), `RiserHeight` (length 12), `Label` (string "stacked"), `Count` (integer 2) |
| `multi` | `PartBody`: `Base` (pad 40x40x6); `Boss`: `BossPad` (pad 10x10x10) | `Thickness` (length 6), `Label` (string "multi"), `Count` (integer 0) |

Sketches are drawn on the XY plane with `Factory2D`; a rectangle is four
`create_point` points reused as each line's `start_point`/`end_point`, so the
profile is closed by construction. Pads and pockets are made with the part's
`ShapeFactory`; pockets are set `is_symmetric = True` so they cut on both
sides of the sketch instead of depending on CATIA's default direction (the
sketch sits on the bottom face of the pad). Features are renamed to the
stable names above right after creation, so a spec can name them. If the
seed's own update reports errors, the run stops before any pair is written.

## Change specs

`change-specs.json` holds 30 specs. Every spec has:

- `id`: unique.
- `seed`: one of the seed ids.
- `change`: one change, dispatched by `kind`:
  `dimension` (a pad/pocket limit dimension), `add_feature` (pad or pocket),
  `remove_feature`, `reorder_feature` (cut the feature and paste it after
  another; CATIA's automation API has no direct reorder method),
  `parameter`, `body` (`add`, `rename`, `set_main`), `rename`
  (`feature`, `parameter`) or `save` (no change).
- `expect`: what must differ and must not differ between A and B.
  `bytes` takes `sha256` and `size`; `report` takes `volume`, `area`, `cog`,
  `parameters`, `bodies` and `update_status`. The save-with-no-change spec
  claims no byte equality because CATIA may rewrite save metadata.
  The test suite computes each spec's volume before and after the change on
  a 0.5 mm grid and fails if the `volume` expectation is false for the shape.

Lengths are millimetres. Length parameters and feature limit dimensions are
set with `Parameter.ValuateFromString("...mm")` rather than a bare double,
because the unit of a raw automation value is not reliable across releases;
a `parameter` change on a length therefore carries `"unit": "mm"`.

## Commands

On the CATIA seat (PowerShell or cmd, in this checkout):

```bat
py -m pip install pycatia
python scripts\oracle\catia_pair_generator.py --list-seeds
python scripts\oracle\catia_pair_generator.py --make-seed plate --out C:\oracle\seeds
python scripts\oracle\catia_pair_generator.py --spec dim-pad-thickness-plate --out C:\oracle\pairs
python scripts\oracle\catia_pair_generator.py --all --out C:\oracle\pairs
```

To use an existing seed model instead of a seed recipe, add
`--seed-file C:\oracle\seeds\seed-plate.CATPart` to a `--spec` run.

Without CATIA or Windows, the same specs run in dry-run mode and print the
pycatia calls:

```sh
python3 scripts/oracle/catia_pair_generator.py --all --dry-run
```

Each real run writes `<id>-A.CATPart`, `<id>-B.CATPart` and
`<id>.report.json` under `--out`. The report has the spec, the CATIA release,
sha256 and size of both files, CATIA's volume/area/centre of gravity, the
user parameter list and the body/feature tree for both sides, update errors,
and the `expectation_failures` found by comparing the two sides.

`parameters` is the part's user parameters only:
`Part.Parameters.RootParameterSet.DirectParameters`, keyed without the
part-name prefix (the length of a pad or a sketch constraint is not a user
parameter). The full `Part.Parameters` list is reported separately as
`all_parameters`, with no expectation attached to it.

## What the dry run cannot check

- That the COM calls execute: sketch closure, pad/pocket validity, and the
  update result.
- The geometric expectations (volume, area, centre of gravity, body tree).
- The cut/paste reorder sequence. The paste goes after the selected feature,
  so the generator selects it again after the cut.
- Whether CATIA's save is byte-deterministic with no change.

Those are exactly what the first seat run is for; its reports are the
evidence.
