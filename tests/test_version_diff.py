"""Tests for the version differ (dyn-34) and its CSV checker.

Corpus-free: synthetic spec-tree bytes built from the documented dyn-14
skeleton (the same helpers ``tests/test_spec_tree.py`` uses), and the
geometry-bearing fixture generator for the mesh path.  The schema test
validates every produced document against the committed
``version-diff-v1`` schema; the checker test runs the triage checker on
synthetic CSVs.
"""

from __future__ import annotations

import difflib

import csv
import importlib.util
import json
import struct
from pathlib import Path

import pytest

from catpart.diff import version_diff
from catpart.parametric.typed_values import TypedValue
from catpart.diff import SCHEMA_NAME, VersionDiff, diff_versions, summarize
from catpart.diff.__main__ import main as diff_main
from catpart.schema import load_schema
from catpart.schema.validate import validate
import fixtures_gen
from fixtures_gen import build_catpart, build_fixture
from test_typed_values import INT, MAGNITUDE, TEXT, TRUTH, Stream, integer, real

REPO_ROOT = Path(__file__).resolve().parents[1]
CHECKER = REPO_ROOT / "scripts" / "triage" / "check_version_diff_csvs.py"

#: The dominant measured prefix (dyn-14 V-02): 80 <u16> <enum> 00 e8 <u8> 07 01.
SKELETON = bytes.fromhex("80000000e8c00701")


def framed(name: str) -> bytes:
    raw = name.encode("ascii")
    return bytes((len(raw) + 1,)) + raw


def value_record(value: float, prefix: bytes = SKELETON) -> bytes:
    return prefix + b"\xe6" + struct.pack("<d", value)


def parameter(name: str, value: float, prefix: bytes = SKELETON) -> bytes:
    return b"\xfe" + framed(name) + value_record(value, prefix)


def _validate(diff: VersionDiff) -> None:
    validate(diff.to_dict(), load_schema(SCHEMA_NAME))


# --------------------------------------------------------------------------
# semantic cases


def test_identical_documents():
    blob = b"\x00\x07Sketch" + parameter("Hole_Depth", 10.0)
    diff = diff_versions(blob, blob)
    _validate(diff)
    document = diff.to_dict()
    assert document["file"]["identical"] is True
    assert document["file"]["changed_bytes"] == 0
    assert document["file"]["explained_fraction"] == 1.0
    assert document["features"]["added"] == []
    assert document["parameters"]["changed"] == []
    assert document["geometry"]["status"] == "skipped"
    assert "byte-identical" in summarize(diff)


def test_parameter_changed():
    a = b"\x00\x07Sketch" + parameter("Hole_Depth", 10.0)
    b = b"\x00\x07Sketch" + parameter("Hole_Depth", 12.5)
    diff = diff_versions(a, b)
    _validate(diff)
    (change,) = diff["parameters"]["changed"]
    assert change["name"] == "Hole_Depth"
    assert change["old"] == 10.0
    assert change["new"] == 12.5
    assert change["unit"] == "mm"
    assert change["unit_confidence"] == "inference"
    assert change["confidence"] == "candidate"
    assert diff["parameters"]["added"] == []
    assert diff["parameters"]["removed"] == []
    assert diff["file"]["explained_bytes"] > 0


def test_angle_unit_family_is_degrees_candidate():
    a = parameter("LineAngle", 45.0)
    b = parameter("LineAngle", 90.0)
    (change,) = diff_versions(a, b)["parameters"]["changed"]
    assert change["unit"] == "deg"
    assert change["unit_confidence"] == "candidate"


def test_non_dimensional_name_has_no_unit():
    a = parameter("focus", 10.0)
    b = parameter("focus", 20.0)
    (change,) = diff_versions(a, b)["parameters"]["changed"]
    assert change["unit"] is None
    assert change["unit_confidence"] is None


def camera(view_angle: float, focus: float, zoom: float) -> bytes:
    return (
        parameter("viewAngle", view_angle)
        + parameter("focus", focus)
        + parameter("zoom", zoom)
    )


