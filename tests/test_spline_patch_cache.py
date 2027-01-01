"""A patch that leaves the patch cache keeps its projections (#872)."""

from catpart.brep import spline_geometry as sg


def _params(height: float) -> dict:
    return {
        "control_points": (
            ((0.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
            ((1.0, 0.0, 0.0), (1.0, 1.0, height)),
        ),
        "weights": None,
        "u_degree": 1,
        "v_degree": 1,
        "u_knots": (0.0, 1.0),
        "v_knots": (0.0, 1.0),
        "u_multiplicities": (2, 2),
        "v_multiplicities": (2, 2),
    }


def _reset(monkeypatch, patches: int, retired: int) -> None:
    monkeypatch.setattr(sg, "_PATCH_CACHE_SIZE", patches)
    monkeypatch.setattr(sg, "_RETIRED_LIMIT", retired)
    monkeypatch.setattr(sg, "_patches", type(sg._patches)())
    monkeypatch.setattr(sg, "_retired", type(sg._retired)())
    monkeypatch.setattr(sg, "_retired_size", 0)


def test_evicted_patch_gets_its_projections_back(monkeypatch) -> None:
    _reset(monkeypatch, patches=1, retired=10_000)
    first, second = _params(0.5), _params(1.5)
    point = (0.4, 0.6, 2.0)
    answer = sg.surface_nearest(first, point)
    sg.surface_nearest(second, point)
    assert sg.surface_nearest(first, point) is answer


def test_retired_entries_are_bounded(monkeypatch) -> None:
    _reset(monkeypatch, patches=1, retired=0)
    first, second = _params(0.5), _params(1.5)
    point = (0.4, 0.6, 2.0)
    answer = sg.surface_nearest(first, point)
    sg.surface_nearest(second, point)
    again = sg.surface_nearest(first, point)
    assert again == answer and again is not answer
    assert not sg._retired and sg._retired_size == 0
