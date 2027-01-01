"""The site's shared chrome (head metadata, top bar, footer, sitemap) is
written into every page by ``scripts/site_chrome.py``; a hand edit to a page
or to the script that is not followed by a rerun leaves the pages out of
step. ``--check`` reports that without changing anything."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "site_chrome.py"


def _module():
    spec = importlib.util.spec_from_file_location("site_chrome", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_committed_pages_are_up_to_date() -> None:
    assert _module().main(["--check"]) == 0


def test_render_is_idempotent_and_needs_no_javascript() -> None:
    chrome = _module()
    for path in chrome.PAGES:
        text = (chrome.SITE / path).read_text(encoding="utf-8")
        assert chrome.render(path, text) == text, path
        assert "data-page=" not in text and "data-common" not in text, path
        assert '<nav class="top"' in text and "<footer>" in text, path


def test_every_page_in_both_languages_is_in_the_sitemap() -> None:
    chrome = _module()
    sitemap = (chrome.SITE / "sitemap.xml").read_text(encoding="utf-8")
    for en, es in chrome.TRANSLATED.items():
        for path in (en, es):
            loc = chrome.BASE + (path[: -len("index.html")] if path.endswith("index.html") else path)
            assert f"<loc>{loc}</loc>" in sitemap, path
            page = (chrome.SITE / path).read_text(encoding="utf-8")
            assert 'hreflang="en"' in page and 'hreflang="es"' in page, path


def test_viewer_pages_load_nothing_from_another_server() -> None:
    chrome = _module()
    loads = re.compile(r'<(?:script|img|iframe)\b[^>]*\bsrc="https?:|<link\b[^>]*\brel="(?:stylesheet|preconnect|preload)"[^>]*\bhref="https?:')
    for path in chrome.VIEWERS:
        text = (chrome.SITE / path).read_text(encoding="utf-8")
        assert not loads.search(text), path
    assert loads.search((chrome.SITE / "index.html").read_text(encoding="utf-8"))


def test_spanish_chrome_marks_english_only_links_and_localizes_ld() -> None:
    chrome = _module()
    nav_es = chrome.nav_block("es/viewer.html")
    footer_es = chrome.footer_block("es/viewer.html")

    # English-only pages linked from Spanish nav/footer carry hreflang="en" and an EN badge.
    for target in ("../docs.html", "../gallery.html", "../exact-step.html", "../evidence.html", "../grind.html"):
        pattern = rf'<a[^>]*\bhreflang="en"[^>]*\bhref="{re.escape(target)}"[^>]*>[^<]*<span class="en-badge"[^>]*>EN</span></a>'
        assert re.search(pattern, nav_es), target
    for target in ("../docs.html#architecture", "../exact-step.html", "../gallery.html", "../evidence.html", "../grind.html"):
        pattern = rf'<a[^>]*\bhreflang="en"[^>]*\bhref="{re.escape(target)}"[^>]*>[^<]*<span class="en-badge"[^>]*>EN</span></a>'
        assert re.search(pattern, footer_es), target

    # Spanish pages do not get hreflang="en" or EN badges.
    for target in ("viewer.html", "results.html", "../es/licensing.html"):
        assert f'hreflang="en" href="{target}"' not in nav_es
        assert f'hreflang="en" href="{target}"' not in footer_es

    # English chrome never renders EN badges.
    nav_en = chrome.nav_block("viewer/viewer.html")
    footer_en = chrome.footer_block("viewer/viewer.html")
    assert "en-badge" not in nav_en
    assert "en-badge" not in footer_en

    # JSON-LD operatingSystem is localized for Spanish.
    ld_es = chrome.software_ld("es", "https://example.invalid/es/viewer.html", "Visor")
    assert '"operatingSystem": "Cualquier sistema con Python 3.11 o posterior; el visor funciona en un navegador web"' in ld_es
    ld_en = chrome.software_ld("en", "https://example.invalid/viewer/viewer.html", "Viewer")
    assert '"operatingSystem": "Any system with Python 3.11 or later; the viewer runs in a web browser"' in ld_en


def test_no_site_page_links_to_github_commercial_md() -> None:
    chrome = _module()
    for path in chrome.PAGES:
        text = (chrome.SITE / path).read_text(encoding="utf-8")
        assert "COMMERCIAL.md" not in text, path


def test_licensing_pages_have_required_sections_and_form() -> None:
    chrome = _module()
    for path in ("licensing.html", "es/licensing.html"):
        text = (chrome.SITE / path).read_text(encoding="utf-8")
        for needle in (
            'id="licensing-comparison-table"',
            'id="licensing-inquiry-form"',
            'name="business_email"',
            'name="full_name"',
            'name="company_name"',
            'name="team_size"',
            'name="deployment_model"',
            'name="target_runtime"',
            'id="inquiry-confirmation"',
            'id="inquiry-mailto-link"',
            "mailto:alandanielsalas@gmail.com",
        ):
            assert needle in text, f"{path} missing {needle!r}"
        assert "cardis.dev" not in text, path
        assert "formsubmit.co" not in text, path
        lower = text.lower()
        for forbidden in (
            "business day",
            "business-day",
            "día hábil",
            "días hábiles",
            "warranted",
            "garantizada",
            "perpetual",
            "perpetuos",
        ):
            assert forbidden not in lower, f"{path} makes ungrounded claim {forbidden!r}"
    js = (chrome.SITE / "licensing.js").read_text(encoding="utf-8")
    assert "cardis.dev" not in js
    assert "formsubmit.co" not in js


def test_top_nav_groups_research_and_includes_mobile_drawer() -> None:
    chrome = _module()
    en_home = (chrome.SITE / "index.html").read_text(encoding="utf-8")
    assert '<details class="nav-menu"><summary>Research' in en_home
    assert '<details class="nav-drawer"><summary class="nav-toggle">' in en_home
    for label in ("Results", "Exact STEP", "Evidence", "Progress"):
        assert f">{label}</a>" in en_home

    exact = (chrome.SITE / "exact-step.html").read_text(encoding="utf-8")
    assert '<summary class="active">Research' in exact
    assert 'class="active" aria-current="page" href="exact-step.html">Exact STEP</a>' in exact

    es_home = (chrome.SITE / "es/index.html").read_text(encoding="utf-8")
    assert '<details class="nav-menu"><summary>Investigación' in es_home
    assert "<span>Menú</span></summary>" in es_home
    assert ">Resultados</a>" in es_home
    for label in ("STEP exacto", "Evidencia", "Progreso"):
        assert f">{label}{chrome.EN_BADGE}</a>" in es_home


def test_every_page_has_static_main_landmark_and_top_level_footer() -> None:
    chrome = _module()
    for path in chrome.PAGES:
        text = (chrome.SITE / path).read_text(encoding="utf-8")
        assert text.count('<main class="wrap" id="main" tabindex="-1">') == 1, path
        assert text.count("</main>") == 1, path
        assert text.index("</main>") < text.index("<!-- chrome:footer -->"), path
        footer = re.search(r"<footer>.*?</footer>", text, re.S)
        assert footer is not None, path
        assert '<p class="foot-head">' in footer.group(0), path
        assert "<h4" not in footer.group(0), path


def test_viewers_link_to_user_guide_and_troubleshooting_docs() -> None:
    chrome = _module()
    for path in chrome.VIEWERS:
        text = (chrome.SITE / path).read_text(encoding="utf-8")
        assert 'href="../docs.html#viewer-manual"' in text, f"{path} missing viewer-manual link"
        assert 'href="../docs.html#supported-formats"' in text, f"{path} missing supported-formats link"
        assert 'href="../docs.html#troubleshooting"' in text, f"{path} missing troubleshooting link"
        assert 'class="error-docs-link" href="../docs.html#format/README"' not in text, (
            f"{path} still points .error-docs-link to format/README"
        )
        assert "es/docs.html" not in text, f"{path} must not link to non-existent es/docs.html"
