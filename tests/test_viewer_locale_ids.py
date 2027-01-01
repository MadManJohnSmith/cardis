"""The Spanish viewer is hand-maintained: it must keep every element the script looks up."""

import re
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "site"


def _ids(page: Path) -> set[str]:
    return set(re.findall(r'\sid="([^"]+)"', page.read_text(encoding="utf-8")))


def test_spanish_viewer_has_the_same_element_ids() -> None:
    assert _ids(SITE / "es" / "viewer.html") == _ids(SITE / "viewer" / "viewer.html")


def test_section_panel_is_labeled_section_landmark_with_h2_in_both_locales() -> None:
    for rel in ("viewer/viewer.html", "es/viewer.html"):
        html = (SITE / rel).read_text(encoding="utf-8")
        assert re.search(
            r'<section\s+id="section-panel"\s+class="section-panel"\s+'
            r'aria-labelledby="section-panel-title"\s+hidden>',
            html,
        ), f"{rel} missing labeled <section id='section-panel'> landmark"
        assert re.search(
            r'<h2\s+id="section-panel-title"\s+class="section-panel-title">[^<]+</h2>',
            html,
        ), f"{rel} missing <h2 id='section-panel-title'> heading"

def test_both_viewers_include_grid_toggle() -> None:
    assert "grid-toggle" in _ids(SITE / "viewer" / "viewer.html")
    assert "grid-toggle" in _ids(SITE / "es" / "viewer.html")
