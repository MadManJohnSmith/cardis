#!/usr/bin/env python3
"""Edge-use tail census over Dev: the 0x29/0x2a forms (N-250, #820).

The two 0xf1-family parts are blocked on edge-use tail bytes the decoder does
not accept (`0x29`, `0x2a`).  This census walks every Dev row of the manifest,
indexes the E5 records of the ones present, and writes one row per edge-use
whose tail is `0x29` or `0x2a`:

- the tail bytes and length, the record's payload byte offset in the file,
  the curve record and every p-curve form it lists with its surface class
  (and 0xf1 kind / underlying class);
- the edge's two vertex ids, the owning face ids with their surface classes,
  and whether the current `_decode_face` accepts each owning face;
- the start/end parameter records: their references, values, whether the
  curve id is keyed, which p-curve forms are keyed, the distance from each
  keyed 0x96 form's evaluated point to the independent vertex truth, and the
  distance from the curve-keyed value applied to the curve's first form
  (the first-form law);
- the vertex truth itself (every 0x96 form the vertex parameter records key,
  evaluated on its surface) with the spread among those points, and the
  ADR-0007 limit.

A per-part summary CSV counts every edge-use tail (not only these two), so
the census has a denominator.  Nothing is emitted and `src/` is not touched.

Sharded on the build VM: ``--offset/--limit`` select manifest rows and
``--out``/``--summary-out`` write one shard each, merged by sorting the rows.

    PYTHONPATH=src python3 scripts/triage/n250_edge_tail_census.py \
        --corpus-root /path/to/corpus --offset 0 --limit 150 \
        --out .runtime/tail/shard-0.csv --summary-out .runtime/tail/sum-0.csv
"""

from __future__ import annotations

import argparse
import csv
import math
import struct
from pathlib import Path

from catpart.brep.exact_solid import _corner_residual_limit
from catpart.geometry import e5_planar, grid

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/n250-edge-tail-census.csv"
SUMMARY_OUT = ROOT / "docs/evidence/data/n250-edge-tail-summary.csv"
TAILS = (b"\x29", b"\x2a")

COLUMNS = (
    "sha12",
    "path",
    "edge_use",
    "record_offset",
    "tail_hex",
    "tail_len",
    "curve_id",
    "curve_class",
    "forms",
    "v0",
    "v1",
    "start_refs",
    "start_values",
    "start_map_note",
    "end_refs",
    "end_values",
    "end_map_note",
    "start_curve_keyed",
    "end_curve_keyed",
    "start_keyed_forms",
    "end_keyed_forms",
    "start_form_dists",
    "end_form_dists",
    "start_first_dist",
    "end_first_dist",
    "faces",
    "face_surface_classes",
    "face_decodes",
    "truth_forms_v0",
    "truth_spread_v0",
    "truth_ids_v0",
    "truth_point_v0",
    "truth_forms_v1",
    "truth_spread_v1",
    "truth_ids_v1",
    "truth_point_v1",
    "limit_v0",
    "limit_v1",
    "verdict",
)

SUMMARY_COLUMNS = ("sha12", "tail_hex", "edge_uses", "faces")

SURFACE_NAMES = {
    e5_planar.PLANE: "plane",
    e5_planar.CYLINDER: "cylinder",
    e5_planar.CONE: "cone",
    e5_planar.TORUS: "torus",
    e5_planar.EXTRUSION: "extrusion",
    0xF1: "fillet",
    0xCB: "corner",
}


def _fmt(values: list[float] | tuple[float, ...] | None) -> str:
    if values is None:
        return ""
    return ";".join(f"{value:.17g}" for value in values)


def _fmt_ids(ids: list[int]) -> str:
    return ";".join(f"{value:#x}" for value in ids)


def _payload_offsets(data: bytes) -> dict[int, int]:
    """Record id -> payload byte offset, the map ``_record_index`` drops."""
    offsets: dict[int, int] = {}
    for lo, hi in grid.regions(data):
        for _run_start, payload, end, record_class in grid._records(data, lo, hi):
            start = payload - grid.E5_HEADER_BYTES
            record_id = struct.unpack_from("<I", data, start + 9)[0]
            offsets.setdefault(record_id, payload)
    return offsets


