"""The gh-pages publication script (``scripts/publish_fitness.py``, ticket #16).

Tests treat the script as the unit under test — imported by file path,
because it is a standalone stdlib script, not package code — and assert
on its external contract: the two shields-endpoint JSON files it renders
from a synthetic fitness history, the gh-pages branch it builds with git
plumbing against a scratch bare origin (never the real remote), and the
README badge's consistency with the file the script emits.

The synthetic rows mirror the committed ``fitness/history.jsonl`` shape
(one accepted baseline plus rejected no-regret re-runs), so the fixtures
exercise the same code paths as the real publication.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "publish_fitness.py"


def load_script():
    spec = importlib.util.spec_from_file_location("publish_fitness", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


publish = load_script()


def history_row(
    run_id: str,
    timestamp: str,
    accepted: bool,
    dev: tuple[int, int] = (1745, 1751),
    held_out: tuple[int, int] = (73, 73),
    l2: tuple[int, int, int, int] | None = None,
    l3: dict | None = None,
) -> dict:
    """One synthetic row in the committed fitness-history-row-v0 shape.

    ``l2`` (dev pass/total, held-out pass/total) populates ``scalars.L2``
    in the G5 shape; ``None`` keeps the pre-G5 null. ``l3`` is the
    construct-coverage block (ticket #58); ``None`` keeps the pre-#58 null.
    """
    if l2 is None:
        l2_scalars = None
    else:
        l2_dev, l2_ho = (l2[0], l2[1]), (l2[2], l2[3])
        l2_scalars = {
            "dev": {"rate": l2_dev[0] / l2_dev[1], "pass": l2_dev[0], "total": l2_dev[1]},
            "held-out": {
                "rate": l2_ho[0] / l2_ho[1],
                "pass": l2_ho[0],
                "total": l2_ho[1],
            },
        }
    return {
        "schema_version": 0,
        "run_id": run_id,
        "timestamp": timestamp,
        "tool_version": "0.1.0",
        "corpus_digest": "a" * 64,
        "accepted": accepted,
        "baseline_run_id": None,
        "no_regret": {
            "dev_rose": None,
            "held_out_fell": None,
            "reason": "baseline: no previous accepted row",
        },
        "scalars": {
            "L1": {
                "dev": {"rate": dev[0] / dev[1], "clean": dev[0], "total": dev[1]},
                "held-out": {
                    "rate": held_out[0] / held_out[1],
                    "clean": held_out[0],
                    "total": held_out[1],
                },
            },
            "L2": l2_scalars,
            "L3": l3,
        },
        "report": f"reports/{run_id}.json",
    }


def l3_block(resolved: int = 23, total: int = 23) -> dict:
    """The L3 construct-coverage block as a run records it (ticket #58)."""
    return {
        "rate": resolved / total,
        "resolved": resolved,
        "total": total,
        "by_outcome": {
            "decoded": 14,
            "documented-negative": 3,
            "documented-open": 4,
            "candidate": 2,
            "pending-merge": total - resolved,
        },
    }


def synthetic_history() -> list[dict]:
    """The committed history's shape: one accepted baseline, two rejections."""
    return [
        history_row("20261107T205256Z-f4fbe7", "2026-11-07T20:52:56Z", True),
        history_row("20261107T205330Z-31eef6", "2026-11-07T20:53:30Z", False),
        history_row("20261108T190649Z-a5daec", "2026-11-08T19:06:49Z", False),
    ]


def write_history(root: Path, rows: list[dict]) -> Path:
    path = root / "fitness" / "history.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows),
        encoding="utf-8",
    )
    return path


# --- rendering: the two shields-endpoint JSON files -------------------------


def test_latest_endpoint_json_shows_the_last_accepted_run(tmp_path: Path) -> None:
    # Rejected runs never move the accepted baseline (ADR-0001), so the
    # badge reads the last ACCEPTED row, not the last row.
    history = write_history(tmp_path, synthetic_history())
    endpoint = json.loads(publish.render_files(history)[publish.LATEST_FILENAME])
    assert endpoint == {
        "schemaVersion": 1,
        "label": "L1 clean-parse (Dev)",
        "message": "99.66%",
        "color": "brightgreen",
    }


def test_history_json_lists_accepted_runs_oldest_to_newest(tmp_path: Path) -> None:
    history = write_history(
        tmp_path,
        [
            history_row("20261107T205256Z-f4fbe7", "2026-11-07T20:52:56Z", True),
            history_row("20261107T205330Z-31eef6", "2026-11-07T20:53:30Z", False),
            history_row("20261108T190649Z-a5daec", "2026-11-08T19:06:49Z", True, dev=(1749, 1751)),
        ],
    )
    document = json.loads(publish.render_files(history)[publish.HISTORY_FILENAME])
    assert document["schema_version"] == 1
    assert document["source"] == "fitness/history.jsonl"
    assert [run["run_id"] for run in document["runs"]] == [
        "20261107T205256Z-f4fbe7",
        "20261108T190649Z-a5daec",
    ]
    assert [run["timestamp"] for run in document["runs"]] == [
        "2026-11-07T20:52:56Z",
        "2026-11-08T19:06:49Z",
    ]
    assert document["runs"][0]["dev"] == {"clean": 1745, "total": 1751, "pct": 99.66}
    assert document["runs"][1]["dev"] == {"clean": 1749, "total": 1751, "pct": 99.89}


def test_render_is_deterministic(tmp_path: Path) -> None:
    # Idempotence precondition: same input history -> byte-identical files.
    history = write_history(tmp_path, synthetic_history())
    assert publish.render_files(history) == publish.render_files(history)


def test_history_json_carries_the_l2_series_next_to_l1(tmp_path: Path) -> None:
    # Ticket #33: the trend gains the L2 pass/total series per accepted
    # run; pre-G5 rows publish as a null entry. The badge stays L1.
    history = write_history(
        tmp_path,
        [
            history_row("20261107T205256Z-f4fbe7", "2026-11-07T20:52:56Z", True),
            history_row(
                "20261109T100000Z-abcdef",
                "2026-11-09T10:00:00Z",
                True,
                dev=(1749, 1751),
                l2=(1096, 1377, 60, 61),
            ),
        ],
    )
    document = json.loads(publish.render_files(history)[publish.HISTORY_FILENAME])
    assert document["runs"][0]["l2"] is None
    assert document["runs"][1]["l2"] == {
        "dev": {"pass": 1096, "total": 1377, "pct": 79.59},
        "held-out": {"pass": 60, "total": 61, "pct": 98.36},
    }

    endpoint = json.loads(publish.render_files(history)[publish.LATEST_FILENAME])
    assert endpoint["label"] == "L1 clean-parse (Dev)"  # one headline per level


def test_accepted_row_with_bad_l2_counts_fails_closed(tmp_path: Path) -> None:
    row = history_row(
        "20261109T100000Z-abcdef", "2026-11-09T10:00:00Z", True, l2=(2000, 1377, 60, 61)
    )
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="invalid L2 dev pass/total"):
        publish.render_files(history)


