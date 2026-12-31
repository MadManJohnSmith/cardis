"""Unit and CLI tests for exact STEP export (``cardis export --format step`` and ``export_step``).

Covers:
- Python API ``catpart.export.export_step`` atomic output, deterministic
  summary dict, and fail-closed ``ExportError`` mapping.
- Fail-closed ``length_unit`` validation in ``export_step``,
  ``emit_exact_step``, ``stored_solid_step``, and ``framed_solid_step``.
- ``resolve_export_format`` with ``allow_step=True`` vs default mesh-only
  behavior.
- Single-file CLI ``cardis export --format step --unit mm`` and ``.step`` /
  ``.stp`` suffix inference.
- CLI refusals for missing/unsupported ``--unit``, ``no-closed-shell``, and
  ``unfitted-faces`` (exit code 1, structured JSON on stderr, zero partial
  files).
- Batch directory CLI export with ``--output-dir``, ``--recursive``, and
  ``--jobs 2`` (partial failure continuation, per-file stderr JSON with
  ``path``, JSON array on stdout, exit code 1 when any part fails).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from catpart.brep.exact_types import ExactStepExport
from catpart.brep.framed_solid import framed_solid_step
from catpart.brep.stored_solid import stored_solid_step
from catpart.cli import main as cardis_main
from catpart.cli import main_export
from catpart.export import (
    ALL_EXPORT_FORMATS,
    SUPPORTED_FORMATS,
    export_step,
    resolve_export_format,
)
from catpart.export import step as step_mod
from catpart.geometry.errors import ExportError
from fixtures_gen import build_fixture


# --- format resolution -----------------------------------------------------


def test_resolve_export_format_step_and_mesh_separation() -> None:
    assert SUPPORTED_FORMATS == ("ply", "stl", "obj", "glb")
    assert ALL_EXPORT_FORMATS == ("ply", "stl", "obj", "glb", "step")

    # Default (mesh-only) keeps STEP rejected so export_mesh stays unchanged.
    with pytest.raises(ValueError, match="unsupported export format"):
        resolve_export_format("step", Path("part.step"))
    with pytest.raises(ValueError, match="unsupported export suffix"):
        resolve_export_format(None, Path("part.step"))

    # CLI mode (allow_step=True) accepts --format step and .step/.stp suffixes.
    assert resolve_export_format("step", None, allow_step=True) == "step"
    assert resolve_export_format("STEP", None, allow_step=True) == "step"
    assert resolve_export_format(None, Path("out.step"), allow_step=True) == "step"
    assert resolve_export_format(None, Path("out.STP"), allow_step=True) == "step"
    assert resolve_export_format(None, Path("out.stl"), allow_step=True) == "stl"
    assert resolve_export_format(None, Path("out_no_ext"), allow_step=True) == "ply"
    with pytest.raises(ValueError, match="unsupported export suffix"):
        resolve_export_format(None, Path("out.unknown"), allow_step=True)


# --- Python API: export_step & unit fail-closed guards ---------------------


def test_export_step_supported_fixture_writes_ap214_atomically(
    tmp_path: Path,
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "box.step"

    summary = export_step(part, out, length_unit="mm")

    assert out.is_file()
    # Atomic write must not leave temporary files behind.
    assert list(tmp_path.glob("*.tmp")) == []

    text = out.read_text(encoding="utf-8")
    assert text.startswith("ISO-10303-21;")
    assert "END-ISO-10303-21;" in text
    assert "length_unit=MM is caller-supplied" in text
    assert "ADVANCED_BREP_SHAPE_REPRESENTATION" in text

    assert summary == {
        "schema_version": 1,
        "format": "step",
        "length_unit": "mm",
        "length_unit_source": "caller-supplied",
        "shell_count": 1,
        "face_count": 6,
        "surface_counts": {"PLANE": 6},
    }


@pytest.mark.parametrize("bad_unit", [None, "", "in", "inch", "m", "cm"])
def test_export_step_refuses_missing_or_unsupported_unit(
    tmp_path: Path, bad_unit: str | None
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "box.step"

    with pytest.raises(ExportError) as excinfo:
        export_step(part, out, length_unit=bad_unit)

    assert excinfo.value.error_class == "unit-undetermined"
    assert excinfo.value.detail
    assert not out.exists()


@pytest.mark.parametrize("bad_unit", [None, "in", "m"])
def test_stored_and_framed_solid_step_refuse_invalid_length_unit(
    bad_unit: str | None,
) -> None:
    stored = stored_solid_step(b"", [], [], length_unit=bad_unit)
    assert stored.refusal == "unit-undetermined"
    assert stored.step_text == ""
    assert stored.faces == ()

    framed = framed_solid_step(b"", [], [], length_unit=bad_unit)
    assert framed.refusal == "unit-undetermined"
    assert framed.step_text == ""
    assert framed.faces == ()

    emitted, verts, tris = step_mod.emit_exact_step(
        Path("nonexistent.CATPart"), length_unit=bad_unit
    )
    assert emitted.refusal == "unit-undetermined"
    assert emitted.step_text == ""
    assert verts == [] and tris == []

    fallback, fb_verts, fb_tris = step_mod.emit_stored_solid_fallback(
        Path("nonexistent.CATPart"), length_unit=bad_unit
    )
    assert fallback.refusal == "unit-undetermined"
    assert fallback.step_text == ""
    assert fallback.faces == ()
    assert fb_verts == [] and fb_tris == []


@pytest.mark.parametrize(
    ("refusal", "metadata"),
    [
        ("no-closed-shell", {"detail": "no closed manifold component"}),
        ("unfitted-faces", {"face_id": 3}),
        ("unsupported-surface:OFFSET_SURFACE", {"face_id": 5}),
    ],
)
def test_export_step_maps_refusals_to_export_error_and_writes_no_file(
    tmp_path: Path, monkeypatch, refusal: str, metadata: dict
) -> None:
    part = tmp_path / "part.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "out.step"

    monkeypatch.setattr(
        step_mod,
        "emit_exact_step",
        lambda *_a, **_k: (
            ExactStepExport(step_text="", refusal=refusal, metadata=metadata),
            [],
            [],
        ),
    )

    with pytest.raises(ExportError) as excinfo:
        export_step(part, out, length_unit="mm")

    assert excinfo.value.error_class == refusal
    assert excinfo.value.detail
    assert not out.exists()


# --- CLI single-file STEP export -------------------------------------------


def test_cli_single_file_step_explicit_format_and_suffix_inference(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    # 1. Explicit --format step --unit mm -o out.step via unified cardis CLI
    out_step = tmp_path / "explicit.step"
    code = cardis_main(
        ["export", str(part), "--format", "step", "--unit", "mm", "-o", str(out_step)]
    )
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert captured.err == ""
    assert out_step.is_file()
    summary = json.loads(captured.out)
    assert summary["schema_version"] == 1
    assert summary["format"] == "step"
    assert summary["output_path"] == str(out_step)
    assert summary["length_unit"] == "mm"
    assert summary["length_unit_source"] == "caller-supplied"
    assert summary["shell_count"] == 1
    assert summary["face_count"] == 6
    assert summary["surface_counts"] == {"PLANE": 6}
    assert "ISO-10303-21;" in out_step.read_text(encoding="utf-8")

    # 2. Inferred from -o out.step (no --format)
    inferred_step = tmp_path / "inferred.step"
    code = main_export([str(part), "-o", str(inferred_step), "--unit", "mm"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert inferred_step.is_file()
    assert json.loads(captured.out) == {**summary, "output_path": str(inferred_step)}
    assert "ISO-10303-21;" in inferred_step.read_text(encoding="utf-8")

    # 3. Inferred from -o out.stp with case-insensitive --unit MM
    inferred_stp = tmp_path / "inferred.stp"
    code = main_export([str(part), "-o", str(inferred_stp), "--unit", "MM"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    assert inferred_stp.is_file()
    assert json.loads(captured.out) == {**summary, "output_path": str(inferred_stp)}
    assert "ISO-10303-21;" in inferred_stp.read_text(encoding="utf-8")

    # 4. Explicit --format step with default output path (<stem>.step)
    code = main_export([str(part), "--format", "step", "--unit", "mm"])
    captured = capsys.readouterr()
    assert code == 0, captured.err
    default_out = part.with_suffix(".step")
    assert default_out.is_file()
    assert "ISO-10303-21;" in default_out.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "extra_args",
    [
        ["--format", "step"],
        ["--format", "step", "--unit", "inch"],
        ["-o", "out.step"],
        ["-o", "out.stp", "--unit", "m"],
    ],
)
def test_cli_step_missing_or_unsupported_unit_fails_closed(
    tmp_path: Path, capsys, extra_args: list[str]
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    argv = [str(part)]
    for arg in extra_args:
        argv.append(str(tmp_path / arg) if arg.startswith("out.") else arg)

    code = main_export(argv)
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    err = json.loads(captured.err)
    assert err["error_class"] == "unit-undetermined"
    assert err["detail"]
    assert not (tmp_path / "out.step").exists()
    assert not (tmp_path / "out.stp").exists()
    assert not part.with_suffix(".step").exists()


@pytest.mark.parametrize("refusal", ["no-closed-shell", "unfitted-faces"])
def test_cli_step_refusal_emits_structured_stderr_json_and_no_file(
    tmp_path: Path, capsys, monkeypatch, refusal: str
) -> None:
    part = tmp_path / "part.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "out.step"

    monkeypatch.setattr(
        step_mod,
        "emit_exact_step",
        lambda *_a, **_k: (
            ExactStepExport(
                step_text="", refusal=refusal, metadata={"detail": f"mock {refusal}"}
            ),
            [],
            [],
        ),
    )

    code = main_export(
        [str(part), "--format", "step", "--unit", "mm", "-o", str(out)]
    )
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert not out.exists()
    err = json.loads(captured.err)
    assert err["error_class"] == refusal
    assert err["detail"] == f"mock {refusal}"


# --- CLI batch STEP export -------------------------------------------------


@pytest.mark.parametrize("jobs", [1, 2])
def test_cli_batch_step_export_recursive_and_partial_failure(
    tmp_path: Path, capsys, jobs: int
) -> None:
    in_dir = tmp_path / "parts"
    sub_dir = in_dir / "nested"
    sub_dir.mkdir(parents=True)

    good_a = in_dir / "a.CATPart"
    good_b = sub_dir / "b.CATPart"
    bad_c = sub_dir / "c_bad.CATPart"

    good_a.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    good_b.write_bytes(build_fixture("part", seed=8, variant="geometry"))
    bad_c.write_bytes(build_fixture("part", seed=1))  # missing geometry store

    out_dir = tmp_path / f"out_j{jobs}"
    code = main_export(
        [
            str(in_dir),
            "--format",
            "step",
            "--unit",
            "mm",
            "--output-dir",
            str(out_dir),
            "--recursive",
            "--jobs",
            str(jobs),
        ]
    )
    captured = capsys.readouterr()
    assert code == 1

    out_a = out_dir / "a.step"
    out_b = out_dir / "nested" / "b.step"
    out_c = out_dir / "nested" / "c_bad.step"
    assert out_a.is_file()
    assert out_b.is_file()
    assert not out_c.exists()
    assert "ISO-10303-21;" in out_a.read_text(encoding="utf-8")
    assert "ISO-10303-21;" in out_b.read_text(encoding="utf-8")

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 2
    assert [rec["path"] for rec in records] == [str(good_a), str(good_b)]
    for rec in records:
        assert rec["schema_version"] == 1
        assert rec["format"] == "step"
        assert rec["length_unit"] == "mm"
        assert rec["length_unit_source"] == "caller-supplied"
        assert rec["shell_count"] == 1
        assert rec["face_count"] == 6
        assert rec["surface_counts"] == {"PLANE": 6}

    err_lines = [json.loads(line) for line in captured.err.splitlines() if line.strip()]
    assert len(err_lines) == 1
    assert err_lines[0]["path"] == str(bad_c)
    assert err_lines[0]["error_class"]
    assert err_lines[0]["detail"]


def test_cli_batch_step_missing_unit_creates_no_output_dir(
    tmp_path: Path, capsys
) -> None:
    in_dir = tmp_path / "parts"
    in_dir.mkdir()
    (in_dir / "a.CATPart").write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out_dir = tmp_path / "should_not_exist"

    code = main_export([str(in_dir), "--format", "step", "--output-dir", str(out_dir)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert not out_dir.exists()
    err = json.loads(captured.err)
    assert err["error_class"] == "unit-undetermined"


def test_cli_step_summary_single_and_batch(tmp_path: Path, capsys) -> None:
    part_a = tmp_path / "a.CATPart"
    part_b = tmp_path / "b.CATPart"
    part_a.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    part_b.write_bytes(build_fixture("part", seed=8, variant="geometry"))

    out_single = tmp_path / "single.step"
    code_single = main_export(
        [str(part_a), "-o", str(out_single), "--unit", "mm", "--summary"]
    )
    cap_single = capsys.readouterr()
    assert code_single == 0, cap_single.err
    assert "1/1 file" in cap_single.out
    assert "0 failed" in cap_single.out
    assert "6 faces" in cap_single.out

    out_dir = tmp_path / "batch_out"
    code_batch = main_export(
        [
            str(part_a),
            str(part_b),
            "--format",
            "step",
            "--unit",
            "mm",
            "--output-dir",
            str(out_dir),
            "--summary",
        ]
    )
    cap_batch = capsys.readouterr()
    assert code_batch == 0, cap_batch.err
    assert "2/2 files" in cap_batch.out
    assert "0 failed" in cap_batch.out
    assert "12 faces" in cap_batch.out

