"""Regression guard: every GitHub Actions workflow job sets an explicit timeout."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
MAX_TIMEOUT_MINUTES = 60

_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:(.*)$")
_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*(?:\s+#.*)?$")


def _strip_comment(value: str) -> str:
    """Remove an unquoted trailing YAML comment and outer whitespace."""
    return re.sub(r"\s+#.*$", "", value).strip()


def parse_workflow_job_timeouts(text: str) -> dict[str, str | None]:
    """Return ``{job_id: raw_timeout_or_None}`` for every job under top-level ``jobs:``.

    Uses only the Python standard library (the test extra does not install PyYAML).
    Tracks YAML indentation and block scalars so step-level ``timeout-minutes`` or
    script bodies inside ``run: |`` are never confused with job-level properties.
    """
    jobs: dict[str, str | None] = {}
    in_jobs = False
    job_indent: int | None = None
    prop_indent: int | None = None
    current_job: str | None = None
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
            else:
                in_jobs = False
                current_job = None
            continue

        if not in_jobs:
            continue

        if job_indent is None:
            job_indent = indent

        if indent == job_indent:
            match = _KEY_RE.match(stripped)
            if match:
                current_job = match.group(1)
                jobs[current_job] = None
                prop_indent = None
                if _BLOCK_SCALAR_RE.match(match.group(2).strip()):
                    block_scalar_indent = indent
            continue

        if current_job is None or indent < job_indent:
            continue

        if prop_indent is None:
            prop_indent = indent

        if indent == prop_indent:
            match = _KEY_RE.match(stripped)
            if match:
                key, rest = match.group(1), match.group(2)
                if key == "timeout-minutes":
                    jobs[current_job] = _strip_comment(rest)
                elif _BLOCK_SCALAR_RE.match(rest.strip()):
                    block_scalar_indent = indent
            continue

        # Deeper than job-level properties (e.g. steps/env): still skip block scalars
        # so an unindented or low-indented line inside a script cannot confuse parsing.
        match = _KEY_RE.match(stripped)
        if match and _BLOCK_SCALAR_RE.match(match.group(2).strip()):
            block_scalar_indent = indent

    return jobs


def _validate_timeout(raw: str | None) -> int | None:
    if raw is None or not re.fullmatch(r"\d+", raw):
        return None
    value = int(raw)
    if 1 <= value <= MAX_TIMEOUT_MINUTES:
        return value
    return None


def test_all_workflow_jobs_define_bounded_timeout_minutes():
    workflow_files = sorted(
        list(WORKFLOWS_DIR.glob("*.yml")) + list(WORKFLOWS_DIR.glob("*.yaml"))
    )
    assert workflow_files, f"No workflow files found in {WORKFLOWS_DIR}"

    problems: list[str] = []
    total_jobs = 0

    for path in workflow_files:
        text = path.read_text(encoding="utf-8")
        assert "\t" not in text, f"{path.name}: tabs are not allowed in workflow YAML"
        jobs = parse_workflow_job_timeouts(text)
        assert jobs, f"{path.name}: no jobs found under top-level jobs:"
        for job_id, raw_timeout in jobs.items():
            total_jobs += 1
            if _validate_timeout(raw_timeout) is None:
                problems.append(
                    f"{path.name}:{job_id} has invalid or missing timeout-minutes: {raw_timeout!r} "
                    f"(expected integer in 1..{MAX_TIMEOUT_MINUTES})"
                )

    assert not problems, "\n".join(problems)
    assert total_jobs >= 18, f"Expected at least 18 workflow jobs, parsed {total_jobs}"


def test_evidence_nightly_keeps_step_timeout_under_job_timeout():
    text = (WORKFLOWS_DIR / "evidence-nightly.yml").read_text(encoding="utf-8")
    jobs = parse_workflow_job_timeouts(text)
    assert _validate_timeout(jobs["checks"]) == 30
    assert _validate_timeout(jobs["comment"]) == 10
    assert re.search(r"^\s{8}timeout-minutes:\s*25\b", text, flags=re.MULTILINE)


def test_parser_rejects_missing_or_step_only_or_out_of_range_timeouts():
    sample = """
name: Sample
on: push
jobs:
  missing:
    runs-on: ubuntu-latest
    steps:
      - name: Only step timeout
        timeout-minutes: 10
        run: |
          echo "timeout-minutes: 10"
  too_large:
    runs-on: ubuntu-latest
    timeout-minutes: 61
    steps:
      - run: echo ok
  zero:
    runs-on: ubuntu-latest
    timeout-minutes: 0
    steps:
      - run: echo ok
  expression:
    runs-on: ubuntu-latest
    timeout-minutes: ${{ inputs.timeout }}
    steps:
      - run: echo ok
  valid:
    runs-on: ubuntu-latest
    timeout-minutes: 15  # inline comment
    steps:
      - run: echo ok
"""
    jobs = parse_workflow_job_timeouts(sample)
    assert jobs == {
        "missing": None,
        "too_large": "61",
        "zero": "0",
        "expression": "${{ inputs.timeout }}",
        "valid": "15",
    }
    assert _validate_timeout(jobs["missing"]) is None
    assert _validate_timeout(jobs["too_large"]) is None
    assert _validate_timeout(jobs["zero"]) is None
    assert _validate_timeout(jobs["expression"]) is None
    assert _validate_timeout(jobs["valid"]) == 15
