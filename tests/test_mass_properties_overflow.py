"""A vertex far outside the float range of a volume term must refuse the mass
properties, not raise (``describe`` printed a traceback)."""

from __future__ import annotations

import json

import pytest

import catpart.geometry.export as geometry_export
from catpart.describe import describe
from catpart.export.properties import compute_mass_properties_from_flags
from fixtures_gen import build_fixture

_TETRA = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]


@pytest.mark.parametrize("big", [1e155, 1e200, 1e308])
def test_huge_vertices_refuse_the_volume(big: float) -> None:
    vertices = [(big, big, 0.0), (-big, big, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
    result = compute_mass_properties_from_flags(
        vertices, _TETRA, manifold=True, closed=True, oriented=True
    )
    assert result["volume"] is None
    assert result["volume_valid"] is False
    json.dumps(result, allow_nan=False)


def test_describe_stays_valid_json_on_huge_vertices(monkeypatch) -> None:
    real = geometry_export._export_data

    def damaged(data, *args, **kwargs):
        summary, vertices, *rest = real(data, *args, **kwargs)
        vertices = [list(v) for v in vertices]
        vertices[0][0], vertices[1][0] = 1e308, -1e308
        return (summary, [tuple(v) for v in vertices], *rest)

    monkeypatch.setattr(geometry_export, "_export_data", damaged)
    document = describe(build_fixture("part", variant="geometry")).to_dict()
    json.dumps(document, allow_nan=False)
    assert document["volume"] is None or document["volume"].get("value") is None
