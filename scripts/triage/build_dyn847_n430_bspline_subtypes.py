#!/usr/bin/env python3
"""Census the B-spline surface heads whose subtype byte is rejected (issue #856).

Frame: all Dev ``kind=part`` rows of the manifest (held-out is never read,
ADR-0005).  For each part, every ``a5 03 34`` frame returned by the shipped
``surface.candidate_frames`` is labelled by the exact dispatch order of
``surface.parse_surface_head``:

1. a compact head (``parse_compact_head``) is accepted before the subtype
   check;
2. a payload too short to reach ``+8`` is ``short``;
3. subtype 0 (two-lane) or 4 (patch) is dispatched to its parser and is
   not a subtype rejection;
4. any other byte at ``payload + 8`` is a **rejected subtype head**.

A rejected subtype is reported as ``(subtype, heads, parts)`` with up to 3
examples (sha256, path, absolute frame/payload offsets, 16-byte payload
prefix).  The builder is deterministic and sharded across workers for the
VM scan; ``--check`` reads committed CSVs only and verifies the table.

Run::

    cloud-build run --pull docs/evidence/data -- \
        'PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn847_n430_bspline_subtypes.py \
         --scan --corpus-root /home/alan/dev/catpart-corpus --workers 16'
    .venv/bin/python scripts/triage/build_dyn847_n430_bspline_subtypes.py --check
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import io
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import surface  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-17-dyn-847-n430-bspline-subtypes.md"
CSV = ROOT / "docs/evidence/data/dyn-847-n430-bspline-subtypes.csv"
EXAMPLES_CSV = ROOT / "docs/evidence/data/dyn-847-n430-bspline-subtypes-examples.csv"
SUMMARY_CSV = ROOT / "docs/evidence/data/dyn-847-n430-bspline-subtypes-summary.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
BEGIN = "<!-- dyn-847:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-847:result-table:end -->"

FIELDS = ("subtype", "subtype_hex", "heads", "parts", "examples")
EXAMPLE_FIELDS = (
    "subtype",
    "subtype_hex",
    "rank",
    "sha256",
    "sha12",
    "path",
    "frame_start",
    "payload",
    "payload_end",
    "payload_head_hex",
)
SUMMARY_FIELDS = ("metric", "value", "note")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _dev_rows() -> list[dict[str, str]]:
    rows = [
        row
        for row in _read(MANIFEST)
        if row["split"] == "dev" and row["kind"] == "part"
    ]
    rows.sort(key=lambda row: row["sha256"])
    return rows


def _scan_one(args: tuple[dict[str, str], str]) -> dict:
    row, corpus_root = args
    sha = row["sha256"]
    path = Path(corpus_root) / row["local_path"]
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise RuntimeError(f"{sha[:12]}: sha256 mismatch on {path}")
    frames = surface.candidate_frames(data)
    compact = 0
    supported_ok = 0
    supported_failed = 0
    short = 0
    rejected: Counter[int] = Counter()
    examples: dict[int, list[tuple[int, int, int, str]]] = defaultdict(list)
    for frame_start, payload, payload_end in frames:
        if surface.parse_compact_head(data, payload, payload_end) is not None:
            compact += 1
            continue
        if payload + 9 > payload_end:
            short += 1
            continue
        subtype = data[payload + 8]
        if subtype in (surface.SUBTYPE_TWO_LANE, surface.SUBTYPE_PATCH):
            head = surface.parse_surface_head(data, payload, payload_end)
            if head is not None:
                supported_ok += 1
            else:
                supported_failed += 1
            continue
        rejected[subtype] += 1
        if len(examples[subtype]) < 3:
            examples[subtype].append(
                (
                    frame_start,
                    payload,
                    payload_end,
                    data[payload : payload + 16].hex(),
                )
            )
    return {
        "sha256": sha,
        "path": row["path"],
        "frames": len(frames),
        "compact": compact,
        "supported_ok": supported_ok,
        "supported_failed": supported_failed,
        "short": short,
        "rejected": dict(rejected),
        "examples": dict(examples),
    }


def _scan(corpus_root: str, workers: int) -> dict:
    rows = _dev_rows()
    results = []
    if workers == 1:
        for row in rows:
            results.append(_scan_one((row, corpus_root)))
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            results = list(
                pool.map(_scan_one, [(row, corpus_root) for row in rows], chunksize=4)
            )
    total_frames = sum(result["frames"] for result in results)
    compact = sum(result["compact"] for result in results)
    supported_ok = sum(result["supported_ok"] for result in results)
    supported_failed = sum(result["supported_failed"] for result in results)
    short = sum(result["short"] for result in results)
    heads: Counter[int] = Counter()
    parts: dict[int, set[str]] = defaultdict(set)
    examples: dict[int, list[dict[str, str]]] = defaultdict(list)
    for result in results:
        for subtype, count in result["rejected"].items():
            heads[subtype] += count
            parts[subtype].add(result["sha256"])
        for subtype, items in result["examples"].items():
            for frame_start, payload, payload_end, head_hex in items:
                if len(examples[subtype]) >= 3:
                    break
                examples[subtype].append(
                    {
                        "subtype": str(subtype),
                        "subtype_hex": f"0x{subtype:02x}",
                        "rank": str(len(examples[subtype]) + 1),
                        "sha256": result["sha256"],
                        "sha12": result["sha256"][:12],
                        "path": result["path"],
                        "frame_start": str(frame_start),
                        "payload": str(payload),
                        "payload_end": str(payload_end),
                        "payload_head_hex": head_hex,
                    }
                )
    subtype_rows = []
    for subtype in sorted(heads, key=lambda value: (-heads[value], value)):
        subtype_rows.append(
            {
                "subtype": str(subtype),
                "subtype_hex": f"0x{subtype:02x}",
                "heads": str(heads[subtype]),
                "parts": str(len(parts[subtype])),
                "examples": ";".join(
                    f"{example['sha12']}@{example['payload']}"
                    for example in examples[subtype]
                ),
            }
        )
    example_rows = [
        example
        for subtype in sorted(heads, key=lambda value: (-heads[value], value))
        for example in examples[subtype]
    ]
    rejected_heads = sum(heads.values())
    rejected_parts = len({sha for values in parts.values() for sha in values})
    summary = [
        {"metric": "dev_parts", "value": str(len(rows)), "note": "manifest split=dev kind=part"},
        {"metric": "surface_frames", "value": str(total_frames), "note": "candidate_frames over Dev parts"},
        {"metric": "compact_heads", "value": str(compact), "note": "parse_compact_head accepted before subtype check"},
        {"metric": "supported_subtype_heads", "value": str(supported_ok), "note": "subtype 0/4 parsed by parse_surface_head"},
        {"metric": "supported_subtype_parse_failed", "value": str(supported_failed), "note": "subtype 0/4 reached their parser and failed"},
        {"metric": "short_before_subtype", "value": str(short), "note": "payload + 9 > end; no subtype byte"},
        {"metric": "rejected_subtype_heads", "value": str(rejected_heads), "note": "subtype not 0/4 after compact miss"},
        {"metric": "rejected_subtype_values", "value": str(len(heads)), "note": "distinct rejected subtype bytes"},
        {"metric": "rejected_subtype_parts", "value": str(rejected_parts), "note": "parts with >=1 rejected subtype head"},
    ]
    return {"subtypes": subtype_rows, "examples": example_rows, "summary": summary}


def _render(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(cell(row[field]) for field in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(
            f"dyn-847: result-table markers not found in {NOTE.relative_to(ROOT)}"
        )
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def check_rows(
    subtypes: list[dict[str, str]],
    examples: list[dict[str, str]],
    summary: list[dict[str, str]],
) -> list[str]:
    problems = []
    metrics = {row["metric"]: row["value"] for row in summary}
    total_heads = sum(int(row["heads"]) for row in subtypes)
    if total_heads != int(metrics.get("rejected_subtype_heads", "-1")):
        problems.append("subtype heads do not sum to summary rejected_subtype_heads")
    if len(subtypes) != int(metrics.get("rejected_subtype_values", "-1")):
        problems.append("subtype rows do not match summary rejected_subtype_values")
    seen_parts = 0
    for row in subtypes:
        if int(row["heads"]) < int(row["parts"]):
            problems.append(f"subtype {row['subtype']}: heads < parts")
        expected = min(3, int(row["heads"]))
        linked = [e for e in examples if e["subtype"] == row["subtype"]]
        if len(linked) != expected:
            problems.append(
                f"subtype {row['subtype']}: {len(linked)} example rows != {expected}"
            )
        seen_parts += int(row["parts"])
    for example in examples:
        if len(example["payload_head_hex"]) > 32:
            problems.append("example payload_head_hex longer than 16 bytes")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="scan Dev corpus and write CSVs")
    parser.add_argument("--corpus-root")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--check", action="store_true", help="validate committed CSVs, write nothing")
    args = parser.parse_args(argv)
    if args.scan:
        if not args.corpus_root:
            parser.error("--scan needs --corpus-root")
        data = _scan(args.corpus_root, args.workers)
        CSV.write_text(_render(FIELDS, data["subtypes"]), encoding="utf-8")
        EXAMPLES_CSV.write_text(_render(EXAMPLE_FIELDS, data["examples"]), encoding="utf-8")
        SUMMARY_CSV.write_text(_render(SUMMARY_FIELDS, data["summary"]), encoding="utf-8")
    else:
        data = {
            "subtypes": _read(CSV),
            "examples": _read(EXAMPLES_CSV),
            "summary": _read(SUMMARY_CSV),
        }
    problems = check_rows(data["subtypes"], data["examples"], data["summary"])
    note = NOTE.read_text(encoding="utf-8")
    want_note = splice(note, _table(data["subtypes"]))
    if args.check:
        stale = []
        if note != want_note:
            stale.append("note table")
        for path, key, fields in (
            (CSV, "subtypes", FIELDS),
            (EXAMPLES_CSV, "examples", EXAMPLE_FIELDS),
            (SUMMARY_CSV, "summary", SUMMARY_FIELDS),
        ):
            if not path.is_file() or path.read_text(encoding="utf-8") != _render(fields, data[key]):
                stale.append(path.name)
        if stale:
            problems.append("out of date (rerun without --check): " + ", ".join(stale))
        for problem in problems:
            print(f"dyn-847: FAIL {problem}", file=sys.stderr)
        if problems:
            return 1
        print(
            f"dyn-847: ok, {len(data['subtypes'])} subtype row(s), "
            f"{len(data['examples'])} example row(s)"
        )
        return 0
    NOTE.write_text(want_note, encoding="utf-8")
    for problem in problems:
        print(f"dyn-847: WARN {problem}", file=sys.stderr)
    print(
        f"dyn-847: wrote {CSV.name}, {EXAMPLES_CSV.name}, {SUMMARY_CSV.name} "
        f"and the note table"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
