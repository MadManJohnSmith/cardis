"""Accessibility regression tests for the 3D viewer scene loader (#scene-loader).

Covers WCAG 2.2 compliance on both English (``site/viewer/viewer.html``) and
Spanish (``site/es/viewer.html``) viewer pages in light and dark themes:

- SC 1.1.1 Non-text Content (Level A) & SC 4.1.2 Name, Role, Value (Level A):
  ``#scene-loader-bar`` (``role="progressbar"``) references ``#scene-loader-title``
  via ``aria-labelledby="scene-loader-title"`` (WCAG Techniques ARIA10, ARIA16).
- SC 2.4.11 Focus Not Obscured (Minimum) (Level AA): while ``#scene-loader``
  covers ``#scene-wrap``, ``#scene`` is marked ``inert`` with ``tabindex="-1"``
  so keyboard focus cannot land on the obscured canvas, and regains
  ``inert = false`` and ``tabindex="0"`` when ``#scene-loader`` is hidden.
"""

from __future__ import annotations

import functools
import http.server
import json
import threading
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path

import pytest

from fixtures_gen import build_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"

VIEWER_PAGES = [
    (
        "viewer/viewer.html",
        "Loading S42 submarine mesh preview…",
    ),
    (
        "es/viewer.html",
        "Cargando la vista previa del submarino S42…",
    ),
]


class _SceneLoaderParser(HTMLParser):
    """Inspect #scene, #scene-loader, #scene-loader-title, and #scene-loader-bar."""

    def __init__(self) -> None:
        super().__init__()
        self.elements: dict[str, dict[str, str | None]] = {}
        self._in_title = False
        self.title_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        el_id = attr_map.get("id")
        if el_id in {"scene", "scene-loader", "scene-loader-title", "scene-loader-bar"}:
            self.elements[el_id] = attr_map
        if el_id == "scene-loader-title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if self._in_title:
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text.append(data)


class _HeldManifestHandler(http.server.SimpleHTTPRequestHandler):
    """Serve ``site/`` while holding ``/test-held-manifest.json`` until released."""

    release_event: threading.Event
    manifest_bytes: bytes
    part_bytes: bytes

    def do_GET(self) -> None:  # noqa: N802
        req_path = urllib.parse.urlsplit(self.path).path
        if req_path == "/test-held-manifest.json":
            self.release_event.wait(timeout=15)
            try:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(self.manifest_bytes)))
                self.end_headers()
                self.wfile.write(self.manifest_bytes)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if req_path == "/test-held-part.CATPart":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(self.part_bytes)))
            self.end_headers()
            self.wfile.write(self.part_bytes)
            return
        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:
        return


class _HeldManifestServer:
    """Background HTTP server that serves ``site/`` and holds a flat-assembly manifest."""

    def __init__(self) -> None:
        self.release_event = threading.Event()
        part_bytes = build_fixture("part", seed=0, variant="geometry")
        manifest = {
            "schema": "catpart-viewer-flat-assembly-v1",
            "title": "Test loader assembly",
            "coordinate_frame": "mesh-assembly-world",
            "instances": [
                {
                    "instance_name": "Part.1",
                    "part_number": "Part",
                    "source_url": "/test-held-part.CATPart",
                    "placement_status": "identity",
                }
            ],
        }
        manifest_bytes = json.dumps(manifest).encode("utf-8")
        handler_cls = type(
            "_BoundHeldManifestHandler",
            (_HeldManifestHandler,),
            {
                "release_event": self.release_event,
                "manifest_bytes": manifest_bytes,
                "part_bytes": part_bytes,
            },
        )
        handler = functools.partial(handler_cls, directory=str(SITE))
        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._httpd.daemon_threads = True
        port = self._httpd.server_address[1]
        self.base = f"http://127.0.0.1:{port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def release(self) -> None:
        self.release_event.set()

    def stop(self) -> None:
        self.release_event.set()
        self._httpd.shutdown()
        self._httpd.server_close()


@pytest.mark.parametrize("page_path, expected_title", VIEWER_PAGES)
def test_scene_loader_progressbar_has_localized_accessible_name(
    page_path: str, expected_title: str
) -> None:
    """Verify #scene-loader-bar references #scene-loader-title via aria-labelledby."""
    parser = _SceneLoaderParser()
    parser.feed((SITE / page_path).read_text(encoding="utf-8"))

    assert "scene-loader" in parser.elements, f"{page_path}: missing #scene-loader"
    assert "scene-loader-title" in parser.elements, f"{page_path}: missing #scene-loader-title"
    assert "scene-loader-bar" in parser.elements, f"{page_path}: missing #scene-loader-bar"
    assert "scene" in parser.elements, f"{page_path}: missing #scene"

    bar = parser.elements["scene-loader-bar"]
    assert bar.get("role") == "progressbar"
    assert bar.get("aria-labelledby") == "scene-loader-title"
    assert bar.get("aria-valuemin") == "0"
    assert bar.get("aria-valuemax") == "100"
    assert bar.get("aria-valuenow") == "0"

    assert "".join(parser.title_text).strip() == expected_title
    assert parser.elements["scene"].get("tabindex") == "0"


