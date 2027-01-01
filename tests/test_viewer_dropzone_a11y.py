"""Accessibility and keyboard regression tests for the 3D viewer dropzone (#drop).

Covers WCAG 2.2 compliance on both English (``site/viewer/viewer.html``) and
Spanish (``site/es/viewer.html``) viewer pages in light and dark themes:

- SC 2.1.1 Keyboard (Level A): ``#drop`` is a native ``<button type="button">``
  that activates ``#file-input`` on Enter and Space without custom keydown
  handlers.
- SC 2.5.3 Label in Name (Level A): ``#drop`` omits ``aria-label`` so its
  accessible name matches the visible text in both default and ``.compact``
  states (with a localized ``.drop-compact-label`` instead of ``::before``).
- SC 2.4.7 Focus Visible (Level AA): ``.drop:focus-visible`` inherits the
  shared outline from ``site/style.css`` while preserving ``border-radius: 12px``.
"""

from __future__ import annotations

import base64
import importlib.util
import re
import socket
from html.parser import HTMLParser
from pathlib import Path

import pytest

from fixtures_gen import build_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
ACCEPTANCE_SCRIPT = REPO_ROOT / "scripts" / "viewer_acceptance.py"

VIEWER_PAGES = [
    (
        "viewer/viewer.html",
        "Drop a .CATPart, .CATProduct, or .zip here",
        "Load another .CATPart, .CATProduct, or .zip — click or drop here.",
    ),
    (
        "es/viewer.html",
        "Suelta aquí un .CATPart, .CATProduct o .zip",
        "Cargar otro .CATPart, .CATProduct o .zip — haz clic o suelta aquí.",
    ),
]


class _DropzoneParser(HTMLParser):
    """Inspect #drop, its descendants, and #file-input without external deps."""

    def __init__(self) -> None:
        super().__init__()
        self.drop_tag: str | None = None
        self.drop_attrs: dict[str, str | None] = {}
        self.drop_depth = 0
        self.descendant_tags: list[str] = []
        self.file_input_found = False
        self.file_input_inside_drop = False
        self.compact_label_depth = 0
        self.compact_label_text: list[str] = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if attr_map.get("id") == "file-input":
            self.file_input_found = True
            if self.drop_depth > 0:
                self.file_input_inside_drop = True
        if self.drop_depth > 0:
            self.descendant_tags.append(tag)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if attr_map.get("id") == "file-input":
            self.file_input_found = True
            if self.drop_depth > 0:
                self.file_input_inside_drop = True

        if attr_map.get("id") == "drop":
            self.drop_tag = tag
            self.drop_attrs = attr_map
            self.drop_depth = 1
            return

        if self.drop_depth > 0:
            self.descendant_tags.append(tag)
            if tag not in {"input", "br", "img", "hr", "meta", "link"}:
                self.drop_depth += 1
            classes = (attr_map.get("class") or "").split()
            if "drop-compact-label" in classes:
                self.compact_label_depth = 1
            elif self.compact_label_depth > 0:
                self.compact_label_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self.compact_label_depth > 0:
            self.compact_label_depth -= 1
        if self.drop_depth > 0:
            self.drop_depth -= 1

    def handle_data(self, data: str) -> None:
        if self.compact_label_depth > 0:
            self.compact_label_text.append(data)


