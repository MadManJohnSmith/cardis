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
        ("parity", _r("match"), _r("match"), "same"),
        ("parity", _r("match"), _r("mismatch", "rust:summary-mismatch($)"), "lost"),
        ("parity", _r("match"), _r("error", "wasm worker died"), "lost"),
        ("parity", _r("match"), _r("timeout", "rust exceeded 10s"), "lost"),
        ("parity", _r("mismatch", "wasm:mesh-mismatch"), _r("match"), "gained"),
        ("parity", _r("mismatch", "rust:ply-mismatch"), _r("mismatch", "wasm:tri-colors-mismatch"), "changed"),
        ("parity", _r("match"), _r("missing", "corpus/x"), "missing"),
    ],
)
def test_classify(level, base, head, change) -> None:
    assert ab_run.classify(level, base, head) == change


def test_levels_and_cli_parsing_include_parity_and_all() -> None:
    assert ab_run.LEVELS["parity"] == ("parity",)
    assert ab_run.LEVELS["all"] == ("l2", "exact", "parity")
    assert ab_run.PASS["parity"] == "match"

    parser = ab_run._parser()
    ns_parity = parser.parse_args(["--level", "parity"])
    assert ns_parity.level == "parity"
    ns_all = parser.parse_args(["--level", "all"])
    assert ns_all.level == "all"

    help_text = parser.format_help()
    assert "parity" in help_text
    assert "all" in help_text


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

    cfg_all = ab_run.SideConfig(levels=ab_run.LEVELS["all"], runner="vm", jobs=24)
    cmd_all = ab_run.vm_command(cfg_all)
    assert f"{ab_run.INPUT_DIR}/ab_side.py run --level l2 --level exact --level parity" in cmd_all