@pytest.mark.parametrize("page_path, expected_title", VIEWER_PAGES)
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_scene_loader_makes_canvas_inert_and_restores_focusability(
    page_path: str, expected_title: str, theme: str
) -> None:
    """In headless Chromium, verify #scene is inert/unfocusable while #scene-loader is visible
    and regains tabindex="0" and focusability when #scene-loader hides."""
    playwright_sync = pytest.importorskip("playwright.sync_api")

    server = _HeldManifestServer()
    try:
        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(color_scheme=theme)
            page = context.new_page()
            page.add_init_script(f'localStorage.setItem("cardis-theme", "{theme}");')

            page.goto(
                f"{server.base}/{page_path}?flatAssembly=/test-held-manifest.json",
                wait_until="domcontentloaded",
            )
            page.wait_for_function(
                """() => {
                  const loader = document.getElementById('scene-loader');
                  return Boolean(loader && !loader.hidden);
                }""",
                timeout=15000,
            )

            # While #scene-loader is visible: progressbar is labeled and #scene is inert.
            during_load = page.evaluate(
                """() => {
                  const canvas = document.getElementById('scene');
                  const bar = document.getElementById('scene-loader-bar');
                  const title = document.getElementById('scene-loader-title');
                  canvas.focus();
                  return {
                    loaderHidden: document.getElementById('scene-loader').hidden,
                    barRole: bar.getAttribute('role'),
                    barLabelledBy: bar.getAttribute('aria-labelledby'),
                    titleText: title.textContent.trim(),
                    canvasInert: canvas.inert,
                    canvasTabIndex: canvas.getAttribute('tabindex'),
                    canvasFocusedAfterAttempt: document.activeElement === canvas,
                  };
                }"""
            )
            assert during_load["loaderHidden"] is False
            assert during_load["barRole"] == "progressbar"
            assert during_load["barLabelledBy"] == "scene-loader-title"
            assert during_load["titleText"] == expected_title
            assert during_load["canvasInert"] is True
            assert during_load["canvasTabIndex"] == "-1"
            assert during_load["canvasFocusedAfterAttempt"] is False

            # Tabbing through the page must not land on #scene while covered.
            for _ in range(30):
                page.keyboard.press("Tab")
                assert not page.evaluate(
                    "document.activeElement && document.activeElement.id === 'scene'"
                ), f"Tab focused obscured #scene while #scene-loader was visible on {page_path} ({theme})"

            # Release the held manifest fetch so loading completes and hideSceneLoader runs.
            server.release()
            page.wait_for_function(
                """() => {
                  const loader = document.getElementById('scene-loader');
                  return Boolean(loader && loader.hidden);
                }""",
                timeout=20000,
            )

            after_load = page.evaluate(
                """() => {
                  const canvas = document.getElementById('scene');
                  const activeBeforeFocus = document.activeElement ? document.activeElement.id : null;
                  canvas.focus();
                  return {
                    loaderHidden: document.getElementById('scene-loader').hidden,
                    canvasHidden: canvas.hidden,
                    canvasInert: canvas.inert,
                    canvasTabIndex: canvas.getAttribute('tabindex'),
                    activeBeforeFocus,
                    canvasFocusedAfterRestore: document.activeElement === canvas,
                  };
                }"""
            )
            assert after_load["loaderHidden"] is True
            assert after_load["canvasHidden"] is False
            assert after_load["canvasInert"] is False
            assert after_load["canvasTabIndex"] == "0"
            assert after_load["activeBeforeFocus"] != "scene"
            assert after_load["canvasFocusedAfterRestore"] is True

            browser.close()
    finally:
        server.stop()


def test_scene_loader_blurs_and_restores_canvas_focus() -> None:
    """When #scene holds focus before showSceneLoader opens, it is blurred while
    covered and regains focus on hideSceneLoader if focus stayed on document.body."""
    playwright_sync = pytest.importorskip("playwright.sync_api")

    server = _HeldManifestServer()
    try:
        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(color_scheme="dark")
            page = context.new_page()
            page.add_init_script(
                """
                document.addEventListener('readystatechange', () => {
                  if (document.readyState === 'interactive') {
                    const canvas = document.getElementById('scene');
                    if (canvas) {
                      canvas.focus();
                      window.__canvasFocusedBeforeLoader = document.activeElement === canvas;
                    }
                  }
                });
                """
            )

            page.goto(
                f"{server.base}/viewer/viewer.html?flatAssembly=/test-held-manifest.json",
                wait_until="domcontentloaded",
            )
            page.wait_for_function(
                """() => {
                  const loader = document.getElementById('scene-loader');
                  return Boolean(loader && !loader.hidden);
                }""",
                timeout=15000,
            )

            during_load = page.evaluate(
                """() => {
                  const canvas = document.getElementById('scene');
                  return {
                    focusedBeforeLoader: Boolean(window.__canvasFocusedBeforeLoader),
                    activeElementTag: document.activeElement ? document.activeElement.tagName : null,
                    canvasFocusedDuringLoad: document.activeElement === canvas,
                    canvasInert: canvas.inert,
                    canvasTabIndex: canvas.getAttribute('tabindex'),
                  };
                }"""
            )
            assert during_load["focusedBeforeLoader"] is True
            assert during_load["canvasFocusedDuringLoad"] is False
            assert during_load["activeElementTag"] == "BODY"
            assert during_load["canvasInert"] is True
            assert during_load["canvasTabIndex"] == "-1"

            # Release manifest: onProgress calls showSceneLoader again, then finally calls hideSceneLoader.
            server.release()
            page.wait_for_function(
                """() => {
                  const loader = document.getElementById('scene-loader');
                  return Boolean(loader && loader.hidden);
                }""",
                timeout=20000,
            )

            after_load = page.evaluate(
                """() => {
                  const canvas = document.getElementById('scene');
                  return {
                    canvasInert: canvas.inert,
                    canvasTabIndex: canvas.getAttribute('tabindex'),
                    canvasFocusedAfterHide: document.activeElement === canvas,
                  };
                }"""
            )
            assert after_load["canvasInert"] is False
            assert after_load["canvasTabIndex"] == "0"
            assert after_load["canvasFocusedAfterHide"] is True

            browser.close()
    finally:
        server.stop()
