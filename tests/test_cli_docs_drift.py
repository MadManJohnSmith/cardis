"""Corpus-free CLI metadata and documentation drift gate.

Following the ``tests/test_site_numbers.py`` pattern, every public CLI help
surface, top-level Python export, ``pyproject.toml`` console script entry,
English and Spanish README, website page, and ``docs/architecture.md`` is
checked against the single canonical metadata module
(:mod:`catpart._cli_metadata`).

Corpus-free by construction: every checked surface is a committed artifact or
an in-process CLI invocation.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

import catpart
from catpart._cli_metadata import (
    LEGACY_ALIAS_PREFIXES,
    LEGACY_ALIAS_SCRIPTS,
    LEGACY_ALIAS_SUBCOMMANDS,
    PUBLIC_SUBCOMMAND_NAMES,
    PUBLIC_SUBCOMMANDS,
    SUPPORTED_EXPORT_FORMATS,
    TOP_LEVEL_API_CALLABLES,
    TOP_LEVEL_API_CONSTANTS,
    TOP_LEVEL_API_EXPORTS,
)
from catpart.cli import main as cardis_main
from catpart.export import SUPPORTED_FORMATS as EXPORT_SUPPORTED_FORMATS
from catpart.export import export_mesh

REPO_ROOT = Path(__file__).resolve().parents[1]
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
README_EN = REPO_ROOT / "README.md"
README_ES = REPO_ROOT / "README.es.md"
INDEX_EN = REPO_ROOT / "site" / "index.html"
INDEX_ES = REPO_ROOT / "site" / "es" / "index.html"
GALLERY_HTML = REPO_ROOT / "site" / "gallery.html"
EXACT_STEP_HTML = REPO_ROOT / "site" / "exact-step.html"
ARCHITECTURE_MD = REPO_ROOT / "docs" / "architecture.md"


def _strip_html(html_text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html_text).split())


def _normalize_ws(text: str) -> str:
    return " ".join(text.split())


def _check_formats_present(text: str, label: str) -> None:
    upper = text.upper()
    for fmt in SUPPORTED_EXPORT_FORMATS:
        assert re.search(rf"\b{re.escape(fmt.upper())}\b", upper), (
            f"{label}: missing supported export format {fmt.upper()!r}"
        )


def _check_readme_text(text: str, *, label: str, batch_keywords: tuple[str, ...]) -> None:
    for cmd in PUBLIC_SUBCOMMAND_NAMES:
        assert f"`cardis {cmd}`" in text, f"{label}: missing unified subcommand `cardis {cmd}`"

    export_row = re.search(r"^\|\s*`cardis export`\s*\|(?P<desc>[^|\n]+)\|", text, re.M)
    assert export_row, f"{label}: missing `cardis export` row in tools table"
    export_desc = export_row.group("desc")
    _check_formats_present(export_desc, f"{label} `cardis export` row")

    lower_desc = export_desc.lower()
    assert any(kw in lower_desc for kw in batch_keywords), (
        f"{label}: `cardis export` row missing batch directory export documentation ({batch_keywords})"
    )

    # Legacy hyphenated commands must not be taught as primary CLI examples.
    for cmd in LEGACY_ALIAS_SUBCOMMANDS:
        assert f"$ cardis-{cmd}" not in text, f"{label}: uses legacy `$ cardis-{cmd}` in examples"
        assert f"| `cardis-{cmd}` |" not in text, f"{label}: uses legacy `cardis-{cmd}` in tools table"

    # Legacy alias note must name the exact pre-unification subset covered by pyproject.toml.
    assert "`cardis-*`" in text and "`catpart-*`" in text, (
        f"{label}: missing legacy `cardis-*` / `catpart-*` alias note"
    )
    for cmd in LEGACY_ALIAS_SUBCOMMANDS:
        assert f"`{cmd}`" in text, f"{label}: legacy alias note omits `{cmd}`"
    for non_alias in set(PUBLIC_SUBCOMMAND_NAMES) - set(LEGACY_ALIAS_SUBCOMMANDS):
        for prefix in LEGACY_ALIAS_PREFIXES:
            assert f"{prefix}{non_alias}" not in text, (
                f"{label}: falsely references non-existent script `{prefix}{non_alias}`"
            )
    assert "(`cardis-inspect`, `catpart-inspect`, and so on)" not in _normalize_ws(text), (
        f"{label}: still overstates legacy alias coverage"
    )


def _check_homepage_html(html_text: str, *, label: str, batch_keywords: tuple[str, ...]) -> None:
    code_match = re.search(r'<pre class="code"[^>]*>(.*?)</pre>', html_text, re.S)
    assert code_match, f"{label}: Try it code block missing"
    code_text = _strip_html(code_match.group(1))

    table_match = re.search(
        r'<table class="plain">\s*<caption class="sr">(?:CARDIS tools overview|Resumen de herramientas de CARDIS)</caption>(.*?)</table>',
        html_text,
        re.S,
    )
    assert table_match, f"{label}: tools overview table missing"
    table_html = table_match.group(1)
    table_text = _strip_html(table_html)

    for cmd in PUBLIC_SUBCOMMAND_NAMES:
        assert f"cardis {cmd}" in code_text, f"{label}: code block missing `cardis {cmd}`"
        assert f"<code>cardis {cmd}</code>" in table_html, (
            f"{label}: tools table missing `<code>cardis {cmd}</code>`"
        )

    _check_formats_present(code_text, f"{label} code block")
    _check_formats_present(table_text, f"{label} tools table")

    lower_table = table_text.lower()
    assert any(kw in lower_table for kw in batch_keywords), (
        f"{label}: tools table missing batch directory export description"
    )

    for legacy in LEGACY_ALIAS_SCRIPTS:
        assert legacy not in code_text, f"{label}: code block still teaches legacy `{legacy}`"
        assert legacy not in table_text, f"{label}: tools table still teaches legacy `{legacy}`"


def test_cli_help_matches_canonical_metadata(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["--help"])
    assert excinfo.value.code == 0
    cardis_help = _normalize_ws(capsys.readouterr().out)

    env = dict(os.environ)
    src_path = str(REPO_ROOT / "src")
    env["PYTHONPATH"] = (
        f"{src_path}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else src_path
    )
    proc = subprocess.run(
        [sys.executable, "-m", "catpart", "--help"],
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    module_help = _normalize_ws(proc.stdout)

    for label, help_text in (("cardis --help", cardis_help), ("python -m catpart --help", module_help)):
        for cmd, summary in PUBLIC_SUBCOMMANDS:
            assert cmd in help_text, f"{label}: missing subcommand {cmd!r}"
            assert _normalize_ws(summary) in help_text, (
                f"{label}: summary for {cmd!r} drifted from canonical metadata"
            )
        _check_formats_present(help_text, label)
        assert "batch directory export" in help_text.lower(), (
            f"{label}: missing batch directory export capability in export summary"
        )


def test_top_level_catpart_exports_match_canonical_metadata() -> None:
    assert tuple(sorted(catpart.__all__)) == TOP_LEVEL_API_EXPORTS
    assert catpart.export_mesh is export_mesh
    assert catpart.SUPPORTED_FORMATS == SUPPORTED_EXPORT_FORMATS == EXPORT_SUPPORTED_FORMATS
    assert hasattr(catpart, "build_export") and callable(catpart.build_export)
    for name in TOP_LEVEL_API_CALLABLES:
        assert callable(getattr(catpart, name)), f"catpart.{name} must be callable"
    for name in TOP_LEVEL_API_CONSTANTS:
        assert not callable(getattr(catpart, name)), f"catpart.{name} must be a non-callable constant"


def test_pyproject_scripts_match_canonical_legacy_aliases() -> None:
    scripts = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))["project"]["scripts"]
    assert scripts["cardis"] == "catpart.cli:main"
    legacy_entries = {k for k in scripts if k != "cardis"}
    assert legacy_entries == set(LEGACY_ALIAS_SCRIPTS)
    for cmd in LEGACY_ALIAS_SUBCOMMANDS:
        assert scripts[f"cardis-{cmd}"] == scripts[f"catpart-{cmd}"]


def test_readmes_match_canonical_cli_and_export_metadata() -> None:
    _check_readme_text(
        README_EN.read_text(encoding="utf-8"),
        label="README.md",
        batch_keywords=("batch directory", "batch export"),
    )
    _check_readme_text(
        README_ES.read_text(encoding="utf-8"),
        label="README.es.md",
        batch_keywords=("por lotes",),
    )


def test_site_homepages_match_canonical_cli_and_export_metadata() -> None:
    _check_homepage_html(
        INDEX_EN.read_text(encoding="utf-8"),
        label="site/index.html",
        batch_keywords=("batch directory", "batch export"),
    )
    _check_homepage_html(
        INDEX_ES.read_text(encoding="utf-8"),
        label="site/es/index.html",
        batch_keywords=("por lotes",),
    )


def test_site_gallery_and_exact_step_use_unified_cli() -> None:
    gallery = GALLERY_HTML.read_text(encoding="utf-8")
    assert "<code>cardis export</code>" in gallery
    assert "<code>cardis inspect</code>" in gallery
    _check_formats_present(_strip_html(gallery), "site/gallery.html")
    for legacy in ("cardis-export", "cardis-inspect"):
        assert legacy not in gallery, f"site/gallery.html still references legacy `{legacy}`"

    exact_step = EXACT_STEP_HTML.read_text(encoding="utf-8")
    assert "<code>cardis export</code>" in exact_step
    assert "cardis-export" not in exact_step
    _check_formats_present(_strip_html(exact_step), "site/exact-step.html")


def test_architecture_doc_uses_unified_cli() -> None:
    arch = ARCHITECTURE_MD.read_text(encoding="utf-8")
    assert "unified `cardis` CLI" in arch
    assert "`catpart-*` command-line tools" not in arch
    for cmd in PUBLIC_SUBCOMMAND_NAMES:
        assert f"`{cmd}`" in arch, f"docs/architecture.md omits subcommand `{cmd}`"


def test_drift_gate_rejects_drifted_docs() -> None:
    # Missing export format fails
    drifted_readme = README_EN.read_text(encoding="utf-8").replace("GLB", "PLY")
    with pytest.raises(AssertionError, match="GLB"):
        _check_readme_text(
            drifted_readme,
            label="drifted-README.md",
            batch_keywords=("batch directory",),
        )

    # Missing subcommand fails
    drifted_missing_cmd = README_EN.read_text(encoding="utf-8").replace("`cardis assembly`", "`cardis other`")
    with pytest.raises(AssertionError, match="cardis assembly"):
        _check_readme_text(
            drifted_missing_cmd,
            label="drifted-README.md",
            batch_keywords=("batch directory",),
        )

    # Legacy alias claim for non-alias subcommand fails
    drifted_alias = README_EN.read_text(encoding="utf-8") + "\n`cardis-assembly`\n"
    with pytest.raises(AssertionError, match="cardis-assembly"):
        _check_readme_text(
            drifted_alias,
            label="drifted-README.md",
            batch_keywords=("batch directory",),
        )

    # Legacy command in homepage fails
    drifted_home = INDEX_EN.read_text(encoding="utf-8").replace("<code>cardis export</code>", "<code>cardis-export</code>")
    with pytest.raises(AssertionError, match="cardis export"):
        _check_homepage_html(
            drifted_home,
            label="drifted-index.html",
            batch_keywords=("batch directory",),
        )


@pytest.mark.parametrize("name", ["cli-reference.md", "cli-and-python.md"])
def test_cli_docs_cover_every_subcommand_and_alias(name: str) -> None:
    text = (REPO_ROOT / "docs" / name).read_text(encoding="utf-8")
    missing = [
        f"cardis {cmd}" for cmd in PUBLIC_SUBCOMMAND_NAMES if f"### `cardis {cmd}`" not in text
    ]
    missing += [alias for alias in LEGACY_ALIAS_SCRIPTS if f"`{alias}`" not in text]
    assert not missing, f"docs/{name} does not document: {', '.join(missing)}"
