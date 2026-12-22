#!/usr/bin/env python3
"""N-1142 census: the clean-store facet route over the Dev split (#1142).

For every Dev part whose export takes the clean facet route (the summary
carries ``facet_candidate_count``, which only that route writes), measure
the short-form scan alone ("before") and the short + multi-primitive scan
("after"):

- extended-header candidates, records the composite reader accepted and
  records the manifold guard refused;
- unresolved header candidates left on each side;
- triangles and open (boundary) edges before and after;
- the facet-level quality state before and after (``partial`` when any
  candidate or parsed record stays unread) and the real export
  ``quality.status`` after;
- the unread header bytes grouped by marker (``4b:2;4d:1``).

One part per process (the VM fan-out unit):

    python scripts/triage/n1142_clean_facets_census.py --part <sha12>

then merge and write the CSV:

    python scripts/triage/n1142_clean_facets_census.py \
        --build-csvs --jsonl .runtime/n1142/parts.jsonl

The clean-route set is defined by the export summary itself, never by a
hand list: ``clean_route = "facet_candidate_count" in summary``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import mmap
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs" / "evidence" / "data"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
OUT = DATA / "n1142-clean-facets-census.csv"
DEFAULT_CORPUS = Path("/home/alan/dev/catpart-corpus")

FIELDS = (
    "sha256",
    "sha12",
    "rel_path",
    "clean_route",
    "extended_candidates",
    "extended_records_read",
    "extended_refused",
    "unresolved_before",
    "unresolved_after",
    "triangles_before",
    "open_edges_before",
    "triangles_after",
    "open_edges_after",
    "facet_quality_before",
    "facet_quality_after",
    "export_quality_after",
    "unread_headers",
    "summary_matches",
)


def _edge(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a <= b else (b, a)


def _boundary_edges(triangles: Sequence[tuple[int, int, int]]) -> int:
    uses: dict[tuple[int, int], int] = defaultdict(int)
    for a, b, c in triangles:
        for start, end in ((a, b), (b, c), (c, a)):
            uses[_edge(start, end)] += 1
    return sum(1 for count in uses.values() if count == 1)


def _spans(data):
    """Every located store span, in the exporter's probe order."""
    from catpart.geometry import store

    d8_outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    blocks = store.valid_blocks(data)
    for container, names in (
        ("stdcont", ("CATStdCont",)),
        ("xdoclink", ("CATXDocLinkCont",)),
        ("seebody", ("CATSeeBodyCont",)),
    ):
        for block, name in blocks:
            if name not in names:
                continue
            try:
                span = store.locate_store(data, block, blocks, d8_outer, container=container)
            except Exception:  # noqa: BLE001 - a probe failure is not a route
                continue
            if span is not None:
                yield span


def _unread_headers(data, body_lo: int, body_hi: int, accepted: set[int]) -> str:
    from catpart.geometry import facets

    counts: dict[str, int] = defaultdict(int)
    for offset in facets.facet_headers(data, body_lo, body_hi):
        if offset not in accepted:
            counts[f"0x{data[offset + 1]:02x}"] += 1
    return ";".join(f"{marker}:{count}" for marker, count in sorted(counts.items()))


