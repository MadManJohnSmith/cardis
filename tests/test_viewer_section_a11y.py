"""Accessibility and reflow regression tests for the 3D viewer section panel (#section-panel).

Covers WCAG 2.2 compliance on both English (``site/viewer/viewer.html``) and
Spanish (``site/es/viewer.html``) viewer pages:

- SC 1.4.10 Reflow (Level AA): ``.section-row`` and ``.section-panel-actions``
  wrap cleanly at ``<= 720px`` with zero horizontal overflow at ``320x800``.
- SC 4.1.2 Name, Role, Value (Level A): ``#section-slider-{x,y,z}`` expose
  formatted model coordinates with units via ``aria-valuetext`` on initial load,
  slider input, and numeric offset input; ``#section-toggle`` exposes
  ``aria-expanded``.
- SC 1.3.1 Info and Relationships (Level A): ``.section-panel-title`` uses
  ``<h2>`` directly under ``<h1>``.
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
    ("viewer/viewer.html", "Section planes"),
    ("es/viewer.html", "Planos de sección"),
]


class _SectionMarkupParser(HTMLParser):
    """Inspect #section-toggle, .section-panel-title, and #section-slider-*."""

    def __init__(self) -> None:
        super().__init__()
        self.toggle_attrs: dict[str, str | None] = {}
        self.title_tag: str | None = None
        self.title_text: list[str] = []
        self._in_title = False
        self.sliders: dict[str, dict[str, str | None]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        el_id = attr_map.get("id")
        if el_id == "section-toggle":
            self.toggle_attrs = attr_map
        elif el_id in {"section-slider-x", "section-slider-y", "section-slider-z"}:
            self.sliders[el_id] = attr_map
        classes = (attr_map.get("class") or "").split()
        if "section-panel-title" in classes:
            self.title_tag = tag
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if self._in_title and tag == self.title_tag:
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._in_title:
            self.title_text.append(data)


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


@pytest.mark.parametrize("page_path, expected_title", VIEWER_PAGES)
def test_section_panel_markup_semantics(page_path: str, expected_title: str) -> None:
    """Verify #section-toggle aria-expanded, <h2> title, and initial slider aria-valuetext."""
    parser = _SectionMarkupParser()
    parser.feed((SITE / page_path).read_text(encoding="utf-8"))

    assert parser.toggle_attrs.get("aria-expanded") == "false"
    assert parser.toggle_attrs.get("aria-pressed") == "false"
    assert parser.toggle_attrs.get("aria-controls") == "section-panel"

    assert parser.title_tag == "h2", f"{page_path}: expected <h2> for .section-panel-title"
    assert "".join(parser.title_text).strip() == expected_title

    for axis in ("x", "y", "z"):
        slider = parser.sliders.get(f"section-slider-{axis}")
        assert slider is not None, f"{page_path}: missing #section-slider-{axis}"
        assert slider.get("aria-valuetext") == "0.0 mm"


def test_section_panel_css_wraps_at_720px() -> None:
    """Verify viewer.css enables wrapping for section rows and header actions at <= 720px."""
    css = (SITE / "viewer" / "viewer.css").read_text(encoding="utf-8")
    media_blocks = [
        m.group(1)
        for m in re.finditer(
            r"@media\s*\(max-width:\s*720px\)\s*\{((?:[^{}]|\{[^{}]*\})*)\}",
            css,
            re.S,
        )
    ]
    assert media_blocks, "expected @media (max-width: 720px) block in viewer.css"
    combined = "\n".join(media_blocks)
    assert re.search(r"\.section-row\s*\{[^}]*flex-wrap:\s*wrap", combined, re.S)
    assert re.search(r"\.section-panel-actions\s*\{[^}]*flex-wrap:\s*wrap", combined, re.S)
    assert re.search(r"\.section-slider\s*\{[^}]*flex:\s*1\s+1\s+140px", combined, re.S)
    assert re.search(r"\.section-slider\s*\{[^}]*min-width:\s*0", combined, re.S)


@pytest.mark.parametrize("page_path, _expected_title", VIEWER_PAGES)
def test_section_panel_reflow_and_valuetext_at_320px(page_path: str, _expected_title: str) -> None:
    """In headless Chromium at 320x800, verify zero horizontal overflow, updated
    aria-valuetext on slider and numeric input, aria-expanded sync, and <h2> heading."""
    playwright_sync = pytest.importorskip("playwright.sync_api")

    runner = _load_acceptance_runner()
    fixture_bytes = build_fixture("part", seed=0, variant="geometry")
    fixture_b64 = base64.b64encode(fixture_bytes).decode("ascii")

    server = runner.StaticServer(_find_free_port())
    try:
        server.wait_ready()
        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
            context = browser.new_context(viewport={"width": 320, "height": 800})
            page = context.new_page()
            page.goto(f"{server.base}/{page_path}", wait_until="load")
            page.wait_for_function("window.viewer && window.viewer.status === 'idle'", timeout=15000)

            # Load synthetic .CATPart so #section-toggle becomes enabled.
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

            # Open the section panel via #section-toggle.
            assert page.get_attribute("#section-toggle", "aria-expanded") == "false"
            page.click("#section-toggle")
            page.wait_for_function("!document.getElementById('section-panel').hidden", timeout=5000)

            metrics = page.evaluate(
                """() => {
                  const toggle = document.getElementById('section-toggle');
                  const panel = document.getElementById('section-panel');
                  const title = panel.querySelector('.section-panel-title');
                  const doc = document.documentElement;
                  const panelRect = panel.getBoundingClientRect();
                  const rows = Array.from(panel.querySelectorAll('.section-row')).map((row) => {
                    const rr = row.getBoundingClientRect();
                    const children = Array.from(row.children).map((el) => {
                      const r = el.getBoundingClientRect();
                      return { id: el.id || el.tagName, right: r.right, width: r.width, height: r.height };
                    });
                    return {
                      axis: row.dataset.axis,
                      scrollWidth: row.scrollWidth,
                      clientWidth: row.clientWidth,
                      right: rr.right,
                      children,
                    };
                  });
                  return {
                    ariaExpanded: toggle.getAttribute('aria-expanded'),
                    ariaPressed: toggle.getAttribute('aria-pressed'),
                    titleTag: title ? title.tagName : null,
                    docScrollWidth: doc.scrollWidth,
                    docClientWidth: doc.clientWidth,
                    panelScrollWidth: panel.scrollWidth,
                    panelClientWidth: panel.clientWidth,
                    panelRight: panelRect.right,
                    sliderXValueText: document.getElementById('section-slider-x').getAttribute('aria-valuetext'),
                    sliderYValueText: document.getElementById('section-slider-y').getAttribute('aria-valuetext'),
                    sliderZValueText: document.getElementById('section-slider-z').getAttribute('aria-valuetext'),
                    rows,
                  };
                }"""
            )

            assert metrics["ariaExpanded"] == "true"
            assert metrics["ariaPressed"] == "true"
            assert metrics["titleTag"] == "H2"
            assert metrics["docScrollWidth"] <= metrics["docClientWidth"], (
                f"{page_path}: document overflow {metrics['docScrollWidth']} > {metrics['docClientWidth']}"
            )
            assert metrics["panelScrollWidth"] <= metrics["panelClientWidth"], (
                f"{page_path}: #section-panel overflow {metrics['panelScrollWidth']} > {metrics['panelClientWidth']}"
            )
            assert metrics["panelRight"] <= 320.5, f"{page_path}: #section-panel right={metrics['panelRight']} > 320"
            for row in metrics["rows"]:
                assert row["scrollWidth"] <= row["clientWidth"], f"{page_path}: row {row['axis']} overflowed"
                assert len(row["children"]) == 5
                for child in row["children"]:
                    assert child["width"] > 0 and child["height"] > 0
                    assert child["right"] <= metrics["panelRight"] + 0.5

            for key in ("sliderXValueText", "sliderYValueText", "sliderZValueText"):
                assert re.fullmatch(r"-?\d+(?:\.\d{1,2}) mm", metrics[key] or ""), (
                    f"{page_path}: unexpected {key}={metrics[key]!r}"
                )

            # Moving slider updates aria-valuetext to formatted coordinate + mm.
            page.evaluate(
                """() => {
                  const slider = document.getElementById('section-slider-x');
                  slider.value = '750';
                  slider.dispatchEvent(new Event('input', { bubbles: true }));
                }"""
            )
            after_slider = page.evaluate(
                """() => ({
                  sliderValue: document.getElementById('section-slider-x').value,
                  sliderValueText: document.getElementById('section-slider-x').getAttribute('aria-valuetext'),
                  offsetValue: document.getElementById('section-offset-x').value,
                })"""
            )
            assert after_slider["sliderValue"] == "750"
            assert after_slider["sliderValueText"] == f"{after_slider['offsetValue']} mm"

            # Typing in #section-offset-x updates slider aria-valuetext even while skipOffsetAxis === 'x'.
            page.evaluate(
                """() => {
                  const offset = document.getElementById('section-offset-x');
                  offset.value = '14.5';
                  offset.dispatchEvent(new Event('input', { bubbles: true }));
                }"""
            )
            assert page.get_attribute("#section-slider-x", "aria-valuetext") == "14.5 mm"

            # Closing the section panel restores aria-expanded="false".
            page.click("#section-toggle")
            assert page.get_attribute("#section-toggle", "aria-expanded") == "false"
            assert page.get_attribute("#section-toggle", "aria-pressed") == "false"

            browser.close()
    finally:
        server.stop()
