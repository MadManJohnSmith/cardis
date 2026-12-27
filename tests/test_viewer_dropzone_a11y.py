"""Accessibility regression checks for the viewer ``#drop`` file picker.

Covers:
- WCAG 2.2 SC 2.1.1 Keyboard: ``Enter`` and ``Space`` activate ``#file-input``
  without scrolling the page or firing duplicate clicks on key repeat.
- WCAG 2.2 SC 2.5.3 Label in Name: ``#drop`` derives its accessible name from
  its visible text in English and Spanish (both initial and ``.compact``
  states), with ``#file-input`` placed as an adjacent sibling rather than
  nested inside ``role="button"``.
- WCAG 2.2 SC 2.4.7 Focus Visible: ``.drop:focus-visible`` renders a visible
  outline matching ``site/style.css``.

The structural pins run everywhere (including CI); the Chromium Playwright
checks run locally whenever Playwright is installed.
"""

from __future__ import annotations

import importlib.util
import os
import re
import socket
from html.parser import HTMLParser
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
ACCEPTANCE_SCRIPT = REPO_ROOT / "scripts" / "viewer_acceptance.py"

VIEWER_PAGES = [
    ("viewer/viewer.html", "Drop a .CATPart", "Load another .CATPart"),
    ("es/viewer.html", "Suelta aquí un .CATPart", "Cargar otro .CATPart"),
]


class _DropzoneParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._drop_depth = 0
        self._in_compact_label = False
        self.drop_attrs: dict[str, str | None] | None = None
        self.file_input_seen = False
        self.file_input_inside_drop = False
        self.compact_label_text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "div" and attr_map.get("id") == "drop":
            self.drop_attrs = attr_map
            self._drop_depth = 1
            return
        if self._drop_depth > 0:
            if tag == "div":
                self._drop_depth += 1
            if tag == "input" and attr_map.get("id") == "file-input":
                self.file_input_seen = True
                self.file_input_inside_drop = True
            classes = (attr_map.get("class") or "").split()
            if "drop-compact-label" in classes:
                self._in_compact_label = True
        elif tag == "input" and attr_map.get("id") == "file-input":
            self.file_input_seen = True

    def handle_endtag(self, tag: str) -> None:
        if self._in_compact_label and tag == "p":
            self._in_compact_label = False
        if self._drop_depth > 0 and tag == "div":
            self._drop_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._in_compact_label:
            self.compact_label_text.append(data)


