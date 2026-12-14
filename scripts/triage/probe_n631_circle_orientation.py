#!/usr/bin/env python3
"""N-631 (issue #911): can a store circle's plane normal be read from the store?

``display.py`` emits only the centre of a ``33 37`` / ``33 33`` circle
because the record carries a centre and a radius but no orientation.  The
issue proposes a law that needs nothing but the store: a circle's normal
is the axis of the coaxial pair it belongs to (the pair law of
``curve_index.infer_coaxial_pairs``: two circles of equal radius, or a
cone pair, whose centre line is the axis of the cylinder or cone that
joins them).  This probe measures that law against a reference that does
not use it.

Reference (independent of the law).  A circle is *owned* by a decoded
plane when a face group of the part's mesh fits ``surface_fit.fit_plane_group``
with provenance ``decoded`` (the face record's stored normal, verified on
every vertex of the group), the circle's centre lies in that plane, and at
least ``MIN_OWNER_VERTICES`` distinct vertices of the group lie on the
circle (in the plane, at distance ``r`` from the centre), all within
``ON_TOL_MM``.  A circle with its centre in the plane and three of its
points in the plane lies in that plane, so its normal is the plane's
stored normal.  Neither the mesh nor the stored normal is an input of the
law.

Law variants (all read only the part's indexed store circles, so all are
available to the display route, which has no mesh):

* ``cyl_nearest`` -- the axis to the nearest equal-radius partner
  (``|r_a - r_b| <= radius_tol_mm`` of ``infer_coaxial_pairs``, centre
  distance in ``[min_separation_mm, DEFAULT_MAX_SEPARATION_MM]``).  The
  headline variant, fixed before the run.
* ``coax_nearest`` -- the axis to the nearest partner of either kind
  (equal radius, or a cone pair whose ``atan(|dr| / d)`` lies in the seed
  semi-angle window).
* ``cyl_consensus`` -- the equal-radius partners' axes, only when all of
  them agree within ``AGREE_RAD`` (sign folded); otherwise no axis.
* ``cyl_line`` -- the nearest equal-radius partner joined by an indexed
  ``33 32`` line that runs parallel to the pair axis from a point of one
  circle to a point of the other (the cylinder's seam).  Added after the
  first run showed that ``cyl_nearest`` often picks a coplanar partner.
* ``coax_coplanar`` -- among the ``K_CAND`` nearest partners of either
  kind, the one whose axis is normal to the plane holding the most of the
  circle's ``K_NEIGH`` nearest neighbours (any radius); ties to the
  nearest.  Added after the first run, for the same reason.

Diagnostic columns ``oracle_cyl`` / ``oracle_cone`` say whether ANY
equal-radius / cone partner lies along the reference normal: the ceiling
of a partner law, never a law (they read the reference).

The pairs are evaluated per circle with the same predicates and constants
as ``infer_coaxial_pairs`` but without its dedup by axis line and its seed
cap, which drop a circle's own pair when another pair of the same line was
found first.

A law axis succeeds on an owned circle when its angle to the reference
normal is at most ``SUCCESS_RAD`` (sign folded).

Dev only: manifest rows are filtered to ``split == dev`` and
``kind == part`` before any path is built (ADR-0005).

Usage::

    probe_n631_circle_orientation.py --corpus-root DIR --out-dir DIR [--jobs 4]

Writes ``dyn-816-circle-orientation-parts.csv`` (one row per Dev part) and
``dyn-816-circle-orientation-circles.csv``
(one row per owned circle) into ``--out-dir``.
"""

from __future__ import annotations

import argparse
import csv
import math
import mmap
import multiprocessing as mp
import resource
import signal
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import numpy as np  # noqa: E402

from catpart.brep import curve_index, curves  # noqa: E402
from catpart.brep import surface_fit as sf  # noqa: E402
from catpart.geometry.errors import ExportError  # noqa: E402
from catpart.geometry.export import export_mesh_with_faces  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
PARTS_NAME = "dyn-816-circle-orientation-parts.csv"
CIRCLES_NAME = "dyn-816-circle-orientation-circles.csv"

#: Centre-in-plane and vertex-on-circle tolerance of the reference (mm).
#: The ADR-0006 vertex gate, used here as a probe parameter only.
ON_TOL_MM = 1e-3
#: Distinct group vertices that must lie on the circle.
MIN_OWNER_VERTICES = 3
#: Headline success: angle between law axis and reference normal (rad).
SUCCESS_RAD = 1e-3
#: Agreement of the equal-radius partners' axes for ``cyl_consensus``.
AGREE_RAD = 1e-3