def test_accepted_row_with_malformed_l2_object_fails_closed(tmp_path: Path) -> None:
    row = history_row("20261109T100000Z-abcdef", "2026-11-09T10:00:00Z", True)
    row["scalars"]["L2"] = {"dev": {"clean": 1, "total": 2}}  # L1-shaped, not pass/total
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="invalid L2 dev pass/total"):
        publish.render_files(history)


def test_history_json_carries_the_l3_scalar_next_to_l1_and_l2(tmp_path: Path) -> None:
    # Ticket #58: the trend gains the single-valued L3 construct-coverage
    # block for rows that carry it; pre-#58 rows publish a null entry. The
    # badge stays L1 (one headline per level, ADR-0001).
    history = write_history(
        tmp_path,
        [
            history_row("20261113T231506Z-c2ab64", "2026-11-13T23:15:06Z", True),
            history_row(
                "20261118T120000Z-abcdef",
                "2026-11-18T12:00:00Z",
                True,
                dev=(1746, 1751),
                l3=l3_block(),
            ),
        ],
    )
    document = json.loads(publish.render_files(history)[publish.HISTORY_FILENAME])
    assert document["runs"][0]["l3"] is None
    assert document["runs"][1]["l3"] == {
        "resolved": 23,
        "total": 23,
        "pct": 100.0,
        "by_outcome": l3_block()["by_outcome"],
    }
    # L3 has no split: one scalar, never a dev/held-out pair.
    assert "dev" not in document["runs"][1]["l3"]
    assert "held-out" not in document["runs"][1]["l3"]

    endpoint = json.loads(publish.render_files(history)[publish.LATEST_FILENAME])
    assert endpoint["label"] == "L1 clean-parse (Dev)"


