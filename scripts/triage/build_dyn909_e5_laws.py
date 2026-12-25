#!/usr/bin/env python3
"""Count the E5 laws of #1237 and #1214 on Dev, and what they change (dyn-909).

``--scan`` reads the Dev parts and writes three CSVs:

* ``dyn-909-e5-laws.csv``: each law, evaluated at the ends of the edges that
  use it and compared with the point that a *plane or cylinder* form gives for
  the same vertex. So no law is compared with itself;
* ``dyn-909-e5-bodies.csv``: each part whose E5 body changes against
  ``--base-src``, beside the mesh that the exporter gives;
* ``dyn-909-exports.csv``: each part whose export changes.

Run::

    python scripts/triage/build_dyn909_e5_laws.py --scan --corpus-root DIR --base-src DIR/src
    python scripts/triage/build_dyn909_e5_laws.py          # the tables of the note
    python scripts/triage/build_dyn909_e5_laws.py --check  # compare, write nothing
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import math
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-23-dyn-909-e5-fillets-cones-ellipses.md"
DATA = ROOT / "docs/evidence/data"
LAWS, BODIES, EXPORTS = (
    DATA / f"dyn-909-{name}.csv" for name in ("e5-laws", "e5-bodies", "exports")
)
FIELDS = {
    LAWS: ("law", "points", "within_limit", "within_1e-3_mm", "farther", "parts"),
    BODIES: (
        "sha12", "change", "triangles_before", "triangles_after", "volume_before",
        "volume_after", "export_volume", "export_open_edges", "box_gap_mm",
    ),
    EXPORTS: ("sha12", "path", "before", "after", "triangles", "closed", "volume_mm3"),
}  # fmt: skip
CURVES = (0xC0, 0xBF, 0xC1)
FORM_LINE, FORM_SPLINE, FORM_ELLIPSE = 0x96, 0xA0, 0x98


def _digest(*parts: bytes) -> str:
    return hashlib.sha256(b"".join(parts)).hexdigest()[:16]


def _volume(vertices, triangles) -> float:
    total = 0.0
    for a, b, c in triangles:
        p, q, r = vertices[a], vertices[b], vertices[c]
        total += sum(
            p[i] * (q[(i + 1) % 3] * r[(i + 2) % 3] - q[(i + 2) % 3] * r[(i + 1) % 3])
            for i in range(3)
        )
    return abs(total) / 6.0


def _box(vertices) -> list[float]:
    return [pick(point[i] for point in vertices) for i in range(3) for pick in (min, max)]


def measure_mesh(path: str) -> dict:
    """The E5 body and the export of one part, with the source on ``sys.path``."""
    from catpart.geometry import e5_planar
    from catpart.geometry.errors import ExportError
    from catpart.geometry.export import export_mesh_with_faces

    data = Path(path).read_bytes()
    body = e5_planar.decode(data)
    out: dict = {"body": None}
    if body is not None:
        out["body"] = {
            "digest": _digest(repr((body.vertices, body.triangles)).encode()),
            "triangles": len(body.triangles),
            "volume": _volume(body.vertices, body.triangles),
            "box": _box(body.vertices),
        }
    try:
        summary, vertices, triangles, _groups = export_mesh_with_faces(data)
    except ExportError as exc:
        out["export"] = {"digest": "", "status": exc.error_class}
        return out
    mesh = summary["mesh"]
    out["export"] = {
        "digest": _digest(repr((vertices, triangles)).encode()),
        "status": "mesh" if triangles else "empty-mesh",
        "triangles": len(triangles),
        "closed": bool(mesh["closed"]) if triangles else False,
        "open_edges": mesh["boundary_edge_count"] if triangles else 0,
        "volume": _volume(vertices, triangles),
        "box": _box(vertices) if vertices else [],
    }
    return out


def _truth(records, vertex_id, skip, E):
    """The vertex by a line form on a plane or a cylinder, other than ``skip``."""
    vertex = records.get(vertex_id)
    refs = None if vertex is None or vertex[0] != 0xFE else E._references(vertex[1])
    for ref in refs[0] if refs else ():
        use = records.get(ref)
        use_refs = E._references(use[1]) if use is not None and use[0] == 0x0D else None
        for parameter_id in use_refs[0] if use_refs else ():
            parameter = records.get(parameter_id)
            if parameter is None or parameter[0] != E.PARAMETER:
                continue
            for form_id, value in (E._parameter_map(parameter[1]) or {}).items():
                form = records.get(form_id)
                if form is None or form_id == skip or form[0] != FORM_LINE:
                    continue
                form_refs = E._references(form[1])
                surface = records.get(form_refs[0][0]) if form_refs else None
                if surface is None or surface[0] not in (E.PLANE, E.CYLINDER):
                    continue
                point = E._form_point(records, form_id, value)
                if point is not None:
                    return point
    return None


def _law_points(records, form_id, start, end, curve_id, E):
    """``(law, which end, point)`` for a form of an edge, start and end maps given."""
    form_class, payload = records[form_id]
    refs = E._references(payload)
    if refs is None or len(refs[0]) != 1 or refs[0][0] not in records:
        return
    surface_id = refs[0][0]
    surface_class, surface = records[surface_id]
    keyed = [(0, start.get(form_id)), (1, end.get(form_id))]
    if form_class == FORM_LINE:
        laws = []
        if surface_class == E.FILLET:
            base = E._fillet_surface(records, surface_id)
            if base is None:
                return
            name = {E.CYLINDER: "cylinder", E.TORUS: "torus", E.SPHERE: "sphere"}
            laws.append(f"fillet on a {name[base[0]]}")
        elif surface_class == E.CONE:
            basis = E._cone_basis(surface)
            if basis is None:
                return
            coeffs = E._pcurve96_coeffs(payload)
            if coeffs is None:
                return
            for side, value in keyed:
                if value is None:
                    continue
                u, v = coeffs[0] + coeffs[2] * value, coeffs[1] + coeffs[3] * value
                if abs(v) < 1e-3 or abs(basis[4] - math.pi / 4.0) < 1e-6:
                    continue  # both readings give the same point here
                other = (*basis[:4], math.pi / 2.0 - basis[4], *basis[5:])
                yield "cone, angle from the plane across", side, E._cone_point(basis, u, v)
                yield "cone, angle from the axis (before)", side, E._cone_point(other, u, v)
            return
        elif surface_class in (E.PLANE, E.CYLINDER):
            if None not in (keyed[0][1], keyed[1][1]):
                if keyed[0][1] > keyed[1][1]:
                    laws.append("form that runs down along its edge")
            else:
                known, bare = (start, end) if form_id in start else (end, start)
                if (
                    form_id in known
                    and list(bare) == [curve_id]
                    and known.get(curve_id) == known[form_id]
                ):
                    coeffs = E._pcurve96_coeffs(payload)
                    value = bare[curve_id]
                    if coeffs and min(abs(value - coeffs[4]), abs(value - coeffs[5])) <= 1e-9 * max(
                        1.0, abs(coeffs[4]), abs(coeffs[5])
                    ):
                        side = 0 if bare is start else 1
                        yield (
                            "end that only the curve keys",
                            side,
                            E._form_point(records, form_id, value),
                        )
                return
        for law in laws:
            for side, value in keyed:
                if value is not None:
                    yield law, side, E._form_point(records, form_id, value)
    elif form_class == FORM_ELLIPSE and surface_class == E.PLANE:
        ellipse, basis = E._ellipse98(payload), E._plane_basis(surface)
        if ellipse is None or basis is None or abs(math.sin(ellipse[4])) < 1e-9:
            return
        cu, cv, a, b, tilt, scale = ellipse[:6]
        for side, value in keyed:
            if value is None:
                continue
            u, v = E._ellipse98_uv(ellipse, value)
            yield "ellipse, angle is the tilt", side, E._plane_point(surface, u, v)
            turn = tilt + value / scale
            u, v = cu + a * math.cos(turn), cv + b * math.sin(turn)
            yield "ellipse, angle is the start (before)", side, E._plane_point(surface, u, v)


def measure_laws(path: str) -> dict[str, list[int]]:
    """Law -> [points, within the limit, within 1e-3 mm, farther]."""
    from catpart.geometry import e5_planar as E

    out: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0, 0, 0])
    records = E._record_index(Path(path).read_bytes()) or {}

    def count(law: str, distance: float, limit: float) -> None:
        row = out[law]
        row[0] += 1
        row[1 if distance <= limit else 2 if distance <= 1e-3 else 3] += 1

    for record_class, payload in records.values():
        if record_class == E.CONE:
            basis = E._cone_basis(payload)
            if basis is None or abs(basis[4] - math.pi / 4.0) < 1e-9:
                continue
            angle, radius, scale, _start, _end, low, high = basis[4:]
            middle = (low + high) / 2.0
            limit = 1e-9 * max(1.0, radius + abs(middle))
            for law, part in (
                ("cone, scale word is the middle radius", math.cos(angle)),
                ("cone, the same with the old angle", math.sin(angle)),
            ):
                count(law, abs(radius + middle * part - scale), limit)
        elif record_class == FORM_SPLINE and E._spline_a0(payload) is not None:
            low, high = E._spline_a0_range(payload)
            if (low, high) != (0.0, E._spline_a0(payload)[0][-1]):
                out["spline with a trimmed range"][0] += 1
        if record_class != 0xFF:
            continue
        refs = E._references(payload)
        if refs is None or len(refs[0]) != 5:
            continue
        curve_id, first, second, start_id, end_id = refs[0]
        if any(ref not in records for ref in (curve_id, start_id, end_id)):
            continue
        if records[curve_id][0] not in CURVES or any(
            records[ref][0] != E.PARAMETER for ref in (start_id, end_id)
        ):
            continue
        curve_refs = E._references(records[curve_id][1])
        start, end = (E._parameter_map(records[ref][1]) for ref in (start_id, end_id))
        if curve_refs is None or start is None or end is None:
            continue
        for form_id in E._flatten_curve_forms(records, curve_refs[0]):
            if form_id not in records:
                continue
            for law, side, point in _law_points(records, form_id, start, end, curve_id, E):
                truth = _truth(records, (first, second)[side], form_id, E)
                if point is None or truth is None:
                    continue
                limit = max(1e-5, 2e-7 * max(abs(value) for value in truth))
                count(law, math.dist(point, truth), limit)
    return dict(out)


def _worker(job: tuple[str, str]) -> dict:
    kind, path = job
    return (measure_mesh if kind == "mesh" else measure_laws)(path)


def _measure(kind: str, src: Path, paths: list[str], jobs: int) -> list[dict]:
    """``kind`` of every path, in a process whose ``catpart`` is under ``src``."""
    with tempfile.TemporaryDirectory() as folder:
        listing, result = Path(folder) / "in.json", Path(folder) / "out.json"
        listing.write_text(json.dumps(paths))
        subprocess.run(
            [sys.executable, __file__, "--worker", kind, str(src), str(listing), str(result), str(jobs)],
            check=True,
        )
        return json.loads(result.read_text())


def scan(corpus_root: Path, base_src: Path, jobs: int) -> None:
    rows = [
        row
        for row in csv.DictReader((ROOT / "manifests/corpus-manifest.csv").open())
        if row["split"] == "dev" and row["kind"] == "part" and (corpus_root / row["local_path"]).is_file()
    ]
    rows.sort(key=lambda row: -int(row["size_bytes"]))
    paths = [str(corpus_root / row["local_path"]) for row in rows]
    laws = _measure("laws", ROOT / "src", paths, jobs)
    before = _measure("mesh", base_src, paths, jobs)
    after = _measure("mesh", ROOT / "src", paths, jobs)

    totals: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    for part in laws:
        for law, counts in part.items():
            for index, value in enumerate((*counts, 1)):
                totals[law][index] += value
    _write(LAWS, [dict(zip(FIELDS[LAWS], (law, *totals[law]), strict=True)) for law in sorted(totals)])

    bodies, exports = [], []
    for row, old, new in zip(rows, before, after, strict=True):
        a, b, export = old["body"], new["body"], new["export"]
        if (a and a["digest"]) != (b and b["digest"]):
            change = "gained" if a is None else "lost" if b is None else "changed"
            if a and b and a["triangles"] == b["triangles"]:
                if abs(a["volume"] - b["volume"]) <= 1e-9 * a["volume"]:
                    change = "same shape, last bits"
            box = export.get("box")
            bodies.append(
                {
                    "sha12": row["sha256"][:12],
                    "change": change,
                    "triangles_before": a["triangles"] if a else "",
                    "triangles_after": b["triangles"] if b else "",
                    "volume_before": f"{a['volume']:.2f}" if a else "",
                    "volume_after": f"{b['volume']:.2f}" if b else "",
                    "export_volume": f"{export['volume']:.2f}" if box else "",
                    "export_open_edges": export["open_edges"] if box else "",
                    "box_gap_mm": f"{max(abs(p - q) for p, q in zip(b['box'], box, strict=True)):.4f}"
                    if b and box
                    else "",
                }
            )
        if old["export"]["digest"] != export["digest"]:
            exports.append(
                {
                    "sha12": row["sha256"][:12],
                    "path": row["path"],
                    "before": old["export"]["status"],
                    "after": export["status"],
                    "triangles": export.get("triangles", 0),
                    "closed": str(export.get("closed", False)).lower(),
                    "volume_mm3": f"{export.get('volume', 0.0):.2f}",
                }
            )
    _write(BODIES, sorted(bodies, key=lambda row: row["sha12"]))
    _write(EXPORTS, sorted(exports, key=lambda row: row["sha12"]))
    print(f"dyn-909: read {len(rows)} Dev parts")


def _write(path: Path, rows: list[dict]) -> None:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS[path], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path.write_text(buf.getvalue(), encoding="utf-8")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
    if tuple(reader.fieldnames or ()) != FIELDS[path]:
        raise SystemExit(f"dyn-909: {path.name} has other columns")
    return rows


def _table(fields: tuple[str, ...], rows: list[dict[str, str]]) -> str:
    lines = ["| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
    lines += ["| " + " | ".join(row[name] for name in fields) + " |" for row in rows]
    return "\n".join(lines)


def tables() -> dict[str, str]:
    """The tables of the note, after the checks that its verdict rests on."""
    bodies, exports = _read(BODIES), _read(EXPORTS)
    if any(row["change"] == "lost" for row in bodies):
        raise SystemExit("dyn-909: an E5 body is lost")
    if any(row["before"] == "mesh" and row["after"] != "mesh" for row in exports):
        raise SystemExit("dyn-909: an export is lost")
    counts = collections.Counter(row["change"] for row in bodies)
    summary = [{"change": change, "parts": str(counts[change])} for change in sorted(counts)]
    return {
        "laws": _table(FIELDS[LAWS], _read(LAWS)),
        "bodies": _table(("change", "parts"), summary),
        "exports": _table(FIELDS[EXPORTS], exports),
    }


def splice(note: str) -> str:
    for name, table in tables().items():
        begin = f"<!-- dyn-909:{name}:begin (written by the builder from the CSV; do not edit) -->"
        end = f"<!-- dyn-909:{name}:end -->"
        head, found, rest = note.partition(begin + "\n")
        _old, closed, tail = rest.partition(end)
        if not found or not closed:
            raise SystemExit(f"dyn-909: the markers of the table {name} are not in the note")
        note = f"{head}{begin}\n{table}\n{end}{tail}"
    return note


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="read the corpus")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--base-src", type=Path, help="src/ of the tree to compare with")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--worker", nargs=5, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.worker:
        kind, src, listing, result, jobs = args.worker
        sys.path.insert(0, src)
        work = [(kind, path) for path in json.loads(Path(listing).read_text())]
        with ProcessPoolExecutor(int(jobs)) as pool:
            Path(result).write_text(json.dumps(list(pool.map(_worker, work, chunksize=4))))
        return 0
    if args.scan:
        if args.corpus_root is None or args.base_src is None:
            parser.error("--scan needs --corpus-root and --base-src")
        scan(args.corpus_root, args.base_src, args.jobs)
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note)
    if args.check:
        if note != want:
            print("dyn-909: FAIL, a table of the note is out of date", file=sys.stderr)
            return 1
        print("dyn-909: ok")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
