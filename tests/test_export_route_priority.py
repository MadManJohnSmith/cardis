"""C4: a closing trimmed see-body mesh wins over untrimmed B-spline patches.

The rule is a measured property, not a part list: closed wins; an open
mesh wins only when every record was read and it has fewer boundary
edges than the surface mesh it replaces.
"""

from __future__ import annotations

from types import SimpleNamespace

from catpart.geometry import export
from catpart.geometry.export import _seebody_preferred


def _scan(triangles, records_total=3, records_accepted=3):
    return SimpleNamespace(
        triangles=tuple(triangles),
        records_total=records_total,
        records_accepted=records_accepted,
    )


def test_closed_seebody_mesh_wins_even_over_a_closed_surface() -> None:
    # A tetrahedron: every edge is shared by two triangles.
    closed = [(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]
    assert _seebody_preferred(_scan(closed), 0)


def test_open_seebody_mesh_wins_only_with_every_record_read_and_fewer_edges() -> None:
    one_triangle = [(0, 1, 2)]
    assert _seebody_preferred(_scan(one_triangle), 4)
    assert not _seebody_preferred(_scan(one_triangle), 3)
    assert not _seebody_preferred(
        _scan(one_triangle, records_total=4, records_accepted=3), 4
    )
    assert not _seebody_preferred(_scan(()), 4)


def _surface_result(untrimmed: int) -> SimpleNamespace:
    return SimpleNamespace(
        candidates=1,
        e5_candidates=0,
        has_mesh=True,
        vertices=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
        triangles=[(0, 1, 2)],
        e5_evaluable=0,
        evaluable=1,
        tessellated=1,
        untrimmed_domain=untrimmed,
        untrimmed_tail_bytes=4,
        degenerate_filtered=0,
        degenerate=0,
        points=3,
        tolerances=[1e-3],
        block=0,
        decoded=1,
        refused=0,
        e5_decoded=0,
        e5_tessellated=0,
    )


def test_untrimmed_surface_route_yields_to_the_preferred_seebody(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        export.surface, "scan_part", lambda _data: _surface_result(1)
    )
    monkeypatch.setattr(
        export.seebody_gp,
        "scan_part",
        lambda _data: _scan([(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]),
    )
    sentinel = ({"route": "seebody"}, [], [])
    monkeypatch.setattr(export, "_seebody_export", lambda *a, **k: sentinel)
    assert export._surface_fallback(b"x", None) == sentinel


def test_trimmed_surface_route_keeps_the_surface(monkeypatch) -> None:
    monkeypatch.setattr(
        export.surface, "scan_part", lambda _data: _surface_result(0)
    )
    monkeypatch.setattr(
        export.seebody_gp,
        "scan_part",
        lambda _data: _scan([(0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3)]),
    )
    monkeypatch.setattr(
        export, "_seebody_export", lambda *a, **k: (_ for _ in ()).throw(AssertionError())
    )
    summary, _vertices, _triangles = export._surface_fallback(b"x", None)
    assert summary["triangle_count"] == 1
