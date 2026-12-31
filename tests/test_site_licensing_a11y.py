"""Static accessibility regression tests for the commercial licensing pages.

Covers WCAG 2.2 criteria across ``site/licensing.html``, ``site/es/licensing.html``,
``site/style.css``, and ``site/licensing.js``:
- SC 1.4.11 Non-text Contrast (Level AA): form controls use ``--control-edge``
  with >= 3:1 contrast against both ``--card`` and ``--bg-soft`` in dark and
  light themes.
- SC 1.4.10 Reflow (Level AA): ``.lic-sec-head`` wraps and
  ``table.plain.lic-table tbody th`` beats ``table.plain tbody th`` to allow
  line wrapping at 320 CSS px.
- SC 3.3.2 Labels or Instructions (Level A): visible required instruction,
  ``*`` markers on the six required fields, and ``(optional)`` / ``(opcional)``
  on ``#project-details``.
- SC 4.1.3 Status Messages (Level AA): ``.field-error`` spans stay mounted
  without ``display: none`` on ``:empty`` or per-field ``role="alert"``, and
  ``site/licensing.js`` routes status updates through
  ``window.CARDIS.announceStatus``.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
STYLE_CSS = SITE / "style.css"
LICENSING_EN = SITE / "licensing.html"
LICENSING_ES = SITE / "es" / "licensing.html"
LICENSING_JS = SITE / "licensing.js"

REQUIRED_FIELD_IDS = (
    "business-email",
    "full-name",
    "company-name",
    "team-size",
    "deployment-model",
    "target-runtime",
)


def _srgb_channel(hex_pair: str) -> float:
    c = int(hex_pair, 16) / 255.0
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def _relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = _srgb_channel(h[0:2]), _srgb_channel(h[2:4]), _srgb_channel(h[4:6])
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _contrast_ratio(c1: str, c2: str) -> float:
    l1, l2 = _relative_luminance(c1), _relative_luminance(c2)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_licensing_form_controls_use_control_edge_with_3_to_1_contrast() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")

    # Control border rule uses var(--control-edge), not var(--card-edge)
    m = re.search(
        r"\.lic-field input,\s*\.lic-field select,\s*\.lic-field textarea\s*\{([^}]+)\}",
        css,
    )
    assert m is not None, "licensing form control border rule not found"
    body = m.group(1)
    assert "border: 1px solid var(--control-edge)" in body
    assert "var(--card-edge)" not in body

    # Dark theme (:root) token contrast >= 3:1 against --card and --bg-soft
    dark_block = re.search(r":root\s*\{([^}]+)\}", css)
    assert dark_block is not None
    dark_edge = re.search(r"--control-edge:\s*(#[0-9a-fA-F]{6})", dark_block.group(1))
    dark_card = re.search(r"--card:\s*(#[0-9a-fA-F]{6})", dark_block.group(1))
    dark_bg_soft = re.search(r"--bg-soft:\s*(#[0-9a-fA-F]{6})", dark_block.group(1))
    assert dark_edge and dark_card and dark_bg_soft
    assert _contrast_ratio(dark_edge.group(1), dark_card.group(1)) >= 3.0
    assert _contrast_ratio(dark_edge.group(1), dark_bg_soft.group(1)) >= 3.0

    # Light theme (:root[data-theme="light"]) token contrast >= 3:1
    light_block = re.search(r':root\[data-theme="light"\]\s*\{([^}]+)\}', css)
    assert light_block is not None
    light_edge = re.search(r"--control-edge:\s*(#[0-9a-fA-F]{6})", light_block.group(1))
    light_card = re.search(r"--card:\s*(#[0-9a-fA-F]{6})", light_block.group(1))
    light_bg_soft = re.search(r"--bg-soft:\s*(#[0-9a-fA-F]{6})", light_block.group(1))
    assert light_edge and light_card and light_bg_soft
    assert _contrast_ratio(light_edge.group(1), light_card.group(1)) >= 3.0
    assert _contrast_ratio(light_edge.group(1), light_bg_soft.group(1)) >= 3.0


def test_licensing_320px_reflow_wrapping_rules() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")

    sec_head = re.search(r"\.lic-sec-head\s*\{([^}]+)\}", css)
    assert sec_head is not None
    assert "flex-wrap: wrap" in sec_head.group(1)

    table_th = re.search(r"table\.plain\.lic-table tbody th\s*\{([^}]+)\}", css)
    assert table_th is not None, (
        "table.plain.lic-table tbody th must beat table.plain tbody th specificity"
    )
    assert "white-space: normal" in table_th.group(1)
    assert "overflow-wrap: break-word" in table_th.group(1)


def test_licensing_required_and_optional_cues_en_and_es() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    assert ".lic-form-req-note" in css
    assert ".lic-req" in css
    assert ".lic-opt" in css

    cases = [
        (
            LICENSING_EN,
            "Fields marked with <span class=\"lic-req\">*</span> are required.",
            '<span class="lic-opt">(optional)</span>',
        ),
        (
            LICENSING_ES,
            "Los campos marcados con <span class=\"lic-req\">*</span> son obligatorios.",
            '<span class="lic-opt">(opcional)</span>',
        ),
    ]
    for path, req_note, opt_span in cases:
        html = path.read_text(encoding="utf-8")
        assert f'<p class="lic-form-req-note">{req_note}</p>' in html, path.name
        for field_id in REQUIRED_FIELD_IDS:
            label_match = re.search(
                rf'<label\s+for="{re.escape(field_id)}">(.*?)</label>',
                html,
                re.S,
            )
            assert label_match is not None, f"missing label for {field_id} in {path.name}"
            assert '<span class="lic-req" aria-hidden="true">*</span>' in label_match.group(1), (
                f"missing required cue on {field_id} in {path.name}"
            )
        details_label = re.search(r'<label\s+for="project-details">(.*?)</label>', html, re.S)
        assert details_label is not None
        assert opt_span in details_label.group(1), f"missing optional cue in {path.name}"


def test_licensing_error_spans_mounted_and_status_routed_via_announcer() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    assert ".lic-field .field-error:empty" not in css

    for path in (LICENSING_EN, LICENSING_ES):
        html = path.read_text(encoding="utf-8")
        error_spans = re.findall(r'<span\b[^>]*\bclass="field-error"[^>]*>', html)
        assert len(error_spans) == len(REQUIRED_FIELD_IDS), path.name
        for span in error_spans:
            assert 'role="alert"' not in span, f"per-field role=alert found in {path.name}: {span}"
        for field_id in REQUIRED_FIELD_IDS:
            assert f'id="err-{field_id}"' in html
            assert f'aria-describedby="err-{field_id}"' in html

    js = LICENSING_JS.read_text(encoding="utf-8")
    assert 'typeof window.CARDIS.announceStatus === "function"' in js
    assert "window.CARDIS.announceStatus" in js
    assert "{ assertive: true }" in js
    assert "Email draft ready." in js
    assert "Borrador de correo listo." in js
