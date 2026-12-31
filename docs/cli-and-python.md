# CLI and Python API reference

CARDIS ships a unified `cardis` command-line interface and a curated top-level
Python API under the `catpart` import name.

- **Package name on PyPI:** `cardis` (`pip install cardis`, Python 3.11+)
- **Python import name:** `catpart`
- **Module invocation:** every subcommand works as `cardis <subcommand>` or `python -m catpart <subcommand>`

## Command-line interface

```console
$ cardis --help
```

| Subcommand | Purpose |
|---|---|
| `cardis inspect` | Inspect one or more `.CATPart`/`.CATProduct` files and emit schema-v1 JSON |
| `cardis export` | Export decoded geometry as binary PLY, binary STL, ASCII OBJ, or binary glTF 2.0 (GLB) for a single file or batch directory, and emit an `export-summary-v1` JSON report |
| `cardis render` | Render decoded geometry to PNG and emit a `render-summary-v1` JSON summary |
| `cardis describe` | Describe a `.CATPart`/`.CATProduct` as compact prompt text or `describe-v1` JSON |
| `cardis diff` | Compare two `.CATPart`/`.CATProduct` documents (`version-diff-v1`) |
| `cardis assembly` | Build the assembly graph of a `.CATProduct` (`assembly-graph-v1`) |

Every subcommand follows standard exit codes:

- `0`: success
- `1`: file-level or classified decode failure (reported on `stderr`)
- `2`: command-line usage error (from `argparse`)

### `cardis inspect`

Inspect one or more `.CATPart` or `.CATProduct` files and print schema-v1 JSON
to `stdout` (magic, header dwords, file size, detected `CNEXTINFOS` version,
part/product kind, save-time `document_name`, container-name table records, and
trailer).

```console
$ cardis inspect model.CATPart
$ cardis inspect part_a.CATPart part_b.CATPart
$ python -m catpart inspect model.CATPart
```

- A single file emits one JSON object.
- Multiple files emit a JSON array of records (each tagged with `"path"`),
  report per-file errors to `stderr` without stopping, and exit `1` if any file
  failed.

### `cardis export`

Export decoded geometry from one or more `.CATPart` files or directories and
emit an `export-summary-v1` JSON summary to `stdout`. A `.CATProduct` holds
assembly structure, not geometry: naming one fails with
`unsupported-product-file`, and directory scans skip it with a note.

```console
$ cardis export model.CATPart -o mesh.ply
$ cardis export model.CATPart -o mesh.glb
$ cardis export model.CATPart --format stl
$ cardis export ./parts --format obj --output-dir out/ -r -j 4
```

#### Flags

| Flag | Description |
|---|---|
| `file [file ...]` | One or more `.CATPart` files or directories |
| `-o`, `--output PATH` | Output mesh path for a single input file. Default: the input path with the target format extension. Cannot be combined with multiple inputs, directories, `--output-dir`, `-r/--recursive`, or `-j/--jobs` above `1`. |
| `--format {ply,stl,obj,glb}` | Output mesh format: binary `ply`, binary `stl`, ASCII `obj`, or binary glTF 2.0 (`glb`). Default: inferred from `-o/--output` suffix when given, otherwise `ply`. |
| `--output-dir`, `--out-dir DIR` | Directory where exported meshes are written (created if missing; preserves relative paths for directory inputs). Cannot be combined with `-o/--output`. |
| `-r`, `--recursive` | Recursively search input directories for `.CATPart` files (case-insensitive). |
| `-j`, `--jobs N` | Number of parallel worker processes for batch export (positive integer; default `1`). |
| `--summary` | Print a one-line text summary to `stdout` instead of JSON. |
| `--progress` | Print per-file progress to `stderr` in batch runs even when it is not a terminal (on by default in a terminal). |
| `-q`, `--quiet` | Suppress progress lines. Error JSON lines are still printed. |

#### Output and errors

- **Single-file mode** (one non-directory path with no `--recursive`, and `--jobs` unset or `1`):
  prints the `export-summary-v1` JSON object to `stdout`. On failure, prints one
  machine-readable JSON line (`{"error_class": ..., "detail": ...}`) to `stderr`
  and exits `1`.
- **Batch mode** (multiple paths, directory inputs, `-r/--recursive`, or
  `-j/--jobs` above `1`): prints a JSON array of per-file summary records (with `"path"`,
  `"output_path"`, and `"format"` added), continues past individual file
  failures (writing one JSON error line per failure to `stderr`), and exits `1`
  if any file failed.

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

Produce a structured description of a `.CATPart` or `.CATProduct`: file facts,
units, bounding box/area/volume, feature and parameter inventory, constraints,
assembly instances, face-group surface families, and known unknowns.