def _surface_info(
    records: dict[int, tuple[int, bytes]], form_id: int
) -> tuple[int, int, int, int | None, int | None] | None:
    """(form class, surface id, surface class, f1 kind, f1 underlying class)."""
    record = records.get(form_id)
    if record is None:
        return None
    surface_id = None
    surface_class = None
    kind = underlying = None
    refs = e5_planar._references(record[1])
    if refs is not None and len(refs[0]) == 1:
        surface_id = refs[0][0]
        surface = records.get(surface_id)
        if surface is not None:
            surface_class = surface[0]
            if surface_class == 0xF1:
                surface_refs = e5_planar._references(surface[1])
                if surface_refs is not None and surface_refs[0]:
                    if len(surface[1]) >= surface_refs[1] + 2:
                        kind = struct.unpack_from(
                            "<H", surface[1], surface_refs[1]
                        )[0]
                    under = records.get(surface_refs[0][0])
                    if under is not None:
                        underlying = under[0]
    return record[0], surface_id, surface_class, kind, underlying


def _evaluate(
    records: dict[int, tuple[int, bytes]], form_id: int, value: float
) -> tuple[float, float, float] | None:
    """Evaluate a 0x96 form at ``value`` on its surface (f1 kind 2 -> torus).

    A 0x97 arc on a plane is evaluated with the law this note measures:
    the payload carries the circle centre in the plane's (U, V)
    coordinates, the radius and the native arc-length limits, and a point
    at arc length ``s`` sits at angle ``s/R`` from U toward V.
    """
    record = records.get(form_id)
    if record is None:
        return None
    if record[0] == e5_planar.ARC_PCURVE:
        info = _surface_info(records, form_id)
        if info is None or info[2] != e5_planar.PLANE:
            return None
        refs = e5_planar._references(record[1])
        plane = records.get(info[1])
        if refs is None or plane is None:
            return None
        basis = e5_planar._plane_basis(plane[1])
        if basis is None:
            return None
        remainder = len(record[1]) - refs[1]
        if remainder == 56:
            values = struct.unpack_from("<7d", record[1], refs[1])
        elif remainder == 64:
            values = struct.unpack_from("<8d", record[1], refs[1])
        else:
            return None
        centre_u, centre_v, _unused, radius, s_min, s_max, marker = values[:7]
        if (
            not all(math.isfinite(word) for word in values)
            or radius <= 0.0
            or s_min >= s_max
            or abs(marker - 1.0) > 1e-9
        ):
            return None
        origin, u_axis, v_axis = basis
        angle = value / radius
        return tuple(
            origin[i]
            + (centre_u + radius * math.cos(angle)) * u_axis[i]
            + (centre_v + radius * math.sin(angle)) * v_axis[i]
            for i in range(3)
        )
    if record[0] != e5_planar.PCURVE:
        return None
    coeffs = e5_planar._pcurve96_coeffs(record[1])
    info = _surface_info(records, form_id)
    if coeffs is None or info is None or info[2] is None:
        return None
    u = coeffs[0] + coeffs[2] * value
    v = coeffs[1] + coeffs[3] * value
    surface = records[info[1]]
    if info[2] == e5_planar.PLANE:
        return e5_planar._plane_point(surface[1], u, v)
    if info[2] == e5_planar.CYLINDER:
        basis = e5_planar._cylinder_basis(surface[1])
        return None if basis is None else e5_planar._cylinder_point(basis, u, v)
    if info[2] == e5_planar.CONE:
        basis = e5_planar._cone_basis(surface[1])
        return None if basis is None else e5_planar._cone_point(basis, u, v)
    if info[2] == e5_planar.TORUS:
        basis = e5_planar._torus_basis(surface[1])
        return None if basis is None else e5_planar._torus_point(basis, u, v)
    if info[2] == 0xF1 and info[4] == e5_planar.TORUS:
        surface_refs = e5_planar._references(surface[1])
        if surface_refs is None or not surface_refs[0]:
            return None
        under = records.get(surface_refs[0][0])
        if under is None:
            return None
        basis = e5_planar._torus_basis(under[1])
        return None if basis is None else e5_planar._torus_point(basis, u, v)
    return None


