"""Accessibility and keyboard regression tests for viewer native dialogs and display popover.

Covers WCAG 2.2 compliance on both English (``site/viewer/viewer.html``) and
Spanish (``site/es/viewer.html``) viewer pages:

- SC 2.4.3 Focus Order (Level A): ``#url-modal`` and ``#share-modal`` are native
  ``<dialog class="modal-dialog">`` elements opened via ``showModal()`` and
  closed via ``close()``, trapping ``Tab`` and ``Shift+Tab`` inside the top-layer
  dialog, dismissing on ``Escape`` / close / cancel / backdrop click, and
  restoring focus to the invoking trigger (including when transitioning from
  ``#share-modal`` to ``#url-modal`` via ``#share-open-url-btn``).
- SC 2.4.11 Focus Not Obscured (Minimum) (Level AA): ``.display-control`` listens
  for ``focusout`` and closes ``#display-popover`` when focus moves to a non-null
  ``relatedTarget`` outside ``.display-control``, while staying open when native
  ``<input type="color">`` pickers open (``relatedTarget === null``).
"""

from __future__ import annotations

import base64
import importlib.util
import re
import socket
from html.parser import HTMLParser
from pathlib import Path

import pytest

from fixtures_gen import build_fixture

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"
VIEWER_CSS = SITE / "viewer" / "viewer.css"
VIEWER_JS = SITE / "viewer" / "viewer.js"
ACCEPTANCE_SCRIPT = REPO_ROOT / "scripts" / "viewer_acceptance.py"

VIEWER_PAGES = [
    "viewer/viewer.html",
    "es/viewer.html",
]


