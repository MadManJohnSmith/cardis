"""dyn-842 (#816, N-233): verdicts for the 8 no-E5 parts with topology tokens only.

The checks read committed CSVs only (no corpus): the frame against dyn-129,
dyn-151 and dyn-810, each verdict against the measured columns its reason
class requires, and the note's tables against the CSVs.
"""

from __future__ import annotations

import importlib.util
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "build_dyn842", ROOT / "scripts/triage/build_dyn842_no_e5_topology_verdicts.py"
)
assert _spec and _spec.loader
dyn842 = importlib.util.module_from_spec(_spec)
sys.modules["build_dyn842"] = dyn842
_spec.loader.exec_module(dyn842)


def test_builder_check_passes() -> None:
    assert dyn842.main(["--check"]) == 0


def test_frame_and_judgements_hold() -> None:
    rows, nodes, pairs, control = dyn842.load_committed()
    assert dyn842.check_frame(rows, nodes, pairs, control) == []
    assert {r["verdict"] for r in rows} <= {dyn842.NEGATIVE, dyn842.OPEN}
    assert all(r["reopen_criterion"] for r in rows)


def test_anchor_is_a_placed_lattice_of_empty_reps() -> None:
    _rows, nodes, _pairs, _control = dyn842.load_committed()
    by_class = Counter(r["node_class"] for r in nodes)
    assert by_class["list-walk-exact"] == 0
    assert by_class["vertex"] == 0
    placements = [i for i, r in enumerate(nodes) if r["node_class"] == "attribute" and r["bytes"] == "52"]
    for i in placements:
        rep = nodes[i + 1]
        assert rep["node_class"] in ("list-template", "directory")
        assert (rep["f2"], rep["f3"], rep["f4"]) == (nodes[i]["f2"], nodes[i]["f3"], nodes[i]["f4"])


def test_a_judgement_fails_when_its_columns_move() -> None:
    rows, _nodes, pairs, _control = dyn842.load_committed()
    row = dict(next(r for r in rows if r["reason_class"] == "no-face-carrier"))
    assert dyn842.judgement_problems(row, pairs) == []
    assert dyn842.judgement_problems(row | {"seebody_face_candidates": "1"}, pairs)
    seebody = dict(next(r for r in rows if r["reason_class"] == "seebody-variant"))
    assert dyn842.judgement_problems(seebody | {"seebody_scan": "mesh"}, pairs)
    before = dict(next(r for r in rows if r["reason_class"] == "input-state"))
    assert dyn842.judgement_problems(before, pairs) == []
    moved = [p | {"plate_names_before": "1"} for p in pairs]
    assert dyn842.judgement_problems(before, moved)


def test_name_containment_does_not_single_out_the_editplate() -> None:
    _rows, _nodes, pairs, control = dyn842.load_committed()
    for p in pairs:
        if p["relation"] != "create-vs-edit":
            continue
        mine = [c for c in control if c["before_sha12"] == p["before_sha12"]]
        edit = next(c for c in mine if c["sibling_sha12"] == p["after_sha12"])
        others = [c for c in mine if c is not edit]
        assert max(int(c["chunks_shared"]) for c in others) > int(edit["chunks_shared"])
        assert sum(1 for c in mine if c["plate_names_sibling"] == "0") == 1