#: The pair law of ``infer_coaxial_pairs`` (its defaults and constants).
RADIUS_TOL_MM = 1e-3
MIN_SEPARATION_MM = 1e-3
MAX_SEPARATION_MM = curve_index.DEFAULT_MAX_SEPARATION_MM
SEMI_FLOOR = curve_index.SEMI_ANGLE_FLOOR
SEMI_CEIL = curve_index.SEMI_ANGLE_CEIL

VARIANTS = ("cyl_nearest", "coax_nearest", "cyl_consensus", "cyl_line", "coax_coplanar")
#: ``coax_coplanar``: neighbourhood size and candidate cap.
K_NEIGH = 64
K_CAND = 16
PART_TIMEOUT_S = 600
ADDRESS_SPACE_BYTES = 3 * 1024**3

PART_COLUMNS = (
    "sha12",
    "status",
    "export_error",
    "triangles",
    "circles_3337",
    "circles_3333",
    "groups",
    "decoded_planes",
    *(f"covered_{v}" for v in VARIANTS),
    "owned",
    "owner_conflict",
)

CIRCLE_COLUMNS = (
    "sha12",
    "family",
    "offset",
    "radius",
    "owner_vertices",
    "owner_planes",
    "cyl_partners",
    "cone_partners",
    "nearest_cyl_mm",
    "oracle_cyl",
    "oracle_cone",
    *(f"angle_{v}" for v in VARIANTS),
)


def _family_name(family: int) -> str:
    return "3337" if family == curves.FAMILY_CIRCLE else "3333"


def _fmt(value: float | None) -> str:
    if value is None:
        return ""
    return f"{value:.6g}"


def _endpoints(lines) -> tuple[np.ndarray, np.ndarray]:
    """Both directions of every indexed line: ``(start, end)`` arrays."""
    if not lines:
        empty = np.zeros((0, 3))
        return empty, empty
    p0 = np.array([ln.p0 for ln in lines], dtype=float)
    p1 = np.array([ln.p1 for ln in lines], dtype=float)
    return np.vstack([p0, p1]), np.vstack([p1, p0])


def law_axes(
    centers: np.ndarray,
    radii: np.ndarray,
    starts: np.ndarray,
    ends: np.ndarray,
    i: int,
) -> dict:
    """The law variants' axes for circle ``i`` (unit vectors or ``None``)."""
    delta = centers - centers[i]
    dist = np.sqrt(np.einsum("ij,ij->i", delta, delta))
    sep_ok = (dist >= MIN_SEPARATION_MM) & (dist <= MAX_SEPARATION_MM) & (dist > 0.0)
    dr = np.abs(radii - radii[i])
    cyl = sep_ok & (dr <= RADIUS_TOL_MM)
    with np.errstate(divide="ignore", invalid="ignore"):
        semi = np.arctan(dr / np.where(dist > 0.0, dist, 1.0))
    cone = sep_ok & (dr > RADIUS_TOL_MM) & (semi > SEMI_FLOOR) & (semi < SEMI_CEIL)
    safe = np.where(dist > 0.0, dist, 1.0)[:, None]
    units = delta / safe
    out: dict = {
        "cyl_partners": int(cyl.sum()),
        "cone_partners": int(cone.sum()),
        "nearest_cyl_mm": None,
    }

    def unit(j: int) -> tuple[float, float, float]:
        d = units[j]
        return (float(d[0]), float(d[1]), float(d[2]))

    axes: dict[str, tuple[float, float, float] | None] = dict.fromkeys(VARIANTS)
    if cyl.any():
        idx = np.nonzero(cyl)[0]
        j = int(idx[np.argmin(dist[idx])])
        out["nearest_cyl_mm"] = float(dist[j])
        axes["cyl_nearest"] = unit(j)
        cos = np.abs(units[idx] @ units[j])
        if bool(np.all(np.arccos(np.clip(cos, -1.0, 1.0)) <= AGREE_RAD)):
            axes["cyl_consensus"] = axes["cyl_nearest"]
        axes["cyl_line"] = _line_confirmed(centers, radii, starts, ends, i, idx, dist, units)
    either = cyl | cone
    if either.any():
        idx = np.nonzero(either)[0]
        order = idx[np.argsort(dist[idx], kind="stable")]
        axes["coax_nearest"] = unit(int(order[0]))
        axes["coax_coplanar"] = unit(_coplanar_pick(delta, dist, units, order[:K_CAND]))
    out["axes"] = axes
    return out


def _coplanar_pick(delta, dist, units, candidates) -> int:
    """``coax_coplanar``: the partner whose axis leaves the most neighbours
    coplanar with the circle.

    The ``K_NEIGH`` nearest other circle centres (any family, any radius)
    vote: a candidate axis ``a`` scores the neighbours with
    ``|(c_m - c_i) . a| <= ON_TOL_MM``, i.e. the circles in the plane
    through ``c_i`` normal to ``a`` (the circles of one planar face share
    its plane).  Ties go to the nearer partner (``candidates`` is sorted
    by distance).
    """
    others = np.nonzero(dist > 0.0)[0]
    if len(others) > K_NEIGH:
        others = others[np.argpartition(dist[others], K_NEIGH - 1)[:K_NEIGH]]
    near = delta[others]
    best_j = int(candidates[0])
    best_score = -1
    for j in candidates:
        score = int(np.count_nonzero(np.abs(near @ units[j]) <= ON_TOL_MM))
        if score > best_score:
            best_score = score
            best_j = int(j)
    return best_j


