"""Tests for the test-weakening guard (N-923, #943).

`scripts/agents/check_test_weakening.py` compares two git refs.  Each case
builds a small git repo with a base commit and one head commit (the fixture
diff), so the tests do not depend on the files of this repo.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "agents" / "check_test_weakening.py"

sys.path.insert(0, str(SCRIPT.parent))

import check_test_weakening as guard  # noqa: E402

BASE = {
    "tests/test_a.py": (
        "import pytest\n\n\n"
        "def test_one():\n    assert True\n\n\n"
        "@pytest.mark.skipif(True, reason='platform')\n"
        "def test_two():\n    assert True\n"
    ),
    "tests/test_b.py": "def test_three():\n    assert True\n",
    "port/src/lib.rs": (
        "pub fn add(a: u8, b: u8) -> u8 {\n    a + b\n}\n\n"
        "#[cfg(test)]\nmod tests {\n    use super::*;\n\n"
        "    #[test]\n    fn adds() {\n        assert_eq!(add(1, 2), 3);\n    }\n\n"
        "    #[test]\n    #[should_panic]\n    fn overflows() {\n        add(255, 1);\n    }\n}\n"
    ),
    "src/pkg/mod.py": "def test_not_a_test():\n    pass\n",
}


def git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True,
    ).stdout.strip()


def make_repo(root: Path, head: dict[str, str | None]) -> Path:
    """A repo whose HEAD^1 is BASE and whose HEAD applies `head` (None deletes)."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    for path, text in BASE.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    for path, text in head.items():
        if text is None:
            (root / path).unlink()
        else:
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "-q", "--allow-empty", "-m", "head")
    return root


def findings(root: Path) -> list[guard.Finding]:
    return guard.compare(guard.snapshot("HEAD^1", root), guard.snapshot("HEAD", root))


def test_baseline_counts(tmp_path: Path) -> None:
    snap = guard.snapshot("HEAD", make_repo(tmp_path, {}))
    assert snap.markers["pytest.mark.skipif"] == 1
    assert sum(snap.markers.values()) == 1
    # src/ is not scanned: only tests/ and port/.
    assert snap.tests == {"py::test_one": 1, "py::test_two": 1, "py::test_three": 1, "rs::adds": 1, "rs::overflows": 1}


def test_unchanged_tree_has_no_findings(tmp_path: Path) -> None:
    assert findings(make_repo(tmp_path, {"README.md": "x\n"})) == []


@pytest.mark.parametrize(
    "line",
    ["@pytest.mark.skip(reason='slow')", "@pytest.mark.xfail(strict=False)", "@pytest.mark.skipif(True, reason='x')"],
)
def test_added_decorator_is_a_finding(tmp_path: Path, line: str) -> None:
    text = BASE["tests/test_b.py"].replace("def test_three", f"import pytest\n\n\n{line}\ndef test_three")
    found = findings(make_repo(tmp_path, {"tests/test_b.py": text}))
    assert [f.kind for f in found] == ["marker"]


@pytest.mark.parametrize("call", ["pytest.skip('later')", "pytest.xfail('known')"])
def test_added_call_is_a_finding(tmp_path: Path, call: str) -> None:
    text = "import pytest\n\n\ndef test_three():\n    " + call + "\n"
    found = findings(make_repo(tmp_path, {"tests/test_b.py": text}))
    assert [f.kind for f in found] == ["marker"]
    assert call.split("(")[0] in found[0].message


def test_added_rust_ignore_is_a_finding(tmp_path: Path) -> None:
    text = BASE["port/src/lib.rs"].replace("    #[test]\n    fn adds", "    #[test]\n    #[ignore]\n    fn adds")
    found = findings(make_repo(tmp_path, {"port/src/lib.rs": text}))
    assert [(f.kind, f.message) for f in found] == [("marker", "`#[ignore]` uses went from 0 to 1")]


def test_deleted_python_test_is_a_finding(tmp_path: Path) -> None:
    found = findings(make_repo(tmp_path, {"tests/test_b.py": None}))
    assert [(f.kind, f.message) for f in found] == [("deleted", "test function `test_three` under tests/ is gone")]


def test_deleted_rust_test_is_a_finding(tmp_path: Path) -> None:
    text = BASE["port/src/lib.rs"].replace("    #[test]\n    #[should_panic]\n    fn overflows() {\n        add(255, 1);\n    }\n", "")
    found = findings(make_repo(tmp_path, {"port/src/lib.rs": text}))
    assert [(f.kind, f.message) for f in found] == [("deleted", "test function `overflows` under port/ is gone")]


def test_renamed_test_counts_as_deleted(tmp_path: Path) -> None:
    text = BASE["tests/test_b.py"].replace("test_three", "test_three_renamed")
    found = findings(make_repo(tmp_path, {"tests/test_b.py": text}))
    assert [f.kind for f in found] == ["deleted"]


def test_moving_tests_and_markers_between_files_is_not_a_finding(tmp_path: Path) -> None:
    head = {
        "tests/test_a.py": "def test_one():\n    assert True\n",
        "tests/sub/test_moved.py": (
            "import pytest\n\n\n@pytest.mark.skipif(True, reason='platform')\n"
            "def test_two():\n    assert True\n\n\ndef test_three():\n    assert True\n"
        ),
        "tests/test_b.py": None,
    }
    assert findings(make_repo(tmp_path, head)) == []


