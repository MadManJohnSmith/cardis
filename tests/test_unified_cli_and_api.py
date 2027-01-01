"""Tests for the unified ``cardis`` CLI, ``python -m catpart``, wheel-safe
``describe --exact``, maintainer ``python -m`` entrypoints, and curated
top-level ``catpart`` Python API exports.
"""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import catpart
import catpart.fixtures_assembly as fa
from catpart.cli import main as cardis_main
from catpart.describe import describe, to_prompt
from catpart.describe.cli import main as describe_cli_main

describe_mod = importlib.import_module("catpart.describe.describe")

ROOT = Path(__file__).resolve().parents[1]
PUBLIC_COMMANDS = ("inspect", "export", "describe", "diff", "assembly", "properties")


def test_pyproject_scripts_expose_unified_cardis_and_omit_maintainer_scripts() -> None:
    scripts = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["scripts"]
    assert scripts["cardis"] == "catpart.cli:main"
    for removed in (
        "cardis-fitness",
        "catpart-fitness",
        "cardis-rewrite",
        "catpart-rewrite",
    ):
        assert removed not in scripts
    for tool in ("inspect", "export", "describe", "diff"):
        assert f"cardis-{tool}" in scripts
        assert f"catpart-{tool}" in scripts
    assert scripts["cardis-properties"] == "catpart.cli:main_properties"


