"""Regression guard: scripts/check.sh and agent docs stay in parity with CI's port job."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
CHECK_SCRIPT = ROOT / "scripts" / "check.sh"
AGENTS_MD = ROOT / "AGENTS.md"
START_MD = ROOT / "docs" / "agents" / "START.md"

_KEY_RE = re.compile(r"^([A-Za-z0-9_-]+)\s*:(.*)$")
_BLOCK_SCALAR_RE = re.compile(r"^[|>][+-]?\d*(?:\s+#.*)?$")
_PARITY_ENV_RE = re.compile(r"\b([A-Z0-9_]+_PARITY_REQUIRE)\s*=\s*1\b")
_PYTEST_TARGET_RE = re.compile(r"\b(tests/[A-Za-z0-9_./-]+\.py)\b")


def _strip_yaml_comment_and_quotes(value: str) -> str:
    cleaned = re.sub(r"\s+#.*$", "", value).strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {"'", '"'}:
        return cleaned[1:-1]
    return cleaned


def parse_job_steps(workflow_text: str, job_id: str) -> list[dict[str, object]]:
    """Parse steps of ``jobs.<job_id>.steps`` using only the Python standard library.

    Returns a list of step dicts with ``name`` (str), ``uses`` (str),
    ``env`` (dict[str, str]), and ``run`` (str). Follows the stdlib-only
    convention in ``tests/test_workflow_timeouts.py`` (PyYAML is not in the
    ``[test]`` extra).
    """
    steps: list[dict[str, object]] = []
    in_jobs = False
    job_indent: int | None = None
    in_target_job = False
    prop_indent: int | None = None
    in_steps = False
    step_indent: int | None = None
    current_step: dict[str, object] | None = None
    in_env = False
    env_indent: int | None = None
    run_block_indent: int | None = None
    run_block_lines: list[str] = []
    skip_block_indent: int | None = None

    def _flush_run_block() -> None:
        nonlocal run_block_indent, run_block_lines
        if run_block_indent is not None and current_step is not None:
            current_step["run"] = "\n".join(run_block_lines)
        run_block_indent = None
        run_block_lines = []

    for raw_line in workflow_text.splitlines():
        if not raw_line.strip():
            if run_block_indent is not None:
                run_block_lines.append("")
            continue

        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line[indent:]

        if run_block_indent is not None:
            if indent > run_block_indent:
                run_block_lines.append(raw_line)
                continue
            _flush_run_block()

        if skip_block_indent is not None:
            if indent > skip_block_indent:
                continue
            skip_block_indent = None

        if stripped.startswith("#"):
            continue

        if indent == 0:
            match = _KEY_RE.match(stripped)
            in_jobs = bool(match and match.group(1) == "jobs")
            job_indent = None
            in_target_job = False
            prop_indent = None
            in_steps = False
            step_indent = None
            current_step = None
            in_env = False
            env_indent = None
            continue

        if not in_jobs:
            continue

        if job_indent is None:
            job_indent = indent

        if indent == job_indent:
            match = _KEY_RE.match(stripped)
            in_target_job = bool(match and match.group(1) == job_id)
            prop_indent = None
            in_steps = False
            step_indent = None
            current_step = None
            in_env = False
            env_indent = None
            continue

        if not in_target_job or indent < job_indent:
            continue

        if prop_indent is None:
            prop_indent = indent

        if indent == prop_indent:
            match = _KEY_RE.match(stripped)
            in_steps = bool(match and match.group(1) == "steps")
            step_indent = None
            current_step = None
            in_env = False
            env_indent = None
            if match and _BLOCK_SCALAR_RE.match(match.group(2).strip()):
                skip_block_indent = indent
            continue

        if not in_steps:
            match = _KEY_RE.match(stripped)
            if match and _BLOCK_SCALAR_RE.match(match.group(2).strip()):
                skip_block_indent = indent
            continue

        if step_indent is None:
            step_indent = indent

        if indent == step_indent and stripped.startswith("- "):
            current_step = {"name": "", "uses": "", "env": {}, "run": ""}
            steps.append(current_step)
            in_env = False
            env_indent = None
            rest_after_dash = stripped[2:].strip()
            match = _KEY_RE.match(rest_after_dash)
            if match:
                key, val = match.group(1), match.group(2).strip()
                if key == "name":
                    current_step["name"] = _strip_yaml_comment_and_quotes(val)
                elif key == "uses":
                    current_step["uses"] = _strip_yaml_comment_and_quotes(val)
                elif key == "run":
                    if _BLOCK_SCALAR_RE.match(val):
                        run_block_indent = indent
                        run_block_lines = []
                    else:
                        current_step["run"] = _strip_yaml_comment_and_quotes(val)
                elif key == "env":
                    in_env = True
                    env_indent = None
            continue

        if current_step is None:
            continue

        if in_env:
            if env_indent is None and indent > step_indent + 2:
                env_indent = indent
            if env_indent is not None and indent >= env_indent:
                match = _KEY_RE.match(stripped)
                if match:
                    env_dict = current_step["env"]
                    assert isinstance(env_dict, dict)
                    env_dict[match.group(1)] = _strip_yaml_comment_and_quotes(
                        match.group(2)
                    )
                continue
            in_env = False
            env_indent = None

        match = _KEY_RE.match(stripped)
        if not match:
            continue
        key, val = match.group(1), match.group(2).strip()
        if key == "name":
            current_step["name"] = _strip_yaml_comment_and_quotes(val)
        elif key == "uses":
            current_step["uses"] = _strip_yaml_comment_and_quotes(val)
        elif key == "env":
            in_env = True
            env_indent = None
        elif key == "run":
            if _BLOCK_SCALAR_RE.match(val):
                run_block_indent = indent
                run_block_lines = []
            else:
                current_step["run"] = _strip_yaml_comment_and_quotes(val)
        elif _BLOCK_SCALAR_RE.match(val):
            skip_block_indent = indent

    _flush_run_block()
    return steps


def extract_ci_port_parity_gates(ci_text: str) -> list[tuple[str, str]]:
    """Extract all ``(<ENV_VAR>, <pytest_target>)`` strict parity gates from CI ``port``."""
    steps = parse_job_steps(ci_text, "port")
    gates: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()

    for step in steps:
        run_cmd = str(step.get("run", ""))
        env_map = step.get("env", {})
        assert isinstance(env_map, dict)

        env_vars = [
            key
            for key, val in env_map.items()
            if key.endswith("_PARITY_REQUIRE") and val == "1"
        ]
        for inline_var in _PARITY_ENV_RE.findall(run_cmd):
            if inline_var not in env_vars:
                env_vars.append(inline_var)

        if not env_vars:
            continue

        targets = _PYTEST_TARGET_RE.findall(run_cmd)
        for env_var in env_vars:
            if targets:
                for target in targets:
                    pair = (env_var, target)
                    if pair not in seen:
                        seen.add(pair)
                        gates.append(pair)
            else:
                pair = (env_var, "")
                if pair not in seen:
                    seen.add(pair)
                    gates.append(pair)

    return gates


def _active_shell_lines(script_text: str) -> list[str]:
    """Return non-empty, non-comment lines from a shell script."""
    lines: list[str] = []
    for raw_line in script_text.splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lines.append(stripped)
    return lines


def find_check_script_parity_gaps(ci_text: str, check_sh_text: str) -> list[str]:
    """Return human-readable drift errors between CI's ``port`` job and ``scripts/check.sh``."""
    gaps: list[str] = []
    steps = parse_job_steps(ci_text, "port")
    if not steps:
        return ["CI workflow is missing the 'port' job or has no parsed steps."]

    ci_runs = "\n".join(str(step.get("run", "")) for step in steps)
    active_lines = _active_shell_lines(check_sh_text)
    active_text = "\n".join(active_lines)

    # 1. Fail-closed node prerequisite check and no SKIP fallback for node.
    if not re.search(r"if\s+!\s+command\s+-v\s+node\b", active_text):
        gaps.append(
            "scripts/check.sh is missing a fail-closed 'if ! command -v node' prerequisite guard."
        )
    if re.search(r"SKIP\s+node\b", active_text, flags=re.IGNORECASE):
        gaps.append(
            "scripts/check.sh contains a 'SKIP node' fallback instead of failing closed."
        )
    if re.search(r"if\s+command\s+-v\s+node\b", active_text):
        gaps.append(
            "scripts/check.sh guards node execution with 'if command -v node' instead of running unconditionally."
        )

    # 2. Core CI port commands mirrored in scripts/check.sh.
    required_commands = [
        ("diff -q -r port/pkg site/viewer/pkg", r"\bdiff\s+-q\s+-r\s+port/pkg\s+site/viewer/pkg\b"),
        ("node --test tests/*.mjs", r"^\s*node\s+--test\s+tests/\*\.mjs\b"),
        ("scripts/check_wasm_freshness.py", r"\bscripts/check_wasm_freshness\.py\b"),
    ]
    for label, pattern in required_commands:
        if label in ci_runs and not re.search(pattern, active_text, flags=re.MULTILINE):
            gaps.append(f"scripts/check.sh is missing active CI port gate: {label}")

    # 3. Every strict *_PARITY_REQUIRE=1 gate from CI port job.
    parity_gates = extract_ci_port_parity_gates(ci_text)
    if not parity_gates:
        gaps.append("No strict *_PARITY_REQUIRE=1 parity gates found in CI 'port' job.")

    freshness_idx = next(
        (i for i, line in enumerate(active_lines) if "scripts/check_wasm_freshness.py" in line),
        -1,
    )
    cargo_build_idx = next(
        (i for i, line in enumerate(active_lines) if line.startswith("cargo build")),
        -1,
    )
    wasm_build_idx = next(
        (i for i, line in enumerate(active_lines) if line.startswith("wasm-pack build")),
        -1,
    )

    for env_var, target in parity_gates:
        match_idx = -1
        matched_line = ""
        for idx, line in enumerate(active_lines):
            if not re.search(rf"\b{re.escape(env_var)}=1\b", line):
                continue
            if target:
                if "pytest" in line and target in line:
                    match_idx = idx
                    matched_line = line
                    break
            elif "cargo test" in line or "pytest" in line:
                match_idx = idx
                matched_line = line
                break
        if match_idx == -1:
            desc = f"{env_var}=1 ({target})" if target else f"{env_var}=1"
            gaps.append(f"scripts/check.sh is missing strict CI parity gate: {desc}")
            continue
        if cargo_build_idx >= 0 and match_idx < cargo_build_idx:
            gaps.append(f"scripts/check.sh runs {env_var}=1 before cargo build.")
        if target or "pytest" in matched_line:
            if wasm_build_idx >= 0 and match_idx < wasm_build_idx:
                gaps.append(f"scripts/check.sh runs {env_var}=1 before wasm-pack build.")
            if freshness_idx >= 0 and match_idx < freshness_idx:
                gaps.append(
                    f"scripts/check.sh runs {env_var}=1 before scripts/check_wasm_freshness.py."
                )

    return gaps


