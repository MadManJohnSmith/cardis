"""Regression checks for WCAG 2.2 focus visibility, contrast, and mobile CTA inertness."""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
STYLE_CSS = REPO_ROOT / "site" / "style.css"
VIEWER_CSS = REPO_ROOT / "site" / "viewer" / "viewer.css"
HOME_JS = REPO_ROOT / "site" / "home.js"
INDEX_EN = REPO_ROOT / "site" / "index.html"
INDEX_ES = REPO_ROOT / "site" / "es" / "index.html"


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


def test_no_outline_none_in_site_stylesheets() -> None:
    allowed_programmatic_focus = {
        "main#main:focus",
        '.doc-pane [tabindex="-1"]:focus',
    }
    for path in (STYLE_CSS, VIEWER_CSS):
        css = path.read_text(encoding="utf-8")
        for m in re.finditer(r"([^{}\n]+)\{([^}]*outline\s*:\s*(?:none|0)\b[^}]*)\}", css):
            selector = m.group(1).strip()
            assert selector in allowed_programmatic_focus, (
                f"unexpected outline: none on {selector!r} in {path}"
            )
            assert f"{selector}-visible" in css, (
                f"programmatic focus reset {selector!r} missing paired :focus-visible rule in {path}"
            )


def test_global_focus_visible_covers_all_interactive_selectors() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    m = re.search(r"([^{}]+:focus-visible[^{}]*)\{([^}]+)\}", css)
    assert m is not None, "global :focus-visible rule missing in site/style.css"
    selectors, body = m.group(1), m.group(2)
    required = [
        "a:focus-visible",
        "button:focus-visible",
        "input:focus-visible",
        "select:focus-visible",
        "textarea:focus-visible",
        "summary:focus-visible",
        "video:focus-visible",
        '[tabindex="0"]:focus-visible',
        '[role="button"]:focus-visible',
    ]
    for sel in required:
        assert sel in selectors, f"{sel} missing from global :focus-visible selector"
    assert "var(--focus-outer)" in body
    assert "var(--focus-inner)" in body
    assert "box-shadow:" in body


def test_dual_ring_focus_tokens_meet_wcag_3_to_1_contrast() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    # Dark theme tokens in :root
    root_block = re.search(r":root\s*\{([^}]+)\}", css)
    assert root_block is not None
    dark_outer = re.search(r"--focus-outer:\s*(#[0-9a-fA-F]{6})", root_block.group(1))
    dark_inner = re.search(r"--focus-inner:\s*(#[0-9a-fA-F]{6})", root_block.group(1))
    assert dark_outer and dark_inner
    for bg in ("#0b0b0d", "#17171c"):
        assert _contrast_ratio(dark_outer.group(1), bg) >= 3.0
    assert _contrast_ratio(dark_outer.group(1), dark_inner.group(1)) >= 3.0

    # Light theme tokens in :root[data-theme="light"]
    light_block = re.search(r':root\[data-theme="light"\]\s*\{([^}]+)\}', css)
    assert light_block is not None
    light_outer = re.search(r"--focus-outer:\s*(#[0-9a-fA-F]{6})", light_block.group(1))
    light_inner = re.search(r"--focus-inner:\s*(#[0-9a-fA-F]{6})", light_block.group(1))
    assert light_outer and light_inner
    for bg in ("#f2efe8", "#fffdf8"):
        assert _contrast_ratio(light_outer.group(1), bg) >= 3.0
    assert _contrast_ratio(light_outer.group(1), light_inner.group(1)) >= 3.0

    # .band override tokens on #ff5a36
    band_block = re.search(r"\.band\s*\{([^}]+)\}", css)
    assert band_block is not None
    band_outer = re.search(r"--focus-outer:\s*(#[0-9a-fA-F]{6})", band_block.group(1))
    band_inner = re.search(r"--focus-inner:\s*(#[0-9a-fA-F]{6})", band_block.group(1))
    assert band_outer and band_inner
    assert _contrast_ratio(band_outer.group(1), "#ff5a36") >= 3.0
    assert _contrast_ratio(band_inner.group(1), "#ff5a36") >= 3.0
    assert _contrast_ratio(band_outer.group(1), band_inner.group(1)) >= 3.0


def test_viewer_node_select_btn_uses_shared_focus_tokens() -> None:
    css = VIEWER_CSS.read_text(encoding="utf-8")
    m = re.search(r"\.node-select-btn:focus-visible\s*\{([^}]+)\}", css)
    assert m is not None
    body = m.group(1)
    assert "var(--focus-outer)" in body
    assert "var(--focus-inner)" in body
    assert "outline: 1px" not in body