def _line_confirmed(centers, radii, starts, ends, i, idx, dist, units):
    """``cyl_line``: the nearest equal-radius partner joined by a store line.

    A partner ``j`` counts when some indexed ``33 32`` line runs from a
    point of circle ``i`` to a point of circle ``j`` parallel to the
    pair axis: the line's start is at distance ``r`` from ``c_i`` and
    perpendicular to the axis there, its end likewise for ``c_j``, and
    its direction is within ``AGREE_RAD`` of the axis (the seam of the
    cylinder that joins the two circles).
    """
    if not len(starts):
        return None
    c = centers[i]
    r = radii[i]
    rel = starts - c
    on_sphere = np.abs(np.sqrt(np.einsum("ij,ij->i", rel, rel)) - r) <= ON_TOL_MM
    if not on_sphere.any():
        return None
    best = None
    for k in np.nonzero(on_sphere)[0]:
        seg = ends[k] - starts[k]
        length = float(np.sqrt(seg @ seg))
        if length <= 0.0:
            continue
        u = seg / length
        if abs(float(rel[k] @ u)) > ON_TOL_MM:
            continue
        cos = np.clip(np.abs(units[idx] @ u), -1.0, 1.0)
        for pos in np.nonzero(np.arccos(cos) <= AGREE_RAD)[0]:
            j = int(idx[pos])
            rel_j = ends[k] - centers[j]
            if abs(float(np.sqrt(rel_j @ rel_j)) - radii[j]) > ON_TOL_MM:
                continue
            if abs(float(rel_j @ u)) > ON_TOL_MM:
                continue
            if best is None or dist[j] < best[0]:
                d = units[j]
                best = (float(dist[j]), (float(d[0]), float(d[1]), float(d[2])))
    return None if best is None else best[1]


def _oracle(centers: np.ndarray, radii: np.ndarray, i: int, normal) -> tuple[int, int]:
    """Diagnostic only: does an equal-radius / cone partner lie along the
    reference normal?  Same pair predicates as :func:`law_axes`."""
    delta = centers - centers[i]
    dist = np.sqrt(np.einsum("ij,ij->i", delta, delta))
    sep_ok = (dist >= MIN_SEPARATION_MM) & (dist <= MAX_SEPARATION_MM) & (dist > 0.0)
    dr = np.abs(radii - radii[i])
    safe = np.where(dist > 0.0, dist, 1.0)
    semi = np.arctan(dr / safe)
    cyl = sep_ok & (dr <= RADIUS_TOL_MM)
    cone = sep_ok & (dr > RADIUS_TOL_MM) & (semi > SEMI_FLOOR) & (semi < SEMI_CEIL)
    cos = np.clip(np.abs((delta / safe[:, None]) @ np.array(normal)), -1.0, 1.0)
    along = np.arccos(cos) <= SUCCESS_RAD
    return int(bool(np.any(cyl & along))), int(bool(np.any(cone & along)))


def _angle(axis, normal) -> float:
    cos = abs(axis[0] * normal[0] + axis[1] * normal[1] + axis[2] * normal[2])
    return math.acos(min(1.0, cos))


def owners(
    planes: list[tuple[np.ndarray, np.ndarray, np.ndarray]],
    centers: np.ndarray,
    radii: np.ndarray,
) -> dict[int, list[tuple[tuple[float, float, float], int]]]:
    """Circle index -> [(reference normal, owner vertex count)] per owning plane."""
    found: dict[int, list] = {}
    for origin, normal, pts in planes:
        off = np.abs((centers - origin) @ normal)
        lo = pts.min(axis=0)
        hi = pts.max(axis=0)
        near = (
            (off <= ON_TOL_MM)
            & np.all(centers + radii[:, None] >= lo - ON_TOL_MM, axis=1)
            & np.all(centers - radii[:, None] <= hi + ON_TOL_MM, axis=1)
        )
        for i in np.nonzero(near)[0]:
            rel = pts - centers[i]
            plane_d = np.abs(rel @ normal)
            radial = np.abs(np.sqrt(np.einsum("ij,ij->i", rel, rel)) - radii[i])
            hits = int(np.count_nonzero((plane_d <= ON_TOL_MM) & (radial <= ON_TOL_MM)))
            if hits >= MIN_OWNER_VERTICES:
                found.setdefault(int(i), []).append(
                    ((float(normal[0]), float(normal[1]), float(normal[2])), hits)
                )
    return found