def test_accepted_row_with_bad_l3_counts_fails_closed(tmp_path: Path) -> None:
    row = history_row(
        "20261118T120000Z-abcdef", "2026-11-18T12:00:00Z", True,
        l3=l3_block(resolved=24, total=23),
    )
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="invalid L3 resolved/total"):
        publish.render_files(history)


def test_accepted_row_with_missing_l3_counts_fails_closed(tmp_path: Path) -> None:
    block = l3_block()
    del block["resolved"]
    row = history_row(
        "20261118T120000Z-abcdef", "2026-11-18T12:00:00Z", True, l3=block
    )
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="invalid L3 resolved/total"):
        publish.render_files(history)


def test_accepted_row_with_malformed_l3_outcome_counts_fails_closed(
    tmp_path: Path,
) -> None:
    block = l3_block()
    block["by_outcome"] = {"decoded": "many"}
    row = history_row(
        "20261118T120000Z-abcdef", "2026-11-18T12:00:00Z", True, l3=block
    )
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="invalid L3 by_outcome"):
        publish.render_files(history)


def test_badge_color_bands(tmp_path: Path) -> None:
    assert publish._badge_color(99.0) == publish.COLOR_GOOD
    assert publish._badge_color(90.0) == publish.COLOR_MID
    assert publish._badge_color(89.9) == publish.COLOR_BAD


# --- fail-closed behavior ----------------------------------------------------


def test_history_without_accepted_run_fails_closed(tmp_path: Path) -> None:
    history = write_history(
        tmp_path, [history_row("20261107T205330Z-31eef6", "2026-11-07T20:53:30Z", False)]
    )
    with pytest.raises(publish.PublishError, match="no accepted run"):
        publish.render_files(history)


def test_corrupt_history_line_fails_closed(tmp_path: Path) -> None:
    history = write_history(tmp_path, synthetic_history())
    corrupted = history.read_text(encoding="utf-8") + "{not json\n"
    history.write_text(corrupted, encoding="utf-8")
    with pytest.raises(publish.PublishError, match="not valid JSON"):
        publish.render_files(history)


def test_accepted_row_without_dev_scalar_fails_closed(tmp_path: Path) -> None:
    row = history_row("20261107T205256Z-f4fbe7", "2026-11-07T20:52:56Z", True)
    row["scalars"]["L1"] = None  # a future row before L1 exists must not publish
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="no L1 dev scalar"):
        publish.render_files(history)


def test_accepted_row_with_bad_counts_fails_closed(tmp_path: Path) -> None:
    row = history_row("20261107T205256Z-f4fbe7", "2026-11-07T20:52:56Z", True, dev=(1751, 1750))
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="invalid L1 dev clean/total"):
        publish.render_files(history)


def test_out_of_order_accepted_timestamps_fail_closed(tmp_path: Path) -> None:
    # The trend JSON promises oldest-to-newest: an append-order violation is
    # a hard error, never a mislabeled publication (A6 review F3).
    history = write_history(
        tmp_path,
        [
            history_row("20261108T190649Z-a5daec", "2026-11-08T19:06:49Z", True, dev=(1748, 1751)),
            history_row("20261107T205256Z-f4fbe7", "2026-11-07T20:52:56Z", True),
        ],
    )
    with pytest.raises(publish.PublishError, match="not append-ordered"):
        publish.render_files(history)


def test_malformed_accepted_timestamp_fails_closed(tmp_path: Path) -> None:
    row = history_row("20261107T205256Z-f4fbe7", "not-a-date", True)
    history = write_history(tmp_path, [row])
    with pytest.raises(publish.PublishError, match="invalid history timestamp"):
        publish.render_files(history)


# --- the badge and the README agree -----------------------------------------


