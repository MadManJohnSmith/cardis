"""Regression tests for .github/workflows/release.yml tag gate and version check."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
RELEASE_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "release.yml"
PYPROJECT = REPO_ROOT / "pyproject.toml"


def _extract_version_check_script() -> str:
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    match = re.search(
        r"Verify release tag matches pyproject\.toml version.*?python - <<'PY'\n(.*?)\n\s*PY\b",
        text,
        re.DOTALL,
    )
    assert match is not None, "Could not locate embedded version-check Python script in release.yml"
    return textwrap.dedent(match.group(1))


def _run_version_check(event_name: str, release_tag: str | None = None) -> subprocess.CompletedProcess[str]:
    script = _extract_version_check_script()
    env = os.environ.copy()
    env["EVENT_NAME"] = event_name
    if release_tag is None:
        env.pop("RELEASE_TAG", None)
    else:
        env["RELEASE_TAG"] = release_tag
    return subprocess.run(
        [sys.executable, "-c", script],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_release_workflow_keeps_guards_and_order() -> None:
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")

    # Triggers preserved
    assert "types: [published]" in text
    assert "workflow_dispatch:" in text

    # Job-level tag filter present
    assert (
        "if: github.event_name == 'workflow_dispatch' || "
        "startsWith(github.event.release.tag_name, 'v')"
    ) in text

    # PyPI Trusted Publishing environment and permissions preserved
    assert "name: pypi" in text
    assert "id-token: write" in text

    # Step order: setup-python -> version check -> pypi_readme -> build -> binary guard -> clean env -> publish
    markers = [
        "uses: actions/setup-python@v7",
        "Verify release tag matches pyproject.toml version",
        "python scripts/pypi_readme.py README.md",
        "python -m build",
        "V5_CFV2",
        "Installs and runs in a clean environment",
        "uses: pypa/gh-action-pypi-publish@release/v1",
    ]
    positions = [text.index(m) for m in markers]
    assert positions == sorted(positions), f"Steps out of order: {list(zip(markers, positions))}"


def test_version_check_passes_on_matching_v_tag() -> None:
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    result = _run_version_check("release", f"v{version}")
    assert result.returncode == 0, result.stderr
    assert version in result.stdout


def test_version_check_passes_on_workflow_dispatch_without_release_payload() -> None:
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    result = _run_version_check("workflow_dispatch", None)
    assert result.returncode == 0, result.stderr
    assert version in result.stdout


def test_version_check_fails_on_mismatched_v_tag() -> None:
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    bad_tag = "v999.0.0"
    result = _run_version_check("release", bad_tag)
    assert result.returncode != 0
    combined = result.stdout + result.stderr
    assert bad_tag in combined
    assert version in combined


def test_version_check_fails_on_non_lowercase_v_prefix() -> None:
    version = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))["project"]["version"]
    for bad_tag in (f"V{version}", "tr1700-oracle-snapshot20", ""):
        result = _run_version_check("release", bad_tag)
        assert result.returncode != 0, f"Expected failure for tag {bad_tag!r}"
        combined = result.stdout + result.stderr
        assert version in combined
