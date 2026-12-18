#!/usr/bin/env python3
"""Build the dyn-848 section-profile CSVs and Result table (issue #815, N-232).

The frame is the seven Dev parts of the #815 list: three copies of the
WT15x54 tee profile, two copies of the WT18x179.5 tee profile, one C10x15.3
channel profile and the 511.000_NOTE A part.  Every file is sha256-verified
against the manifest; held-out v2 is never opened (ADR-0005).

``--scan --corpus-root DIR`` reads each file with the shipped store locator
(``catpart.geometry.store``) and walks the ``05 08 01`` vertex records inside
the located CATStdCont body (``catpart.geometry.pool.VREC``): each record is
15 bytes, ``05 08 01`` plus three little-endian f32 coordinates.  A
contiguous run of N records immediately preceded by the four bytes
``02 01 04 <N>`` is the section-profile outline; the builder measures its
planarity, closure, bounding box, shoelace area and perimeter and writes:

* ``docs/evidence/data/dyn-848-n232-section-profiles.csv`` -- one row per part;
* ``docs/evidence/data/dyn-848-n232-vertex-records.csv`` -- one row per vertex
  record inside the located store body;
* ``docs/evidence/data/dyn-848-n232-section-profiles.svg`` -- the three
  section outlines drawn from the vertex rows;
* the Result table in the note between the dyn-848 markers.

Default and ``--check`` read committed CSVs only and validate the frame,
the per-part invariants, the outline metrics recomputed from the vertex CSV,
the SVG and the note table; ``--check`` writes nothing.

Run::

    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn848_n232_section_profiles.py \
        --scan --corpus-root /home/alan/dev/catpart-corpus
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn848_n232_section_profiles.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.geometry import pool, store  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-17-dyn-848-n232-section-profiles.md"
CSV = ROOT / "docs/evidence/data/dyn-848-n232-section-profiles.csv"
VERTICES = ROOT / "docs/evidence/data/dyn-848-n232-vertex-records.csv"
SVG = ROOT / "docs/evidence/data/dyn-848-n232-section-profiles.svg"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
PROBES = ROOT / "docs/evidence/data/dyn-151-store-probes.csv"
BLOCKS = ROOT / "docs/evidence/data/dyn-151-store-probes-blocks.csv"
BEGIN = "<!-- dyn-848:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-848:result-table:end -->"

#: The #815 part list, in sha256 order (the issue lists the same seven parts).
PARTS = (
    "4e8feabe34c9b620c4b0950081c55d92921e33b2803a857f64e98cc905a6cd61",
    "550e4e2673beabf7421e7cfc2cd477ecabb0d4bcbacfa15c22d1c399daed071f",
    "65564a9bbcafb35b46bed9360538bd629a6111b0d74f7b78a0676bec7a23e908",
    "853788c3cb1ff0772eadbee81976a6671cdca400995058661e3dca688c5ee1a4",
    "9fa8cb5a11b7eb633f19d49e16357826d4376c8bdc68634dfd37eeb18d1dcc1b",
    "be3ff691460057190537a39b2a0653b00f715b171e1defd830e439f510bb9455",
    "e1cef8ab71c538009799fc62bc4d0b7e09cd629eb3c5c2d4d6e8869cd5342f43",
)

NODE_RECORD = b"\x04\x04\xfd\xff"
PROFILE_PREFIX = b"\x02\x01\x04"
VREC_LEN = 15

FIELDS = (
    "sha256",
    "sha12",
    "path",
    "model",
    "profile_kind",
    "size_bytes",
    "store_block",
    "body_lo",
    "body_hi",
    "body_bytes",
    "node_records",
    "raw_vrec_hits_file",
    "raw_vrec_hits_body",
    "vertex_records",
    "profile_vertices",
    "extra_vertex_records",
    "model_parts",
    "same_profile_as_first",
    "all_z_zero",
    "closed",
    "width_mm",
    "height_mm",
    "area_mm2",
    "perimeter_mm",
    "bbox_x_min",
    "bbox_x_max",
    "bbox_y_min",
    "bbox_y_max",
    "verdict",
    "reason",
)
VERTEX_FIELDS = (
    "sha256",
    "sha12",
    "path",
    "model",
    "record_index",
    "offset",
    "x",
    "y",
    "z",
    "run_index",
    "run_length",
    "prefix_hex",
    "role",
    "profile_order",
)
TABLE_FIELDS = (
    "sha12",
    "model",
    "profile_vertices",
    "extra_vertex_records",
    "node_records",
    "width_mm",
    "height_mm",
    "area_mm2",
    "perimeter_mm",
    "profile_kind",
    "all_z_zero",
    "closed",
    "verdict",
    "reason",
)
MODEL_ORDER = ("WT15x54", "WT18x179.5", "C10x15.3")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _num(value: float) -> str:
    return format(value, ".17g")


def _fixed(value: float, digits: int = 6) -> str:
    return format(value, f".{digits}f")


def _model(path: str) -> tuple[str, str]:
    name = Path(path).name.removesuffix(".CATPart")
    if name.startswith("WT15x54"):
        return "WT15x54", "tee"
    if name.startswith("WT18x179.5"):
        return "WT18x179.5", "tee"
    if name.startswith("C10x15.3"):
        return "C10x15.3", "channel"
    return name, "none"


def _frame() -> list[dict[str, str]]:
    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    census = {row["sha256"]: row for row in _read(CENSUS)}
    probes = {row["sha256"]: row for row in _read(PROBES)}
    out = []
    for sha in PARTS:
        meta = manifest.get(sha)
        if meta is None:
            raise SystemExit(f"dyn-848: {sha[:12]} missing from manifest")
        c = census.get(sha)
        p = probes.get(sha)
        if c is None or p is None:
            raise SystemExit(f"dyn-848: {sha[:12]} missing from dyn-129/dyn-151")
        if meta["split"] != "dev" or meta["kind"] != "part":
            raise SystemExit(f"dyn-848: {sha[:12]} is not a Dev part")
        if (
            c["l2_status"] != "fail"
            or c["failed_check"] != "empty-mesh"
            or c["disposition"] != "no-e5-geometry"
        ):
            raise SystemExit(f"dyn-848: {sha[:12]} is not a no-e5 empty-mesh failure")
        if p["evidence_class"] != "vertex-records":
            raise SystemExit(f"dyn-848: {sha[:12]} is not dyn-151 vertex-records")
        model, kind = _model(meta["path"])
        out.append(
            {
                "sha256": sha,
                "sha12": sha[:12],
                "path": meta["path"],
                "model": model,
                "profile_kind": kind,
            }
        )
    return out


def _profile_metrics(vertices: list[tuple[float, float, float]]) -> dict[str, object]:
    if len(vertices) < 3:
        return {
            "all_z_zero": "",
            "closed": "",
            "width_mm": "",
            "height_mm": "",
            "area_mm2": "",
            "perimeter_mm": "",
            "bbox_x_min": "",
            "bbox_x_max": "",
            "bbox_y_min": "",
            "bbox_y_max": "",
        }
    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]
    edges = []
    for index, (x, y, _z) in enumerate(vertices):
        nx, ny, _nz = vertices[(index + 1) % len(vertices)]
        edges.append(math.hypot(nx - x, ny - y))
    area = abs(
        sum(
            vertices[i][0] * vertices[(i + 1) % len(vertices)][1]
            - vertices[(i + 1) % len(vertices)][0] * vertices[i][1]
            for i in range(len(vertices))
        )
        / 2
    )
    return {
        "all_z_zero": "yes" if all(z == 0.0 for z in zs) else "no",
        "closed": "yes" if all(edge > 1e-6 for edge in edges) else "no",
        "width_mm": _fixed(max(xs) - min(xs)),
        "height_mm": _fixed(max(ys) - min(ys)),
        "area_mm2": _fixed(area),
        "perimeter_mm": _fixed(sum(edges)),
        "bbox_x_min": _fixed(min(xs)),
        "bbox_x_max": _fixed(max(xs)),
        "bbox_y_min": _fixed(min(ys)),
        "bbox_y_max": _fixed(max(ys)),
    }


def _runs(offsets: list[int]) -> list[list[int]]:
    runs: list[list[int]] = []
    for offset in offsets:
        if runs and offset == runs[-1][-1] + VREC_LEN:
            runs[-1].append(offset)
        else:
            runs.append([offset])
    return runs


def _decode_part(meta: dict[str, str], corpus_root: Path) -> tuple[dict[str, str], list[dict[str, str]]]:
    source = corpus_root / meta["local_path"]
    raw = source.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if digest != meta["sha256"]:
        raise SystemExit(f"dyn-848: {meta['sha256'][:12]} sha256 mismatch at {source}")

    blocks = store.valid_blocks(raw)
    d8 = int.from_bytes(raw[8:12], "big")
    span = None
    for block, name in blocks:
        if name != "CATStdCont":
            continue
        span = store.locate_store(
            raw, block, blocks, d8, container=store.CONTAINER_OTHER
        )
        if span is not None:
            break
    if span is None:
        raise SystemExit(f"dyn-848: {meta['sha256'][:12]} has no located CATStdCont")

    body_lo, body_hi = span.body_lo, span.body_hi
    body = raw[body_lo:body_hi]
    nodes = len(store.find_all(body, NODE_RECORD, 0, len(body)))
    raw_file_hits = len(store.find_all(raw, pool.VREC, 0, len(raw)))
    body_offsets = [body_lo + off for off in store.find_all(body, pool.VREC, 0, len(body))]
    runs = _runs(body_offsets)
    role_by_offset: dict[int, tuple[int, int, str, str, str]] = {}
    profile_offsets: list[int] = []
    profile_runs: list[list[int]] = []
    for run_index, run in enumerate(runs):
        prefix = raw[run[0] - 4 : run[0]] if run[0] >= 4 else b""
        prefix_hex = prefix.hex()
        is_profile = len(prefix) == 4 and prefix[:3] == PROFILE_PREFIX and prefix[3] == len(run)
        role = "profile" if is_profile else "extra"
        if is_profile:
            profile_runs.append(run)
        for offset in run:
            role_by_offset[offset] = (
                run_index,
                len(run),
                prefix_hex,
                role,
                "",
            )
    for run in profile_runs:
        profile_offsets.extend(run)
    profile_order = {offset: index + 1 for index, offset in enumerate(profile_offsets)}
    records: list[dict[str, str]] = []
    vertices: list[tuple[float, float, float]] = []
    profile_vertices: list[tuple[float, float, float]] = []
    for index, offset in enumerate(body_offsets):
        x, y, z = struct.unpack_from("<3f", raw, offset + 3)
        run_index, run_length, prefix_hex, role, _unused = role_by_offset[offset]
        if role == "profile":
            profile_vertices.append((x, y, z))
        vertices.append((x, y, z))
        records.append(
            {
                "sha256": meta["sha256"],
                "sha12": meta["sha12"],
                "path": meta["path"],
                "model": meta["model"],
                "record_index": str(index + 1),
                "offset": str(offset),
                "x": _num(x),
                "y": _num(y),
                "z": _num(z),
                "run_index": str(run_index + 1),
                "run_length": str(run_length),
                "prefix_hex": prefix_hex,
                "role": role,
                "profile_order": str(profile_order[offset]) if offset in profile_order else "",
            }
        )
    metrics = _profile_metrics(profile_vertices)
    row = {
        "sha256": meta["sha256"],
        "sha12": meta["sha12"],
        "path": meta["path"],
        "model": meta["model"],
        "profile_kind": meta["profile_kind"],
        "size_bytes": str(len(raw)),
        "store_block": str(span.block_start),
        "body_lo": str(body_lo),
        "body_hi": str(body_hi),
        "body_bytes": str(body_hi - body_lo),
        "node_records": str(nodes),
        "raw_vrec_hits_file": str(raw_file_hits),
        "raw_vrec_hits_body": str(len(body_offsets)),
        "vertex_records": str(len(body_offsets)),
        "profile_vertices": str(len(profile_vertices)),
        "extra_vertex_records": str(len(body_offsets) - len(profile_vertices)),
        "model_parts": "",
        "same_profile_as_first": "",
        **{key: str(value) for key, value in metrics.items()},
        "verdict": "documented-negative",
        "reason": "profile-only" if profile_vertices else "no-profile-vertices",
    }
    return row, records


def scan(corpus_root: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    frame = _frame()
    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    rows: list[dict[str, str]] = []
    vertices: list[dict[str, str]] = []
    per_part_vertices: dict[str, list[tuple[float, float, float]]] = {}
    for meta in frame:
        row, records = _decode_part(manifest[meta["sha256"]] | meta, corpus_root)
        rows.append(row)
        vertices.extend(records)
        per_part_vertices[meta["sha256"]] = [
            (float(record["x"]), float(record["y"]), float(record["z"]))
            for record in records
            if record["role"] == "profile"
        ]
    model_counts: dict[str, int] = {}
    for row in rows:
        model_counts[row["model"]] = model_counts.get(row["model"], 0) + 1
    first_profile: dict[str, list[tuple[float, float, float]]] = {}
    for row in rows:
        model = row["model"]
        row["model_parts"] = str(model_counts[model])
        points = per_part_vertices[row["sha256"]]
        if not points:
            row["same_profile_as_first"] = "n/a"
            continue
        if model not in first_profile:
            first_profile[model] = points
            row["same_profile_as_first"] = "yes"
        else:
            row["same_profile_as_first"] = "yes" if points == first_profile[model] else "no"
    return rows, vertices


def render_csv(rows: list[dict[str, str]], fields: tuple[str, ...] = FIELDS) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(fields), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        "| " + " | ".join(TABLE_FIELDS) + " |",
        "|" + "---|" * len(TABLE_FIELDS),
    ]
    lines += ["| " + " | ".join(cell(row[f]) for f in TABLE_FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def render_svg(vertices: list[dict[str, str]]) -> str:
    by_model: dict[str, list[tuple[float, float]]] = {}
    canonical: dict[str, str] = {}
    for row in vertices:
        if row["role"] != "profile":
            continue
        model = row["model"]
        if model not in canonical:
            canonical[model] = row["sha256"]
        if row["sha256"] != canonical[model]:
            continue
        by_model.setdefault(model, []).append((float(row["x"]), float(row["y"])))
    width, height = 960, 360
    panel_w, plot_top, plot_h = 320, 50, 280
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">',
        '  <rect width="100%" height="100%" fill="#f8fafc"/>',
    ]
    for index, model in enumerate(MODEL_ORDER):
        points = by_model.get(model)
        if not points:
            continue
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        x_min, x_max = min(xs), max(xs)
        y_min, y_max = min(ys), max(ys)
        span_x = x_max - x_min or 1.0
        span_y = y_max - y_min or 1.0
        scale = min(250.0 / span_x, 270.0 / span_y)
        dx = index * panel_w + (panel_w - span_x * scale) / 2 - x_min * scale
        dy = plot_top + (plot_h - span_y * scale) / 2 + y_max * scale
        mapped = [(x * scale + dx, dy - y * scale) for x, y in points]
        point_text = " ".join(f"{x:.3f},{y:.3f}" for x, y in mapped)
        lines += [
            f'  <g id="profile-{index + 1}">',
            f'    <text x="{index * panel_w + 20}" y="32" font-family="sans-serif" '
            f'font-size="16" fill="#0f172a">{model} ({len(points)} vertices)</text>',
            f'    <polygon points="{point_text}" fill="#dbeafe" stroke="#1d4ed8" '
            f'stroke-width="2"/>',
        ]
        for px, py in mapped:
            lines.append(f'    <circle cx="{px:.3f}" cy="{py:.3f}" r="2.5" fill="#1d4ed8"/>')
        lines.append("  </g>")
    lines.append("</svg>")
    return "\n".join(lines) + "\n"


def _validate(rows: list[dict[str, str]], vertices: list[dict[str, str]]) -> list[str]:
    problems: list[str] = []
    if [row["sha256"] for row in rows] != list(PARTS):
        problems.append("primary CSV frame differs from the #815 list")
        return problems
    if len(rows) != 7:
        problems.append(f"expected 7 primary rows, got {len(rows)}")
    for row in rows:
        if row["verdict"] != "documented-negative":
            problems.append(f"{row['sha12']}: unexpected verdict {row['verdict']}")
        points = [
            (float(v["x"]), float(v["y"]), float(v["z"]))
            for v in vertices
            if v["sha256"] == row["sha256"] and v["role"] == "profile"
        ]
        if int(row["profile_vertices"]) != len(points):
            problems.append(f"{row['sha12']}: profile vertex count mismatch")
        record_total = sum(1 for v in vertices if v["sha256"] == row["sha256"])
        if int(row["vertex_records"]) != record_total:
            problems.append(f"{row['sha12']}: vertex record count mismatch")
        if int(row["extra_vertex_records"]) != record_total - len(points):
            problems.append(f"{row['sha12']}: extra vertex record count mismatch")
        if row["same_profile_as_first"] != ("yes" if points else "n/a"):
            problems.append(f"{row['sha12']}: same_profile_as_first mismatch")
        metrics = _profile_metrics(points)
        for key in (
            "all_z_zero",
            "closed",
            "width_mm",
            "height_mm",
            "area_mm2",
            "perimeter_mm",
            "bbox_x_min",
            "bbox_x_max",
            "bbox_y_min",
            "bbox_y_max",
        ):
            if row[key] != str(metrics[key]):
                problems.append(f"{row['sha12']}: {key} mismatch ({row[key]} != {metrics[key]})")
    for row in rows:
        if row["reason"] == "profile-only" and row["profile_kind"] == "none":
            problems.append("profile-only row without a profile kind")
        expected_reason = "profile-only" if int(row["profile_vertices"]) else "no-profile-vertices"
        if row["reason"] != expected_reason:
            problems.append(f"{row['sha12']}: reason does not match the profile count")
        expected_parts = sum(1 for other in rows if other["model"] == row["model"])
        if row["model_parts"] != str(expected_parts):
            problems.append(f"{row['sha12']}: model_parts mismatch")
    if CSV.read_text(encoding="utf-8") != render_csv(rows):
        problems.append("primary CSV is not in canonical form")
    if VERTICES.read_text(encoding="utf-8") != render_csv(vertices, VERTEX_FIELDS):
        problems.append("vertex CSV is not in canonical form")
    return problems


def build() -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    rows = _read(CSV)
    vertices = _read(VERTICES)
    problems = _validate(rows, vertices)
    frame = _frame()
    if [
        (row["sha256"], row["path"], row["model"], row["profile_kind"]) for row in rows
    ] != [
        (item["sha256"], item["path"], item["model"], item["profile_kind"])
        for item in frame
    ]:
        problems.append("primary CSV does not match the manifest/dyn-129/dyn-151 frame")
    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    probes = {row["sha256"]: row for row in _read(PROBES)}
    located = {
        row["sha256"]: row
        for row in _read(BLOCKS)
        if row["outcome"] == "located" and row["block_name"] == "CATStdCont"
    }
    for row in rows:
        sha = row["sha256"]
        if int(row["size_bytes"]) != int(manifest[sha]["size_bytes"]):
            problems.append(f"{row['sha12']}: size_bytes differs from manifest")
        block = located.get(sha)
        if block is None:
            problems.append(f"{row['sha12']}: no located CATStdCont block in dyn-151")
            continue
        for key in ("body_lo", "body_hi"):
            if row[key] != block[key]:
                problems.append(f"{row['sha12']}: {key} differs from dyn-151")
        if row["node_records"] != probes[sha]["node_records"]:
            problems.append(f"{row['sha12']}: node_records differs from dyn-151")
        if row["raw_vrec_hits_file"] != probes[sha]["vrec_hits"]:
            problems.append(f"{row['sha12']}: raw_vrec_hits_file differs from dyn-151")
    if problems:
        raise SystemExit("dyn-848: " + "; ".join(problems))
    return rows, vertices


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _unused, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="read the corpus and write the CSVs")
    parser.add_argument("--corpus-root", type=Path, help="corpus root for --scan")
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        rows, vertices = scan(args.corpus_root)
        outputs = {
            CSV: render_csv(rows),
            VERTICES: render_csv(vertices, VERTEX_FIELDS),
            SVG: render_svg(vertices),
            NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
        }
        if args.check:
            stale = [
                path.relative_to(ROOT).as_posix()
                for path, text in outputs.items()
                if not path.is_file() or path.read_text(encoding="utf-8") != text
            ]
            if stale:
                print(
                    f"dyn-848: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                    file=sys.stderr,
                )
                return 1
            print(f"dyn-848: ok, {len(rows)} part row(s), {len(vertices)} vertex row(s)")
            return 0
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
        print(
            f"dyn-848: wrote {CSV.relative_to(ROOT)}, {VERTICES.relative_to(ROOT)}, "
            f"{SVG.relative_to(ROOT)} and the note table, {len(rows)} part row(s), "
            f"{len(vertices)} vertex row(s)"
        )
        return 0
    rows, vertices = build()
    outputs = {
        SVG: render_svg(vertices),
        NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows)),
    }
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in outputs.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(
                f"dyn-848: FAIL, out of date (rerun without --check): {', '.join(stale)}",
                file=sys.stderr,
            )
            return 1
        print(f"dyn-848: ok, {len(rows)} part row(s), {len(vertices)} vertex row(s)")
        return 0
    for path, text in outputs.items():
        path.write_text(text, encoding="utf-8")
    print(
        f"dyn-848: wrote {SVG.relative_to(ROOT)} and the note table, "
        f"{len(rows)} part row(s), {len(vertices)} vertex row(s)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
