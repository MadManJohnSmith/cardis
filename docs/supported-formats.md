# Supported formats

CARDIS reads CATIA V5 binary files in both the browser 3D viewer and the Python command-line tools. This page lists supported import and export formats, CATIA V5 release coverage, and known geometry limitations.

For step-by-step usage, see the [Viewer manual](viewer-manual.md) or [CLI reference](cli-reference.md).

## Import and export formats

| Format | Direction | Browser viewer | CLI (`cardis`) | Notes |
|---|---|---|---|---|
| `.CATPart` | Import | Yes | Yes | Single CATIA V5 part files (local drop, folder, `.zip`, or HTTPS URL) |
| `.CATProduct` | Import | Yes | Yes | CATIA V5 assemblies; drop with referenced `.CATPart` files or a `.zip` |
| `.zip` | Import | Yes | No | Archive containing a `.CATProduct` and/or `.CATPart` files (unpacked locally in the browser) |
| `.glb` | Export | Yes | Yes (`cardis export --format glb`) | Binary glTF 2.0; preserves hierarchy, transforms, shared meshes, and native colors in the viewer |
| `.gltf` | Export | Yes | No | Self-contained JSON glTF 2.0 with embedded buffer and colors |
| `.stl` | Export | Yes | Yes (`cardis export --format stl`) | Binary STL; merged triangles for 3D printing and slicers |
| `.obj` | Export | Yes | Yes (`cardis export --format obj`) | Wavefront OBJ; merged mesh (with named object groups per instance in the viewer) |
| `.ply` | Export | No | Yes (`cardis export`, default) | Binary little-endian PLY written by the CLI alongside a JSON summary report |
| `.png` | Export | Yes (viewport snapshot) | Yes (`cardis render`) | Rendered image, not geometry |

The browser viewer also exports assembly bills of materials as **CSV** and **JSON**, and viewport snapshots as **PNG**.

## CATIA V5 release coverage

CARDIS targets **CATIA V5** binary containers (`V5_CFV2`). Files from **CATIA V4** or **3DEXPERIENCE** are not supported. The viewer shows a `not-catia` / `not-a-catpart` error; `cardis inspect` still exits `0` and reports `"kind": "not-a-catpart"` (see [CLI reference](cli-reference.md)).

Measured across CARDIS's public test corpus (see [Full results](results.md) for current figures and methodology):

- **Structure and metadata:** Reads container structure and details for **99.66%** of Dev test files (`1,745/1,751`).
- **3D mesh generation:** Produces a clean 3D mesh for **94.50%** of Dev parts (`1,305/1,381`) and **91.54%** of held-out parts (`292/319`).
- **Older and unmarked releases:** Files without a version marker (154 of 240 carry only V5R8–R14 tokens) pass at **84.6%**.
- **CATIA V5R18:** Currently passes at **48.3%** and is a known lower-coverage release.
- **Newer releases (R25+):** The public test corpus has few files from **R25** onward and **none from R33–R35**, so coverage on those releases is less tested.

## Mesh and geometry limits

Keep the following limitations in mind when inspecting or exporting models:

- **Triangulated meshes, not exact CAD solids:** Viewer displays and mesh exports (`.glb`, `.gltf`, `.stl`, `.obj`, `.ply`) are triangle meshes. Exact CAD solid export (STEP) is still under active research (`1,151/1,381` Dev parts).
- **Not for certified metrology:** A mesh passes the quality check when it is clean, even if some geometry was skipped or inferred. Across the Dev corpus, 47 passing parts declined geometry the parser could not read safely, and 740 depend on `dup-pin` join inference. Always review the **Mesh check** panel in the viewer or the JSON report from `cardis export`.
- **Parts with no 3D surface:** Some `.CATPart` files contain only points, sketches, or wireframe curves (no tessellated surface). The viewer notes `points and curves only — no 3D surface` and displays available curves when possible, or reports an empty-mesh / no-surface error class.
- **Assemblies show placement status honestly:** When a `.CATProduct` does not store a decodable transform for a part, or when a referenced `.CATPart` is missing, CARDIS reports the instance's status instead of guessing its position.
- **Read-only, no design history rebuilding:** Parametric features and parameters are inspected as metadata, not rebuilt into editable CAD history.
- **Browser safety limits:** Remote URL imports are limited to **128 MiB per file** and **512 MiB total**, and very large `.zip` archives can hit the browser safety limit (`zip-limit-exceeded`). Unzip large archives locally and drop the folder or individual files directly, or use the [CLI](cli-reference.md) for batch processing.
