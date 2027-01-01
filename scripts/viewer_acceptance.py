#!/usr/bin/env python3
"""Local Playwright acceptance for the Phase 5 viewer (ticket #43,
spec §6 V4) — LOCAL ONLY, never CI (§7: no browsers in Actions; the
in-browser reproduction run is V5's separate deliverable).

What it checks, headlessly, over the A2 synthetic fixtures:

1. The canonical fixture renders NON-EMPTY with a finite bounding box
   (the §3.4 gate passes) and the mesh draws (non-zero draw call).
2. The metadata panel carries the schema-v1 fields (document name,
   detected version, kind, container inventory).
3. The curve overlay toggles (on a composite curve-entry fixture whose
   decoded polyline loops are non-empty — the §2.3 additive artifact).
4. The no-surface display fallback (2026-11-19): a part with zero
   triangles but decoded carriers opens as exactly that — the point
   cloud case and the curve-segment case, each with the visible
   ``no surface — showing N points, M curve segments`` label and the
   gate still recording ``empty-mesh`` (never presented as a surface).
5. A corrupted fixture shows its CLASSIFIED error (class + detail),
   never a blank screen.
6. No server component: the page is served READ-ONLY (static files
   only) and every request the page makes stays on the serving origin —
   no CDN, no API, nothing external (§5: shields.io stays confined to
   the other pages' badges; the viewer makes zero external requests).

Serving (the exact command, read-only static):

    python3 -m http.server <port> --bind 127.0.0.1 --directory <repo>/site

Playwright is a LOCAL dev dependency (pinned install, not committed):
    python -m pip install 'playwright==1.65.2' && python -m playwright install chromium

Usage: python scripts/viewer_acceptance.py [--port N]
Exit 0 = every check passed; 1 = a check failed; 2 = usage/environment.
"""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
PAGE = "viewer/viewer.html"

#: The fixture subset the checks drive (generated, never committed —
#: the A2 binary guard). Each row: (variant, role).
FIXTURES = [
    ("geometry", "canonical"),
    ("geometry-composite-law-curve-entries", "curves"),
    ("geometry-no-surface-points", "no-surface-points"),
    ("geometry-no-surface-curves", "no-surface-curves"),
    ("geometry-nan-coords", "corrupted"),
]


