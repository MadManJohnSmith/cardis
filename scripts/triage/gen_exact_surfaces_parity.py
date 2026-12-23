#!/usr/bin/env python3
"""Regenerate ``port/tests/fixtures/exact_surfaces_parity.json`` (N-604).

The parity data for the Rust twin of
:func:`catpart.geometry.surface.decode_exact_surfaces`
(``port::geometry::surface::decode_exact_surfaces``): 20 Dev parts and,
for each, the Python reference's decoded surface list, so the Rust
integration test ``port/tests/exact_surfaces_parity.rs`` can compare the
port against the SAME parts without either side owning the answer.

The corpus is not in git (ADR-0003), so the fixture names each part by
its manifest ``sha256``/``local_path``/``size_bytes`` and records the
expected outcome only: per surface the provenance, degrees, grid shape,
distinct knots and multiplicities (f64 bit patterns), the bounding box,
and an FNV-1a 64 digest of the control-point and weight bit patterns
(u-major rows, ``x, y, z`` per pole, little-endian f64).  The Rust test
returns early where the corpus is absent (CI); ``--check`` re-derives the
whole file from the Python decoder where it is present (corpus-bound entry
in ``scripts/triage/checks.toml``).

Selection (deterministic, Dev only): every ``kind=part, split=dev``
manifest row is decoded; a part with 1..:data:`MAX_SURFACES` decoded
surfaces is eligible and is tagged with the grammar strata its surfaces
carry -- ``two-lane``, ``patch``, ``compact`` (the ``a5 03 34`` subtypes),
``e5`` and ``wide`` (class ``0x34`` at the other widths), with a ``-rational`` twin when a surface keeps non-unit
weights (measured on Dev for ``patch``, ``e5`` and ``wide`` only).  Parts are then drawn round-robin over :data:`STRATA`, each turn
taking the lowest-``sha256`` part that carries that stratum and is not
already chosen, until :data:`PARTS` are chosen.  Held-out rows are
dropped before any path is built; a held-out file is never opened.
The draw is defined over all Dev parts, so a missing Dev file is an
error, never a silent change of selection.

Usage::

    python scripts/triage/gen_exact_surfaces_parity.py --corpus-root ROOT
    python scripts/triage/gen_exact_surfaces_parity.py --corpus-root ROOT --out PATH
    python scripts/triage/gen_exact_surfaces_parity.py --corpus-root ROOT --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import struct
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "src"))

from catpart.geometry import surface  # noqa: E402

MANIFEST = REPO_ROOT / "manifests" / "corpus-manifest.csv"
DEFAULT_OUT = REPO_ROOT / "port" / "tests" / "fixtures" / "exact_surfaces_parity.json"
DEFAULT_CORPUS = Path(os.environ.get("CATPART_CORPUS", "/home/alan/dev/catpart-corpus"))

#: Number of Dev parts pinned by the parity test.
PARTS = 20
#: Largest decoded-surface count of an eligible part.  It keeps the
#: committed fixture reviewable (two Dev parts alone carry ~2,700 and
#: ~3,100 surfaces); the strata, not the size, decide the coverage.
MAX_SURFACES = 150
#: Grammar strata, in round-robin order.
STRATA = (
    "two-lane",
    "patch",
    "patch-rational",
    "compact",
    "e5",
    "e5-rational",
    "wide",
    "wide-rational",
)
_SUBTYPE_NAMES = {
    surface.SUBTYPE_TWO_LANE: "two-lane",
    surface.SUBTYPE_PATCH: "patch",
    surface.SUBTYPE_COMPACT: "compact",
}
FNV_OFFSET = 0xCBF29CE484222325
FNV_PRIME = 0x100000001B3
MASK64 = 0xFFFFFFFFFFFFFFFF


def bits(value: float) -> str:
    return f"{struct.unpack('<Q', struct.pack('<d', value))[0]:016x}"


def fnv1a64(values) -> str:
    """FNV-1a 64 over the little-endian f64 bytes of ``values``."""
    digest = FNV_OFFSET
    for value in values:
        for byte in struct.pack("<d", value):
            digest = ((digest ^ byte) * FNV_PRIME) & MASK64
    return f"{digest:016x}"


def surface_doc(decoded: surface.DecodedBSplineSurface) -> dict:
    """The shared JSON outcome of one decoded surface (the Rust test's shape)."""
    grid = decoded.control_points
    return {
        "source_family": decoded.source_family,
        "source_offset": decoded.source_offset,
        "u_degree": decoded.u_degree,
        "v_degree": decoded.v_degree,
        "rows": len(grid),
        "columns": len(grid[0]),
        "u_knots": [bits(value) for value in decoded.u_knots],
        "v_knots": [bits(value) for value in decoded.v_knots],
        "u_multiplicities": list(decoded.u_multiplicities),
        "v_multiplicities": list(decoded.v_multiplicities),
        "bbox": [bits(value) for value in decoded.bbox],
        "control_points_fnv1a64": fnv1a64(
            coordinate for row in grid for point in row for coordinate in point
        ),
        "weights_fnv1a64": None
        if decoded.weights is None
        else fnv1a64(value for row in decoded.weights for value in row),
    }


def strata(data: bytes, decoded) -> list[str]:
    """The grammar strata one part's decoded surfaces carry, in STRATA order."""
    subtypes = {}
    for start, payload, end in surface.candidate_frames(data):
        head = surface.parse_surface_head(data, payload, end)
        if head is not None:
            subtypes[start] = head.subtype
    tags = set()
    for item in decoded:
        if item.source_family == "a5-03-34":
            grammar = _SUBTYPE_NAMES[subtypes[item.source_offset]]
        else:
            grammar = item.source_family.partition("-")[0]
        tags.add(grammar + ("-rational" if item.weights is not None else ""))
    return [name for name in STRATA if name in tags]


def dev_parts() -> list[dict]:
    """Dev ``kind=part`` manifest rows, lowest ``sha256`` first."""
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [
            row
            for row in csv.DictReader(fh)
            if row["split"] == "dev" and row["kind"] == "part"
        ]
    return sorted(rows, key=lambda row: row["sha256"])


def build_document(corpus_root: Path) -> dict:
    candidates = []
    for row in dev_parts():
        path = corpus_root / row["local_path"]
        if not path.is_file():
            raise SystemExit(f"missing Dev part {row['sha256'][:12]} {path}")
        data = path.read_bytes()
        decoded = surface.decode_exact_surfaces(data)
        if 0 < len(decoded) <= MAX_SURFACES:
            candidates.append((row, strata(data, decoded)))

    chosen: list[tuple[dict, list[str]]] = []
    taken: set[str] = set()
    while len(chosen) < PARTS:
        progressed = False
        for stratum in STRATA:
            if len(chosen) == PARTS:
                break
            for row, tags in candidates:
                if stratum in tags and row["sha256"] not in taken:
                    chosen.append((row, tags))
                    taken.add(row["sha256"])
                    progressed = True
                    break
        if not progressed:
            raise SystemExit("fewer Dev parts with exact surfaces than PARTS")

    parts = []
    for row, tags in chosen:
        data = (corpus_root / row["local_path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise SystemExit(f"sha256 mismatch for {row['local_path']}")
        decoded = surface.decode_exact_surfaces(data)
        parts.append(
            {
                "sha256": row["sha256"],
                "local_path": row["local_path"],
                "size_bytes": int(row["size_bytes"]),
                "strata": tags,
                "surface_count": len(decoded),
                "surfaces": [surface_doc(item) for item in decoded],
            }
        )
    return {
        "generator": "scripts/triage/gen_exact_surfaces_parity.py",
        "function": "catpart.geometry.surface.decode_exact_surfaces",
        "digest": "fnv1a64 over little-endian f64 bytes, u-major rows",
        "selection": (
            f"{PARTS} Dev kind=part rows with 1..{MAX_SURFACES} decoded surfaces, drawn "
            "round-robin over the strata, lowest sha256 first, no repeats"
        ),
        "strata": list(STRATA),
        "parts": parts,
    }


def render(document: dict) -> str:
    """Indented JSON with one compact line per surface (a reviewable diff)."""
    head = {key: value for key, value in document.items() if key != "parts"}
    lines = ["{"]
    for key, value in head.items():
        lines.append(f" {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)},")
    lines.append(' "parts": [')
    for index, part in enumerate(document["parts"]):
        lines.append("  {")
        for key, value in part.items():
            if key == "surfaces":
                continue
            lines.append(
                f"   {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)},"
            )
        lines.append('   "surfaces": [')
        surfaces = part["surfaces"]
        for position, item in enumerate(surfaces):
            comma = "," if position + 1 < len(surfaces) else ""
            lines.append(f"    {json.dumps(item, separators=(',', ':'))}{comma}")
        lines.append("   ]")
        lines.append("  }" + ("," if index + 1 < len(document["parts"]) else ""))
    lines.append(" ]")
    lines.append("}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="regenerate in memory and fail if --out differs (writes nothing)",
    )
    args = parser.parse_args()
    text = render(build_document(args.corpus_root))
    if args.check:
        if args.out.read_text(encoding="utf-8") != text:
            print(f"DRIFT: {args.out} is not a fresh regeneration")
            return 1
        print(f"OK: {args.out} is fresh")
        return 0
    args.out.write_text(text, encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