def test_saved_view_is_marked_and_kept_out_of_the_parameter_sentence():
    a = parameter("Hole_Depth", 10.0) + camera(13.5, 947.3, 0.0044)
    b = parameter("Hole_Depth", 12.5) + camera(13.5, 406.9, 0.0102)
    diff = diff_versions(a, b)
    _validate(diff)
    marked = {entry["name"]: entry["saved_view"] for entry in diff["parameters"]["changed"]}
    assert marked == {"Hole_Depth": False, "focus": True, "zoom": True}
    text = summarize(diff)
    assert "Parameters: 1 changed (Hole_Depth 10 -> 12.5)." in text
    assert "Saved view (camera, not the design): 2 changed." in text


def test_camera_names_alone_are_design_parameters():
    a = parameter("zoom", 1.0) + parameter("focus", 10.0)
    b = parameter("zoom", 2.0) + parameter("focus", 10.0)
    diff = diff_versions(a, b)
    (change,) = diff["parameters"]["changed"]
    assert change["saved_view"] is False
    assert "zoom 1 -> 2" in summarize(diff)


def test_added_camera_is_a_saved_view():
    diff = diff_versions(parameter("Hole_Depth", 1.0), parameter("Hole_Depth", 1.0) + camera(13.5, 9.0, 0.1))
    assert [entry["saved_view"] for entry in diff["parameters"]["added"]] == [True] * 3
    text = summarize(diff)
    assert "Parameters:" not in text
    assert "Saved view (camera, not the design): 3 added." in text


def test_removed_camera_is_a_saved_view():
    diff = diff_versions(parameter("Hole_Depth", 1.0) + camera(13.5, 9.0, 0.1), parameter("Hole_Depth", 1.0))
    assert [entry["saved_view"] for entry in diff["parameters"]["removed"]] == [True] * 3


def test_last_bits_of_a_value_are_not_a_change():
    a = parameter("Hole_Depth", 62.5) + parameter("Hole_Depth", 20.0)
    b = parameter("Hole_Depth", 62.49999999999994) + parameter("Hole_Depth", 21.0)
    (change,) = diff_versions(a, b)["parameters"]["changed"]
    assert (change["old"], change["new"]) == (20.0, 21.0)


@pytest.mark.parametrize("old", [1e-8, 0.5, 5e6])
def test_small_change_above_the_tolerance_is_reported(old):
    new = old * (1 + 1e-8)
    (change,) = diff_versions(parameter("Hole_Depth", old), parameter("Hole_Depth", new))[
        "parameters"
    ]["changed"]
    assert (change["old"], change["new"]) == (old, new)


def test_parameter_occurrences_align_on_equal_values():
    a = parameter("Hole_Depth", 10.0) + parameter("Hole_Depth", 20.0)
    b = parameter("Hole_Depth", 20.0)
    diff = diff_versions(a, b)
    _validate(diff)
    assert diff["parameters"]["changed"] == []
    assert [entry["value"] for entry in diff["parameters"]["removed"]] == [10.0]


def test_parameter_added_and_removed():
    a = parameter("Hole_Depth", 10.0)
    b = parameter("Hole_Diameter", 4.0)
    diff = diff_versions(a, b)
    _validate(diff)
    assert [entry["name"] for entry in diff["parameters"]["removed"]] == ["Hole_Depth"]
    assert [entry["name"] for entry in diff["parameters"]["added"]] == ["Hole_Diameter"]


def test_feature_added():
    a = b"\x00\x07Sketch"
    b = b"\x00\x07Sketch\x05Pad1"
    diff = diff_versions(a, b)
    _validate(diff)
    (added,) = diff["features"]["added"]
    assert added == {"name": "Pad1", "type": "Pad", "confidence": "confirmed"}
    assert diff["features"]["removed"] == []