def test_readme_badge_reads_the_emitted_endpoint_file() -> None:
    readme = (SCRIPT_PATH.parents[1] / "README.md").read_text(encoding="utf-8")
    badge_url = (
        "https://raw.githubusercontent.com/MadManJohnSmith/cardis/"
        f"gh-pages/{publish.LATEST_FILENAME}"
    )
    badge = f"https://img.shields.io/endpoint?url={badge_url}"
    assert badge in readme
    # The provenance note travels with the badge: its heading-bounded
    # section links to docs/results.md, and that page's "How the numbers are
    # kept" section explains the endpoint, so a badge moved elsewhere cannot
    # leave a lone endpoint reference the docs no longer explain.
    at = readme.index(badge)
    start = readme.rfind("\n## ", 0, at)
    end = readme.find("\n## ", at)
    section = readme[start if start >= 0 else 0 : end if end >= 0 else len(readme)]
    assert "](docs/results.md)" in section
    results = (SCRIPT_PATH.parents[1] / "docs" / "results.md").read_text(encoding="utf-8")
    start = results.index("\n## How the numbers are kept")
    end = results.find("\n## ", start + 1)
    kept = results[start : end if end >= 0 else len(results)]
    # The one-line local-only doc names the script and the convention.
    assert "scripts/publish_fitness.py" in kept
    assert "ADR-0003" in kept


# --- the site/ landing page rides along --------------------------------------


def test_site_payload_token_replacement_is_byte_exact(tmp_path: Path) -> None:
    """The token swap touches only the token — no parsing, no spill.

    The committed payload placeholder is null behind a marker comment;
    the rewrite replaces the exact byte sequence, so a rendered history
    whose own strings contain ';' or quotes stays inert, and statements
    around the assignment survive untouched.
    """
    runs = publish._accepted_runs(
        publish.read_history(SCRIPT_PATH.parents[1] / "fitness" / "history.jsonl")
    )
    fresh = json.dumps(publish._history_document(runs), separators=(",", ":"))
    site = tmp_path / publish.SITE_DIRNAME
    site.mkdir()
    (site / "fitness.js").write_text(
        f"x = 1; window.FITNESS_HISTORY = {publish.HISTORY_TOKEN}; y = 2;\n",
        encoding="utf-8",
    )
    text = publish._site_files(tmp_path, runs)["fitness.js"].decode("utf-8")
    assert text == f"x = 1; window.FITNESS_HISTORY = {fresh}; y = 2;\n"
    assert publish.HISTORY_TOKEN not in text


def test_site_file_without_the_token_publishes_verbatim(tmp_path: Path) -> None:
    runs = publish._accepted_runs(
        publish.read_history(SCRIPT_PATH.parents[1] / "fitness" / "history.jsonl")
    )
    site = tmp_path / publish.SITE_DIRNAME
    site.mkdir()
    (site / "about.html").write_text('<p>fresh; quoted "; "</p>\n', encoding="utf-8")
    files = publish._site_files(tmp_path, runs)
    assert files["about.html"] == b'<p>fresh; quoted "; "</p>\n'


# --- the branch: plumbing against a scratch bare origin ----------------------

requires_git = pytest.mark.skipif(shutil.which("git") is None, reason="git is not available")


def run_git(*args: str) -> str:
    # A pre-push hook exports GIT_DIR; without stripping it these scratch-repo
    # calls would act on the hook's repository instead of tmp_path.
    env = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        }
    }
    proc = subprocess.run(["git", *args], check=True, capture_output=True, env=env)
    return proc.stdout.decode("utf-8").strip()


@requires_git
def test_publish_to_scratch_origin_is_idempotent(tmp_path: Path, monkeypatch, capsys) -> None:
    """Two runs over the same history leave a byte-identical branch tree (AC 3).

    The scratch origin is a bare repo under tmp_path and the repo under
    test is a git init under tmp_path — the real remote is never touched.
    """
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    history = write_history(repo, synthetic_history())
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    assert publish.main(["--remote", str(origin)]) == 0
    capsys.readouterr()
    head1 = run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages")
    tree1 = run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages^{tree}")
    names = run_git("-C", str(origin), "ls-tree", "--name-only", "refs/heads/gh-pages")
    assert sorted(names.splitlines()) == [
        ".nojekyll",
        "fitness-history.json",
        "fitness-latest.json",
    ]
    endpoint = json.loads(
        run_git("-C", str(origin), "show", f"refs/heads/gh-pages:{publish.LATEST_FILENAME}")
    )
    assert endpoint["message"] == "99.66%"

    # Second run over the same history: a no-op — same head, same tree.
    assert publish.main(["--remote", str(origin)]) == 0
    assert "already up to date" in capsys.readouterr().out
    assert run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages") == head1
    assert run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages^{tree}") == tree1

    # A newly accepted row changes the tree exactly once — appended to the
    # trend, never duplicated.
    newer = history_row("20261109T100000Z-abcdef", "2026-11-09T10:00:00Z", True, dev=(1748, 1751))
    with history.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(newer, separators=(",", ":")) + "\n")
    assert publish.main(["--remote", str(origin)]) == 0
    capsys.readouterr()
    tree3 = run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages^{tree}")
    assert tree3 != tree1
    trend = json.loads(
        run_git("-C", str(origin), "show", f"refs/heads/gh-pages:{publish.HISTORY_FILENAME}")
    )
    assert [run["run_id"] for run in trend["runs"]] == [
        "20261107T205256Z-f4fbe7",
        "20261109T100000Z-abcdef",
    ]