def _alarm(_signum, _frame):
    raise TimeoutError("part timeout")


def probe_part(args: tuple[str, str]) -> tuple[dict, list[dict]]:
    sha256, path = args
    sha12 = sha256[:12]
    row: dict = {"sha12": sha12, "status": "ok", "export_error": ""}
    for column in PART_COLUMNS[3:]:
        row.setdefault(column, 0)
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(PART_TIMEOUT_S)
    try:
        with open(path, "rb") as handle:
            data = mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                store = curve_index.extract_store_curves(data)
                try:
                    _summary, vertices, triangles, groups = export_mesh_with_faces(data)
                except ExportError as error:  # no mesh, so no reference
                    row["export_error"] = error.error_class
                    vertices, triangles, groups = [], [], []
            finally:
                data.close()
        circles = store.circles
        row["circles_3337"] = sum(1 for c in circles if c.family == curves.FAMILY_CIRCLE)
        row["circles_3333"] = len(circles) - row["circles_3337"]
        row["triangles"] = len(triangles)
        row["groups"] = len(groups)
        planes = []
        for group in groups:
            if group.stored_normal is None:
                continue
            surface = sf.fit_plane_group(vertices, group)
            if surface is None or surface.provenance != "decoded":
                continue
            tris, _refs = sf._group_triangles(vertices, group)
            pts = np.array(sf._unique_points(tris), dtype=float)
            planes.append(
                (
                    np.array(surface.params["origin"], dtype=float),
                    np.array(surface.params["normal"], dtype=float),
                    pts,
                )
            )
        row["decoded_planes"] = len(planes)
        if not circles:
            return row, []
        centers = np.array([c.center for c in circles], dtype=float)
        radii = np.array([c.radius for c in circles], dtype=float)
        owned = owners(planes, centers, radii) if planes else {}
        starts, ends = _endpoints(store.lines)
        laws = [law_axes(centers, radii, starts, ends, i) for i in range(len(circles))]
        for variant in VARIANTS:
            row[f"covered_{variant}"] = sum(1 for law in laws if law["axes"][variant])
        rows = []
        for i, entries in sorted(owned.items()):
            normal = entries[0][0]
            if any(_angle(n, normal) > AGREE_RAD for n, _hits in entries[1:]):
                row["owner_conflict"] += 1
                continue
            law = laws[i]
            circle = circles[i]
            out = {
                "sha12": sha12,
                "family": _family_name(circle.family),
                "offset": circle.offset,
                "radius": _fmt(circle.radius),
                "owner_vertices": max(hits for _n, hits in entries),
                "owner_planes": len(entries),
                "cyl_partners": law["cyl_partners"],
                "cone_partners": law["cone_partners"],
                "nearest_cyl_mm": _fmt(law["nearest_cyl_mm"]),
            }
            out["oracle_cyl"], out["oracle_cone"] = _oracle(centers, radii, i, normal)
            for variant in VARIANTS:
                axis = law["axes"][variant]
                out[f"angle_{variant}"] = "" if axis is None else _fmt(_angle(axis, normal))
            rows.append(out)
        row["owned"] = len(rows)
        return row, rows
    except TimeoutError:
        row["status"] = "timeout"
        return row, []
    except MemoryError:
        row["status"] = "memory"
        return row, []
    finally:
        signal.alarm(0)


def _init_worker() -> None:
    resource.setrlimit(resource.RLIMIT_AS, (ADDRESS_SPACE_BYTES, ADDRESS_SPACE_BYTES))


def dev_parts(corpus_root: Path) -> list[tuple[str, str]]:
    rows = list(csv.DictReader(MANIFEST.open(encoding="utf-8")))
    dev = [r for r in rows if r["split"] == "dev" and r["kind"] == "part"]
    dev.sort(key=lambda r: r["sha256"])
    return [(r["sha256"], str(corpus_root / r["local_path"])) for r in dev]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    parts = dev_parts(args.corpus_root)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    part_rows: list[dict] = []
    circle_rows: list[dict] = []
    with mp.Pool(args.jobs, initializer=_init_worker, maxtasksperchild=50) as pool:
        for done, (row, rows) in enumerate(
            pool.imap(probe_part, parts, chunksize=4), start=1
        ):
            part_rows.append(row)
            circle_rows.extend(rows)
            if done % 100 == 0:
                print(f"{done}/{len(parts)}", file=sys.stderr, flush=True)
    with (args.out_dir / PARTS_NAME).open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=PART_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(part_rows)
    with (args.out_dir / CIRCLES_NAME).open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CIRCLE_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(circle_rows)
    print(
        f"n631: {len(part_rows)} parts, {len(circle_rows)} owned circles",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
