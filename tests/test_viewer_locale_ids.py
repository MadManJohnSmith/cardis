"""The Spanish viewer is hand-maintained: it must keep every element the script looks up."""

import re
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "site"


def _ids(page: Path) -> set[str]:
    return set(re.findall(r'\sid="([^"]+)"', page.read_text(encoding="utf-8")))


def test_spanish_viewer_has_the_same_element_ids() -> None:
    assert _ids(SITE / "es" / "viewer.html") == _ids(SITE / "viewer" / "viewer.html")


def test_both_viewers_include_grid_toggle() -> None:
    assert "grid-toggle" in _ids(SITE / "viewer" / "viewer.html")
    assert "grid-toggle" in _ids(SITE / "es" / "viewer.html")
