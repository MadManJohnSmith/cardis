# CLI reference

The CARDIS command-line tools inspect, describe, compare, and export CATIA V5 `.CATPart` and `.CATProduct` files without CATIA.

## Installation

CARDIS requires **Python 3.11 or newer**:

```console
$ pip install cardis
```

The PyPI package name is `cardis`, and Python code imports it as `catpart`.

## Invoking the CLI

All six subcommands can be run through the unified `cardis` command or as a Python module:

```console
$ cardis <subcommand> [options] ...
$ python -m catpart <subcommand> [options] ...
```

Use `--help` on any command to see its full options, or `--version` to print the installed version.

## Subcommands

| Subcommand | Purpose |
|---|---|
| `cardis inspect` | Read container metadata (magic, version, document name, container table, trailer) as schema-v1 JSON |
| `cardis export` | Export decoded 3D meshes (`.ply`, `.stl`, `.obj`, `.glb`) and emit a JSON summary report |
| `cardis render` | Render decoded geometry to a PNG image and emit a JSON summary |
| `cardis describe` | Produce a structured summary (units, bounding box, area, volume, features, parameters, assembly parts) |
| `cardis diff` | Compare two versions of a `.CATPart` or `.CATProduct` |
| `cardis assembly` | Build the assembly graph of a `.CATProduct` (nodes, 4×4 transforms, constraints, unresolved parts) |

### `cardis inspect`

Inspect one or more `.CATPart` or `.CATProduct` files and emit schema-v1 JSON to stdout:

```console
$ cardis inspect model.CATPart
$ cardis inspect part1.CATPart part2.CATPart
```

### `cardis export`

Export decoded geometry from one or more `.CATPart` files or directories and print an `export-summary-v1` JSON report to stdout. Classified decode failures exit `1` and print a JSON error line (`{"error_class": ..., "detail": ...}`) to stderr.

```console
$ cardis export model.CATPart -o mesh.ply
$ cardis export model.CATPart -o mesh.glb
$ cardis export model.CATPart --format stl -o mesh.stl
$ cardis export ./parts_dir --recursive --output-dir ./meshes --format obj --jobs 4
```

Key options:

- `-o OUTPUT`, `--output OUTPUT` — Output mesh path for a single input file (format is inferred from the extension when given; otherwise defaults to `.ply`).
- `--format {ply,stl,obj,glb}` — Output mesh format (`ply`, `stl`, `obj`, or `glb`).
- `--output-dir DIR`, `--out-dir DIR` — Destination directory for batch exports (preserves relative paths for directory inputs).
- `-r`, `--recursive` — Recursively scan directories for `.CATPart` files; `.CATProduct` assembly files are skipped with a note.
- `-j JOBS`, `--jobs JOBS` — Number of parallel worker processes for batch export (default: `1`). `-j 1` on a single file stays in single-file mode.
- `--summary` — Print a one-line text summary instead of JSON.
- `--progress` — Print per-file progress to stderr in batch runs even when stderr is not a terminal.
- `-q`, `--quiet` — Suppress progress lines (error JSON lines are still printed).

### `cardis render`

Render the decoded mesh of `.CATPart` files or directories to RGBA PNG images
and emit a `render-summary-v1` JSON summary (an array in batch runs) to
`stdout`. The rasterizer is pure Python and needs no extra packages. A
`.CATProduct` fails with `unsupported-product-file`, and directory scans skip it
with a note.

```console
$ cardis render model.CATPart -o model.png
$ cardis render model.CATPart --view front --projection ortho --resolution 800x600
$ cardis render ./parts --output-dir thumbs/ -r -j 4 --no-background
```

| Flag | Description |
|---|---|
| `-o`, `--output PATH` | Output PNG for a single input file. Default: the input path with a `.png` extension. |
| `--output-dir`, `--out-dir DIR` | Directory for the PNGs (preserves relative paths for directory inputs). |
| `-r`, `--recursive` / `-j`, `--jobs N` | Scan directories recursively / number of worker processes. |
| `--resolution WxH` | Image size (default `1280x720`, maximum `4096x4096`). |
| `--view` | `iso` (default), `front`, `back`, `top`, `bottom`, `left`, `right`. |
| `--camera-direction X,Y,Z`, `--up X,Y,Z` | Custom camera vectors. |
| `--projection` | `perspective` (default) or `ortho`. |
| `--background` / `--no-background` | `dark` (default), `light`, `white` or `#rrggbb` / transparent. |

### `cardis describe`

Emit a readable summary (default) or a schema-validated `describe-v1` JSON document with file facts, units, bounding box, area, volume, features, parameters, constraints, and assembly instances:

```console
$ cardis describe model.CATPart
$ cardis describe model.CATPart --json
$ cardis describe model.CATPart --no-mesh
```

Key options:

- `--json` — Emit the full `describe-v1` JSON document instead of compact text.
- `--no-mesh` — Skip tessellation/geometry decoding for faster metadata-only runs.
- `--exact` — Also attempt exact STEP export and record valid/refusal status (requires a source checkout).
- `--max-tokens N` — Token budget for the default text summary (default: `1024`).
- `--byte-map` — Emit the semantic byte map of the file instead of the description.

### `cardis diff`

Compare two `.CATPart` or `.CATProduct` files and report changes in features, parameters, constraints, product instances, and mesh-derived geometric deltas:

```console
$ cardis diff A.CATPart B.CATPart
$ cardis diff A.CATPart B.CATPart --json
$ cardis diff A.CATPart B.CATPart --sections --byte-attribution
```

Key options:

- `--json` — Emit the full `version-diff-v1` JSON document instead of the text summary.
- `--sections` — Include document name, container table changes, and mesh area/closure/distance deltas.
- `--byte-attribution` — Attribute changed bytes to semantic format layers.

### `cardis assembly`

Build the assembly graph of a `.CATProduct` (product/part nodes, 4×4 transforms in mm, typed constraints, cycles, and unresolved references):

```console
$ cardis assembly model.CATProduct
$ cardis assembly model.CATProduct --json
$ cardis assembly model.CATProduct --no-parts --max-depth 32
```

Key options:

- `--json` — Emit the full `assembly-graph-v1` JSON document instead of the text summary.
- `--no-parts` — Structure only; skip decoding part meshes and bounding boxes.
- `--max-depth N` — Maximum product-tree traversal depth (default: `64`).

## Legacy aliases

The older hyphenated commands remain installed as compatibility aliases:

- `cardis-inspect`, `cardis-export`, `cardis-render`, `cardis-describe`, `cardis-diff`
- `catpart-inspect`, `catpart-export`, `catpart-render`, `catpart-describe`, `catpart-diff`

## Exit codes

- `0` — Command completed successfully.
- `1` — Runtime or classified file/decode failure (error details printed to stderr).
- `2` — Command-line usage error.