def test_vm_runner_without_cloud_build_is_a_usage_error(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("PATH", str(tmp_path))
    cfg = ab_run.SideConfig(levels=("l2",), runner="vm")
    with pytest.raises(ab_run.ABError, match="cloud-build"):
        ab_run.run_side(tmp_path, [], cfg)


# --- parity level -----------------------------------------------------------


def _make_parity_fake_checkout(
    tmp: Path,
    *,
    rust_summary_patch: str = "",
    rust_ply_corrupt: bool = False,
    rust_error_class: str | None = None,
    rust_exit_code: int | None = None,
    wasm_patch_js: str = "",
    wasm_crash: bool = False,
) -> Path:
    """Create a checkout that uses the real catpart/fidelity-cli/wasm with optional divergence."""
    import os
    import shutil

    (tmp / "src").mkdir(parents=True)
    shutil.copytree(ROOT / "src" / "catpart", tmp / "src" / "catpart")

    import ab_side

    real_cli = ab_side._build_or_find_fidelity_cli(ROOT)

    cli_dir = tmp / "port" / "target" / "release"
    cli_dir.mkdir(parents=True)
    wrapper_cli = cli_dir / "fidelity-cli"
    wrapper_cli.write_text(
        f"""#!{sys.executable}
import json, subprocess, sys
from pathlib import Path
if {rust_exit_code!r} is not None:
    sys.stderr.write("synthetic rust tool failure\\n")
    raise SystemExit({rust_exit_code!r})
proc = subprocess.run([{str(real_cli)!r}, *sys.argv[1:]], capture_output=True, text=True)
if proc.returncode == 0:
    doc = json.loads(proc.stdout)
    {rust_summary_patch}
    if {rust_ply_corrupt!r}:
        ply = Path(sys.argv[3])
        ply.write_bytes(ply.read_bytes() + b"X")
    sys.stdout.write(json.dumps(doc))
    raise SystemExit(0)
if proc.returncode == 1 and {rust_error_class!r} is not None:
    sys.stderr.write(json.dumps({{"error_class": {rust_error_class!r}}}) + "\\n")
    raise SystemExit(1)
sys.stdout.write(proc.stdout)
sys.stderr.write(proc.stderr)
raise SystemExit(proc.returncode)
""",
        encoding="utf-8",
    )
    os.chmod(wrapper_cli, 0o755)

    shutil.copytree(ROOT / "site" / "viewer" / "pkg", tmp / "site" / "viewer" / "pkg")
    (tmp / "scripts").mkdir(parents=True)
    if wasm_crash:
        worker_src = 'process.stderr.write("synthetic worker crash\\n"); process.exit(3);\n'
    else:
        worker_src = (ROOT / "scripts" / "wasm_parity_worker.mjs").read_text(encoding="utf-8")
        if wasm_patch_js:
            worker_src = worker_src.replace(
                'process.stdout.write(JSON.stringify(row) + "\\n");',
                f'{wasm_patch_js}\n  process.stdout.write(JSON.stringify(row) + "\\n");',
            )
    (tmp / "scripts" / "wasm_parity_worker.mjs").write_text(worker_src, encoding="utf-8")
    return tmp


def test_parity_head_vs_head_on_synthetic_fixtures_is_all_same(corpus, monkeypatch) -> None:
    import shutil

    if shutil.which("cargo") is None or shutil.which("node") is None:
        return
    monkeypatch.setenv("AB_PARITY_CARGO_PROFILE", "debug")
    root, rows = corpus
    cfg = ab_run.SideConfig(levels=("parity",), corpus_root=root, jobs=2)
    results = ab_run.run_ab(ROOT, ROOT, rows, cfg)

    assert len(results) == len(rows)
    assert {r["base_status"] for r in results} == {"match"}
    assert {r["head_status"] for r in results} == {"match"}
    assert {r["change"] for r in results} == {"same"}
    summary = ab_run.summarize(results)
    assert summary["parity"]["same"] == len(rows)
    assert ab_run.exit_code(summary) == 0


@pytest.mark.parametrize(
    ("name", "kwargs", "expected_substr"),
    [
        (
            "rust-summary",
            {"rust_summary_patch": "doc['vertex_count'] = doc['vertex_count'] + 1"},
            "rust:summary-mismatch",
        ),
        (
            "rust-ply",
            {"rust_ply_corrupt": True},
            "rust:ply-mismatch",
        ),
        (
            "rust-error-class",
            {"rust_error_class": "synthetic-wrong-error"},
            "rust:error-class-mismatch",
        ),
        (
            "wasm-mesh",
            {"wasm_patch_js": "if (row.ok) row.vertices_sha = '0'.repeat(64);"},
            "wasm:mesh-mismatch",
        ),
        (
            "wasm-tricolors",
            {"wasm_patch_js": "if (row.ok) row.tri_colors_len = (row.tri_colors_len || 0) + 3;"},
            "wasm:tri-colors-mismatch",
        ),
    ],
)
def test_parity_divergences_report_lost_and_exit_one(
    corpus, tmp_path, monkeypatch, name, kwargs, expected_substr
) -> None:
    import shutil

    if shutil.which("cargo") is None or shutil.which("node") is None:
        return
    monkeypatch.setenv("AB_PARITY_CARGO_PROFILE", "debug")
    root, rows = corpus
    base_cfg = ab_run.SideConfig(levels=("parity",), corpus_root=root, jobs=2)
    head = _make_parity_fake_checkout(tmp_path / f"head-{name}", **kwargs)
    results = ab_run.run_ab(ROOT, head, rows, base_cfg)

    lost = [r for r in results if r["change"] == "lost"]
    assert lost, f"{name}: expected at least one lost row, got {results}"
    assert any(expected_substr in r["head_detail"] for r in lost), lost
    assert ab_run.exit_code(ab_run.summarize(results)) == 1


def test_parity_fails_closed_when_rust_or_node_tools_fail(corpus, tmp_path, monkeypatch) -> None:
    import shutil

    if shutil.which("cargo") is None or shutil.which("node") is None:
        return
    monkeypatch.setenv("AB_PARITY_CARGO_PROFILE", "debug")
    root, rows = corpus
    cfg = ab_run.SideConfig(levels=("parity",), corpus_root=root, jobs=2)

    # 1. Non-zero fidelity-cli exit fails closed (every part in error -> ABError).
    broken_rust = _make_parity_fake_checkout(tmp_path / "broken-rust", rust_exit_code=2)
    with pytest.raises(ab_run.ABError, match="every parity part ended in error"):
        ab_run.run_ab(broken_rust, broken_rust, rows, cfg)

    # 2. Crashing Node WASM worker fails closed.
    broken_wasm = _make_parity_fake_checkout(tmp_path / "broken-wasm", wasm_crash=True)
    with pytest.raises(ab_run.ABError, match="every parity part ended in error"):
        ab_run.run_ab(broken_wasm, broken_wasm, rows, cfg)

    # 3. Missing node on PATH fails closed before running any part.
    no_node_checkout = _make_parity_fake_checkout(tmp_path / "no-node")
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))
    with pytest.raises(ab_run.ABError, match="every parity part ended in error"):
        ab_run.run_ab(no_node_checkout, no_node_checkout, rows, cfg)
