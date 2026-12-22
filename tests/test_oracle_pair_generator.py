"""Dry-run tests for scripts/oracle/catia_pair_generator.py (N-512, #888)."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "oracle"))

import catia_pair_generator as generator  # noqa: E402


def _spec(**change) -> dict:
    return {
        "id": "synthetic",
        "seed": "plate",
        "change": change,
        "expect": {"bytes": {"must_differ": [], "must_not_differ": []}, "report": {}},
    }


def test_thirty_specs_with_unique_ids_cover_every_kind() -> None:
    specs = generator.load_specs(generator.DEFAULT_SPECS)
    ids = [spec["id"] for spec in specs]
    assert len(specs) == 30
    assert len(set(ids)) == len(ids)
    assert {spec["change"]["kind"] for spec in specs} == generator.CHANGE_KINDS


def test_dry_run_over_all_specs_is_stable() -> None:
    specs = generator.load_specs(generator.DEFAULT_SPECS)
    first, second = io.StringIO(), io.StringIO()
    generator.run_pairs(specs, dry_run=True, out_dir=Path("unused"), out=first.write)
    generator.run_pairs(specs, dry_run=True, out_dir=Path("unused"), out=second.write)
    text = first.getvalue()
    assert text == second.getvalue()
    for spec in specs:
        assert f"# spec: {spec['id']}" in text
    assert "shape_factory.add_new_pad" in text
    assert "save_as(" in text


def test_dimension_dry_run_prints_the_limit_call() -> None:
    specs = generator.load_specs(generator.DEFAULT_SPECS)
    spec = generator.spec_by_id(specs, "dim-pad-thickness-plate")
    out = io.StringIO()
    generator.run_pairs([spec], dry_run=True, out_dir=Path("unused"), out=out.write)
    assert 'first_limit.dimension.valuate_from_string("15.0mm")' in out.getvalue()


def test_unknown_change_kind_fails() -> None:
    with pytest.raises(generator.SpecError, match="unknown change kind"):
        generator.run_pairs(
            [_spec(kind="explode")],
            dry_run=True,
            out_dir=Path("unused"),
            out=io.StringIO().write,
        )


def test_unknown_feature_fails_in_dry_run() -> None:
    spec = _spec(kind="remove_feature", body="PartBody", feature="NoSuchFeature")
    with pytest.raises(generator.SpecError, match="unknown feature"):
        generator.run_pairs(
            [spec], dry_run=True, out_dir=Path("unused"), out=io.StringIO().write
        )


class GridPart:
    """The seeds and changes on a 0.5 mm grid: enough to know if a volume moves."""

    def __init__(self) -> None:
        self.main = "PartBody"
        self.features: dict[str, list[list]] = {"PartBody": []}

    def add_sketch_rectangle(self, body, plane, x, y, w, h):
        assert plane == "xy"
        return lambda px, py: x < px < x + w and y < py < y + h

    def add_sketch_circle(self, body, plane, cx, cy, radius):
        assert plane == "xy"
        return lambda px, py: (px - cx) ** 2 + (py - cy) ** 2 < radius**2

    def pad(self, body, sketch, size, name) -> None:
        self.features[body].append([name, "pad", sketch, size])

    def pocket(self, body, sketch, size, name) -> None:
        self.features[body].append([name, "pocket", sketch, size])

    def _index(self, body, name) -> int:
        return [feature[0] for feature in self.features[body]].index(name)

    def set_dimension(self, body, feature, limit, value) -> None:
        self.features[body][self._index(body, feature)][3] = value

    def remove_feature(self, body, feature) -> None:
        del self.features[body][self._index(body, feature)]

    def reorder_feature(self, body, feature, after) -> None:
        moved = self.features[body].pop(self._index(body, feature))
        self.features[body].insert(self._index(body, after) + 1, moved)

    def add_body(self, name) -> None:
        self.features[name] = []

    def rename_body(self, name, new_name) -> None:
        self.features[new_name] = self.features.pop(name)

    def set_main_body(self, name) -> None:
        self.main = name

    def _no_geometry(self, *args) -> None:
        pass

    new_part = add_parameter = set_parameter = _no_geometry
    rename_feature = rename_parameter = _no_geometry

    def volume(self) -> int:
        cells = 0
        for ix in range(120):
            for iy in range(100):
                column = 0  # one bit per 0.5 mm of height above the sketch plane
                for _, shape, inside, size in self.features[self.main]:
                    if inside(ix / 2 + 0.25, iy / 2 + 0.25):
                        bits = (1 << round(size * 2)) - 1
                        column = column | bits if shape == "pad" else column & ~bits
                cells += column.bit_count()
        return cells


@pytest.mark.parametrize("spec", generator.load_specs(), ids=lambda spec: spec["id"])
def test_volume_expectation_is_true_for_the_geometry(spec) -> None:
    part = GridPart()
    generator.build_seed(part, spec["seed"])
    before = part.volume()
    generator.apply_change(part, spec["change"])
    report = spec["expect"]["report"]
    assert ("volume" in report["must_differ"]) == (part.volume() != before)
    assert ("volume" in report["must_not_differ"]) == (part.volume() == before)
