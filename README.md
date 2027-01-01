<div align="center">

# CARDIS

*CAD And Relative Dimensions In Solids*. First published as catpart-parser.

**Open CATIA V5 `.CATPart` and `.CATProduct` files without CATIA.**

Free and open source. It reads the structure of 99.66% of our test files and
turns 93.92% of parts into a 3D model you can view, right in your browser.

[![CI](https://github.com/MadManJohnSmith/cardis/actions/workflows/ci.yml/badge.svg)](https://github.com/MadManJohnSmith/cardis/actions/workflows/ci.yml)
[![License: AGPL-3.0 / Commercial](https://img.shields.io/badge/license-AGPL--3.0%20%2F%20Commercial-blue.svg)](LICENSE)
[![Python ≥ 3.11](https://img.shields.io/badge/python-%E2%89%A53.11-blue.svg)](pyproject.toml)

[**Open the viewer**](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html) ·
[Submarine demo](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html?flatAssembly=assets/s42/assembly.json) ·
[Project site](https://madmanjohnsmith.github.io/cardis/) ·
[Español](README.es.md)

</div>

![The TR-1700 S42 submarine in the browser viewer, rendered from 756
decoded part files; the camera makes a short side-to-side
orbit](docs/readme-assets/viewer-demo.gif)

## Who it's for

- **You received a CATIA file and don't have CATIA.** See the part in 3D,
  check its name, units and size, or export a mesh for another program.
- **You keep old CATIA files.** Check what is inside an archive without
  opening each file in CATIA.
- **You build software that has to read CATIA files.** Use the Python
  library or the command-line tools in your own pipeline.

## The problem

CATIA V5 saves models in a closed format that its maker has never
published. Today the only ways to open these files are paid converters or a
CATIA license. This project works the format out from real files and
documents what it finds, so anyone can read them.
How we do it: [Our method](docs/architecture.md#our-method).

## Why not a paid converter?

A paid converter is the right tool if you need exact CAD geometry or
official support. CARDIS is for when you need something else:

| | CARDIS | Paid converters |
|---|---|---|
| Cost | Free under AGPL-3.0; commercial license available for proprietary use | License fee |
| Your files | Stay on your computer; the viewer uploads nothing | Depends on the product |
| Source code | Open, with every result backed by published evidence | Closed |
| Output | 3D meshes and file details; exact CAD solids are still research | Exact CAD geometry |

## Where it stands

[![L1 clean-parse (Dev)](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/MadManJohnSmith/cardis/gh-pages/fitness-latest.json)](fitness/history.jsonl)

Measured on public CATIA files. "Dev" files are the ones used while
building the parser; the third row uses files it had never seen.

| What we measure | Result |
|---|---|
| Read the file's structure and details | **1,745/1,751** files (99.66%) |
| Turn a part into a 3D mesh | **1,297/1,381** parts (93.92%) |
| The same, on parts it had never seen | **292/319 (91.54%)** |
| Same result in Python, Rust and the browser | **3,266/3,266** (Rust) · **1,442/1,442** (browser) on 2026-11-29; a check of `main` (`b22f1561`) on 2026-12-25 found 1,381/1,381 Dev parts equal ([rows](docs/evidence/data/wasm-parity-b22f1561-dev.csv)). The viewer has since been rebuilt; awaiting a new Dev parity run |
| Build exact CAD solids (STEP, research) | **1,151/1,381** parts (83.35%) |
| Recognize the kinds of shapes CATIA stores | **20 decoded** of 23 kinds; 2 ruled out, 1 still open |

Exact solids rose from 530/1,381 (38.38%) on 2026-12-09, 609/1,381 (44.10%) on
2026-12-13, 739/1,381 (53.51%) on 2026-12-22, 886/1,381 (64.16%) and 938/1,381
(67.92%) in the two full runs of 2026-12-23, 962/1,381 (69.66%) on
2026-12-24, 1,028/1,381 (74.44%) on 2026-12-25 and 1,151/1,381 (83.35%) on 2027-01-01. Historical wave 5 measured 502 under an earlier rule.
Every figure, how it is measured and its evidence: [Full results](docs/results.md).

## What it does

| Tool | What you get |
|---|---|
| [Browser viewer](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html) | Drop in a part, or a whole assembly with its parts, and look at it in 3D |
| `cardis inspect` | The file's details (name, version, contents) as JSON |
| `cardis export` | A 3D mesh (PLY, STL, OBJ, or GLB), single file or batch directory (`--output-dir`, `-r`, `-j`), and a report of anything it skipped or guessed |
| `cardis render` | A 2D PNG preview image (single file or batch directory) and a JSON render summary |
| `cardis describe` | A readable summary: units, size, features, parameters, assembly parts |
| `cardis diff` | What changed between two versions of a file |
| `cardis assembly` | The assembly graph of a `.CATProduct`: nodes, transforms, constraints, unresolved parts |
| `cardis properties` | Guarded mass properties (surface area, volume, centroid) matching the browser viewer |

All seven subcommands also run via `python -m catpart <subcommand>`. Legacy
`cardis-*` and `catpart-*` compatibility aliases remain installed for
`inspect`, `export`, `render`, `describe`, `diff`, and `properties`; `cardis assembly`
is available via the unified `cardis` CLI and `python -m catpart`. The Python
package is `cardis`, and code imports it as `catpart`.

How the pieces fit together: [How it's built](docs/architecture.md). Full CLI flags and Python API: [CLI and Python API reference](docs/cli-and-python.md).

## Try it

The quickest way: open the
[viewer](https://madmanjohnsmith.github.io/cardis/viewer/viewer.html)
and drop a file on it. Nothing to install.

For the command-line tools (Python 3.11 or newer, no CATIA needed):

```console
$ pip install cardis
$ cardis inspect model.CATPart                                 # file details
$ cardis export model.CATPart -o mesh.ply                      # 3D mesh (PLY, STL, OBJ, GLB) + report
$ cardis export ./parts --format glb --output-dir out/ -r -j 4 # batch directory export
$ cardis render model.CATPart -o preview.png                   # 2D PNG preview
$ cardis describe model.CATPart                                # readable summary
$ cardis diff A.CATPart B.CATPart --json                       # what changed
$ cardis assembly model.CATProduct                             # assembly graph
$ cardis properties model.CATPart                               # guarded mass properties
```

To work on the code: [Contributing](CONTRIBUTING.md).

## Known gaps

- **Meshes, not exact CAD geometry.** The output is made of triangles.
  Exact solids (STEP) are still research: 1,151/1,381 parts today.
- **Not for measuring.** A mesh counts as a pass when it is clean, even if
  parts are missing: 48 passing Dev parts declined geometry the parser could
  not read safely, and 740 depend on the `dup-pin` inference (joins the parser
  works out instead of reading them). Check the report that comes with each
  export.
- **Some files have nothing to show.** 84 parts fail (83 give no mesh and 1
  fails the degenerate-triangles check); 48 of them
  contain no surface at all.
- **Some CATIA versions work less well.** R18 passes 48.3%; files with no
  version marker (154 of 240 carry only V5R8–R14 tokens) pass 84.6%; there
  are few files from R25 on, and none from R33–R35.
- **Assemblies show where parts go, not extra geometry.** When a file does
  not say where a part goes, the viewer says so instead of guessing.
- **No design history or editing.** Features and parameters are not
  rebuilt, and files are read-only.

Details and evidence: [Full results](docs/results.md).

## Where it's headed

- **Next:** close the gap on every published figure
  ([#798](https://github.com/MadManJohnSmith/cardis/issues/798)):
  meshes for more parts (the measured ceiling is 96.52%), more exact solids,
  and matching CATIA's surfaces on the reference model
  ([#83](https://github.com/MadManJohnSmith/cardis/issues/83)).
- **Later:** a tool that can compare, edit and create CATIA files
  ([#81](https://github.com/MadManJohnSmith/cardis/issues/81)).
  Comparing works today; writing files that CATIA accepts does not yet.
- **Wider coverage:** more public test files and newer CATIA versions
  ([#929](https://github.com/MadManJohnSmith/cardis/issues/929)).

Full plan and status: [Roadmap](docs/ROADMAP.md).

## Using it at your company?

If your company wants to use CARDIS or needs support,
[open an issue](https://github.com/MadManJohnSmith/cardis/issues/new)
or reach the maintainer through
[GitHub](https://github.com/MadManJohnSmith).

## Documentation

- [Full results](docs/results.md): every figure, the run behind it and its evidence
- [How it's built](docs/architecture.md) and [Our method](docs/architecture.md#our-method)
- [CLI and Python API reference](docs/cli-and-python.md): all seven `cardis` subcommands, export flags, and public `catpart` functions
- [Roadmap](docs/ROADMAP.md): phases, status and long-term plan
- [Contributing](CONTRIBUTING.md): setup, tests and how to pick an issue
- [Format documentation](docs/format/README.md): the file format as worked out so far

## Legal

This project reads the format for interoperability. It uses no Dassault
code and no leaked specifications. CATIA is a trademark of Dassault
Systèmes SE; this project is not affiliated with or endorsed by Dassault
Systèmes.

## License

Copyright © 2026 Alan Daniel Salas Parada.

CARDIS is dual-licensed: use it under the
[GNU AGPL-3.0-only](LICENSE), or under a
[commercial license](COMMERCIAL.md) for proprietary or closed-source use
without the AGPL's copyleft obligations. For a commercial license, write to
alandanielsalas@gmail.com.

Version cutoff: v1.0 and every earlier commit remain available under
Apache-2.0. Commits from the relicensing change onward (version 2.0.0.dev0)
are licensed under AGPL-3.0-only or a commercial license. Third-party
components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Contributions:
[CLA.md](CLA.md).
