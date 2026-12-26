"""Tests for the unified ``cardis`` CLI, ``--version`` flags, compatibility
shims, and public ``catpart`` package exports.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import catpart
import catpart.fixtures_assembly as fa
from catpart.cli import main as cardis_main

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_VERSION = tomllib.loads(
    (ROOT / "pyproject.toml").read_text(encoding="utf-8")
)["project"]["version"]


def _synthetic_assembly(tmp_path: Path) -> Path:
    fixture = fa.fixture_assembly_canonical()
    fa.write_to_directory(fixture, tmp_path)
    return tmp_path / fixture.product_filename


# --- Unified cardis CLI: discovery & version --------------------------------


def test_cardis_version_in_process(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["--version"])
    assert excinfo.value.code == 0
    captured = capsys.readouterr()
    assert EXPECTED_VERSION in captured.out
    assert captured.err == ""


def test_cardis_help_lists_core_subcommands_and_dev(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    for cmd in ("inspect", "export", "describe", "diff", "assembly", "dev"):
        assert cmd in out


def test_cardis_dev_help_lists_internal_tools(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["dev", "--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "fitness" in out
    assert "rewrite" in out


def test_python_m_catpart_version_subprocess() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "catpart", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert EXPECTED_VERSION in proc.stdout


# --- Unified cardis CLI: text default and --json on all 5 user commands -----


def test_cardis_inspect_text_and_json(catpart_file: Path, capsys) -> None:
    code = cardis_main(["inspect", str(catpart_file)])
    assert code == 0
    out = capsys.readouterr().out
    assert "V5_CFV2" in out
    assert "part" in out
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)

    code = cardis_main(["inspect", str(catpart_file), "--json"])
    assert code == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 1
    assert report["magic"] == "V5_CFV2"


def test_cardis_export_text_and_json(
    tmp_path: Path, build_fixture, capsys
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=3, variant="geometry"))
    out_ply = tmp_path / "mesh.ply"

    code = cardis_main(["export", str(part), "-o", str(out_ply)])
    assert code == 0
    out = capsys.readouterr().out
    assert "exported:" in out
    assert "triangles: 12" in out
    assert out_ply.is_file()
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)

    out_ply2 = tmp_path / "mesh2.ply"
    code = cardis_main(["export", str(part), "-o", str(out_ply2), "--json"])
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["schema_version"] == 1
    assert summary["triangle_count"] == 12
    assert out_ply2.is_file()


def test_cardis_describe_text_and_json(catpart_file: Path, capsys) -> None:
    code = cardis_main(["describe", str(catpart_file), "--no-mesh"])
    assert code == 0
    out = capsys.readouterr().out
    assert out.strip()
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)

    code = cardis_main(["describe", str(catpart_file), "--no-mesh", "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["schema_version"] == 1


def test_cardis_diff_text_and_json(
    catpart_file: Path, tmp_path: Path, build_catpart, capsys
) -> None:
    other = tmp_path / "other.CATPart"
    other.write_bytes(build_catpart(with_marker=False))

    code = cardis_main(["diff", str(catpart_file), str(other)])
    assert code == 0
    out = capsys.readouterr().out
    assert out.strip()
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)

    code = cardis_main(["diff", str(catpart_file), str(other), "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["schema_version"] == 1


def test_cardis_assembly_text_and_json(tmp_path: Path, capsys) -> None:
    prod = _synthetic_assembly(tmp_path)

    code = cardis_main(["assembly", str(prod), "--no-parts"])
    assert code == 0
    out = capsys.readouterr().out
    assert "root" in out
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)

    code = cardis_main(["assembly", str(prod), "--no-parts", "--json"])
    assert code == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["schema_version"] == 1


def test_cardis_dev_fitness_missing_manifest_exits_1(
    tmp_path: Path, capsys
) -> None:
    code = cardis_main(
        ["dev", "fitness", "--manifest", str(tmp_path / "missing.csv")]
    )
    assert code == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "cardis dev fitness: error:" in captured.err


# --- Installed console scripts: --version, compatibility & deprecation ------


_CONSOLE_SCRIPTS_INSTALLED = shutil.which("cardis") is not None and (
    shutil.which("cardis-inspect") is not None
)


@pytest.mark.skipif(
    not _CONSOLE_SCRIPTS_INSTALLED,
    reason="console scripts not installed (pip install -e .)",
)
@pytest.mark.parametrize(
    "script",
    [
        "cardis",
        "cardis-inspect",
        "cardis-export",
        "cardis-describe",
        "cardis-diff",
        "cardis-fitness",
        "cardis-rewrite",
        "catpart-inspect",
        "catpart-export",
        "catpart-describe",
        "catpart-diff",
        "catpart-fitness",
        "catpart-rewrite",
    ],
)
def test_console_scripts_support_version_flag(script: str) -> None:
    proc = subprocess.run(
        [script, "--version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert EXPECTED_VERSION in proc.stdout


def test_assembly_module_supports_version_flag() -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "catpart.assembly", "--version"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    assert EXPECTED_VERSION in proc.stdout


@pytest.mark.skipif(
    not _CONSOLE_SCRIPTS_INSTALLED,
    reason="console scripts not installed (pip install -e .)",
)
def test_legacy_cardis_inspect_and_export_keep_default_json(
    tmp_path: Path, build_fixture
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=3, variant="geometry"))

    p_inspect = subprocess.run(
        ["cardis-inspect", str(part)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert p_inspect.returncode == 0, p_inspect.stderr
    assert p_inspect.stderr == ""
    assert json.loads(p_inspect.stdout)["schema_version"] == 1

    p_export = subprocess.run(
        ["cardis-export", str(part), "-o", str(tmp_path / "box.ply")],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert p_export.returncode == 0, p_export.stderr
    assert p_export.stderr == ""
    assert json.loads(p_export.stdout)["schema_version"] == 1


@pytest.mark.skipif(
    not _CONSOLE_SCRIPTS_INSTALLED,
    reason="console scripts not installed (pip install -e .)",
)
def test_catpart_alias_emits_deprecation_note_without_breaking_json(
    catpart_file: Path,
) -> None:
    proc = subprocess.run(
        ["catpart-inspect", str(catpart_file)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0
    assert json.loads(proc.stdout)["schema_version"] == 1
    assert "deprecated" in proc.stderr
    assert "cardis inspect" in proc.stderr


# --- Public catpart package API ---------------------------------------------


def test_public_catpart_exports_and_version() -> None:
    assert catpart.__version__ == EXPECTED_VERSION
    expected_all = {
        "__version__",
        "build_assembly_graph",
        "build_export",
        "build_inspect_report",
        "describe",
        "diff_versions",
    }
    assert expected_all.issubset(set(catpart.__all__))
    for name in expected_all - {"__version__"}:
        fn = getattr(catpart, name)
        assert callable(fn)


def test_public_catpart_imports_have_no_circular_dependencies() -> None:
    scripts = [
        "import catpart; from catpart import build_inspect_report, build_export, describe, diff_versions, build_assembly_graph, __version__; import catpart.cli, catpart.fitness.runner",
        "import catpart.fitness.runner; import catpart.cli; import catpart; assert callable(catpart.build_inspect_report)",
    ]
    for code in scripts:
        proc = subprocess.run(
            [sys.executable, "-c", code],
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode == 0, proc.stderr
