"""Regression guard: release.yml gates GitHub Release uploads on PyPI publish
and preserves least-privilege permission isolation between publishing jobs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE_WORKFLOW = ROOT / ".github" / "workflows" / "release.yml"

_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:(.*)$")
_LIST_ITEM_RE = re.compile(r"^-\s+(.*)$")
_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*(?:\s+#.*)?$")


def _strip_comment(value: str) -> str:
    """Remove an unquoted trailing YAML comment and outer whitespace."""
    return re.sub(r"\s+#.*$", "", value).strip()


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        return value[1:-1]
    return value


def _parse_inline_needs(raw: str) -> list[str]:
    raw = _strip_comment(raw)
    if not raw:
        return []
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [_unquote(item) for item in inner.split(",") if _unquote(item)]
    return [_unquote(raw)]


@dataclass
class WorkflowJob:
    needs: list[str] = field(default_factory=list)
    if_expr: str | None = None
    environment: str | dict[str, str] | None = None
    permissions: dict[str, str] = field(default_factory=dict)


def parse_workflow_jobs(text: str) -> dict[str, WorkflowJob]:
    """Parse job-level ``needs``, ``if``, ``environment``, and ``permissions``.

    Uses only the Python standard library (the test extra does not install PyYAML).
    Tracks YAML indentation and block scalars so step-level fields or script
    bodies inside ``run: |`` are never confused with job-level properties.
    """
    jobs: dict[str, WorkflowJob] = {}
    in_jobs = False
    job_indent: int | None = None
    prop_indent: int | None = None
    current_job: str | None = None
    active_prop: str | None = None
    block_scalar_indent: int | None = None

    for raw_line in text.splitlines():
        if not raw_line.strip():
            continue

        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line[indent:]

        if block_scalar_indent is not None:
            if indent > block_scalar_indent:
                continue
            block_scalar_indent = None

        if stripped.startswith("#"):
            continue

        if indent == 0:
            match = _KEY_RE.match(stripped)
            if match and match.group(1) == "jobs":
                in_jobs = True
                job_indent = None
                prop_indent = None
                current_job = None
                active_prop = None
            else:
                in_jobs = False
                current_job = None
                active_prop = None
            continue

        if not in_jobs:
            continue

        if job_indent is None:
            job_indent = indent

        if indent == job_indent:
            match = _KEY_RE.match(stripped)
            if match:
                current_job = match.group(1)
                jobs[current_job] = WorkflowJob()
                prop_indent = None
                active_prop = None
                if _BLOCK_SCALAR_RE.match(match.group(2).strip()):
                    block_scalar_indent = indent
            continue

        if current_job is None or indent < job_indent:
            continue

        if prop_indent is None:
            prop_indent = indent

        if indent == prop_indent:
            active_prop = None
            match = _KEY_RE.match(stripped)
            if match:
                key, rest = match.group(1), match.group(2)
                cleaned = _strip_comment(rest)
                if _BLOCK_SCALAR_RE.match(rest.strip()):
                    block_scalar_indent = indent
                    continue
                if key == "needs":
                    if cleaned:
                        jobs[current_job].needs.extend(_parse_inline_needs(cleaned))
                    else:
                        active_prop = "needs"
                elif key == "if":
                    jobs[current_job].if_expr = cleaned
                elif key == "environment":
                    if cleaned:
                        jobs[current_job].environment = _unquote(cleaned)
                    else:
                        jobs[current_job].environment = {}
                        active_prop = "environment"
                elif key == "permissions":
                    if not cleaned:
                        active_prop = "permissions"
            continue

        if active_prop == "needs":
            item_match = _LIST_ITEM_RE.match(stripped)
            if item_match:
                val = _unquote(_strip_comment(item_match.group(1)))
                if val:
                    jobs[current_job].needs.append(val)
            continue

        if active_prop == "permissions":
            match = _KEY_RE.match(stripped)
            if match:
                perm_key = match.group(1)
                perm_val = _unquote(_strip_comment(match.group(2)))
                jobs[current_job].permissions[perm_key] = perm_val
            continue

        if active_prop == "environment":
            match = _KEY_RE.match(stripped)
            if match and isinstance(jobs[current_job].environment, dict):
                env_key = match.group(1)
                env_val = _unquote(_strip_comment(match.group(2)))
                jobs[current_job].environment[env_key] = env_val
            continue

        # Deeper than job-level properties (e.g. steps/env): still skip block scalars
        # so an unindented or low-indented line inside a script cannot confuse parsing.
        match = _KEY_RE.match(stripped)
        if match and _BLOCK_SCALAR_RE.match(match.group(2).strip()):
            block_scalar_indent = indent

    return jobs


def test_publish_github_release_is_gated_on_publish():
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    jobs = parse_workflow_jobs(text)

    assert {"verify", "publish", "publish-github-release"} <= set(jobs)

    publish = jobs["publish"]
    gh_release = jobs["publish-github-release"]

    assert "verify" in publish.needs
    assert "publish" in gh_release.needs

    assert gh_release.if_expr is not None
    assert "github.event_name == 'release'" in gh_release.if_expr
    for status_fn in ("always(", "failure(", "cancelled("):
        assert status_fn not in gh_release.if_expr, (
            f"publish-github-release if-expression must not bypass publish failure via {status_fn}"
        )


def test_release_publish_jobs_preserve_least_privilege_isolation():
    text = RELEASE_WORKFLOW.read_text(encoding="utf-8")
    jobs = parse_workflow_jobs(text)

    publish = jobs["publish"]
    gh_release = jobs["publish-github-release"]

    # publish holds OIDC and attestation permissions under the pypi environment,
    # without contents: write.
    assert publish.permissions.get("id-token") == "write"
    assert publish.permissions.get("attestations") == "write"
    assert publish.permissions.get("contents") == "read"
    assert publish.environment == {"name": "pypi", "url": "https://pypi.org/project/cardis/"}

    # publish-github-release holds only contents: write, omits OIDC/attestation
    # permissions, and omits environment: pypi so it runs automatically after publish.
    assert gh_release.permissions == {"contents": "write"}
    assert "id-token" not in gh_release.permissions
    assert "attestations" not in gh_release.permissions
    assert gh_release.environment is None


def test_parser_handles_needs_formats_and_permissions():
    sample = """
name: Sample
on: release
jobs:
  scalar_need:
    needs: publish  # inline comment
    if: ${{ github.event_name == 'release' }}
    permissions:
      contents: write
    steps:
      - name: Script with misleading lines
        run: |
          needs: other
          permissions:
            id-token: write
  flow_list_need:
    needs: [verify, publish]
    environment: pypi
    permissions:
      contents: read
      id-token: write
    steps:
      - run: echo ok
  block_list_need:
    needs:
      - verify
      - publish  # comment
    environment:
      name: pypi
    permissions:
      attestations: write
    steps:
      - run: echo ok
"""
    jobs = parse_workflow_jobs(sample)

    assert jobs["scalar_need"].needs == ["publish"]
    assert jobs["scalar_need"].if_expr == "${{ github.event_name == 'release' }}"
    assert jobs["scalar_need"].permissions == {"contents": "write"}
    assert jobs["scalar_need"].environment is None

    assert jobs["flow_list_need"].needs == ["verify", "publish"]
    assert jobs["flow_list_need"].environment == "pypi"
    assert jobs["flow_list_need"].permissions == {
        "contents": "read",
        "id-token": "write",
    }

    assert jobs["block_list_need"].needs == ["verify", "publish"]
    assert jobs["block_list_need"].environment == {"name": "pypi"}
    assert jobs["block_list_need"].permissions == {"attestations": "write"}
