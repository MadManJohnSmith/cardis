"""Runs the fitness gate must not trust: absent files, a glued history line."""

from __future__ import annotations

import json
from pathlib import Path

from catpart.fitness.history import REASON_REJECTED_UNMEASURED
from test_fitness_runner import (
    clean_bytes,
    history_lines,
    main_fitness_quiet,
    manifest_row,
    write_manifest,
)


def _corpus(root: Path, build_catpart, *, absent: str | None = None) -> None:
    data = clean_bytes(build_catpart)
    rows = []
    for name, split in (("dev-a", "dev"), ("held-a", "held-out")):
        row = manifest_row(name, split, data + name.encode())
        rows.append(row)
        if name != absent:
            path = root / row["local_path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data + name.encode())
    write_manifest(root, rows)


def test_a_run_without_a_split_is_not_a_baseline(
    tmp_path, build_catpart, capsys, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _corpus(tmp_path, build_catpart, absent="dev-a")

    assert main_fitness_quiet(capsys)[0] == 0
    row = history_lines(tmp_path)[-1]
    assert row["accepted"] is False
    assert row["no_regret"]["reason"] == REASON_REJECTED_UNMEASURED


def test_a_complete_run_after_it_is_the_first_baseline(
    tmp_path, build_catpart, capsys, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _corpus(tmp_path, build_catpart, absent="held-a")
    assert main_fitness_quiet(capsys)[0] == 0
    _corpus(tmp_path, build_catpart)

    assert main_fitness_quiet(capsys)[0] == 0
    first, second = history_lines(tmp_path)
    assert first["accepted"] is False
    assert second["accepted"] is True
    assert second["baseline_run_id"] is None


def test_a_history_without_a_final_newline_stays_one_row_per_line(
    tmp_path, build_catpart, capsys, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _corpus(tmp_path, build_catpart)
    assert main_fitness_quiet(capsys)[0] == 0
    history = tmp_path / "fitness" / "history.jsonl"
    history.write_bytes(history.read_bytes().rstrip(b"\n"))

    assert main_fitness_quiet(capsys)[0] == 0
    assert len(history_lines(tmp_path)) == 2


def test_a_file_with_other_bytes_is_not_scored(
    tmp_path, build_catpart, capsys, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _corpus(tmp_path, build_catpart)
    (tmp_path / "corpus" / "fixture" / "parts" / "dev-a.CATPart").write_bytes(
        clean_bytes(build_catpart) + b"other"
    )

    code, out, err = main_fitness_quiet(capsys)
    assert code == 0, err
    row = history_lines(tmp_path)[-1]
    report = json.loads((tmp_path / "fitness" / row["report"]).read_text(encoding="utf-8"))
    (record,) = [r for r in report["files"] if r["classification"] == "unavailable"]
    assert "sha256 differs" in record["error"]
    assert report["splits"]["dev"]["clean"] == 0
    assert row["accepted"] is False


def test_a_partly_measured_split_is_not_a_new_baseline(
    tmp_path, build_catpart, capsys, monkeypatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _corpus(tmp_path, build_catpart)
    assert main_fitness_quiet(capsys)[0] == 0
    data = clean_bytes(build_catpart)
    rows = [
        manifest_row(name, split, data + name.encode())
        for name, split in (("dev-a", "dev"), ("dev-absent", "dev"), ("held-a", "held-out"))
    ]
    write_manifest(tmp_path, rows)

    assert main_fitness_quiet(capsys)[0] == 0
    first, second = history_lines(tmp_path)
    assert second["accepted"] is False
    assert second["baseline_run_id"] == first["run_id"]
    assert second["no_regret"]["reason"] == REASON_REJECTED_UNMEASURED
