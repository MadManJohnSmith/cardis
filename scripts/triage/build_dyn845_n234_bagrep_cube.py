#!/usr/bin/env python3
"""Build the dyn-845 bag-rep Cube box search CSVs (issue #817, N-234).

The frame is the two Dev rows of
``docs/evidence/data/dyn-151-store-probes.csv`` with ``evidence_class ==
"bag-rep"``: ``CAAGsiCreateJoinSurface.CATPart`` (``2e1684b0e046``) and
``Cube.CATPart`` (``b00e31c89c8b``).  The search answers the issue's
question on both files, read-only:

1. every count-framed f32 array accepted by the shipped bag-rep display
   law (``display._bagrep_regions`` / ``display._bagrep_arrays``) is
   inspected as a point set for the 8 corners of a non-degenerate
   axis-aligned box (the box has 2 distinct values on each axis and the
   8 unique triples equal their Cartesian product);
2. every byte offset is also checked for 8 consecutive f32le triples
   that themselves form such a box (no dedup, no framing).

``--scan --corpus-root DIR`` sha256-verifies both Dev files against the
manifest and writes the two committed CSVs; ``--check`` reads committed
CSVs only, validates the frame and row invariants, and regenerates the
note table from the primary CSV.

Run::

    .venv/bin/python scripts/triage/build_dyn845_n234_bagrep_cube.py \
        --scan --corpus-root /home/alan/dev/catpart-corpus
    .venv/bin/python scripts/triage/build_dyn845_n234_bagrep_cube.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import itertools
import math
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-17-dyn-845-n234-bagrep-cube.md"
CSV = ROOT / "docs/evidence/data/dyn-845-n234-bagrep-cube.csv"
CORNERS_CSV = ROOT / "docs/evidence/data/dyn-845-n234-bagrep-cube-corners.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
PROBES = ROOT / "docs/evidence/data/dyn-151-store-probes.csv"
CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
BEGIN = "<!-- dyn-845:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-845:result-table:end -->"

FIELDS = (
    "sha256",
    "sha12",
    "path",
    "size_bytes",
    "l2_status",
    "failed_check",
    "disposition",
    "bagrep_arrays",
    "array_points",
    "array_unique_points",
    "contiguous8_box_hits",
    "contiguous8_box_offset",
    "contiguous8_box_axes",
    "array_box_hits",
    "array_box_axes",
    "box_record_start",
    "box_array_start",
    "box_count_at",
    "box_count_floats",
    "box_gap_bytes",
    "box_array_points",
    "box_corner_occurrences",
    "box_extra_points",
    "box_extra_point_offsets",
    "box_extra_points_list",
)
CORNER_FIELDS = (
    "sha256",
    "path",
    "basis",
    "corner_rank",
    "x",
    "y",
    "z",
    "occurrences",
    "offsets",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _num(value: float) -> str:
    return format(value, ".9g")


def frame_rows() -> list[dict[str, str]]:
    """The two bag-rep Dev rows of dyn-151, in sha256 order."""
    probes = [
        row for row in _read(PROBES)
        if row["evidence_class"] == "bag-rep" and row["split"] == "dev"
    ]
    probes.sort(key=lambda row: row["sha256"])
    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    census = {row["sha256"]: row for row in _read(CENSUS)}
    out = []
    for probe in probes:
        sha = probe["sha256"]
        if probe["path"] != manifest[sha]["path"]:
            raise SystemExit(f"dyn-845: {sha[:12]} path differs between dyn-151 and manifest")
        c = census[sha]
        if (
            c["l2_status"] != "fail"
            or c["failed_check"] != "empty-mesh"
            or c["disposition"] != "no-e5-geometry"
        ):
            raise SystemExit(f"dyn-845: {sha[:12]} is not a no-e5 empty-mesh failure in dyn-129")
        out.append(
            {
                "sha256": sha,
                "sha12": sha[:12],
                "path": probe["path"],
                "size_bytes": probe["size_bytes"],
                "l2_status": c["l2_status"],
                "failed_check": c["failed_check"],
                "disposition": c["disposition"],
            }
        )
    if len(out) != 2:
        raise SystemExit(f"dyn-845: expected 2 bag-rep Dev rows, got {len(out)}")
    return out


def _box(ln: list[tuple[float, float, float]], rn: list[tuple[float, float, float]]):
    """Return sorted axis pairs when the 8 points are an axis-aligned box."""
    for axis in range(3):
        if len({point[axis] for point in ln}) != 2:
            return None
    axes = [sorted({point[axis] for point in ln}) for axis in range(3)]
    for axis in axes:
        if not all(math.isfinite(value) for value in axis) or axis[0] == axis[1]:
            return None
    if set(ln) != set(itertools.product(*axes)):
        return None
    return axes


def _find_boxes(points: list[tuple[float, float, float]]):
    unique = sorted(dict.fromkeys(points))
    found = []
    if len(unique) < 8 or len(unique) > 32:
        return found
    for comb in itertools.combinations(unique, 8):
        axes = _box(list(comb), list(comb))
        if axes is not None:
            found.append((axes, comb))
    return found


def _clean(value: float) -> bool:
    """The bag-rep display envelope: no denormal/unscaled byte shifts."""
    return math.isfinite(value) and (
        value == 0.0 or 1e-6 <= abs(value) <= 1e6
    )


def _contiguous8_hits(data: bytes) -> list[tuple[int, object]]:
    """Offsets of 8 consecutive clean f32le triples forming a box."""
    hits = []
    for offset in range(0, len(data) - 96 + 1):
        values = struct.unpack_from("<24f", data, offset)
        if not all(_clean(value) for value in values):
            continue
        points = [tuple(values[i : i + 3]) for i in range(0, 24, 3)]
        if len(set(points)) != 8:
            continue
        axes = _box(points, points)
        if axes is not None:
            hits.append((offset, axes))
    return hits


def _format_axes(axes) -> str:
    return ";".join(
        f"{name}=" + ",".join(_num(value) for value in pair)
        for name, pair in zip("xyz", axes)
    )


def _find_count_at(data: bytes, array_start: int, count: int) -> int | None:
    for candidate in range(array_start - 20, array_start - 3):
        if candidate < 0 or candidate + 4 > len(data):
            continue
        if int.from_bytes(data[candidate : candidate + 4], "little") == count:
            return candidate
    return None


def _scan_part(frame: dict[str, str], corpus_root: Path):
    from catpart.geometry import display

    manifest = {row["sha256"]: row for row in _read(MANIFEST)}
    data_path = corpus_root / manifest[frame["sha256"]]["local_path"]
    data = data_path.read_bytes()
    if hashlib.sha256(data).hexdigest() != frame["sha256"]:
        raise SystemExit(f"dyn-845: {frame['sha12']} does not match the manifest sha256")
    contiguous = _contiguous8_hits(data)
    arrays = []
    for lo, hi in display._bagrep_regions(data):
        for start, count in display._bagrep_arrays(data, lo, hi):
            points = [
                struct.unpack_from("<3f", data, start + 12 * index)
                for index in range(count // 3)
            ]
            arrays.append((start, count, points))

    row = {
        **frame,
        "bagrep_arrays": str(len(arrays)),
        "array_points": str(sum(len(points) for _s, _c, points in arrays)),
        "array_unique_points": str(
            sum(len(set(points)) for _s, _c, points in arrays)
        ),
        "contiguous8_box_hits": str(len(contiguous)),
        "contiguous8_box_offset": "" if not contiguous else str(contiguous[0][0]),
        "contiguous8_box_axes": "" if not contiguous else _format_axes(contiguous[0][1]),
        "array_box_hits": "0",
        "array_box_axes": "",
        "box_record_start": "",
        "box_array_start": "",
        "box_count_at": "",
        "box_count_floats": "",
        "box_gap_bytes": "",
        "box_array_points": "",
        "box_corner_occurrences": "0",
        "box_extra_points": "0",
        "box_extra_point_offsets": "",
        "box_extra_points_list": "",
    }
    corners = []
    for hit_offset, hit_axes in contiguous:
        first_values = struct.unpack_from("<24f", data, hit_offset)
        hit_points = [
            tuple(first_values[i : i + 3]) for i in range(0, 24, 3)
        ]
        offset_by_point = {}
        for index, point in enumerate(hit_points):
            offset_by_point.setdefault(point, []).append(hit_offset + 12 * index)
        for rank, point in enumerate(sorted(offset_by_point)):
            offsets = sorted(offset_by_point[point])
            corners.append(
                {
                    "sha256": frame["sha256"],
                    "path": frame["path"],
                    "basis": "contiguous8",
                    "corner_rank": str(rank),
                    "x": _num(point[0]),
                    "y": _num(point[1]),
                    "z": _num(point[2]),
                    "occurrences": str(len(offsets)),
                    "offsets": ";".join(str(offset) for offset in offsets),
                }
            )
    for start, count, points in arrays:
        boxes = _find_boxes(points)
        if not boxes:
            continue
        axes, corner_points = boxes[0]
        corner_set = set(corner_points)
        count_at = _find_count_at(data, start, count)
        row["array_box_hits"] = str(
            int(row["array_box_hits"]) + sum(len(_find_boxes(pts)) for _s, _c, pts in arrays)
        )
        row["array_box_axes"] = _format_axes(axes)
        class_at = data.rfind(b"CATSurfacicRep", 0, start)
        if class_at >= 4 and int.from_bytes(data[class_at - 4 : class_at], "little") == 14:
            row["box_record_start"] = str(class_at - 4)
        row["box_array_start"] = str(start)
        row["box_count_at"] = "" if count_at is None else str(count_at)
        row["box_count_floats"] = str(count)
        row["box_gap_bytes"] = "" if count_at is None else str(start - (count_at + 4))
        row["box_array_points"] = str(len(points))
        offset_by_point: dict[tuple[float, float, float], list[int]] = {
            point: [] for point in corner_points
        }
        extras = []
        for index, point in enumerate(points):
            offset = start + 12 * index
            if point in corner_set:
                offset_by_point[point].append(offset)
            else:
                extras.append((point, offset))
        row["box_corner_occurrences"] = str(
            sum(len(offsets) for offsets in offset_by_point.values())
        )
        row["box_extra_points"] = str(len(extras))
        row["box_extra_point_offsets"] = ";".join(str(offset) for _p, offset in extras)
        row["box_extra_points_list"] = ";".join(
            f"{_num(point[0])},{_num(point[1])},{_num(point[2])}@{offset}"
            for point, offset in extras
        )
        for rank, point in enumerate(sorted(corner_points)):
            offsets = offset_by_point[point]
            corners.append(
                {
                    "sha256": frame["sha256"],
                    "path": frame["path"],
                    "basis": "display-array",
                    "corner_rank": str(rank),
                    "x": _num(point[0]),
                    "y": _num(point[1]),
                    "z": _num(point[2]),
                    "occurrences": str(len(offsets)),
                    "offsets": ";".join(str(offset) for offset in sorted(offsets)),
                }
            )
    return row, corners


def scan(corpus_root: Path) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    rows = []
    corners = []
    for frame in frame_rows():
        row, part_corners = _scan_part(frame, corpus_root)
        rows.append(row)
        corners.extend(part_corners)
    return rows, corners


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
    lines += ["| " + " | ".join(cell(row[f]) for f in FIELDS) + " |" for row in rows]
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"dyn-845: result-table markers not found in {NOTE.relative_to(ROOT)}")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def check_rows(
    rows: list[dict[str, str]], corners: list[dict[str, str]]
) -> list[str]:
    problems = []
    frame = frame_rows()
    if [(r["sha256"], r["path"]) for r in rows] != [
        (f["sha256"], f["path"]) for f in frame
    ]:
        problems.append("rows are not the dyn-151 bag-rep frame in sha256 order")
    for row, f in zip(rows, frame):
        for field in ("size_bytes", "l2_status", "failed_check", "disposition"):
            if row[field] != f[field]:
                problems.append(f"{row['sha12']}: {field} moved")
        if int(row["contiguous8_box_hits"]) > 0:
            if not row["contiguous8_box_offset"].isdigit():
                problems.append(f"{row['sha12']}: contiguous box offset is not numeric")
            axes = row["contiguous8_box_axes"].split(";")
            if len(axes) != 3 or any(
                len(axis.split("=", 1)[-1].split(",")) != 2 for axis in axes
            ):
                problems.append(f"{row['sha12']}: contiguous box axes are not three pairs")
        if int(row["array_box_hits"]) > 0:
            if int(row["box_corner_occurrences"]) + int(row["box_extra_points"]) != int(
                row["box_array_points"]
            ):
                problems.append(f"{row['sha12']}: corner+extra != box array points")
            if int(row["box_array_points"]) != int(row["box_count_floats"]) // 3:
                problems.append(f"{row['sha12']}: box array points != count / 3")
            if row["box_count_at"] and int(row["box_gap_bytes"]) != (
                int(row["box_array_start"]) - int(row["box_count_at"]) - 4
            ):
                problems.append(f"{row['sha12']}: box_gap_bytes does not match offsets")
            if row["box_record_start"] and int(row["box_record_start"]) >= int(
                row["box_array_start"]
            ):
                problems.append(f"{row['sha12']}: box_record_start is after array")
            extra_offsets = (
                row["box_extra_point_offsets"].split(";")
                if row["box_extra_point_offsets"]
                else []
            )
            if len(extra_offsets) != int(row["box_extra_points"]):
                problems.append(f"{row['sha12']}: extra point offsets count mismatch")
            axes = row["array_box_axes"].split(";")
            if len(axes) != 3:
                problems.append(f"{row['sha12']}: array_box_axes does not name three axes")
            else:
                for axis in axes:
                    if len(axis.split("=", 1)[-1].split(",")) != 2:
                        problems.append(f"{row['sha12']}: box axis is not a pair")
        part_corners = [c for c in corners if c["sha256"] == row["sha256"]]
        by_basis = {
            basis: [c for c in part_corners if c["basis"] == basis]
            for basis in ("contiguous8", "display-array")
        }
        if len(by_basis["contiguous8"]) != 8 * int(row["contiguous8_box_hits"]):
            problems.append(f"{row['sha12']}: contiguous8 corner rows mismatch")
        if len(by_basis["display-array"]) != 8 * int(row["array_box_hits"]):
            problems.append(f"{row['sha12']}: display-array corner rows mismatch")
        for basis, group in by_basis.items():
            for offset in range(0, len(group), 8):
                chunk = group[offset : offset + 8]
                if [int(c["corner_rank"]) for c in chunk] != list(range(8)):
                    problems.append(f"{row['sha12']}: {basis} ranks are not 0..7")
        if by_basis["display-array"] and sum(
            int(c["occurrences"]) for c in by_basis["display-array"]
        ) != int(row["box_corner_occurrences"]):
            problems.append(f"{row['sha12']}: corner occurrences do not sum")
        for corner in part_corners:
            offsets = corner["offsets"].split(";") if corner["offsets"] else []
            if len(offsets) != int(corner["occurrences"]):
                problems.append(f"{row['sha12']}: corner offset count mismatch")
            if offsets != sorted(offsets, key=int):
                problems.append(f"{row['sha12']}: corner offsets are not ordered")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="validate committed CSVs, write nothing")
    parser.add_argument("--scan", action="store_true", help="re-measure the 2 Dev parts")
    parser.add_argument("--corpus-root", type=Path)
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        rows, corners = scan(args.corpus_root)
        CSV.write_text(_render(FIELDS, rows), encoding="utf-8")
        CORNERS_CSV.write_text(_render(CORNER_FIELDS, corners), encoding="utf-8")
    else:
        rows = _read(CSV)
        corners = _read(CORNERS_CSV)
    problems = check_rows(rows, corners)
    note = NOTE.read_text(encoding="utf-8")
    want_note = splice(note, _table(rows))
    if args.check:
        if note != want_note:
            problems.append("note table is out of date")
        for problem in problems:
            print(f"dyn-845: FAIL {problem}", file=sys.stderr)
        if problems:
            return 1
        print(f"dyn-845: ok, {len(rows)} part row(s), {len(corners)} corner row(s)")
        return 0
    NOTE.write_text(want_note, encoding="utf-8")
    for problem in problems:
        print(f"dyn-845: WARN {problem}", file=sys.stderr)
    print(
        f"dyn-845: wrote {CSV.name} ({len(rows)} rows), {CORNERS_CSV.name} "
        f"({len(corners)} rows) and the note table"
    )
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