def _vertex_forms(
    records: dict[int, tuple[int, bytes]], vertex_id: int
) -> dict[int, float]:
    values: dict[int, float] = {}
    vertex = records.get(vertex_id)
    if vertex is None or vertex[0] != 0xFE:
        return values
    refs = e5_planar._references(vertex[1])
    if refs is None:
        return values
    for ref_id in refs[0]:
        record = records.get(ref_id)
        if record is None or record[0] != 0x0D:
            continue
        vertex_refs = e5_planar._references(record[1])
        if vertex_refs is None:
            continue
        for parameter_id in vertex_refs[0]:
            parameter = records.get(parameter_id)
            if parameter is None or parameter[0] != e5_planar.PARAMETER:
                continue
            mapped = e5_planar._parameter_map(parameter[1])
            if mapped:
                values.update(mapped)
    return values


def _truth(
    records: dict[int, tuple[int, bytes]], vertex_id: int
) -> tuple[
    tuple[float, float, float] | None,
    int,
    float | None,
    list[int],
]:
    points = []
    ids = []
    for form_id, value in sorted(_vertex_forms(records, vertex_id).items()):
        point = _evaluate(records, form_id, value)
        if point is not None:
            points.append(point)
            ids.append(form_id)
    if not points:
        return None, 0, None, []
    spread = max(
        math.dist(first, second) for first in points for second in points
    )
    return points[0], len(points), spread, ids


def _parameter_layouts_with_dups(
    payload: bytes,
) -> tuple[list[int], list[tuple[list[float], list[int]]]] | None:
    """``e5_planar._parameter_layouts`` without its unique-reference rule.

    The 0x29/0x2a records repeat one id (measured: the repeated values are
    equal); the module refuses them before reading the layout, so the
    duplicate law needs the same length-closing parse here.
    """
    refs = e5_planar._references(payload)
    if refs is None or len(refs[0]) < 2 or refs[1] >= len(payload):
        return None
    count_tag = payload[refs[1]]
    layouts = []
    byte_count = count_tag - 0x80 if count_tag >= 0x80 else count_tag
    if count_tag >= 0x80:
        if refs[1] + 1 + 12 * byte_count in (len(payload), len(payload) - 3):
            layouts.append((byte_count, refs[1] + 1))
    else:
        for trailer in (0, 3):
            if refs[1] + 1 + 12 * byte_count + trailer == len(payload):
                layouts.append((byte_count, refs[1] + 1))
        if refs[1] + 4 <= len(payload):
            word_count = struct.unpack_from("<I", payload, refs[1])[0]
            for trailer in (0, 3):
                if refs[1] + 4 + 12 * word_count + trailer == len(payload):
                    layouts.append((word_count, refs[1] + 4))
    decoded = []
    for count, offset in layouts:
        if count != len(refs[0]) or payload[offset + 12 * count :] not in (
            b"",
            b"\x00\x00\x00",
        ):
            continue
        decoded.append(
            (
                [
                    struct.unpack_from("<d", payload, offset + 12 * index)[0]
                    for index in range(count)
                ],
                [
                    struct.unpack_from("<I", payload, offset + 12 * index + 8)[0]
                    for index in range(count)
                ],
            )
        )
    return refs[0], decoded


