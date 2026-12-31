"""Tests for the one-command shadow A/B (N-940, #952): scripts/agents/ab_run.py.

No corpus: the committed samples are checked against the committed files they
come from, and the runs use the synthetic fixtures of the determinism canary
(tests/test_determinism_canary.py) as a tiny corpus.  Losses and the exact
level are exercised with fake checkouts whose ``catpart`` and
``exact_step_corpus_run.py`` answer what the test needs.
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import ab_run  # noqa: E402
from test_determinism_canary import all_fixtures  # noqa: E402

STEMS = (
    "part-base",
    "part-geometry",
    "part-geometry-open-shell",
    "part-geometry-composite-law",
    "part-bad-magic",
    "part-short-file",
)


@pytest.fixture(scope="module")
def corpus(tmp_path_factory) -> tuple[Path, list[dict[str, str]]]:
    """Synthetic fixtures laid out as a corpus, with their manifest rows."""
    root = tmp_path_factory.mktemp("corpus")
    fixtures = all_fixtures()
    rows = []
    for stem in STEMS:
        data = fixtures[stem]
        rel = f"corpus/synthetic/{stem}.CATPart"
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
        rows.append({
            "sha256": hashlib.sha256(data).hexdigest(),
            "kind": "part",
            "split": "dev",
            "local_path": rel,
            "size_bytes": str(len(data)),
        })
    return root, rows


def _fake_checkout(tmp: Path, measure: str, corpus_run: str = "") -> Path:
    """A checkout whose catpart answers ``_measure_l2`` with ``measure``."""
    pkg = tmp / "src" / "catpart"
    (pkg / "fitness").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "fitness" / "__init__.py").write_text("")
    (pkg / "fitness" / "runner.py").write_text(
        f"def _measure_l2(part, ply):\n    return {measure}\n"
    )
    if corpus_run:
        (tmp / "scripts" / "triage").mkdir(parents=True)
        (tmp / "scripts" / "triage" / "exact_step_corpus_run.py").write_text(corpus_run)
    return tmp


# --- samples ----------------------------------------------------------------


def test_committed_samples_match_their_sources() -> None:
    assert ab_run.check_samples(ROOT) == []


def test_samples_are_dev_parts_with_the_issue_sizes() -> None:
    dev = ab_run.dev_manifest()
    sizes = {name: len(ab_run.manifest_rows(ab_run.load_sample(name), dev))
             for name in ab_run.SAMPLES}
    assert sizes == {
        "dyn126-regression-200": 200,
        "dyn126-ncs-100": 100,
        "speed-timing-50": 50,
        "all-dev": len(dev),
    }


def test_a_sample_row_outside_the_dev_manifest_is_refused() -> None:
    dev = ab_run.dev_manifest()
    row = dict(ab_run.load_sample("speed-timing-50")[0], local_path="corpus/elsewhere.CATPart")
    with pytest.raises(ab_run.ABError, match="not a Dev part"):
        ab_run.manifest_rows([row], dev)


# --- classification ---------------------------------------------------------


def _r(status: str, detail: str = "") -> dict[str, str]:
    return {"status": status, "detail": detail}


@pytest.mark.parametrize(
    ("level", "base", "head", "change"),
    [
        ("l2", _r("pass"), _r("pass"), "same"),
        ("l2", _r("pass"), _r("fail", "empty-mesh"), "lost"),
        ("l2", _r("fail", "not-manifold"), _r("pass"), "gained"),
        ("l2", _r("fail", "not-manifold"), _r("fail", "empty-mesh"), "changed"),
        ("exact", _r("exact_ok"), _r("emitter_refused", "no-closed-shell"), "lost"),
        ("exact", _r("emitter_refused", "no-closed-shell"), _r("exact_ok"), "gained"),
        ("exact", _r("exact_ok"), _r("missing", "corpus/x"), "missing"),
    ],
)
def test_classify(level, base, head, change) -> None:
    assert ab_run.classify(level, base, head) == change


def test_exit_code_is_one_on_any_loss_and_two_on_a_missing_part() -> None:
    zero = dict.fromkeys(ab_run.CHANGES, 0)
    assert ab_run.exit_code({"l2": dict(zero, same=5)}) == 0
    assert ab_run.exit_code({"l2": dict(zero, gained=1), "exact": dict(zero, lost=1)}) == 1
    assert ab_run.exit_code({"l2": dict(zero, missing=1)}) == 2


# --- runs on the synthetic corpus -------------------------------------------


def test_head_vs_head_on_synthetic_fixtures_is_all_same(corpus, tmp_path) -> None:
    root, rows = corpus
    cfg = ab_run.SideConfig(levels=("l2",), corpus_root=root, jobs=3)
    results = ab_run.run_ab(ROOT, ROOT, rows, cfg)

    assert [r["sha256"] for r in results] == [r["sha256"] for r in rows]
    statuses = {r["base_status"] for r in results}
    assert statuses == {"pass", "fail"}, "not vacuous: some fixtures pass, some fail"
    assert {r["change"] for r in results} == {"same"}
    summary = ab_run.summarize(results)
    assert summary["l2"]["same"] == len(rows) and ab_run.exit_code(summary) == 0

    out = tmp_path / "ab.csv"
    ab_run.write_results(out, results)
    header = out.read_text(encoding="utf-8").splitlines()[0]
    assert header.split(",")[:4] == ["sha256", "base_status", "head_status", "change"]


def test_a_head_that_fails_every_part_loses_every_passing_part(corpus, tmp_path) -> None:
    root, rows = corpus
    head = _fake_checkout(
        tmp_path / "head", "{'status': 'fail', 'failed_check': 'empty-mesh', 'error_class': None}"
    )
    cfg = ab_run.SideConfig(levels=("l2",), corpus_root=root, jobs=3)
    results = ab_run.run_ab(ROOT, head, rows, cfg)

    passed = [r for r in results if r["base_status"] == "pass"]
    assert passed and {r["change"] for r in passed} == {"lost"}
    assert ab_run.exit_code(ab_run.summarize(results)) == 1


def test_a_missing_or_altered_file_is_reported_not_run(corpus, tmp_path) -> None:
    root, rows = corpus
    ghost = dict(rows[0], sha256="0" * 64)
    cfg = ab_run.SideConfig(levels=("l2",), corpus_root=root, jobs=1)
    results = ab_run.run_ab(ROOT, ROOT, [ghost], cfg)
    assert [(r["base_status"], r["change"]) for r in results] == [("missing", "missing")]


FAKE_CORPUS_RUN = '''
import argparse, csv, json

def _primary_cause(row):
    return row.get("refusal") or "unknown"

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for flag in ("--manifest", "--corpus-root", "--split", "--out-jsonl", "--emitter",
                 "--part-timeout-s", "--occ-python"):
        p.add_argument(flag)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int)
    a = p.parse_args()
    rows = list(csv.DictReader(open(a.manifest)))[a.offset:a.offset + a.limit]
    with open(a.out_jsonl, "w") as out:
        for i, row in enumerate(rows):
            refused = row["local_path"].endswith("bad-magic.CATPart")
            out.write(json.dumps({
                "part_id": row["sha256"],
                "status": "emitter_refused" if refused else "exact_ok",
                "refusal": "read failed" if refused else None,
            }) + "\\n")
'''


def test_exact_level_runs_the_sides_corpus_runner_in_shards(corpus, tmp_path) -> None:
    root, rows = corpus
    measure = "{'status': 'pass', 'failed_check': None, 'error_class': None}"
    side = _fake_checkout(tmp_path / "side", measure, FAKE_CORPUS_RUN)
    cfg = ab_run.SideConfig(levels=("l2", "exact"), corpus_root=root, jobs=4)
    results = ab_run.run_ab(side, side, rows, cfg)

    exact = {r["sha256"]: r for r in results if r["level"] == "exact"}
    assert len(exact) == len(rows), "every shard's rows came back"
    bad = next(r["sha256"] for r in rows if r["local_path"].endswith("bad-magic.CATPart"))
    assert exact[bad]["base_status"] == "emitter_refused"
    assert exact[bad]["base_detail"] == "read failed"
    assert {r["change"] for r in results} == {"same"}


def test_an_exact_runner_that_writes_no_rows_is_refused_not_same(corpus, tmp_path) -> None:
    root, rows = corpus
    measure = "{'status': 'pass', 'failed_check': None, 'error_class': None}"
    side = _fake_checkout(tmp_path / "side", measure, "raise SystemExit('no OCCT')\n")
    cfg = ab_run.SideConfig(levels=("exact",), corpus_root=root, jobs=2)
    with pytest.raises(ab_run.ABError, match="no exact result"):
        ab_run.run_ab(side, side, rows, cfg)


def test_an_l2_side_that_errors_on_every_part_is_refused_not_same(corpus, tmp_path) -> None:
    root, rows = corpus
    side = _fake_checkout(tmp_path / "side", "1 / 0")
    cfg = ab_run.SideConfig(levels=("l2",), corpus_root=root, jobs=3)
    with pytest.raises(ab_run.ABError, match="every l2 part ended in error"):
        ab_run.run_ab(side, side, rows, cfg)


def test_a_side_whose_catpart_is_not_its_own_is_refused(corpus, tmp_path) -> None:
    root, rows = corpus
    cfg = ab_run.SideConfig(levels=("l2",), corpus_root=root, jobs=1)
    with pytest.raises(ab_run.ABError, match="not from"):
        ab_run.run_side(tmp_path, rows, cfg)


# --- git and the VM command -------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=repo, check=True, capture_output=True, text=True,
    ).stdout.strip()


def test_worktrees_check_out_each_commit_and_are_removed(tmp_path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    for text in ("one", "two"):
        (repo / "f.txt").write_text(text)
        _git(repo, "add", "f.txt")
        _git(repo, "commit", "-q", "-m", text)
    first = ab_run.resolve_commit("HEAD~1", repo)
    assert len(first) == 40
    tree = tmp_path / "catpart-ab-base"
    ab_run.add_worktree(repo, first, tree)
    assert (tree / "f.txt").read_text() == "one"
    ab_run.remove_worktree(repo, tree)
    assert not tree.exists()
    with pytest.raises(ab_run.ABError):
        ab_run.resolve_commit("no-such-ref", repo)


def test_vm_command_runs_the_shipped_side_script_on_the_vm_corpus() -> None:
    cfg = ab_run.SideConfig(levels=("l2", "exact"), runner="vm", jobs=24)
    cmd = ab_run.vm_command(cfg)
    assert f"{ab_run.INPUT_DIR}/ab_side.py run --level l2 --level exact" in cmd
    assert '--corpus-root "$HOME/dev/catpart-corpus"' in cmd
    assert "PYTHONPATH=src:scripts/triage" in cmd


def test_vm_runner_without_cloud_build_is_a_usage_error(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    cfg = ab_run.SideConfig(levels=("l2",), runner="vm")
    with pytest.raises(ab_run.ABError, match="cloud-build"):
        ab_run.run_side(tmp_path, [], cfg)


def test_validator_timeout_s_cli_and_forwarding(corpus, tmp_path) -> None:
    # Default is None and omitted from _side_args / vm_command for backward compat.
    ns_default = ab_run._parser().parse_args([])
    assert ns_default.validator_timeout_s is None
    cfg_default = ab_run.SideConfig(levels=("exact",), runner="vm", jobs=4)
    assert "--validator-timeout-s" not in ab_run._side_args(cfg_default, "m", "c", ".", 4)
    assert "--validator-timeout-s" not in ab_run.vm_command(cfg_default)

    # Explicit value is parsed and forwarded through _side_args and vm_command.
    ns_custom = ab_run._parser().parse_args(["--validator-timeout-s", "120"])
    assert ns_custom.validator_timeout_s == pytest.approx(120.0)
    cfg_custom = ab_run.SideConfig(
        levels=("exact",), runner="vm", jobs=4, validator_timeout_s=120.0
    )
    side_args = ab_run._side_args(cfg_custom, "m", "c", ".", 4)
    assert "--validator-timeout-s" in side_args
    assert side_args[side_args.index("--validator-timeout-s") + 1] == "120"
    assert "--validator-timeout-s 120" in ab_run.vm_command(cfg_custom)

    # End-to-end local ab_side forwarding: passes flag only when explicitly set.
    root, rows = corpus
    record_corpus_run = '''
import argparse, csv, json, sys

def _primary_cause(row):
    return row.get("refusal") or "unknown"

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for flag in ("--manifest", "--corpus-root", "--split", "--out-jsonl", "--emitter",
                 "--part-timeout-s", "--validator-timeout-s", "--occ-python"):
        p.add_argument(flag)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int)
    a = p.parse_args()
    rows = list(csv.DictReader(open(a.manifest)))[a.offset:a.offset + a.limit]
    with open(a.out_jsonl, "w") as out:
        for row in rows:
            out.write(json.dumps({
                "part_id": row["sha256"],
                "status": "emitter_refused",
                "refusal": f"vt={a.validator_timeout_s}",
            }) + "\\n")
'''
    measure = "{'status': 'pass', 'failed_check': None, 'error_class': None}"
    side = _fake_checkout(tmp_path / "side", measure, record_corpus_run)

    cfg_none = ab_run.SideConfig(levels=("exact",), corpus_root=root, jobs=2)
    res_none = ab_run.run_ab(side, side, rows[:2], cfg_none)
    assert {r["base_detail"] for r in res_none} == {"vt=None"}

    cfg_set = ab_run.SideConfig(
        levels=("exact",), corpus_root=root, jobs=2, validator_timeout_s=95.0
    )
    res_set = ab_run.run_ab(side, side, rows[:2], cfg_set)
    assert {r["base_detail"] for r in res_set} == {"vt=95"}
