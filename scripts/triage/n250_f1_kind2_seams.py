#!/usr/bin/env python3
"""0xf1 fillet patch seams: boundary corners, 3D points and residuals.

With ``--kind 2`` (the default), for every kind-2 0xf1 face of the two N-250
Dev parts this reads the face's loop, decodes each 0x96 p-curve as a line in
the underlying 0xcc torus' (u, v) plane, intersects consecutive lines to get
the patch corners, and maps every corner to 3D with the measured torus map
(N-251: ``theta = u/R``, ``phi = v/r``).  ``--kind 3`` does the same for the
kind-3 faces on their 0xcb ref0, except that no 0xcb 3D map exists yet: the
corner (u, v), the vertex truth and the distance from that truth to the
0xcb head point are written, and the verdict is ``no-surface-map`` (or
``parallel-lines`` at a pole, where two lines do not intersect).  One row per
(face, edge, endpoint):

- the p-curve id and its line coefficients;
- the corner (u, v) and the 3D torus point;
- the parameter record value for that form, when the edge or its vertex
  carries one, and the 3D point at that value;
- the vertex truth: every 0x96 form the vertex's parameter records key,
  evaluated on its own surface (plane, cylinder, cone, torus, or 0xf1 kind 2
  through its ref0 torus), with the spread among them;
- the residual between the torus corner and the vertex truth, the residual
  between the torus corner and the torus point at the recorded parameter,
  and the ADR-0007 limit.

No geometry is emitted and ``src/`` is not touched.  Deterministic: rows sort
by part sha12 then face, edge and vertex id.

    PYTHONPATH=src python3 scripts/triage/n250_f1_kind2_seams.py \
        --corpus-root /path/to/corpus
    PYTHONPATH=src python3 scripts/triage/n250_f1_kind2_seams.py \
        --corpus-root /path/to/corpus --kind 3
"""

from __future__ import annotations

import argparse
import csv
import math
import struct
from pathlib import Path

from catpart.geometry import e5_planar
from catpart.brep.exact_solid import _corner_residual_limit

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
OUT = ROOT / "docs/evidence/data/n250-f1-kind2-seams.csv"
OUT_KIND3 = ROOT / "docs/evidence/data/n250-f1-kind3-corners.csv"
PAIRS_OUT = ROOT / "docs/evidence/data/n250-f1-kind2-seam-pairs.csv"

PAIRS_COLUMNS = (
    "sha12",
    "curve_id",
    "face_a",
    "face_b",
    "samples",
    "max_distance",
    "limit",
    "verdict",
)

PARTS = (
    "03212512bd13",
    "b90b748115f4",
)

#: kind -> (underlying surface class, whether a 3D map exists for it)
KINDS = {
    2: (e5_planar.TORUS, True),
    3: (0xCB, False),
}

COLUMNS = (
    "sha12",
    "f1_kind",
    "face_id",
    "edge_use",
    "curve_id",
    "vertex_id",
    "pcurve_id",
    "line_u0",
    "line_v0",
    "line_du",
    "line_dv",
    "native_start",
    "native_end",
    "loop_bounds",
    "corner_in_bounds",
    "corner_u",
    "corner_v",
    "torus_point",
    "parameter_value",
    "parameter_source",
    "point_at_parameter",
    "truth_point",
    "cb_head_point",
    "truth_distance_to_cb_head",
    "truth_forms",
    "truth_spread",
    "truth_independent_forms",
    "truth_independent_spread",
    "residual_vs_truth",
    "residual_vs_parameter",
    "peer_faces",
    "residual_vs_peer",
    "limit",
    "verdict",
)


def _fmt(point: tuple[float, ...] | None) -> str:
    if point is None:
        return ""
    return " ".join(f"{value:.17g}" for value in point)