def _parameter_summary(
    records: dict[int, tuple[int, bytes]],
    parameter_id: int,
    first_form: int | None,
    truth: tuple[float, float, float] | None,
) -> tuple[str, str, str, str, str, str, str]:
    """Refs, values, curve-keyed, keyed forms, form distances, first-form dist."""
    parameter = records.get(parameter_id)
    if parameter is None:
        return "", "", "", "", "", "", ""
    refs = e5_planar._references(parameter[1])
    if refs is None:
        return "", "", "", "", "", "", ""
    mapped: dict[int, float] = {}
    note = ""
    parsed = _parameter_layouts_with_dups(parameter[1])
    if parsed is not None:
        ref_ids, layouts = parsed
        candidates = [
            values
            for values, markers in layouts
            if all(
                math.isfinite(value) and marker == 1
                for value, marker in zip(values, markers, strict=True)
            )
        ]
        if len(candidates) == 1:
            for ref_id, value in zip(ref_ids, candidates[0], strict=True):
                if ref_id in mapped and mapped[ref_id] != value:
                    note = "dup-conflict"
                elif ref_id in mapped:
                    note = "dup-ok"
                else:
                    mapped[ref_id] = value
        elif candidates:
            note = "ambiguous"
    elif len(set(refs[0])) != len(refs[0]):
        note = "dup-layout-unread"
    curve_keyed = ""
    keyed_forms = []
    distances = []
    first_distance = ""
    for ref_id in refs[0]:
        record = records.get(ref_id)
        if record is None:
            continue
        if record[0] in (
            e5_planar.CURVE,
            e5_planar.CIRCLE_CURVE,
            e5_planar.COMPOSITE_CURVE,
        ):
            curve_keyed = "yes"
            continue
        if record[0] not in (e5_planar.PCURVE, e5_planar.ARC_PCURVE):
            continue
        keyed_forms.append(ref_id)
        value = mapped.get(ref_id)
        if value is None or truth is None:
            continue
        point = _evaluate(records, ref_id, value)
        if point is None:
            continue
        distances.append(math.dist(point, truth))
        if ref_id == first_form:
            first_distance = f"{distances[-1]:.6g}"
    if first_form is not None and first_form not in keyed_forms and curve_keyed:
        value = next(iter(mapped.values()), None)
        if value is not None and truth is not None:
            point = _evaluate(records, first_form, value)
            if point is not None:
                first_distance = f"{math.dist(point, truth):.6g}"
    return (
        _fmt_ids(refs[0]),
        _fmt(list(mapped.values())),
        note,
        curve_keyed,
        _fmt_ids(keyed_forms),
        ";".join(f"{distance:.6g}" for distance in distances),
        first_distance,
    )


def _loop_edges(
    loop_payload: bytes, surface_id: int
) -> list[tuple[int, int]] | None:
    refs = e5_planar._references(loop_payload)
    if refs is None:
        return None
    edge_refs = list(refs[0])
    if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
        edge_refs = edge_refs[:-1]
    if len(edge_refs) % 2 == 1:
        return None
    return list(zip(edge_refs[::2], edge_refs[1::2], strict=True))


def _owning_faces(
    records: dict[int, tuple[int, bytes]]
) -> dict[int, set[int]]:
    owners: dict[int, set[int]] = {}
    for face_id, (record_class, payload) in records.items():
        if record_class != e5_planar.FACE:
            continue
        refs = e5_planar._references(payload)
        if refs is None or len(refs[0]) < 2:
            continue
        surface_id = refs[0][0]
        for loop_id in refs[0][1:]:
            loop = records.get(loop_id)
            if loop is None or loop[0] != e5_planar.LOOP:
                continue
            pairs = _loop_edges(loop[1], surface_id)
            if pairs is None:
                continue
            for _pcurve_id, edge_id in pairs:
                owners.setdefault(edge_id, set()).add(face_id)
    return owners


def _face_class(
    records: dict[int, tuple[int, bytes]], face_id: int
) -> int | None:
    refs = e5_planar._references(records[face_id][1])
    if refs is None or not refs[0]:
        return None
    surface = records.get(refs[0][0])
    return None if surface is None else surface[0]


def _flatten_forms(
    records: dict[int, tuple[int, bytes]], ref_ids: list[int]
) -> list[int]:
    collected: list[int] = []
    for ref_id in ref_ids:
        record = records.get(ref_id)
        if record is not None and record[0] in (
            e5_planar.CURVE,
            e5_planar.CIRCLE_CURVE,
            e5_planar.COMPOSITE_CURVE,
        ):
            sub = e5_planar._references(record[1])
            if sub is not None:
                collected.extend(_flatten_forms(records, sub[0]))
                continue
        collected.append(ref_id)
    return collected


