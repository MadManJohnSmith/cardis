#!/usr/bin/env python3
"""Per-face blocker diagnosis for the two 0xf1-family Dev parts (N-250, #820).

For each part in ``PARTS`` this reads the Dev corpus file (split = dev only),
picks the winner linked body exactly like ``scripts/triage/build_dyn129_census.py``
(largest face list), and writes one row per face:

- the face surface class, and for a 0xf1 fillet its kind u16 and underlying
  ref0 class;
- the loop count and the edge count;
- the p-curve classes the face's edge-uses list, per edge;
- the edge-use tail bytes;
- the seam edges: edges whose curve record is shared with another face of
  the same body, with the sharing face ids;
- whether the current decoder's ``_decode_face`` accepts the face, and when
  it does not, the first blocker in the order the decoder checks.

No geometry is emitted and ``src/`` is not touched.  Deterministic: rows
sort by part sha12 then face id, and no float or timestamp reaches the CSV.

    PYTHONPATH=src python3 scripts/triage/n250_f1_face_diagnosis.py \
        --corpus-root /path/to/corpus
"""

from __future__ import annotations

import argparse
import collections
import csv
import struct
import tempfile
from pathlib import Path

from catpart.geometry import build_export, e5_planar

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/n250-f1-face-diagnosis.csv"
L2_OUT = ROOT / "docs/evidence/data/n250-f1-l2-status.csv"
BLOCKERS_OUT = ROOT / "docs/evidence/data/n250-f1-blockers.csv"

L2_COLUMNS = (
    "sha12",
    "path",
    "vertex_count",
    "triangle_count",
    "warning_classes",
)

BLOCKERS_COLUMNS = (
    "sha12",
    "face_id",
    "surface_name",
    "blocker",
)

PARTS = (
    "03212512bd13",
    "b90b748115f4",
)

COLUMNS = (
    "sha12",
    "path",
    "body_id",
    "face_id",
    "surface_id",
    "surface_class",
    "surface_name",
    "f1_kind",
    "f1_underlying_class",
    "loops",
    "edges",
    "pcurve_classes",
    "edge_tails",
    "seam_curves",
    "seam_faces",
    "decodes",
    "first_blocker",
)

SURFACE_NAMES = {
    e5_planar.PLANE: "plane",
    e5_planar.CYLINDER: "cylinder",
    e5_planar.CONE: "cone",
    e5_planar.TORUS: "torus",
    e5_planar.EXTRUSION: "extrusion",
    0xF1: "fillet",
    0xCB: "corner",
    0xF4: "srf-f4",
    0xE7: "srf-e7",
}


def _surface_name(record_class: int | None) -> str:
    if record_class is None:
        return "none"
    return SURFACE_NAMES.get(record_class, f"class-{record_class:#04x}")


def _f1_kind(payload: bytes) -> tuple[int | None, int | None]:
    """(kind u16, ref0 class) of a 0xf1 record, without guessing."""
    refs = e5_planar._references(payload)
    if refs is None or not refs[0]:
        return None, None
    tail = payload[refs[1] :]
    kind = struct.unpack_from("<H", tail, 0)[0] if len(tail) >= 2 else None
    return kind, None


def _loop_edges(
    loop_payload: bytes, surface_id: int
) -> tuple[list[tuple[int, int]], int] | None:
    """(p-curve, edge-use) pairs and the loop tail length, or None."""
    refs = e5_planar._references(loop_payload)
    if refs is None:
        return None
    edge_refs = list(refs[0])
    if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
        edge_refs = edge_refs[:-1]
    if len(edge_refs) % 2 == 1:
        return None
    return list(zip(edge_refs[::2], edge_refs[1::2], strict=True)), len(
        loop_payload
    ) - refs[1]


