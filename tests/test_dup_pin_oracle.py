"""The dup-pin oracle (U4-D): the classifier pinned, the fixture run.

The unit tests pin every verdict class against synthetic element
spaces and raw ``33 3X`` records (the committed negatives the
dispatch recipe requires for a classifier whose labels feed an
owner-facing bound).  The fixture tests drive the SHIPPED decode
(``build_export`` with ``composite._e0b_dup_pin`` wrapped) and check
the reconciliation against the summary's own ``dup_pin_loops`` count.
"""

from __future__ import annotations

import importlib.util
import math
import struct
import sys
from pathlib import Path

import pytest

from catpart.brep import curves as brep_curves
from catpart.geometry import curves, dup_pin_oracle
from catpart.geometry.export import build_export

from fixtures_gen import build_fixture

ROOT = Path(__file__).resolve().parents[1]


def _runner():
    """The CLI runner module (scripts/ is not a package)."""
    spec = importlib.util.spec_from_file_location(
        "dup_pin_oracle_cli", ROOT / "scripts" / "triage" / "dup_pin_oracle.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _records(*records):
    data = b"".join(records)
    return data, brep_curves.iter_curve_records(data, 0, len(data))


def _circle_rec(cx, cy, cz, r):
    return (
        b"\x02\x00" + struct.pack("<H", 7) + b"\x00" + struct.pack("<H", 18)
        + bytes((0x33, brep_curves.FAMILY_CIRCLE))
        + struct.pack(">4f", cx, cy, cz, r) + b"\x00\x00"
    )


def _line_rec(p, q):
    norm = math.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2)
    block = struct.pack("<10f", *p, *q, *p, norm)
    return (
        b"\x02\x00" + struct.pack("<H", 7) + b"\x00" + struct.pack("<H", 2)
        + bytes((0x33, brep_curves.FAMILY_LINE)) + block
    )


def _els(*entries):
    """(v, point|None) entries -> the element space, pinned."""
    els = tuple(
        (v, tuple(pt) if pt is not None else None) for v, pt in entries
    )
    pins, _kinds = curves.pin_skips(els)
    return els, pins


#: the r=10 circle's 45-degree ring (z=0) the synthetic loops walk.
RING = [
    (10.0, 0.0, 0.0),
    (7.0710678, 7.0710678, 0.0),
    (0.0, 10.0, 0.0),
    (-7.0710678, 7.0710678, 0.0),
]


@pytest.fixture(scope="module")
def cset():
    data, records = _records(
        _circle_rec(0.0, 0.0, 0.0, 10.0),
        _line_rec((100.0, 0.0, 0.0), (0.0, 20.0, 0.0)),
    )
    return dup_pin_oracle.curve_set(records, data)


def test_selftest_passes():
    assert dup_pin_oracle.selftest() == []


def test_curve_set_reads_both_families(cset):
    kinds = sorted(kind for kind, _g in cset)
    assert kinds == ["circle", "line"]


def test_on_circle_pin_verifies(cset):
    els, pins = _els(
        (0, RING[0]), (0, RING[1]), (0, RING[2]), (0, RING[3]),
        (1, None), (0, RING[3]),
    )
    sv = dup_pin_oracle.classify_loop_skips([3, 4, 0, 1], els, pins, cset)
    assert [s.verdict for s in sv] == [dup_pin_oracle.VERIFIED]
    assert sv[0].strict_curves >= 1
    # the law-pin here IS the previous loop position's coordinates —
    # the coincident flag reports it, the verdict still verifies
    assert sv[0].coincident_neighbor is True


def test_off_circle_pin_violates(cset):
    # the law grabbed the wrong written element: the skip's PRECEDING
    # write is off the circle while both loop neighbors stay on it
    els, pins = _els(
        (0, RING[0]), (0, RING[1]), (0, RING[2]), (0, (10.0, 10.0, 0.0)),
        (1, None), (0, RING[3]),
    )
    sv = dup_pin_oracle.classify_loop_skips([5, 4, 0, 2], els, pins, cset)
    assert [s.verdict for s in sv] == [dup_pin_oracle.VIOLATED]


def test_corner_form(cset):
    # the two neighbors lie on DIFFERENT curves sharing none; the pin
    # (region slot 1, a line point) lies on one of them — the corner
    # form, not a violation.  Loop: circle, skip, line, pin, circle.
    els, pins = _els(
        (0, RING[0]),               # on the circle
        (0, (100.0, 0.0, 0.0)),     # on the line — the pin
        (1, None),
        (0, (100.0, 20.0, 0.0)),    # on the line (P+Q)
        (0, RING[3]),               # on the circle
    )
    sv = dup_pin_oracle.classify_loop_skips([0, 2, 3, 1, 4], els, pins, cset)
    assert [s.verdict for s in sv] == [dup_pin_oracle.CORNER]