def test_feature_removed_and_renamed():
    a = b"\x00\x07Sketch\x09Sketch.1"
    b = b"\x00\x07Sketch\x09Sketch.2"
    diff = diff_versions(a, b)
    _validate(diff)
    assert diff["features"]["added"] == []
    assert diff["features"]["removed"] == []
    (renamed,) = diff["features"]["renamed"]
    assert renamed["type"] == "Sketch"
    assert renamed["old_name"] == "Sketch.1"
    assert renamed["new_name"] == "Sketch.2"
    assert renamed["confidence"] == "inference"


def test_garbage_input_fail_closed():
    a = b"\x00\x01\x02\x03garbage"
    b = b"\x00\x01\x02\x03garbage!"
    diff = diff_versions(a, b)
    _validate(diff)
    document = diff.to_dict()
    assert document["inputs"]["a"]["kind"] == "not-a-catpart"
    assert document["features"]["added"] == []
    assert document["features"]["removed"] == []
    assert document["parameters"]["changed"] == []
    assert document["constraints"]["status"] == "negative"
    assert document["product_instances"]["status"] == "unavailable"
    assert document["geometry"]["status"] == "unavailable"
    assert document["file"]["explained_bytes"] == 0
    assert document["unexplained_bytes"]["total"] > 0


def test_truncated_header_is_not_a_catpart():
    diff = diff_versions(b"short", b"short!")
    assert diff["inputs"]["a"]["kind"] == "not-a-catpart"
    assert diff["file"]["identical"] is False


# --------------------------------------------------------------------------
# geometry


def test_mesh_delta_on_geometry_fixtures():
    a = build_fixture("part", seed=3, variant="geometry")
    b = build_fixture("part", seed=3, variant="geometry-open-shell")
    diff = diff_versions(a, b, mesh=True)
    _validate(diff)
    geometry = diff["geometry"]
    assert geometry["status"] == "ok"
    assert geometry["mesh_a"] is not None and geometry["mesh_b"] is not None
    assert geometry["mesh_a"]["volume"] is not None and geometry["mesh_a"]["volume"] > 0
    assert geometry["mesh_b"]["volume"] is None
    assert geometry["volume_delta"] is None
    assert geometry["bbox_delta"] is not None
    assert geometry["confidence"] == "inference"
    assert isinstance(geometry["face_groups_changed_sample"], list)
    assert len(geometry["face_groups_changed_sample"]) <= 16
    assert diff["inputs"]["a"]["kind"] == "part"
    assert all("open shells included" not in item for item in diff["limits"])


def test_open_shell_diff_withholds_volume_and_closed_diff_preserves_delta():
    open_a = build_fixture("part", seed=1, variant="geometry-open-shell")
    open_b = build_fixture("part", seed=2, variant="geometry-open-shell")
    open_diff = diff_versions(open_a, open_b, mesh=True)
    _validate(open_diff)
    assert open_diff["geometry"]["status"] == "ok"
    assert open_diff["geometry"]["mesh_a"]["volume"] is None
    assert open_diff["geometry"]["mesh_b"]["volume"] is None
    assert open_diff["geometry"]["volume_delta"] is None

    closed_a = build_fixture("part", seed=1, variant="geometry")
    closed_b = build_fixture("part", seed=2, variant="geometry")
    closed_diff = diff_versions(closed_a, closed_b, mesh=True)
    _validate(closed_diff)
    assert closed_diff["geometry"]["status"] == "ok"
    assert closed_diff["geometry"]["mesh_a"]["volume"] > 0
    assert closed_diff["geometry"]["mesh_b"]["volume"] > 0
    assert closed_diff["geometry"]["volume_delta"] == pytest.approx(0.0)


