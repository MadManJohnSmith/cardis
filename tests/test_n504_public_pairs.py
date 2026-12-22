"""N-504 and N-806 (#885, #929): the public listing, its pairs and the committed CSVs."""

from __future__ import annotations

import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import n504_public_pairs as public  # noqa: E402
import n806_public_search as search  # noqa: E402

from fixtures_gen import build_fixture  # noqa: E402
from test_spec_tree import parameter  # noqa: E402

A, B, C, HELD = ("a" * 40, "b" * 40, "c" * 40, "d" * 40)
LOG = (
    f"@{'2' * 40} {'1' * 40}|2020-01-02T00:00:00+00:00\n\n"
    f":100644 100644 {A} {B} M\tdir/My part.CATPart\n"
    f"@{'3' * 40} {'2' * 40} {'0' * 40}|2020-01-03T00:00:00+00:00\n\n"
    f":100644 100644 {B} {A} M\tdir/My part.CATPart\n"
)


def _repo(name: str, blob: str, log: str = LOG) -> dict[str, object]:
    return {"repo": name, "parts": [("x.CATPart", blob)], "rev": search.parse_log(log)}


def test_the_tree_and_the_log_keep_names_with_spaces() -> None:
    tree = f"100644 blob {A}\tdir/My part.CATPart\n100644 blob {B}\tREADME.md\n"
    assert search.parse_tree(tree) == [("dir/My part.CATPart", A)]
    assert search.parse_log(LOG)[0] == [
        "2" * 40, "1" * 40, "2020-01-02T00:00:00+00:00", "dir/My part.CATPart", A, B,
    ]


def test_a_pair_counts_once_in_both_directions_and_across_repositories() -> None:
    (pair,) = public.pairs([_repo("x/one", A), _repo("y/copy", A)], {HELD})
    assert (pair["repo"], pair["commit_a"], pair["commit_b"]) == ("x/one", "1" * 40, "2" * 40)


@pytest.mark.parametrize("where", ["tree", "history"])
def test_a_repository_with_a_held_out_blob_is_left_out_whole(where: str) -> None:
    if where == "tree":
        repo = _repo("x/one", HELD)
    else:
        repo = _repo("x/one", A, LOG + f":100644 100644 {HELD} {C} M\told.CATPart\n")
    assert public.pairs([repo], {HELD}) == []


def test_locate_gives_the_offset_of_the_value() -> None:
    data = build_fixture() + parameter("Hole_Depth", 7.25)
    value, offset, copies = public.locate(data, "Hole_Depth")
    assert (value, copies) == (7.25, 1)
    assert data[offset : offset + 8] == struct.pack("<d", 7.25)


def test_the_committed_lists_are_consistent() -> None:
    assert search.main(["--check"]) == 0
    assert public.main(["--check"]) == 0
