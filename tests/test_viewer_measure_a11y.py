"""Static and DOM accessibility regression tests for 3D viewer measurement mode.

Verifies WCAG 2.2 compliance across English and Spanish viewer pages:
- SC 2.1.1 Keyboard (Level A): center-reticle keyboard picking (`Enter`/`Space`)
  on `#scene`, `Escape` cancel/exit, `aria-keyshortcuts`, and `#keys-help`
  documentation in both locales.
- SC 4.1.2 Name, Role, Value (Level A): plain `<li>` measurement rows containing
  sibling native `<button type="button">` controls (`.measure-select` with
  `aria-pressed` and `.measure-remove` with `aria-label="Remove measurement"`),
  with focus restoration and dual-ring `:focus-visible` outlines.
- SC 4.1.3 Status Messages (Level AA): `#measure-readout` stays mounted in the
  accessibility tree (`role="status"`, `aria-live="polite"`, `aria-atomic="true"`,
  no `hidden` attribute, toggling `.sr-only`) and schedules text updates via
  `requestAnimationFrame` with cancellation on rapid updates.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
VIEWER_HTML = SITE / "viewer" / "viewer.html"
ES_VIEWER_HTML = SITE / "es" / "viewer.html"
VIEWER_JS = SITE / "viewer" / "viewer.js"
VIEWER_CSS = SITE / "viewer" / "viewer.css"


def _ids(path: Path) -> set[str]:
    return set(re.findall(r'\sid="([^"]+)"', path.read_text(encoding="utf-8")))


def test_measure_readout_mounted_live_region_in_both_locales() -> None:
    for path in (VIEWER_HTML, ES_VIEWER_HTML):
        html = path.read_text(encoding="utf-8")
        m = re.search(r'<span\b[^>]*\bid="measure-readout"[^>]*>', html)
        assert m is not None, f"#measure-readout not found in {path}"
        tag = m.group(0)
        assert 'role="status"' in tag, f"missing role=status in {path}"
        assert 'aria-live="polite"' in tag, f"missing aria-live=polite in {path}"
        assert 'aria-atomic="true"' in tag, f"missing aria-atomic=true in {path}"
        assert "sr-only" in tag, f"missing initial sr-only class in {path}"
        assert not re.search(r"\bhidden\b", tag), (
            f"#measure-readout must not start with hidden attribute in {path}"
        )


def test_canvas_keyshortcuts_and_keys_help_document_measure_keys() -> None:
    assert _ids(ES_VIEWER_HTML) == _ids(VIEWER_HTML)

    en_html = VIEWER_HTML.read_text(encoding="utf-8")
    es_html = ES_VIEWER_HTML.read_text(encoding="utf-8")
    for path, html in ((VIEWER_HTML, en_html), (ES_VIEWER_HTML, es_html)):
        canvas_m = re.search(r'<canvas\b[^>]*\bid="scene"[^>]*>', html)
        assert canvas_m is not None, f"#scene canvas not found in {path}"
        canvas_tag = canvas_m.group(0)
        ks_m = re.search(r'aria-keyshortcuts="([^"]+)"', canvas_tag)
        assert ks_m is not None, f"aria-keyshortcuts missing on #scene in {path}"
        tokens = ks_m.group(1).split()
        for key in ("Enter", "Space", "Escape"):
            assert key in tokens, f"{key} missing from #scene aria-keyshortcuts in {path}"

    assert "<dt>Enter / Space</dt>" in en_html
    assert "<dt>Esc</dt>" in en_html
    assert "<dt>Intro / Espacio</dt>" in es_html
    assert "<dt>Esc</dt>" in es_html


def test_render_measure_list_uses_sibling_native_buttons() -> None:
    vjs = VIEWER_JS.read_text(encoding="utf-8")
    m = re.search(r"function renderMeasureList\([^)]*\)\s*\{(.*?)\n\}", vjs, re.S)
    assert m is not None, "renderMeasureList() not found in viewer.js"
    body = m.group(1)

    # Plain <li> rows without tabIndex or click/keydown handlers
    assert "li.tabIndex" not in body, "li must not be focusable via tabIndex"
    assert "li.addEventListener" not in body, "li must not bind click or keydown handlers"

    # Sibling native buttons: .measure-select with aria-pressed and .measure-remove
    assert 'selectBtn.className = "measure-select"' in body
    assert 'selectBtn.setAttribute("aria-pressed"' in body
    assert 'removeBtn.className = "measure-remove"' in body
    assert 'removeBtn.setAttribute("aria-label", formatRemoveMeasurementLabel(index + 1, summary))' in body
    assert "li.appendChild(selectBtn);" in body
    assert "li.appendChild(removeBtn);" in body

    # Focus restoration targets .measure-select or falls back to measureBtn
    assert '.querySelector(".measure-select")' in body
    assert "(targetBtn || measureBtn)?.focus()" in body


def test_set_measure_status_uses_sr_only_and_raf() -> None:
    vjs = VIEWER_JS.read_text(encoding="utf-8")
    m = re.search(r"function setMeasureStatus\([^)]*\)\s*\{(.*?)\n\}", vjs, re.S)
    assert m is not None, "setMeasureStatus() not found in viewer.js"
    body = m.group(1)

    assert "measureReadout.hidden" not in body, "setMeasureStatus must not toggle hidden"
    assert 'classList.toggle("sr-only"' in body
    assert "cancelAnimationFrame" in body
    assert "requestAnimationFrame" in body


def test_keyboard_picking_and_escape_handlers_in_viewer_js() -> None:
    vjs = VIEWER_JS.read_text(encoding="utf-8")
    for fn_name in ("raycastMeasureAtNdc", "updateHoverReticleAtNdc", "measureAtNdc"):
        assert f"function {fn_name}(" in vjs, f"missing {fn_name} helper in viewer.js"

    # Orbit onChange updates center reticle when measuring and canvas has focus
    assert "if (measuring && document.activeElement === els.canvas)" in vjs
    assert "updateHoverReticleAtNdc(CENTER_RETICLE_NDC.x, CENTER_RETICLE_NDC.y)" in vjs

    # Canvas focus/blur/keydown handlers
    assert 'els.canvas.addEventListener("focus"' in vjs
    assert 'els.canvas.addEventListener("blur"' in vjs
    assert 'els.canvas.addEventListener("keydown"' in vjs
    assert 'ev.key !== "Enter" && ev.key !== " "' in vjs
    assert 'measureAtNdc(CENTER_RETICLE_NDC.x, CENTER_RETICLE_NDC.y, { source: "keyboard" })' in vjs

    # Escape cancels pendingPick first, then exits measurement mode and restores focus
    assert 'if (ev.key === "Escape" && measuring)' in vjs
    assert "if (pendingPick)" in vjs
    assert "setMeasuring(false);" in vjs
    assert "measureBtn.focus()" in vjs


def test_viewer_css_measure_select_and_no_readout_hidden_rule() -> None:
    css = VIEWER_CSS.read_text(encoding="utf-8")
    assert ".measure-readout[hidden]" not in css
    assert ".measure-select {" in css
    assert ".measure-select:focus-visible" in css
    assert ".measure-remove:focus-visible" in css
