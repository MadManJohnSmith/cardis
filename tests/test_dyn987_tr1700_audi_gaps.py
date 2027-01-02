import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/triage"))

import build_dyn987_tr1700_audi_gaps as dyn987


def test_every_oracle_face_is_matched_or_has_one_reason():
    table = dyn987.rows("dyn-987-tr1700-products.csv")
    assert len(table) == 730
    assert sum(int(r["oracle_faces"]) for r in table) == 442668
    for r in table:
        unmatched = int(r["unmatched_faces"])
        assert int(r["matched_faces"]) + unmatched == int(r["oracle_faces"])
        assert sum(int(r[k]) for k in dyn987.REASONS) == unmatched
        assert r["other_reason"] == "0"


def test_every_assignment_without_an_export_names_its_cause():
    table = dyn987.rows("dyn-987-tr1700-assignments.csv")
    assert len(table) == 710
    assert all(r["cause"] for r in table if r["status"] != "exported")


def test_each_missing_audi_triangle_would_be_the_third_use_of_an_edge():
    for r in dyn987.rows("dyn-987-audi-missing-triangles.csv"):
        ours = map(int, r["export_edge_uses"].split(";"))
        theirs = map(int, r["reference_edge_uses"].split(";"))
        assert any(a == 2 and b > 2 for a, b in zip(ours, theirs, strict=True))
