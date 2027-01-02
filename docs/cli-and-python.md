# CLI and Python API reference

CARDIS ships a unified `cardis` command-line interface and a curated top-level
Python API under the `catpart` import name.

- **Package name on PyPI:** `cardis` (Python 3.11+). The release there is older than this page, see [Installing](#installing)
- **Python import name:** `catpart`
- **Module invocation:** every subcommand works as `cardis <subcommand>` or `python -m catpart <subcommand>`

## Installing

For what this page describes, install from a checkout:

```console
$ git clone https://github.com/MadManJohnSmith/cardis
$ pip install ./cardis
```

`pip install cardis` installs the PyPI release 2.0.0a1 (published
2026-12-22), which is older: it has `cardis-inspect`, `cardis-export`,
`cardis-describe`, `cardis-diff`, `cardis-fitness` and `cardis-rewrite` (and
their `catpart-*` names), but no `cardis` command, no `render`, `assembly` or
`properties`, and no curated top-level Python API. The checkout reports the
same version number, 2.0.0a1.

## Command-line interface

```console
$ cardis --help
```

| Subcommand | Purpose |
|---|---|
| `cardis inspect` | Inspect one or more `.CATPart`/`.CATProduct` files and emit schema-v1 JSON |
| `cardis export` | Export decoded geometry as binary PLY, binary STL, ASCII OBJ, or binary glTF 2.0 (GLB) for a single file or batch directory, and emit an `export-summary-v1` JSON report |
| `cardis render` | Render decoded geometry to a PNG image and emit a `render-summary-v1` JSON report |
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
| `--unit {mm,cm,m,in}` | Unit of the exported coordinates, converted from the assumed millimetres (default: `mm`). Cannot be combined with `--scale`. |
| `--scale SCALE` | Positive factor applied to the exported vertices. The summary then carries `export_unit` and `scale_factor`, as it does with `--unit`. |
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
- **Input that is not a CATIA V5 file** (plain text, a short file, an empty
  file): `export` and `render` report `missing-geometry-store`, because their
  classes describe the search for decodable geometry. The commands that check
  the header first, such as `properties`, report `not-a-catia-container` or
  `truncated-header` for the same file. `inspect` does not refuse a file of 32
  bytes or more: it exits `0` and reports `"kind": "not-a-catpart"`. These
  behaviours are pinned by tests.

### `cardis render`

Render the decoded geometry of `.CATPart` files, or of every `.CATPart` in a directory (`.CATProduct` assemblies found there are skipped), to PNG images with the built-in software rasterizer (no display or GPU needed) and print a `render-summary-v1` JSON report to stdout.

```console
$ cardis render model.CATPart -o preview.png
$ cardis render model.CATPart --view top --projection ortho
```

| Flag | Description |
|---|---|
| `-o`, `--output PATH` | Output PNG path for a single input file (default: input path with `.png`) |
| `--output-dir`, `--out-dir DIR` | Batch output directory |
| `-r`, `--recursive` | Recursively search input directories |
| `-j`, `--jobs N` | Parallel worker processes (default: `1`) |
| `--resolution WxH` | Image size (default: `1280x720`, maximum `4096x4096`) |
| `--view NAME` | `iso` (default), `front`, `back`, `top`, `bottom`, `left` or `right` |
| `--camera-direction X,Y,Z` | Custom camera direction; overrides `--view` |
| `--up X,Y,Z` | Custom screen-up vector |
| `--projection MODE` | `perspective` (default) or `ortho` |
| `--background COLOR` | `dark` (default), `light`, `white` or `#rrggbb` |
| `--no-background` | Transparent background |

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

Saved-view camera values (`viewAngle`, `focus`, `zoom`) are counted apart from the
parameters and marked `"saved_view": true` in the JSON. Parameter values that differ
only in their last bits (relative difference up to 1e-9) count as equal.

When both documents carry framed object streams, the `typed_values` section lists
changed, added and removed integer, string, truth, enumeration, magnitude and
formula-text values, each named by the objects that own it
(`Pad.1 > Limit.1 > Length`). Files of the older inline layout have no such
streams; the section then has `"status": "negative"`.

| Flag | Description |
|---|---|
| `--json` | Emit the full `version-diff-v1` JSON document instead of a text summary |
| `--byte-attribution` | Attribute changed bytes to semantic layers |
| `--sections` | Include document name, container table changes, and mesh area/closure/distance deltas |

### `cardis assembly`

Build the assembly graph of a `.CATProduct`: product and part nodes, instance
edges with 4x4 transforms in millimetres, typed constraints, cycles, and
unresolved references (`assembly-graph-v1`). Passing a `.CATPart` file (detected
by `.catpart` suffix or `CATPrtCont` container table) exits with code `1` and
error class `unsupported-part-file`, guiding you to run `cardis inspect` or
`cardis export` instead.

```console
$ cardis assembly model.CATProduct
$ cardis assembly model.CATProduct --json
$ cardis assembly model.CATProduct --resolution identity
$ cardis assembly model.CATProduct --no-parts --max-depth 32
```

| Flag | Description |
|---|---|
| `--json` | Emit the full `assembly-graph-v1` JSON document instead of a compact summary |
| `--no-parts` | Skip decoding part meshes (structure only; no part bounding boxes) |
| `--max-depth N` | Maximum product-tree recursion depth, non-negative integer `>= 0` (default: `64`) |
| `--resolution {normalised,exact,identity}` | Child file resolution mode: `normalised` (default), `exact`, or `identity` (matches internal CATIA document names and root part numbers for renamed files) |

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
- `cardis-render` / `catpart-render` -> `cardis render`
- `cardis-describe` / `catpart-describe` -> `cardis describe`
- `cardis-diff` / `catpart-diff` -> `cardis diff`
- `cardis-properties` / `catpart-properties` -> `cardis properties`

`cardis assembly` is available through the unified `cardis` CLI and
`python -m catpart assembly`.

## Python API

The `catpart` package exports eight curated top-level functions, plus the
`SUPPORTED_FORMATS` tuple of mesh format names, in `catpart.__all__`:

| Symbol | Signature / Value | Returns / Meaning |
|---|---|---|
| `build_inspect_report` | `build_inspect_report(path: str \| Path) -> dict` | Schema-v1 inspection dict (memory-mapped read) |
| `build_export` | `build_export(path, out_path) -> dict` | `export-summary-v1` dict after writing a binary PLY mesh |
| `export_mesh` | `export_mesh(path, out_path, *, fmt=None, unit=None, scale=None) -> dict` | Export summary dict after writing a PLY, STL, OBJ or GLB mesh (format from `fmt` or the output suffix) |
| `SUPPORTED_FORMATS` | `("ply", "stl", "obj", "glb")` | Canonical tuple of supported mesh export format names |
| `describe_file` | `describe_file(path_or_bytes, *, mesh: bool = True, exact: bool = False) -> Description` | Schema-validated `Description` object (`.to_dict()` for JSON) |
| `to_prompt` | `to_prompt(description, max_tokens: int = 1024) -> str` | Deterministic prompt text bounded by `max_tokens` |
| `diff_versions` | `diff_versions(a_bytes, b_bytes, *, mesh: bool = True) -> VersionDiff` | Schema-validated `VersionDiff` object (`.to_dict()` for JSON) |
| `build_assembly_graph` | `build_assembly_graph(product_path: str \| Path, *, resolve_parts: bool = True, max_depth: int = 64, resolution: str = "normalised") -> AssemblyGraph` | Schema-validated `AssemblyGraph` object (`.to_json()` for JSON) |
| `compute_mass_properties_from_flags` | `compute_mass_properties_from_flags(vertices, triangles, *, manifold: bool, closed: bool, oriented: bool) -> dict` | Mass properties dict (`surface_area`, `volume`, `centroid`, `volume_valid`, `volume_invalid_reason`) |

For multi-format export (`ply`, `stl`, `obj`, `glb`) from Python, use
`catpart.export_mesh`.

### Errors

`export_mesh` and `build_export` raise `catpart.geometry.errors.ExportError`,
which carries a kebab-case `error_class` and a `detail` string. When
`out_path` is the input file (the same path, a hard link or a symbolic link to
it), the class is `output-is-input` and nothing is written.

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
