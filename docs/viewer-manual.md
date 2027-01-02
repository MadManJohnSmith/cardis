# Viewer manual

The CARDIS 3D viewer opens CATIA V5 `.CATPart` and `.CATProduct` files directly in your web browser. Decoding runs locally via WebAssembly: your files are never uploaded to a server.

For format compatibility and known limitations, see [Supported formats](supported-formats.md). If a file fails to decode or parts are missing, see [Troubleshooting](troubleshooting.md).

## Opening files

You can load models into the viewer in four ways:

- **Drag and drop or file picker:** Drop a `.CATPart`, a `.CATProduct` together with its `.CATPart` files, or a `.zip` archive onto the drop zone (or click the drop zone to choose files).
- **Local assembly folder:** Use **Open a local S42 folder** (or drop a folder / `.zip` containing a `.CATProduct` and its referenced parts) to load a multi-file assembly from disk without uploading anything.
- **Built-in samples and preview:** If you do not have a CATIA file at hand, use **Try a box**, **Try a curved surface**, or **Open S42 submarine mesh preview** to explore the viewer.
- **Open from URL:** Click **Open from URL** and paste one or more public `https://` URLs (one per line) for a `.CATPart`, a `.CATProduct` with its parts, or a `.zip` archive.

### Requirements for URL loading

- Only `https://` URLs are allowed (plus `http://localhost` and `http://127.0.0.1` for local development).
- Remote servers must allow cross-origin browser requests (**CORS**) by sending an `Access-Control-Allow-Origin` header.
- Remote downloads are capped at browser safety limits (**128 MiB per file**, **512 MiB total**). For larger files or servers without CORS headers, download the files locally and drop them into the viewer.

## Camera controls and shortcuts

### Mouse and touch

- **Orbit:** Left-click and drag (or drag with one finger on touch screens).
- **Pan:** Right-drag, middle-drag, or `Shift` + drag (or drag with two fingers on touch screens).
- **Zoom:** Mouse wheel (or pinch with two fingers on touch screens).
- **Select part:** Click or tap a part in an assembly to select it.

The shortcuts panel also has a **Mouse navigation** selector that switches the mouse bindings above (**CARDIS**, the default) to those of **CATIA V5**, **SolidWorks**, **Unigraphics (NX)**, or **Pro/Engineer (Creo)**.

### Keyboard shortcuts

Press `?` or click **Keys** in the toolbar to open the in-viewer shortcut reference and configure the **Single-key shortcuts** mode:

- **Active anywhere on page** (default)
- **Only when viewer has focus**
- **Off (use Alt+Shift+key)** — e.g. `Alt+Shift+W` for wireframe

| Key | Action |
|---|---|
| Arrow keys | Orbit the model when the 3D view is focused (`Shift` for finer steps) |
| `+` / `-` | Zoom in or out when the 3D view is focused (`Shift` for finer steps) |
| `F` | Fit the selected part, or the whole model if nothing is selected (`Shift` + `F` always fits the whole model) |
| `1`–`7` | Snap to Iso, Front, Back, Top, Bottom, Left, or Right view |
| `O` | Toggle orthographic / perspective projection |
| `W` | Toggle wireframe |
| `X` | Toggle X-ray translucency |
| `,` / `.` | Lower or raise model opacity by 10% |
| `K` | Toggle free orbit (trackball) mode |
| `G` | Toggle the reference grid |
| `E` | Toggle edges |
| `A` | Toggle origin axes |
| `S` | Toggle section cut |
| `M` | Toggle measure mode |
| `[` / `]` | Previous or next part when several parts are loaded |
| `B` | Show or hide the saved views panel |
| `↑` `↓` `←` `→` | Navigate rows and buttons in the assembly tree (`Home` / `End` for row ends) |
| `?` | Show or hide the keyboard shortcuts panel |

## Standard CAD views and orientation cube

- Use the view toolbar (**Iso**, **Front**, **Back**, **Top**, **Bottom**, **Left**, **Right**) or keys `1`–`7` to snap the camera to standard CAD orientations.
- Click a face on the **3D orientation view cube** in the corner of the viewport to snap to that direction.
- Click **Ortho** (`O`) to switch between perspective and orthographic projection.
- Click **Origin axes** (`A`) to display the X/Y/Z origin triad.
- Click **Full screen** to expand the viewport to fill the screen.

## Display settings

The toolbar and **Display** popover control how geometry is shaded and framed:

- **Edges (`E`):** Draw sharp crease edges over the shaded mesh.
- **Wireframe (`W`):** Render triangle edges only.
- **Curve overlay:** Toggle decoded 3D wireframe loops and curves (also shown automatically for wire-only parts).
- **Even shading:** Switch between directional lighting and flat/even shading.
- **Native colors:** Toggle part colors decoded from the CATIA file.
- **Display popover:**
  - **Background:** Choose **Theme**, **Dark**, **Light**, **White**, or a **Custom** color.
  - **Lighting:** Choose **Default**, **Bright**, or **Soft**.
  - **Edge color:** Pick a custom color for crease edges.
  - **Crease angle:** Adjust the edge-detection threshold (`0°`–`90°`, default `28°`).
  - **Opacity:** Set the model opacity (`10%`–`100%`).

