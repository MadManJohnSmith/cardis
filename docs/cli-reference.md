# CLI reference

The CARDIS command-line tools inspect, describe, compare, and export CATIA V5 `.CATPart` and `.CATProduct` files without CATIA.

## Installation

CARDIS requires **Python 3.11 or newer**:

```console
$ pip install cardis
```

The PyPI package name is `cardis`, and Python code imports it as `catpart`.

## Invoking the CLI

All seven subcommands can be run through the unified `cardis` command or as a Python module:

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
| `cardis render` | Render decoded geometry to a PNG image and emit a JSON summary report |
| `cardis describe` | Produce a structured summary (units, bounding box, area, volume, features, parameters, assembly parts) |
| `cardis diff` | Compare two versions of a `.CATPart` or `.CATProduct` |
| `cardis assembly` | Build the assembly graph of a `.CATProduct` (nodes, 4×4 transforms, constraints, unresolved parts) |
| `cardis properties` | Compute mesh surface area, guarded volume, and centroid as JSON |

### `cardis inspect`

Inspect one or more `.CATPart` or `.CATProduct` files and emit schema-v1 JSON to stdout:

```console
$ cardis inspect model.CATPart
$ cardis inspect part1.CATPart part2.CATPart
```

`inspect` describes what it finds instead of refusing it: a file of at least 32 bytes without the `V5_CFV2` magic gets a report with `"kind": "not-a-catpart"` and exit code `0`, so scripts must check `kind`. A shorter file is an error (exit code `1`).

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
- `--unit {mm,cm,m,in}` — Unit of the exported coordinates, converted from the assumed millimetres (default: `mm`).
- `--scale SCALE` — Positive factor applied to the exported vertices instead (cannot be combined with `--unit`).
- `--summary` — Print a one-line text summary instead of JSON.
- `--progress` — Print per-file progress to stderr in batch runs even when stderr is not a terminal.
- `-q`, `--quiet` — Suppress progress lines (error JSON lines are still printed).

### `cardis render`

Render the decoded geometry of `.CATPart` files, or of every `.CATPart` in a directory (`.CATProduct` assemblies found there are skipped), to PNG images with the built-in software rasterizer (no display or GPU needed) and print a `render-summary-v1` JSON report to stdout. Classified failures exit `1` and print a JSON error line to stderr.

```console
$ cardis render model.CATPart -o preview.png
$ cardis render model.CATPart --view front --resolution 800x600 --no-background
$ cardis render ./parts_dir --recursive --output-dir ./previews --jobs 4
```

Key options:

- `-o OUTPUT`, `--output OUTPUT` — Output PNG path for a single input file (default: the input path with a `.png` suffix).
- `--output-dir DIR`, `--out-dir DIR` — Batch output directory.
- `-r`, `--recursive` — Also scan subdirectories.
- `-j N`, `--jobs N` — Parallel worker processes (default: `1`).
- `--resolution WxH` — Image size (default: `1280x720`, maximum `4096x4096`).
- `--view {iso,front,back,top,bottom,left,right}` — Camera preset (default: `iso`).
- `--camera-direction X,Y,Z`, `--up X,Y,Z` — Custom camera vectors that override the preset.
- `--projection {perspective,ortho}` — Projection mode (default: `perspective`).
- `--background COLOR` — `dark` (default), `light`, `white` or `#rrggbb`; `--no-background` gives a transparent image.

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

The camera of the saved view (`viewAngle`, `focus`, `zoom`) also changes between most saves. The summary counts it apart from the parameters, and the JSON marks those entries with `"saved_view": true`. Parameter values that differ only in their last bits (relative difference up to 1e-9) count as equal.

When both documents carry framed object streams, the `typed_values` section lists changed, added and removed integer, string, truth, enumeration, magnitude and formula-text values, each named by the objects that own it (`Pad.1 > Limit.1 > Length`). Files of the older inline layout have no such streams; the section then has `"status": "negative"`.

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

### `cardis properties`

Compute mass properties (surface area, guarded volume, and centroid) from a `.CATPart` mesh and print JSON to stdout. Volume and centroid are withheld (`null`, with `volume_valid: false` and `volume_invalid_reason`) on open, non-manifold, unoriented, zero-volume, nonfinite, or ambiguous shells:

```console
$ cardis properties model.CATPart
```

## `python -m catpart.edit`

A module command, not a `cardis` subcommand. It changes a stored real value in a
copy of a part.

```console
$ python -m catpart.edit part.CATPart
$ python -m catpart.edit part.CATPart --set "SLOT_ID=12.5" -o edited.CATPart
```

Without `--set` it prints, as JSON, the typed real values of the framed streams
with the features that own them. `--set SLOT=NUMBER` (repeatable) takes a
`slot_id` from that list and needs `-o`; the input file and existing files are
never overwritten. A refused edit prints an `edit-refused` JSON error to stderr
and exits 1. The value is written as the file stores it, with no unit
conversion. The geometry is not updated, and no CATIA release has opened a file
edited this way.

## JSON schemas

The JSON outputs have schemas in `src/catpart/schema/`, shipped in the wheel and
loaded with `catpart.schema.load_schema(name)`. Outputs may gain properties
within a version.

| Output | Schema |
|---|---|
| `cardis inspect` | `v1` |
| `cardis export` summary | `export-summary-v1` |
| `cardis render` summary | `render-summary-v1` |
| `cardis describe --json` | `describe-v1` |
| `cardis describe --byte-map --json` | `byte-map-v0` |
| `cardis diff --json` (and `version_diff`) | `version-diff-v1` |
| `sections` of `cardis diff --sections` | `diff-sections-v0` |
| `byte_attribution` of `cardis diff --byte-attribution` | `byte-attribution-v0` |
| `cardis assembly --json` | `assembly-graph-v1` |
| `cardis properties` | `properties-v1` |
| `catpart-rewrite` summary | `rewrite-summary-v0` |
| `python -m catpart.edit` slot list | `edit-slots-v1` |
| `python -m catpart.edit --set` summary | `edit-summary-v1` |
| JSON error lines on stderr | `error-line-v1` |

## Legacy aliases

The older hyphenated commands remain installed as compatibility aliases:

- `cardis-inspect`, `cardis-export`, `cardis-render`, `cardis-describe`, `cardis-diff`, `cardis-properties`
- `catpart-inspect`, `catpart-export`, `catpart-render`, `catpart-describe`, `catpart-diff`, `catpart-properties`

## Exit codes

- `0` — Command completed successfully.
- `1` — Runtime or classified file/decode failure (error details printed to stderr).
- `2` — Command-line usage error.
