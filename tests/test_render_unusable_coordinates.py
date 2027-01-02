"""A damaged coordinate is left out of the picture instead of breaking it."""

import json

import pytest

from catpart.render import render_mesh_to_png

SQUARE = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (10.0, 10.0, 0.0), (0.0, 10.0, 0.0)]
FACES = [(0, 1, 2), (0, 2, 3)]


def _render(tmp_path, name, vertices, triangles):
    out = tmp_path / name
    summary = render_mesh_to_png(vertices, triangles, out, width=64, height=48)
    json.dumps(summary, allow_nan=False)
    return summary, out.read_bytes()


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), 4e19])
def test_an_unusable_point_does_not_change_the_rest_of_the_picture(tmp_path, bad):
    clean, clean_png = _render(tmp_path, "clean.png", SQUARE, FACES)
    summary, png = _render(
        tmp_path, "bad.png", SQUARE + [(bad, 0.0, 0.0)], FACES + [(0, 1, 4)]
    )
    assert png == clean_png
    assert summary["bounding_box"] == clean["bounding_box"]
    assert (summary["vertex_count"], summary["triangle_count"]) == (5, 3)
    assert [w["class"] for w in summary["warnings"]] == ["unusable-coordinate"]


def test_when_no_triangle_can_be_drawn_the_picture_is_empty(tmp_path):
    summary, _ = _render(
        tmp_path, "none.png", SQUARE[:2] + [(float("nan"), 0.0, 0.0)], [(0, 1, 2)]
    )
    assert summary["render_mode"] == "empty"
    assert {w["class"] for w in summary["warnings"]} == {
        "unusable-coordinate",
        "empty-mesh",
    }