def find_doc_parity_gaps(ci_text: str, doc_text: str, doc_name: str) -> list[str]:
    """Return missing parity/WASM command references in an agent documentation file."""
    gaps: list[str] = []
    parity_gates = extract_ci_port_parity_gates(ci_text)
    if not parity_gates:
        return ["No strict *_PARITY_REQUIRE=1 parity gates found in CI 'port' job."]

    for required in ("scripts/rebuild_wasm.sh", "scripts/check_wasm_freshness.py"):
        if required not in doc_text:
            gaps.append(f"{doc_name} is missing reference to {required}")

    for env_var, target in parity_gates:
        if f"{env_var}=1" not in doc_text:
            gaps.append(f"{doc_name} is missing reference to {env_var}=1")
        if target and target not in doc_text:
            gaps.append(f"{doc_name} is missing reference to {target}")

    return gaps


def test_check_script_matches_ci_port_job() -> None:
    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    check_sh_text = CHECK_SCRIPT.read_text(encoding="utf-8")

    gates = extract_ci_port_parity_gates(ci_text)
    assert gates == [
        ("SPEC_TREE_PARITY_REQUIRE", ""),
        ("PRODUCT_PARITY_REQUIRE", "tests/test_product_parity.py"),
        ("GEOMETRY_PARITY_REQUIRE", "tests/test_geometry_parity.py"),
        ("BYTE_MAP_PARITY_REQUIRE", "tests/test_byte_map_rust_parity.py"),
    ], f"Unexpected CI port parity gates: {gates}"

    steps = parse_job_steps(ci_text, "port")
    setup_python_idx = next(
        (i for i, step in enumerate(steps) if str(step.get("uses", "")).startswith("actions/setup-python@")),
        -1,
    )
    pip_install_idx = next(
        (i for i, step in enumerate(steps) if "pip install -e '.[test]'" in str(step.get("run", ""))),
        -1,
    )
    cargo_test_idx = next(
        (i for i, step in enumerate(steps) if "cargo test --locked" in str(step.get("run", ""))),
        -1,
    )
    assert setup_python_idx >= 0, "CI port job is missing actions/setup-python"
    assert pip_install_idx >= 0, "CI port job is missing pip install -e '.[test]'"
    assert cargo_test_idx >= 0, "CI port job is missing cargo test --locked"
    assert setup_python_idx < pip_install_idx < cargo_test_idx, (
        "CI port job must set up Python and install catpart before cargo test --locked: "
        f"setup_python={setup_python_idx}, pip_install={pip_install_idx}, cargo_test={cargo_test_idx}"
    )

    gaps = find_check_script_parity_gaps(ci_text, check_sh_text)
    assert not gaps, "CI port / scripts/check.sh drift detected:\n- " + "\n- ".join(gaps)


