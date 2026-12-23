"""A clean store that lists a facet twice (#1196, child of #79).

The composite route drops the second copy (stage 15).  The clean-store route
now applies the same law, on the same terms: only on a mesh that is not
manifold, and only when the result is manifold.  ``tests/test_port_fidelity.py``
runs the four fixtures through the Rust port and compares the bytes.
"""

from __future__ import annotations

import pytest

from catpart.geometry.export import (
    WARN_DEDUP,
    WARN_DEDUP_DECLINED,
    _export_data,
)
from fixtures_gen import build_fixture

DEDUP = {WARN_DEDUP, WARN_DEDUP_DECLINED}


def _export(variant: str):
    summary, points, triangles = _export_data(build_fixture(variant=variant))
    classes = [w["class"] for w in summary["warnings"] if w["class"] in DEDUP]
    return summary, points, triangles, classes


def test_the_second_copy_of_a_facet_goes() -> None:
    _, box_points, box, _ = _export("geometry")
    summary, points, triangles, classes = _export("geometry-relisted-facet")
    assert classes == [WARN_DEDUP]
    assert summary["mesh"]["manifold"] and summary["mesh"]["closed"]
    # The copy that the file lists first stays, with its own winding.
    assert (points, triangles) == (box_points, box)
    assert summary["triangle_count"] == 12


def test_a_mesh_that_the_law_cannot_solve_keeps_its_triangles() -> None:
    _, _, box, _ = _export("geometry")
    summary, _, triangles, classes = _export("geometry-relisted-facet-fin")
    assert classes == [WARN_DEDUP_DECLINED]
    assert not summary["mesh"]["manifold"]
    assert triangles[:12] == box and len(triangles) == 14
    assert sorted(triangles[12]) in [sorted(tri) for tri in box]


def test_the_wall_that_two_boxes_share_is_not_a_copy() -> None:
    summary, points, triangles, classes = _export("geometry-relisted-facet-two-boxes")
    assert classes == [WARN_DEDUP]
    assert summary["mesh"]["manifold"] and summary["mesh"]["closed"]
    assert len(triangles) == 24
    # The two triangles of the wall are there once for each box.
    places = [tuple(sorted(points[i] for i in triangle)) for triangle in triangles]
    assert len(set(places)) == 22


def test_a_refused_extended_record_stops_the_law() -> None:
    summary, _, triangles, classes = _export("geometry-relisted-facet-extended")
    # Without the copy the mesh is manifold, and one triangle is missing.
    assert classes == []
    assert not summary["mesh"]["manifold"]
    assert len(triangles) == 12
    assert "extended-header-geometry-declined" in {w["class"] for w in summary["warnings"]}


@pytest.mark.parametrize("variant", ["geometry", "geometry-open-shell", "geometry-u16be-facets"])
def test_a_manifold_mesh_is_not_touched(variant: str) -> None:
    summary, _, _, classes = _export(variant)
    assert summary["mesh"]["manifold"]
    assert classes == []


@pytest.mark.parametrize("variant", ["geometry-relisted-facet", "geometry-relisted-facet-fin"])
def test_the_face_ids_stay_parallel_to_the_triangles(variant: str) -> None:
    _, _, plain, _ = _export(variant)
    _, _, triangles, track = _export_data(build_fixture(variant=variant), track_faces=True)
    assert triangles == plain
    # Two triangles for each side of the box, in the order of the file.
    assert track.tri_face_ids[:12] == [face for face in range(6) for _ in range(2)]
    assert len(track.tri_face_ids) == len(triangles)
