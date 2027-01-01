"""Regression tests for WCAG 2.2 ARIA roles, panel disclosures, and distinct labels.

Covers all four pages in English and Spanish:
- ``site/index.html`` and ``site/es/index.html``: ``.art.bytes`` exposes
  ``role="img"`` with a localized ``aria-label`` and ``aria-hidden="true"``
  on all decorative ``.row`` children (SC 4.1.2).
- ``site/viewer/viewer.html`` and ``site/es/viewer.html``:
  - ``#mass-panel`` uses the shared ``.fold`` disclosure pattern
    (``<h2 class="fold-head"><button type="button" class="fold-toggle"
    aria-expanded="true" aria-controls="mass-body">`` + ``#mass-body``)
    instead of nesting ``<h2>`` inside ``<summary>`` (SC 1.3.1, 2.4.6, 4.1.2).
  - ``#gizmo-overlay`` contains six native ``<button type="button"
    data-gizmo-face="...">`` controls matching ``CUBE_FACES`` (SC 2.1.1, 4.1.2).
  - ``#share-copy-link`` and ``#share-copy-embed`` keep visible ``Copy`` /
    ``Copiar`` text while exposing distinct localized ``aria-label`` values
    that start with the visible label (SC 2.4.6, 2.5.3, 4.1.2).
"""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SITE = REPO_ROOT / "site"

EXPECTED_CUBE_FACES = ["front", "back", "top", "bottom", "right", "left"]


class _HomeBytesParser(HTMLParser):
    """Extract .art.bytes attributes and its .row children."""

    def __init__(self) -> None:
        super().__init__()
        self.bytes_attrs: dict[str, str | None] | None = None
        self.bytes_depth = 0
        self.rows: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        classes = set((attr_map.get("class") or "").split())
        if self.bytes_depth == 0 and {"art", "bytes"}.issubset(classes):
            self.bytes_attrs = attr_map
            self.bytes_depth = 1
            return
        if self.bytes_depth > 0:
            if "row" in classes:
                self.rows.append(attr_map)
            if tag not in {"input", "br", "img", "hr", "meta", "link"}:
                self.bytes_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if self.bytes_depth > 0:
            self.bytes_depth -= 1


class _ViewerA11yParser(HTMLParser):
    """Inspect #gizmo-overlay, #mass-panel, and share copy buttons."""

    def __init__(self) -> None:
        super().__init__()
        self._stack: list[tuple[str, dict[str, str | None]]] = []
        self.gizmo_attrs: dict[str, str | None] | None = None
        self.gizmo_buttons: list[tuple[dict[str, str | None], str]] = []
        self.mass_tags: list[str] = []
        self.mass_fold_head_h2_button: dict[str, str | None] | None = None
        self.mass_fold_heading_text: str = ""
        self.mass_body_attrs: dict[str, str | None] | None = None
        self.share_buttons: dict[str, tuple[dict[str, str | None], str]] = {}
        self._capture_gizmo_btn_idx: int | None = None
        self._capture_mass_btn = False
        self._capture_share_id: str | None = None

    def _in_id(self, target_id: str) -> bool:
        return any(a.get("id") == target_id for _, a in self._stack)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        elem_id = attr_map.get("id")
        classes = set((attr_map.get("class") or "").split())

        if elem_id == "gizmo-overlay":
            self.gizmo_attrs = attr_map
        elif self._in_id("gizmo-overlay") and tag == "button":
            self.gizmo_buttons.append((attr_map, ""))
            self._capture_gizmo_btn_idx = len(self.gizmo_buttons) - 1

        if self._in_id("mass-panel"):
            self.mass_tags.append(tag)
            if elem_id == "mass-body":
                self.mass_body_attrs = attr_map
            if (
                tag == "button"
                and "fold-toggle" in classes
                and self._stack
                and self._stack[-1][0] == "h2"
                and "fold-head" in set((self._stack[-1][1].get("class") or "").split())
            ):
                self.mass_fold_head_h2_button = attr_map
                self._capture_mass_btn = True

        if elem_id in {"share-copy-link", "share-copy-embed"} and tag == "button":
            self.share_buttons[elem_id] = (attr_map, "")
            self._capture_share_id = elem_id

        if tag not in {"input", "br", "img", "hr", "meta", "link"}:
            self._stack.append((tag, attr_map))

    def handle_endtag(self, tag: str) -> None:
        if tag == "button":
            self._capture_gizmo_btn_idx = None
            self._capture_mass_btn = False
            self._capture_share_id = None
        if self._stack and self._stack[-1][0] == tag:
            self._stack.pop()

    def handle_data(self, data: str) -> None:
        if self._capture_gizmo_btn_idx is not None:
            attrs, text = self.gizmo_buttons[self._capture_gizmo_btn_idx]
            self.gizmo_buttons[self._capture_gizmo_btn_idx] = (attrs, text + data)
        if self._capture_mass_btn:
            self.mass_fold_heading_text += data
        if self._capture_share_id is not None:
            attrs, text = self.share_buttons[self._capture_share_id]
            self.share_buttons[self._capture_share_id] = (attrs, text + data)