def _load_acceptance_runner():
    spec = importlib.util.spec_from_file_location("viewer_acceptance", ACCEPTANCE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("page_path, _default_label, compact_label", VIEWER_PAGES)
def test_dropzone_markup_is_accessible_native_button(
    page_path: str, _default_label: str, compact_label: str
) -> None:
    """Verify #drop is a native <button type="button"> with valid phrasing content."""
    parser = _DropzoneParser()
    parser.feed((SITE / page_path).read_text(encoding="utf-8"))

    assert parser.drop_tag == "button", f"{page_path}: #drop must be <button>"
    assert parser.drop_attrs.get("type") == "button"
    assert "role" not in parser.drop_attrs
    assert "tabindex" not in parser.drop_attrs
    assert "aria-label" not in parser.drop_attrs

    assert parser.file_input_found, f"{page_path}: #file-input must exist"
    assert not parser.file_input_inside_drop, f"{page_path}: #file-input must not be nested inside <button>"

    forbidden_tags = {"div", "p", "input", "button", "a"}
    found_forbidden = forbidden_tags.intersection(parser.descendant_tags)
    assert not found_forbidden, f"{page_path}: invalid elements inside <button id='drop'>: {found_forbidden}"

    assert "".join(parser.compact_label_text).strip() == compact_label


def test_dropzone_css_preserves_focus_ring_and_button_reset() -> None:
    """Verify viewer.css resets native button styling without hiding :focus-visible."""
    css = (SITE / "viewer" / "viewer.css").read_text(encoding="utf-8")

    drop_rule = re.search(r"\.drop\s*\{([^}]*)\}", css)
    assert drop_rule is not None
    drop_body = drop_rule.group(1)
    for prop in ("display: block", "width: 100%", "background: transparent", "color: inherit", "font: inherit"):
        assert prop in drop_body, f".drop missing {prop!r}"

    focus_rules = re.findall(r"[^\n]*\.drop:focus-visible[^\n]*\{[^}]*\}", css)
    assert focus_rules, "expected .drop:focus-visible styling in viewer.css"
    for rule in focus_rules:
        assert "outline: none" not in rule, f"focus ring suppressed in: {rule}"
        assert "outline: 0" not in rule, f"focus ring suppressed in: {rule}"
    assert any("border-radius: 12px" in rule for rule in focus_rules)

    assert ".drop.compact .drop-inner::before" not in css
    assert ".drop-compact-label" in css


@pytest.mark.parametrize("page_path, default_label, compact_label", VIEWER_PAGES)
@pytest.mark.parametrize("theme", ["dark", "light"])
def test_dropzone_keyboard_focus_activation_and_drag_drop(
    page_path: str, default_label: str, compact_label: str, theme: str
) -> None:
    """In headless Chromium, verify Tab focus ring, Enter/Space activation,
    drag-and-drop loading, and Label-in-Name in default and compact states."""
    playwright_sync = pytest.importorskip("playwright.sync_api")

    runner = _load_acceptance_runner()
    fixture_bytes = build_fixture("part", seed=0, variant="geometry")
    fixture_b64 = base64.b64encode(fixture_bytes).decode("ascii")

    server = runner.StaticServer(_find_free_port())
    try:
        server.wait_ready()
        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(color_scheme=theme)
            page = context.new_page()
            page.add_init_script(f'localStorage.setItem("cardis-theme", "{theme}");')
            page.goto(f"{server.base}/{page_path}", wait_until="load")
            page.wait_for_function("window.viewer && window.viewer.status === 'idle'", timeout=15000)

            # 1. Tab navigation reaches #drop with a visible focus ring and 12px radius.
            reached_drop = False
            for _ in range(30):
                page.keyboard.press("Tab")
                if page.evaluate("document.activeElement && document.activeElement.id === 'drop'"):
                    reached_drop = True
                    break
            assert reached_drop, f"Tab never reached #drop on {page_path} ({theme})"

            focus_metrics = page.evaluate(
                """() => {
                  const el = document.getElementById('drop');
                  const cs = getComputedStyle(el);
                  const compact = el.querySelector('.drop-compact-label');
                  return {
                    tag: el.tagName,
                    type: el.getAttribute('type'),
                    ariaLabel: el.getAttribute('aria-label'),
                    matchesFocusVisible: el.matches(':focus-visible'),
                    outlineStyle: cs.outlineStyle,
                    outlineWidth: parseFloat(cs.outlineWidth) || 0,
                    borderRadius: cs.borderRadius,
                    compactDisplay: getComputedStyle(compact).display,
                    visibleText: el.innerText.replace(/\\s+/g, ' ').trim(),
                  };
                }"""
            )
            assert focus_metrics["tag"] == "BUTTON"
            assert focus_metrics["type"] == "button"
            assert focus_metrics["ariaLabel"] is None
            assert focus_metrics["matchesFocusVisible"] is True
            assert focus_metrics["outlineStyle"] != "none"
            assert focus_metrics["outlineWidth"] >= 2.0
            assert focus_metrics["borderRadius"] == "12px"
            assert focus_metrics["compactDisplay"] == "none"
            assert default_label in focus_metrics["visibleText"]
            assert compact_label not in focus_metrics["visibleText"]

            # 2. Enter and Space trigger #file-input click via native button activation.
            page.evaluate(
                """() => {
                  window.__fileInputClicks = 0;
                  const input = document.getElementById('file-input');
                  input.addEventListener('click', (ev) => {
                    window.__fileInputClicks += 1;
                    ev.preventDefault();
                  });
                }"""
            )
            page.keyboard.press("Enter")
            assert page.evaluate("window.__fileInputClicks") == 1, "Enter did not trigger #file-input"

            page.keyboard.press("Space")
            assert page.evaluate("window.__fileInputClicks") == 2, "Space did not trigger #file-input"

            # 3. Drag-and-drop loads a .CATPart and switches #drop to .compact state.
            page.evaluate(
                """(b64) => {
                  const raw = atob(b64);
                  const bytes = new Uint8Array(raw.length);
                  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
                  const file = new File([bytes], 'canonical.CATPart', { type: 'application/octet-stream' });
                  const dt = new DataTransfer();
                  dt.items.add(file);
                  const drop = document.getElementById('drop');
                  drop.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  drop.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
                }""",
                fixture_b64,
            )
            page.wait_for_function("window.viewer.status === 'loaded'", timeout=30000)

            compact_metrics = page.evaluate(
                """() => {
                  const el = document.getElementById('drop');
                  const compact = el.querySelector('.drop-compact-label');
                  const lines = Array.from(el.querySelectorAll('.drop-line'));
                  return {
                    isCompact: el.classList.contains('compact'),
                    compactDisplay: getComputedStyle(compact).display,
                    allDefaultLinesHidden: lines.every((n) => getComputedStyle(n).display === 'none'),
                    visibleText: el.innerText.replace(/\\s+/g, ' ').trim(),
                  };
                }"""
            )
            assert compact_metrics["isCompact"] is True
            assert compact_metrics["compactDisplay"] == "block"
            assert compact_metrics["allDefaultLinesHidden"] is True
            assert compact_metrics["visibleText"] == compact_label

            browser.close()
    finally:
        server.stop()


@pytest.mark.parametrize(
    "page_path, expected_overlay_title",
    [
        ("viewer/viewer.html", "Drop anywhere on the 3D stage"),
        ("es/viewer.html", "Suelta en cualquier lugar del visor 3D"),
    ],
)
def test_stage_viewport_drop_overlay_and_window_drop_guard(
    page_path: str, expected_overlay_title: str
) -> None:
    """Verify full-stage drag overlay over #scene, repeat drop on #scene without
    navigation, nested child drag stability, and window drop guard outside .stage."""
    playwright_sync = pytest.importorskip("playwright.sync_api")

    runner = _load_acceptance_runner()
    fixture_bytes = build_fixture("part", seed=0, variant="geometry")
    fixture_b64 = base64.b64encode(fixture_bytes).decode("ascii")

    server = runner.StaticServer(_find_free_port())
    try:
        server.wait_ready()
        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context()
            page = context.new_page()
            initial_url = f"{server.base}/{page_path}"
            page.goto(initial_url, wait_until="load")
            page.wait_for_function("window.viewer && window.viewer.status === 'idle'", timeout=15000)

            # 1. Load initial model via #drop.
            page.evaluate(
                """(b64) => {
                  const raw = atob(b64);
                  const bytes = new Uint8Array(raw.length);
                  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
                  const file = new File([bytes], 'first.CATPart', { type: 'application/octet-stream' });
                  const dt = new DataTransfer();
                  dt.items.add(file);
                  const drop = document.getElementById('drop');
                  drop.dispatchEvent(new DragEvent('dragenter', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  drop.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
                }""",
                fixture_b64,
            )
            page.wait_for_function("window.viewer.status === 'loaded' && window.viewer.fileName === 'first.CATPart'", timeout=30000)

            # 2. Dragging over #scene shows #stage-drop-overlay with pointer-events: none
            #    and localized copy, and stays steady across nested child transitions.
            drag_state = page.evaluate(
                """(b64) => {
                  const raw = atob(b64);
                  const bytes = new Uint8Array(raw.length);
                  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
                  const file = new File([bytes], 'second.CATPart', { type: 'application/octet-stream' });
                  const dt = new DataTransfer();
                  dt.items.add(file);

                  const scene = document.getElementById('scene');
                  const gizmo = document.getElementById('gizmo-overlay');
                  const overlay = document.getElementById('stage-drop-overlay');
                  const title = document.getElementById('stage-drop-title');

                  // Non-file text drag must NOT show overlay
                  const textDt = new DataTransfer();
                  textDt.setData('text/plain', 'hello');
                  scene.dispatchEvent(new DragEvent('dragenter', { bubbles: true, cancelable: true, dataTransfer: textDt }));
                  const hiddenAfterTextDrag = overlay.hidden;

                  // Real file drag onto #scene shows overlay
                  scene.dispatchEvent(new DragEvent('dragenter', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  const visibleAfterEnter = !overlay.hidden;
                  const cs = getComputedStyle(overlay);
                  const pointerEvents = cs.pointerEvents;
                  const zIndex = Number(cs.zIndex) || 0;
                  const titleText = title.textContent.trim();

                  // Moving into nested #gizmo-overlay and leaving #scene must not flicker
                  gizmo.dispatchEvent(new DragEvent('dragenter', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  scene.dispatchEvent(new DragEvent('dragleave', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  const steadyAcrossChild = !overlay.hidden;

                  // Drop directly onto #scene loads the new model and hides overlay
                  const dropEv = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt });
                  scene.dispatchEvent(dropEv);
                  const hiddenAfterDrop = overlay.hidden;

                  return {
                    hiddenAfterTextDrag,
                    visibleAfterEnter,
                    pointerEvents,
                    zIndex,
                    titleText,
                    steadyAcrossChild,
                    dropPrevented: dropEv.defaultPrevented,
                    hiddenAfterDrop,
                  };
                }""",
                fixture_b64,
            )
            assert drag_state["hiddenAfterTextDrag"] is True
            assert drag_state["visibleAfterEnter"] is True
            assert drag_state["pointerEvents"] == "none"
            assert drag_state["zIndex"] > 2
            assert drag_state["titleText"] == expected_overlay_title
            assert drag_state["steadyAcrossChild"] is True
            assert drag_state["dropPrevented"] is True
            assert drag_state["hiddenAfterDrop"] is True

            page.wait_for_function("window.viewer.status === 'loaded' && window.viewer.fileName === 'second.CATPart'", timeout=30000)
            assert page.url == initial_url

            # 3. Stray drop onto sidebar (#meta-panel) prevents default navigation and preserves loaded model.
            sidebar_drop = page.evaluate(
                """(b64) => {
                  const raw = atob(b64);
                  const bytes = new Uint8Array(raw.length);
                  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
                  const file = new File([bytes], 'stray.CATPart', { type: 'application/octet-stream' });
                  const dt = new DataTransfer();
                  dt.items.add(file);
                  const sidebar = document.getElementById('meta-panel');
                  const overEv = new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt });
                  sidebar.dispatchEvent(overEv);
                  const dropEv = new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt });
                  sidebar.dispatchEvent(dropEv);
                  return {
                    overPrevented: overEv.defaultPrevented,
                    dropPrevented: dropEv.defaultPrevented,
                    fileName: window.viewer.fileName,
                  };
                }""",
                fixture_b64,
            )
            assert sidebar_drop["overPrevented"] is True
            assert sidebar_drop["dropPrevented"] is True
            assert sidebar_drop["fileName"] == "second.CATPart"
            assert page.url == initial_url

            browser.close()
    finally:
        server.stop()
