"""Tests for the A/B file guard (N-941, #953)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "agents"))
import check_ab_file as guard  # noqa: E402

HEADER = "sha256,base_status,head_status,change\n"
SAME = HEADER + "abc,pass,pass,same\n"
LOST = HEADER + "abc,pass,pass,same\ndef,pass,fail,lost\n"


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def commit(root: Path, files: dict[str, str]) -> str:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "step")
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def check(tmp_path: Path):
    """Run the guard on a PR: one code commit, then one with the ``ab`` files.

    ``ab`` maps a file name to its text; ``{base}`` and ``{head}`` in a name
    are the merge base and the code commit.
    """

    def _check(
        ab: dict[str, str],
        *,
        source: str = "src/catpart/geometry/x.py",
        main_moves: bool = False,
    ) -> int:
        root = tmp_path / "repo"
        root.mkdir()
        git(root, "init", "-q")
        base = target = commit(root, {source: "X = 1\n"})
        if main_moves:
            target = commit(root, {"src/catpart/geometry/other.py": "Y = 1\n"})
            git(root, "checkout", "-q", "--detach", base)
        head = commit(root, {source: "X = 2\n"})
        if ab:
            names = {name.format(base=base[:7], head=head[:7]): text for name, text in ab.items()}
            head = commit(root, {f"docs/evidence/data/{n}": text for n, text in names.items()})
        return guard.main(["--repo", str(root), "--base", target, "--head", head])

    return _check


def test_other_sources_need_no_ab_file(check) -> None:
    assert check({}, source="src/catpart/cli.py") == 0


@pytest.mark.parametrize(
    "source",
    ["src/catpart/geometry/x.py", "src/catpart/brep/a/b.py", "scripts/triage/exact_step_emitter.py"],
)
def test_metric_sources_need_one(check, source) -> None:
    assert check({}, source=source) == 1


def test_a_result_with_no_losses_passes(check) -> None:
    # Sample tables share the prefix and are not results.
    assert check({"ab-{base}-{head}-dyn126.csv": SAME, "ab-n429-parts.csv": "sha256\nabc\n"}) == 0


def test_the_merge_base_is_used_when_main_has_moved(check) -> None:
    assert check({"ab-{base}-{head}-dyn126.csv": SAME}, main_moves=True) == 0


@pytest.mark.parametrize(
    "name", ["ab-0000000-{head}-x.csv", "ab-{base}-0000000-x.csv", "ab-{base}-{base}-x.csv"]
)
def test_a_result_of_other_commits_does_not_count(check, name) -> None:
    assert check({name: SAME}) == 1


@pytest.mark.parametrize(
    "text", [LOST, HEADER + "abc,pass,,missing\n", "", HEADER, "sha256,base_status\nabc,pass\n"]
)
def test_a_bad_result_fails_even_next_to_a_good_one(check, text) -> None:
    assert check({"ab-{base}-{head}-a.csv": SAME, "ab-{base}-{head}-b.csv": text}) == 1


SAMPLE = "docs/evidence/data/ab-samples/s2.csv"
BOTH = HEADER + "abc,pass,pass,same\ndef,pass,pass,same\n"


def sampled_pr(root: Path, name: str, text: str, *, shrink: bool = False, late: bool = False) -> int:
    """A PR whose A/B file is ``name``, over a base that commits the sample ``s2``."""
    root.mkdir()
    git(root, "init", "-q")
    source = "src/catpart/geometry/x.py"
    base = commit(root, {source: "X = 1\n", SAMPLE: "sha256,local_path\nabc,a\ndef,b\n"})
    measured = commit(root, {source: "X = 2\n"})
    added = {f"docs/evidence/data/ab-{base[:7]}-{measured[:7]}-{name}.csv": text}
    if shrink:
        added[SAMPLE] = "sha256,local_path\nabc,a\n"
    if late:
        added[source] = "X = 3\n"
    head = commit(root, added)
    return guard.main(["--repo", str(root), "--base", base, "--head", head])


@pytest.mark.parametrize("shrink", [False, True])
def test_a_part_of_a_named_sample_is_not_that_sample(tmp_path, capsys, shrink) -> None:
    # The sample is read from the base, so the PR cannot shrink it to fit.
    assert sampled_pr(tmp_path / "r", "s2", SAME, shrink=shrink) == 1
    assert "no row for 1 of them" in capsys.readouterr().out


@pytest.mark.parametrize("name, text", [("s2", BOTH), ("s2-present", SAME)])
def test_a_whole_sample_or_another_name_passes(tmp_path, name, text) -> None:
    assert sampled_pr(tmp_path / "r", name, text) == 0


@pytest.mark.parametrize("late", [False, True])
def test_metric_code_changed_after_the_run_is_warned_about(tmp_path, capsys, late) -> None:
    assert sampled_pr(tmp_path / "r", "s2", BOTH, late=late) == 0
    assert ("changed after the measured commit" in capsys.readouterr().out) is late
