"""Accessibility regression tests for markdown documentation and results pages.

Verifies WCAG 2.2 SC 2.4.3 (focus transfer on navigation/anchors), SC 4.1.2
(``aria-current="page"`` on active ``#toc`` links), and SC 4.1.3 (dedicated
compact ``role="status"`` live regions and ``role="alert"`` fetch errors,
without wrapping full rendered articles in ``aria-live``).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_HTML = REPO_ROOT / "site" / "docs.html"
RESULTS_HTML = REPO_ROOT / "site" / "results.html"
RESULTS_ES_HTML = REPO_ROOT / "site" / "es" / "results.html"
RESULTS_JS = REPO_ROOT / "site" / "results.js"
STYLE_CSS = REPO_ROOT / "site" / "style.css"


@pytest.mark.parametrize("page_path", [DOCS_HTML, RESULTS_HTML, RESULTS_ES_HTML])
def test_doc_pane_has_no_aria_live_and_has_dedicated_status_region(page_path: Path) -> None:
    html = page_path.read_text(encoding="utf-8")

    article_match = re.search(r'<article\b[^>]*class="[^"]*\bdoc-pane\b[^"]*"[^>]*>', html)
    assert article_match is not None, f"article.doc-pane not found in {page_path.name}"
    assert "aria-live" not in article_match.group(0), (
        f"article.doc-pane must not carry aria-live in {page_path.name}"
    )

    status_match = re.search(r'<div\b[^>]*\bid="doc-status"[^>]*>', html)
    assert status_match is not None, f"#doc-status region missing in {page_path.name}"
    status_tag = status_match.group(0)
    assert 'role="status"' in status_tag
    assert 'aria-live="polite"' in status_tag
    assert 'aria-atomic="true"' in status_tag

    # Status region must be outside #doc-body.
    status_pos = html.index('id="doc-status"')
    body_pos = html.index('id="doc-body"')
    assert status_pos < body_pos, f"#doc-status must be outside #doc-body in {page_path.name}"


def test_docs_and_results_wire_shared_md_helpers_and_alerts() -> None:
    docs_html = DOCS_HTML.read_text(encoding="utf-8")
    assert "window.MD.bindAnchorFocus(" in docs_html
    assert "window.MD.setActiveLink(" in docs_html
    assert "window.MD.focusTarget(" in docs_html
    assert "window.MD.announceStatus(" in docs_html
    assert 'role="alert"' in docs_html

    results_js = RESULTS_JS.read_text(encoding="utf-8")
    assert "window.MD.bindAnchorFocus(" in results_js
    assert "window.MD.focusTarget(" in results_js
    assert "window.MD.announceStatus(" in results_js
    assert results_js.count('role="alert"') >= 2


def test_doc_pane_programmatic_heading_focus_visible_styles() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    assert '.doc-pane [tabindex="-1"]:focus' in css
    assert '.doc-pane [tabindex="-1"]:focus-visible' in css
    focus_visible_rule = css.split('.doc-pane [tabindex="-1"]:focus-visible', 1)[1].split("}", 1)[0]
    assert "outline:" in focus_visible_rule


@pytest.mark.parametrize(
    ("page_path", "expected_label", "expect_lang_en"),
    [
        (RESULTS_HTML, "Sections", False),
        (RESULTS_ES_HTML, "Secciones", True),
    ],
)
def test_results_pages_adopt_sticky_toc_drawer(
    page_path: Path, expected_label: str, expect_lang_en: bool
) -> None:
    html = page_path.read_text(encoding="utf-8")
    assert '<aside class="toc-wrap">' in html
    assert '<details class="toc-drawer" id="toc-drawer">' in html
    assert '<summary class="toc-summary">' in html
    assert f'<span class="toc-summary-label">{expected_label}</span>' in html
    assert 'class="toc-summary-current" id="toc-current"' in html
    if expect_lang_en:
        assert '<div id="toc" lang="en"></div>' in html
        assert '<div id="doc-body" lang="en">' in html
    else:
        assert '<div id="toc"></div>' in html

    results_js = RESULTS_JS.read_text(encoding="utf-8")
    assert 'matchMedia("(min-width: 980px)")' in results_js
    assert 'document.getElementById("toc-drawer")' in results_js
    assert 'document.getElementById("toc-current")' in results_js
    assert "window.MD.setActiveLink(" in results_js