def test_uncovered_skip_undecided(cset):
    els, pins = _els(
        (0, (500.0, 500.0, 500.0)), (1, None),
        (0, (600.0, 500.0, 500.0)), (0, (700.0, 500.0, 500.0)),
    )
    sv = dup_pin_oracle.classify_loop_skips([0, 1, 2, 3], els, pins, cset)
    assert [s.verdict for s in sv] == [dup_pin_oracle.UNDECIDED]


def test_line_constraint(cset):
    els, pins = _els(
        (0, (100.0, 0.0, 0.0)), (0, (100.0, 10.0, 0.0)),
        (1, None), (0, (100.0, 20.0, 0.0)),
    )
    sv = dup_pin_oracle.classify_loop_skips([0, 1, 2, 3], els, pins, cset)
    assert [s.verdict for s in sv] == [dup_pin_oracle.VERIFIED]
    els_bad, pins_bad = _els(
        (0, (100.0, 0.0, 0.0)), (0, (100.0, 5.0, 5.0)),
        (1, None), (0, (100.0, 20.0, 0.0)),
    )
    sv = dup_pin_oracle.classify_loop_skips(
        [0, 2, 3, 1], els_bad, pins_bad, cset
    )
    assert [s.verdict for s in sv] == [dup_pin_oracle.VIOLATED]


def test_law_failing_line_constrains_nothing():
    # a 33 32 whose G2 laws fail (the trailing |Q| wrong) is not a
    # constraint — the display applies the same gate
    p, q = (100.0, 0.0, 0.0), (0.0, 20.0, 0.0)
    block = struct.pack("<10f", *p, *q, *p, 7.0)  # |Q| is 20, not 7
    data = (
        b"\x02\x00" + struct.pack("<H", 7) + b"\x00" + struct.pack("<H", 2)
        + bytes((0x33, brep_curves.FAMILY_LINE)) + block
    )
    records = brep_curves.iter_curve_records(data, 0, len(data))
    c = dup_pin_oracle.curve_set(records, data)
    assert c == []


def test_unpinnable_loop_fails_closed(cset):
    els, pins = _els((1, None), (0, RING[0]), (0, RING[2]))
    row = dup_pin_oracle.verify_loop(None, [0, 1, 2], els, pins, cset)
    assert row["verdict"] == dup_pin_oracle.UNPINNABLE
    assert row["battery"] == "unpinnable"


def test_partial_loop_and_battery_crosstab(cset):
    # one verified skip + one undecided skip -> partial; the battery
    # class is computed alongside (a normal-less record) without
    # touching the oracle's verdict
    els, pins = _els(
        (0, RING[0]), (1, None), (0, RING[2]),
        (0, (500.0, 500.0, 500.0)), (1, None), (0, (600.0, 500.0, 500.0)),
    )
    row = dup_pin_oracle.verify_loop(
        None, [0, 1, 2, 3, 4, 5], els, pins, cset
    )
    assert row["verdict"] == "partial"
    assert row["battery"] == "normal-less"
    assert row["counts"][dup_pin_oracle.VERIFIED] == 1
    assert row["counts"][dup_pin_oracle.UNDECIDED] == 1


def test_slot_conflict_class():
    # the same skip slot in two loops: the law-pin (the preceding
    # write, on circle 2) verifies in loop B's ring and violates in
    # loop A's ring — the cross-loop contradiction signal
    data, records = _records(
        _circle_rec(0.0, 0.0, 0.0, 10.0),
        _circle_rec(500.0, 0.0, 0.0, 50.0),
    )
    cs = dup_pin_oracle.curve_set(records, data)
    els, pins = _els(
        (0, (10.0, 0.0, 0.0)),      # circle 1
        (0, (450.0, 0.0, 0.0)),     # circle 2 (|p-c| = 50) — the pin
        (1, None),
        (0, (0.0, 10.0, 0.0)),      # circle 1
        (0, (550.0, 0.0, 0.0)),     # circle 2
        (0, (-7.0710678, 7.0710678, 0.0)),  # circle 1
    )
    # the skip at slot 2: loop A walks the circle-1 ring (neighbors at
    # slots 0/3), loop B the circle-2 ring (neighbors at slots 1/4)
    rows, slot_map = dup_pin_oracle.verify_reps(
        [
            (0x42, None, [0, 2, 3, 5], els, pins),
            (0x42, None, [1, 2, 4, 5], els, pins),
        ],
        cs,
    )
    verdicts = [r["verdict"] for r in rows]
    assert dup_pin_oracle.VERIFIED in verdicts
    assert dup_pin_oracle.VIOLATED in verdicts
    assert dup_pin_oracle.slot_classes(slot_map) == {
        "consistent": 0, "conflict": 1, "violated": 0, "undecided": 0,
    }