@requires_git
def test_fresh_clone_adopts_the_remote_branch(tmp_path: Path, monkeypatch) -> None:
    # A clone without a local gh-pages ref fetches the remote branch as the
    # parent, so repeat runs from fresh clones keep one publication history.
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    first = tmp_path / "first"
    write_history(first, synthetic_history())
    run_git("init", str(first))
    monkeypatch.chdir(first)
    assert publish.main(["--remote", str(origin)]) == 0
    head1 = run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages")

    second = tmp_path / "second"
    write_history(second, synthetic_history())
    run_git("init", str(second))
    monkeypatch.chdir(second)
    assert publish.main(["--remote", str(origin)]) == 0
    assert run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages") == head1


@requires_git
def test_no_push_builds_the_local_ref_only(tmp_path: Path, monkeypatch, capsys) -> None:
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    write_history(repo, synthetic_history())
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    assert publish.main(["--remote", str(origin), "--no-push"]) == 0
    assert "not pushed" in capsys.readouterr().out
    # The local ref exists with the rendered tree; the origin stays empty.
    assert len(run_git("ls-remote", str(origin))) == 0
    names = run_git("ls-tree", "--name-only", "refs/heads/gh-pages")
    assert sorted(names.splitlines()) == [
        ".nojekyll",
        "fitness-history.json",
        "fitness-latest.json",
    ]


@requires_git
def test_stale_remote_is_republished_on_a_no_op_run(tmp_path: Path, monkeypatch, capsys) -> None:
    """A local no-op run still syncs a stale remote (A6 review F1).

    A --no-push build followed by a real run must republish the local head
    to the empty/outdated origin instead of reporting up-to-date against
    it — otherwise a failed push could leave the badge stale indefinitely.
    """
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    write_history(repo, synthetic_history())
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    # Build locally only: the origin stays empty.
    assert publish.main(["--remote", str(origin), "--no-push"]) == 0
    capsys.readouterr()
    assert len(run_git("ls-remote", str(origin))) == 0

    # The next real run's tree matches the local branch but the remote is
    # stale: the local head is republished, not reported up to date.
    assert publish.main(["--remote", str(origin)]) == 0
    assert "republished" in capsys.readouterr().out
    head = run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages")
    assert head == run_git("rev-parse", "refs/heads/gh-pages")

    # Once the remote agrees, the same run is a true no-op again.
    assert publish.main(["--remote", str(origin)]) == 0
    assert "already up to date" in capsys.readouterr().out
    assert run_git("-C", str(origin), "rev-parse", "refs/heads/gh-pages") == head


# --- the site/ landing on the branch (needs git plumbing) ---------------------


def write_site(root: Path, fitness_js: str | None = None) -> Path:
    """A minimal landing tree: one root page, one nested asset, the payload."""
    site = root / publish.SITE_DIRNAME
    (site / "assets").mkdir(parents=True, exist_ok=True)
    (site / "fitness.js").write_text(
        fitness_js or f"window.FITNESS_HISTORY = {publish.HISTORY_TOKEN};\n",
        encoding="utf-8",
    )
    (site / "index.html").write_text(
        '<!DOCTYPE html><html><head><script src="fitness.js"></script></head>'
        "<body>landing</body></html>\n",
        encoding="utf-8",
    )
    (site / "assets" / "note.txt").write_text("verbatim asset\n", encoding="utf-8")
    return site


