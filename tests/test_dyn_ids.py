"""Tests for the dyn id registry, allocator and uniqueness check (N-933, #949).

The first tests run the check on this repo, so CI fails when a merged note
reuses a dyn id outside its family.  The rest build small trees and git
repos under tmp_path, so they do not depend on the notes of this repo.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "agents"))

import dyn_ids  # noqa: E402

HEADER = ",".join(dyn_ids.COLUMNS) + "\n"


# --- this repo --------------------------------------------------------------


def test_repo_has_no_dyn_id_reuse_outside_its_family() -> None:
    assert dyn_ids.check(ROOT) == []


def test_repo_csv_is_canonical() -> None:
    text = (ROOT / dyn_ids.CSV_PATH).read_text(encoding="utf-8")
    assert dyn_ids.dump(dyn_ids.load(ROOT)) == text


def test_dyn_130_is_recorded_as_a_historical_collision() -> None:
    rows = [r for r in dyn_ids.load(ROOT) if r.id == 130]
    assert len(rows) == 2
    assert len({r.family for r in rows}) == 2
    assert {r.collision for r in rows} == {dyn_ids.HISTORICAL}
    for r in rows:
        assert (ROOT / r.note).is_file()


# --- synthetic trees --------------------------------------------------------


def _tree(tmp_path: Path, notes: dict[str, str], csv_rows: list[str] | None = None) -> Path:
    ev = tmp_path / "docs" / "evidence"
    ev.mkdir(parents=True)
    for name, text in notes.items():
        (ev / name).write_text(text, encoding="utf-8")
    if csv_rows is not None:
        (ev / "dyn-ids.csv").write_text(HEADER + "".join(r + "\n" for r in csv_rows), encoding="utf-8")
    return tmp_path


def test_note_id_prefers_the_file_name_then_the_title() -> None:
    assert dyn_ids.note_id("2026-12-12-dyn-208-dyn174-recount.md", "# x (dyn-5)") == 208
    assert dyn_ids.note_id("2026-12-07-cgmgeom.md", "intro\n# CGMGeom (dyn-38, 2026-12-07)\n") == 38
    assert dyn_ids.note_id("2026-12-07-cgmgeom.md", "# CGMGeom\ndyn-38 later\n") is None


def test_fresh_ids_pass_without_rows(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"2026-12-14-dyn-900-a.md": "# a\n", "2026-12-14-dyn-901-b.md": "# b\n"})
    assert dyn_ids.check(root) == []


def test_unrecorded_reuse_fails(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"2026-12-14-dyn-900-a.md": "# a\n", "2026-12-15-dyn-900-b.md": "# b\n"},
        ["900,dyn-900-a,docs/evidence/2026-12-14-dyn-900-a.md,,2026-12-14,"],
    )
    errors = dyn_ids.check(root)
    assert len(errors) == 1
    assert "2026-12-15-dyn-900-b.md: reuses dyn-900" in errors[0]


def test_two_new_notes_on_one_id_fail(tmp_path: Path) -> None:
    root = _tree(tmp_path, {"2026-12-14-dyn-900-a.md": "# a\n", "2026-12-14-dyn-900-b.md": "# b\n"})
    assert len(dyn_ids.check(root)) == 2


def test_recorded_family_passes_and_mixed_families_fail(tmp_path: Path) -> None:
    notes = {"2026-12-14-dyn-900-phase1.md": "# a\n", "2026-12-15-dyn-900-phase2.md": "# b\n"}
    same = _tree(
        tmp_path / "same",
        notes,
        [
            "900,dyn-900,docs/evidence/2026-12-14-dyn-900-phase1.md,,2026-12-14,",
            "900,dyn-900,docs/evidence/2026-12-15-dyn-900-phase2.md,,2026-12-15,",
        ],
    )
    assert dyn_ids.check(same) == []
    mixed = _tree(
        tmp_path / "mixed",
        notes,
        [
            "900,dyn-900-phase1,docs/evidence/2026-12-14-dyn-900-phase1.md,,2026-12-14,",
            "900,dyn-900-phase2,docs/evidence/2026-12-15-dyn-900-phase2.md,,2026-12-15,",
        ],
    )
    assert any("different families" in e for e in dyn_ids.check(mixed))


def test_historical_collision_passes_only_when_every_row_says_so(tmp_path: Path) -> None:
    notes = {"2026-12-11-dyn-130-a.md": "# a\n", "2026-12-11-dyn-130-b.md": "# b\n"}
    rows = [
        "130,dyn-130-a,docs/evidence/2026-12-11-dyn-130-a.md,,2026-12-11,historical",
        "130,dyn-130-b,docs/evidence/2026-12-11-dyn-130-b.md,,2026-12-11,{}",
    ]
    ok = _tree(tmp_path / "ok", notes, [rows[0], rows[1].format("historical")])
    assert dyn_ids.check(ok) == []
    half = _tree(tmp_path / "half", notes, [rows[0], rows[1].format("")])
    assert any("mark every row" in e for e in dyn_ids.check(half))


def test_a_new_note_on_a_historical_id_still_fails(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"2026-12-11-dyn-130-a.md": "", "2026-12-11-dyn-130-b.md": "", "2026-12-20-dyn-130-c.md": ""},
        [
            "130,dyn-130-a,docs/evidence/2026-12-11-dyn-130-a.md,,2026-12-11,historical",
            "130,dyn-130-b,docs/evidence/2026-12-11-dyn-130-b.md,,2026-12-11,historical",
        ],
    )
    errors = dyn_ids.check(root)
    assert len(errors) == 1 and "2026-12-20-dyn-130-c.md: reuses dyn-130" in errors[0]


@pytest.mark.parametrize("n,date", [(900, "2026-12-11"), (130, "2026-12-20")])
def test_historical_cannot_launder_a_new_collision(tmp_path: Path, n: int, date: str) -> None:
    names = [f"{date}-dyn-{n}-a.md", f"{date}-dyn-{n}-b.md"]
    root = _tree(
        tmp_path,
        dict.fromkeys(names, ""),
        [f"{n},{name[11:-3]},docs/evidence/{name},,{date},historical" for name in names],
    )
    errors = dyn_ids.check(root)
    assert len(errors) == 2 and all("older than the registry" in e for e in errors)


def test_rows_must_match_notes(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {"2026-12-14-dyn-900-a.md": ""},
        [
            "901,dyn-900-a,docs/evidence/2026-12-14-dyn-900-a.md,,2026-12-14,",
            "902,dyn-902-gone,docs/evidence/2026-12-14-dyn-902-gone.md,,2026-12-14,",
            "900,dyn-900-a,docs/evidence/2026-12-14-dyn-900-a.md,,2026-12-14,maybe",
        ],
    )
    errors = "\n".join(dyn_ids.check(root))
    assert "listed as dyn-901 but the note is dyn-900" in errors
    assert "no such dyn note exists" in errors
    assert "listed twice" in errors
    assert "collision must be empty" in errors


def test_update_adds_rows_without_laundering_a_reuse(tmp_path: Path) -> None:
    root = _tree(
        tmp_path,
        {
            "2026-12-14-dyn-900-a.md": "",
            "2026-12-15-dyn-900-b.md": "",
            "2026-12-07-early.md": "# Early (dyn-7, 2026-12-07)\n",
        },
        ["900,dyn-900-a,docs/evidence/2026-12-14-dyn-900-a.md,,2026-12-14,"],
    )
    added = dyn_ids.update(root)
    assert sorted(added) == ["docs/evidence/2026-12-07-early.md", "docs/evidence/2026-12-15-dyn-900-b.md"]
    rows = {r.note: r for r in dyn_ids.load(root)}
    assert rows["docs/evidence/2026-12-07-early.md"].family == "dyn-7-early"
    assert rows["docs/evidence/2026-12-15-dyn-900-b.md"].family == "dyn-900-b"
    assert any("different families" in e for e in dyn_ids.check(root))
    assert dyn_ids.update(root) == []


def test_cli_check_exit_codes(tmp_path: Path) -> None:
    good = _tree(tmp_path / "good", {"2026-12-14-dyn-900-a.md": ""})
    bad = _tree(tmp_path / "bad", {"2026-12-14-dyn-900-a.md": "", "2026-12-14-dyn-900-b.md": ""})
    assert dyn_ids.main(["--check", "--root", str(good)]) == 0
    assert dyn_ids.main(["--check", "--root", str(bad)]) == 1


# --- the allocator ----------------------------------------------------------


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd, check=True, capture_output=True,
    )


def _commit_all(repo: Path, msg: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    """A clone of a bare `origin` whose main holds two notes."""
    origin, seed, work = tmp_path / "origin.git", tmp_path / "seed", tmp_path / "work"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    _git(tmp_path, "clone", "-q", str(origin), str(seed))
    _tree(seed, {"2026-12-14-dyn-900-a.md": "", "2026-12-07-early.md": "# Early (dyn-7)\n"})
    _commit_all(seed, "seed")
    _git(seed, "push", "-q", "origin", "HEAD:main")
    _git(tmp_path, "clone", "-q", str(origin), str(work))
    return work


def test_next_counts_every_local_path_and_title(clone: Path) -> None:
    assert dyn_ids.next_free_id(clone, offline=True) == 901
    data = clone / "docs" / "evidence" / "data"
    data.mkdir()
    (data / "dyn-905-checks.csv").write_text("", encoding="utf-8")  # untracked counts too
    assert dyn_ids.next_free_id(clone, offline=True) == 906
    (clone / "docs" / "evidence" / "2026-12-14-late.md").write_text("# Late (dyn-990)\n", encoding="utf-8")
    assert dyn_ids.next_free_id(clone, offline=True) == 991


def test_next_sees_work_merged_and_pushed_since_the_clone(clone: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    (other / "docs" / "evidence" / "2026-12-15-dyn-920-merged.md").write_text("", encoding="utf-8")
    _commit_all(other, "merged on main")
    _git(other, "push", "-q", "origin", "HEAD:main")
    _git(other, "push", "-q", "origin", "HEAD:refs/heads/fleet/dyn-950-in-flight")
    assert dyn_ids.next_free_id(clone, offline=True) == 901
    assert dyn_ids.next_free_id(clone) == 951


def test_next_sees_notes_on_a_branch_with_no_id_in_its_name(clone: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    (other / "docs" / "evidence" / "2026-12-15-dyn-930-wip.md").write_text("", encoding="utf-8")
    _commit_all(other, "unmerged work")
    _git(other, "push", "-q", "origin", "HEAD:refs/heads/wave/some-work")
    refs_before = subprocess.run(
        ["git", "-C", str(clone), "for-each-ref", "refs/remotes"], capture_output=True, text=True
    ).stdout
    assert dyn_ids.next_free_id(clone) == 931
    refs_after = subprocess.run(
        ["git", "-C", str(clone), "for-each-ref", "refs/remotes"], capture_output=True, text=True
    ).stdout
    assert refs_after == refs_before


def test_next_refuses_a_stale_answer_when_origin_is_unreachable(clone: Path) -> None:
    _git(clone, "remote", "set-url", "origin", str(clone.parent / "missing.git"))
    with pytest.raises(SystemExit, match="--offline"):
        dyn_ids.next_free_id(clone)
