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


@pytest.mark.parametrize("page_path", [RESULTS_HTML, RESULTS_ES_HTML])
def test_results_pages_wrap_toc_in_sticky_drawer(page_path: Path) -> None:
    html = page_path.read_text(encoding="utf-8")
    assert 'class="toc-wrap"' in html
    assert 'class="toc-drawer" id="toc-drawer"' in html
    assert 'id="toc-current"' in html


def test_docs_page_has_outline_rail_pager_and_hidden_guard() -> None:
    docs_html = DOCS_HTML.read_text(encoding="utf-8")
    assert 'id="doc-outline-wrap"' in docs_html
    assert 'id="doc-outline"' in docs_html
    assert 'class="doc-pager"' in docs_html
    assert "IntersectionObserver" in docs_html
    assert "window.MD.stripMarkdown(" in docs_html

    css = STYLE_CSS.read_text(encoding="utf-8")
    assert ".outline-wrap[hidden]" in css
    assert ".md .md-codebox" in css


def test_docs_portal_and_markdown_router_register_user_guide_as_default() -> None:
    docs_html = DOCS_HTML.read_text(encoding="utf-8")
    markdown_js = (REPO_ROOT / "site" / "markdown.js").read_text(encoding="utf-8")

    # Default mobile TOC summary label points to Viewer manual.
    assert '<span class="toc-summary-current" id="toc-current">Viewer manual</span>' in docs_html

    # "User guide" is the first group in GROUPS so DOCS[0] defaults to viewer-manual.
    groups_match = re.search(r"const GROUPS = \[(.*?)\n  \];", docs_html, re.S)
    assert groups_match is not None
    groups_block = groups_match.group(1)
    assert groups_block.lstrip().startswith('["User guide", [')

    user_guide_entries = (
        ("viewer-manual", "docs/viewer-manual.md"),
        ("supported-formats", "docs/supported-formats.md"),
        ("cli-reference", "docs/cli-reference.md"),
        ("troubleshooting", "docs/troubleshooting.md"),
    )
    for doc_id, repo_path in user_guide_entries:
        assert f'["{doc_id}"' in groups_block, f"{doc_id} missing from GROUPS in site/docs.html"
        assert f'"{repo_path}"' in groups_block, f"{repo_path} missing from GROUPS in site/docs.html"
        assert f'"{repo_path}": "docs.html#{doc_id}"' in markdown_js, (
            f"{repo_path} route missing from SITE_DOCS in site/markdown.js"
        )

    # Existing project, release, and format routes stay intact.
    for existing_id in ("architecture", "roadmap", "exact-step-progress", "release-1.0", "format/README"):
        assert f'["{existing_id}"' in groups_block, f"existing route {existing_id} missing from GROUPS"