def measure(row: dict[str, str], corpus_root: Path) -> dict[str, Any]:
    from catpart.geometry import composite, facets, pool
    from catpart.geometry.export import _export_data, _export_store

    record: dict[str, Any] = {
        "sha256": row["sha256"],
        "sha12": row["sha256"][:12],
        "rel_path": row["local_path"],
        "clean_route": 0,
    }
    path = corpus_root / row["local_path"]
    if not path.is_file() or path.stat().st_size == 0:
        record["error"] = "missing-or-empty"
        return record
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != row["sha256"]:
        record["error"] = "sha256-mismatch"
        return record
    with path.open("rb") as handle:
        data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            summary, _vertices, _triangles = _export_data(data)
            record["export_quality_after"] = summary["quality"]["status"]
            target = (
                summary["triangle_count"],
                summary["mesh"]["boundary_edge_count"],
            )
            chosen = None
            for span in _spans(data):
                try:
                    result = _export_store(data, span, 0)
                except Exception:  # noqa: BLE001 - not the exporter's store
                    continue
                if isinstance(result, tuple) and (
                    result[0]["triangle_count"],
                    result[0]["mesh"]["boundary_edge_count"],
                ) == target:
                    chosen = span
                    break
            if chosen is None:
                record["error"] = "no-span-matches-the-export"
                return record
            span = chosen
            groups, kinds = pool.scan_pool_groups(data, span.body_lo, span.body_hi)
            if pool.has_composite_space(kinds):
                # A composite store, not the clean facet route.
                return record
            flat = [vertex for group in groups for vertex in group.vertices]
            if not flat:
                return record
            record["clean_route"] = 1
            for span in (span,):
                try:
                    lex = facets.lex_rank_map(flat)
                    short = facets.scan_facets(
                        data, span.body_lo, span.body_hi, clean_store=True
                    )
                    short_soup = facets.decode_soup(flat, lex, short)
                    extended, extended_candidates = (
                        composite.parse_extended_facet_records(
                            data,
                            span.body_lo,
                            span.body_hi,
                            element_count=len(flat),
                            elements=[(0, point) for point in flat],
                            shipped_spans=tuple(
                                (rec.offset, rec.end) for rec in short.records
                            ),
                        )
                    )
                    unresolved_after = short.unresolved_candidates + max(
                        0, extended_candidates - len(extended)
                    )
                    after = facets.FacetScan(
                        candidates=short.candidates,
                        records=short.records,
                        unresolved_candidates=unresolved_after,
                        skipped_markers=short.skipped_markers,
                        extended=tuple(extended),
                        extended_candidates=extended_candidates,
                    )
                    after_soup = facets.decode_soup(flat, lex, after)
                except Exception:  # noqa: BLE001 - try the exporter's next span
                    continue
                unread = _unread_headers(
                    data,
                    span.body_lo,
                    span.body_hi,
                    {rec.offset for rec in (*short.records, *extended)},
                )
                record.update(
                    {
                        "extended_candidates": extended_candidates,
                        "extended_records_read": len(extended),
                        "extended_refused": after_soup.extended_refused,
                        "unresolved_before": short.unresolved_candidates,
                        "unresolved_after": unresolved_after,
                        "triangles_before": len(short_soup.triangles),
                        "open_edges_before": _boundary_edges(short_soup.triangles),
                        "triangles_after": len(after_soup.triangles),
                        "open_edges_after": _boundary_edges(after_soup.triangles),
                        "facet_quality_before": (
                            "complete"
                            if short.unresolved_candidates == 0
                            else "partial"
                        ),
                        "facet_quality_after": (
                            "complete"
                            if unresolved_after == 0
                            and after_soup.extended_refused == 0
                            else "partial"
                        ),
                        "unread_headers": unread,
                        "summary_matches": int(
                            len(after_soup.triangles) == target[0]
                            and _boundary_edges(after_soup.triangles) == target[1]
                        ),
                    }
                )
                return record
            record["error"] = "no-facet-decode"
        finally:
            data.close()
    return record


def _cell(value: Any) -> str:
    if value is None:
        return ""
    return str(value)


def build_csvs(rows: Iterable[dict[str, Any]], out: Path) -> int:
    manifest = list(csv.DictReader(MANIFEST.open(encoding="utf-8")))
    order = {row["sha256"]: index for index, row in enumerate(manifest)}
    clean = [row for row in rows if row.get("clean_route")]
    clean.sort(key=lambda row: order.get(row["sha256"], 10**9))
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for row in clean:
            writer.writerow({field: _cell(row.get(field)) for field in FIELDS})
    return len(clean)


def _dev_rows() -> list[dict[str, str]]:
    return [
        row
        for row in csv.DictReader(MANIFEST.open(encoding="utf-8"))
        if row.get("split") == "dev" and row.get("kind") == "part"
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--part", help="sha12 or sha256 of one Dev part")
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--jsonl", type=Path)
    parser.add_argument("--build-csvs", action="store_true")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    if args.build_csvs:
        if args.jsonl is None:
            parser.error("--build-csvs needs --jsonl")
        rows = [
            json.loads(line)
            for line in args.jsonl.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        print(f"wrote {build_csvs(rows, args.out)} clean-route rows to {args.out}")
        return 0
    if args.part:
        matches = [
            row
            for row in _dev_rows()
            if row["sha256"] == args.part or row["sha256"].startswith(args.part)
        ]
        if len(matches) != 1:
            parser.error(f"--part {args.part!r} matched {len(matches)} Dev parts")
        record = measure(matches[0], args.corpus_root)
        sys.stdout.write(json.dumps(record, sort_keys=True, allow_nan=False) + "\n")
        return 0
    parser.error("nothing to do: pass --part or --build-csvs")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
