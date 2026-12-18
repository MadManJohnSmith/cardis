"""dyn-840 (#818, N-235): the wireframe-only detector, re-derived from its CSV.

The committed CSV holds the per-part counters of the corpus measurement;
the test re-derives every other column and the note's tables from it and
the committed frame (pinned fitness run + dyn-810), pins the validation bar
(no hit among the L2 passes) and the classification rules on synthetic rows
and buffers.  No corpus is read.
"""

from __future__ import annotations

import importlib.util
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "build_dyn840", ROOT / "scripts/triage/build_dyn840_wireframe_only_detector.py"
)
assert _spec and _spec.loader
dyn840 = importlib.util.module_from_spec(_spec)
sys.modules["build_dyn840"] = dyn840
_spec.loader.exec_module(dyn840)


def test_csv_and_note_rederive_from_the_counters() -> None:
    rows = dyn840.build()
    assert dyn840.CSV.read_text(encoding="utf-8") == dyn840.render_csv(rows)
    note = dyn840.NOTE.read_text(encoding="utf-8")
    assert note == dyn840.splice(note, dyn840.render_table(rows))


def test_no_hit_among_the_passes() -> None:
    passes = [r for r in dyn840.build() if r["population"] == "pass"]
    assert len(passes) == 1280
    assert not [r["sha256"][:12] for r in passes if r["hit_literal"] == "yes"]
    assert not [r["sha256"][:12] for r in passes if r["hit_decoded"] == "yes"]


def _row(**counters: int) -> dict[str, str]:
    base = {k: "0" for k in dyn840.MEASURED} | {"sha256": "0" * 64, "path": "x.CATPart"}
    return base | {k: str(v) for k, v in counters.items()}


def test_face_evidence_rules() -> None:
    planes = {"faces": 3, "faces_unbounded": 3}
    assert dyn840.face_evidence(_row()) == "none"
    assert dyn840.face_evidence(_row(**planes)) == "unbounded-only"
    assert dyn840.face_evidence(_row(**planes, faces_unresolved=1)) == "undecided"
    assert dyn840.face_evidence(_row(ab_face_frames=3, ab_loop_frames=3)) == "undecided"
    assert dyn840.face_evidence(_row(**planes, faces_mixed=1)) == "bounded"
    assert dyn840.face_evidence(_row(faces_bounded=1)) == "bounded"
    assert dyn840.face_evidence(_row(face_gp_subrecords=1)) == "bounded"
    assert dyn840.face_evidence(_row(fbb_longest_run=3)) == "bounded"
    assert dyn840.face_evidence(_row(fbb_longest_run=2)) == "none"


def test_hit_readings() -> None:
    pseudo = dyn840.derive(_row(curve_records=1, curve_33=1), "open")
    assert (pseudo["hit_literal"], pseudo["hit_decoded"]) == ("yes", "no")
    decoded = dyn840.derive(_row(curve_records=2, curve_37=2, curve_decoded=2), "open")
    assert (decoded["hit_literal"], decoded["hit_decoded"]) == ("yes", "yes")
    gp = dyn840.derive(_row(curve_records=2, curve_decoded=2, face_gp_subrecords=4), "pass")
    assert (gp["hit_e5_ab_fbb"], gp["hit_literal"]) == ("yes", "no")
    ab = dyn840.derive(_row(curve_records=2, curve_decoded=2, ab_face_frames=4, ab_loop_frames=4), "open")
    assert (ab["hit_decoded"], ab["candidate_if_ab_unbounded"]) == ("no", "yes")
    none = dyn840.derive(_row(faces=3, faces_unbounded=3), "open")
    assert "yes" not in (none[k] for k in dyn840.HITS)


def _circle_record(ident: int) -> bytes:
    payload = struct.pack(">4f", 1.0, 2.0, 3.0, 5.0) + b"\x00\x00"
    return bytes((0x01, 0x02)) + ident.to_bytes(2, "little") + b"\x00" + len(payload).to_bytes(
        2, "little"
    ) + b"\x33\x37" + payload


def test_measure_part_on_synthetic_buffers() -> None:
    pad = b"\x00" * 32
    wire = pad + _circle_record(7) + pad
    counts = dyn840.measure_part(wire)
    assert (counts["curve_records"], counts["curve_37"], counts["curve_decoded"]) == (1, 1, 1)
    assert counts["face_gp_subrecords"] == 0 and counts["faces"] == 0
    row = dyn840.derive(_row(**counts), "open")
    assert row["hit_decoded"] == "yes"

    face_gp_opening = b"\x30\x04\x04\xff\xff\xff\xd2\xd2\x51"
    faced = dyn840.measure_part(wire + face_gp_opening + pad)
    assert faced["face_gp_subrecords"] == 1
    assert dyn840.derive(_row(**faced), "open")["hit_literal"] == "no"
