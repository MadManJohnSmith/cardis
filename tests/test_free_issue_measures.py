"""Positive controls of dyn-916 (#80) and dyn-917 (#50), on synthetic files."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from fixtures_gen import build_fixture

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/triage"))
import build_dyn916_route_decisions as routes  # noqa: E402
import build_dyn917_open_rate_by_family as open_rate  # noqa: E402


def _corpus(tmp_path: Path, variant: str | None) -> Path:
    path = tmp_path / "part.CATPart"
    path.write_bytes(build_fixture(variant=variant))
    return path


@pytest.mark.parametrize(
    ("variant", "route"),
    [
        ("geometry-composite-law-dedup-unordered", "dedup"),
        ("geometry-composite-law-primary-keep-relist", "relist"),
        ("geometry-unrouted-elementspace-multi-region", "multiregion"),
        ("geometry-point-grid", "grid"),
    ],
)
def test_a_route_that_acts_is_counted(tmp_path, monkeypatch, variant, route):
    _corpus(tmp_path, variant)
    part = {"sha256": "0" * 64, "local_path": "part.CATPart"}
    monkeypatch.setattr(routes, "dev_parts", lambda: [part])
    (row,) = routes.run(tmp_path, workers=1)
    assert row["exported"] == "1"
    assert row[f"{route}_called"] != "0"
    assert row[f"{route}_adopted"] == "1"


@pytest.mark.parametrize(
    ("variant", "kind", "l2"),
    [
        ("geometry", "mesh", "pass"),
        ("geometry-composite-law-dedup-declined", "mesh", "fail"),
        ("geometry-no-surface-points", "display", "fail"),
        ("geometry-no-surface-curves", "display", "fail"),
        (None, "blank", "fail"),
    ],
)
def test_open_kind_of_an_export(tmp_path, variant, kind, l2):
    row = open_rate.measure(("0" * 64, str(_corpus(tmp_path, variant))))
    assert (row["open_kind"], row["l2"]) == (kind, l2)


def test_only_dev_parts_enter_the_frame():
    rows = open_rate.frame()
    assert len(rows) == 1381
    assert all(r["family"] in open_rate.FAMILIES for r in rows)