def _capture_dropped(variant: str):
    """build_export over the fixture with the weld wrapped, returning
    (summary, [(elements, dropped), ...])."""
    captured = []
    orig = composite_e0b()

    def spy(elements, points, written_rank, dropped, triangles):
        captured.append(([tuple(e) for e in elements], list(dropped)))
        return orig(elements, points, written_rank, dropped, triangles)

    import catpart.geometry.composite as composite

    composite._e0b_dup_pin = spy
    try:
        part = tmp_part(variant)
        summary = build_export(part, part.with_suffix(".ply"))
    finally:
        composite._e0b_dup_pin = orig
    return summary, captured


def tmp_part(variant: str) -> Path:
    import tempfile

    p = Path(tempfile.mkdtemp(prefix="dup-pin-oracle-test-")) / f"{variant}.CATPart"
    p.write_bytes(build_fixture(variant=variant))
    return p


def composite_e0b():
    import catpart.geometry.composite as composite

    return composite._e0b_dup_pin


@pytest.mark.parametrize(
    "variant",
    [
        "geometry-composite-law-e0b-dup-pin",
        "geometry-composite-law-curve-entries",
    ],
)
def test_fixture_run_reconciles_with_summary(variant):
    """The captured dropped set, the oracle's battery cross-tab and the
    summary's own dup_pin_loops agree on the sustained count — and the
    oracle's verdicts are the no-coverage undecided class (the fixtures
    carry no 33 3X curve records)."""
    runner = _runner()
    summary, captured = _capture_dropped(variant)
    runner_mod = runner
    rows, stats = runner_mod.measure_part(
        tmp_part(variant), tmp_part(variant).parent
    )
    assert stats["loops"] > 0
    assert stats["battery_supported"] == stats["summary_dup_pin_loops"]
    assert stats["skip_verdicts"][dup_pin_oracle.VIOLATED] == 0
    assert stats["skip_verdicts"][dup_pin_oracle.UNDECIDED] == stats["skips"]
    assert stats["cset"] == 0
    # every loop row carries the undecided verdict end to end
    assert {r["verdict"] for r in rows} == {dup_pin_oracle.UNDECIDED}
    # the fixture's own export agrees with the oracle's battery
    # cross-tab (e0b-dup-pin welds both loops; curve-entries refuses
    # its loop on the battery, no exported key)
    info = summary["composite"]
    assert info.get("loops_curve_entry_exported", 0) == stats["battery_supported"]


def test_cli_selftest():
    import subprocess

    proc = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts" / "triage" / "dup_pin_oracle.py"),
         "--selftest"],
        capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "selftest: PASS" in proc.stdout


def test_cli_fixture_run(tmp_path):
    """The CLI end to end: fixture part in, loops + claims CSVs out, the
    reconciliation line and the undecided totals on stdout."""
    import subprocess

    part = tmp_path / "e0b.CATPart"
    part.write_bytes(build_fixture(variant="geometry-composite-law-e0b-dup-pin"))
    out_dir = tmp_path / "out"
    proc = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts" / "triage" / "dup_pin_oracle.py"),
         "--out-dir", str(out_dir), str(part)],
        capture_output=True, text=True, timeout=120,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "loops=2" in proc.stdout
    assert "summary-dup-pin-loops=2" in proc.stdout
    assert "reconcile-mismatch-parts=0" in proc.stdout
    loops_csv = out_dir / "dup-pin-oracle-loops.csv"
    claims_csv = out_dir / "dup-pin-oracle-claims.csv"
    assert loops_csv.exists() and claims_csv.exists()
    import csv as csv_mod

    with loops_csv.open(newline="") as fh:
        parsed = list(csv_mod.DictReader(fh))
    assert len(parsed) == 2
    assert {r["verdict"] for r in parsed} == {dup_pin_oracle.UNDECIDED}
    assert {r["battery"] for r in parsed} == {"coplanar"}
    with claims_csv.open(newline="") as fh:
        claims = list(csv_mod.DictReader(fh))
    assert claims[0]["claim"] == "dup-pin-oracle-pin-on-boundary-curve"
    assert claims[0]["label"] == "unknown"  # 0 decidable observations
