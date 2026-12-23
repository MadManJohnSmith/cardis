#!/usr/bin/env python3
"""Census of fitted surfaces that are not in the file (dyn-901, issue #1210).

    n901_false_surface_census.py --census OUT.jsonl --parts LIST --source-root DIR --corpus-root DIR
    n901_false_surface_census.py --build NAME=RUN.jsonl [NAME=RUN.jsonl ...]
    n901_false_surface_census.py --check
    n901_false_surface_census.py --selftest

``--census`` emits each part with the writer of ``--source-root`` and takes the
faces of the solids that it writes. The E5 records of the part give the true
surfaces: plane ``0xc8``, cylinder ``0xc9``, cone ``0xca``, sphere ``0xcb`` and
torus ``0xcc``. A triangle of the mesh is *covered* when a stored surface goes
through its three corners and turns less than 45 degrees away from it. The middle of the triangle and the middles of its
edges then go to the nearest point of the fitted surface, and the distance from
there to the stored surface says how far apart the two are between the corners.
If several stored surfaces cover a triangle, the nearest one counts, so the
census can miss a false surface but does not invent one from a neighbour.

Each face is one of:

* ``same``: every triangle is covered, and no distance is over ``APART_MM``;
* ``false``: every triangle is covered, and one distance is over it;
* ``partly``: some triangles are not covered, so it is not judged;
* ``unread``: no triangle is covered, or the fitted surface is a B-spline.

``--parts`` is a file with one ``sha12`` per line, or a CSV with a ``sha12`` or
``sha256`` column (rows with a ``status`` other than ``exact_ok`` are left out).
Only Dev rows of the manifest are read. ``--check`` reads only the repository.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import signal
import sys
from collections import Counter
from multiprocessing import Pool
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
NOTE = ROOT / "docs/evidence/2026-12-22-dyn-901-false-surfaces.md"
PARTS = ROOT / "docs/evidence/data/dyn-901-parts.csv"
FACES = ROOT / "docs/evidence/data/dyn-901-false-faces.csv"
BEGIN = "<!-- dyn-901:result-table:begin (written by the script from the CSVs; do not edit) -->"
END = "<!-- dyn-901:result-table:end -->"

#: The vertex limit of Rule 3: a surface goes through a point within this distance.
LIMIT_MM = 1e-3
#: Two surfaces through the same points, each within the limit, can be this far apart.
APART_MM = 2.0 * LIMIT_MM
#: A stored surface covers a triangle only if their normals are within 45 degrees.
FOLLOWS = math.cos(math.radians(45.0))
TIMEOUT_S = 150
KINDS = {
    "PLANE": "plane",
    "CYLINDRICAL_SURFACE": "cylinder",
    "CONICAL_SURFACE": "cone",
    "SPHERICAL_SURFACE": "sphere",
    "TOROIDAL_SURFACE": "torus",
}
VERDICTS = ("same", "false", "partly", "unread")
PART_FIELDS = ("set", "sha12", "path", "faces", *VERDICTS, "worst_mm")
FACE_FIELDS = (
    "set",
    "sha12",
    "face",
    "fitted",
    "fitted_size_mm",
    "stored",
    "triangles",
    "extent_mm",
    "worst_mm",
)


# --- surfaces: distance and nearest point -------------------------------------


def _split(points, origin, axis):
    """Height, radius and unit radial direction of points about an axis."""
    import numpy as np

    rel = points - origin
    height = rel @ axis
    radial = rel - height[..., None] * axis
    radius = np.linalg.norm(radial, axis=-1)
    safe = np.where(radius > 0.0, radius, 1.0)
    return height, radius, radial / safe[..., None]


def distance(surface: tuple[str, dict], points):
    import numpy as np

    kind, p = surface
    if kind == "sphere":
        return abs(np.linalg.norm(points - p["center"], axis=-1) - p["radius"])
    if kind == "plane":
        return abs((points - p["origin"]) @ p["normal"])
    height, radius, _direction = _split(points, p["origin"], p["axis"])
    if kind == "cylinder":
        return abs(radius - p["radius"])
    if kind == "cone":
        angle = p["semi_angle"]
        return abs((radius - p["radius"] - height * math.tan(angle)) * math.cos(angle))
    return abs(np.hypot(radius - p["major_radius"], height) - p["minor_radius"])


def nearest(surface: tuple[str, dict], points):
    import numpy as np

    kind, p = surface
    if kind == "sphere":
        rel = points - p["center"]
        length = np.linalg.norm(rel, axis=-1)
        return p["center"] + rel * (p["radius"] / np.where(length > 0.0, length, 1.0))[..., None]
    if kind == "plane":
        return points - ((points - p["origin"]) @ p["normal"])[..., None] * p["normal"]
    height, radius, direction = _split(points, p["origin"], p["axis"])
    if kind == "cylinder":
        radius = np.full_like(radius, p["radius"])
    elif kind == "cone":
        sin, cos = math.sin(p["semi_angle"]), math.cos(p["semi_angle"])
        along = (radius - p["radius"]) * sin + height * cos
        radius, height = p["radius"] + along * sin, along * cos
    else:
        out, length = radius - p["major_radius"], np.hypot(radius - p["major_radius"], height)
        scale = p["minor_radius"] / np.where(length > 0.0, length, 1.0)
        radius, height = p["major_radius"] + out * scale, height * scale
    return p["origin"] + radius[..., None] * direction + height[..., None] * p["axis"]


def normal(surface: tuple[str, dict], points):
    """Unit normals at the points of the surface nearest to ``points``."""
    import numpy as np

    kind, p = surface
    if kind == "plane":
        return np.broadcast_to(p["normal"], points.shape)
    if kind == "sphere":
        out = points - p["center"]
    else:
        height, radius, direction = _split(points, p["origin"], p["axis"])
        if kind == "cylinder":
            return direction
        if kind == "cone":
            angle = p["semi_angle"]
            return direction * math.cos(angle) - p["axis"] * math.sin(angle)
        out = (radius - p["major_radius"])[..., None] * direction + height[..., None] * p["axis"]
    length = np.linalg.norm(out, axis=-1)
    return out / np.where(length > 0.0, length, 1.0)[..., None]


def _arrays(params: dict) -> dict:
    import numpy as np

    return {k: v if isinstance(v, float) else np.asarray(v, float) for k, v in params.items()}


def size(surface: tuple[str, dict]) -> str:
    kind, p = surface
    if kind == "plane":
        return ""
    if kind == "torus":
        return f"{p['major_radius']:.6g}/{p['minor_radius']:.6g}"
    if kind == "cone":
        return f"{p['radius']:.6g}@{math.degrees(p['semi_angle']):.4g}deg"
    return f"{p['radius']:.6g}"


def judge(vertices, faces: list[tuple[Any, tuple[str, dict] | None, Any]], stored) -> list[dict]:
    """One row per face: ``(name, fitted surface or None, triangles)``."""
    import numpy as np

    points = np.asarray(vertices, float)
    triangles = np.concatenate([np.asarray(tris, int).reshape(-1, 3) for *_x, tris in faces])
    owner = np.concatenate([np.full(len(tris), i) for i, (*_x, tris) in enumerate(faces)])
    corners = points[triangles]
    chords = np.stack(
        [corners.mean(axis=1), *((corners[:, i] + corners[:, i - 2]) / 2.0 for i in range(3))],
        axis=1,
    )
    feet = chords.copy()
    for i, (_name, surface, _tris) in enumerate(faces):
        if surface is not None:
            feet[owner == i] = nearest(surface, chords[owner == i])
    facet = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    facet /= np.maximum(np.linalg.norm(facet, axis=1), 1e-300)[:, None]
    best = np.full(len(triangles), np.inf)
    which = np.full(len(triangles), -1)
    for number, surface in enumerate(stored):
        on = distance(surface, points) <= LIMIT_MM
        covered = np.flatnonzero(on[triangles].all(axis=1))
        # A flat end has its corners on the cylinder too, but it does not follow it.
        along = (normal(surface, chords[covered, 0]) * facet[covered]).sum(axis=1)
        covered = covered[abs(along) >= FOLLOWS]
        if not len(covered):
            continue
        apart = distance(surface, feet[covered]).max(axis=1)
        better = apart < best[covered]
        best[covered[better]] = apart[better]
        which[covered[better]] = number
    rows = []
    for i, (name, surface, _tris) in enumerate(faces):
        mine = owner == i
        found = np.isfinite(best[mine])
        worst = float(best[mine][found].max()) if found.any() else None
        if surface is None or not found.any():
            verdict = "unread"
        elif not found.all():
            verdict = "partly"
        else:
            verdict = "same" if worst <= APART_MM else "false"
        box = points[triangles[mine]].reshape(-1, 3)
        row = {
            "face": str(name),
            "verdict": verdict,
            "fitted": surface[0] if surface else "other",
            "worst_mm": worst if surface else None,
        }
        if verdict == "false":
            row["fitted_size_mm"] = size(surface)
            row["stored"] = "+".join(
                f"{count} {kind}"
                for kind, count in sorted(
                    Counter(stored[n][0] for n in set(which[mine].tolist())).items()
                )
            )
            row["triangles"] = int(mine.sum())
            row["extent_mm"] = float(np.linalg.norm(box.max(axis=0) - box.min(axis=0)))
        rows.append(row)
    return rows


# --- the parts ----------------------------------------------------------------


def masked_plane(payload: bytes):
    """Origin and axes of a plane record that ``e5_planar`` does not read, or None.

    Byte 25 is a mask of the six numbers of the U and V axes that are zero and
    left out.  Without these records a real flat would count as a facet.
    """
    import struct

    if len(payload) < 74 or payload[0] != 0x80 or payload[25] > 0x3F:
        return None
    absent = payload[25]
    count = 6 - absent.bit_count()
    if len(payload) != 74 + 8 * count:
        return None
    values = iter(struct.unpack_from(f"<{count + 2}d", payload, 26))
    axes = [0.0 if absent >> bit & 1 else next(values) for bit in range(6)]
    u, v = axes[:3], axes[3:]
    if tuple(values) != (1.0, 1.0) or not all(map(math.isfinite, axes)):
        return None
    if abs(math.hypot(*u) - 1.0) > 1e-9 or abs(math.hypot(*v) - 1.0) > 1e-9:
        return None
    if abs(sum(a * b for a, b in zip(u, v, strict=True))) > 1e-9:
        return None
    return struct.unpack_from("<3d", payload, 1), u, v


def stored_surfaces(data: bytes) -> list[tuple[str, dict]]:
    import struct

    from catpart.geometry import e5_planar as e5

    def cross(a, b):
        return tuple(a[i - 2] * b[i - 1] - a[i - 1] * b[i - 2] for i in range(3))

    found = {}
    for record_class, payload in (e5._record_index(data) or {}).values():
        basis = None
        if record_class == 0xC8 and (basis := e5._plane_basis(payload) or masked_plane(payload)):
            surface = "plane", {"origin": basis[0], "normal": cross(basis[1], basis[2])}
        elif record_class == 0xC9 and (basis := e5._cylinder_basis(payload)):
            axis = cross(basis[1], basis[2])
            surface = "cylinder", {"origin": basis[0], "axis": axis, "radius": basis[3]}
        elif record_class == 0xCA and (basis := e5._cone_basis(payload)):
            # The stored angle is between the wall and the plane across the axis.
            angle = math.pi / 2.0 - basis[4]
            surface = (
                "cone",
                {"origin": basis[0], "axis": basis[3], "radius": basis[5], "semi_angle": angle},
            )
        elif record_class == 0xCB and len(payload) in (145, 153):
            words = struct.unpack_from("<18d", payload, 1)
            basis = all(map(math.isfinite, words)) and words[12] > 0.0
            surface = "sphere", {"center": words[:3], "radius": words[12]}
        elif record_class == 0xCC and (basis := e5._torus_basis(payload)):
            surface = (
                "torus",
                {
                    "origin": basis[0],
                    "axis": basis[3],
                    "major_radius": basis[4],
                    "minor_radius": basis[5],
                },
            )
        if basis:
            found.setdefault(repr(surface), surface)
    return [(kind, _arrays(params)) for kind, params in found.values()]


def census_part(job: tuple[str, str, str]) -> dict[str, Any]:
    sha12, rel, path = job
    import exact_step_emitter as emitter

    row: dict[str, Any] = {"sha12": sha12, "path": rel}
    seen: list[tuple] = []
    solid = emitter.exact_solid
    render = solid.render_exact_solid_step

    def spy(vertices, groups, surfaces, **options):
        out = render(vertices, groups, surfaces, **options)
        # A later try that the writer refuses does not count (#1217).
        if out.refusal is None:
            seen[:] = [(vertices, groups, surfaces)]
        return out

    def stop(*_: object) -> None:
        raise TimeoutError

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(TIMEOUT_S)
    solid.render_exact_solid_step = spy
    try:
        stored = stored_surfaces(Path(path).read_bytes())
        row["stored"] = len(stored)
        if not stored:
            return row
        export = emitter.emit_exact_step(Path(path))[0]
        row["refusal"] = export.refusal
        if export.refusal is not None or not seen:
            return row
        vertices, groups, surfaces = seen[0]
        kept = {
            int(face.face_id)
            for body in solid.extract_closed_components(vertices, groups).solids
            for shell in (body.outer, *body.voids)
            for face in shell.faces
        }
        faces = []
        for group in groups:
            if int(group.face_id) in kept:
                surface = surfaces.get(int(group.face_id))
                kind = KINDS.get(surface.entity) if surface else None
                fitted = (kind, _arrays(surface.params)) if kind else None
                faces.append((group.face_id, fitted, group.triangles))
        row["faces"] = judge(vertices, faces, stored)
    except TimeoutError:
        row["refusal"] = "timeout"
    finally:
        signal.alarm(0)
        solid.render_exact_solid_step = render
    return row


def _use_source(root: str) -> None:
    sys.path[:0] = [f"{root}/src", f"{root}/scripts/triage"]


def wanted_parts(path: Path) -> set[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    if "," not in lines[0]:
        return {word[:12] for line in lines for word in line.split()}
    rows = csv.DictReader(lines)
    return {
        (row.get("sha12") or row["sha256"])[:12]
        for row in rows
        if row.get("status", "exact_ok") == "exact_ok"
    }


def census(out: Path, parts: Path, source: Path, corpus: Path, workers: int) -> None:
    wanted = wanted_parts(parts)
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    jobs = [
        (row["sha256"][:12], row["local_path"], str(corpus / row["local_path"]))
        for row in rows
        if row["sha256"][:12] in wanted and (corpus / row["local_path"]).is_file()
    ]
    print(f"dyn-901: {len(jobs)} of {len(wanted)} parts are here", flush=True)
    with (
        out.open("w", encoding="utf-8") as fh,
        Pool(workers, _use_source, (str(source.resolve()),), maxtasksperchild=20) as pool,
    ):
        for row in pool.imap_unordered(census_part, jobs):
            fh.write(json.dumps(row) + "\n")
            fh.flush()


# --- the tables ----------------------------------------------------------------


def load(path: Path, name: str) -> tuple[list[dict], list[dict]]:
    parts, faces = [], []
    rows = map(json.loads, path.read_text(encoding="utf-8").splitlines())
    for row in sorted(rows, key=lambda row: row["sha12"]):
        judged = row.get("faces")
        if judged is None:
            continue
        count = Counter(face["verdict"] for face in judged)
        worst = max((f["worst_mm"] for f in judged if f["verdict"] == "false"), default=None)
        parts.append(
            {
                "set": name,
                "sha12": row["sha12"],
                "path": row["path"],
                "faces": len(judged),
                **{verdict: count[verdict] for verdict in VERDICTS},
                "worst_mm": "" if worst is None else f"{worst:.3g}",
            }
        )
        for face in judged:
            if face["verdict"] == "false":
                row_out = {key: face.get(key, "") for key in FACE_FIELDS}
                row_out.update(set=name, sha12=row["sha12"])
                row_out["extent_mm"] = f"{face['extent_mm']:.3g}"
                row_out["worst_mm"] = f"{face['worst_mm']:.3g}"
                faces.append(row_out)
    return parts, faces


def summary(parts: list[dict[str, str]]) -> str:
    names = list(dict.fromkeys(row["set"] for row in parts))

    def total(name: str, field: str) -> int:
        return sum(int(row[field]) for row in parts if row["set"] == name)

    def having(name: str, test) -> int:
        return sum(row["set"] == name and test(row) for row in parts)

    def over(limit: float):
        return lambda row: bool(row["worst_mm"]) and float(row["worst_mm"]) > limit

    lines = [
        ("exact parts read", lambda n: having(n, lambda row: True)),
        ("parts with a false surface", lambda n: having(n, over(0.0))),
        ("of those, over 0.01 mm", lambda n: having(n, over(0.01))),
        ("of those, over 0.1 mm", lambda n: having(n, over(0.1))),
        (
            "parts where every face is the one of the file",
            lambda n: having(n, lambda row: row["same"] == row["faces"]),
        ),
        ("faces", lambda n: total(n, "faces")),
        ("faces, the surface of the file", lambda n: total(n, "same")),
        ("faces, false surface", lambda n: total(n, "false")),
        ("faces, partly covered", lambda n: total(n, "partly")),
        ("faces, not measured", lambda n: total(n, "unread")),
    ]
    out = ["| | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    return "\n".join(out + [f"| {t} | {' | '.join(str(f(n)) for n in names)} |" for t, f in lines])


def render_csv(rows: list[dict], fields) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def splice(note: str, table: str) -> str:
    head, begin, rest = note.partition(BEGIN + "\n")
    _, end, tail = rest.partition(END)
    if not begin or not end:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def selftest() -> None:
    """Made-up faces with a known answer: the census must find each one."""

    def ring(radius: float, height: float, count: int = 24) -> list[tuple[float, float, float]]:
        turns = [2.0 * math.pi * k / count for k in range(count)]
        return [(radius * math.cos(t), radius * math.sin(t), height) for t in turns]

    def band(low: int, high: int, count: int = 24) -> list[tuple[int, int, int]]:
        out = []
        for k in range(count):
            a, b = low + k, low + (k + 1) % count
            c, d = high + (k + 1) % count, high + k
            out += [(a, b, c), (a, c, d)]
        return out

    axis = {"origin": (0.0, 0.0, 0.0), "axis": (0.0, 0.0, 1.0)}
    cylinder = "cylinder", _arrays({**axis, "radius": 5.0})
    disc = "plane", _arrays({"origin": (0.0, 0.0, 4.0), "normal": (0.0, 0.0, 1.0)})
    cone = "cone", _arrays({**axis, "radius": 5.0, "semi_angle": math.radians(-45.0)})
    # The torus through three rings: a flat ring with a chamfer, r 5, 4, 3 and z 0, 1, 1.
    torus = "torus", _arrays(
        {
            "origin": (0.0, 0.0, -0.5),
            "axis": (0.0, 0.0, 1.0),
            "major_radius": 3.5,
            "minor_radius": math.sqrt(2.5),
        }
    )
    top = "plane", _arrays({"origin": (0.0, 0.0, 1.0), "normal": (0.0, 0.0, 1.0)})
    facet = "plane", _arrays(
        {
            "origin": (5.0, 0.0, 0.0),
            "normal": (math.cos(math.pi / 24), math.sin(math.pi / 24), 0.0),
        }
    )
    wall = ring(5.0, 0.0) + ring(5.0, 4.0)
    step = ring(5.0, 0.0) + ring(4.0, 1.0) + ring(3.0, 1.0)
    fan = [(24, 24 + k, 25 + k) for k in range(1, 23)]
    cases = [
        ("cylinder", wall, cylinder, band(0, 24), [cylinder], "same"),
        ("facet of a cylinder", wall, facet, band(0, 24)[:2], [cylinder], "false"),
        ("flat end, its plane is not stored", wall, disc, fan, [cylinder], "unread"),
        ("ring with chamfer", step, torus, band(0, 24) + band(24, 48), [cone, top], "false"),
        ("half of it stored", step, torus, band(0, 24) + band(24, 48), [top], "partly"),
        ("true torus", step, torus, band(0, 24) + band(24, 48), [torus], "same"),
    ]
    for name, points, fitted, triangles, stored, want in cases:
        got = judge(points, [(name, fitted, triangles)], stored)[0]["verdict"]
        if got != want:
            raise SystemExit(f"dyn-901: selftest FAIL, {name}: {got}, not {want}")
    print(f"dyn-901: selftest ok, {len(cases)} cases")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--census", type=Path, metavar="OUT")
    mode.add_argument("--build", nargs="+", metavar="NAME=RUN")
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--selftest", action="store_true", help="made-up faces; needs numpy")
    parser.add_argument("--parts", type=Path)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.selftest:
        selftest()
        return 0
    if args.census:
        if not args.parts or not args.corpus_root:
            parser.error("--census needs --parts and --corpus-root")
        census(args.census, args.parts, args.source_root, args.corpus_root, args.jobs)
        return 0
    if args.build:
        parts, faces = [], []
        for item in args.build:
            name, _, run = item.partition("=")
            found = load(Path(run), name)
            parts += found[0]
            faces += found[1]
        PARTS.write_text(render_csv(parts, PART_FIELDS), encoding="utf-8")
        FACES.write_text(render_csv(faces, FACE_FIELDS), encoding="utf-8")
    with PARTS.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    note = NOTE.read_text(encoding="utf-8")
    want = splice(note, summary(rows))
    if args.check:
        if want != note:
            print("dyn-901: FAIL, the table of the note is not the CSV", file=sys.stderr)
            return 1
        print(f"dyn-901: ok, {len(rows)} part row(s)")
        return 0
    NOTE.write_text(want, encoding="utf-8")
    print(f"dyn-901: {len(rows)} part row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
