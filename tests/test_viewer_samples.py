"""The viewer's sample parts are synthetic fixtures, byte for byte what
tests/fixtures_gen.py builds, never corpus files (ADR-0003). They start with
the CATIA magic, so they are not committed (the binary guard): the publisher
builds them into gh-pages under viewer/samples/."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import fixtures_gen

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"


def _publisher():
    spec = importlib.util.spec_from_file_location("publish_fitness", ROOT / "scripts" / "publish_fitness.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_publisher_builds_each_sample_from_the_generator() -> None:
    pf = _publisher()
    files = pf._sample_files(ROOT)
    assert sorted(files) == sorted(f"viewer/samples/{n}" for n in pf.SAMPLE_VARIANTS)
    for name, variant in pf.SAMPLE_VARIANTS.items():
        want = fixtures_gen.build_fixture("part", seed=0, variant=variant, document_name=pf.SAMPLE_DOCUMENT_NAME)
        assert files[f"viewer/samples/{name}"] == want, name


def test_no_sample_is_committed_under_site() -> None:
    assert not (SITE / "viewer" / "samples").exists()


def test_every_sample_the_site_links_to_is_published() -> None:
    published = set(_publisher().SAMPLE_VARIANTS)
    linked = set()
    for page in ("viewer/viewer.html", "es/viewer.html", "gallery.html"):
        text = (SITE / page).read_text(encoding="utf-8")
        linked |= set(re.findall(r"([a-z0-9-]+\.sample)", text))
    assert linked, "the viewer offers sample parts"
    assert linked <= published, linked - published


def test_viewer_offers_the_box_and_the_curved_surface() -> None:
    html = (SITE / "viewer" / "viewer.html").read_text(encoding="utf-8")
    for name in ("box.sample", "curved-surface.sample"):
        assert f'data-sample="samples/{name}"' in html, name


def test_landing_stage_selectors_are_scoped_under_journey() -> None:
    css = (SITE / "style.css").read_text(encoding="utf-8")
    unscoped = re.findall(r"(?m)^\.stage(?:\b|[\s:{])", css)
    assert not unscoped, f"unscoped .stage rules leak into viewer: {unscoped}"
    for selector in (
        ".journey .stage {",
        ".journey .stage p {",
        ".journey .stage a {",
    ):
        assert selector in css, selector


def test_viewer_helper_rows_use_full_width_flex_basis_and_aligned_s42_controls() -> None:
    css = (SITE / "viewer" / "viewer.css").read_text(encoding="utf-8")
    file_bar_main = re.search(r"\.file-bar-main\s*\{([^}]*)\}", css)
    assert file_bar_main is not None, ".file-bar-main rule missing"
    assert "display: flex" in file_bar_main.group(1)
    assert "flex-wrap: wrap" in file_bar_main.group(1)
    assert "align-items: center" in file_bar_main.group(1)

    s42_controls = re.search(r"\.file-chip,\s*\.file-chip\.s42-demo-button\s*\{([^}]*)\}", css)
    assert s42_controls is not None, ".file-chip, .file-chip.s42-demo-button rule missing"
    assert "display: inline-flex" in s42_controls.group(1)
    assert "align-items: center" in s42_controls.group(1)
    assert "margin: 0" in s42_controls.group(1)

    popover_panel = re.search(r"\.popover-panel\s*\{([^}]*)\}", css)
    assert popover_panel is not None, ".popover-panel rule missing"
    assert "display: flex" in popover_panel.group(1)
    assert "flex-direction: column" in popover_panel.group(1)