def _part_rows(
    sha12: str,
    path: str,
    data: bytes,
    records: dict[int, tuple[int, bytes]],
    offsets: dict[int, int],
    owners: dict[int, set[int]],
    tail_counts: dict[str, int],
    tail_faces: dict[str, set[int]],
) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for edge_id, (record_class, payload) in sorted(records.items()):
        if record_class != e5_planar.EDGE_USE:
            continue
        refs = e5_planar._references(payload)
        if refs is None or len(refs[0]) != 5:
            continue
        tail = payload[refs[1] :]
        tail_counts[tail.hex()] = tail_counts.get(tail.hex(), 0) + 1
        faces = owners.get(edge_id, set())
        tail_faces.setdefault(tail.hex(), set()).update(faces)
        if tail not in TAILS:
            continue
        curve_id, v0, v1, start_id, end_id = refs[0]
        curve = records.get(curve_id)
        curve_class = None if curve is None else curve[0]
        curve_refs = (
            e5_planar._references(curve[1]) if curve is not None else None
        )
        forms = (
            _flatten_forms(records, curve_refs[0]) if curve_refs is not None else []
        )
        form_text = []
        first_form = forms[0] if forms else None
        for form_id in forms:
            info = _surface_info(records, form_id)
            if info is None:
                continue
            form_class, _surface_id, surface_class, kind, underlying = info
            name = SURFACE_NAMES.get(surface_class, f"{surface_class:#04x}" if surface_class is not None else "none")
            text = f"{form_id:#x}:{form_class:#04x}:{name}"
            if kind is not None:
                text += f"-k{kind}"
            if underlying is not None:
                text += f"-u{underlying:#04x}"
            form_text.append(text)
        truth0, forms0, spread0, ids0 = _truth(records, v0)
        truth1, forms1, spread1, ids1 = _truth(records, v1)
        (
            start_refs,
            start_values,
            start_note,
            start_curve,
            start_forms,
            start_dists,
            start_first,
        ) = _parameter_summary(records, start_id, first_form, truth0)
        (
            end_refs,
            end_values,
            end_note,
            end_curve,
            end_forms,
            end_dists,
            end_first,
        ) = _parameter_summary(records, end_id, first_form, truth1)
        limit0 = _corner_residual_limit((), truth0) if truth0 else None
        limit1 = _corner_residual_limit((), truth1) if truth1 else None
        distances = [
            float(value)
            for text in (start_dists, end_dists)
            for value in text.split(";")
            if value
        ]
        if not distances:
            verdict = "not-evaluable"
        else:
            worst = max(distances)
            limit = max(
                value for value in (limit0, limit1) if value is not None
            )
            verdict = "exact" if worst <= limit else "miss"
        face_classes = sorted(
            (face, _face_class(records, face)) for face in faces
        )
        rows.append(
            {
                "sha12": sha12,
                "path": path,
                "edge_use": f"{edge_id:#x}",
                "record_offset": str(offsets.get(edge_id, "")),
                "tail_hex": tail.hex(),
                "tail_len": str(len(tail)),
                "curve_id": f"{curve_id:#x}",
                "curve_class": ""
                if curve_class is None
                else f"{curve_class:#04x}",
                "forms": ";".join(form_text),
                "v0": str(v0),
                "v1": str(v1),
                "start_refs": start_refs,
                "start_values": start_values,
                "start_map_note": start_note,
                "end_refs": end_refs,
                "end_values": end_values,
                "end_map_note": end_note,
                "start_curve_keyed": start_curve,
                "end_curve_keyed": end_curve,
                "start_keyed_forms": start_forms,
                "end_keyed_forms": end_forms,
                "start_form_dists": start_dists,
                "end_form_dists": end_dists,
                "start_first_dist": start_first,
                "end_first_dist": end_first,
                "faces": ";".join(f"{face:#x}" for face, _ in face_classes),
                "face_surface_classes": ";".join(
                    f"{face:#x}:{cls:#04x}"
                    if cls is not None
                    else f"{face:#x}:none"
                    for face, cls in face_classes
                ),
                "face_decodes": ";".join(
                    f"{face:#x}:{'yes' if e5_planar._decode_face(face, records) is not None else 'no'}"
                    for face, _ in face_classes
                ),
                "truth_forms_v0": str(forms0),
                "truth_spread_v0": ""
                if spread0 is None
                else f"{spread0:.6g}",
                "truth_ids_v0": _fmt_ids(ids0),
                "truth_point_v0": _fmt(truth0),
                "truth_forms_v1": str(forms1),
                "truth_spread_v1": ""
                if spread1 is None
                else f"{spread1:.6g}",
                "truth_ids_v1": _fmt_ids(ids1),
                "truth_point_v1": _fmt(truth1),
                "limit_v0": ""
                if limit0 is None
                else f"{limit0:.6g}",
                "limit_v1": ""
                if limit1 is None
                else f"{limit1:.6g}",
                "verdict": verdict,
            }
        )
    return rows


