"""Tests for the structured describer (dyn-35).

Corpus-free: the part fixtures reuse the synthetic spec-tree builders of
``tests/test_spec_tree.py`` and the assembly fixture builders of
``catpart.fixtures_assembly``; the product poses are the canonical
assembly fixture's known transforms.  Pinned here:

- the document validates against the committed ``describe-v1`` schema and
  round-trips through JSON;
- the honest labels: a feature type is never given a decoded meaning, a
  parameter never gets a decoded unit or owner, a constraint never gets
  operands, and a pose is never claimed ``placed`` without a pose;
- fail-closed input handling (``DescribeError`` classes, no raw
  exceptions) and the null-section reasons;
- ``to_prompt`` determinism and the documented token heuristic;
- the known-unknown list still matches ``docs/format/dictionary.json``;
- the coverage-CSV checker accepts a consistent synthetic pair and
  rejects each kind of dishonesty it is there to catch.
"""

from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

import pytest

from catpart.describe import (
    CONFIDENCE_INFERENCE,
    DescribeError,
    describe,
    to_prompt,
)
from catpart.fixtures_assembly import (
    build_catfile,
    fixture_assembly_canonical,
    generate_synthetic_part,
)
from catpart.schema import load_schema
from catpart.schema.validate import validate

REPO_ROOT = Path(__file__).resolve().parents[1]
DICTIONARY = REPO_ROOT / "docs" / "format" / "dictionary.json"

SKELETON = bytes.fromhex("80000000e8c00701")


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


#: Reuse the dyn-19 spec-tree fixture builders instead of copying them.
SPEC_TREE = _load_module("_describe_test_spec_tree", Path(__file__).with_name("test_spec_tree.py"))
framed = SPEC_TREE.framed
parameter = SPEC_TREE.parameter


def spec_tree_part() -> bytes:
    """A synthetic .CATPart carrying two feature names and two parameters."""
    payload = (
        framed("Pad1")
        + framed("Sketch.1")
        + parameter("Hole_Diameter", 6.5)
        + parameter("LineAngle", 45.0)
    )
    return build_catfile(records=(("CATPrtCont", "CATIA"),), payload=payload)


def test_part_document_is_schema_valid():
    description = describe(spec_tree_part(), mesh=False)
    document = description.to_dict()
    validate(document, load_schema("describe-v1"))
    assert document["schema_version"] == 1
    assert document["file"]["kind"] == "part"
    assert document["file"]["kind_confidence"] == "confirmed"
    assert [item["name"] for item in document["features"]["items"]] == ["Pad1", "Sketch.1"]
    assert [item["type_token"] for item in document["features"]["items"]] == ["Pad", "Sketch"]
    assert [item["name"] for item in document["parameters"]["items"]] == [
        "Hole_Diameter",
        "LineAngle",
    ]


def test_feature_kind_is_null_with_its_reason():
    document = describe(spec_tree_part(), mesh=False).to_dict()
    for item in document["features"]["items"]:
        assert item["kind"] is None
        assert "feature_type_semantics" in item["kind_reason"]


def test_parameter_unit_and_owner_are_never_decoded():
    document = describe(spec_tree_part(), mesh=False).to_dict()
    by_name = {item["name"]: item for item in document["parameters"]["items"]}
    assert by_name["Hole_Diameter"]["feature"] is None
    assert by_name["Hole_Diameter"]["unit_family"] == "length"
    assert by_name["Hole_Diameter"]["unit_family_confidence"] == CONFIDENCE_INFERENCE
    assert by_name["LineAngle"]["unit_family"] == "angle"
    for item in by_name.values():
        assert item["feature"] is None
        assert "feature_dependency_graph" in item["feature_reason"]


