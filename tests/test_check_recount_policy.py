"""Recount policy gate (N-702, #917; owner decision N-701, #916, option (b)).

`scripts/agents/check_recount_policy.py` fails on any `docs/evidence/*.md`
whose name contains "recount" and is not in `docs/agents/recount-baseline.txt`.
`test_repo_passes` is the gate on the repo's own notes; the other tests run
on synthetic trees.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_recount_policy.py"
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import check_recount_policy as crp  # noqa: E402

FIRST = "2026-12-13-dyn-488-dyn480-recount.md"


def tree(tmp_path: Path, notes: list[str], baseline: list[str]) -> tuple[Path, Path]:
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    for name in notes:
        (evidence / name).write_text("# note\n", encoding="utf-8")
    base = tmp_path / "baseline.txt"
    base.write_text("# header\n\n" + "".join(f"{n}\n" for n in baseline), encoding="utf-8")
    return evidence, base


def test_repo_passes() -> None:
    assert crp.check() == []


def test_baseline_is_exactly_the_committed_recount_notes() -> None:
    allowed = crp.read_baseline(crp.BASELINE)
    assert allowed == sorted(allowed)
    assert allowed == crp.recount_notes(crp.EVIDENCE)


def test_target() -> None:
    assert crp.target(FIRST) == "dyn480"
    assert crp.target("2026-12-12-dyn-167-dyn128p2-recount.md") == "dyn128"
    assert crp.target("2026-12-13-dyn-804-n630-display-recount.md") == "n630"
    assert crp.target("recount-notes.md") is None


def test_synthetic_second_recount_fails(tmp_path: Path) -> None:
    second = "2026-12-16-dyn-806-dyn480-recount.md"
    evidence, base = tree(tmp_path, [FIRST, second], [FIRST])
    findings = crp.check(evidence, base)
    assert [f.name for f in findings] == [second]
    assert "second recount of dyn480" in findings[0].message
    assert FIRST in findings[0].message


def test_first_recount_also_fails(tmp_path: Path) -> None:
    """Option (b): no new recount note at all, not only a second one."""
    new = "2026-12-16-dyn-806-dyn700-Recount-independent.md"
    evidence, base = tree(tmp_path, [FIRST, new], [FIRST])
    findings = crp.check(evidence, base)
    assert [f.name for f in findings] == [new]
    assert "a new recount note" in findings[0].message


def test_backdated_recount_fails(tmp_path: Path) -> None:
    new = "2026-12-12-dyn-100-dyn99-recount.md"
    evidence, base = tree(tmp_path, [FIRST, new], [FIRST])
    assert [f.name for f in crp.check(evidence, base)] == [new]


def test_other_notes_and_files_pass(tmp_path: Path) -> None:
    evidence, base = tree(
        tmp_path, [FIRST, "2026-12-16-dyn-806-trim-curve.md"], [FIRST]
    )
    (evidence / "dyn-806-recount.csv").write_text("a\n", encoding="utf-8")
    assert crp.check(evidence, base) == []


def test_stale_and_duplicate_baseline_fail(tmp_path: Path) -> None:
    gone = "2026-12-12-dyn-1-dyn0-recount.md"
    evidence, base = tree(tmp_path, [FIRST], [FIRST, FIRST, gone])
    messages = [f.message for f in crp.check(evidence, base)]
    assert any("duplicate" in m for m in messages)
    assert any("missing" in m for m in messages)


def test_cli_exit_codes(tmp_path: Path) -> None:
    evidence, base = tree(tmp_path, [FIRST], [FIRST])

    def run(*args: str) -> int:
        cmd = [sys.executable, str(SCRIPT), "--check", *args]
        return subprocess.run(cmd, capture_output=True, text=True).returncode

    assert run("--evidence", str(evidence), "--baseline", str(base)) == 0
    (evidence / "2026-12-16-dyn-806-dyn480-recount.md").write_text("", encoding="utf-8")
    assert run("--evidence", str(evidence), "--baseline", str(base)) == 1
    assert run("--evidence", str(tmp_path / "nope"), "--baseline", str(base)) == 2
