"""Accessibility tests for ``site/evidence.html``.

Verifies WCAG 2.2 keyboard table sorting (SC 2.1.1, SC 4.1.2, SC 1.3.1),
ARIA tablist/tabpanel semantics for dataset selection, and polite live-region
announcements on filtered row counts (SC 4.1.3).

Static markup/CSS checks run everywhere (including CI without Playwright).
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
STYLE_CSS = SITE_DIR / "style.css"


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


def test_evidence_static_aria_markup_and_css() -> None:
    """Static checks for ARIA tablist, tabpanel, live status region, and button CSS."""
    html = EVIDENCE_HTML.read_text(encoding="utf-8")
    css = STYLE_CSS.read_text(encoding="utf-8")

    assert re.search(
        r'<div[^>]*id="ev-tabs"[^>]*role="tablist"[^>]*aria-label="Evidence datasets"',
        html,
    )
    assert re.search(r'<div[^>]*id="ev-panel"[^>]*role="tabpanel"', html)
    assert re.search(
        r'<span[^>]*id="ev-count"[^>]*role="status"[^>]*aria-live="polite"[^>]*aria-atomic="true"',
        html,
    )
    assert 'scope="col"' in html
    assert 'aria-sort="none"' in html
    assert 'class="ev-sort"' in html
    assert 'aria-hidden="true"' in html
    assert "th[data-c] button" in html

    assert "table.ev th button" in css
    assert "table.ev th button:focus-visible" in css
    assert "outline-offset: -2px" in css


def test_evidence_keyboard_sort_aria_tabs_and_live_count() -> None:
    """Drive ``site/evidence.html`` in headless Chromium for keyboard and ARIA behavior."""
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright

    with _SiteServer(SITE_DIR) as server, sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page_errors: list[str] = []
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

            page.goto(f"{server.base_url}/evidence.html", wait_until="domcontentloaded")
            page.wait_for_selector("#ev-table thead th button.ev-sort")

            # 1. Verify initial ARIA tablist, tabpanel, and live status attributes.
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

            count_el = page.locator("#ev-count")
            assert count_el.get_attribute("role") == "status"
            assert count_el.get_attribute("aria-live") == "polite"
            assert count_el.get_attribute("aria-atomic") == "true"

            # 2. Verify initial sortable table headers and aria-hidden sort arrow.
            headers = page.locator("#ev-table thead th[data-c]")
            header_count = headers.count()
            assert header_count >= 2
            for idx in range(header_count):
                th = headers.nth(idx)
                assert th.get_attribute("scope") == "col"
                assert th.get_attribute("aria-sort") == "none"
                btn = th.locator("button.ev-sort")
                assert btn.count() == 1
                assert btn.get_attribute("type") == "button"
                assert btn.locator("span.arr").get_attribute("aria-hidden") == "true"

            # 3. Keyboard sorting with Enter, Space, and Tab + focus retention.
            first_btn = headers.nth(0).locator("button.ev-sort")
            first_btn.focus()
            assert page.evaluate("document.activeElement === document.querySelector('#ev-table thead th[data-c=\"0\"] button')")

            # Press Enter -> ascending sort, focus stays on the same button.
            page.keyboard.press("Enter")
            assert headers.nth(0).get_attribute("aria-sort") == "ascending"
            assert headers.nth(0).locator(".arr").text_content() == "▲"
            assert headers.nth(1).get_attribute("aria-sort") == "none"
            assert page.evaluate("document.activeElement === document.querySelector('#ev-table thead th[data-c=\"0\"] button')")
            asc_first_cell = page.locator("#ev-table tbody tr").first.locator("td").first.text_content()

            # Press Space -> descending sort, focus stays on the same button.
            page.keyboard.press("Space")
            assert headers.nth(0).get_attribute("aria-sort") == "descending"
            assert headers.nth(0).locator(".arr").text_content() == "▼"
            assert page.evaluate("document.activeElement === document.querySelector('#ev-table thead th[data-c=\"0\"] button')")
            desc_first_cell = page.locator("#ev-table tbody tr").first.locator("td").first.text_content()
            assert asc_first_cell != desc_first_cell

            # Tab to second header button and press Enter -> column 1 ascending, column 0 reset to none.
            page.keyboard.press("Tab")
            assert page.evaluate("document.activeElement === document.querySelector('#ev-table thead th[data-c=\"1\"] button')")
            page.keyboard.press("Enter")
            assert headers.nth(0).get_attribute("aria-sort") == "none"
            assert headers.nth(0).locator(".arr").text_content() == ""
            assert headers.nth(1).get_attribute("aria-sort") == "ascending"
            assert headers.nth(1).locator(".arr").text_content() == "▲"
            assert page.evaluate("document.activeElement === document.querySelector('#ev-table thead th[data-c=\"1\"] button')")

            # 4. Tablist keyboard navigation: ArrowRight, End, Home, ArrowLeft (wrap).
            tabs.nth(0).focus()
            page.keyboard.press("ArrowRight")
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
            last_id = f"ev-tab-{tab_count - 1}"
            assert page.evaluate("document.activeElement.id") == last_id
            assert tabs.nth(tab_count - 1).get_attribute("aria-selected") == "true"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == last_id

            page.keyboard.press("Home")
            assert page.evaluate("document.activeElement.id") == "ev-tab-0"
            assert tabs.nth(0).get_attribute("aria-selected") == "true"
            assert page.locator("#ev-panel").get_attribute("aria-labelledby") == "ev-tab-0"

            page.keyboard.press("ArrowLeft")
            assert page.evaluate("document.activeElement.id") == last_id
            assert tabs.nth(tab_count - 1).get_attribute("aria-selected") == "true"

            # 5. Live region updates on search filtering (including empty result state).
            tabs.nth(0).click()
            initial_count = count_el.text_content()
            assert initial_count is not None and " / " in initial_count

            search = page.locator("#ev-search")
            search.fill("R19")
            filtered_count = count_el.text_content()
            assert filtered_count is not None and filtered_count != initial_count
            assert not filtered_count.startswith("0 / ")

            search.fill("__no_such_evidence_row__")
            empty_count = count_el.text_content()
            assert empty_count is not None and empty_count.startswith("0 / ")
            assert page.locator("#ev-table tbody tr").count() == 0

            # 6. Single textContent mutation for >400-row datasets.
            large_tab_idx = page.evaluate(
                "window.EVIDENCE_DATA.tables.findIndex(t => t.rows.length > 400)"
            )
            if large_tab_idx >= 0:
                page.evaluate(
                    """() => {
                        window.__countMutations = 0;
                        const el = document.getElementById('ev-count');
                        new MutationObserver(() => { window.__countMutations += 1; })
                          .observe(el, { childList: true, characterData: true, subtree: true });
                    }"""
                )
                tabs.nth(large_tab_idx).click()
                assert "showing first 400" in (count_el.text_content() or "")
                assert page.evaluate("window.__countMutations") == 1

            assert page_errors == []
        finally:
            browser.close()
