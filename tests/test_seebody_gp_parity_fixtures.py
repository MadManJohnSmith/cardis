"""Pin: the committed see-body parity fixtures are Python-decoder fresh.

AUD-05 (dyn-48): the Rust twin of ``scan_part`` is compared against the
Python reference over the same synthetic bytes. The shared data lives in
``port/tests/fixtures/seebody_gp_parity.json`` (``scripts/triage/
gen_seebody_gp_parity_fixtures.py``): each fixture carries its hex bytes and
the Python decoder's expected outcome (counters, f64-bit vertices,
triangles and colors). The Rust integration test
(``port/tests/seebody_gp_parity.rs``) embeds the same file with
``include_str!`` and asserts the Rust decoder reproduces every expectation;
this test asserts the expectations themselves are exactly what the Python
decoder produces, and that the committed file is byte-identical to a fresh
regeneration (regenerate, never hand-edit).
"""

from __future__ import annotations

import json
import struct
import subprocess
import sys
from pathlib import Path

from catpart.geometry import seebody_gp

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = REPO_ROOT / "scripts" / "triage" / "gen_seebody_gp_parity_fixtures.py"
COMMITTED = REPO_ROOT / "port" / "tests" / "fixtures" / "seebody_gp_parity.json"


def _document() -> dict:
    return json.loads(COMMITTED.read_text(encoding="utf-8"))


def _bits(value: float) -> str:
    return f"{struct.unpack('<Q', struct.pack('<d', value))[0]:016x}"


def _expected(scan) -> dict:
    if scan is None:
        return {"outcome": "none"}
    return {
        "outcome": "scan",
        "nodes": scan.nodes,
        "full_write_nodes": scan.full_write_nodes,
        "records_total": scan.records_total,
        "records_exact_close": scan.records_exact_close,
        "records_accepted": scan.records_accepted,
        "degenerate_filtered": scan.degenerate_filtered,
        "vertices": [[_bits(c) for c in vertex] for vertex in scan.vertices],
        "triangles": [list(triangle) for triangle in scan.triangles],
        "tri_colors": [list(color) for color in scan.tri_colors],
    }


def test_at_least_three_hundred_fixtures():
    assert len(_document()["fixtures"]) >= 300


def test_every_fixture_decodes_to_the_committed_expectation():
    fixtures = _document()["fixtures"]
    assert fixtures, "the parity fixture list must not be empty"
    seen = set()
    for fixture in fixtures:
        assert fixture["name"] not in seen, f"duplicate fixture {fixture['name']}"
        seen.add(fixture["name"])
        scan = seebody_gp.scan_part(bytes.fromhex(fixture["hex"]))
        assert _expected(scan) == fixture["expected"], fixture["name"]


def test_both_outcomes_are_covered():
    outcomes = {fixture["expected"]["outcome"] for fixture in _document()["fixtures"]}
    assert outcomes == {"scan", "none"}


def test_fixtures_are_synthetic_not_catia_binaries():
    # The A2 binary guard's magic: nothing here is a CATIA file.
    for fixture in _document()["fixtures"]:
        data = bytes.fromhex(fixture["hex"])
        assert not data.startswith(b"V5_CFV2"), fixture["name"]


def test_committed_parity_data_is_fresh(tmp_path: Path) -> None:
    assert COMMITTED.is_file(), "the generated parity data must be committed"
    out = tmp_path / "seebody_gp_parity.json"
    proc = subprocess.run(
        [sys.executable, str(GENERATOR), "--out", str(out)],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
    )
    assert proc.returncode == 0, f"the generator failed: {proc.stderr}"
    assert out.read_bytes() == COMMITTED.read_bytes(), (
        "port/tests/fixtures/seebody_gp_parity.json is stale: run "
        "`python scripts/triage/gen_seebody_gp_parity_fixtures.py` and commit "
        "the result (the generator is a pure function of the Python decoder "
        "and the seeded fuzz mutations)"
    )
