"""Accessibility regression tests for the English and Spanish licensing pages.

Verifies WCAG 2.2 compliance contracts:
- SC 1.4.10 Reflow (C31): ``.lic-sec-head`` wraps so ``.lic-sec-meta`` does
  not cause horizontal overflow at 320px viewport width.
- SC 4.1.3 Status Messages (ARIA19 / ARIA22): ``.field-error:empty`` does not
  toggle ``display: none``, inline ``.field-error`` spans omit ``role="alert"``
  while preserving ``aria-describedby`` bindings, and ``site/licensing.js``
  announces a single concise localized summary via guarded
  ``window.CARDIS.announceStatus``.
- SC 3.3.2 Labels or Instructions (G131 / H44): both licensing forms state
  that all fields are required unless marked optional and mark the optional
  ``#project-details`` label with a styled ``.lic-opt`` span.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
STYLE_CSS = SITE / "style.css"
LICENSING_JS = SITE / "licensing.js"
EN_HTML = SITE / "licensing.html"
ES_HTML = SITE / "es" / "licensing.html"

EXPECTED_ERROR_IDS = (
    "err-business-email",
    "err-full-name",
    "err-company-name",
    "err-team-size",
    "err-deployment-model",
    "err-target-runtime",
)


def _css_rule_body(css: str, selector: str) -> str:
    pattern = re.compile(re.escape(selector) + r"\s*\{([^}]*)\}", re.S)
    match = pattern.search(css)
    assert match, f"CSS rule for {selector!r} not found"
    return match.group(1)


def test_licensing_section_head_wraps_for_reflow() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    body = _css_rule_body(css, ".lic-sec-head")
    assert re.search(r"\bflex-wrap\s*:\s*wrap\b", body), (
        ".lic-sec-head must include flex-wrap: wrap for 320px reflow"
    )


def test_field_error_empty_stays_mounted_without_display_none() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    empty_rules = re.findall(r"\.field-error:empty\s*\{([^}]*)\}", css, re.S)
    for body in empty_rules:
        assert not re.search(r"\bdisplay\s*:\s*none\b", body), (
            ".field-error:empty must not use display: none"
        )
    assert ".lic-opt" in css
    assert ".lic-form-req" in css


def test_inline_field_errors_omit_role_alert_and_keep_describedby() -> None:
    for path in (EN_HTML, ES_HTML):
        html = path.read_text(encoding="utf-8")
        spans = re.findall(r'<span\b[^>]*\bclass="field-error"[^>]*>', html)
        assert len(spans) == len(EXPECTED_ERROR_IDS), (
            f"{path.name}: expected {len(EXPECTED_ERROR_IDS)} .field-error spans, found {len(spans)}"
        )
        for span in spans:
            assert 'role="alert"' not in span, (
                f"{path.name}: inline .field-error span must not set role='alert': {span}"
            )
        for err_id in EXPECTED_ERROR_IDS:
            assert f'id="{err_id}"' in html, f"{path.name}: missing #{err_id}"
            assert f'aria-describedby="{err_id}"' in html, (
                f"{path.name}: missing aria-describedby={err_id!r}"
            )


def test_licensing_js_announces_via_guarded_status_api() -> None:
    js = LICENSING_JS.read_text(encoding="utf-8")
    assert 'typeof window.CARDIS.announceStatus === "function"' in js
    assert "window.CARDIS.announceStatus(" in js
    assert "{ assertive: true }" in js
    assert "copy.confirmReady" in js
    assert "Please fix 1 required field:" in js
    assert "Corrige 1 campo obligatorio:" in js


def test_licensing_forms_show_required_instructions_and_optional_marker() -> None:
    en_html = EN_HTML.read_text(encoding="utf-8")
    assert '<p class="lic-form-req">' in en_html
    assert "All fields are required unless marked optional." in en_html
    assert (
        '<label for="project-details">Project details <span class="lic-opt">(optional)</span></label>'
        in en_html
    )

    es_html = ES_HTML.read_text(encoding="utf-8")
    assert '<p class="lic-form-req">' in es_html
    assert "Todos los campos son obligatorios salvo los marcados como opcionales." in es_html
    assert (
        '<label for="project-details">Detalles del proyecto <span class="lic-opt">(opcional)</span></label>'
        in es_html
    )