def _face_blocker(
    face_id: int,
    surface_id: int,
    surface_class: int,
    loop_ids: list[int],
    records: dict[int, tuple[int, bytes]],
) -> str:
    """Blockers of one face, in the order ``_decode_face`` checks them.

    A 0xf1 face always fails at the surface first; the loop and edge
    checks are still reported after it, so the CSV shows every missing
    piece of one fillet face, not only the first.
    """
    blockers: list[str] = []
    if surface_class == 0xF1:
        kind, _ = _f1_kind(records[surface_id][1])
        blockers.append(f"surface-0xf1-kind-{kind}")
    elif surface_class not in (
        e5_planar.PLANE,
        e5_planar.CYLINDER,
        e5_planar.CONE,
        e5_planar.EXTRUSION,
    ):
        return f"surface-{surface_class:#04x}"
    elif surface_class in (
        e5_planar.CYLINDER,
        e5_planar.CONE,
        e5_planar.EXTRUSION,
    ) and len(loop_ids) != 1:
        return "multi-loop-curved-face"
    for loop_id in loop_ids:
        loop_record = records.get(loop_id)
        if loop_record is None or loop_record[0] != e5_planar.LOOP:
            blockers.append("loop-record")
            continue
        parsed = _loop_edges(loop_record[1], surface_id)
        if parsed is None:
            blockers.append("loop-refs")
            continue
        pairs, tail_length = parsed
        edge_count = len(pairs)
        if edge_count < 2:
            blockers.append("loop-edges")
            continue
        loop_refs = e5_planar._references(loop_record[1])
        tail_bytes = 9 if len(loop_refs[0]) == 2 * edge_count + 1 else 7
        if tail_length != tail_bytes + 6 * edge_count:
            blockers.append(
                f"loop-tail-{tail_length}-on-{_surface_name(surface_class)}"
            )
        for pcurve_id, edge_id in pairs:
            edge = records.get(edge_id)
            if edge is None or edge[0] != e5_planar.EDGE_USE:
                blockers.append("edge-use-record")
                continue
            edge_refs = e5_planar._references(edge[1])
            if edge_refs is None or len(edge_refs[0]) != 5:
                blockers.append("edge-use-refs")
                continue
            tail = edge[1][edge_refs[1] :]
            if tail not in e5_planar._EDGE_USE_TAILS:
                blockers.append(f"edge-tail-{tail.hex()}")
                continue
            curve_id, _v0, _v1, start_id, end_id = edge_refs[0]
            curve = records.get(curve_id)
            if curve is None or curve[0] not in (
                e5_planar.CURVE,
                e5_planar.CIRCLE_CURVE,
                e5_planar.COMPOSITE_CURVE,
            ):
                blockers.append("curve-record")
                continue
            start = records.get(start_id)
            end = records.get(end_id)
            if (
                start is None
                or start[0] != e5_planar.PARAMETER
                or end is None
                or end[0] != e5_planar.PARAMETER
            ):
                blockers.append("parameter-record")
                continue
            if e5_planar._parameter_map(start[1]) is None or (
                e5_planar._parameter_map(end[1]) is None
            ):
                blockers.append("parameter-map")
                continue
            if e5_planar._decode_edge(pcurve_id, edge_id, records) is None:
                blockers.append("edge-evaluation")
    if not blockers:
        return "none"
    return ";".join(dict.fromkeys(blockers))


def _face_rows(
    sha12: str,
    path: str,
    body_id: int,
    faces: list[int],
    records: dict[int, tuple[int, bytes]],
) -> list[dict[str, str]]:
    # Seam edges: the curve record an edge-use references is shared by every
    # face whose loop lists an edge-use with that curve.
    curve_faces: dict[int, set[int]] = collections.defaultdict(set)
    face_edges: dict[int, list[tuple[int, int, int]]] = {}
    for face_id in faces:
        fr = e5_planar._references(records[face_id][1])
        if fr is None:
            continue
        surface_id = fr[0][0]
        edges: list[tuple[int, int, int]] = []
        for loop_id in fr[0][1:]:
            loop = records.get(loop_id)
            if loop is None or loop[0] != e5_planar.LOOP:
                continue
            parsed = _loop_edges(loop[1], surface_id)
            if parsed is None:
                continue
            for pcurve_id, edge_id in parsed[0]:
                edge = records.get(edge_id)
                if edge is None:
                    continue
                edge_refs = e5_planar._references(edge[1])
                if edge_refs is None or not edge_refs[0]:
                    continue
                curve_id = edge_refs[0][0]
                edges.append((curve_id, pcurve_id, edge_id))
                curve_faces[curve_id].add(face_id)
        face_edges[face_id] = edges

    rows: list[dict[str, str]] = []
    for face_id in faces:
        face_record = records[face_id]
        face_refs = e5_planar._references(face_record[1])
        if face_refs is None:
            continue
        surface_id = face_refs[0][0]
        surface_record = records.get(surface_id)
        surface_class = surface_record[0] if surface_record else None
        kind = underlying = None
        if surface_class == 0xF1:
            kind, _ = _f1_kind(surface_record[1])
            f1_refs = e5_planar._references(surface_record[1])
            if f1_refs is not None and f1_refs[0]:
                underlying_record = records.get(f1_refs[0][0])
                if underlying_record is not None:
                    underlying = underlying_record[0]
        classes = collections.Counter()
        tails = []
        seam_curves = set()
        seam_faces = set()
        for curve_id, _pcurve_id, edge_id in face_edges.get(face_id, []):
            edge = records[edge_id]
            edge_refs = e5_planar._references(edge[1])
            if edge_refs is not None:
                tails.append(edge[1][edge_refs[1] :].hex())
            curve = records.get(curve_id)
            if curve is not None and (curve_refs := e5_planar._references(curve[1])):
                for ref_id in curve_refs[0]:
                    record = records.get(ref_id)
                    if record is not None:
                        classes[record[0]] += 1
            others = curve_faces[curve_id] - {face_id}
            if others:
                seam_curves.add(curve_id)
                seam_faces.update(others)
        loop_ids = list(face_refs[0][1:])
        blocker = _face_blocker(
            face_id, surface_id, surface_class, loop_ids, records
        )
        decodes = e5_planar._decode_face(face_id, records) is not None
        rows.append(
            {
                "sha12": sha12,
                "path": path,
                "body_id": str(body_id),
                "face_id": f"{face_id:#x}",
                "surface_id": f"{surface_id:#x}",
                "surface_class": f"{surface_class:#04x}"
                if surface_class is not None
                else "",
                "surface_name": _surface_name(surface_class),
                "f1_kind": "" if kind is None else str(kind),
                "f1_underlying_class": ""
                if underlying is None
                else f"{underlying:#04x}",
                "loops": str(len(loop_ids)),
                "edges": str(len(face_edges.get(face_id, []))),
                "pcurve_classes": ";".join(
                    f"{record_class:#04x}:{count}"
                    for record_class, count in sorted(classes.items())
                ),
                "edge_tails": ";".join(sorted(set(tails))),
                "seam_curves": ";".join(f"{value:#x}" for value in sorted(seam_curves)),
                "seam_faces": ";".join(f"{value:#x}" for value in sorted(seam_faces)),
                "decodes": "yes" if decodes else "no",
                "first_blocker": blocker,
            }
        )
    return rows


