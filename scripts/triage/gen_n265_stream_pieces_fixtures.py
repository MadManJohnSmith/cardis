#!/usr/bin/env python3
"""Generate the shared stream-rebuild parity fixtures (N-265, #1147).

Each fixture is one synthetic ``V5_CFV2`` file with the outcome of the
Python reference :func:`catpart.stream_pieces.rebuild_streams`.
``port/tests/stream_pieces_parity.rs`` embeds the file and asserts that the
Rust twin gives the same bytes, reason and log;
``tests/test_stream_pieces.py`` pins that the file is fresh.

No CATIA bytes: the builder is the one of ``tests/test_stream_pieces.py``.

Usage: python3 scripts/triage/gen_n265_stream_pieces_fixtures.py [--out FILE]
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]

from catpart import stream_pieces as sp  # noqa: E402
from test_stream_pieces import build_file, shared_catalog  # noqa: E402

DEFAULT_OUT = ROOT / "port" / "tests" / "fixtures" / "stream_pieces_parity.json"
SEED = 1147
WELL_FORMED = 24
MUTATED = 48


def random_file(rng: random.Random, *, nest: bool = True) -> bytes:
    streams = []
    for index in range(rng.randint(1, 4)):
        payload = bytes(rng.randrange(256) for _ in range(rng.randint(4, 24)))
        if nest and index == 0 and rng.random() < 0.4:
            payload = random_file(rng, nest=False)
        cuts = sorted(rng.sample(range(1, len(payload)), rng.randint(0, 3)))
        streams.append((f"S{index}", payload, cuts))
    layout = [(i, j) for i, (_, _, cuts) in enumerate(streams) for j in range(len(cuts) + 1)]
    rng.shuffle(layout)
    catalog_after = rng.randint(0, len(layout)) if rng.random() < 0.4 else None
    filler = b"\xee" * rng.choice([0, 0, 3])
    return build_file(streams, layout, catalog_after=catalog_after, filler=filler)


def mutate(data: bytes, rng: random.Random) -> bytes:
    """Damage the catalog: a changed byte, a changed u32 field, or a cut."""
    out = bytearray(data)
    lo = int.from_bytes(data[8:12], "big")
    at = rng.randrange(lo, len(out))
    action = rng.randrange(4)
    if action == 0:
        out[at] ^= 1 << rng.randrange(8)
    elif action == 1:
        catalog = sp.read_catalog(data)
        record = lo + sp.PREAMBLE_SIZE
        field = record + rng.choice([0, 4, 14, 82, 86, 90, 94, 98])
        value = rng.choice([0, 1, 2, 106, catalog.start, 0xFFFFFFFF])
        out[field : field + 4] = value.to_bytes(4, "big")
    elif action == 2:
        del out[at:]
    else:
        out[at] = rng.choice([0, 0xFF])
    return bytes(out)


def piece_inside_the_header() -> bytes:
    data = bytearray(build_file([("A", b"a" * 8, [])], [(0, 0)]))
    at = sp.read_catalog(bytes(data)).streams[0].pieces[0].at
    data[at : at + 4] = (8).to_bytes(4, "big")
    return bytes(data)


def fixture_files() -> list[tuple[str, bytes]]:
    rng = random.Random(SEED)
    whole = [random_file(rng) for _ in range(WELL_FORMED)]
    files = [(f"built_{i:02d}", data) for i, data in enumerate(whole)]
    files += [
        (f"mutated_{i:02d}", mutate(rng.choice(whole), rng)) for i in range(MUTATED)
    ]
    files += [
        ("edge_empty", b""),
        ("edge_magic_only", sp.V5_MAGIC),
        ("edge_not_catia", b"not a catia file at all"),
        ("edge_catalog_offset_past_end", sp.V5_MAGIC + b"\xff" * 24),
        ("edge_piece_inside_the_header", piece_inside_the_header()),
        ("edge_shared_catalog", shared_catalog(3)),
        ("edge_shared_catalog_past_the_limit", shared_catalog(60)),
    ]
    return files


def expected(data: bytes) -> dict:
    result = sp.rebuild_streams(data)
    return {
        "moved": result.moved,
        "reason": result.reason,
        "log": list(result.log),
        "hex": result.data.hex() if result.moved else None,
    }


def build_document() -> dict:
    return {
        "generator": "scripts/triage/gen_n265_stream_pieces_fixtures.py",
        "fixtures": [
            {"name": name, "hex": data.hex(), "expected": expected(data)}
            for name, data in fixture_files()
        ],
    }


def render() -> str:
    return json.dumps(build_document(), indent=1) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    args.out.write_text(render(), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