def test_removing_a_marker_and_adding_tests_is_not_a_finding(tmp_path: Path) -> None:
    head = {
        "tests/test_a.py": BASE["tests/test_a.py"].replace("@pytest.mark.skipif(True, reason='platform')\n", ""),
        "tests/test_c.py": "def test_four():\n    assert True\n",
    }
    assert findings(make_repo(tmp_path, head)) == []


def test_markers_and_test_names_in_strings_or_comments_do_not_count(tmp_path: Path) -> None:
    text = (
        '"""Docs mention pytest.mark.skip and pytest.skip( here."""\n'
        "FIXTURE = '@pytest.mark.xfail\\ndef test_fake():\\n    pass'\n"
        "# pytest.mark.skipif(True) is how one would skip\n\n\n"
        "def test_three():\n    assert 'pytest.xfail(' in 'pytest.xfail(x)'\n"
    )
    assert findings(make_repo(tmp_path, {"tests/test_b.py": text})) == []
    snap = guard.snapshot("HEAD", tmp_path)
    assert "py::test_fake" not in snap.tests


def test_spaced_marker_and_a_file_that_does_not_parse_still_count() -> None:
    assert guard.count_markers(guard.python_code("@pytest . mark . skip\ndef test_x(): pass\n"), guard.PY_MARKERS) == {
        "pytest.mark.skip": 1}
    broken = "def test_x(:\n    pytest.skip('why')\n"
    assert guard.count_markers(guard.python_code(broken), guard.PY_MARKERS) == {"pytest.skip(": 1}
    assert guard.python_test_names(broken) == ["test_x"]


def test_rust_test_names_skip_other_attributes_and_comments() -> None:
    text = (
        "#[test]\n// why\n#[cfg_attr(miri, ignore = \"slow\")]\npub(crate) fn one() {}\n"
        "#[wasm_bindgen_test]\nasync fn two() {}\n"
        "#[test]\nconst X: u8 = 1;\nfn not_a_test() {}\n"
    )
    assert guard.rust_test_names(text) == ["one", "two"]


def test_parse_pytest_count() -> None:
    assert guard.parse_pytest_count("a.py::t\n\n3458 tests collected in 2.1s\n") == 3458
    assert guard.parse_pytest_count("1 test collected in 0.1s") == 1
    assert guard.parse_pytest_count("12 tests collected, 1 deselected in 0.2s") == 12
    assert guard.parse_pytest_count("no tests collected in 0.0s") == 0
    assert guard.parse_pytest_count("tests/test_a.py::test_one\ntests/test_a.py::test_two\n") == 2
    with pytest.raises(ValueError):
        guard.parse_pytest_count("ERROR collecting tests/test_a.py")


def test_parse_cargo_count() -> None:
    out = "geometry::tests::adds: test\ngeometry::tests::overflows: test\nlib.rs - add (line 3): test\n\n3 tests, 0 benchmarks\n"
    assert guard.parse_cargo_count(out) == 3


def test_compare_collected_flags_only_a_drop() -> None:
    assert guard.compare_collected({"pytest": 10, "cargo": 5}, {"pytest": 11, "cargo": 5}) == []
    found = guard.compare_collected({"pytest": 10, "cargo": 5}, {"pytest": 9, "cargo": 5})
    assert [(f.kind, f.message) for f in found] == [("collected", "pytest collected count went from 10 to 9")]


def test_cli_exit_codes_and_owner_approved_label(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_repo(tmp_path / "repo", {"tests/test_b.py": None})
    assert guard.main(["--repo", str(root)]) == 1
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("base ")
    assert "py=3 rs=2" in out.splitlines()[0]
    assert "deleted: test function `test_three`" in out

    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"labels": [{"name": "owner-approved"}]}}), encoding="utf-8")
    assert guard.main(["--repo", str(root), "--event", str(event), "--github-annotations"]) == 0
    out = capsys.readouterr().out
    assert "::error title=test weakening (deleted)::" in out
    assert "owner-approved" in out

    other = tmp_path / "other.json"
    other.write_text(json.dumps({"pull_request": {"labels": [{"name": "process"}]}}), encoding="utf-8")
    assert guard.main(["--repo", str(root), "--event", str(other)]) == 1


def test_cli_bad_ref_is_a_usage_error(tmp_path: Path) -> None:
    root = make_repo(tmp_path, {})
    assert guard.main(["--repo", str(root), "--base", "no-such-ref"]) == 2


def test_collect_counts_pytest_in_a_worktree(tmp_path: Path) -> None:
    root = make_repo(tmp_path / "repo", {"tests/test_b.py": None})
    base, head = guard.collect("HEAD^1", root), guard.collect("HEAD", root)
    # The mini repo has port/src/lib.rs but no Cargo.toml, so only pytest runs.
    assert base == {"pytest": 3} and head == {"pytest": 2}
    assert [f.kind for f in guard.compare_collected(base, head)] == ["collected"]
    assert git(root, "worktree", "list").count("\n") == 0
