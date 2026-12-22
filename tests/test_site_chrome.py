"""The site's shared chrome (head metadata, top bar, footer, sitemap) is
written into every page by ``scripts/site_chrome.py``; a hand edit to a page
or to the script that is not followed by a rerun leaves the pages out of
step. ``--check`` reports that without changing anything."""

from __future__ import annotations

import importlib.util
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