def _surface_point(
    records: dict[int, tuple[int, bytes]], form_id: int, value: float
) -> tuple[float, float, float] | None:
    """Evaluate one 0x96 form at ``value`` on its own surface."""
    record = records.get(form_id)
    if record is None or record[0] != e5_planar.PCURVE:
        return None
    coeffs = e5_planar._pcurve96_coeffs(record[1])
    refs = e5_planar._references(record[1])
    if coeffs is None or refs is None or len(refs[0]) != 1:
        return None
    u = coeffs[0] + coeffs[2] * value
    v = coeffs[1] + coeffs[3] * value
    surface_id = refs[0][0]
    surface = records.get(surface_id)
    if surface is None:
        return None
    if surface[0] == e5_planar.PLANE:
        return e5_planar._plane_point(surface[1], u, v)
    if surface[0] == e5_planar.CYLINDER:
        basis = e5_planar._cylinder_basis(surface[1])
        return None if basis is None else e5_planar._cylinder_point(basis, u, v)
    if surface[0] == e5_planar.CONE:
        basis = e5_planar._cone_basis(surface[1])
        return None if basis is None else e5_planar._cone_point(basis, u, v)
    if surface[0] == e5_planar.TORUS:
        basis = e5_planar._torus_basis(surface[1])
        return None if basis is None else e5_planar._torus_point(basis, u, v)
    if surface[0] == 0xF1:
        surface_refs = e5_planar._references(surface[1])
        if surface_refs is None or not surface_refs[0]:
            return None
        underlying = records.get(surface_refs[0][0])
        if underlying is None or underlying[0] != e5_planar.TORUS:
            return None
        basis = e5_planar._torus_basis(underlying[1])
        return None if basis is None else e5_planar._torus_point(basis, u, v)
    return None


def _vertex_forms(
    records: dict[int, tuple[int, bytes]], vertex_id: int
) -> dict[int, float]:
    """Every (form, value) the parameter records of one vertex carry."""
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
    records: dict[int, tuple[int, bytes]],
    vertex_id: int,
    exclude: int | None = None,
) -> tuple[
    tuple[float, float, float] | None, int, float | None, int, float | None
]:
    """Vertex truth: first evaluated point, form count, spread.

    ``exclude`` drops one form (the seam's own p-curve) so the independent
    count and spread do not count the point under test as its own truth.
    """
    points = []
    independent = []
    forms = 0
    for form_id, value in sorted(_vertex_forms(records, vertex_id).items()):
        record = records.get(form_id)
        if record is None or record[0] != e5_planar.PCURVE:
            continue
        point = _surface_point(records, form_id, value)
        if point is None:
            continue
        forms += 1
        points.append(point)
        if form_id != exclude:
            independent.append(point)
    if not points:
        return None, 0, None, 0, None
    spread = max(
        math.dist(first, second) for first in points for second in points
    )
    independent_spread = (
        max(
            math.dist(first, second)
            for first in independent
            for second in independent
        )
        if independent
        else None
    )
    return points[0], forms, spread, len(independent), independent_spread