def test_summary_says_that_the_solid_moved(monkeypatch):
    a = build_fixture("part", seed=3, variant="geometry")
    same_place = build_fixture("part", seed=4, variant="geometry")
    monkeypatch.setattr(
        fixtures_gen,
        "GEOMETRY_POOL_WALK",
        tuple((x, y, z - 5.0) for x, y, z in fixtures_gen.GEOMETRY_POOL_WALK),
    )
    b = build_fixture("part", seed=3, variant="geometry")
    diff = diff_versions(a, b)
    assert diff["geometry"]["bbox_delta"]["extent"] == [0.0, 0.0, 0.0]
    # Same areas and normals, 5 mm away: the faces moved, so they changed.
    sample = diff["geometry"]["face_groups_changed_sample"]
    assert diff["geometry"]["face_groups_changed"] >= len(sample) > 0
    assert all(face["centroid_shift"] == pytest.approx(5.0) for face in sample)
    _validate(diff)
    moved = "bbox extent delta 0, 0, 0; bbox min delta 0, 0, -5; bbox max delta 0, 0, -5;"
    assert moved in summarize(diff)
    assert "bbox min delta" not in summarize(diff_versions(a, same_place))


def test_mesh_false_skips_geometry():
    a = build_fixture("part", seed=1, variant="geometry")
    b = build_fixture("part", seed=2, variant="geometry")
    diff = diff_versions(a, b, mesh=False)
    _validate(diff)
    assert diff["geometry"]["status"] == "skipped"
    assert diff["geometry"]["reason"] == "mesh not requested"


def test_product_kind_decodes_instances():
    a = build_fixture("product", seed=1)
    b = build_fixture("product", seed=2)
    diff = diff_versions(a, b)
    _validate(diff)
    assert diff["inputs"]["a"]["kind"] == "product"
    assert diff["constraints"]["status"] == "ok"
    assert diff["product_instances"]["status"] == "ok"


# --------------------------------------------------------------------------
# schema, purity, summary


def test_document_is_a_deep_copy_and_json_serialisable():
    diff = diff_versions(parameter("Hole_Depth", 1.0), parameter("Hole_Depth", 2.0))
    copy = diff.to_dict()
    copy["parameters"]["changed"].clear()
    assert diff["parameters"]["changed"]  # the document itself is untouched
    json.loads(diff.to_json())


def test_summarize_is_deterministic_and_field_only():
    a = b"\x00\x07Sketch" + parameter("Hole_Depth", 10.0)
    b = b"\x00\x07Sketch" + parameter("Hole_Depth", 12.5) + b"\x05Pad1"
    diff = diff_versions(a, b)
    first = summarize(diff)
    assert first == summarize(diff)
    assert "Hole_Depth 10 -> 12.5" in first
    assert "1 added" in first
    assert "1 changed" in first


# --------------------------------------------------------------------------
# CLI


def test_cli_summary_and_json(tmp_path, capsys):
    a = tmp_path / "a.CATPart"
    b = tmp_path / "b.CATPart"
    a.write_bytes(build_catpart(payload=parameter("Hole_Depth", 10.0)))
    b.write_bytes(build_catpart(payload=parameter("Hole_Depth", 11.0)))
    assert diff_main([str(a), str(b)]) == 0
    out = capsys.readouterr().out
    assert "Version diff of" in out
    assert "Hole_Depth 10 -> 11" in out
    assert diff_main([str(a), str(b), "--json"]) == 0
    document = json.loads(capsys.readouterr().out)
    validate(document, load_schema(SCHEMA_NAME))


def test_cli_missing_file_exits_1(tmp_path, capsys):
    assert diff_main([str(tmp_path / "nope"), str(tmp_path / "nope2")]) == 1
    assert "catpart-diff: error:" in capsys.readouterr().err


# --------------------------------------------------------------------------
# the CSV checker


