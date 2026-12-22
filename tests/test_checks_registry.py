"""The --check registry (scripts/triage/checks.toml, N-934) stays complete.

Every script under scripts/triage/ that accepts --check must have an entry,
every entry must name a script that exists, and scripts/check.sh must take
its evidence checks from the registry instead of a hand list.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "checks_registry", ROOT / "scripts" / "triage" / "checks_registry.py"
)
assert _spec and _spec.loader
cr = importlib.util.module_from_spec(_spec)
sys.modules["checks_registry"] = cr
_spec.loader.exec_module(cr)


def test_every_check_script_is_registered() -> None:
    registered = {e.script for e in cr.load()}
    missing = [s for s in cr.scripts_with_check() if s not in registered]
    assert not missing, (
        "scripts accept --check but have no entry in scripts/triage/checks.toml "
        "(probe them: python scripts/triage/checks_registry.py probe --only ...):\n"
        + "\n".join(missing)
    )


def test_entries_are_well_formed() -> None:
    raw = tomllib.loads(cr.REGISTRY.read_text(encoding="utf-8"))["check"]
    scripts = [row["script"] for row in raw]
    assert len(scripts) == len(set(scripts)), "duplicate script entries"
    for row in raw:
        assert set(row) <= {
            "script", "args", "corpus_free", "seconds", "status", "note", "rewrites"
        }
        assert (ROOT / row["script"]).is_file(), row["script"]
        assert isinstance(row["args"], list) and all(isinstance(a, str) for a in row["args"])
        assert isinstance(row["corpus_free"], bool)
        assert isinstance(row["seconds"], (int, float)) and row["seconds"] >= 0
        assert row["status"] in cr.STATUSES and row["status"] != "unprobed", row
        if row["status"] != "green":
            assert row.get("note"), f"{row['script']}: a non-green entry needs a note"
        if "rewrites" in row:
            assert (ROOT / row["rewrites"]).is_file(), row["rewrites"]


def test_an_entry_that_rewrites_a_committed_file_is_never_gated() -> None:
    entry = cr.Entry(
        script="scripts/triage/x.py",
        corpus_free=True,
        status="green",
        rewrites="docs/evidence/data/x.csv",
    )
    assert not entry.gated


def test_registry_file_is_canonical() -> None:
    """checks.toml is what dump() writes, so a probe rewrite is a clean diff."""
    assert cr.dump(cr.load()) == cr.REGISTRY.read_text(encoding="utf-8")


def test_check_sh_runs_the_registry() -> None:
    text = (ROOT / "scripts" / "check.sh").read_text(encoding="utf-8")
    assert "scripts/triage/checks_registry.py run" in text
    hand = re.findall(r"^\s*\"\$PY\" (scripts/triage/\S+)", text, flags=re.M)
    hand = [s for s in hand if s != "scripts/triage/checks_registry.py"]
    assert not hand, "add evidence checks to scripts/triage/checks.toml, not check.sh"


def _workflow(name: str) -> list[str]:
    """The lines of a workflow, without comments."""
    text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if not line.lstrip().startswith("#")]


def test_nightly_workflow_runs_the_registry() -> None:
    lines = _workflow("evidence-nightly.yml")
    assert "schedule:" in lines
    assert any("scripts/triage/checks_registry.py run --report" in line for line in lines)


def test_ci_runs_the_registry() -> None:
    assert any("scripts/triage/checks_registry.py run" in line for line in _workflow("ci.yml"))


def test_run_reports_each_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    good, bad = tmp_path / "good.py", tmp_path / "bad.py"
    good.write_text("print('fine')\n", encoding="utf-8")
    bad.write_text("print('row 3 of `x.csv` differs')\nraise SystemExit(1)\n", encoding="utf-8")
    entries = [cr.Entry(str(p), corpus_free=True, status="green") for p in (good, bad)]
    monkeypatch.setattr(cr, "load", lambda: entries)
    out = tmp_path / "report.md"

    assert cr.main(["run", "--jobs", "1", "--report", str(out)]) == 1
    assert out.read_text(encoding="utf-8") == (
        "1 registry failure(s) in 2 checks:\n\n"
        f"- `{bad} --check`: `exit 1: row 3 of 'x.csv' differs`\n"
    )

    entries.pop()
    assert cr.main(["run", "--jobs", "1", "--report", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == "All 1 registry checks passed.\n"


def test_report_keeps_each_line_short() -> None:
    text = cr.report(2, {"tracked files changed during the run": " M docs/a.csv" * 1000})
    assert len(text.splitlines()[-1]) < 300


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ('p.add_argument("--check", action="store_true")\n', True),
        ('p.add_argument(\n    "--check",\n    action="store_true",\n)\n', True),
        ('import sys\nif sys.argv[1] == "--check":\n    pass\n', True),
        ('import sys\nif sys.argv[1] not in ("--build", "--check"):\n    pass\n', True),
        ('import sys\nCHECK = "--check" in sys.argv\n', True),
        ('def main(a):\n    return a\nmain(["--check"])\n', False),
        ('"""Run with --check to verify."""\n', False),
        ('p.add_argument("--check-csv", action="store_true")\n', False),
    ],
)
def test_accepts_check(tmp_path: Path, source: str, expected: bool) -> None:
    path = tmp_path / "script.py"
    path.write_text(source, encoding="utf-8")
    assert cr.accepts_check(path) is expected