def _line_intersection(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> tuple[float, float] | None:
    u0, v0, du, dv = first
    u1, v1, eu, ev = second
    determinant = du * ev - dv * eu
    if abs(determinant) < 1e-12:
        return None
    delta_u, delta_v = u1 - u0, v1 - v0
    t = (delta_u * ev - delta_v * eu) / determinant
    return u0 + du * t, v0 + dv * t


def _limit(point: tuple[float, float, float]) -> float:
    return _corner_residual_limit((), point)


def build(corpus_root: Path, kind: int = 2) -> list[dict[str, str]]:
    underlying_class, has_map = KINDS[kind]
    manifest = {}
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            manifest[row["sha256"][:12]] = row
    rows: list[dict[str, str]] = []
    torus_by_face: dict[tuple[str, str], tuple] = {}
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
        _body, faces = next(
            (body, face_list) for body, face_list in linked if len(face_list) == max_faces
        )
        for face_id in faces:
            face = records[face_id]
            face_refs = e5_planar._references(face[1])
            if face_refs is None:
                continue
            surface_id = face_refs[0][0]
            surface = records.get(surface_id)
            if surface is None or surface[0] != 0xF1:
                continue
            surface_refs = e5_planar._references(surface[1])
            if surface_refs is None or not surface_refs[0]:
                continue
            f1_kind = int.from_bytes(
                surface[1][surface_refs[1] : surface_refs[1] + 2], "little"
            )
            underlying = records.get(surface_refs[0][0])
            if (
                f1_kind != kind
                or underlying is None
                or underlying[0] != underlying_class
            ):
                continue
            torus = (
                e5_planar._torus_basis(underlying[1]) if has_map else None
            )
            if torus is not None:
                torus_by_face[(sha12, f"{face_id:#x}")] = torus
            cb_head = None
            if not has_map:
                underlying_refs = e5_planar._references(underlying[1])
                if underlying_refs is not None and len(underlying[1]) >= underlying_refs[1] + 24:
                    cb_head = struct.unpack_from("<3d", underlying[1], underlying_refs[1])
            if has_map and torus is None:
                continue
            for loop_id in face_refs[0][1:]:
                loop = records.get(loop_id)
                if loop is None or loop[0] != e5_planar.LOOP:
                    continue
                loop_refs = e5_planar._references(loop[1])
                if loop_refs is None:
                    continue
                edge_refs = list(loop_refs[0])
                if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
                    edge_refs = edge_refs[:-1]
                pairs = list(zip(edge_refs[::2], edge_refs[1::2], strict=True))
                loop_bounds = None
                if len(loop[1]) - loop_refs[1] == 82 + 6 * len(pairs):
                    loop_bounds = struct.unpack_from(
                        "<4d", loop[1], loop_refs[1] + 9 + 6 * len(pairs)
                    )
                lines: list[tuple[float, float, float, float]] = []
                natives: list[tuple[float, float] | None] = []
                metas = []
                for pcurve_id, edge_id in pairs:
                    pcurve = records.get(pcurve_id)
                    coeffs = (
                        e5_planar._pcurve96_coeffs(pcurve[1]) if pcurve else None
                    )
                    edge = records.get(edge_id)
                    edge_use = e5_planar._references(edge[1]) if edge else None
                    if coeffs is None or edge_use is None:
                        lines.append((0.0, 0.0, 0.0, 0.0))
                        natives.append(None)
                        metas.append((pcurve_id, edge_id, None, None, None))
                        continue
                    lines.append(coeffs[:4])
                    natives.append((coeffs[4], coeffs[5]))
                    curve_id, v0, v1, start_id, end_id = edge_use[0]
                    start = records.get(start_id)
                    end = records.get(end_id)
                    start_values = (
                        e5_planar._parameter_map(start[1]) if start else None
                    ) or {}
                    end_values = (
                        e5_planar._parameter_map(end[1]) if end else None
                    ) or {}
                    metas.append(
                        (pcurve_id, edge_id, v0, v1, (start_values, end_values, curve_id))
                    )
                for index, (pcurve_id, edge_id, v0, v1, extra) in enumerate(metas):
                    if extra is None:
                        continue
                    start_values, end_values, curve_id = extra
                    coeffs = lines[index]
                    previous = lines[index - 1]
                    following = lines[(index + 1) % len(lines)]
                    # The loop visits edge i between the corner shared with
                    # edge i-1 and the one shared with edge i+1; a stored
                    # edge-use direction (v0 -> v1) may run either way.
                    previous_vertices = {
                        value
                        for value in (metas[index - 1][2], metas[index - 1][3])
                        if value is not None
                    }
                    following_vertices = {
                        value
                        for value in (
                            metas[(index + 1) % len(metas)][2],
                            metas[(index + 1) % len(metas)][3],
                        )
                        if value is not None
                    }
                    shared_previous = previous_vertices & {v0, v1}
                    shared_following = following_vertices & {v0, v1}
                    corner_sides = []
                    if len(shared_previous) == 1:
                        vertex_id = next(iter(shared_previous))
                        corner_sides.append(
                            (
                                vertex_id,
                                previous,
                                start_values if vertex_id == v0 else end_values,
                            )
                        )
                    if len(shared_following) == 1:
                        vertex_id = next(iter(shared_following))
                        corner_sides.append(
                            (
                                vertex_id,
                                following,
                                start_values if vertex_id == v0 else end_values,
                            )
                        )
                    native = natives[index] or (0.0, 0.0)
                    for vertex_id, following_line, values in corner_sides:
                        corner = _line_intersection(coeffs, following_line)
                        parallel = corner is None
                        torus_point = (
                            e5_planar._torus_point(torus, corner[0], corner[1])
                            if has_map and corner is not None
                            else None
                        )
                        if has_map and torus_point is None:
                            continue
                        parameter_value = None
                        parameter_source = ""
                        if pcurve_id in values:
                            parameter_value = values[pcurve_id]
                            parameter_source = "pcurve"
                        point_at_parameter = (
                            None
                            if parameter_value is None or not has_map
                            else e5_planar._torus_point(
                                torus,
                                coeffs[0] + coeffs[2] * parameter_value,
                                coeffs[1] + coeffs[3] * parameter_value,
                            )
                        )
                        truth_point, truth_forms, truth_spread, independent, independent_spread = _truth(
                            records, vertex_id, pcurve_id
                        )
                        limit = _limit(torus_point) if torus_point is not None else None
                        residual_truth = (
                            None
                            if torus_point is None or truth_point is None or independent == 0
                            else math.dist(torus_point, truth_point)
                        )
                        residual_parameter = (
                            None
                            if torus_point is None or point_at_parameter is None
                            else math.dist(torus_point, point_at_parameter)
                        )
                        worst = max(
                            value
                            for value in (residual_truth, residual_parameter)
                            if value is not None
                        ) if (residual_truth is not None or residual_parameter is not None) else None
                        if parallel:
                            verdict = (
                                "parallel-lines"
                                if truth_point is not None
                                else "not-evaluable"
                            )
                        elif not has_map:
                            verdict = (
                                "no-surface-map"
                                if truth_point is not None
                                else "not-evaluable"
                            )
                        elif worst is None:
                            verdict = "not-evaluable"
                        else:
                            verdict = "exact" if worst <= limit else "miss"
                        rows.append(
                            {
                                "sha12": sha12,
                                "f1_kind": str(kind),
                                "face_id": f"{face_id:#x}",
                                "edge_use": f"{edge_id:#x}",
                                "curve_id": f"{curve_id:#x}",
                                "vertex_id": str(vertex_id),
                                "pcurve_id": f"{pcurve_id:#x}",
                                "line_u0": f"{coeffs[0]:.17g}",
                                "line_v0": f"{coeffs[1]:.17g}",
                                "line_du": f"{coeffs[2]:.17g}",
                                "line_dv": f"{coeffs[3]:.17g}",
                                "native_start": f"{native[0]:.17g}",
                                "native_end": f"{native[1]:.17g}",
                                "loop_bounds": ""
                                if loop_bounds is None
                                else ";".join(f"{value:.17g}" for value in loop_bounds),
                                "corner_in_bounds": ""
                                if loop_bounds is None or corner is None
                                else str(
                                    loop_bounds[0] - 1e-9
                                    <= corner[0]
                                    <= loop_bounds[2] + 1e-9
                                    and loop_bounds[1] - 1e-9
                                    <= corner[1]
                                    <= loop_bounds[3] + 1e-9
                                ),
                                "corner_u": ""
                                if corner is None
                                else f"{corner[0]:.17g}",
                                "corner_v": ""
                                if corner is None
                                else f"{corner[1]:.17g}",
                                "torus_point": _fmt(torus_point),
                                "parameter_value": ""
                                if parameter_value is None
                                else f"{parameter_value:.17g}",
                                "parameter_source": parameter_source,
                                "point_at_parameter": _fmt(point_at_parameter),
                                "truth_point": _fmt(truth_point),
                                "cb_head_point": _fmt(cb_head),
                                "truth_distance_to_cb_head": ""
                                if cb_head is None or truth_point is None
                                else f"{math.dist(cb_head, truth_point):.6g}",
                                "truth_forms": str(truth_forms),
                                "truth_spread": ""
                                if truth_spread is None
                                else f"{truth_spread:.6g}",
                                "truth_independent_forms": str(independent),
                                "truth_independent_spread": ""
                                if independent_spread is None
                                else f"{independent_spread:.6g}",
                                "residual_vs_truth": ""
                                if residual_truth is None
                                else f"{residual_truth:.6g}",
                                "residual_vs_parameter": ""
                                if residual_parameter is None
                                else f"{residual_parameter:.6g}",
                                "peer_faces": "",
                                "residual_vs_peer": "",
                                "limit": ""
                                if limit is None
                                else f"{limit:.6g}",
                                "verdict": verdict,
                            }
                        )
    # Seam residual between the fillet patches: at one vertex every kind-2
    # face that reaches it has a corner point; compare them pairwise.
    by_vertex: dict[tuple[str, str], dict[str, tuple[float, ...]]] = {}
    for row in rows:
        if not row["torus_point"]:
            continue
        key = (row["sha12"], row["vertex_id"])
        by_vertex.setdefault(key, {})[row["face_id"]] = tuple(
            float(value) for value in row["torus_point"].split()
        )
    for row in rows:
        if not row["torus_point"]:
            continue
        peers = by_vertex[(row["sha12"], row["vertex_id"])]
        point = tuple(float(value) for value in row["torus_point"].split())
        others = [
            value for face, value in peers.items() if face != row["face_id"]
        ]
        row["peer_faces"] = ";".join(sorted(face for face in peers if face != row["face_id"]))
        row["residual_vs_peer"] = (
            "" if not others else f"{max(math.dist(point, other) for other in others):.6g}"
        )
    # Whole-seam residual: a curve shared by two kind-2 faces is sampled
    # between the same two corner vertices on both tori.
    pair_rows: list[dict[str, str]] = []
    if has_map:
        by_seam: dict[tuple[str, str, str], dict[str, dict[str, str]]] = {}
        for row in rows:
            if not row["corner_u"]:
                continue
            by_seam.setdefault(
                (row["sha12"], row["curve_id"], row["face_id"]), {}
            )[row["vertex_id"]] = row
        seams: dict[tuple[str, str], dict[str, dict[str, dict[str, str]]]] = {}
        for (sha12, curve_id, face_id), corners in by_seam.items():
            if len(corners) != 2:
                continue
            seams.setdefault((sha12, curve_id), {})[face_id] = corners
        for (sha12, curve_id), sides in seams.items():
            if len(sides) != 2:
                continue
            (face_a, corners_a), (face_b, corners_b) = sorted(sides.items())
            if set(corners_a) != set(corners_b):
                continue
            shared = sorted(corners_a)
            torus_a = torus_by_face[(sha12, face_a)]
            torus_b = torus_by_face[(sha12, face_b)]
            first_a = corners_a[shared[0]]
            u0, v0, du, dv = (
                float(first_a[key])
                for key in ("line_u0", "line_v0", "line_du", "line_dv")
            )
            norm = du * du + dv * dv
            parameters_a = [
                ((float(corners_a[v]["corner_u"]) - u0) * du
                 + (float(corners_a[v]["corner_v"]) - v0) * dv) / norm
                for v in shared
            ]
            first_b = corners_b[shared[0]]
            u0b, v0b, dub, dvb = (
                float(first_b[key])
                for key in ("line_u0", "line_v0", "line_du", "line_dv")
            )
            norm_b = dub * dub + dvb * dvb
            parameters_b = [
                ((float(corners_b[v]["corner_u"]) - u0b) * dub
                 + (float(corners_b[v]["corner_v"]) - v0b) * dvb) / norm_b
                for v in shared
            ]
            worst = 0.0
            samples = 9
            for index in range(samples):
                fraction = index / (samples - 1)
                ta = parameters_a[0] + fraction * (parameters_a[1] - parameters_a[0])
                tb = parameters_b[0] + fraction * (parameters_b[1] - parameters_b[0])
                point_a = e5_planar._torus_point(torus_a, u0 + du * ta, v0 + dv * ta)
                point_b = e5_planar._torus_point(torus_b, u0b + dub * tb, v0b + dvb * tb)
                if point_a is None or point_b is None:
                    continue
                worst = max(worst, math.dist(point_a, point_b))
            limit = _limit(point_a)
            pair_rows.append(
                {
                    "sha12": sha12,
                    "curve_id": curve_id,
                    "face_a": face_a,
                    "face_b": face_b,
                    "samples": str(samples),
                    "max_distance": f"{worst:.6g}",
                    "limit": f"{limit:.6g}",
                    "verdict": "exact" if worst <= limit else "miss",
                }
            )
    rows.sort(
        key=lambda row: (
            row["sha12"],
            int(row["face_id"], 16),
            int(row["edge_use"], 16),
            int(row["vertex_id"]),
        )
    )
    pair_rows.sort(key=lambda row: (row["sha12"], int(row["curve_id"], 16)))
    return rows, pair_rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--kind", type=int, choices=sorted(KINDS), default=2)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--pairs-out", type=Path, default=PAIRS_OUT)
    parser.add_argument(
        "--check",
        action="store_true",
        help="validate an existing CSV's header/width instead of writing",
    )
    args = parser.parse_args()
    if args.out is None:
        args.out = OUT if args.kind == 2 else OUT_KIND3
    if args.check:
        for path, columns in ((args.out, COLUMNS), (args.pairs_out, PAIRS_COLUMNS)):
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
    rows, pair_rows = build(args.corpus_root, args.kind)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    if args.kind == 2:
        with args.pairs_out.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=PAIRS_COLUMNS)
            writer.writeheader()
            writer.writerows(pair_rows)
    verdicts: dict[str, int] = {}
    for row in rows:
        verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
    print(f"rows={len(rows)} " + " ".join(f"{k}={v}" for k, v in sorted(verdicts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