@pytest.mark.parametrize(
    ("rel_path", "expected_label"),
    [
        ("index.html", "The first bytes of a CATIA V5 file"),
        ("es/index.html", "Los primeros bytes de un archivo CATIA V5"),
    ],
)
def test_home_bytes_graphic_has_img_role_and_hidden_rows(
    rel_path: str, expected_label: str
) -> None:
    parser = _HomeBytesParser()
    parser.feed((SITE / rel_path).read_text(encoding="utf-8"))

    assert parser.bytes_attrs is not None, f"{rel_path} missing .art.bytes"
    assert parser.bytes_attrs.get("role") == "img"
    assert parser.bytes_attrs.get("aria-label") == expected_label
    assert len(parser.rows) == 5
    for idx, row in enumerate(parser.rows):
        assert row.get("aria-hidden") == "true", f"{rel_path} row {idx} missing aria-hidden=true"


@pytest.mark.parametrize(
    ("rel_path", "expected_heading"),
    [
        ("viewer/viewer.html", "Mass properties"),
        ("es/viewer.html", "Propiedades de masa"),
    ],
)
def test_mass_panel_uses_fold_toggle_disclosure_without_details_summary(
    rel_path: str, expected_heading: str
) -> None:
    parser = _ViewerA11yParser()
    parser.feed((SITE / rel_path).read_text(encoding="utf-8"))

    assert "details" not in parser.mass_tags, f"{rel_path} #mass-panel still uses <details>"
    assert "summary" not in parser.mass_tags, f"{rel_path} #mass-panel still uses <summary>"
    assert parser.mass_fold_head_h2_button is not None, f"{rel_path} missing h2.fold-head > button.fold-toggle"
    assert parser.mass_fold_head_h2_button.get("type") == "button"
    assert parser.mass_fold_head_h2_button.get("aria-expanded") == "true"
    assert parser.mass_fold_head_h2_button.get("aria-controls") == "mass-body"
    assert parser.mass_fold_heading_text.strip() == expected_heading

    assert parser.mass_body_attrs is not None, f"{rel_path} missing #mass-body"
    body_classes = set((parser.mass_body_attrs.get("class") or "").split())
    assert {"fold-body", "mass-body"}.issubset(body_classes)


@pytest.mark.parametrize("rel_path", ["viewer/viewer.html", "es/viewer.html"])
def test_gizmo_overlay_has_six_focusable_face_buttons(rel_path: str) -> None:
    parser = _ViewerA11yParser()
    parser.feed((SITE / rel_path).read_text(encoding="utf-8"))

    assert parser.gizmo_attrs is not None, f"{rel_path} missing #gizmo-overlay"
    assert parser.gizmo_attrs.get("role") == "group"
    faces = [attrs.get("data-gizmo-face") for attrs, _ in parser.gizmo_buttons]
    assert faces == EXPECTED_CUBE_FACES
    for attrs, text in parser.gizmo_buttons:
        assert attrs.get("type") == "button"
        assert text.strip(), f"{rel_path} gizmo button {attrs.get('data-gizmo-face')} has empty label"


@pytest.mark.parametrize(
    ("rel_path", "visible_label", "link_aria", "embed_aria"),
    [
        (
            "viewer/viewer.html",
            "Copy",
            "Copy direct link",
            "Copy embed iframe snippet",
        ),
        (
            "es/viewer.html",
            "Copiar",
            "Copiar enlace directo",
            "Copiar código iframe para insertar",
        ),
    ],
)
def test_share_copy_buttons_have_distinct_label_in_name_aria_labels(
    rel_path: str, visible_label: str, link_aria: str, embed_aria: str
) -> None:
    parser = _ViewerA11yParser()
    parser.feed((SITE / rel_path).read_text(encoding="utf-8"))

    link_attrs, link_text = parser.share_buttons["share-copy-link"]
    embed_attrs, embed_text = parser.share_buttons["share-copy-embed"]

    assert link_text.strip() == visible_label
    assert embed_text.strip() == visible_label
    assert link_attrs.get("aria-label") == link_aria
    assert embed_attrs.get("aria-label") == embed_aria
    assert link_aria.startswith(visible_label)
    assert embed_aria.startswith(visible_label)
    assert link_aria != embed_aria