def _dev_rows() -> list[dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        return [
            row for row in csv.DictReader(handle) if row["split"] == "dev"
        ]


def build(
    corpus_root: Path,
    offset: int = 0,
    limit: int | None = None,
    parts: set[str] | None = None,
) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    dev = _dev_rows()
    if parts is not None:
        dev = [row for row in dev if row["sha256"][:12] in parts]
    selected = dev[offset:] if limit is None else dev[offset : offset + limit]
    rows: list[dict[str, str]] = []
    summary: list[dict[str, str]] = []
    for entry in selected:
        sha12 = entry["sha256"][:12]
        payload_path = corpus_root / entry["local_path"]
        if not payload_path.is_file():
            continue
        data = payload_path.read_bytes()
        records = e5_planar._record_index(data)
        if records is None:
            continue
        offsets = _payload_offsets(data)
        owners = _owning_faces(records)
        tail_counts: dict[str, int] = {}
        tail_faces: dict[str, set[int]] = {}
        rows.extend(
            _part_rows(
                sha12,
                entry["path"],
                data,
                records,
                offsets,
                owners,
                tail_counts,
                tail_faces,
            )
        )
        for tail_hex, count in sorted(tail_counts.items()):
            summary.append(
                {
                    "sha12": sha12,
                    "tail_hex": tail_hex,
                    "edge_uses": str(count),
                    "faces": str(len(tail_faces.get(tail_hex, set()))),
                }
            )
    rows.sort(key=lambda row: (row["sha12"], int(row["edge_use"], 16)))
    summary.sort(key=lambda row: (row["sha12"], row["tail_hex"]))
    return rows, summary


def _write(path: Path, columns: tuple[str, ...], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--parts")
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--summary-out", type=Path, default=SUMMARY_OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate an existing CSV's header/width instead of writing",
    )
    args = parser.parse_args()
    if args.check:
        for path, columns in ((args.out, COLUMNS), (args.summary_out, SUMMARY_COLUMNS)):
            with path.open(newline="", encoding="utf-8") as handle:
                reader = csv.reader(handle)
                header = next(reader)
                if tuple(header) != columns:
                    raise SystemExit(f"{path}: header mismatch: {header}")
                for line_no, row in enumerate(reader, 2):
                    if len(row) != len(columns):
                        raise SystemExit(f"{path}:{line_no}: width {len(row)}")
        return 0
    if args.corpus_root is None:
        raise SystemExit("--corpus-root is required to rebuild")
    parts = set(args.parts.split(",")) if args.parts else None
    rows, summary = build(args.corpus_root, args.offset, args.limit, parts)
    _write(args.out, COLUMNS, rows)
    _write(args.summary_out, SUMMARY_COLUMNS, summary)
    print(f"rows={len(rows)} parts={len({row['sha12'] for row in rows})}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