- **Saved views:** The **Saved views** panel stores named camera views for the current model on your device.

## Section cuts

Click **Section cut** (`S`) to open the **Section planes** panel:

- Enable up to three orthogonal clipping planes (**X**, **Y**, **Z**).
- Drag the **slider** or enter a numeric **offset** to move each plane through the model.
- Click **Flip** to reverse which side of a plane is clipped.
- Toggle **Show planes** to display or hide the translucent plane guides, or click **Reset** to restore default positions.

## Measurements

Click **Measure** (`M`) to inspect dimensions directly on the decoded mesh:

- **Modes:** Choose **Distance** (point-to-point), **Face angle**, **Parallel faces**, **Radius / arc (3-pt)**, or **Hole center distance**.
- **Units:** Switch readouts between `mm`, `cm`, and `in` (file coordinates are assumed to be in `mm`).
- **Saved measurements:** Completed measurements appear in the list below the toolbar; click **Clear** to remove them.

> Note: CARDIS renders triangulated meshes rather than exact CAD B-rep solids. Measurements are useful for quick inspection, not certified metrology. See [Supported formats](supported-formats.md#mesh-and-geometry-limits).

## Assemblies, exploded view, and BOM export

When you load a `.CATProduct` together with its `.CATPart` files (or a `.zip` / folder containing them):

- **Assembly structure:** Inspect the hierarchical tree of parts and sub-assemblies, placement status tallies, and an unresolved-parts banner if any referenced files were not provided.
- **Find a part:** Use the search box above the tree to filter instances by name.
- **Visibility actions:** Select a part and use **Show All**, **Hide Others**, or **Ghost Others** to isolate components.
- **Exploded view:** Drag the **Explode** slider (`0.00` to `3.00`) to separate assembly instances outward for inspection.
- **Instance inspector:** View the selected part's position, orientation, and placement status.
- **Assembly BOM export:** Click **Export CSV** or **Export JSON** to download the assembly bill of materials and structure locally, including cached per-part bounding-box extents, surface area, closed-solid volume, world center of gravity, estimated mass (using the active unit and material settings), volume validity status, and (in JSON) the assembly mass rollup. Unresolved and undecodable instances leave geometry and mass fields blank/`null`, and open-shell or non-manifold parts withhold volume, center of gravity, and mass while recording the reason.

## Inspection panels

For loaded parts, the side column provides collapsible inspection panels:

- **Mass properties:** Bounding-box extents, surface area, volume, center of gravity (with **Show CoG marker**), and estimated mass using material presets (`Aluminum 6061`, `Steel 304`, `Titanium Ti-6Al-4V`, `ABS`, or `Custom` density), plus **Copy JSON**.
- **Geometric Properties:** Summary metrics for the decoded geometry.
- **Mesh check:** Displays the in-browser validation gate results for the decoded mesh.
- **Feature tree:** Lists parametric feature names found in the file (a name inventory, not rebuilt 3D geometry).
- **Bodies:** Lists separate connected mesh components so you can toggle individual pieces on or off.
- **File details:** Shows the schema-v1 metadata read from the container (version, document name, container table).

## Exporting meshes, snapshots, and sharing

### Export 3D model

Click **Export…** to serialize the decoded model locally in your browser (nothing is uploaded; coordinates stay in native file units):

- **Binary glTF 2.0 (`.glb`):** Hierarchy, transforms, shared meshes, and native colors.
- **JSON glTF 2.0 (`.gltf`):** Self-contained JSON with embedded buffer and colors.
- **Binary STL (`.stl`):** Merged triangles for 3D printing and slicers.
- **Wavefront OBJ (`.obj`):** Merged mesh with named object groups per instance.

Choose **Entire model** or **Visible only** before clicking **Download**.

### Save snapshot

Click **Save image** to open the **Save snapshot** dialog:

- Pick a resolution preset (**Current**, **1280×720**, **1920×1080**, **2560×1440**, or **Custom** up to `4096×4096`, with **Lock aspect**).
- Optionally enable **Transparent background** or choose a viewport background swatch (**Theme**, **Dark**, **Light**, **White**).
- Click **Copy image** to copy the PNG to your clipboard or **Download PNG** to save it.

### Share view

Click **Share view** to generate a direct link or an **Embed iframe snippet**:

- Available for models loaded from a public HTTPS URL (or hosted demos).
- Optionally include the **current camera angle** and **section cut** state in the link.
- Local files are never uploaded, so they cannot produce a shareable link; to share a model, host it at a public HTTPS URL with CORS enabled and open it via **Open from URL**.
