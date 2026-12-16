"""Tests for scripts/agents/preflight.py, the issue preflight (N-905, #937).

No network: ``gh api`` is replaced by ``RecordedGitHub``, which answers from
the JSON under ``tests/fixtures/preflight/``. Those files are real responses
recorded on 2026-12-13 (``gh api repos/MadManJohnSmith/catpart-parser/<path>``),
trimmed to the fields the script reads; a file is named after its endpoint
(``issues/937/dependencies/blocked_by`` -> ``issues-937-dependencies-blocked_by.json``).
``issues-944-comments.json`` holds a real ``/release`` that a safety filter
rewrote to ``·/·r·elease``, which must not end the claim.

Line checks run on a synthetic two-commit git repo built in ``tmp_path``.
"""

from __future__ import annotations

import copy
import importlib.util
import io
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "agents" / "preflight.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "preflight"
REPO = "MadManJohnSmith/catpart-parser"
CLAIM_JQ = ".[] | {id, created_at, author_association, body} | @json"

# Inside the live claims recorded on #937 (until 2026-12-14T04:21:35Z)
# and #944 (until 2026-12-14T03:39:43Z).
NOW = datetime(2026, 12, 13, 21, 0, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 14, 5, 0, 0, tzinfo=UTC)


def _load():
    spec = importlib.util.spec_from_file_location("agent_preflight", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["agent_preflight"] = module
    spec.loader.exec_module(module)
    return module


preflight = _load()


class RecordedGitHub:
    """A fake ``gh api`` that answers from the recorded fixtures."""

    def __init__(self, overrides: dict[str, object] | None = None):
        self.overrides = overrides or {}
        self.calls: list[list[str]] = []

    def load(self, name: str):
        if name in self.overrides:
            return copy.deepcopy(self.overrides[name])
        path = FIXTURES / f"{name}.json"
        if not path.exists():
            raise preflight.claim.GhError(f"HTTP 404: no fixture {name}")
        return json.loads(path.read_text(encoding="utf-8"))

    def __call__(self, argv):
        argv = list(argv)
        self.calls.append(argv)
        assert argv[0] == "api"
        args = [a for a in argv[1:] if a != "--paginate"]
        jq = None
        if "--jq" in args:
            index = args.index("--jq")
            jq = args[index + 1]
            del args[index : index + 2]
        assert len(args) == 1, argv  # GET only: the preflight never writes
        prefix = f"repos/{REPO}/"
        assert args[0].startswith(prefix), argv
        data = self.load(args[0][len(prefix) :].split("?")[0].replace("/", "-"))
        if jq is None:
            return json.dumps(data)
        if jq == preflight.LIST_JQ:
            return "".join(json.dumps(item) + "\n" for item in data)
        if jq == CLAIM_JQ:
            keys = ("id", "created_at", "author_association", "body")
            return "".join(json.dumps({k: item.get(k) for k in keys}) + "\n" for item in data)
        raise AssertionError(f"unexpected jq filter {jq!r}")


def fixture(name: str):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=True
    ).stdout.strip()


MOD_V1 = """\
def stay():
    return 1


def drift():
    return 2


def near():
    return 3


def gone():
    return 4


class Box:
    def inner(self):
        return 5


LIMIT = 6
"""

# Commit 2: 13 comment lines above drift (so drift, near and Box.inner all
# move +13 or more), gone deleted; stay keeps its line.
MOD_V2 = """\
def stay():
    return 1

# a
# b
# c
# d
# e
# f
# g
# h
# i
# j
# k
# l
# m

def drift():
    return 2


def near():
    return 3


class Box:
    def inner(self):
        return 5


LIMIT = 6
"""

LIB_RS = """\
pub(crate) fn walk(x: u32) -> u32 {
    x
}

pub struct Guard;

impl Guard {
    pub const fn admit(&self) -> bool {
        true
    }
}
"""