def build(
    corpus_root: Path,
) -> tuple[
    list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]
]:
    manifest = {}
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            manifest[row["sha256"][:12]] = row
    rows: list[dict[str, str]] = []
    l2_rows: list[dict[str, str]] = []
    blocker_rows: list[dict[str, str]] = []
    for sha12 in PARTS:
        entry = manifest.get(sha12)
        if entry is None or entry["split"] != "dev":
            continue
        payload_path = corpus_root / entry["local_path"]
        if not payload_path.is_file():
            continue
        records = e5_planar._record_index(payload_path.read_bytes())
        if records is None:
            continue
        linked = e5_planar._linked_bodies(records)
        if not linked:
            continue
        max_faces = max(len(faces) for _, faces in linked)
        body_id, faces = next(
            (body, face_list) for body, face_list in linked if len(face_list) == max_faces
        )
        part_rows = _face_rows(
            sha12,
            entry["path"],
            body_id,
            list(faces),
            records,
        )
        rows.extend(part_rows)
        for row in part_rows:
            for blocker in row["first_blocker"].split(";"):
                if blocker == "none":
                    continue
                blocker_rows.append(
                    {
                        "sha12": sha12,
                        "face_id": row["face_id"],
                        "surface_name": row["surface_name"],
                        "blocker": blocker,
                    }
                )
        with tempfile.TemporaryDirectory() as directory:
            summary = build_export(payload_path, Path(directory) / "export.ply")
        l2_rows.append(
            {
                "sha12": sha12,
                "path": entry["path"],
                "vertex_count": str(summary["vertex_count"]),
                "triangle_count": str(summary["triangle_count"]),
                "warning_classes": ";".join(
                    sorted({warning["class"] for warning in summary["warnings"]})
                ),
            }
        )
    rows.sort(key=lambda row: (row["sha12"], int(row["face_id"], 16)))
    l2_rows.sort(key=lambda row: row["sha12"])
    blocker_rows.sort(
        key=lambda row: (row["sha12"], int(row["face_id"], 16), row["blocker"])
    )
    return rows, l2_rows, blocker_rows


def _check(path: Path, columns: tuple[str, ...]) -> int:
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader)
        if tuple(header) != columns:
            raise SystemExit(f"{path}: header mismatch: {header}")
        for line_no, row in enumerate(reader, 2):
            if len(row) != len(columns):
                raise SystemExit(f"{path}:{line_no}: width {len(row)}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    parser.add_argument("--l2-out", type=Path, default=L2_OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate an existing CSV's header/width instead of writing",
    )
    parser.add_argument("--blockers-out", type=Path, default=BLOCKERS_OUT)
    args = parser.parse_args()
    if args.check:
        _check(args.out, COLUMNS)
        _check(args.l2_out, L2_COLUMNS)
        _check(args.blockers_out, BLOCKERS_COLUMNS)
        return 0
    if args.corpus_root is None:
        raise SystemExit("--corpus-root is required to rebuild")
    rows, l2_rows, blocker_rows = build(args.corpus_root)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    with args.l2_out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=L2_COLUMNS)
        writer.writeheader()
        writer.writerows(l2_rows)
    with args.blockers_out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=BLOCKERS_COLUMNS)
        writer.writeheader()
        writer.writerows(blocker_rows)
    counts = collections.Counter(
        (row["sha12"], row["decodes"]) for row in rows
    )
    for (sha12, decodes), count in sorted(counts.items()):
        print(f"{sha12} decodes={decodes}: {count}")
    for row in l2_rows:
        print(
            f"{row['sha12']} export vertices={row['vertex_count']} "
            f"triangles={row['triangle_count']} warnings={row['warning_classes']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
