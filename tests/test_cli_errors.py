"""Uniform CLI error formats, exit codes, prog prefixes, and --debug output.

Covers:
- ``cardis-*`` and ``catpart-*`` invocations never leak a hardcoded ``catpart-*``
  prefix when invoked as ``cardis-*``.
- Missing files return exit code 1 across all commands, with normalized JSON
  (``error_class == "unreadable-file"``, ``detail``, ``prog``) on JSON-error
  commands and ``<invoked-prog>: error:`` on plain-text commands.
- Non-CATIA files return exit code 1 and report ``not-a-catia-container``
  across ``cardis-inspect``, ``cardis-export``, ``cardis-describe``,
  ``cardis-rewrite``, ``cardis-diff``, and ``python -m catpart.assembly``.
- ``cardis-inspect --allow-non-catia`` emits the JSON classification report
  with exit code 0, while ``build_inspect_report`` remains compatible with
  ``cardis-fitness`` when called as a Python library.
- ``cardis-export`` emits plain-language detail on ``missing-geometry-store``
  by default and includes internal probe details only when ``--debug`` is set.
- ``--help`` on every CLI command contains no internal reverse-engineering
  jargon, ADR IDs, or local repository paths.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from catpart._errors import (
    ERROR_NOT_CATIA,
    ERROR_UNREADABLE_FILE,
    EXIT_FAILURE,
    EXIT_OK,
    EXIT_USAGE,
)
from catpart.assembly.cli import main as main_assembly
from catpart.cli import (
    build_inspect_report,
    main_export,
    main_fitness,
    main_inspect,
    main_rewrite,
)
from catpart.describe.cli import main as main_describe
from catpart.diff.__main__ import main as main_diff

FORBIDDEN_HELP_STRINGS = (
    "ADR-0001",
    "docs/format/",
    "CATStdCont",
    "G1/G2/G3",
    "G1 N1",
    "stage-3a",
)


def _non_catia_file(tmp_path: Path, name: str = "not_catia.CATPart") -> Path:
    path = tmp_path / name
    path.write_bytes(b"<html><body>Not a CATIA file</body></html>\n" * 8)
    return path


# ---------------------------------------------------------------------------
# Invoked program name (cardis-* vs catpart-*) on plain-text errors


@pytest.mark.parametrize("prefix", ["cardis", "catpart"])
def test_inspect_missing_file_uses_invoked_prog(
    prefix: str, tmp_path: Path, capsys, monkeypatch
) -> None:
    prog = f"{prefix}-inspect"
    monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{prog}"])
    code = main_inspect([str(tmp_path / "missing.CATPart")])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    assert captured.err.startswith(f"{prog}: error: ")
    if prefix == "cardis":
        assert "catpart-inspect" not in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("prefix", ["cardis", "catpart"])
def test_fitness_missing_manifest_uses_invoked_prog(
    prefix: str, tmp_path: Path, capsys, monkeypatch
) -> None:
    prog = f"{prefix}-fitness"
    monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{prog}"])
    code = main_fitness(["--manifest", str(tmp_path / "missing.csv")])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    assert captured.err.startswith(f"{prog}: error: ")
    if prefix == "cardis":
        assert "catpart-fitness" not in captured.err
    assert "Traceback" not in captured.err


@pytest.mark.parametrize("prefix", ["cardis", "catpart"])
def test_diff_missing_file_uses_invoked_prog(
    prefix: str, tmp_path: Path, capsys, monkeypatch
) -> None:
    prog = f"{prefix}-diff"
    monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{prog}"])
    missing = tmp_path / "missing.CATPart"
    code = main_diff([str(missing), str(missing)])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    assert captured.err.startswith(f"{prog}: error: ")
    if prefix == "cardis":
        assert "catpart-diff" not in captured.err
    assert "Traceback" not in captured.err


# ---------------------------------------------------------------------------
# Normalized JSON errors on missing files (export, describe, rewrite)


@pytest.mark.parametrize("prefix", ["cardis", "catpart"])
def test_json_commands_missing_file_emit_normalized_unreadable_file(
    prefix: str, tmp_path: Path, capsys, monkeypatch
) -> None:
    missing = tmp_path / "missing.CATPart"

    cases = [
        (f"{prefix}-export", main_export, [str(missing)]),
        (f"{prefix}-describe", main_describe, [str(missing)]),
        (
            f"{prefix}-rewrite",
            main_rewrite,
            [str(missing), "-o", str(tmp_path / "out.CATPart")],
        ),
    ]
    for prog, fn, argv in cases:
        monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{prog}"])
        code = fn(argv)
        captured = capsys.readouterr()
        assert code == EXIT_FAILURE, prog
        assert captured.out == "", prog
        payload = json.loads(captured.err)
        assert payload["error_class"] == ERROR_UNREADABLE_FILE
        assert payload["prog"] == prog
        assert payload["detail"]
        if prefix == "cardis":
            assert "catpart-" not in payload["prog"]


# ---------------------------------------------------------------------------
# Shared V5_CFV2 validation: non-CATIA files fail with exit 1 + not-a-catia-container


@pytest.mark.parametrize("prefix", ["cardis", "catpart"])
def test_json_commands_reject_non_catia_file(
    prefix: str, tmp_path: Path, capsys, monkeypatch
) -> None:
    bad = _non_catia_file(tmp_path)
    cases = [
        (f"{prefix}-export", main_export, [str(bad)]),
        (f"{prefix}-describe", main_describe, [str(bad)]),
        (
            f"{prefix}-rewrite",
            main_rewrite,
            [str(bad), "-o", str(tmp_path / "out.CATPart")],
        ),
    ]
    for prog, fn, argv in cases:
        monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{prog}"])
        code = fn(argv)
        captured = capsys.readouterr()
        assert code == EXIT_FAILURE, prog
        assert captured.out == "", prog
        payload = json.loads(captured.err)
        assert payload["error_class"] == ERROR_NOT_CATIA
        assert payload["prog"] == prog
        assert payload["detail"]


def test_diff_rejects_non_catia_file(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    bad = _non_catia_file(tmp_path)
    monkeypatch.setattr(sys, "argv", ["/usr/local/bin/cardis-diff"])
    code = main_diff([str(bad), str(bad)])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    assert captured.err.startswith("cardis-diff: error: ")
    assert ERROR_NOT_CATIA in captured.err
    assert "catpart-diff" not in captured.err


def test_assembly_cli_rejects_non_catia_file(tmp_path: Path, capsys) -> None:
    bad = _non_catia_file(tmp_path, "not_catia.CATProduct")
    code = main_assembly([str(bad)])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    assert captured.err.startswith("python -m catpart.assembly: error: ")
    assert ERROR_NOT_CATIA in captured.err


def test_inspect_rejects_non_catia_by_default_and_allows_with_flag(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    bad = _non_catia_file(tmp_path)
    monkeypatch.setattr(sys, "argv", ["/usr/local/bin/cardis-inspect"])

    # Default: exit 1 with not-a-catia-container
    code = main_inspect([str(bad)])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    assert captured.err.startswith("cardis-inspect: error: ")
    assert ERROR_NOT_CATIA in captured.err
    assert "--allow-non-catia" in captured.err

    # With --allow-non-catia: exit 0 with JSON classification report
    code = main_inspect([str(bad), "--allow-non-catia"])
    captured = capsys.readouterr()
    assert code == EXIT_OK
    assert captured.err == ""
    report = json.loads(captured.out)
    assert report["kind"] == "not-a-catpart"

    # Library call stays compatible with cardis-fitness
    lib_report = build_inspect_report(bad)
    assert lib_report["kind"] == "not-a-catpart"


# ---------------------------------------------------------------------------
# Plain-language default errors vs --debug diagnostics


def test_export_missing_geometry_store_plain_vs_debug(
    catpart_file: Path, tmp_path: Path, capsys, monkeypatch
) -> None:
    monkeypatch.setattr(sys, "argv", ["/usr/local/bin/cardis-export"])
    out_ply = tmp_path / "out.ply"

    # Default: plain language with recovery hint, no internal jargon
    code = main_export([str(catpart_file), "-o", str(out_ply)])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    payload = json.loads(captured.err)
    assert payload["error_class"] == "missing-geometry-store"
    assert payload["prog"] == "cardis-export"
    assert "debug" not in payload
    assert "cardis-inspect" in payload["detail"] or "cardis-describe" in payload["detail"]
    for jargon in ("CATStdCont", "G1 N1", "stage-3a", "204/1,377"):
        assert jargon not in payload["detail"]

    # With --debug: internal probe details included
    code = main_export([str(catpart_file), "-o", str(out_ply), "--debug"])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    assert captured.out == ""
    debug_payload = json.loads(captured.err)
    assert debug_payload["error_class"] == "missing-geometry-store"
    assert debug_payload["prog"] == "cardis-export"
    assert "debug" in debug_payload
    assert "CATStdCont" in debug_payload["debug"]
    assert "stage-3a" in debug_payload["debug"]
    assert "CATStdCont" in debug_payload["detail"]


def test_non_catia_debug_flag_includes_observed_magic(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    bad = _non_catia_file(tmp_path)
    monkeypatch.setattr(sys, "argv", ["/usr/local/bin/cardis-export"])

    code = main_export([str(bad), "--debug"])
    captured = capsys.readouterr()
    assert code == EXIT_FAILURE
    payload = json.loads(captured.err)
    assert payload["error_class"] == ERROR_NOT_CATIA
    assert "V5_CFV2" in payload["debug"]


# ---------------------------------------------------------------------------
# --help text free of internal jargon


@pytest.mark.parametrize(
    ("prog", "entry"),
    [
        ("cardis-inspect", main_inspect),
        ("cardis-fitness", main_fitness),
        ("cardis-export", main_export),
        ("cardis-rewrite", main_rewrite),
        ("cardis-describe", main_describe),
        ("cardis-diff", main_diff),
        ("python -m catpart.assembly", main_assembly),
    ],
)
def test_help_text_has_no_internal_jargon(
    prog: str, entry, capsys, monkeypatch
) -> None:
    if prog.startswith("cardis-"):
        monkeypatch.setattr(sys, "argv", [f"/usr/local/bin/{prog}"])
    with pytest.raises(SystemExit) as caught:
        entry(["--help"])
    assert caught.value.code == EXIT_OK
    help_text = capsys.readouterr().out
    assert prog in help_text
    assert "--debug" in help_text
    for forbidden in FORBIDDEN_HELP_STRINGS:
        assert forbidden not in help_text, f"{forbidden!r} leaked in {prog} --help"


def test_exit_code_constants() -> None:
    assert (EXIT_OK, EXIT_FAILURE, EXIT_USAGE) == (0, 1, 2)