```console
$ cardis describe model.CATPart
$ cardis describe model.CATPart --json
$ cardis describe model.CATPart --no-mesh --max-tokens 512
$ cardis describe model.CATPart --byte-map --json
```

| Flag | Description |
|---|---|
| `--json` | Emit the full `describe-v1` JSON document instead of compact prompt text |
| `--no-mesh` | Skip tessellation/geometry decode (faster; mesh-derived fields remain `null` with a reason) |
| `--exact` | Also attempt exact STEP export and record valid/refusal status (requires a source checkout) |
| `--max-tokens N` | Token budget for default prompt text (default: `1024`) |
| `--byte-map` | Emit the semantic byte map instead of the document description |

### `cardis diff`

Compare two `.CATPart` or `.CATProduct` documents and report structural and
geometric differences (`version-diff-v1`).

```console
$ cardis diff A.CATPart B.CATPart
$ cardis diff A.CATPart B.CATPart --json
$ cardis diff A.CATPart B.CATPart --byte-attribution --sections --json
```

| Flag | Description |
|---|---|
| `--json` | Emit the full `version-diff-v1` JSON document instead of a text summary |
| `--byte-attribution` | Attribute changed bytes to semantic layers |
| `--sections` | Include document name, container table changes, and mesh area/closure/distance deltas |

### `cardis assembly`

Build the assembly graph of a `.CATProduct`: product and part nodes, instance
edges with 4x4 transforms in millimetres, typed constraints, cycles, and
unresolved references (`assembly-graph-v1`).

```console
$ cardis assembly model.CATProduct
$ cardis assembly model.CATProduct --json
$ cardis assembly model.CATProduct --no-parts --max-depth 32
```

| Flag | Description |
|---|---|
| `--json` | Emit the full `assembly-graph-v1` JSON document instead of a compact summary |
| `--no-parts` | Skip decoding part meshes (structure only; no part bounding boxes) |
| `--max-depth N` | Maximum product-tree recursion depth (default: `64`) |

### Legacy compatibility aliases

The `cardis` entry point is the recommended CLI. The earlier hyphenated console
scripts remain installed in `pyproject.toml` as compatibility aliases:

- `cardis-inspect` / `catpart-inspect` -> `cardis inspect`
- `cardis-export` / `catpart-export` -> `cardis export`
- `cardis-describe` / `catpart-describe` -> `cardis describe`
- `cardis-diff` / `catpart-diff` -> `cardis diff`

`cardis assembly` is available through the unified `cardis` CLI and
`python -m catpart assembly`.

## Python API

The `catpart` package exports six curated top-level functions in
`catpart.__all__`:

| Function | Signature | Returns |
|---|---|---|
| `build_inspect_report` | `build_inspect_report(path: Path) -> dict` | Schema-v1 inspection dict (memory-mapped read) |
| `build_export` | `build_export(path, out_path) -> dict` | `export-summary-v1` dict after writing a binary PLY mesh |
| `describe_file` | `describe_file(path_or_bytes, *, mesh: bool = True, exact: bool = False) -> Description` | Schema-validated `Description` object (`.to_dict()` for JSON) |
| `to_prompt` | `to_prompt(description, max_tokens: int = 1024) -> str` | Deterministic prompt text bounded by `max_tokens` |
| `diff_versions` | `diff_versions(a_bytes, b_bytes, *, mesh: bool = True) -> VersionDiff` | Schema-validated `VersionDiff` object (`.to_dict()` for JSON) |
| `build_assembly_graph` | `build_assembly_graph(product_path: str \| Path, *, resolve_parts: bool = True, max_depth: int = 64, resolution: str = "normalised") -> AssemblyGraph` | Schema-validated `AssemblyGraph` object (`.to_json()` for JSON) |

For multi-format export (`ply`, `stl`, `obj`, `glb`) from Python, use
`catpart.export.export_mesh(path, out_path, *, fmt=None)`.

### Example

```python
from pathlib import Path
import catpart

part = Path("model.CATPart")

# 1. Inspect container metadata and version
report = catpart.build_inspect_report(part)
print(report["kind"], report["detected_version"], report["document_name"])

# 2. Export decoded mesh as binary PLY
summary = catpart.build_export(part, Path("mesh.ply"))
print(summary["vertices"], summary["triangles"])

# 3. Describe a part and render compact prompt text
desc = catpart.describe_file(part, mesh=True)
prompt = catpart.to_prompt(desc, max_tokens=512)
print(prompt)

# 4. Compare two revisions in memory
diff = catpart.diff_versions(Path("A.CATPart").read_bytes(), Path("B.CATPart").read_bytes())
print(diff.to_dict()["schema_version"])

# 5. Build an assembly graph from a .CATProduct
graph = catpart.build_assembly_graph(Path("assembly.CATProduct"), resolve_parts=True)
print(graph.to_json())
```
