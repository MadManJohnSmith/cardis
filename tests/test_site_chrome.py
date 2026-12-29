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


def test_spanish_links_to_english_only_pages_carry_en_badge_and_hreflang() -> None:
    chrome = _module()
    for es_path in chrome.TRANSLATED.values():
        text = (chrome.SITE / es_path).read_text(encoding="utf-8")
        nav_m = re.search(r"<!-- chrome:nav -->.*?<!-- /chrome:nav -->", text, re.S)
        foot_m = re.search(r"<!-- chrome:footer -->.*?<!-- /chrome:footer -->", text, re.S)
        assert nav_m, f"{es_path} missing chrome:nav"
        chrome_html = nav_m.group(0) + ("\n" + foot_m.group(0) if foot_m else "")
        expected_targets = ["docs.html", "gallery.html", "evidence.html", "grind.html"]
        if foot_m:
            expected_targets.append("exact-step.html")
        for target in expected_targets:
            matches = re.findall(rf'<a\b[^>]*href="[^"]*{re.escape(target)}[^"]*"[^>]*>.*?</a>', chrome_html)
            assert matches, f"{es_path} chrome missing link to {target}"
            for link in matches:
                assert 'hreflang="en"' in link, (es_path, link)
                assert "(EN)" in link, (es_path, link)
        for target in ("index.html", "viewer.html", "results.html"):
            for link in re.findall(rf'<a\b[^>]*href="[^"]*/es/{re.escape(target)}[^"]*"[^>]*>.*?</a>', chrome_html):
                assert "(EN)" not in link, (es_path, link)


def test_viewer_css_has_no_hardcoded_english_in_pseudo_elements() -> None:
    css = (REPO_ROOT / "site" / "viewer" / "viewer.css").read_text(encoding="utf-8")
    for m in re.finditer(r"::(?:before|after)[^{]*\{[^}]*content:\s*\"([^\"]*)\"", css, re.S):
        assert not re.search(r"[A-Za-z]{3,}", m.group(1)), m.group(0)


def test_static_spanish_pages_have_no_known_english_leaks() -> None:
    es_viewer = (REPO_ROOT / "site" / "es" / "viewer.html").read_text(encoding="utf-8")
    assert "0 lazos" in es_viewer
    assert "0 loops" not in es_viewer
    es_results = (REPO_ROOT / "site" / "es" / "results.html").read_text(encoding="utf-8")
    assert "Sin marcador CNEXTINFOS" in es_results
    assert "No CNEXTINFOS marker" not in es_results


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
