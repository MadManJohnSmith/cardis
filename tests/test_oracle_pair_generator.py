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
        generator.run_pairs([spec], dry_run=True, out_dir=Path("unused"), out=io.StringIO().write)