@requires_git
def test_site_landing_publishes_with_fresh_history_payload(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """site/ joins the tree; the history token is replaced with fresh data.

    The null token must not survive publication: it is swapped for the
    freshly rendered history document, while every other site file
    (including nested assets) publishes verbatim.
    """
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    write_history(repo, synthetic_history())
    write_site(repo)
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    assert publish.main(["--remote", str(origin)]) == 0
    names = run_git("-C", str(origin), "ls-tree", "-r", "--name-only", "refs/heads/gh-pages")
    assert sorted(names.splitlines()) == [
        ".nojekyll",
        "assets/note.txt",
        "fitness-history.json",
        "fitness-latest.json",
        "fitness.js",
        "index.html",
    ]
    js = run_git("-C", str(origin), "show", "refs/heads/gh-pages:fitness.js")
    assert publish.HISTORY_TOKEN not in js
    payload = json.loads(
        js.split("window.FITNESS_HISTORY = ", 1)[1].strip().rstrip(";")
    )
    # synthetic_history carries one accepted row and two rejections.
    assert [run["run_id"] for run in payload["runs"]] == ["20261107T205256Z-f4fbe7"]
    asset = run_git("-C", str(origin), "show", "refs/heads/gh-pages:assets/note.txt")
    assert asset == "verbatim asset"
    assert "+ 3 site file(s)" in capsys.readouterr().out

    # Same history + same site: a no-op — the injected tree is deterministic.
    assert publish.main(["--remote", str(origin)]) == 0
    assert "already up to date" in capsys.readouterr().out


@requires_git
def test_empty_site_dir_publishes_the_historical_tree(tmp_path: Path, monkeypatch) -> None:
    """An empty site/ is no signal to fail: the three generated files alone."""
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    write_history(repo, synthetic_history())
    (repo / publish.SITE_DIRNAME).mkdir()
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    assert publish.main(["--remote", str(origin)]) == 0
    names = run_git("-C", str(origin), "ls-tree", "--name-only", "refs/heads/gh-pages")
    assert sorted(names.splitlines()) == [
        ".nojekyll",
        "fitness-history.json",
        "fitness-latest.json",
    ]


@requires_git
def test_format_docs_publish_under_format_for_the_portal(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """docs/format/*.md rides along under format/ so the site can render it."""
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    write_history(repo, synthetic_history())
    write_site(repo)
    docs = repo / publish.FORMAT_DOCS_DIRNAME
    docs.mkdir(parents=True)
    (docs / "header.md").write_text("# Header\n\nbyte-ranged laws.\n", encoding="utf-8")
    (docs / "notes.txt").write_text("non-markdown, not published\n", encoding="utf-8")
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    assert publish.main(["--remote", str(origin)]) == 0
    names = run_git("-C", str(origin), "ls-tree", "-r", "--name-only", "refs/heads/gh-pages")
    assert "format/header.md" in names.splitlines()
    assert "format/notes.txt" not in names.splitlines()
    doc = run_git("-C", str(origin), "show", "refs/heads/gh-pages:format/header.md")
    assert doc == "# Header\n\nbyte-ranged laws."  # run_git strips the trailing newline
    out = capsys.readouterr().out
    assert "+ 3 site file(s)" in out and "+ 1 format doc(s)" in out


@requires_git
def test_project_docs_publish_under_docs_for_the_site(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """The results page and docs hub render docs/*.md published under docs/."""
    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    write_history(repo, synthetic_history())
    write_site(repo)
    (repo / "docs").mkdir(parents=True, exist_ok=True)
    (repo / "docs" / "results.md").write_text("# Full results\n", encoding="utf-8")
    (repo / "docs" / "private-notes.md").write_text("# not listed\n", encoding="utf-8")
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    assert publish.main(["--remote", str(origin)]) == 0
    names = run_git("-C", str(origin), "ls-tree", "-r", "--name-only", "refs/heads/gh-pages").splitlines()
    assert "docs/results.md" in names
    assert "docs/private-notes.md" not in names
    assert "docs/architecture.md" not in names  # absent sources are skipped
    out = capsys.readouterr().out
    assert "+ 1 project doc(s)" in out


@requires_git
def test_user_guide_docs_are_registered_and_published(
    tmp_path: Path, monkeypatch
) -> None:
    """All four user-guide docs are listed in PROJECT_DOCS, committed, and published."""
    expected = (
        "docs/viewer-manual.md",
        "docs/supported-formats.md",
        "docs/cli-reference.md",
        "docs/troubleshooting.md",
    )
    repo_root = SCRIPT_PATH.parents[1]
    for rel in expected:
        assert rel in publish.PROJECT_DOCS, f"{rel} missing from PROJECT_DOCS"
        assert (repo_root / rel).is_file(), f"{rel} missing from repository"

    origin = tmp_path / "origin.git"
    run_git("init", "--bare", str(origin))
    repo = tmp_path / "repo"
    write_history(repo, synthetic_history())
    write_site(repo)
    (repo / "docs").mkdir(parents=True, exist_ok=True)
    for rel in expected:
        (repo / rel).write_text(f"# {rel}\n", encoding="utf-8")
    run_git("init", str(repo))
    monkeypatch.chdir(repo)

    assert publish.main(["--remote", str(origin)]) == 0
    names = run_git("-C", str(origin), "ls-tree", "-r", "--name-only", "refs/heads/gh-pages").splitlines()
    for rel in expected:
        assert rel in names, f"{rel} not published to gh-pages"


def test_heldout_v2_token_is_replaced_by_the_latest_row(tmp_path: Path) -> None:
    """The site's never-seen-parts figure comes from fitness/heldout-v2/history.jsonl."""
    repo = tmp_path / "repo"
    site = repo / publish.SITE_DIRNAME
    site.mkdir(parents=True)
    (site / "fitness.js").write_text("window.HELDOUT_V2 = " + publish.HELDOUT_V2_TOKEN + ";\n", encoding="utf-8")
    hist = repo / publish.HELDOUT_V2_HISTORY
    hist.parent.mkdir(parents=True)
    hist.write_text(
        json.dumps({"run_id": "old", "timestamp": "2026-11-01T00:00:00Z", "parts": 10, "owners": 2,
                    "L2": {"pass": 5, "total": 10}}) + "\n" +
        json.dumps({"run_id": "new", "timestamp": "2026-11-29T18:03:34Z", "parts": 319, "owners": 26,
                    "L2": {"pass": 292, "total": 319}}) + "\n",
        encoding="utf-8",
    )
    blob = publish._site_files(repo, [])["fitness.js"].decode("utf-8")
    doc = json.loads(blob[len("window.HELDOUT_V2 = "):].rstrip().rstrip(";"))
    assert doc["run_id"] == "new"
    assert doc["l2"] == {"pass": 292, "total": 319, "pct": 91.54}
    assert doc["owners"] == 26


def test_heldout_v2_token_publishes_null_without_the_series(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    site = repo / publish.SITE_DIRNAME
    site.mkdir(parents=True)
    (site / "fitness.js").write_text("x = " + publish.HELDOUT_V2_TOKEN + ";", encoding="utf-8")
    assert publish._site_files(repo, [])["fitness.js"] == b"x = null;"


def test_baselines_token_is_replaced_by_the_locked_figures(tmp_path: Path) -> None:
    """The site's exact STEP figures come from fitness/baselines.json."""
    repo = tmp_path / "repo"
    site = repo / publish.SITE_DIRNAME
    site.mkdir(parents=True)
    (site / "fitness.js").write_text("window.BASELINES = " + publish.BASELINES_TOKEN + ";\n", encoding="utf-8")
    (repo / "fitness").mkdir()
    (repo / publish.BASELINES).write_text(json.dumps({"schema": "fitness-baselines-v0", "baselines": [
        {"id": "exact-dev", "count": 609, "total": 1381, "pct": "44.10", "measured": "2026-12-13", "status": "current"},
        {"id": "exact-old", "count": 530, "total": 1381, "pct": "38.38", "measured": "2026-12-09",
         "status": "superseded", "superseded_by": "exact-dev"},
    ]}), encoding="utf-8")
    blob = publish._site_files(repo, [])["fitness.js"].decode("utf-8")
    doc = json.loads(blob[len("window.BASELINES = "):].rstrip().rstrip(";"))
    assert doc["exact-dev"] == {"count": 609, "total": 1381, "pct": "44.10", "measured": "2026-12-13", "status": "current"}
    assert doc["exact-old"]["superseded_by"] == "exact-dev"


def test_baselines_token_publishes_null_without_the_file(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    site = repo / publish.SITE_DIRNAME
    site.mkdir(parents=True)
    (site / "fitness.js").write_text("x = " + publish.BASELINES_TOKEN + ";", encoding="utf-8")
    assert publish._site_files(repo, [])["fitness.js"] == b"x = null;"