def test_cardis_help_lists_all_five_subcommands(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "usage: cardis" in out
    for cmd in PUBLIC_COMMANDS:
        assert cmd in out


def test_python_m_catpart_help_lists_all_five_subcommands() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "catpart", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert "usage: python -m catpart" in proc.stdout
    for cmd in PUBLIC_COMMANDS:
        assert cmd in proc.stdout


def test_cardis_no_args_and_unknown_subcommand_exit_2(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main([])
    assert excinfo.value.code == 2
    assert capsys.readouterr().err

    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["not-a-command"])
    assert excinfo.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_cardis_dispatches_inspect_export_describe_diff_assembly(
    tmp_path: Path, build_fixture, capsys
) -> None:
    part_a = tmp_path / "a.CATPart"
    part_b = tmp_path / "b.CATPart"
    part_a.write_bytes(build_fixture("part", seed=1, variant="geometry"))
    part_b.write_bytes(build_fixture("part", seed=2, variant="geometry"))

    # inspect
    assert cardis_main(["inspect", str(part_a)]) == 0
    inspect_doc = json.loads(capsys.readouterr().out)
    assert inspect_doc["schema_version"] == 1
    assert inspect_doc["magic"] == "V5_CFV2"

    # export
    ply_out = tmp_path / "out.ply"
    assert cardis_main(["export", str(part_a), "-o", str(ply_out)]) == 0
    export_doc = json.loads(capsys.readouterr().out)
    assert export_doc["schema_version"] == 1
    assert ply_out.is_file()

    # describe
    assert cardis_main(["describe", str(part_a), "--no-mesh", "--json"]) == 0
    describe_doc = json.loads(capsys.readouterr().out)
    assert describe_doc["schema_version"] == 1
    assert describe_doc["file"]["kind"] == "part"

    # diff
    assert cardis_main(["diff", str(part_a), str(part_b), "--json"]) == 0
    diff_doc = json.loads(capsys.readouterr().out)
    assert diff_doc["schema_version"] == 1

    # assembly
    fixture = fa.fixture_assembly_canonical()
    asm_dir = tmp_path / "asm"
    asm_dir.mkdir()
    fa.write_to_directory(fixture, asm_dir)
    product_path = asm_dir / fixture.product_filename
    assert cardis_main(["assembly", str(product_path), "--json"]) == 0
    asm_doc = json.loads(capsys.readouterr().out)
    assert asm_doc["schema_version"] == 1
    assert asm_doc["stats"]["parts"] == 3

    # properties (closed solid and open shell)
    assert cardis_main(["properties", str(part_a)]) == 0
    props_closed = json.loads(capsys.readouterr().out)
    assert props_closed["volume_valid"] is True
    assert props_closed["volume_invalid_reason"] is None
    assert props_closed["volume"] > 0
    assert props_closed["surface_area"] > 0
    assert len(props_closed["centroid"]) == 3

    part_open = tmp_path / "open.CATPart"
    part_open.write_bytes(build_fixture("part", seed=3, variant="geometry-open-shell"))
    assert cardis_main(["properties", str(part_open)]) == 0
    props_open = json.loads(capsys.readouterr().out)
    assert props_open["volume_valid"] is False
    assert props_open["volume_invalid_reason"] == "open-shell"
    assert props_open["volume"] is None
    assert props_open["centroid"] is None
    assert props_open["surface_area"] == pytest.approx(12400.0)


def test_cardis_assembly_prog_and_error_prefix(tmp_path: Path, capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["assembly", "--help"])
    assert excinfo.value.code == 0
    assert "usage: cardis assembly" in capsys.readouterr().out

    code = cardis_main(["assembly", str(tmp_path / "missing.CATProduct")])
    assert code == 1
    err = capsys.readouterr().err
    assert err.startswith("cardis assembly: error:")


def test_maintainer_python_m_fitness_and_rewrite_help() -> None:
    for mod in ("catpart.fitness", "catpart.rewrite"):
        proc = subprocess.run(
            [sys.executable, "-m", mod, "--help"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.strip().startswith("usage:")


def test_describe_exact_unavailable_in_wheel_reports_actionable_error(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    part = tmp_path / "part.CATPart"
    part.write_bytes(fa.generate_synthetic_part("WheelPart", seed=1))
    monkeypatch.setattr(describe_mod, "_exact_step_emitter", lambda: None)

    code = describe_cli_main([str(part), "--exact"])
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err = json.loads(captured.err)
    assert err["error_class"] == "exact-step-unavailable"
    assert "source checkout" in err["detail"]

    # Direct Python API still returns a valid describe-v1 dict and clear prompt line.
    doc = describe(part, mesh=False, exact=True)
    assert doc.to_dict()["exact_step"]["status"] is None
    assert "source checkout" in doc.to_dict()["exact_step"]["reason"]
    prompt = to_prompt(doc)
    assert "exact step: unavailable" in prompt
    assert "refusal" not in prompt


def test_top_level_catpart_public_api_exports() -> None:
    expected_callables = {
        "build_inspect_report",
        "build_export",
        "compute_mass_properties_from_flags",
        "describe_file",
        "to_prompt",
        "diff_versions",
        "build_assembly_graph",
        "export_mesh",
    }
    expected_constants = {"SUPPORTED_FORMATS"}
    assert set(catpart.__all__) == expected_callables | expected_constants
    for name in expected_callables:
        assert callable(getattr(catpart, name))
    for name in expected_constants:
        val = getattr(catpart, name)
        assert not callable(val)
        assert isinstance(val, tuple) and val
    assert catpart.describe.to_prompt is to_prompt
    open_props = catpart.compute_mass_properties_from_flags(
        [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
        [(0, 1, 2)],
        manifold=True,
        closed=False,
        oriented=True,
    )
    assert open_props["volume_valid"] is False
    assert open_props["volume"] is None
    assert open_props["volume_invalid_reason"] == "open-shell"
    assert open_props["surface_area"] == pytest.approx(0.5)


def test_top_level_export_mesh_multi_format_and_strict_suffix(
    tmp_path: Path, build_fixture
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    for ext, magic in (
        (".ply", b"ply\n"),
        (".stl", b"CARDIS binary STL"),
        (".obj", b"# catpart-export:"),
        (".glb", b"glTF"),
    ):
        dst = tmp_path / f"mesh{ext}"
        summary = catpart.export_mesh(part, dst)
        assert summary["schema_version"] == 1
        assert summary["triangle_count"] == 12
        assert dst.is_file()
        assert dst.read_bytes().startswith(magic)

    bad_dst = tmp_path / "mesh.gltf"
    with pytest.raises(ValueError, match=r"\.gltf"):
        catpart.export_mesh(part, bad_dst)
    assert not bad_dst.exists()


def test_readme_documents_five_cardis_subcommands_and_omits_maintainer_scripts() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for cmd in PUBLIC_COMMANDS:
        assert f"`cardis {cmd}`" in readme
    for removed in ("cardis-fitness", "catpart-fitness", "cardis-rewrite", "catpart-rewrite"):
        assert removed not in readme


def test_cardis_help_describes_multiformat_and_batch_export(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for token in ("PLY", "STL", "OBJ", "GLB", "batch"):
        assert token in out


def test_cli_and_python_reference_doc_and_site_wiring() -> None:
    ref_doc = (ROOT / "docs" / "cli-and-python.md").read_text(encoding="utf-8")
    for cmd in PUBLIC_COMMANDS:
        assert f"cardis {cmd}" in ref_doc
    assert "python -m catpart" in ref_doc
    for flag in ("-o", "--format", "--output-dir", "--recursive", "--jobs"):
        assert flag in ref_doc
    for fn_name in catpart.__all__:
        assert fn_name in ref_doc

    docs_html = (ROOT / "site" / "docs.html").read_text(encoding="utf-8")
    assert '["cli-and-python", "CLI and Python API", "docs/cli-and-python.md"]' in docs_html

    publish_script = (ROOT / "scripts" / "publish_fitness.py").read_text(encoding="utf-8")
    assert '"docs/cli-and-python.md"' in publish_script

    en_home = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
    es_home = (ROOT / "site" / "es" / "index.html").read_text(encoding="utf-8")
    assert 'href="docs.html#cli-and-python"' in en_home
    assert 'href="../docs.html#cli-and-python"' in es_home
    for page in (en_home, es_home):
        for cmd in PUBLIC_COMMANDS:
            assert f"cardis {cmd}" in page
        for fmt in ("PLY", "STL", "OBJ", "GLB"):
            assert fmt in page
        for legacy in ("cardis-inspect", "cardis-export", "cardis-describe", "cardis-diff"):
            assert legacy not in page

    for readme_name in ("README.md", "README.es.md"):
        text = (ROOT / readme_name).read_text(encoding="utf-8")
        for cmd in PUBLIC_COMMANDS:
            assert f"`cardis {cmd}`" in text
        for fmt in ("PLY", "STL", "OBJ", "GLB"):
            assert fmt in text
        assert "docs/cli-and-python.md" in text

    arch = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert "catpart-*" not in arch
    assert "unified `cardis` CLI" in arch

