"""Unified CLI contract tests across all seven CARDIS CLIs.

Verifies:
- ``--version`` prints the active program name and package version and exits 0;
- 0-byte, truncated (<32 bytes), plain-text (>=32 bytes), and missing files
  never leak tracebacks and return exit code 1 across all CLIs (while
  ``cardis-inspect`` preserves ``kind: not-a-catpart`` for >=32-byte non-CATIA
  files);
- ``cardis-export`` blocks same-path overwrites (direct, relative, symlink)
  with ``output-is-input`` before opening the output file for writing;
- stderr formatting matches mode (JSON line in JSON-only / ``--json`` modes,
  ``{prog}: error: {detail}`` in plain-text modes) with dynamic ``cardis-*``
  and ``catpart-*`` command prefixes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from catpart._cli_contract import (
    ERROR_NOT_CATIA,
    ERROR_SAME_PATH,
    ERROR_TRUNCATED_HEADER,
    ERROR_UNREADABLE,
    package_version,
)
from catpart.assembly.cli import main as main_assembly
from catpart.cli import (
    main_export,
    main_fitness,
    main_inspect,
    main_properties,
    main_rewrite,
)
from catpart.describe.cli import main as main_describe
from catpart.diff.__main__ import main as main_diff

ALL_CLIS = (
    ("catpart-inspect", "cardis-inspect", main_inspect),
    ("catpart-fitness", "cardis-fitness", main_fitness),
    ("catpart-export", "cardis-export", main_export),
    ("catpart-rewrite", "cardis-rewrite", main_rewrite),
    ("catpart-describe", "cardis-describe", main_describe),
    ("catpart-diff", "cardis-diff", main_diff),
)


# ---------------------------------------------------------------------------
# --version across all seven CLIs


@pytest.mark.parametrize(("catpart_name", "cardis_name", "entry"), ALL_CLIS)
@pytest.mark.parametrize("use_cardis", [False, True])
def test_version_flag_uses_invoked_prog_name(
    monkeypatch, capsys, catpart_name: str, cardis_name: str, entry, use_cardis: bool
) -> None:
    expected_prog = cardis_name if use_cardis else catpart_name
    monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{expected_prog}"])
    with pytest.raises(SystemExit) as caught:
        entry(["--version"])
    assert caught.value.code == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out.strip() == f"{expected_prog} {package_version()}"


def test_assembly_version_flag(capsys) -> None:
    with pytest.raises(SystemExit) as caught:
        main_assembly(["--version"])
    assert caught.value.code == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out.strip() == f"python -m catpart.assembly {package_version()}"


# ---------------------------------------------------------------------------
# cardis-export: 0-byte / invalid inputs and same-path overwrite guard


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        ("empty.CATPart", b""),
        ("short.CATPart", b"V5_CFV2\x00short"),
        ("plain.txt", b"This is definitely not a CATIA V5 container file!\n"),
    ],
)
def test_export_rejects_invalid_inputs_without_traceback(
    tmp_path: Path, capsys, name: str, payload: bytes
) -> None:
    src = tmp_path / name
    src.write_bytes(payload)
    out = tmp_path / "out.ply"

    code = main_export([str(src), "-o", str(out)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert not out.exists()
    error = json.loads(captured.err)
    assert error["error_class"] == "missing-geometry-store"
    assert error["detail"]


def test_export_blocks_same_path_overwrite_direct_relative_and_symlink(
    tmp_path: Path, capsys, monkeypatch, build_fixture
) -> None:
    src = tmp_path / "box.CATPart"
    original = build_fixture("part", seed=3, variant="geometry")
    src.write_bytes(original)

    # Direct same path via CLI
    code = main_export([str(src), "-o", str(src)])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert json.loads(captured.err)["error_class"] == ERROR_SAME_PATH
    assert src.read_bytes() == original

    # Relative path pointing to the same file
    monkeypatch.chdir(tmp_path)
    code = main_export([str(src), "-o", "./box.CATPart"])
    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.err)["error_class"] == ERROR_SAME_PATH
    assert src.read_bytes() == original

    # Symlink pointing to the input file
    link = tmp_path / "alias.ply"
    link.symlink_to(src)
    code = main_export([str(src), "-o", str(link)])
    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.err)["error_class"] == ERROR_SAME_PATH
    assert src.read_bytes() == original


def test_export_rejects_missing_file_with_json_stderr(tmp_path: Path, capsys) -> None:
    missing = tmp_path / "missing.CATPart"
    code = main_export([str(missing), "-o", str(tmp_path / "out.ply")])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == ERROR_UNREADABLE
    assert err_json["detail"]


# ---------------------------------------------------------------------------
# assembly, describe --byte-map, and diff reject 0-byte and plain-text files


@pytest.mark.parametrize(
    ("name", "payload", "expected_class"),
    [
        ("empty.CATProduct", b"", ERROR_TRUNCATED_HEADER),
        ("plain.txt", b"plain text longer than thirty-two bytes for sure!\n", ERROR_NOT_CATIA),
    ],
)
def test_sibling_clis_exit_1_on_invalid_inputs_and_align_stderr_mode(
    tmp_path: Path, capsys, monkeypatch, name: str, payload: bytes, expected_class: str
) -> None:
    bad = tmp_path / name
    bad.write_bytes(payload)

    # python -m catpart.assembly: plain-text vs --json
    assert main_assembly([str(bad)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("python -m catpart.assembly: error:")

    assert main_assembly([str(bad), "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == expected_class
    assert err_json["detail"]

    # cardis-describe --byte-map: plain-text vs --json
    monkeypatch.setattr(sys, "argv", ["/usr/bin/cardis-describe"])
    assert main_describe([str(bad), "--byte-map"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("cardis-describe: error:")

    assert main_describe([str(bad), "--byte-map", "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == expected_class
    assert err_json["detail"]

    # cardis-diff: plain-text vs --json
    monkeypatch.setattr(sys, "argv", ["/usr/bin/cardis-diff"])
    assert main_diff([str(bad), str(bad)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("cardis-diff: error:")

    assert main_diff([str(bad), str(bad), "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == expected_class
    assert err_json["detail"]


# ---------------------------------------------------------------------------
# Dynamic cardis-* vs catpart-* prefixes on missing/invalid files


@pytest.mark.parametrize("prog", ["cardis-inspect", "catpart-inspect"])
def test_inspect_dynamic_error_prefix(tmp_path: Path, capsys, monkeypatch, prog: str) -> None:
    monkeypatch.setattr(sys, "argv", [f"/venv/bin/{prog}"])
    assert main_inspect([str(tmp_path / "missing.CATPart")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"{prog}: error:")


@pytest.mark.parametrize("prog", ["cardis-fitness", "catpart-fitness"])
def test_fitness_dynamic_error_prefix(tmp_path: Path, capsys, monkeypatch, prog: str) -> None:
    monkeypatch.setattr(sys, "argv", [f"/venv/bin/{prog}"])
    assert main_fitness(["--manifest", str(tmp_path / "missing.csv")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"{prog}: error:")


@pytest.mark.parametrize("prog", ["cardis-describe", "catpart-describe"])
def test_describe_dynamic_error_prefix_and_json_mode(
    tmp_path: Path, capsys, monkeypatch, prog: str
) -> None:
    monkeypatch.setattr(sys, "argv", [f"/venv/bin/{prog}"])
    missing = tmp_path / "missing.CATPart"
    assert main_describe([str(missing)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"{prog}: error:")

    assert main_describe([str(missing), "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == ERROR_UNREADABLE
    assert err_json["detail"]


@pytest.mark.parametrize("prog", ["cardis-diff", "catpart-diff"])
def test_diff_dynamic_error_prefix_and_json_mode(
    tmp_path: Path, capsys, monkeypatch, prog: str
) -> None:
    monkeypatch.setattr(sys, "argv", [f"/venv/bin/{prog}"])
    missing = tmp_path / "missing.CATPart"
    assert main_diff([str(missing), str(missing)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith(f"{prog}: error:")

    assert main_diff([str(missing), str(missing), "--json"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == ERROR_UNREADABLE
    assert err_json["detail"]


def test_rewrite_preserves_structure_key_in_json_stderr(tmp_path: Path, capsys) -> None:
    empty = tmp_path / "empty.CATPart"
    empty.write_bytes(b"")
    assert main_rewrite([str(empty), "-o", str(tmp_path / "out.CATPart")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert set(err_json) == {"error_class", "structure", "detail"}
    assert err_json["error_class"] == ERROR_NOT_CATIA


def test_properties_version_and_usage_error(monkeypatch, capsys) -> None:
    for expected_prog in ("cardis-properties", "catpart-properties"):
        monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{expected_prog}"])
        with pytest.raises(SystemExit) as caught:
            main_properties(["--version"])
        assert caught.value.code == 0
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out.strip() == f"{expected_prog} {package_version()}"

    with pytest.raises(SystemExit) as caught:
        main_properties([])
    assert caught.value.code == 2
    assert capsys.readouterr().err


@pytest.mark.parametrize(
    ("name", "payload", "expected_class"),
    [
        ("empty.CATPart", b"", ERROR_TRUNCATED_HEADER),
        ("short.CATPart", b"V5_CFV2\x00short", ERROR_TRUNCATED_HEADER),
        ("plain.txt", b"This is definitely not a CATIA V5 container file!\n", ERROR_NOT_CATIA),
    ],
)
def test_properties_rejects_invalid_inputs_with_json_stderr(
    tmp_path: Path, capsys, name: str, payload: bytes, expected_class: str
) -> None:
    bad = tmp_path / name
    bad.write_bytes(payload)
    assert main_properties([str(bad)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == expected_class
    assert err_json["detail"]


def test_properties_missing_and_no_geometry_store_json_stderr(
    tmp_path: Path, capsys, build_fixture
) -> None:
    missing = tmp_path / "missing.CATPart"
    assert main_properties([str(missing)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == ERROR_UNREADABLE
    assert err_json["detail"]

    no_geo = tmp_path / "no_geo.CATPart"
    no_geo.write_bytes(build_fixture("part", seed=1))
    assert main_properties([str(no_geo)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    err_json = json.loads(captured.err)
    assert err_json["error_class"] == "missing-geometry-store"
    assert err_json["detail"]


def test_properties_emits_parity_json_for_closed_and_open_shells(
    tmp_path: Path, capsys, build_fixture
) -> None:
    closed = tmp_path / "closed.CATPart"
    closed.write_bytes(build_fixture("part", seed=3, variant="geometry"))
    assert main_properties([str(closed)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    doc = json.loads(captured.out)
    assert set(doc) == {
        "surface_area",
        "volume",
        "centroid",
        "volume_valid",
        "volume_invalid_reason",
    }
    assert doc["volume_valid"] is True
    assert doc["volume_invalid_reason"] is None
    assert doc["volume"] > 0
    assert doc["surface_area"] > 0
    assert len(doc["centroid"]) == 3

    open_shell = tmp_path / "open.CATPart"
    open_shell.write_bytes(build_fixture("part", seed=3, variant="geometry-open-shell"))
    assert main_properties([str(open_shell)]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    open_doc = json.loads(captured.out)
    assert open_doc["volume_valid"] is False
    assert open_doc["volume_invalid_reason"] == "open-shell"
    assert open_doc["volume"] is None
    assert open_doc["centroid"] is None
    assert open_doc["surface_area"] == pytest.approx(12400.0)



def test_inspect_describes_non_catia_bytes_and_exits_zero(tmp_path: Path, capsys) -> None:
    """``inspect`` classifies instead of refusing (#60): scripts read ``kind``."""
    path = tmp_path / "plain.CATPart"
    path.write_bytes(b"not a CATIA container, just forty-odd bytes of text\n")

    assert main_inspect([str(path)]) == 0

    captured = capsys.readouterr()
    assert json.loads(captured.out)["kind"] == "not-a-catpart"
    assert captured.err == ""