def _load_checker():
    spec = importlib.util.spec_from_file_location("check_version_diff_csvs", CHECKER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_pair_csvs(directory: Path, *, bad_row: bool = False) -> None:
    pairs = directory / "version-diff-pairs.csv"
    with pairs.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "pair_id", "repo", "path", "kind", "size_a", "size_b", "status",
                "runtime_s", "features_added", "features_removed",
                "features_renamed", "params_added", "params_removed",
                "params_changed", "constraints_added", "constraints_removed",
                "instances_added", "instances_removed", "instances_moved",
                "bbox_extent_delta_max", "volume_delta", "triangle_count_delta",
                "face_group_count_delta", "face_groups_changed", "mesh_status",
                "changed_bytes", "explained_bytes", "unexplained_bytes",
                "explained_fraction", "semantic_items", "nonempty_explained",
                "param_geom_checked", "param_geom_agree", "param_geom_disagree",
            ]
        )
        writer.writerow(
            ["vd-0001", "r/p", "a.CATPart", "part", "10", "12", "ok", "0.1",
             "1", "0", "0", "0", "0", "1", "0", "0", "0", "0", "0",
             "0", "0", "0", "0", "0", "ok", "20", "5", "15", "0.25", "2",
             "yes", "1", "1", "0"]
        )
        if bad_row:
            writer.writerow(["vd-0002", "shifted"])
    summary = directory / "version-diff-summary.csv"
    with summary.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["metric", "value", "detail"])
        writer.writerow(["pairs_total", "1", "one pair"])
        writer.writerow(["pairs_evaluated", "1", "ok"])
        writer.writerow(["pairs_timeout", "0", "none"])
        writer.writerow(["pairs_error", "0", "none"])
        writer.writerow(["pairs_identical", "0", "none"])
        writer.writerow(["pairs_mesh_exported", "1", "one"])
        writer.writerow(["pairs_mesh_unavailable", "0", "none"])
        writer.writerow(["pairs_with_explained_diff", "1", "count"])
        writer.writerow(["pairs_with_explained_bytes", "1", "count"])
        writer.writerow(["pairs_with_parameter_change", "1", "count"])
        writer.writerow(["pairs_with_geometry_change", "0", "count"])
        writer.writerow(["changed_bytes_total", "20", "sum"])
        writer.writerow(["explained_bytes_total", "5", "sum"])
        writer.writerow(["unexplained_bytes_total", "15", "sum"])
        writer.writerow(["param_geom_checked", "1", "sum"])
        writer.writerow(["param_geom_agree", "1", "sum"])
        writer.writerow(["param_geom_disagree", "0", "sum"])


def test_checker_accepts_consistent_csvs(tmp_path):
    checker = _load_checker()
    _write_pair_csvs(tmp_path)
    assert checker.main(["--dir", str(tmp_path)]) == 0


def test_checker_rejects_short_row(tmp_path):
    checker = _load_checker()
    _write_pair_csvs(tmp_path, bad_row=True)
    assert checker.main(["--dir", str(tmp_path)]) == 1


def test_checker_rejects_summary_drift(tmp_path):
    checker = _load_checker()
    _write_pair_csvs(tmp_path)
    summary = tmp_path / "version-diff-summary.csv"
    rows = list(csv.reader(summary.open()))
    rows[1][1] = "2"  # pairs_total no longer matches the one pair row
    with summary.open("w", newline="") as fh:
        csv.writer(fh).writerows(rows)
    assert checker.main(["--dir", str(tmp_path)]) == 1


def typed_part(depth, count, active, body, extra=False) -> bytes:
    s = Stream()
    s.add("Part1", "MechanicalPart")
    s.add("Pad", "Pad", number=1, owner=1)
    s.literal("Depth", "LENGTH", MAGNITUDE, real(depth), owner=2)
    s.literal("Nb", "Integer", INT, integer(count), owner=2)
    s.add(
        "Formula",
        number=1,
        owner=1,
        attributes=s.attribute("body", TEXT, s.text(body))
        + s.attribute("param", TEXT, s.text("#1_ : Length"))
        + s.attribute("Active", TRUTH, integer(active)),
    )
    if extra:
        s.literal("Label", "String", TEXT, s.text("new"), owner=2)
    return s.build()


def test_typed_values_are_named_by_their_owner() -> None:
    old = typed_part(20.0, 3, 1, "#1_ * 2")
    new = typed_part(25.0, 4, 0, "#1_ * 3", extra=True)
    diff = diff_versions(old, new, mesh=False)
    typed = diff["typed_values"]
    assert typed["status"] == "ok"
    changed = {(e["path"], e["name"]): (e["old"], e["new"]) for e in typed["changed"]}
    assert changed == {
        ("Part1 > Pad.1", "Depth"): (20.0, 25.0),
        ("Part1 > Pad.1", "Nb"): (3, 4),
        ("Part1 > Formula.1", "body"): ("#1_ * 2", "#1_ * 3"),
        ("Part1 > Formula.1", "Active"): (True, False),
    }
    assert [(e["name"], e["value"]) for e in typed["added"]] == [("Label", "new")]
    assert typed["totals"] == {"added": 1, "removed": 0, "changed": 4}
    assert "Part1 > Pad.1 > Depth 20 -> 25" in summarize(diff)


