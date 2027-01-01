"""Static markup accessibility regression tests for WCAG 2.2 SC 4.1.3.

Verifies:
- ``site/evidence.html`` sets ``role="status"``, ``aria-live="polite"``, and
  ``aria-atomic="true"`` on ``#ev-count``.
- ``site/docs.html``, ``site/results.html``, and ``site/es/results.html`` do
  not place ``aria-live`` on ``<article class="doc-pane md">`` and announce
  concise summaries via ``window.CARDIS.announceStatus``.
- ``site/viewer/viewer.html`` and ``site/es/viewer.html`` keep
  ``#feature-detail`` as a plain visual box without ``aria-live``, while
  ``site/viewer/viewer.js`` announces feature details with a presence guard
  and bilingual EN/ES support.

Runtime JS behavior (live region mounting, ``requestAnimationFrame``
re-announcement, copy handler, and evidence search debouncing) is tested
directly under Node in ``tests/test_site_status_announcer.mjs``.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
EVIDENCE_HTML = SITE / "evidence.html"
DOCS_HTML = SITE / "docs.html"
RESULTS_HTML = SITE / "results.html"
ES_RESULTS_HTML = SITE / "es" / "results.html"
RESULTS_JS = SITE / "results.js"
VIEWER_JS = SITE / "viewer" / "viewer.js"
VIEWER_HTML = SITE / "viewer" / "viewer.html"
ES_VIEWER_HTML = SITE / "es" / "viewer.html"


def test_static_markup_live_region_contracts() -> None:
    # #ev-count in site/evidence.html has role="status", aria-live="polite", aria-atomic="true"
    ev_html = EVIDENCE_HTML.read_text(encoding="utf-8")
    ev_count_match = re.search(r'<span\b[^>]*\bid="ev-count"[^>]*>', ev_html)
    assert ev_count_match, "#ev-count not found"
    ev_count_tag = ev_count_match.group(0)
    assert 'role="status"' in ev_count_tag
    assert 'aria-live="polite"' in ev_count_tag
    assert 'aria-atomic="true"' in ev_count_tag

    # <article class="doc-pane md"> has NO aria-live on docs, results, and es/results
    for path in (DOCS_HTML, RESULTS_HTML, ES_RESULTS_HTML):
        html = path.read_text(encoding="utf-8")
        article_match = re.search(r'<article\b[^>]*\bclass="doc-pane md"[^>]*>', html)
        assert article_match, f"article.doc-pane not found in {path.name}"
        assert "aria-live" not in article_match.group(0), (
            f"article.doc-pane must not have aria-live in {path}"
        )

    assert "window.CARDIS.announceStatus" in DOCS_HTML.read_text(encoding="utf-8")
    assert '<script src="results.js"></script>' in RESULTS_HTML.read_text(encoding="utf-8")
    assert '<script src="../results.js"></script>' in ES_RESULTS_HTML.read_text(encoding="utf-8")
    results_js = RESULTS_JS.read_text(encoding="utf-8")
    assert "window.CARDIS.announceStatus" in results_js
    assert "Full technical results loaded." in results_js
    assert "Resultados técnicos completos cargados." in results_js

    # #feature-detail remains a plain visual box without aria-live
    for path in (VIEWER_HTML, ES_VIEWER_HTML):
        html = path.read_text(encoding="utf-8")
        detail_match = re.search(r'<div\b[^>]*\bid="feature-detail"[^>]*>', html)
        assert detail_match, f"#feature-detail not found in {path}"
        assert "aria-live" not in detail_match.group(0)

    # viewer.js guards window.CARDIS.announceStatus and localizes via i18n_helper.js
    vjs = VIEWER_JS.read_text(encoding="utf-8")
    assert 'typeof window.CARDIS.announceStatus === "function"' in vjs
    assert 't("feature.announceSelection"' in vjs
    i18n_helper_js = (SITE / "viewer" / "i18n_helper.js").read_text(encoding="utf-8")
    assert '"feature.announceSelection"' in i18n_helper_js
    assert "registro(s) de operación" in i18n_helper_js


def test_viewer_hidden_status_containers_routed_through_announcer() -> None:
    hidden_status_ids = (
        "scene-loader",
        "quality-badge",
        "share-msg",
        "mass-notice",
        "export-status",
        "share-modal-status",
    )
    for path in (VIEWER_HTML, ES_VIEWER_HTML):
        html = path.read_text(encoding="utf-8")
        for elem_id in hidden_status_ids:
            match = re.search(rf'<[a-z]+\b[^>]*\bid="{re.escape(elem_id)}"[^>]*>', html)
            assert match, f"#{elem_id} not found in {path}"
            tag = match.group(0)
            assert re.search(r"\bhidden\b", tag), f"#{elem_id} must keep hidden attribute in {path}"
            assert 'role="status"' not in tag, f"#{elem_id} must not combine role=status with hidden in {path}"
            assert "aria-live" not in tag, f"#{elem_id} must not combine aria-live with hidden in {path}"

        # #measure-readout is the exception (#1551): an always-mounted live region
        # that hides visually through .sr-only.
        readout = re.search(r'<span\b[^>]*\bid="measure-readout"[^>]*>', html)
        assert readout, f"#measure-readout not found in {path}"
        assert 'role="status"' in readout.group(0)
        assert not re.search(r"\shidden\b", readout.group(0))

        # Native modal dialogs make the page announcer inert, so each dialog that
        # announces carries its own mounted region.
        for dialog_id in ("export-modal", "share-modal"):
            dialog = re.search(rf'<dialog\b[^>]*\bid="{dialog_id}".*?</dialog>', html, re.S)
            assert dialog, f"#{dialog_id} not found in {path}"
            region = re.search(r"<span\b[^>]*\bdata-status-live\b[^>]*>", dialog.group(0))
            assert region, f"#{dialog_id} needs a dialog live region in {path}"
            assert 'role="status"' in region.group(0)
            assert not re.search(r"\shidden\b", region.group(0))

        bar_match = re.search(r'<div\b[^>]*\bid="scene-loader-bar"[^>]*>', html)
        assert bar_match, f"#scene-loader-bar not found in {path}"
        bar_tag = bar_match.group(0)
        assert 'role="progressbar"' in bar_tag
        assert 'aria-valuenow="0"' in bar_tag

    vjs = VIEWER_JS.read_text(encoding="utf-8")
    assert "function announceViewerStatus(" in vjs
    assert "announceStatus: announceViewerStatus" in vjs

    export_dialog_js = (SITE / "viewer" / "export_dialog.js").read_text(encoding="utf-8")
    assert "announceStatus = defaultAnnounceStatus" in export_dialog_js
    assert 'typeof window.CARDIS.announceStatus === "function"' in export_dialog_js