def test_product_instances_carry_w9_poses():
    fixture = fixture_assembly_canonical()
    document = describe(fixture.product_bytes, mesh=False).to_dict()
    assert document["file"]["kind"] == "product"
    instances = {item["name"]: item for item in document["instances"]["items"]}
    assert set(instances) == {"Base.1", "Arm.1", "Bolt.1"}
    assert instances["Base.1"]["pose"] == [0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    arm = instances["Arm.1"]["pose"]
    assert len(arm) == 7
    assert arm[:3] == [10.0, 20.0, 30.0]
    assert arm[3] == pytest.approx(2**-0.5)
    assert arm[6] == pytest.approx(2**-0.5)


def test_a_pose_is_never_missing_on_a_placed_instance():
    """The anti-masking rule holds on every synthetic assembly fixture."""
    from catpart.fixtures_assembly import (
        fixture_assembly_identity,
        fixture_assembly_partial,
        fixture_assembly_undecodable,
    )

    for builder in (
        fixture_assembly_canonical,
        fixture_assembly_identity,
        fixture_assembly_partial,
        fixture_assembly_undecodable,
    ):
        document = describe(builder().product_bytes, mesh=False).to_dict()
        for item in document["instances"]["items"]:
            if item["pose"] is None:
                assert item["pose_status"] != "placed"
                assert item["pose_reason"]


@pytest.mark.parametrize(
    ("data", "error_class"),
    [
        (b"", "truncated-header"),
        (b"short", "truncated-header"),
        (b"NOPE" * 16, "not-a-catia-container"),
    ],
)
def test_garbage_fails_closed_with_a_classified_error(data, error_class):
    with pytest.raises(DescribeError) as caught:
        describe(data)
    assert caught.value.error_class == error_class
    assert caught.value.detail


def test_truncated_but_valid_header_returns_an_honest_document():
    document = describe(generate_synthetic_part("Cut")[:32], mesh=False).to_dict()
    assert document["file"]["kind"] == "unknown"
    assert document["features"]["total"] == 0
    assert document["parameters"]["total"] == 0
    assert document["known_unknowns"]["unaccounted_byte_fraction"] <= 1.0


def test_magic_only_file_accounts_every_byte():
    data = generate_synthetic_part("Accounting", seed=3)
    document = describe(data, mesh=False).to_dict()
    unknowns = document["known_unknowns"]
    accounted = unknowns["accounted_bytes"]
    assert (
        accounted["header"] + accounted["tail_catalog"] + accounted["trailer"]
        + unknowns["unaccounted_bytes"]
        == len(data)
    )
    assert 0.0 <= unknowns["unaccounted_byte_fraction"] <= 1.0


def test_null_sections_have_absent_reasons():
    document = describe(spec_tree_part(), mesh=False).to_dict()
    for key in ("bbox", "volume", "area", "geometry", "exact_step"):
        assert document[key] is None
        assert document["absent"][key]
    assert document["absent"]["exact_step"].startswith("exact=False")


def test_mesh_sections_on_a_geometry_bearing_part():
    document = describe(generate_synthetic_part("Box", seed=2)).to_dict()
    assert document["bbox"] is not None
    assert document["area"]["value"] > 0
    assert document["volume"]["value"] > 0
    geometry = document["geometry"]
    assert geometry is not None
    assert geometry["mesh"]["triangle_count"] > 0
    assert geometry["face_groups"]["total"] >= 1
    assert isinstance(geometry["closed_shell"], bool)
    for family, residual in geometry["face_groups"]["fit_residuals"].items():
        assert residual["count"] > 0
        assert residual["rms_mm_max"] >= 0
        assert family in geometry["face_groups"]["by_family"]


def test_document_is_json_round_trippable():
    description = describe(spec_tree_part(), mesh=False)
    assert json.loads(description.to_json()) == description.to_dict()


def test_to_prompt_is_deterministic_and_bounded():
    document = describe(spec_tree_part(), mesh=False)
    first = to_prompt(document, max_tokens=256)
    second = to_prompt(document, max_tokens=256)
    assert first == second
    assert len(first) <= 256 * 4
    assert "features 2" in first
    assert "known unknowns 13" in first
    assert "[=]" in first  # the assumption marker for mm
    small = to_prompt(document, max_tokens=32)
    assert len(small) <= 32 * 4


def test_to_prompt_rejects_a_non_positive_budget():
    document = describe(spec_tree_part(), mesh=False)
    with pytest.raises(ValueError):
        to_prompt(document, max_tokens=0)


def test_known_unknowns_match_the_format_dictionary():
    from catpart.describe.describe import KNOWN_UNKNOWN_ENTRIES

    entries = {entry["id"]: entry for entry in json.loads(DICTIONARY.read_text())["entries"]}
    for entry in KNOWN_UNKNOWN_ENTRIES:
        reference = entries[entry["id"]]
        assert reference["confidence"] == entry["confidence"], entry["id"]
        assert reference["semantic_layer"] == entry["layer"], entry["id"]
    assert {entry["id"] for entry in KNOWN_UNKNOWN_ENTRIES} == {
        name for name, entry in entries.items() if entry["confidence"] in ("negative", "unknown")
    }


def test_cli_json_and_text(tmp_path, capsys):
    from catpart.describe.cli import main

    path = tmp_path / "synthetic.CATPart"
    path.write_bytes(spec_tree_part())
    assert main([str(path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["file"]["kind"] == "part"

    assert main([str(path), "--no-mesh"]) == 0
    text = capsys.readouterr().out
    assert text.startswith("CATPart")
    assert "known unknowns 13" in text


def test_cli_error_is_machine_readable(tmp_path, capsys):
    from catpart.describe.cli import main

    path = tmp_path / "garbage.bin"
    path.write_bytes(b"not a catia file")
    assert main([str(path), "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    error = json.loads(captured.err)
    assert error["error_class"] == "truncated-header"
    assert error["detail"]

    assert main([str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("catpart-describe: error:")


# ---------------------------------------------------------------------------
# the coverage-CSV checker


CHECKER = _load_module(
    "_describe_test_checker",
    REPO_ROOT / "scripts" / "triage" / "check_describe_csvs.py",
)


def _coverage_row(sha16: str = "0018ec386764dcea", **overrides) -> dict:
    row = {column: "" for column in CHECKER.COVERAGE_HEADER}
    row.update(
        {
            "sha16": sha16,
            "path": "model/Product1.CATProduct",
            "kind": "product",
            "split": "dev",
            "ok": "1",
            "error_class": "",
            "error_detail": "",
            "file_section": "1",
            "units_section": "1",
            "bbox_section": "0",
            "mesh_section": "0",
            "features_section": "1",
            "parameters_section": "0",
            "constraints_section": "0",
            "instances_section": "1",
            "geometry_section": "0",
            "exact_step_section": "0",
            "known_unknowns_section": "1",
            "feature_count": "4",
            "parameter_count": "0",
            "constraint_count": "0",
            "instance_count": "3",
            "face_group_count": "0",
            "surface_family_count": "0",
            "closed_shell": "",
            "known_unknown_count": "14",
            "known_unknown_byte_fraction": "0.900000",
            "vertex_count": "",
            "triangle_count": "",
            "runtime_s": "0.100000",
        }
    )
    row.update(overrides)
    return row


def _write_pair(tmp_path: Path, rows: list[dict]) -> tuple[Path, Path]:
    coverage = tmp_path / "describe-coverage.csv"
    summary = tmp_path / "describe-summary.csv"
    with open(coverage, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CHECKER.COVERAGE_HEADER)
        writer.writeheader()
        writer.writerows(rows)
    with open(summary, "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(CHECKER.SUMMARY_HEADER)
        for metric, (value, detail) in CHECKER.expected_summary(rows).items():
            writer.writerow((metric, value, detail))
    return coverage, summary


def test_checker_accepts_a_consistent_pair(tmp_path):
    rows = [
        _coverage_row(),
        _coverage_row(
            sha16="0018baa84f3bff6b",
            path="sample/part.CATPart",
            kind="part",
            ok="0",
            error_class="timeout",
            error_detail="no result within 120s",
            file_section="",
            units_section="",
            features_section="",
            instances_section="",
            known_unknowns_section="",
            feature_count="",
            instance_count="",
            known_unknown_count="",
            known_unknown_byte_fraction="",
            runtime_s="120.000000",
        ),
    ]
    coverage, summary = _write_pair(tmp_path, rows)
    assert CHECKER.check(coverage, summary) == []


def test_checker_rejects_a_stale_summary(tmp_path):
    coverage, summary = _write_pair(tmp_path, [_coverage_row()])
    with open(summary, newline="") as handle:
        rows = list(csv.reader(handle))
    for row in rows:
        if row and row[0] == "files_ok":
            row[1] = "0"  # no longer matches the coverage row
    with open(summary, "w", newline="") as handle:
        csv.writer(handle).writerows(rows)
    problems = CHECKER.check(coverage, summary)
    assert any("files_ok" in problem for problem in problems)


def test_checker_rejects_a_held_out_row(tmp_path):
    coverage, summary = _write_pair(
        tmp_path, [_coverage_row(split="heldout")]
    )
    problems = CHECKER.check(coverage, summary)
    assert any("held-out never committed" in problem for problem in problems)


def test_checker_rejects_a_placed_row_without_counts(tmp_path):
    coverage, summary = _write_pair(
        tmp_path, [_coverage_row(ok="1", error_class="crash")]
    )
    problems = CHECKER.check(coverage, summary)
    assert any("carries an error" in problem for problem in problems)


def test_describe_open_shell_withholds_volume_and_keeps_area(build_fixture):
    data = build_fixture("part", seed=3, variant="geometry-open-shell")
    description = describe(data)
    document = description.to_dict()
    validate(document, load_schema("describe-v1"))

    assert document["volume"] is None
    assert "open-shell" in document["absent"]["volume"]
    assert document["area"] is not None
    assert document["area"]["value"] == 12400.0
    assert document["geometry"]["closed_shell"] is False

    prompt = to_prompt(description)
    assert "area=12400 mm2" in prompt
    assert "volume=null" in prompt
    assert "open-shell" in prompt


def test_describe_closed_solid_matches_compute_mass_properties_from_flags(build_fixture):
    from catpart.export.properties import compute_mass_properties_from_flags
    from catpart.geometry.export import export_mesh_with_faces

    data = build_fixture("part", seed=3, variant="geometry")
    description = describe(data)
    document = description.to_dict()
    validate(document, load_schema("describe-v1"))

    summary, vertices, triangles, _ = export_mesh_with_faces(data)
    mesh_flags = summary["mesh"]
    expected = compute_mass_properties_from_flags(
        vertices,
        triangles,
        manifold=bool(mesh_flags["manifold"]),
        closed=bool(mesh_flags["closed"]),
        oriented=bool(mesh_flags["oriented"]),
    )
    assert expected["volume_valid"] is True
    assert document["volume"] is not None
    assert document["volume"]["value"] == pytest.approx(expected["volume"])
    assert "catpart.export.properties.compute_mass_properties_from_flags" in document["volume"]["source"]
    assert document["area"]["value"] == pytest.approx(expected["surface_area"])
    assert "volume" not in document["absent"]