def test_agent_docs_document_parity_and_wasm_commands() -> None:
    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    gaps = [
        *find_doc_parity_gaps(ci_text, AGENTS_MD.read_text(encoding="utf-8"), "AGENTS.md"),
        *find_doc_parity_gaps(
            ci_text, START_MD.read_text(encoding="utf-8"), "docs/agents/START.md"
        ),
    ]
    assert not gaps, "Agent doc parity drift detected:\n- " + "\n- ".join(gaps)


def test_guard_rejects_missing_parity_flag_in_check_script() -> None:
    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    check_sh_text = CHECK_SCRIPT.read_text(encoding="utf-8")

    # Simulate removing PRODUCT_PARITY_REQUIRE=1 from scripts/check.sh.
    degraded_check = check_sh_text.replace("PRODUCT_PARITY_REQUIRE=1 ", "")
    gaps = find_check_script_parity_gaps(ci_text, degraded_check)
    assert any("PRODUCT_PARITY_REQUIRE=1" in g for g in gaps), gaps

    # Simulate removing SPEC_TREE_PARITY_REQUIRE=1 from scripts/check.sh.
    degraded_spec = check_sh_text.replace("SPEC_TREE_PARITY_REQUIRE=1 ", "")
    spec_gaps = find_check_script_parity_gaps(ci_text, degraded_spec)
    assert any("SPEC_TREE_PARITY_REQUIRE=1" in g for g in spec_gaps), spec_gaps

    # Simulate adding a brand-new strict parity gate to CI's port job.
    augmented_ci = (
        ci_text
        + "\n      - name: Future strict parity gate\n"
        + "        env:\n"
        + '          FUTURE_PARITY_REQUIRE: "1"\n'
        + "        run: python -m pytest -v tests/test_future_parity.py\n"
    )
    future_gaps = find_check_script_parity_gaps(augmented_ci, check_sh_text)
    assert any(
        "FUTURE_PARITY_REQUIRE=1" in g and "tests/test_future_parity.py" in g
        for g in future_gaps
    ), future_gaps