def test_mobile_scroll_padding_bottom_and_float_cta_visibility() -> None:
    css = STYLE_CSS.read_text(encoding="utf-8")
    m = re.search(r"@media\s*\(max-width:\s*720px\)\s*\{[^}]*scroll-padding-bottom:\s*(\d+)px", css)
    assert m is not None, "scroll-padding-bottom missing inside @media (max-width: 720px)"
    assert int(m.group(1)) >= 84
    assert re.search(r"\.float-cta\.away\s*\{[^}]*visibility:\s*hidden", css)


def test_home_pages_toggle_inert_on_float_cta() -> None:
    js = HOME_JS.read_text(encoding="utf-8")
    assert "cta.inert = away" in js, f"cta.inert toggle missing in {HOME_JS}"
    assert "document.activeElement === cta" in js, f"focus handoff missing in {HOME_JS}"
    assert '<script src="home.js"></script>' in INDEX_EN.read_text(encoding="utf-8")
    assert '<script src="../home.js"></script>' in INDEX_ES.read_text(encoding="utf-8")


def test_viewer_dialog_triggers_expose_dialog_aria_semantics() -> None:
    for rel in ("site/viewer/viewer.html", "site/es/viewer.html"):
        html_text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        for btn_id, modal_id in (
            ("export-open", "export-modal"),
            ("open-url-button", "url-modal"),
            ("share-view", "share-modal"),
        ):
            m = re.search(rf'<button\b[^>]*\bid="{btn_id}"[^>]*>', html_text)
            assert m is not None, f"#{btn_id} missing in {rel}"
            tag = m.group(0)
            assert 'aria-haspopup="dialog"' in tag, f"#{btn_id} missing aria-haspopup='dialog' in {rel}"
            assert f'aria-controls="{modal_id}"' in tag, f"#{btn_id} missing aria-controls='{modal_id}' in {rel}"


def test_skip_link_stacking_tokens_and_layer_order() -> None:
    style_css = STYLE_CSS.read_text(encoding="utf-8")
    viewer_css = VIEWER_CSS.read_text(encoding="utf-8")

    root_block = re.search(r":root\s*\{([^}]+)\}", style_css)
    assert root_block is not None, ":root block missing in site/style.css"
    root_body = root_block.group(1)

    tokens: dict[str, int] = {}
    for name in (
        "--z-float",
        "--z-nav",
        "--z-nav-overlay",
        "--z-skip",
        "--z-modal",
        "--z-export-modal",
    ):
        m = re.search(rf"{re.escape(name)}\s*:\s*(\d+)\s*;", root_body)
        assert m is not None, f"{name} token missing in :root of site/style.css"
        tokens[name] = int(m.group(1))

    assert tokens["--z-skip"] > tokens["--z-nav"], "--z-skip must stack above --z-nav"
    assert tokens["--z-skip"] > tokens["--z-nav-overlay"], (
        "--z-skip must stack above --z-nav-overlay"
    )
    assert tokens["--z-skip"] < 100, "--z-skip must remain below viewer modals (< 100)"

    assert tokens["--z-skip"] < tokens["--z-modal"], "--z-skip must remain below --z-modal"
    assert tokens["--z-skip"] < tokens["--z-export-modal"], (
        "--z-skip must remain below --z-export-modal"
    )

    assert re.search(r"dialog\.viewer-dialog\s*\{", viewer_css), (
        "native dialog.viewer-dialog shell rule missing in site/viewer/viewer.css"
    )
    fallback_dialog = re.search(
        r'dialog\.viewer-dialog\[data-fallback-open="true"\]\s*\{[^}]*z-index:\s*(?:var\(--z-export-modal,\s*)?(\d+)\)?',
        viewer_css,
    )
    assert fallback_dialog is not None, (
        "fallback dialog stacking rule missing in site/viewer/viewer.css"
    )
    assert tokens["--z-skip"] < int(fallback_dialog.group(1))

    skip_rule = re.search(r"\.skip\s*\{([^}]+)\}", style_css)
    assert skip_rule is not None
    skip_body = skip_rule.group(1)
    assert "position: fixed" in skip_body
    assert "z-index: var(--z-skip)" in skip_body
    assert "border: 1px solid var(--control-edge)" in skip_body

    assert re.search(r"nav\.top\s*\{[^}]*z-index:\s*var\(--z-nav\)", style_css)
    assert re.search(r"nav\.top \.nav-pop\s*\{[^}]*z-index:\s*var\(--z-nav-overlay\)", style_css)
    assert re.search(
        r"nav\.top \.drawer-panel\s*\{[^}]*z-index:\s*var\(--z-nav-overlay\)", style_css
    )
    assert re.search(r"\.float-cta\s*\{[^}]*z-index:\s*var\(--z-float\)", style_css)