def _load_acceptance_runner():
    spec = importlib.util.spec_from_file_location("viewer_acceptance", ACCEPTANCE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _find_axe_script() -> str | None:
    candidates = []
    env_path = os.environ.get("AXE_CORE_PATH")
    if env_path:
        candidates.append(Path(env_path))
    candidates.append(Path("/tmp/axe-check/node_modules/axe-core/axe.min.js"))
    for path in candidates:
        if path.is_file():
            return path.read_text(encoding="utf-8")
    return None


@pytest.mark.parametrize(("rel_path", "_initial", "compact_substr"), VIEWER_PAGES)
def test_dropzone_markup_aligns_accessible_name_and_un_nests_file_input(
    rel_path: str, _initial: str, compact_substr: str
) -> None:
    parser = _DropzoneParser()
    parser.feed((SITE / rel_path).read_text(encoding="utf-8"))

    assert parser.drop_attrs is not None, rel_path
    assert parser.drop_attrs.get("role") == "button", rel_path
    assert parser.drop_attrs.get("tabindex") == "0", rel_path
    assert "aria-label" not in parser.drop_attrs, rel_path
    assert parser.file_input_seen, rel_path
    assert not parser.file_input_inside_drop, rel_path
    compact_text = "".join(parser.compact_label_text).strip()
    assert compact_substr in compact_text, rel_path


def test_dropzone_css_restores_focus_visible_outline_and_dom_compact_label() -> None:
    css = (SITE / "viewer" / "viewer.css").read_text(encoding="utf-8")
    assert not re.search(r"\.drop:focus-visible[^{]*\{[^}]*outline:\s*none", css)
    assert re.search(
        r"\.drop:focus-visible\s*\{[^}]*outline:\s*2px solid var\(--accent-ink\)[^}]*outline-offset:\s*3px",
        css,
    )
    assert ".drop-inner::before" not in css


def test_dropzone_js_handles_keyboard_activation_without_repeat() -> None:
    js = (SITE / "viewer" / "viewer.js").read_text(encoding="utf-8")
    match = re.search(r'els\.drop\.addEventListener\("keydown",\s*\(ev\)\s*=>\s*\{.*?\}\);', js, re.S)
    assert match is not None
    body = match.group(0)
    assert '"Enter"' in body
    assert '" "' in body and '"Space"' in body
    assert "ev.preventDefault()" in body
    assert "ev.repeat" in body
    assert "els.input.click()" in body


def test_dropzone_playwright_keyboard_focus_and_accessible_name_across_themes() -> None:
    playwright_sync = pytest.importorskip("playwright.sync_api")
    sync_playwright = playwright_sync.sync_playwright
    runner = _load_acceptance_runner()
    axe_js = _find_axe_script()

    server = runner.StaticServer(_find_free_port())
    try:
        server.wait_ready()
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                for rel_url, expected_substr, compact_substr in VIEWER_PAGES:
                    for theme in ("dark", "light"):
                        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
                        page = ctx.new_page()
                        page.add_init_script(f'localStorage.setItem("cardis-theme", "{theme}");')
                        page.goto(f"{server.base}/{rel_url}", wait_until="domcontentloaded")
                        page.wait_for_selector("#drop")

                        for _ in range(30):
                            page.keyboard.press("Tab")
                            if page.evaluate("document.activeElement && document.activeElement.id === 'drop'"):
                                break
                        assert page.evaluate("document.activeElement && document.activeElement.id === 'drop'")

                        outline = page.evaluate(
                            """() => {
                                const el = document.getElementById('drop');
                                const cs = getComputedStyle(el);
                                return {
                                    matchesFocusVisible: el.matches(':focus-visible'),
                                    outlineStyle: cs.outlineStyle,
                                    outlineWidth: cs.outlineWidth,
                                    outlineOffset: cs.outlineOffset,
                                };
                            }"""
                        )
                        assert outline["matchesFocusVisible"], (rel_url, theme, outline)
                        assert outline["outlineStyle"] != "none", (rel_url, theme, outline)
                        assert outline["outlineWidth"] != "0px", (rel_url, theme, outline)
                        assert outline["outlineOffset"] == "3px", (rel_url, theme, outline)

                        page.evaluate(
                            """() => {
                                window.__inputClicks = 0;
                                const inp = document.getElementById('file-input');
                                inp.addEventListener('click', (ev) => {
                                    window.__inputClicks += 1;
                                    ev.preventDefault();
                                });
                            }"""
                        )
                        scroll_before = page.evaluate("window.scrollY")
                        page.keyboard.press("Enter")
                        assert page.evaluate("window.__inputClicks") == 1

                        page.keyboard.press("Space")
                        assert page.evaluate("window.__inputClicks") == 2
                        assert page.evaluate("window.scrollY") == scroll_before

                        page.evaluate(
                            """() => {
                                const drop = document.getElementById('drop');
                                drop.dispatchEvent(new KeyboardEvent('keydown', {
                                    key: 'Enter', bubbles: true, cancelable: true, repeat: true
                                }));
                                drop.dispatchEvent(new KeyboardEvent('keydown', {
                                    key: ' ', code: 'Space', bubbles: true, cancelable: true, repeat: true
                                }));
                            }"""
                        )
                        assert page.evaluate("window.__inputClicks") == 2

                        page.locator("#drop").click()
                        assert page.evaluate("window.__inputClicks") == 3

                        ax_init = page.locator("#drop").aria_snapshot()
                        assert 'button "' in ax_init and expected_substr in ax_init, (rel_url, theme, ax_init)

                        if axe_js is not None:
                            page.add_script_tag(content=axe_js)
                            axe_init = page.evaluate(
                                """async () => axe.run('#drop', {
                                    rules: { 'label-content-name-mismatch': { enabled: true } }
                                })"""
                            )
                            assert axe_init["violations"] == [], (rel_url, theme, axe_init["violations"])

                        page.evaluate("document.getElementById('drop').classList.add('compact')")
                        ax_compact = page.locator("#drop").aria_snapshot()
                        assert 'button "' in ax_compact and compact_substr in ax_compact, (
                            rel_url,
                            theme,
                            ax_compact,
                        )

                        if axe_js is not None:
                            axe_compact = page.evaluate(
                                """async () => axe.run('#drop', {
                                    rules: { 'label-content-name-mismatch': { enabled: true } }
                                })"""
                            )
                            assert axe_compact["violations"] == [], (rel_url, theme, axe_compact["violations"])

                        ctx.close()
            finally:
                browser.close()
    finally:
        server.stop()
