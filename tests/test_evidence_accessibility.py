"""Accessibility tests for ``site/evidence.html``.

Verifies WCAG 2.2 ARIA tablist/tab/tabpanel semantics and keyboard navigation
(``ArrowLeft``, ``ArrowRight``, ``Home``, ``End``) for dataset selection, plus
compatibility with the per-tab fetch table, keyboard sort buttons, and live
row-count region.

Static markup checks run everywhere (including CI without Playwright).
Headless browser tests run when Playwright and Chromium are available locally.
"""

from __future__ import annotations

import functools
import http.server
import re
import threading
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE_DIR = REPO_ROOT / "site"
EVIDENCE_HTML = SITE_DIR / "evidence.html"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class _SiteServer:
    def __init__(self, directory: Path) -> None:
        handler = functools.partial(_QuietHandler, directory=str(directory))
        self._httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> _SiteServer:
        self._thread.start()
        return self

    def __exit__(self, *args: object) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_evidence_static_aria_tabs_markup() -> None:
    """Static checks for ARIA tablist, tab, tabpanel, and arrow/Home/End navigation."""
    html = EVIDENCE_HTML.read_text(encoding="utf-8")

    assert re.search(
        r'<div[^>]*id="ev-tabs"[^>]*role="tablist"[^>]*aria-label="Evidence datasets"',
        html,
    )
    assert re.search(r'<div[^>]*id="ev-panel"[^>]*role="tabpanel"', html)
    assert 'role="tab"' in html
    assert 'aria-controls="ev-panel"' in html
    assert "aria-selected" in html
    assert "aria-labelledby" in html
    assert "aria-pressed" not in html
    for key in ("ArrowRight", "ArrowLeft", "Home", "End"):
        assert f'"{key}"' in html


def test_evidence_aria_tabs_and_keyboard_navigation() -> None:
    """Drive ``site/evidence.html`` in headless Chromium for ARIA tablist behavior."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with _SiteServer(SITE_DIR) as server, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

            page.goto(f"{server.base_url}/evidence.html", wait_until="domcontentloaded")
            page.wait_for_selector("#ev-table thead th button.ev-sort-btn")

            # 1. Verify initial ARIA tablist, tab, and tabpanel attributes.
            tabs = page.locator('#ev-tabs button[role="tab"]')
            tab_count = tabs.count()
            assert tab_count >= 2

            assert page.locator("#ev-tabs").get_attribute("role") == "tablist"
            assert page.locator("#ev-tabs").get_attribute("aria-label") == "Evidence datasets"
            assert page.locator("#ev-panel").get_attribute("role") == "tabpanel"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == "ev-tab-0"

            for idx in range(tab_count):
                tab = tabs.nth(idx)
                assert tab.get_attribute("id") == f"ev-tab-{idx}"
                assert tab.get_attribute("type") == "button"
                assert tab.get_attribute("aria-controls") == "ev-panel"
                assert tab.get_attribute("aria-selected") == ("true" if idx == 0 else "false")
                assert tab.get_attribute("tabindex") == ("0" if idx == 0 else "-1")
                assert tab.get_attribute("aria-pressed") is None

            # 2. Verify keyboard sorting on table headers still retains focus and sets aria-sort.
            headers = page.locator("#ev-table thead th[data-c]")
            first_btn = headers.nth(0).locator("button.ev-sort-btn")
            first_btn.focus()
            page.keyboard.press("Enter")
            assert headers.nth(0).get_attribute("aria-sort") == "ascending"
            assert page.evaluate(
                'document.activeElement === document.querySelector("#ev-table thead button.ev-sort-btn[data-c=\\"0\\"]")'
            )

            # 3. Tablist keyboard navigation: ArrowRight, End, Home, ArrowLeft (wrap).
            tabs.nth(0).focus()
            page.keyboard.press("ArrowRight")
            page.wait_for_selector("#ev-table thead th button.ev-sort-btn")
            assert page.evaluate("document.activeElement.id") == "ev-tab-1"
            assert tabs.nth(1).get_attribute("aria-selected") == "true"
            assert tabs.nth(1).get_attribute("tabindex") == "0"
            assert tabs.nth(0).get_attribute("aria-selected") == "false"
            assert tabs.nth(0).get_attribute("tabindex") == "-1"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == "ev-tab-1"

            # Switching datasets resets aria-sort to none on all columns.
            new_headers = page.locator("#ev-table thead th[data-c]")
            for idx in range(new_headers.count()):
                assert new_headers.nth(idx).get_attribute("aria-sort") == "none"

            page.keyboard.press("End")
            page.wait_for_selector("#ev-table thead th button.ev-sort-btn")
            last_id = f"ev-tab-{tab_count - 1}"
            assert page.evaluate("document.activeElement.id") == last_id
            assert tabs.nth(tab_count - 1).get_attribute("aria-selected") == "true"
            assert tabs.nth(tab_count - 1).get_attribute("tabindex") == "0"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == last_id

            page.keyboard.press("Home")
            page.wait_for_selector("#ev-table thead th button.ev-sort-btn")
            assert page.evaluate("document.activeElement.id") == "ev-tab-0"
            assert tabs.nth(0).get_attribute("aria-selected") == "true"
            assert tabs.nth(0).get_attribute("tabindex") == "0"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == "ev-tab-0"

            page.keyboard.press("ArrowLeft")
            page.wait_for_selector("#ev-table thead th button.ev-sort-btn")
            assert page.evaluate("document.activeElement.id") == last_id
            assert tabs.nth(tab_count - 1).get_attribute("aria-selected") == "true"
            assert tabs.nth(tab_count - 1).get_attribute("tabindex") == "0"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == last_id

            # 4. Clicking a tab updates aria-selected, roving tabindex, and aria-labelledby.
            tabs.nth(0).click()
            page.wait_for_selector("#ev-table thead th button.ev-sort-btn")
            assert tabs.nth(0).get_attribute("aria-selected") == "true"
            assert tabs.nth(0).get_attribute("tabindex") == "0"
            assert tabs.nth(tab_count - 1).get_attribute("aria-selected") == "false"
            assert tabs.nth(tab_count - 1).get_attribute("tabindex") == "-1"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == "ev-tab-0"

            assert page_errors == []
        finally:
            browser.close()
