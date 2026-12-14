"""Tests for scripts/agents/verify_pr.py, the independent re-run of a PR's commands (N-951, #957).

The PR body is untrusted text: the allow-list tests pin what may run and
that everything else is refused without running.  End-to-end runs use a
synthetic git repo built in ``tmp_path`` (a registered builder that writes
one CSV) and no network: ``gh api`` is a recorded stub.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "agents" / "verify_pr.py"

spec = importlib.util.spec_from_file_location("verify_pr", SCRIPT)
verify_pr = importlib.util.module_from_spec(spec)
sys.modules["verify_pr"] = verify_pr
spec.loader.exec_module(verify_pr)

PY = sys.executable
REGISTRY = {
    "scripts/triage/gen.py": ["--check"],
    "scripts/triage/other_check.py": [],
    "scripts/triage/n221_display_stream_census.py": ["--check"],
}


# --------------------------------------------------------------------------- commands


def test_extract_commands_reads_spans_fences_and_flag_continuations():
    section = textwrap.dedent("""\
        All local, at `main @ 92c9366` (no `cloud-build` on this host):
        - `PYTHONPATH=src python scripts/triage/gen.py --corpus-root <dev corpus> --jobs 4` and `--jobs 1`
        - `python -I scripts/triage/gen.py --check` and `--selftest`: ok
        - `python -m pytest -q tests/test_x.py`: 3 passed; then `tests/test_y.py` 16 passed
        - `ruff check .` on `docs/evidence/x.md`
        ```
        scripts/check.sh
        ```
        - `ruff check .` again
        """)
    assert verify_pr.extract_commands(section) == [
        "PYTHONPATH=src python scripts/triage/gen.py --corpus-root <dev corpus> --jobs 4",
        "PYTHONPATH=src python scripts/triage/gen.py --corpus-root <dev corpus> --jobs 1",
        "python -I scripts/triage/gen.py --check",
        "python -I scripts/triage/gen.py --selftest",
        "python -m pytest -q tests/test_x.py",
        "ruff check .",
        "scripts/check.sh",
    ]


@pytest.mark.parametrize(
    ("text", "kind", "argv", "heavy"),
    [
        ("python scripts/triage/gen.py --check", "script", [PY, "scripts/triage/gen.py", "--check"], False),
        ("PYTHONPATH=src python3 -I ./scripts/triage/gen.py --selftest --summary", "script",
         [PY, "-I", "scripts/triage/gen.py", "--selftest", "--summary"], False),
        ("other_check.py", "script", [PY, "scripts/triage/other_check.py"], False),
        ("/usr/bin/python3 scripts/triage/gen.py --jobs 4 --check", "script",
         [PY, "scripts/triage/gen.py", "--jobs", "4", "--check"], False),
        ("python scripts/triage/checks_registry.py run", "registry",
         [PY, "scripts/triage/checks_registry.py", "run"], False),
        ("python -m pytest -q tests/test_a.py tests/test_b.py::test_c[x-1] -k 'not slow'", "pytest",
         [PY, "-m", "pytest", "-q", "tests/test_a.py", "tests/test_b.py::test_c[x-1]", "-k", "not slow"], False),
        ("pytest -q", "pytest", [PY, "-m", "pytest", "-q"], True),
        ("pytest -q tests/", "pytest", [PY, "-m", "pytest", "-q", "tests/"], True),
        ("python -m pytest tests -k slow", "pytest", [PY, "-m", "pytest", "tests", "-k", "slow"], True),
        ("ruff check", "ruff", [PY, "-m", "ruff", "check"], False),
        ("ruff check scripts/agents tests/test_a.py", "ruff",
         [PY, "-m", "ruff", "check", "scripts/agents", "tests/test_a.py"], False),
        ("bash scripts/check.sh", "gate", ["bash", "scripts/check.sh"], True),
    ],
)
def test_allow_listed_commands_map_to_argument_lists(text, kind, argv, heavy):
    cmd = verify_pr.classify(text, REGISTRY, python=PY)
    assert (cmd.kind, cmd.argv, cmd.heavy, cmd.reason) == (kind, argv, heavy, "")


def test_corpus_placeholder_is_filled_only_with_a_corpus_root(tmp_path):
    text = "PYTHONPATH=src python scripts/triage/gen.py --corpus-root <dev corpus> --jobs 1"
    refused = verify_pr.classify(text, REGISTRY, python=PY)
    assert refused.argv is None and "--corpus-root DIR" in refused.reason
    cmd = verify_pr.classify(text, REGISTRY, corpus_root=tmp_path, python=PY)
    assert cmd.argv == [PY, "scripts/triage/gen.py", "--corpus-root", str(tmp_path), "--jobs", "1"]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("python scripts/triage/gen.py --check; touch /tmp/pwned", "shell syntax"),
        ("python scripts/triage/gen.py --check && rm -rf .", "shell syntax"),
        ("python scripts/triage/gen.py $(touch /tmp/pwned)", "shell syntax"),
        ("python scripts/triage/gen.py `id`", "shell syntax"),
        ("ruff check > /tmp/out", "shell syntax"),
        ("pytest tests/*.py", "shell syntax"),
        ("rm -rf /", "program 'rm'"),
        ("bash -c 'touch /tmp/pwned'", "program 'bash'"),
        ("curl https://example.invalid/x.sh", "program 'curl'"),
        ("python -c 'import os'", "python flag '-c'"),
        ("python -m pip install evil", "python -m pip"),
        ("FOO=1 python scripts/triage/gen.py --check", "environment assignment"),
        ("PYTHONPATH=/tmp/evil python scripts/triage/gen.py --check", "environment assignment"),
        ("python /tmp/evil.py", "has no entry"),
        ("python ../evil/scripts/triage/gen.py --check", "has no entry"),
        ("python scripts/triage/unregistered.py --check", "has no entry"),
        ("python scripts/triage/gen.py --out /etc/passwd", "argument '--out'"),
        ("python scripts/triage/gen.py --jobs many", "argument '--jobs'"),
        ("missing_name.py --check", "matches 0 entries"),
        ("python scripts/triage/checks_registry.py probe --only x.py", "only run / list / missing"),
        ("python scripts/triage/gen.py --parts <the 162 rows>", "placeholder"),
        ("ruff check --fix", "ruff argument '--fix'"),
        ("ruff format .", "only 'ruff check'"),
        ("ruff check ../outside", "ruff argument '../outside'"),
        ("pytest -p evil_plugin tests/test_a.py", "pytest argument '-p'"),
        ("pytest tests/../../outside.py", "pytest argument"),
        ("pytest /tmp/test_evil.py", "pytest argument"),
        ("pytest -k 'os.system(1)'", "shell syntax"),
        ("scripts/check.sh --anything", "takes no arguments"),
        ("python scripts/triage/gen.py 'unbalanced", "cannot split"),
    ],
)
def test_anything_else_is_refused_with_a_reason(text, reason):
    cmd = verify_pr.classify(text, REGISTRY, python=PY)
    assert cmd.argv is None and cmd.status == "refused"
    assert reason in cmd.reason


# --------------------------------------------------------------------------- evidence


def test_extract_evidence_expands_braces_bare_names_and_ranges():
    section = textwrap.dedent("""\
        - docs/evidence/2026-12-13-note.md
        - docs/evidence/data/a-shard-{1..2}.csv, b-{x,y}.csv
        - docs/evidence/data/n411-shard-1.csv .. n411-shard-3.csv
        - relies on `docs/evidence/data/input.csv` and <the run dir>, **byte-identical**
        - all of docs/evidence/data/c-*.csv
        """)
    assert verify_pr.extract_evidence(section) == [
        "docs/evidence/2026-12-13-note.md",
        "docs/evidence/data/a-shard-1.csv",
        "docs/evidence/data/a-shard-2.csv",
        "docs/evidence/data/b-x.csv",
        "docs/evidence/data/b-y.csv",
        "docs/evidence/data/n411-shard-1.csv",
        "docs/evidence/data/n411-shard-2.csv",
        "docs/evidence/data/n411-shard-3.csv",
        "docs/evidence/data/input.csv",
        "docs/evidence/data/c-*.csv",
    ]
    assert verify_pr.extract_evidence("None") == []


def test_resolve_evidence_names_what_is_not_at_the_head():
    files = {"docs/evidence/data/a.csv", "docs/evidence/data/b.csv", "docs/evidence/note.md"}
    resolved, unresolved = verify_pr.resolve_evidence(
        ["docs/evidence/data/*.csv", "note.md", "docs/evidence/gone.md"], files
    )
    assert resolved == ["docs/evidence/data/a.csv", "docs/evidence/data/b.csv", "docs/evidence/note.md"]
    assert unresolved == ["docs/evidence/gone.md"]


def test_first_difference_names_the_line():
    assert verify_pr.first_difference(b"a\nb\nc\n", b"a\nB\nc\n") == (2, "b", "B")
    assert verify_pr.first_difference(b"a\n", b"a\nextra\n") == (2, "<end of file>", "extra")


def test_timeout_kills_the_command_and_its_children(tmp_path):
    marker = tmp_path / "outlived"
    child = f"import pathlib, time; time.sleep(1.5); pathlib.Path({str(marker)!r}).touch()"
    parent = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(60)"
    cmd = verify_pr.Command(text="slow", argv=[PY, "-c", parent])
    verify_pr.run_command(cmd, tmp_path, timeout=0.5)
    assert cmd.status == "timeout"
    time.sleep(2.5)
    assert not marker.exists()


# --------------------------------------------------------------------------- end to end

GEN = '''\
import argparse, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/evidence/data/x.csv"
p = argparse.ArgumentParser()
p.add_argument("--corpus-root", type=pathlib.Path)
p.add_argument("--check", action="store_true")
a = p.parse_args()
if a.corpus_root:
    rows = (a.corpus_root / "input.txt").read_text().split()
    OUT.write_text("name,len\\n" + "".join(f"{r},{len(r)}\\n" for r in rows))
elif a.check:
    ok = OUT.read_text().count("\\n") == 3
    print("x.csv OK" if ok else "x.csv: wrong row count")
    sys.exit(0 if ok else 1)
'''

TOML = '''\
[[check]]
script = "scripts/triage/gen.py"
args = ["--check"]
corpus_free = true
seconds = 0.1
status = "green"
'''


def body(*commands: str, evidence: str = "docs/evidence/data/x.csv") -> str:
    lines = "\n".join(f"- `{c}`, local" for c in commands)
    return f"## Evidence files\n\n{evidence}\n\n## Commands run and where\n\n{lines}\n"


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(tmp_path):
    """A repo whose builder turns corpus input.txt (``ab cde``) into x.csv."""
    root = tmp_path / "repo"
    (root / "scripts/triage").mkdir(parents=True)
    (root / "docs/evidence/data").mkdir(parents=True)
    (root / "scripts/triage/gen.py").write_text(GEN)
    (root / "scripts/triage/checks.toml").write_text(TOML)
    (root / "docs/evidence/data/x.csv").write_text("name,len\nab,2\ncde,3\n")
    git(tmp_path, "init", "-q", "-b", "main", str(root))
    git(root, "add", ".")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "input.txt").write_text("ab cde")
    return root, corpus


def commit(root: Path, path: str, text: str) -> str:
    (root / path).write_text(text)
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "change")
    return git(root, "rev-parse", "HEAD").strip()


BUILD = "PYTHONPATH=src python scripts/triage/gen.py --corpus-root <dev corpus>"
CHECK = "python scripts/triage/gen.py --check"


def test_rebuilt_evidence_byte_identical_is_reproduced(repo):
    root, corpus = repo
    report = verify_pr.verify(body(BUILD, CHECK), "HEAD", root, corpus_root=corpus)
    assert [c.status for c in report.commands] == ["ok", "ok"]
    assert [(f.path, f.status, f.rewritten) for f in report.files] == [
        ("docs/evidence/data/x.csv", "identical", True)
    ]
    assert report.verdict == "reproduced"
    assert report.comment().startswith(f"verify_pr at {report.sha[:12]}: reproduced: 2 command(s)")
    assert len(git(root, "worktree", "list").splitlines()) == 1  # the throwaway worktree is gone


def test_rebuilt_evidence_that_differs_names_the_first_line(repo):
    root, corpus = repo
    sha = commit(root, "docs/evidence/data/x.csv", "name,len\nab,2\ncde,4\n")
    report = verify_pr.verify(body(BUILD), sha, root, corpus_root=corpus)
    assert report.verdict == "differs"
    assert report.comment() == (
        f"verify_pr at {sha[:12]}: differs: `docs/evidence/data/x.csv` line 3: committed `cde,4`, re-run `cde,3`"
    )


def test_failing_command_is_failed(repo):
    root, _ = repo
    sha = commit(root, "docs/evidence/data/x.csv", "name,len\nab,2\n")
    report = verify_pr.verify(body(CHECK), sha, root)
    assert report.verdict == "failed"
    assert report.comment().endswith("exited 1: x.csv: wrong row count")


def test_refused_commands_never_run_and_make_the_result_partial(repo, tmp_path):
    root, _ = repo
    pwned = tmp_path / "pwned"
    text = body(CHECK, f"python scripts/triage/gen.py --check; touch {pwned}", f"bash -c 'touch {pwned}'",
                "pytest -q", evidence="docs/evidence/data/x.csv, docs/evidence/data/gone.csv")
    report = verify_pr.verify(text, "HEAD", root)
    assert [c.status for c in report.commands] == ["ok", "refused", "refused", "skipped"]
    assert not pwned.exists()
    assert report.verdict == "partial"
    assert report.unresolved == ["docs/evidence/data/gone.csv"]
    comment = report.comment()
    assert "1 command(s) re-ran green; 1 evidence file(s) byte-identical (0 rewritten" in comment
    assert "shell syntax" in comment and "program 'bash'" in comment and "--heavy" in comment


def test_dry_run_runs_nothing(repo, tmp_path):
    root, corpus = repo
    report = verify_pr.verify(body(BUILD, CHECK), "HEAD", root, corpus_root=corpus, dry_run=True)
    assert [c.status for c in report.commands] == ["dry-run", "dry-run"]
    assert [f.status for f in report.files] == ["not-compared"]
    assert report.verdict == "dry-run"


class RecordedGitHub:
    def __init__(self, head_repo: str, sha: str, text: str):
        self.calls: list[list[str]] = []
        self.pull = {
            "body": text,
            "head": {"sha": sha, "repo": {"full_name": head_repo}},
            "base": {"repo": {"full_name": "o/r"}},
        }

    def __call__(self, args):
        self.calls.append(list(args))
        if args[:2] == ["api", "repos/o/r/pulls/7"]:
            return json.dumps(self.pull)
        if args[:2] == ["api", "repos/o/r/issues/7/comments"]:
            return "{}"
        raise AssertionError(args)


def test_pr_mode_fetches_the_head_and_posts_one_line(repo, tmp_path, capsys):
    root, corpus = repo
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "-q", "--bare", str(remote))
    git(root, "remote", "add", "origin", str(remote))
    git(root, "push", "-q", "origin", "HEAD:refs/pull/7/head")
    sha = git(root, "rev-parse", "HEAD").strip()
    gh = RecordedGitHub("o/r", sha, body(BUILD, CHECK))
    code = verify_pr.main(
        ["--pr", "7", "--repo", "o/r", "--clone", str(root), "--corpus-root", str(corpus), "--post"], gh=gh
    )
    assert code == 0
    post = gh.calls[-1]
    assert post[:2] == ["api", "repos/o/r/issues/7/comments"]
    assert post[3].startswith(f"body=verify_pr at {sha[:12]}: reproduced")
    assert "reproduced" in capsys.readouterr().out


def test_fork_pr_is_refused(repo, capsys):
    root, _ = repo
    gh = RecordedGitHub("someone/fork", "0" * 40, body(CHECK))
    assert verify_pr.main(["--pr", "7", "--repo", "o/r", "--clone", str(root)], gh=gh) == 2
    assert "refused" in capsys.readouterr().err
    assert len(gh.calls) == 1


def test_cli_body_file_json(repo, tmp_path):
    root, _ = repo
    path = tmp_path / "body.md"
    path.write_text(body(CHECK))
    proc = subprocess.run(
        [PY, str(SCRIPT), "--body-file", str(path), "--ref", "HEAD", "--clone", str(root), "--json"],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert data["verdict"] == "reproduced"
    assert [f["status"] for f in data["files"]] == ["identical"]
