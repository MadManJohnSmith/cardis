"""Pin: the shape of the exact-surface parity fixture (N-604).

``port/tests/exact_surfaces_parity.rs`` compares the Rust twin of
:func:`catpart.geometry.surface.decode_exact_surfaces` with the Python
reference on 20 Dev parts through ``port/tests/fixtures/
exact_surfaces_parity.json`` (``scripts/triage/gen_exact_surfaces_parity.py``:
regenerate, never hand-edit).  This file pins the other side:

- corpus-free (CI): the fixture lists 20 distinct Dev ``kind=part``
  manifest rows at their manifest path and size, covers every grammar
  stratum, and every surface keeps the B-spline pole law;
- with the corpus: ``gen_exact_surfaces_parity.py --check`` (registered in
  ``scripts/triage/checks.toml`` as corpus-bound) re-derives the selection
  and every expectation from the Python decoder and fails on any drift.
  No test here reads the corpus, so none needs a skip marker.
"""

from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = REPO_ROOT / "scripts" / "triage" / "gen_exact_surfaces_parity.py"
COMMITTED = REPO_ROOT / "port" / "tests" / "fixtures" / "exact_surfaces_parity.json"
MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"

_spec = importlib.util.spec_from_file_location("gen_exact_surfaces_parity", GENERATOR)
gen = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(gen)


def _document() -> dict:
    return json.loads(COMMITTED.read_text(encoding="utf-8"))


def _dev_rows() -> dict[str, dict]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        return {
            row["sha256"]: row for row in csv.DictReader(fh) if row["split"] == "dev"
        }


def test_fixture_lists_twenty_distinct_dev_parts():
    parts = _document()["parts"]
    assert len(parts) == gen.PARTS == 20
    assert len({part["sha256"] for part in parts}) == 20
    dev = _dev_rows()
    for part in parts:
        row = dev.get(part["sha256"])
        assert row is not None, f"{part['sha256']} is not a Dev manifest row"
        assert row["kind"] == "part"
        assert part["local_path"] == row["local_path"]
        assert part["size_bytes"] == int(row["size_bytes"])


def test_fixture_covers_every_stratum_and_keeps_the_pole_law():
    document = _document()
    assert document["strata"] == list(gen.STRATA)
    covered = {name for part in document["parts"] for name in part["strata"]}
    assert covered == set(gen.STRATA)
    for part in document["parts"]:
        assert 0 < part["surface_count"] <= gen.MAX_SURFACES
        assert len(part["surfaces"]) == part["surface_count"]
        for item in part["surfaces"]:
            assert item["source_family"] in ("a5-03-34", "e5-0xe7", "wide-34")
            assert sum(item["u_multiplicities"]) == item["rows"] + item["u_degree"] + 1
            assert (
                sum(item["v_multiplicities"]) == item["columns"] + item["v_degree"] + 1
            )
            assert len(item["u_knots"]) == len(item["u_multiplicities"])
            assert len(item["v_knots"]) == len(item["v_multiplicities"])


def test_fnv1a64_matches_the_published_vector():
    # FNV-1a 64 of the empty input is the offset basis.
    assert gen.fnv1a64([]) == "cbf29ce484222325"
    assert gen.fnv1a64([0.0]) != gen.fnv1a64([-0.0])
