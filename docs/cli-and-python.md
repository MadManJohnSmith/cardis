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
| `cardis describe` | Describe a `.CATPart`/`.CATProduct` as compact prompt text or `describe-v1` JSON |
| `cardis diff` | Compare two `.CATPart`/`.CATProduct` documents (`version-diff-v1`) |
| `cardis assembly` | Build the assembly graph of a `.CATProduct` (`assembly-graph-v1`) |
| `cardis properties` | Compute mesh surface area, guarded volume, and centroid as JSON |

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

### `cardis properties`

Compute mass properties (surface area, guarded volume, and centroid) from a
`.CATPart` mesh and print JSON to `stdout`. Volume and centroid are withheld
(`null`, with `volume_valid: false` and `volume_invalid_reason`) on open,
non-manifold, unoriented, zero-volume, nonfinite, or ambiguous shells.

```console
$ cardis properties model.CATPart
```

### Legacy compatibility aliases

The `cardis` entry point is the recommended CLI. The earlier hyphenated console
scripts remain installed in `pyproject.toml` as compatibility aliases:

- `cardis-inspect` / `catpart-inspect` -> `cardis inspect`
- `cardis-export` / `catpart-export` -> `cardis export`
- `cardis-describe` / `catpart-describe` -> `cardis describe`
- `cardis-diff` / `catpart-diff` -> `cardis diff`
- `cardis-properties` / `catpart-properties` -> `cardis properties`

`cardis assembly` is available through the unified `cardis` CLI and
`python -m catpart assembly`.

## Python API

The `catpart` package exports curated top-level functions, constants (`__version__`,
`SUPPORTED_FORMATS`), and a shared `CatpartError` exception hierarchy in
`catpart.__all__`.

### Functions

Every single-file entry point (`build_inspect_report`, `export_mesh`, `build_export`,
`describe_file`, and `diff_versions`) accepts a filesystem path (`str | os.PathLike[str]`,
memory-mapped read-only for zero-copy reads on large files) or an in-memory bytes-like
buffer (`bytes | bytearray | memoryview`). `build_assembly_graph` requires a filesystem
path (`str | os.PathLike[str]`) because it resolves child parts from the root directory.

| Symbol | Signature / Value | Returns / Meaning |
|---|---|---|
| `build_inspect_report` | `build_inspect_report(path: str \| os.PathLike[str] \| bytes \| bytearray \| memoryview) -> dict` | Schema-v1 inspection dict (zero-copy memory-mapped read for paths) |
| `export_mesh` | `export_mesh(path, out_path, *, fmt: str \| None = None) -> dict` | Primary multi-format atomic exporter (`ply`, `stl`, `obj`, `glb`); returns `export-summary-v1` dict |
| `build_export` | `build_export(path, out_path) -> dict` | **Legacy compatibility alias** (PLY-only, non-atomic); prefer `export_mesh` |
| `describe_file` | `describe_file(path_or_bytes, *, mesh: bool = True, exact: bool = False) -> Description` | Schema-validated `Description` object (`.to_dict()` for JSON) |
| `to_prompt` | `to_prompt(description, max_tokens: int = 1024) -> str` | Deterministic prompt text bounded by `max_tokens` |
| `diff_versions` | `diff_versions(a_bytes, b_bytes, *, mesh: bool = True) -> VersionDiff` | Schema-validated `VersionDiff` object (`.to_dict()` for JSON); accepts paths or bytes-like buffers for either side |
| `build_assembly_graph` | `build_assembly_graph(product_path: str \| os.PathLike[str], *, resolve_parts: bool = True, max_depth: int = 64, resolution: str = "normalised") -> AssemblyGraph` | Schema-validated `AssemblyGraph` object (`.to_json()` for JSON) |
| `compute_mass_properties_from_flags` | `compute_mass_properties_from_flags(vertices, triangles, *, manifold: bool, closed: bool, oriented: bool) -> dict` | Mass properties dict (`surface_area`, `volume`, `centroid`, `volume_valid`, `volume_invalid_reason`) |

### Constants

| Name | Type | Description |
|---|---|---|
| `__version__` | `str` | Installed `cardis` package version string (same source as `cardis --version`) |
| `SUPPORTED_FORMATS` | `tuple[str, ...]` | Supported mesh export formats: `("ply", "stl", "obj", "glb")` |

### Exceptions

All domain exceptions inherit from `catpart.CatpartError`, allowing callers to wrap a
multi-step pipeline in a single `except catpart.CatpartError` block. Filesystem I/O
failures on path-taking APIs such as `build_inspect_report`, `diff_versions`, and
`build_assembly_graph` raise standard `OSError`.

| Exception | Base class(es) | Raised by |
|---|---|---|
| `CatpartError` | `Exception` | Base class for all public `catpart` domain exceptions |
| `ExportError` | `CatpartError` | `export_mesh`, `build_export` (carries `.error_class` and `.detail`, including `"truncated-header"` on 0-byte inputs) |
| `DescribeError` | `CatpartError` | `describe_file` (carries `.error_class` and `.detail`) |
| `AssemblyGraphError` | `CatpartError` | `build_assembly_graph` on schema/graph errors |
| `NotACatiaContainerError` | `CatpartError, ValueError` | `build_inspect_report`, `build_assembly_graph` on truncated or non-CATIA headers (also catchable via `ValueError`) |

### Example

```python
from pathlib import Path
import catpart

print("cardis version:", catpart.__version__)
part = Path("model.CATPart")

try:
    # 1. Inspect container metadata and version (accepts str, Path, or bytes)
    report = catpart.build_inspect_report(part)
    print(report["kind"], report["detected_version"], report["document_name"])

    # 2. Export decoded mesh (primary multi-format atomic exporter)
    summary = catpart.export_mesh(part, Path("mesh.glb"))
    print(summary["vertex_count"], summary["triangle_count"])

    # 3. Describe a part and render compact prompt text
    desc = catpart.describe_file(part, mesh=True)
    prompt = catpart.to_prompt(desc, max_tokens=512)
    print(prompt)

    # 4. Compare two revisions (accepts str, Path, or bytes)
    diff = catpart.diff_versions("A.CATPart", "B.CATPart")
    print(diff.to_dict()["schema_version"])

    # 5. Build an assembly graph from a .CATProduct
    graph = catpart.build_assembly_graph(Path("assembly.CATProduct"), resolve_parts=True)
    print(graph.to_json())
except catpart.CatpartError as exc:
    print("CARDIS domain error:", exc)
```