def test_typed_values_need_framed_streams_on_both_sides() -> None:
    new = typed_part(20.0, 3, 1, "x")
    for old in (b"", b"OSMX" + bytes(40)):
        typed = diff_versions(old, new, mesh=False)["typed_values"]
        assert typed["status"] == "negative"
        assert typed["totals"] == {"added": 0, "removed": 0, "changed": 0}


def test_typed_values_equal_files_and_last_bits_are_not_changes() -> None:
    old = typed_part(20.0, 3, 1, "x")
    for new in (old, typed_part(20.0 + 1e-12, 3, 1, "x")):
        assert not any(diff_versions(old, new, mesh=False)["typed_values"]["totals"].values())


def test_typed_value_lists_are_capped_and_large_groups_stay_bounded(monkeypatch) -> None:
    from catpart.diff import version_diff

    monkeypatch.setattr(version_diff, "MAX_TYPED_ENTRIES", 5)
    monkeypatch.setattr(version_diff, "MAX_TYPED_CELLS", 100)

    def many(shift):
        s = Stream()
        s.add("Part1")
        for index in range(60):
            s.literal("Nb", "Integer", INT, integer(index + shift), owner=1)
        return s.build()

    typed = diff_versions(many(0), many(100), mesh=False)["typed_values"]
    assert typed["totals"]["changed"] == 60
    assert len(typed["changed"]) == 5
    assert typed["truncated"]


def _typed(value, kind="real"):
    return TypedValue("Mode", kind, None, value, True, "attribute", 0)


def test_float_noise_inside_a_list_value_is_not_a_change():
    old, new = _typed((0.1 + 0.2, 1.0)), _typed((0.3, 1.0))
    assert list(version_diff._align_typed([old], [new])) == []  # noqa: SLF001
    moved = _typed((0.4, 1.0))
    assert list(version_diff._align_typed([old], [moved])) == [(old, moved)]  # noqa: SLF001


def test_a_huge_typed_group_is_paired_in_order_not_matched(monkeypatch):
    calls = []
    real = difflib.SequenceMatcher
    monkeypatch.setattr(
        version_diff.difflib, "SequenceMatcher", lambda *a, **k: calls.append(1) or real(*a, **k)
    )
    size = 300  # 90,000 cells, past MAX_TYPED_CELLS
    olds = [_typed(float(i % 2)) for i in range(size)]
    news = [_typed(float((i + 1) % 2)) for i in range(size)]
    assert len(list(version_diff._align_typed(olds, news))) == size  # noqa: SLF001
    assert not calls


def test_face_group_with_non_finite_area_stays_valid_json(monkeypatch):
    # A damaged part can decode one vertex as NaN: no NaN may reach the JSON.
    def measure(area):
        group = version_diff._GroupMeasure(
            face_id=1,
            component_id=0,
            area=area,
            normal=(0.0, 0.0, 1.0),
            centroid=(area if area == area else 2.0, 0.0, 0.0),
        )
        return version_diff._MeshMeasure(3, 1, 1, None, None, None, (group,))

    monkeypatch.setattr(
        version_diff,
        "_mesh_measure",
        lambda data: measure(float("nan") if data.endswith(b"x") else 1.0),
    )
    blob = build_catpart()
    diff = diff_versions(blob, blob + b"x")
    _validate(diff)
    document = diff.to_dict()
    json.dumps(document, allow_nan=False)
    assert document["geometry"]["face_groups_changed"] == 1
    assert document["geometry"]["face_groups_changed_sample"] == []