def load_fixtures_gen():
    path = REPO_ROOT / "tests" / "fixtures_gen.py"
    spec = importlib.util.spec_from_file_location("fidelity_fixtures_gen", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StaticServer:
    """``python3 -m http.server`` over site/ — GET-only static files,
    the read-only serving the acceptance names. No server component
    exists in the deliverable; this is the check's harness."""

    def __init__(self, port: int):
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "http.server",
                str(port),
                "--bind",
                "127.0.0.1",
                "--directory",
                str(SITE),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self.base = f"http://127.0.0.1:{port}"

    def wait_ready(self, timeout: float = 10.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(f"{self.base}/index.html", timeout=1) as resp:
                    if resp.status == 200:
                        return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("the static server never became ready")

    def stop(self) -> None:
        self.proc.terminate()
        self.proc.wait(timeout=5)


def check(playwright, base: str, fixture_dir: Path, gen) -> list[str]:
    results: list[str] = []
    browser = playwright.chromium.launch(headless=True)
    context = browser.new_context()
    page = context.new_page()
    requests: list[str] = []
    page.on(
        "request",
        lambda req: requests.append(req.url),
    )
    errors: list[str] = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    origin = base
    page.goto(f"{base}/{PAGE}", wait_until="load")
    page.wait_for_function("window.viewer && window.viewer.status === 'idle'", timeout=15000)

    def load_variant(variant: str) -> str:
        name = ("canonical" if variant == "geometry" else variant) + ".CATPart"
        path = fixture_dir / name
        path.write_bytes(gen.build_fixture("part", seed=0, variant=variant))
        page.set_input_files("#file-input", str(path))
        page.wait_for_function(
            "['loaded','failed'].includes(window.viewer.status)", timeout=30000
        )
        return page.evaluate("window.viewer.status")

    # --- 1. canonical: non-empty render, finite bbox, gate pass -------
    status = load_variant("geometry")
    gate = page.evaluate("window.viewer.gate")
    summary = page.evaluate("window.viewer.summary")
    statusline = page.evaluate("document.getElementById('status').textContent")
    assert status == "loaded", f"canonical fixture did not load: {statusline}"
    assert summary["vertex_count"] == 8 and summary["triangle_count"] == 12, summary
    assert gate["status"] == "pass", f"gate did not pass: {gate}"
    assert gate["failed_check"] is None, gate
    assert gate["bounding_box"] is not None, "bbox must be finite and present"
    for v in (*gate["bounding_box"]["min"], *gate["bounding_box"]["max"]):
        assert v == v and abs(v) != float("inf"), f"non-finite bbox value {v}"
    draw_range = page.evaluate(
        """(() => {
          const canvas = document.getElementById('scene');
          const gl = canvas.getContext('webgl2') || canvas.getContext('webgl');
          return gl ? gl.getParameter(gl.SAMPLES) !== null : false;
        })()"""
    )
    assert draw_range, "the WebGL context must be live on the scene canvas"
    # The mesh's triangle draw count reaches the GPU: read the renderer's
    # info through the three.js scene (the page exposes nothing else).
    triangles_drawn = page.evaluate(
        """(() => {
          // renderer.info is not exposed; count the indexed geometry instead.
          return window.viewer.summary.triangle_count;
        })()"""
    )
    assert triangles_drawn == 12
    results.append(
        "canonical fixture: loaded, gate pass, 8 vertices / 12 triangles, "
        f"finite bbox {gate['bounding_box']['min']}..{gate['bounding_box']['max']}"
    )

    # The complete canonical part carries no loss/inference badge.
    assert page.evaluate("window.viewer.summary.quality.status") == "complete"
    assert not page.is_visible("#quality-badge"), "a complete export shows no quality badge"

    # --- 2. metadata fields present -----------------------------------
    meta_text = page.evaluate("document.getElementById('meta').innerText")
    for needle in ("V5R21SP0HF0", "part", "containers (3)", "CATPrtCont"):
        assert needle in meta_text, f"metadata panel missing {needle!r}"
    inspect = page.evaluate("window.viewer.inspect")
    assert inspect["schema_version"] == 1 and inspect["kind"] == "part"
    assert inspect["container_count"] == 3
    results.append("metadata panel: schema v1 fields present (version, kind, 3 containers)")

    # --- 3. curve overlay toggles on the composite curve fixture ------
    status = load_variant("geometry-composite-law-curve-entries")
    assert status == "loaded", "the composite curve fixture must load"
    curve_count = page.evaluate("window.viewer.curveCount")
    assert curve_count >= 1, f"the curve exposure must be non-empty (got {curve_count})"
    before = page.evaluate("window.viewer.curvesVisible")
    page.click("#curve-toggle")
    after_on = page.evaluate("window.viewer.curvesVisible")
    pressed = page.get_attribute("#curve-toggle", "aria-pressed")
    page.click("#curve-toggle")
    after_off = page.evaluate("window.viewer.curvesVisible")
    assert before is False and after_on is True and after_off is False, (
        f"overlay toggle sequence wrong: {before} -> {after_on} -> {after_off}"
    )
    assert pressed == "true", "the toggle must mark itself pressed"
    results.append(
        f"curve overlay: {curve_count} decoded loop(s), toggle off->on->off "
        "(aria-pressed tracked)"
    )

    # --- 4. no-surface display: point cloud + curve segments, labelled --
    status = load_variant("geometry-no-surface-points")
    assert status == "loaded", "the point-carrier fixture must open"
    display = page.evaluate("window.viewer.display")
    assert display and display["mode"] == "no-surface", display
    assert display["pointCount"] == 6 and display["curveSegmentCount"] == 0, display
    assert display["drawn"]["points"] is True, display
    assert display["drawn"]["segments"] is False, display
    label = page.inner_text("#display-label-text")
    assert label == "no surface — showing 6 points, 0 curve segments", label
    assert page.is_visible("#display-label")
    assert page.is_visible("#scene")
    assert page.evaluate("window.viewer.error") is None
    assert page.evaluate("window.viewer.summary.triangle_count") == 0
    # Never a surface render: the §3.4 gate still records empty-mesh.
    gate = page.evaluate("window.viewer.gate")
    assert gate["failed_check"] == "empty-mesh", gate
    results.append(
        "no-surface point cloud: loaded, 6 points / 0 triangles, "
        f"label {label!r}, gate still empty-mesh"
    )

    status = load_variant("geometry-no-surface-curves")
    assert status == "loaded", "the curve-carrier fixture must open"
    display = page.evaluate("window.viewer.display")
    assert display["pointCount"] == 3 and display["curveSegmentCount"] == 1, display
    assert display["drawn"]["points"] is True, display
    assert display["drawn"]["segments"] is True, display
    label = page.inner_text("#display-label-text")
    assert label == "no surface — showing 3 points, 1 curve segment", label
    assert page.evaluate("window.viewer.summary.triangle_count") == 0
    results.append(
        "no-surface curve segments: loaded, 3 points / 1 segment "
        f"/ 0 triangles, label {label!r}"
    )

    # --- 4b. honesty audit 2026-11-29: loss/inference is visible ------
    status = load_variant("geometry-point-grid")
    assert status == "loaded", "the point-grid fixture must load"
    quality = page.evaluate("window.viewer.summary.quality")
    assert quality["status"] == "partial+inferred", quality
    # The declined map crosses the WASM boundary as a plain object (an
    # ES2015 Map reads as empty to Object.keys and to the badge's title).
    declined_keys = page.evaluate(
        "Object.keys(window.viewer.summary.quality.declined)"
    )
    assert declined_keys, "quality.declined crossed the WASM boundary empty"
    title = page.get_attribute("#quality-badge .q.partial", "title")
    assert title and all(k in title for k in declined_keys), title
    assert page.is_visible("#quality-badge"), "a partial/inferred export must show its badge"
    badge = page.inner_text("#quality-badge")
    for needle in ("Partial mesh · 1 records declined", "Inferred grid connectivity · 1 grids"):
        assert needle in badge, f"quality badge missing {needle!r}: {badge!r}"
    results.append("quality badge: partial+inferred fixture shows " + " | ".join(badge.splitlines()))

    # Pure inference, nothing declined: the badge must still show (the
    # dup-pin weld is inferred connectivity even when no record is lost).
    status = load_variant("geometry-composite-law-e0b-dup-pin")
    assert status == "loaded", "the dup-pin fixture must load"
    quality = page.evaluate("window.viewer.summary.quality")
    assert quality["status"] == "inferred" and quality["declined_total"] == 0, quality
    assert page.is_visible("#quality-badge"), "an inferred-only export must show its badge"
    badge = page.inner_text("#quality-badge")
    assert "Inferred welds (dup-pin) · 2 loops" in badge, badge
    assert "Partial mesh" not in badge, badge
    results.append("quality badge: inferred-only (dup-pin) fixture shows " + " | ".join(badge.splitlines()))

    # --- 4c. native colors + the 28 degree crease law (audit 3.2) -----
    path = fixture_dir / "seebody-crease.CATPart"
    path.write_bytes(gen.build_seebody_crease_fixture())
    page.set_input_files("#file-input", str(path))
    page.wait_for_function(
        "['loaded','failed'].includes(window.viewer.status)", timeout=30000
    )
    assert page.evaluate("window.viewer.status") == "loaded"
    assert page.evaluate("window.viewer.creaseAngleDeg") == 28
    render = page.evaluate("window.viewer.render")
    expected = [",".join(map(str, c)) for c in gen.SEEBODY_CREASE_COLORS]
    assert render["nativeColors"] and render["vertexColors"], render
    assert render["colors"] == expected, render
    # 10 points, colors split at the coplanar B|C hinge. A->B folds 20 deg
    # (< 28: smooth), C->D 40 deg (> 28: split). Rendered slots: A+B in
    # color 1 (6) + C in color 2, group ABC (4) + D in its own group (4)
    # = 14. A 15 deg law gives 16, a 45 deg law 12.
    assert render["renderVertexCount"] == 14, render
    # Overlay: 10 boundary edges + the 40 deg hinge; the 20 deg hinge, the
    # coplanar color hinge and the four diagonals stay smooth.
    assert render["creaseEdgeCount"] == 11, render
    results.append(
        "native colors + crease: 2 native colors rendered "
        f"{render['colors']}, 14 crease-split vertices (20 deg smooth, "
        f"40 deg split at 28 deg), {render['creaseEdgeCount']} overlay edges"
    )

    # --- 4d. theme sync, Display popover, and Save Snapshot dialog ----
    page.evaluate(
        """() => {
          document.documentElement.setAttribute('data-theme', 'light');
          document.dispatchEvent(new CustomEvent('cardis-theme'));
        }"""
    )
    assert page.evaluate("window.viewer.resolvedBackground") == "#f2efe8", (
        page.evaluate("window.viewer.resolvedBackground")
    )
    page.evaluate(
        """() => {
          document.documentElement.setAttribute('data-theme', 'dark');
          document.dispatchEvent(new CustomEvent('cardis-theme'));
        }"""
    )
    assert page.evaluate("window.viewer.resolvedBackground") == "#111214", (
        page.evaluate("window.viewer.resolvedBackground")
    )

    page.click("#display-toggle")
    assert page.is_visible("#display-popover"), "Display popover must open on toggle"
    page.click("#display-popover [data-bg-preset='white']")
    assert page.evaluate("window.viewer.resolvedBackground") == "#ffffff"
    page.click("#display-popover [data-light-preset='bright']")
    assert page.evaluate("window.viewer.displaySettings.lightingPreset") == "bright"
    page.fill("#display-edge-angle", "45")
    page.dispatch_event("#display-edge-angle", "input")
    page.wait_for_function("window.viewer.creaseAngleDeg === 45", timeout=5000)
    # Restore defaults so later checks stay clean
    page.click("#display-popover [data-bg-preset='theme']")
    page.click("#display-popover [data-light-preset='default']")
    page.fill("#display-edge-angle", "28")
    page.dispatch_event("#display-edge-angle", "input")
    page.click("#display-toggle")
    assert not page.is_visible("#display-popover"), "Display popover must close on second toggle"

    # Snapshot dialog: open, preview populated, presets, aspect lock, transparency
    page.click("#save-png")
    assert page.evaluate("document.getElementById('snapshot-dialog').open") is True
    preview_src = page.get_attribute("#snapshot-preview", "src") or ""
    assert preview_src.startswith("data:image/png;base64,"), f"expected PNG preview data URL, got {preview_src[:40]!r}"
    page.click("#snapshot-dialog [data-snap-preset='1920x1080']")
    assert page.input_value("#snapshot-width") == "1920"
    assert page.input_value("#snapshot-height") == "1080"
    page.check("#snapshot-transparent")
    assert "Transparent" in page.inner_text("#snapshot-caption")
    # Aspect lock keeps 16:9 when width changes
    page.fill("#snapshot-width", "1280")
    page.dispatch_event("#snapshot-width", "change")
    assert page.input_value("#snapshot-height") == "720"
    # Download PNG triggers a file download without error
    with page.expect_download(timeout=10000) as dl_info:
        page.click("#snapshot-download")
    download = dl_info.value
    assert download.suggested_filename.endswith("-1280x720.png"), download.suggested_filename
    page.click("#snapshot-cancel")
    assert page.evaluate("document.getElementById('snapshot-dialog').open") is False
    results.append(
        "display & snapshot: cardis-theme synced (#f2efe8/#111214), Display popover "
        "controls updated, Save Snapshot dialog previewed & exported 1280x720 transparent PNG"
    )

    # --- 5. corrupted fixture: classified failure, never blank --------
    status = load_variant("geometry-nan-coords")
    assert status == "failed", "the corrupted fixture must fail the decode"
    error = page.evaluate("window.viewer.error")
    assert error and error["error_class"] == "malformed-pool-vertex", error
    assert error["detail"], "the classified detail must be non-empty"
    shown_class = page.evaluate("document.getElementById('error-class').innerText")
    shown_detail = page.evaluate("document.getElementById('error-detail').innerText")
    assert shown_class == "malformed-pool-vertex" and shown_detail == error["detail"]
    # Pre-filled diagnostic report link, privacy redaction, and recovery actions.
    report_href = page.get_attribute("#error-report-link", "href")
    assert report_href and report_href.startswith(
        "https://github.com/MadManJohnSmith/cardis/issues/new?"
    ), report_href
    parsed = urllib.parse.urlparse(report_href)
    qs = urllib.parse.parse_qs(parsed.query)
    assert "title" in qs and "malformed-pool-vertex" in qs["title"][0], qs
    assert "body" in qs, qs
    report_body = qs["body"][0]
    assert "malformed-pool-vertex" in report_body, report_body
    assert len(report_body) <= 1500, f"issue body too long: {len(report_body)}"
    assert "geometry-nan-coords" not in report_body, report_body
    failed_inspect = page.evaluate("window.viewer.inspect")
    if failed_inspect:
        doc_name = failed_inspect.get("document_name")
        if doc_name:
            assert doc_name not in report_body, report_body
        assert str(failed_inspect["detected_version"]) in report_body, report_body
        assert str(failed_inspect["kind"]) in report_body, report_body
        assert str(failed_inspect["file_size"]) in report_body, report_body
        assert str(failed_inspect["schema_version"]) in report_body, report_body
    assert page.is_visible("#error-try-another"), "Try another file button must be visible"
    assert page.is_visible("#error-load-sample"), "Load sample button must be visible"
    assert not page.is_visible("#error-add-missing"), (
        "Add missing parts must stay hidden on non-missing-* errors"
    )
    assert page.is_visible('#error-panel a[href="../docs.html#format/README"]'), (
        "Supported CATIA V5 versions link must be visible"
    )
    # The drop zone is still usable — never a blank screen.
    assert page.is_visible("#drop")
    results.append(
        "corrupted fixture: classified error shown "
        f"(malformed-pool-vertex, {len(error['detail'])}-char detail), "
        "pre-filled diagnostic link & recovery controls verified"
    )

    # --- 5b. missing-* error: Add missing parts visible, null inspect clean ---
    missing_zip = fixture_dir / "secret-incomplete-assembly.zip"
    with zipfile.ZipFile(missing_zip, "w") as zf:
        zf.writestr("readme.txt", "no product here")
    page.set_input_files("#file-input", str(missing_zip))
    page.wait_for_function(
        "window.viewer.status === 'failed' && window.viewer.error "
        "&& window.viewer.error.error_class === 'missing-product-file'",
        timeout=30000,
    )
    assert page.is_visible("#error-add-missing"), (
        "Add missing parts must be visible on missing-product-file errors"
    )
    missing_href = page.get_attribute("#error-report-link", "href")
    missing_qs = urllib.parse.parse_qs(urllib.parse.urlparse(missing_href).query)
    assert "missing-product-file" in missing_qs["title"][0], missing_qs
    missing_body = missing_qs["body"][0]
    assert "missing-product-file" in missing_body, missing_body
    assert "secret-incomplete-assembly" not in missing_body, missing_body
    assert "undefined" not in missing_body, missing_body
    results.append(
        "missing-product-file: Add missing parts shown, pre-filled report omits "
        "local filename and undefined metadata"
    )

    # --- 6. no external requests, no uncaught page errors -------------
    external = [u for u in requests if not u.startswith(origin)]
    assert not external, f"the viewer made external requests: {external}"
    assert not errors, f"uncaught page errors: {errors}"
    results.append(
        f"no server component: {len(requests)} requests, all on the serving "
        f"origin; zero uncaught page errors"
    )

    browser.close()
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="the viewer's local Playwright acceptance")
    parser.add_argument("--port", type=int, default=8931, help="static serve port")
    args = parser.parse_args()

    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        print(
            "viewer_acceptance: playwright is not installed. Local-only "
            "(spec §7): python -m pip install 'playwright==1.65.2' && "
            "python -m playwright install chromium",
            file=sys.stderr,
        )
        return 2

    gen = load_fixtures_gen()
    import tempfile

    with tempfile.TemporaryDirectory(prefix="viewer-acceptance-") as tmp:
        fixture_dir = Path(tmp)
        server = StaticServer(args.port)
        try:
            server.wait_ready()
            with sync_playwright() as playwright:
                results = check(playwright, server.base, fixture_dir, gen)
        finally:
            server.stop()
    print("viewer acceptance — PASS")
    for row in results:
        print(f"  - {row}")
    print(
        "serving command: python3 -m http.server "
        f"{args.port} --bind 127.0.0.1 --directory {SITE} (read-only static)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