def test_guard_rejects_node_skip_fallback() -> None:
    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    check_sh_text = CHECK_SCRIPT.read_text(encoding="utf-8")

    # Simulate reverting to the old conditional node skip block and removing the guard.
    degraded = re.sub(
        r"if ! command -v node >/dev/null 2>&1; then.*?fi\n",
        "",
        check_sh_text,
        flags=re.DOTALL,
    )
    degraded = degraded.replace(
        'echo "check: node --test tests/*.mjs"\nnode --test tests/*.mjs',
        'if command -v node >/dev/null 2>&1; then\n'
        '  node --test tests/*.mjs\n'
        'else\n'
        '  echo "check: SKIP node tests — node not found on PATH."\n'
        'fi',
    )
    gaps = find_check_script_parity_gaps(ci_text, degraded)
    assert any("fail-closed" in g for g in gaps), gaps
    assert any("SKIP node" in g for g in gaps), gaps
    assert any("if command -v node" in g for g in gaps), gaps


def test_guard_rejects_commented_out_parity_gate() -> None:
    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    check_sh_text = CHECK_SCRIPT.read_text(encoding="utf-8")

    commented = check_sh_text.replace(
        'BYTE_MAP_PARITY_REQUIRE=1 "$PY" -m pytest -v tests/test_byte_map_rust_parity.py',
        '# BYTE_MAP_PARITY_REQUIRE=1 "$PY" -m pytest -v tests/test_byte_map_rust_parity.py',
    )
    gaps = find_check_script_parity_gaps(ci_text, commented)
    assert any("BYTE_MAP_PARITY_REQUIRE=1" in g for g in gaps), gaps


def test_doc_guard_rejects_missing_rebuild_or_parity_reference() -> None:
    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    minimal_doc = "Run scripts/check.sh and GEOMETRY_PARITY_REQUIRE=1."
    gaps = find_doc_parity_gaps(ci_text, minimal_doc, "AGENTS.md")
    assert any("scripts/rebuild_wasm.sh" in g for g in gaps), gaps
    assert any("scripts/check_wasm_freshness.py" in g for g in gaps), gaps
    assert any("SPEC_TREE_PARITY_REQUIRE=1" in g for g in gaps), gaps
    assert any("PRODUCT_PARITY_REQUIRE=1" in g for g in gaps), gaps
    assert any("BYTE_MAP_PARITY_REQUIRE=1" in g for g in gaps), gaps
