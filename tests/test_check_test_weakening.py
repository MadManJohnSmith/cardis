"""Tests for the test-weakening guard (N-923, #943).

`scripts/agents/check_test_weakening.py` compares two git refs.  Each case
builds a small git repo with a base commit and one head commit (the fixture
diff), so the tests do not depend on the files of this repo.
"""

from __future__ import annotations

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


def test_cli_exit_code_and_annotations(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make_repo(tmp_path / "repo", {"tests/test_b.py": None})
    assert guard.main(["--repo", str(root)]) == 1
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("base ")
    assert "py=3 rs=2" in out.splitlines()[0]
    assert "deleted: test function `test_three`" in out

    assert guard.main(["--repo", str(root), "--github-annotations"]) == 1
    assert "::warning title=test weakening (deleted)::" in capsys.readouterr().out
    assert guard.main(["--repo", str(root), "--report-only"]) == 0
    assert "1 finding(s)" in capsys.readouterr().out
    assert guard.main(["--repo", str(root), "--base", "no-such-ref", "--report-only"]) == 2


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


JS_BASE = {
    **BASE,
    "tests/test_viewer_quality.mjs": (
        'import test from "node:test";\n'
        'import assert from "node:assert/strict";\n\n'
        'test("a complete export shows no badge", () => {\n'
        '  assert.ok(!/[a-z]+-[a-z]+/.test("ok"));\n'
        "});\n\n"
        'test("estimated seams show a badge", () => {\n'
        "  assert.equal(1, 1);\n"
        "});\n"
    ),
    "tests/test_assembly_ui.mjs": (
        "function test(name, fn) {\n  fn();\n}\n\n"
        'test("renders canonical badges", () => {\n  if (1 !== 1) throw new Error("bad");\n});\n'
    ),
    "tests/test_viewer_cadviews.mjs": (
        'import assert from "node:assert/strict";\n'
        "assert.equal(2 + 2, 4);\n"
    ),
}


def make_js_repo(root: Path, head: dict[str, str | None]) -> Path:
    """A repo whose HEAD^1 is JS_BASE and whose HEAD applies `head` (None deletes)."""
    root.mkdir(parents=True, exist_ok=True)
    git(root, "init", "-q")
    for path, text in JS_BASE.items():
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


def test_js_baseline_counts(tmp_path: Path) -> None:
    snap = guard.snapshot("HEAD", make_js_repo(tmp_path, {}))
    js_tests = {k: v for k, v in snap.tests.items() if k.startswith("js::")}
    assert js_tests == {
        "js::a complete export shows no badge": 1,
        "js::estimated seams show a badge": 1,
        "js::renders canonical badges": 1,
        "js::tests/test_viewer_cadviews.mjs": 1,
    }
    for marker in guard.JS_MARKERS:
        assert snap.markers[marker] == 0


def test_deleted_mjs_file_is_a_finding(tmp_path: Path) -> None:
    found = findings(make_js_repo(tmp_path, {"tests/test_viewer_quality.mjs": None}))
    assert [(f.kind, f.message) for f in found] == [
        ("deleted", "test function `a complete export shows no badge` under tests/ is gone"),
        ("deleted", "test function `estimated seams show a badge` under tests/ is gone"),
    ]


def test_deleted_top_level_mjs_script_is_a_finding(tmp_path: Path) -> None:
    found = findings(make_js_repo(tmp_path, {"tests/test_viewer_cadviews.mjs": None}))
    assert [(f.kind, f.message) for f in found] == [
        ("deleted", "test function `tests/test_viewer_cadviews.mjs` under tests/ is gone"),
    ]


def test_deleted_single_js_test_case_is_a_finding(tmp_path: Path) -> None:
    text = (
        'import test from "node:test";\n\n'
        'test("a complete export shows no badge", () => {});\n'
    )
    found = findings(make_js_repo(tmp_path, {"tests/test_viewer_quality.mjs": text}))
    assert [(f.kind, f.message) for f in found] == [
        ("deleted", "test function `estimated seams show a badge` under tests/ is gone"),
    ]


def test_moving_js_test_between_files_is_not_a_finding(tmp_path: Path) -> None:
    head = {
        "tests/test_viewer_quality.mjs": 'import test from "node:test";\ntest("a complete export shows no badge", () => {});\n',
        "tests/test_viewer_moved.mjs": 'import test from "node:test";\ntest("estimated seams show a badge", () => {});\n',
    }
    assert findings(make_js_repo(tmp_path, head)) == []


def test_changing_js_test_to_test_skip_reports_deleted_and_marker(tmp_path: Path) -> None:
    text = JS_BASE["tests/test_viewer_quality.mjs"].replace(
        'test("estimated seams show a badge"',
        'test.skip("estimated seams show a badge"',
    )
    found = findings(make_js_repo(tmp_path, {"tests/test_viewer_quality.mjs": text}))
    assert [f.kind for f in found] == ["marker", "deleted"]
    assert "`test.skip(`" in found[0].message
    assert "`estimated seams show a badge` under tests/" in found[1].message


@pytest.mark.parametrize(
    ("snippet", "expected_marker"),
    [
        ('test.skip("x", () => {});', "test.skip("),
        ('test.todo("x", () => {});', "test.todo("),
        ('test.only("x", () => {});', "test.only("),
        ('it.skip("x", () => {});', "it.skip("),
        ('it.todo("x", () => {});', "it.todo("),
        ('it.only("x", () => {});', "it.only("),
        ('describe.skip("x", () => {});', "describe.skip("),
        ('describe.todo("x", () => {});', "describe.todo("),
        ('describe.only("x", () => {});', "describe.only("),
        ('test("x", (t) => { t.skip("why"); });', "t.skip("),
        ('test("x", (t) => { t.todo("later"); });', "t.todo("),
        ('test("x", { skip: true }, () => {});', "{ skip: true }"),
        ('test("x", { timeout: 500, todo: true }, () => {});', "{ todo: true }"),
    ],
)
def test_added_js_marker_is_a_finding(tmp_path: Path, snippet: str, expected_marker: str) -> None:
    text = JS_BASE["tests/test_viewer_quality.mjs"] + "\n" + snippet + "\n"
    found = findings(make_js_repo(tmp_path, {"tests/test_viewer_quality.mjs": text}))
    assert [f.kind for f in found] == ["marker"]
    assert f"`{expected_marker}`" in found[0].message


def test_js_markers_and_tests_in_comments_strings_and_regexes_do_not_count(tmp_path: Path) -> None:
    extra = (
        '// test.skip("commented", () => {}); t.skip("no"); { skip: true }\n'
        '/* test.todo("block", () => {}); describe.only("block", () => {});\n'
        '   test("fake block test", () => {}); { todo: true } */\n'
        'const s1 = "test.skip(\'a\', () => {}) test(\'fake double\', () => {}) { skip: true }";\n'
        "const s2 = 'it.only(\"b\", () => {}) test(\"fake single\", () => {}) { todo: true }';\n"
        'const s3 = `t.todo("tmpl") test("fake tmpl", () => {}) ${"describe.skip("}`;\n'
        'const rx = /href="test.skip(" foo\\/bar/;\n'
    )
    text = JS_BASE["tests/test_viewer_quality.mjs"] + "\n" + extra
    root = make_js_repo(tmp_path, {"tests/test_viewer_quality.mjs": text})
    assert findings(root) == []
    snap = guard.snapshot("HEAD", root)
    for fake in ("fake block test", "fake double", "fake single", "fake tmpl"):
        assert f"js::{fake}" not in snap.tests


def test_parse_node_tap_count() -> None:
    out = "TAP version 13\n# tests 999\nok 1 - a\n1..21\n# tests 21\n# suites 0\n# pass 21\n# fail 0\n# skipped 0\n# todo 0\n"
    assert guard.parse_node_tap_count(out) == 21
    assert guard.parse_node_tap_count("1..4\n# tests 4\n# skipped 2\n# todo 1\n") == 1
    assert guard.parse_node_tap_count("1..0\n# tests 0\n# skipped 0\n# todo 0\n") == 0
    with pytest.raises(ValueError):
        guard.parse_node_tap_count("not tap output\n")


def test_collect_counts_node_in_a_worktree(tmp_path: Path) -> None:
    root = make_js_repo(tmp_path / "repo_del", {"tests/test_viewer_quality.mjs": None})
    base, head = guard.collect("HEAD^1", root), guard.collect("HEAD", root)
    assert base == {"pytest": 3, "node": 4}
    assert head == {"pytest": 3, "node": 2}
    assert [(f.kind, f.message) for f in guard.compare_collected(base, head)] == [
        ("collected", "node collected count went from 4 to 2"),
    ]
    assert git(root, "worktree", "list").count("\n") == 0

    skipped_text = JS_BASE["tests/test_viewer_quality.mjs"].replace(
        'test("estimated seams show a badge", () => {\n  assert.equal(1, 1);\n});',
        'test("estimated seams show a badge", (t) => {\n  t.skip("runtime skip");\n});',
    )
    root_skip = make_js_repo(tmp_path / "repo_skip", {"tests/test_viewer_quality.mjs": skipped_text})
    base_s, head_s = guard.collect("HEAD^1", root_skip), guard.collect("HEAD", root_skip)
    assert base_s["node"] == 4 and head_s["node"] == 3
    assert [(f.kind, f.message) for f in guard.compare_collected(base_s, head_s)] == [
        ("collected", "node collected count went from 4 to 3"),
    ]
    assert git(root_skip, "worktree", "list").count("\n") == 0


def test_describe_includes_js_and_node_counts(tmp_path: Path) -> None:
    snap = guard.snapshot("HEAD", make_js_repo(tmp_path, {}))
    line = guard.describe("base abc123", snap, {"cargo": 5, "node": 21, "pytest": 10})
    assert "py=3 rs=2 js=4" in line
    assert "test.skip(=0" in line
    assert "collected cargo=5, node=21, pytest=10" in line



def test_a_suite_that_disappears_is_a_drop() -> None:
    found = guard.compare_collected({"pytest": 10, "node": 4}, {"pytest": 10})
    assert [(f.kind, f.message) for f in found] == [("collected", "node collected count went from 4 to 0")]


def test_a_non_ascii_test_file_is_still_read(tmp_path: Path) -> None:
    head = {"tests/test_se\u00f1al.py": "import pytest\n\n\n@pytest.mark.skip\ndef test_new():\n    pass\n"}
    assert [f.kind for f in findings(make_repo(tmp_path, head))] == ["marker"]
