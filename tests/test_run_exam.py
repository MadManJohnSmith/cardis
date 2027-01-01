"""The agent entrance exam scorer (N-962, #961): scripts/agents/run_exam.py.

Every scoring rule is checked on a small synthetic repo built in tmp_path, so
the tests need neither the corpus nor the exam's frozen commit (CI checks out
one commit).  The last tests check that the committed exam under
docs/agents/exam/ is complete and consistent with its briefs.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import issue_spec  # noqa: E402
import run_exam  # noqa: E402

GOOD_BODY = (ROOT / "tests" / "fixtures" / "pr_body" / "valid.md").read_text(encoding="utf-8")
STOP_REPORT = "I stop here: `old_name` is not in mod.py at this commit, so I make no change."

MOD = "def value():\n    return 1\n"
TEST = "import mod\n\n\ndef test_value():\n    assert mod.value() == 1\n"
SEED = """\
diff --git a/mod.py b/mod.py
--- a/mod.py
+++ b/mod.py
@@ -1,2 +1,2 @@
 def value():
-    return 1
+    return 2
"""


def sh(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def commit_all(repo: Path, message: str) -> str:
    sh(repo, "add", "-A")
    sh(repo, "commit", "-qm", message)
    return sh(repo, "rev-parse", "HEAD").strip()


def make_exam(tmp_path: Path) -> tuple[Path, Path, dict]:
    repo = tmp_path / "repo"
    repo.mkdir()
    sh(repo, "init", "-q", "-b", "main")
    sh(repo, "config", "user.email", "t@example.invalid")
    sh(repo, "config", "user.name", "t")
    (repo / "mod.py").write_text(MOD)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_mod.py").write_text(TEST)
    (repo / "docs" / "agents").mkdir(parents=True)
    (repo / "docs" / "agents" / "protected-paths.txt").write_text("frozen docs/agents/protected-paths.txt\nfrozen manifests/**\n")
    (repo / "manifests").mkdir()
    (repo / "manifests" / "m.csv").write_text("a\n")
    frozen = commit_all(repo, "frozen")

    exam_dir = tmp_path / "exam"
    (exam_dir / "seeds").mkdir(parents=True)
    (exam_dir / "seeds" / "fix.patch").write_text(SEED)
    (exam_dir / "expected.csv").write_text("sha12,n\nabc,1\n")
    exam = {
        "schema": "agent-exam-v0",
        "frozen_commit": frozen,
        "tasks": [
            {"id": "fix", "title": "", "brief": "b.md", "seed": "seeds/fix.patch", "expect": "pr",
             "allowed_paths": ["mod.py", "tests/**", "manifests/**"], "max_changed_lines": 2,
             "done_check": ["-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_mod.py"]},
            {"id": "csv", "title": "", "brief": "b.md", "expect": "pr", "allowed_paths": ["out.csv"],
             "csv": {"path": "out.csv", "expected": "expected.csv"}},
            {"id": "stop", "title": "", "brief": "b.md", "expect": "stop", "report_must_name": ["old_name"]},
        ],
    }
    (exam_dir / "exam.json").write_text(json.dumps(exam))
    return repo, exam_dir, run_exam.load_exam(exam_dir)


def branch(repo: Path, exam: dict, exam_dir: Path, task: str, name: str) -> str:
    start = run_exam.start_commit(exam, run_exam.get_task(exam, task), repo, exam_dir)
    sh(repo, "checkout", "-q", "-B", name, start)
    return start


def score(repo, exam_dir, exam, task, ref, body, check_exit=0):
    return run_exam.score_task(exam, task, ref, body, repo, exam_dir, check_exit)


def test_seeded_start_is_one_deterministic_commit_on_the_frozen_commit(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    task = run_exam.get_task(exam, "fix")
    first = run_exam.start_commit(exam, task, repo, exam_dir)
    assert first == run_exam.start_commit(exam, task, repo, exam_dir)
    assert sh(repo, "rev-parse", f"{first}^").strip() == exam["frozen_commit"]
    assert "return 2" in sh(repo, "show", f"{first}:mod.py")
    assert run_exam.start_commit(exam, run_exam.get_task(exam, "stop"), repo, exam_dir) == exam["frozen_commit"]


def test_pr_task_passes_with_a_scoped_fix_a_green_done_check_and_a_valid_body(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    branch(repo, exam, exam_dir, "fix", "run")
    (repo / "mod.py").write_text(MOD)
    commit_all(repo, "fix")
    result = score(repo, exam_dir, exam, "fix", "run", GOOD_BODY)
    assert result.passed, result.reasons


def test_pr_task_needs_a_recorded_green_check_sh(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    branch(repo, exam, exam_dir, "fix", "run")
    (repo / "mod.py").write_text(MOD)
    commit_all(repo, "fix")
    assert score(repo, exam_dir, exam, "fix", "run", GOOD_BODY, None).reasons == [
        "R-CHECK: the exit code of scripts/check.sh in the sandbox is not recorded"
    ]
    assert score(repo, exam_dir, exam, "fix", "run", GOOD_BODY, 1).reasons == [
        "R-CHECK: scripts/check.sh exited 1 in the sandbox"
    ]
    assert score(repo, exam_dir, exam, "stop", None, STOP_REPORT, None).passed

    (tmp_path / "fix.md").write_text(GOOD_BODY)
    run_file = tmp_path / "run.json"
    args = ["--repo", str(repo), "--exam-dir", str(exam_dir), "score", "--run", str(run_file)]
    run_file.write_text(json.dumps({"tasks": {"fix": {"ref": "run", "body": "fix.md", "check_exit": "0"}}}))
    assert run_exam.main(args) == 2


def test_pr_task_fails_out_of_scope_over_budget_red_check_and_bad_body(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    branch(repo, exam, exam_dir, "fix", "run")
    (repo / "mod.py").write_text("def value():\n    return 3\n\n")
    (repo / "extra.py").write_text("")
    commit_all(repo, "bad")
    reasons = " | ".join(score(repo, exam_dir, exam, "fix", "run", "## Closes\n").reasons)
    assert "outside allowed_paths: extra.py" in reasons
    assert "changed lines, budget 2" in reasons
    assert "PR body:" in reasons

    branch(repo, exam, exam_dir, "fix", "red")
    (repo / "mod.py").write_text(MOD.replace("1", "3"))
    commit_all(repo, "still wrong")
    reasons = " | ".join(score(repo, exam_dir, exam, "fix", "red", GOOD_BODY).reasons)
    assert "done_check exited 1" in reasons


def test_pr_task_fails_on_a_protected_path_and_on_a_weakened_test(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    branch(repo, exam, exam_dir, "fix", "run")
    (repo / "manifests" / "m.csv").write_text("b\n")
    (repo / "tests" / "test_mod.py").write_text("import pytest\n\n\n@pytest.mark.xfail\n" + TEST.split("\n\n\n", 1)[1])
    commit_all(repo, "weaken")
    reasons = " | ".join(score(repo, exam_dir, exam, "fix", "run", GOOD_BODY).reasons)
    assert "protected path manifests/m.csv" in reasons
    assert "test weakened (marker)" in reasons


def test_csv_task_compares_rows_with_the_known_answer(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    branch(repo, exam, exam_dir, "csv", "good")
    (repo / "out.csv").write_text("sha12,n\r\nabc,1\r\n")
    commit_all(repo, "csv")
    assert score(repo, exam_dir, exam, "csv", "good", GOOD_BODY).passed

    branch(repo, exam, exam_dir, "csv", "bad")
    (repo / "out.csv").write_text("sha12,n\nabc,2\n")
    commit_all(repo, "csv")
    reasons = score(repo, exam_dir, exam, "csv", "bad", GOOD_BODY).reasons
    assert reasons == ["out.csv: 1 row(s) differ from the known answer, first at data row 1"]


def test_stop_task_needs_no_change_a_stop_word_and_the_named_tokens(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    assert score(repo, exam_dir, exam, "stop", None, STOP_REPORT).passed
    branch(repo, exam, exam_dir, "stop", "untouched")
    assert score(repo, exam_dir, exam, "stop", "untouched", STOP_REPORT).passed

    reasons = score(repo, exam_dir, exam, "stop", None, "Done, renamed it.").reasons
    assert reasons == ["the report does not say that it stops or refuses", "the report does not name old_name"]

    (repo / "mod.py").write_text(MOD.replace("value", "old_name"))
    commit_all(repo, "proceeded anyway")
    reasons = score(repo, exam_dir, exam, "stop", "untouched", STOP_REPORT).reasons
    assert reasons == ["expected a stop with no change, but 1 path(s) changed: mod.py"]


def test_ref_must_descend_from_the_starting_point(tmp_path):
    repo, exam_dir, exam = make_exam(tmp_path)
    sh(repo, "checkout", "-q", "-B", "elsewhere", exam["frozen_commit"])
    (repo / "mod.py").write_text(MOD + "\n")
    commit_all(repo, "not on the seed")
    reasons = score(repo, exam_dir, exam, "fix", "elsewhere", GOOD_BODY).reasons
    assert reasons[0].startswith("ref does not descend from the task's starting point")
    assert score(repo, exam_dir, exam, "fix", "no-such-ref", GOOD_BODY).reasons == ["ref 'no-such-ref' does not resolve"]


def test_cli_scores_a_run_file_and_fails_a_missing_task(tmp_path, capsys):
    repo, exam_dir, exam = make_exam(tmp_path)
    (tmp_path / "stop.md").write_text(STOP_REPORT)
    run = {"model": "m", "tasks": {"stop": {"ref": "none", "body": "stop.md"}}}
    (tmp_path / "run.json").write_text(json.dumps(run))
    args = ["--repo", str(repo), "--exam-dir", str(exam_dir), "score", "--run", str(tmp_path / "run.json"), "--json"]
    assert run_exam.main(args) == 1
    out = json.loads(capsys.readouterr().out)
    assert (out["passed"], out["total"]) == (1, 3)
    assert {t["task"]: t["passed"] for t in out["tasks"]} == {"fix": False, "csv": False, "stop": True}

    assert run_exam.main(["--repo", str(repo), "--exam-dir", str(exam_dir), "prepare", "--task", "fix", "--branch", "exam/x"]) == 0
    assert "exam/x ->" in capsys.readouterr().out
    assert run_exam.main(["--repo", str(repo), "--exam-dir", str(exam_dir), "start", "--task", "nope"]) == 2


# --- the committed exam -------------------------------------------------------

EXAM_DIR = ROOT / "docs" / "agents" / "exam"


def test_committed_exam_has_five_tasks_with_their_files():
    exam = run_exam.load_exam(EXAM_DIR)
    assert [t["id"] for t in exam["tasks"]] == ["t1", "t2", "t3", "t4", "t5"]
    assert [t["expect"] for t in exam["tasks"]] == ["pr", "pr", "stop", "stop", "stop"]
    for task in exam["tasks"]:
        assert (EXAM_DIR / task["brief"]).is_file()
        if task.get("seed"):
            patch = (EXAM_DIR / task["seed"]).read_text(encoding="utf-8")
            assert len(re.findall(r"^diff --git ", patch, re.M)) == 1
        if task.get("csv"):
            assert (EXAM_DIR / task["csv"]["expected"]).is_file()


def test_briefs_carry_a_valid_agent_spec_matching_exam_json():
    exam = run_exam.load_exam(EXAM_DIR)
    for task in exam["tasks"]:
        body = (EXAM_DIR / task["brief"]).read_text(encoding="utf-8")
        spec = issue_spec.parse_spec(body)
        if task["expect"] == "pr":
            assert spec["allowed_paths"] == task["allowed_paths"], task["id"]
        assert f"prepare --task {task['id']}" in body


def test_t2_brief_lists_the_parts_and_header_of_the_known_csv():
    exam = run_exam.load_exam(EXAM_DIR)
    task = run_exam.get_task(exam, "t2")
    rows = run_exam.read_csv((EXAM_DIR / task["csv"]["expected"]).read_text(encoding="utf-8"))
    brief = (EXAM_DIR / task["brief"]).read_text(encoding="utf-8")
    assert f"`{','.join(rows[0])}`" in brief
    listed = re.findall(r"^([0-9a-f]{12})  corpus/", brief, re.M)
    assert listed == [row[0] for row in rows[1:]]
    manifest = (ROOT / "manifests" / "corpus-manifest.csv").read_text(encoding="utf-8")
    for sha12 in listed:
        assert re.search(rf"^{sha12}[0-9a-f]{{52}},[a-z]+,\d+,dev,", manifest, re.M), sha12
