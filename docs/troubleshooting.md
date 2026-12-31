# Troubleshooting

When a file cannot be decoded, the CARDIS viewer displays a classified error badge (for example `not-catia` or `remote-cors-error`) rather than a blank screen. Use this guide to resolve common issues.

For format compatibility and release coverage, see [Supported formats](supported-formats.md).

## Common decode errors

| Error class | What it means | What to try |
|---|---|---|
| `not-catia`, `not-a-catpart` | The file does not have a CATIA V5 (`V5_CFV2`) container header. | Verify the file was saved by **CATIA V5** as `.CATPart` or `.CATProduct` (not CATIA V4, 3DEXPERIENCE, STEP, or a renamed archive). |
| `truncated` | The file ends before the container data is complete. | Download or copy the file again and re-open it. |
| `empty-mesh`, `empty-geometry-store`, `missing-geometry-store`, `no-surface`, `no-facet-records`, `no-evaluable-surface`, `empty-vertex-pool` | The file contains no 3D surface that CARDIS can tessellate yet. | Check the **File details** and **Feature tree** panels (they still populate). If the part is wireframe-only, see [Wire-only parts](#wire-only-parts). Otherwise, report the issue with the file's CATIA version. |
| `unsupported-surface` | The part uses a surface representation not yet decoded. | Report the error class on GitHub; you do not need to attach your file. |
| `not-manifold`, `degenerate` | A mesh was produced, but it failed the mesh sanity check. | Report the issue with the error class and CATIA version. |
| `zip-limit-exceeded` | The `.zip` archive exceeds the browser's safety limit. | Unzip the archive on your computer and drop the extracted folder or `.CATProduct` + `.CATPart` files directly into the viewer. |
| `viewer-init` | The browser could not initialize the WebAssembly decoder. | Try an up-to-date Chrome, Firefox, Edge, or Safari, and ensure WebAssembly is enabled. |
| `webgl-unavailable`, `webgl-context-lost` | WebGL is unavailable or the browser reset the 3D graphics context. | Wait a moment for the context to restore, reload the page, or check that hardware acceleration / WebGL is enabled in your browser. |

## Missing `.CATProduct` part files

A `.CATProduct` stores the assembly hierarchy and transforms, while the 3D geometry lives in separate `.CATPart` files.

- If you drop only a `.CATProduct`, you will see a `missing-product-file` / `missing-file` error or an unresolved-parts banner in the **Assembly structure** panel.
- Click **Add missing parts** in the error panel (or drop the missing `.CATPart` files onto the viewer) to merge them into the open assembly.
- For multi-file assemblies, the most reliable workflow is to select the `.CATProduct` together with all of its `.CATPart` files, drop the containing folder, or package them into a single `.zip` archive.
- Parts whose transforms cannot be decoded are marked in the assembly tree rather than silently placed at the origin.

## CORS failures on URL import

When using **Open from URL**, your browser fetches the remote files directly.

- **`remote-cors-error`:** The remote server did not allow cross-origin browser requests. Configure the hosting server to send an `Access-Control-Allow-Origin` header (for example `*` or `https://madmanjohnsmith.github.io`), or download the files to your computer and drop them into the viewer locally.
- **`invalid-url-scheme`:** Only `https://` URLs are allowed (plus `http://localhost` and `http://127.0.0.1` for local development).
- **`remote-http-error`:** Confirm the URL is spelled correctly and publicly reachable without login cookies or authentication headers.
- **`remote-size-limit`:** Remote downloads are capped at **128 MiB per file** and **512 MiB total**. Download larger files locally and open them directly from disk.

## Wire-only parts

Some `.CATPart` files contain only sketches, points, or 3D wireframe curves with no solid or surface body.

- When CARDIS decodes wireframe geometry without a 3D surface, the viewer displays a banner noting `points and curves only — no 3D surface`.
- Use the **Curve overlay** toggle in the toolbar to inspect the decoded loops and curves.
- If a file has neither surfaces nor decodable curves, it reports an `empty-mesh` / `no-surface` error while still displaying container metadata in **File details**.

## Reporting a problem with pre-filled diagnostics

When a decode error occurs, click **Report a problem (pre-filled diagnostics)** in the error panel to open a pre-filled GitHub issue:

- The viewer includes the error class, diagnostic details, and viewer context automatically.
- **Privacy:** Local filenames, document names, and local file paths (`file://`, Windows `C:\...`, macOS/Linux home paths) are automatically redacted before the issue URL is built, and your CAD files are never uploaded.
- You can review and edit the pre-filled text on GitHub before submitting.
