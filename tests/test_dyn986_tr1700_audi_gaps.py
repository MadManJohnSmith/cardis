import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/triage"))

import build_dyn986_tr1700_audi_gaps as dyn986


def test_every_oracle_face_is_counted_once():
    table = dyn986.products()
    assert len(table) == 730
    assert sum(r["matched_faces"] for r in table) == 16921
    assert sum(r["unmatched_faces"] for r in table) == 442668 - 16921
    assert all(r["unmatched_faces"] >= 0 for r in table)


def test_a_wave6_refusal_is_never_kept_when_faces_match_today():
    for r in dyn986.products():
        if r["evidence"] == "old-label":
            assert r["matched_faces"] == 0