@pytest.fixture()
def two_commits(tmp_path: Path):
    """A git repo with two commits: (path, first commit, second commit)."""
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    (repo / "pkg" / "mod.py").write_text(MOD_V1)
    (repo / "pkg" / "old.py").write_text("def kept():\n    pass\n")
    (repo / "lib.rs").write_text(LIB_RS)
    (repo / "notes.md").write_text("# Section\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "one")
    first = git(repo, "rev-parse", "HEAD")
    (repo / "pkg" / "mod.py").write_text(MOD_V2)
    git(repo, "rm", "-q", "pkg/old.py")
    git(repo, "commit", "-q", "-am", "two")
    second = git(repo, "rev-parse", "HEAD")
    return repo, first, second


def run(argv, gh=None, now=NOW):
    out, err = io.StringIO(), io.StringIO()
    code = preflight.main(argv, runner=gh or RecordedGitHub(), now=now, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def with_body(body: str, issue: int = 937) -> RecordedGitHub:
    raw = fixture(f"issues-{issue}")
    raw["body"] = body
    return RecordedGitHub({f"issues-{issue}": raw})


def repo_args(two_commits) -> list[str]:
    repo, first, second = two_commits
    return ["--repo-dir", str(repo), "--pin", first, "--head", second]


# --- the moved-function case on a synthetic two-commit repo ------------------


def test_moved_function_is_detected_in_a_two_commit_repo(two_commits):
    body = (
        "- Context: `pkg/mod.py::stay` (L1), `pkg/mod.py::drift` (L5) and "
        "`mod.py::near`, L9 (bare name), `pkg/mod.py::Box.inner` (L18), `lib.rs::walk`."
    )
    code, out, _ = run(
        ["937", "--agent", "claude-N-905", *repo_args(two_commits)], gh=with_body(body)
    )
    assert code == 0, out  # a move only warns
    assert "MOVED      pkg/mod.py::drift: cited L5, pin L5, HEAD L18 (+13)" in out
    assert "OK         pkg/mod.py::stay: cited L1, pin L1, HEAD L1 (+0)" in out
    assert "MOVED      mod.py::near: cited L9, pin L9, HEAD L22 (+13)" in out  # bare file name
    assert "MOVED      pkg/mod.py::Box.inner: cited L18, pin L18, HEAD L27 (+9)" in out
    assert "lib.rs::walk: cited -, pin L1, HEAD L1 (+0)" in out
    assert "warning: pkg/mod.py::drift moved" in out
    assert "verdict: clear to start" in out


def test_check_citations_compares_pin_with_head(two_commits):
    repo, first, second = two_commits
    cites = preflight.parse_citations("`pkg/mod.py::stay` (L1) `pkg/mod.py::drift` (L5)")
    preflight.check_citations(cites, repo, first, second)
    stay, drift = cites
    assert (stay.pin_line, stay.head_line, stay.status) == (1, 1, "ok")
    assert (drift.pin_line, drift.head_line, drift.status) == (5, 18, "moved")


def test_small_drift_is_ok(tmp_path: Path):
    repo = tmp_path / "r"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@example.invalid")
    git(repo, "config", "user.name", "t")
    (repo / "a.py").write_text("def f():\n    pass\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "one")
    first = git(repo, "rev-parse", "HEAD")
    (repo / "a.py").write_text("# 1\n# 2\n# 3\n# 4\n# 5\ndef f():\n    pass\n")
    git(repo, "commit", "-q", "-am", "two")
    cites = preflight.parse_citations("`a.py::f` (L1)")
    preflight.check_citations(cites, repo, first, "HEAD")
    assert (cites[0].head_line, cites[0].status) == (6, "ok")  # +5 is not "more than 5"


def test_vanished_function_exits_1(two_commits):
    body = "`pkg/mod.py::gone` (L13) and `pkg/old.py::kept` and `pkg/mod.py::never`"
    code, out, _ = run(
        ["937", "--agent", "claude-N-905", *repo_args(two_commits)], gh=with_body(body)
    )
    assert code == 1
    assert "VANISHED   pkg/mod.py::gone: cited L13, pin L13, HEAD -; not defined at HEAD" in out
    assert "VANISHED   pkg/old.py::kept: cited -, pin L1, HEAD -; file gone at HEAD" in out
    assert "pkg/mod.py::never: cited -, pin -, HEAD -; not defined at HEAD; not defined at the pin" in out
    assert "verdict: STOP (pkg/mod.py::gone no longer exists (not defined at HEAD)" in out


def test_unresolved_path_and_non_code_file_only_warn(two_commits):
    code, out, _ = run(
        ["937", "--agent", "claude-N-905", *repo_args(two_commits)],
        gh=with_body("`nowhere/x.py::f` (L3) and `notes.md::Section`"),
    )
    assert code == 0
    assert "UNCHECKED  notes.md::Section: cited -, pin -, HEAD -; no definition grammar" in out
    assert "UNRESOLVED nowhere/x.py::f" in out
    assert "warning: nowhere/x.py::f unresolved" in out


# --- parsing ------------------------------------------------------------------


def test_citations_in_a_recorded_issue_body():
    body = fixture("issues-898")["body"]
    cites = preflight.parse_citations(body)
    assert [(c.ref, c.cited_line) for c in cites] == [
        ("src/catpart/geometry/export.py::_display_fallback", 1094)
    ]
    assert preflight.pin_from_body(body) == "680a5631"


def test_placeholder_citation_is_not_a_function():
    # #937's own body says `path::function`, which names no file.
    assert preflight.parse_citations(fixture("issues-937")["body"]) == []


def test_citation_forms():
    body = (
        "(`src/a.py::quality_block`, L341) then `src/b.py::_score` (L337) "
        "and `x.rs::detect_kind` (L256), `src/a.py::quality_block` again, `c.js::f`"
    )
    assert [(c.ref, c.cited_line) for c in preflight.parse_citations(body)] == [
        ("src/a.py::quality_block", 341),
        ("src/b.py::_score", 337),
        ("x.rs::detect_kind", 256),
        ("c.js::f", None),
    ]


def test_definitions_across_languages():
    assert preflight.definition_lines(LIB_RS, "lib.rs", "walk") == [1]
    assert preflight.definition_lines(LIB_RS, "lib.rs", "Guard") == [5]
    assert preflight.definition_lines(LIB_RS, "lib.rs", "admit") == [8]
    js = "export function buildDisplayCarriers(a) {\n}\nconst helper = () => 1;\n"
    js += "class V {\n  async draw(x) {\n  }\n}\n"
    assert preflight.definition_lines(js, "v.js", "buildDisplayCarriers") == [1]
    assert preflight.definition_lines(js, "v.js", "helper") == [3]
    assert preflight.definition_lines(js, "v.js", "V.draw") == [5]
    assert preflight.definition_lines(MOD_V1, "m.py", "LIMIT") == [22]
    assert preflight.definition_lines("x = stay()\nstay()\n", "m.py", "stay") == []  # calls are not definitions


def test_cites_issue():
    assert preflight.cites_issue("Closes #937", 937)
    assert preflight.cites_issue("see https://github.com/o/r/issues/937.", 937)
    assert not preflight.cites_issue("Closes #9370 and #93", 937)
    assert not preflight.cites_issue("o/r#937x", 937)


# --- recorded API responses ---------------------------------------------------


def test_recorded_937_is_clear_for_its_holder(two_commits):
    gh = RecordedGitHub()
    code, out, _ = run(["937", "--agent", "claude-N-905", *repo_args(two_commits)], gh=gh)
    assert code == 0, out
    assert "state: open; labels: ready-for-agent, process, claimed" in out
    assert "blockers: none open (2 closed)" in out
    assert "claim: agent=claude-N-905 until=2026-12-14T04:21:35Z (yours)" in out
    assert "diff check skipped" in out  # #937 has no agent-spec block
    assert "open PRs: none" in out
    assert not any("/files" in a for call in gh.calls for a in call)
    assert "verdict: clear to start" in out


def test_live_claim_of_another_agent_exits_1(two_commits):
    code, out, _ = run(["937", "--agent", "claude-N-999", *repo_args(two_commits)])
    assert code == 1
    assert "verdict: STOP (claimed by agent=claude-N-905 until=2026-12-14T04:21:35Z)" in out
    code, out, _ = run(["937", *repo_args(two_commits)])  # no --agent: any live claim stops
    assert code == 1


def test_filtered_release_comment_does_not_end_the_claim(two_commits):
    first_lines = [c["body"].splitlines()[0] for c in fixture("issues-944-comments")]
    assert first_lines[1].startswith("·/·r·elease agent=claude-N-924")
    code, out, _ = run(["944", "--agent", "claude-N-905", *repo_args(two_commits)])
    assert code == 1
    assert "claim: agent=claude-N-924 until=2026-12-14T03:39:43Z" in out
    code, out, _ = run(["944", "--agent", "claude-N-905", *repo_args(two_commits)], now=LATER)
    assert code == 0  # the claim ends only at its until
    assert "claim: none live" in out


def test_open_blocker_exits_1(two_commits):
    blockers = fixture("issues-937-dependencies-blocked_by")
    blockers[0]["state"] = "open"
    gh = RecordedGitHub({"issues-937-dependencies-blocked_by": blockers})
    code, out, _ = run(["937", "--agent", "claude-N-905", *repo_args(two_commits)], gh=gh)
    assert code == 1
    assert "blockers: OPEN #935 " in out
    assert "verdict: STOP (blocked by open #935)" in out


def test_open_pr_citing_the_issue_or_touching_allowed_paths(two_commits):
    spec = {
        "allowed_paths": ["docs/agents/archive/**"],
        "done_check": "true",
        "metric_effect": "none",
        "size": "S",
    }
    issue = fixture("issues-937")
    issue["body"] += "\n```agent-spec\n" + json.dumps(spec) + "\n```\n"
    gh = RecordedGitHub({"issues-937": issue})
    code, out, _ = run(["937", "--agent", "claude-N-905", *repo_args(two_commits)], gh=gh)
    assert code == 0  # an overlapping PR only warns
    assert "allowed_paths: docs/agents/archive/**" in out
    line = next(x for x in out.splitlines() if x.startswith("open PR #1049"))
    assert "diff touches allowed_paths" in line
    assert "docs/agents/archive/README.md" in line
    assert "docs/agents/archive/handoff-2026-11-09.md" in line
    assert "warning: open PRs overlap this issue: #1049" in out

    pulls = fixture("pulls")
    pulls[0]["body"] += "\nRelated: #937\n"
    code, out, _ = run(
        ["937", "--agent", "claude-N-905", *repo_args(two_commits)],
        gh=RecordedGitHub({"pulls": pulls}),
    )
    assert "open PR #1049 (agent/claude-N-902/934-" in out
    assert "body cites #937" in out


def test_touched_matches_both_sides_of_a_rename():
    files = fixture("pulls-1049-files")
    hits = preflight.touched(files, ["docs/agents/handoff-*.md"])
    assert "docs/agents/handoff-2026-11-09.md" in hits  # the old name
    assert preflight.touched(files, ["port/**"]) == []


def test_json_output(two_commits):
    code, out, _ = run(
        ["937", "--json", "--agent", "claude-N-905", *repo_args(two_commits)],
        gh=with_body("`pkg/mod.py::drift` (L5)"),
    )
    record = json.loads(out)
    assert code == 0 and record["ok"] is True
    assert record["claim"] == {"agent": "claude-N-905", "until": "2026-12-14T04:21:35Z"}
    assert record["claim_mine"] is True
    assert record["citations"][0]["ref"] == "pkg/mod.py::drift"
    assert record["citations"][0]["status"] == "moved"
    assert record["warnings"] == ["pkg/mod.py::drift moved"]


# --- failures -----------------------------------------------------------------


def test_gh_failure_exits_2(two_commits):
    code, _, err = run(["1", *repo_args(two_commits)])
    assert code == 2
    assert "gh api failed" in err


def test_unknown_pin_exits_2(two_commits):
    repo, _, _ = two_commits
    code, _, err = run(["937", "--repo-dir", str(repo), "--pin", "deadbeef"])
    assert code == 2
    assert "cannot resolve the pin 'deadbeef'" in err


def test_bad_agent_id_exits_2():
    code, _, err = run(["937", "--agent", "a/b"])
    assert code == 2
    assert "bad agent id" in err
