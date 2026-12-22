#!/usr/bin/env python3
"""Regenerate ``port/tests/fixtures/seebody_gp_parity.json``.

The parity data for the Rust twin of ``scan_part`` (AUD-05): a list of
synthetic byte fixtures with the Python reference decoder's expected
output, so the Rust decoder and the Python decoder can be compared over
the SAME bytes without either side owning the answer.

Why a generated JSON file and not committed binaries: the fixtures are
synthetic byte strings (no CATIA file, no corpus read), and the JSON is
reviewable in the diff and readable from both test suites -- the Rust
integration test embeds it with ``include_str!``, the Python pin test
re-runs this generator and requires the committed file byte-identical
(the ``gen_spec_tree_parity_fixtures.py`` convention: regenerate, never
hand-edit).

The fixture families are the fuzz harness's own (``audit_twin_fuzz.py``,
imported from this directory): every base see-body fixture builder plus
seeded mutations (the same byte flips, interesting bytes, truncations,
insertions, slice duplications, splices and tail garbage the dyn-47 twin
fuzz applied). Expected vertices are recorded as the f64 bit patterns,
so the comparison is exact for NaN, -0.0 and denormals too.

Usage::

    python scripts/triage/gen_seebody_gp_parity_fixtures.py            # write in place
    python scripts/triage/gen_seebody_gp_parity_fixtures.py --out PATH # write elsewhere
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import random
import struct
from pathlib import Path

from catpart.geometry import seebody_gp

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "port" / "tests" / "fixtures" / "seebody_gp_parity.json"
DEFAULT_SEED = 20261207
MUTATED_FIXTURES = 320


def _load_fuzz_module():
    """The fuzz harness itself, so the fixture families cannot drift."""
    path = Path(__file__).with_name("audit_twin_fuzz.py")
    spec = importlib.util.spec_from_file_location("audit_twin_fuzz", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def bits(value: float) -> str:
    return f"{struct.unpack('<Q', struct.pack('<d', value))[0]:016x}"


def expected(data: bytes) -> dict:
    """The Python reference's outcome, in the shared JSON shape."""
    scan = seebody_gp.scan_part(data)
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
        "vertices": [[bits(component) for component in vertex] for vertex in scan.vertices],
        "triangles": [list(triangle) for triangle in scan.triangles],
        "tri_colors": [list(color) for color in scan.tri_colors],
    }


def fixture_families() -> list[tuple[str, str, bytes]]:
    """(name, note, bytes): base builders, seeded mutations and edges."""
    fuzz = _load_fuzz_module()
    pool = fuzz.seebody_seed_pool()
    families = [
        (f"seed_{index:02d}", "base see-body fixture family", data)
        for index, data in enumerate(pool)
    ]
    rng = random.Random(DEFAULT_SEED)
    for index in range(MUTATED_FIXTURES):
        seed = pool[rng.randrange(len(pool))]
        families.append(
            (f"fuzz_{index:03d}", "seeded mutation (audit_twin_fuzz.mutate)", fuzz.mutate(seed, rng))
        )
    tetra = pool[0]
    families += [
        ("edge_empty", "no bytes: no node", b""),
        ("edge_garbage", "every byte value once: fail-closed", bytes(range(256))),
        ("edge_truncated_quarter", "the first part cut to a quarter", tetra[: len(tetra) // 4]),
        ("edge_truncated_half", "the first part cut in half", tetra[: len(tetra) // 2]),
        ("edge_truncated_last", "the first part without its last byte", tetra[:-1]),
        ("edge_tail_garbage", "the first part plus a garbage tail", tetra + bytes(range(64))),
    ]
    return families


def build_document() -> dict:
    fixtures = []
    for name, note, data in fixture_families():
        fixtures.append(
            {
                "name": name,
                "note": note,
                "hex": data.hex(),
                "expected": expected(data),
            }
        )
    return {
        "schema_version": 1,
        "generator": "scripts/triage/gen_seebody_gp_parity_fixtures.py",
        "decoder": "catpart.geometry.seebody_gp.scan_part",
        "note": (
            "Synthetic byte fixtures shared by the Python pin test and the "
            "Rust parity test of the see-body twin. Regenerate, never "
            "hand-edit."
        ),
        "fixtures": fixtures,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    document = build_document()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {args.out} ({len(document['fixtures'])} fixtures)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
