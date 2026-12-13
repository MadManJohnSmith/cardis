"""The agent-spec block of ready-for-agent issues (N-903, #935).

Covers the committed schema ``agent-issue-spec-v0`` (validated with
``catpart.schema.validate``, the stdlib validator of ADR-0002) and
``scripts/agents/issue_spec.py``, which extracts the fenced block from an
issue body, validates it and prints it as JSON. The three fixture bodies
under ``tests/fixtures/agent_spec/`` are a valid spec, one missing its
``done_check`` and one with a bad glob.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from catpart.schema import available_versions, load_schema
from catpart.schema.validate import ValidationError, validate

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "scripts" / "agents" / "issue_spec.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "agent_spec"
DEFAULT_FORBIDDEN = [
    "docs/adr/**",
    "manifests/**",
    ".github/workflows/**",
    "port/rust-toolchain.toml",
    "port/pkg/**",
    "site/viewer/pkg/**",
]


def _load_script():
    spec = importlib.util.spec_from_file_location("issue_spec", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


issue_spec = _load_script()


def _body(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def _minimal(**overrides) -> dict:
    spec = {
        "allowed_paths": ["scripts/agents/*.py"],
        "done_check": "true",
        "metric_effect": "none",
        "size": "S",
    }
    spec.update(overrides)
    return spec


def _wrap(spec: dict | str) -> str:
    text = spec if isinstance(spec, str) else json.dumps(spec)
    return f"- Do: something.\n\n```agent-spec\n{text}\n```\n"


# --- schema -----------------------------------------------------------------


def test_schema_is_committed_and_lists_the_defaults_of_n921():
    assert "agent-issue-spec-v0" in available_versions()
    schema = load_schema("agent-issue-spec-v0")
    assert schema["properties"]["forbidden_paths"]["default"] == DEFAULT_FORBIDDEN
    assert set(schema["required"]) == {"allowed_paths", "done_check", "metric_effect", "size"}


def test_valid_fixture_block_validates_with_catpart_schema_validate():
    spec = json.loads(issue_spec.extract_block(_body("valid.md")))
    validate(spec, load_schema("agent-issue-spec-v0"))


def test_missing_done_check_fixture_fails_schema_validation():
    spec = json.loads(issue_spec.extract_block(_body("missing-done-check.md")))
    with pytest.raises(ValidationError, match="done_check"):
        validate(spec, load_schema("agent-issue-spec-v0"))


def test_bad_glob_fixture_fails_schema_validation():
    spec = json.loads(issue_spec.extract_block(_body("bad-glob.md")))
    with pytest.raises(ValidationError, match=r"allowed_paths\[1\]"):
        validate(spec, load_schema("agent-issue-spec-v0"))


@pytest.mark.parametrize(
    "glob",
    [
        "src/catpart/**",
        "**/*.py",
        "docs/agents/agent-spec.md",
        ".github/workflows/**",
        "tests/test_?.py",
        "port/src/*.rs",
    ],
)
def test_good_globs_pass(glob):
    validate(_minimal(allowed_paths=[glob]), load_schema("agent-issue-spec-v0"))


@pytest.mark.parametrize(
    "glob",
    [
        "",
        "/src/catpart/**",
        "src/catpart/",
        "src//catpart",
        "src/../secrets",
        "./src",
        "src/**.py",
        "***",
        "src/[ab].py",
        "src/{a,b}.py",
        "src/my file.py",
        "src\\catpart",
        "src/catpart\n",
    ],
)
def test_bad_globs_fail(glob):
    with pytest.raises(ValidationError):
        validate(_minimal(allowed_paths=[glob]), load_schema("agent-issue-spec-v0"))


@pytest.mark.parametrize(
    "overrides",
    [
        {"metric_effect": "L4"},
        {"size": "L"},
        {"done_check": ""},
        {"done_check": "pytest -q\nrm -rf /"},
        {"blocked_by": [0]},
        {"blocked_by": ["935"]},
        {"parts_list": ["18BB4CA6A3E1"]},
        {"parts_list": []},
        {"allowed_paths": []},
        {"commands": [""]},
        {"done_chek": "true"},
    ],
)
def test_invalid_fields_fail(overrides):
    with pytest.raises(ValidationError):
        validate(_minimal(**overrides), load_schema("agent-issue-spec-v0"))


def test_parts_list_may_be_a_list_name():
    validate(_minimal(parts_list="dyn-134-phase2 cohort"), load_schema("agent-issue-spec-v0"))


# --- extraction and normalization -------------------------------------------


def test_parse_valid_fixture_fills_defaults_and_keeps_extra_forbidden_globs():
    spec = issue_spec.parse_spec(_body("valid.md"))
    assert spec["forbidden_paths"] == DEFAULT_FORBIDDEN + ["src/catpart/geometry/**"]
    assert spec["parts_list"] == ["18bb4ca6a3e1", "92b9ef170a57"]
    assert spec["blocked_by"] == [935]
    assert spec["done_check"] == "python3 -m pytest -q tests/test_agent_issue_spec.py"


def test_parse_minimal_spec_gets_default_lists_and_no_parts_list():
    spec = issue_spec.parse_spec(_wrap(_minimal()))
    assert spec["forbidden_paths"] == DEFAULT_FORBIDDEN
    assert spec["commands"] == []
    assert spec["blocked_by"] == []
    assert "parts_list" not in spec


def test_a_block_cannot_drop_a_default_forbidden_glob():
    spec = issue_spec.parse_spec(_wrap(_minimal(forbidden_paths=["manifests/**"])))
    assert spec["forbidden_paths"] == DEFAULT_FORBIDDEN


@pytest.mark.parametrize(
    ("name", "message"),
    [("missing-done-check.md", "done_check"), ("bad-glob.md", r"allowed_paths\[1\]")],
)
def test_parse_invalid_fixtures_raise(name, message):
    with pytest.raises(issue_spec.SpecError, match=message):
        issue_spec.parse_spec(_body(name))


def test_crlf_bodies_and_tilde_fences_are_read():
    body = "- Do: x\r\n\r\n~~~~agent-spec\r\n" + json.dumps(_minimal()) + "\r\n~~~~\r\n"
    assert issue_spec.parse_spec(body)["size"] == "S"


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("- Do: no block here.\n", "no ```agent-spec block"),
        (_wrap(_minimal()) + _wrap(_minimal()), "2 agent-spec blocks"),
        ("```agent-spec\n{}\n", "never closed"),
        (_wrap("{not json"), "not valid JSON"),
        (_wrap("[1, 2]"), "expected type object"),
    ],
)
def test_body_errors(body, message):
    with pytest.raises(issue_spec.SpecError, match=message):
        issue_spec.parse_spec(body)


def test_a_block_quoted_inside_another_fence_is_ignored():
    quoted = "````markdown\n" + _wrap(_minimal(size="M")) + "````\n"
    assert issue_spec.parse_spec(quoted + _wrap(_minimal()))["size"] == "S"


# --- command line -----------------------------------------------------------


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_cli_prints_the_valid_fixture_as_json():
    result = _run("--body-file", str(FIXTURES / "valid.md"))
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == issue_spec.parse_spec(_body("valid.md"))


@pytest.mark.parametrize("name", ["missing-done-check.md", "bad-glob.md"])
def test_cli_rejects_the_invalid_fixtures(name):
    result = _run("--body-file", str(FIXTURES / name))
    assert result.returncode == 1
    assert result.stdout == ""
    assert "docs/agents/agent-spec.md" in result.stderr


def test_cli_needs_exactly_one_source():
    assert _run().returncode == 2
    assert _run("935", "--body-file", str(FIXTURES / "valid.md")).returncode == 2


def test_cli_fetches_the_body_with_gh_api(monkeypatch, capsys):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, stdout=_body("valid.md"), stderr="")

    monkeypatch.setattr(issue_spec.subprocess, "run", fake_run)
    assert issue_spec.main(["935"]) == 0
    assert calls == [
        ["gh", "api", "repos/MadManJohnSmith/catpart-parser/issues/935", "--jq", '.body // ""']
    ]
    assert json.loads(capsys.readouterr().out)["blocked_by"] == [935]


def test_cli_reports_a_failed_fetch(monkeypatch, capsys):
    def fake_run(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="HTTP 404")

    monkeypatch.setattr(issue_spec.subprocess, "run", fake_run)
    assert issue_spec.main(["99999"]) == 2
    assert "HTTP 404" in capsys.readouterr().err