class _ModalMarkupParser(HTMLParser):
    """Inspect #url-modal and #share-modal tags and attributes."""

    def __init__(self) -> None:
        super().__init__()
        self.modals: dict[str, tuple[str, dict[str, str | None]]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        el_id = attr_map.get("id")
        if el_id in {"url-modal", "share-modal"}:
            self.modals[el_id] = (tag, attr_map)


def _load_acceptance_runner():
    spec = importlib.util.spec_from_file_location("viewer_acceptance", ACCEPTANCE_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.mark.parametrize("page_path", VIEWER_PAGES)
def test_url_and_share_modals_are_native_dialog_elements(page_path: str) -> None:
    """Verify #url-modal and #share-modal use native <dialog class="modal-dialog">."""
    parser = _ModalMarkupParser()
    parser.feed((SITE / page_path).read_text(encoding="utf-8"))

    for modal_id, expected_label in (
        ("url-modal", "url-modal-title"),
        ("share-modal", "share-modal-title"),
    ):
        assert modal_id in parser.modals, f"{page_path}: #{modal_id} missing"
        tag, attrs = parser.modals[modal_id]
        assert tag == "dialog", f"{page_path}: #{modal_id} must be <dialog>, got <{tag}>"
        classes = (attrs.get("class") or "").split()
        assert "modal-dialog" in classes, f"{page_path}: #{modal_id} must have class modal-dialog"
        assert "modal-backdrop" not in classes, f"{page_path}: #{modal_id} must not keep modal-backdrop"
        assert attrs.get("aria-labelledby") == expected_label
        assert "role" not in attrs, f"{page_path}: native <dialog> #{modal_id} should not set role"
        assert "aria-modal" not in attrs, f"{page_path}: native <dialog> #{modal_id} should not set aria-modal"
        assert "hidden" not in attrs, f"{page_path}: native <dialog> #{modal_id} should not set hidden"


def test_modal_css_uses_native_dialog_and_backdrop() -> None:
    """Verify viewer.css migrates .modal-backdrop to dialog.modal-dialog and ::backdrop."""
    css = VIEWER_CSS.read_text(encoding="utf-8")

    assert ".modal-backdrop" not in css, "legacy .modal-backdrop rule should be migrated"
    dialog_rule = re.search(r"dialog\.modal-dialog\s*\{([^}]*)\}", css)
    assert dialog_rule is not None, "dialog.modal-dialog rule missing in viewer.css"
    dialog_body = dialog_rule.group(1)
    assert "margin: auto" in dialog_body
    assert "padding: 0" in dialog_body

    backdrop_rule = re.search(r"dialog\.modal-dialog::backdrop\s*\{([^}]*)\}", css)
    assert backdrop_rule is not None, "dialog.modal-dialog::backdrop rule missing in viewer.css"
    assert "background:" in backdrop_rule.group(1)


def test_viewer_js_uses_native_dialog_and_popover_focusout() -> None:
    """Verify viewer.js uses showModal()/close(), .open checks, close event, and focusout."""
    js = VIEWER_JS.read_text(encoding="utf-8")

    assert "return Boolean((urlModal && urlModal.open) || (shareModal && shareModal.open));" in js
    assert "urlModal.showModal()" in js
    assert "shareModal.showModal()" in js
    assert 'urlModal.addEventListener("close"' in js
    assert 'shareModal.addEventListener("close"' in js
    assert 'displayControl.addEventListener("focusout"' in js
    assert "!displayControl.contains(ev.relatedTarget)" in js


@pytest.mark.parametrize("page_path", VIEWER_PAGES)
def test_modals_trap_focus_and_popover_closes_on_focusout(page_path: str) -> None:
    """In headless Chromium, verify native dialog focus containment, focus return,
    share-to-url modal handoff, and display popover focusout dismissal."""
    playwright_sync = pytest.importorskip("playwright.sync_api")

    runner = _load_acceptance_runner()
    fixture_bytes = build_fixture("part", seed=0, variant="geometry")
    fixture_b64 = base64.b64encode(fixture_bytes).decode("ascii")

    server = runner.StaticServer(_find_free_port())
    try:
        server.wait_ready()
        with playwright_sync.sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.goto(f"{server.base}/{page_path}", wait_until="load")
            page.wait_for_function("window.viewer && window.viewer.status === 'idle'", timeout=15000)

            # 1. Open #url-modal from #open-url-button; verify showModal(), focus trap, and Escape.
            page.click("#open-url-button")
            assert page.evaluate("document.getElementById('url-modal').open === true")
            assert page.evaluate("document.activeElement && document.activeElement.id === 'url-modal-input'")

            # Single-key shortcut '?' must not toggle #keys-help while modal is open.
            page.keyboard.press("?")
            assert page.evaluate("document.getElementById('keys-help').hidden === true")

            # Tab and Shift+Tab must never reach background page controls (native <dialog>
            # cycles through dialog controls and browser chrome, where activeElement is body).
            seen_forward = set()
            for _ in range(10):
                page.keyboard.press("Tab")
                state = page.evaluate(
                    """() => ({
                      isBody: document.activeElement === document.body,
                      inModal: document.getElementById('url-modal').contains(document.activeElement),
                      id: document.activeElement ? document.activeElement.id : '',
                    })"""
                )
                assert state["isBody"] or state["inModal"], f"Tab escaped #url-modal on {page_path}: {state}"
                if state["inModal"] and state["id"]:
                    seen_forward.add(state["id"])
            assert {"url-modal-close", "url-modal-input", "url-modal-cancel", "url-modal-load"} <= seen_forward

            seen_backward = set()
            for _ in range(10):
                page.keyboard.press("Shift+Tab")
                state = page.evaluate(
                    """() => ({
                      isBody: document.activeElement === document.body,
                      inModal: document.getElementById('url-modal').contains(document.activeElement),
                      id: document.activeElement ? document.activeElement.id : '',
                    })"""
                )
                assert state["isBody"] or state["inModal"], f"Shift+Tab escaped #url-modal on {page_path}: {state}"
                if state["inModal"] and state["id"]:
                    seen_backward.add(state["id"])
            assert {"url-modal-close", "url-modal-input", "url-modal-cancel", "url-modal-load"} <= seen_backward

            # Clicking inside .modal-card padding must NOT dismiss #url-modal.
            card_box = page.locator("#url-modal .modal-card").bounding_box()
            assert card_box is not None
            page.mouse.click(card_box["x"] + 8, card_box["y"] + 8)
            assert page.evaluate("document.getElementById('url-modal').open === true")

            # Escape closes #url-modal natively and returns focus to #open-url-button.
            page.keyboard.press("Escape")
            assert page.evaluate("document.getElementById('url-modal').open === false")
            assert page.evaluate("document.activeElement && document.activeElement.id === 'open-url-button'")

            # Backdrop click closes #url-modal and returns focus to #open-url-button.
            page.click("#open-url-button")
            assert page.evaluate("document.getElementById('url-modal').open === true")
            page.mouse.click(10, 10)
            assert page.evaluate("document.getElementById('url-modal').open === false")
            assert page.evaluate("document.activeElement && document.activeElement.id === 'open-url-button'")

            # 2. Load a local .CATPart so #share-view is enabled (local notice state).
            page.evaluate(
                """(b64) => {
                  const raw = atob(b64);
                  const bytes = new Uint8Array(raw.length);
                  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
                  const file = new File([bytes], 'canonical.CATPart', { type: 'application/octet-stream' });
                  const dt = new DataTransfer();
                  dt.items.add(file);
                  const drop = document.getElementById('drop');
                  drop.dispatchEvent(new DragEvent('dragover', { bubbles: true, cancelable: true, dataTransfer: dt }));
                  drop.dispatchEvent(new DragEvent('drop', { bubbles: true, cancelable: true, dataTransfer: dt }));
                }""",
                fixture_b64,
            )
            page.wait_for_function("window.viewer.status === 'loaded'", timeout=30000)

            # Open #share-modal; verify Tab/Shift+Tab stay inside #share-modal.
            page.click("#share-view")
            assert page.evaluate("document.getElementById('share-modal').open === true")
            assert page.evaluate("document.activeElement && document.activeElement.id === 'share-open-url-btn'")
            seen_share = set()
            for _ in range(8):
                page.keyboard.press("Tab")
                state = page.evaluate(
                    """() => ({
                      isBody: document.activeElement === document.body,
                      inModal: document.getElementById('share-modal').contains(document.activeElement),
                      id: document.activeElement ? document.activeElement.id : '',
                    })"""
                )
                assert state["isBody"] or state["inModal"], f"Tab escaped #share-modal on {page_path}: {state}"
                if state["inModal"] and state["id"]:
                    seen_share.add(state["id"])
            assert {"share-modal-close", "share-open-url-btn", "share-local-close"} <= seen_share

            for _ in range(8):
                page.keyboard.press("Shift+Tab")
                state = page.evaluate(
                    """() => ({
                      isBody: document.activeElement === document.body,
                      inModal: document.getElementById('share-modal').contains(document.activeElement),
                      id: document.activeElement ? document.activeElement.id : '',
                    })"""
                )
                assert state["isBody"] or state["inModal"], f"Shift+Tab escaped #share-modal on {page_path}: {state}"

            # Activate #share-open-url-btn: closes #share-modal, opens #url-modal,
            # focuses #url-modal-input, and restores focus to #share-view on close.
            page.click("#share-open-url-btn")
            page.wait_for_timeout(50)
            assert page.evaluate("document.getElementById('share-modal').open === false")
            assert page.evaluate("document.getElementById('url-modal').open === true")
            assert page.evaluate("document.activeElement && document.activeElement.id === 'url-modal-input'")

            page.click("#url-modal-cancel")
            assert page.evaluate("document.getElementById('url-modal').open === false")
            assert page.evaluate("document.activeElement && document.activeElement.id === 'share-view'")

            # 3. Display popover focusout dismissal & color picker guard.
            page.click("#display-toggle")
            assert page.evaluate("document.getElementById('display-popover').hidden === false")
            assert page.evaluate("document.getElementById('display-toggle').getAttribute('aria-expanded') === 'true'")

            # Simulated OS color picker focusout (relatedTarget === null) must keep popover open.
            page.evaluate(
                """() => {
                  const bg = document.getElementById('display-bg-color');
                  bg.focus();
                  bg.dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: null }));
                  const edge = document.getElementById('display-edge-color');
                  edge.focus();
                  edge.dispatchEvent(new FocusEvent('focusout', { bubbles: true, relatedTarget: null }));
                }"""
            )
            assert page.evaluate("document.getElementById('display-popover').hidden === false")

            # Tabbing past #display-edge-angle closes #display-popover before next toolbar control.
            page.focus("#display-edge-angle")
            page.keyboard.press("Tab")
            assert page.evaluate("document.getElementById('display-popover').hidden === true")
            assert page.evaluate("document.getElementById('display-toggle').getAttribute('aria-expanded') === 'false'")

            # Shift+Tab before #display-toggle also closes #display-popover.
            page.click("#display-toggle")
            assert page.evaluate("document.getElementById('display-popover').hidden === false")
            page.keyboard.press("Shift+Tab")
            assert page.evaluate("document.getElementById('display-popover').hidden === true")
            assert page.evaluate("document.getElementById('display-toggle').getAttribute('aria-expanded') === 'false'")

            # Escape while focus is inside #display-popover closes it and returns focus to #display-toggle.
            page.click("#display-toggle")
            page.focus("#display-edge-angle")
            page.keyboard.press("Escape")
            assert page.evaluate("document.getElementById('display-popover').hidden === true")
            assert page.evaluate("document.activeElement && document.activeElement.id === 'display-toggle'")

            browser.close()
    finally:
        server.stop()
