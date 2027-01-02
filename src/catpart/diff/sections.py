"""Read-side sections of the D1 diff prototype, merged into the package (N-533).

``scripts/triage/catpart_diff.py`` (2026-11-29, prototype D1, see
``docs/agents/catpart-diff-prototype.md``) compared two documents in three
sections.  ``version-diff-v1`` (:mod:`catpart.diff.version_diff`) already
covers its file identity (size, sha256, kind, version) and the mesh counts,
bounding box and signed volume.  This module carries what only the
prototype measured:

- **document_name** -- the save-time name of the identity block
  (:func:`catpart.identity.parse_document_name`) on each side.
- **containers** -- the container table (:mod:`catpart.containers`):
  records added / removed / changed by name.  Repeated names pair in file
  order.  A changed ``guid`` alone means "saved again" (session object
  ids), not a semantic change.
- **mesh** -- on the stored tessellation (never the B-Rep): total triangle
  area, whether the mesh closes, and the approximate nearest-vertex
  distance A->B and B->A (max and mean) over a deterministic stride sample
  of at most :data:`SAMPLE_CAP` vertices per side.  The nearest neighbour
  is exact on the sample; the distance is an approximation of the
  Hausdorff distance between the two meshes, not a point-to-face distance.

Every section is either ``{"status": "ok", ...}`` or
``{"status": "reason", "reason": ...}``: nothing is silent, nothing raises
on bad input.  Pure and stdlib-only (ADR-0002): the inputs are bytes and
no file is opened.
"""

from __future__ import annotations

import bisect
import math

from catpart.containers import parse_container_table
from catpart.geometry import mesh as mesh_lib
from catpart.geometry.errors import ExportError
from catpart.geometry.export import _export_data
from catpart.identity import parse_document_name

SECTIONS_SCHEMA = "diff-sections-v0"
SAMPLE_CAP = 2000  # vertices sampled per side for the distance
MAGIC = b"V5_CFV2"
CONTAINER_FIELDS = ("parent_name", "table_id", "index", "stream_id", "weight", "guid")


def _as_bytes(data) -> bytes:
    if isinstance(data, bytes):
        return data
    return bytes(memoryview(data))


def _is_container(data: bytes) -> bool:
    return bool(data) and data[:8].rstrip(b"\x00") == MAGIC


def _reason(text: str) -> dict:
    return {"status": "reason", "reason": text}


def _skipped(ra: dict, rb: dict) -> dict:
    reasons = "; ".join(
        f"{side}: {r['reason']}" for side, r in (("A", ra), ("B", rb)) if r.get("reason")
    )
    return _reason("section skipped: " + reasons)


# ---------------------------------------------------------------------------
# document name


def _document_name(data: bytes) -> dict:
    if not _is_container(data):
        return _reason("not a CATIA V5 container")
    try:
        name = parse_document_name(data)
    except (TimeoutError, MemoryError):
        raise
    except Exception as exc:  # a decoder failure is data
        return _reason(f"identity block not decoded: {type(exc).__name__}")
    return {"status": "ok", "value": name}


def section_document_name(a: bytes, b: bytes) -> dict:
    ra, rb = _document_name(a), _document_name(b)
    if ra["status"] != "ok" or rb["status"] != "ok":
        return _skipped(ra, rb)
    return {
        "status": "ok",
        "a": ra["value"],
        "b": rb["value"],
        "changed": ra["value"] != rb["value"],
    }


# ---------------------------------------------------------------------------
# containers


def _container_records(data: bytes) -> dict:
    if not _is_container(data):
        return _reason("not a CATIA V5 container")
    try:
        records = [record.to_json() for record in parse_container_table(data)]
    except (TimeoutError, MemoryError):
        raise
    except Exception as exc:  # a malformed table is data
        return _reason(f"container table not decoded: {type(exc).__name__}")
    by_name: dict[str, list[dict]] = {}
    for record in records:
        by_name.setdefault(record["name"], []).append(record)
    return {"status": "ok", "by_name": by_name, "count": len(records)}


def section_containers(a: bytes, b: bytes) -> dict:
    ra, rb = _container_records(a), _container_records(b)
    if ra["status"] != "ok" or rb["status"] != "ok":
        return _skipped(ra, rb)
    na, nb = ra["by_name"], rb["by_name"]
    added: list[str] = []
    removed: list[str] = []
    changed: dict[str, dict] = {}
    for name in sorted(na.keys() | nb.keys()):
        left, right = na.get(name, []), nb.get(name, [])
        removed.extend([name] * (len(left) - len(right)))
        added.extend([name] * (len(right) - len(left)))
        paired = min(len(left), len(right))
        for i in range(paired):
            fields = {
                field: {"a": left[i][field], "b": right[i][field]}
                for field in CONTAINER_FIELDS
                if left[i][field] != right[i][field]
            }
            if fields:
                key = name if max(len(left), len(right)) == 1 else f"{name}[{i}]"
                changed[key] = fields
    return {
        "status": "ok",
        "count_a": ra["count"],
        "count_b": rb["count"],
        "added": added,
        "removed": removed,
        "changed": changed,
    }


# ---------------------------------------------------------------------------
# mesh


def _sample(points: list, cap: int = SAMPLE_CAP) -> list:
    """Deterministic uniform-stride sample of at most ``cap`` points."""
    n = len(points)
    if n <= cap:
        return list(points)
    return [points[(i * (n - 1)) // (cap - 1)] for i in range(cap)]


def _nearest_stats(queries: list, targets: list) -> tuple[float, float]:
    """For each query point: distance to the nearest target point.

    Returns ``(max, mean)``.  Exact nearest neighbour by a sweep along the
    targets' widest axis: sort once, then walk outward from each query's
    position until the axis gap alone exceeds the best distance found.
    """
    axis = max(
        range(3),
        key=lambda k: max(p[k] for p in targets) - min(p[k] for p in targets),
    )
    ordered = sorted(targets, key=lambda p: p[axis])
    keys = [p[axis] for p in ordered]
    n = len(ordered)
    worst = 0.0
    total = 0.0
    for qx, qy, qz in queries:
        q_axis = (qx, qy, qz)[axis]
        start = bisect.bisect_left(keys, q_axis)
        best = math.inf
        lo, hi = start - 1, start
        while lo >= 0 or hi < n:
            gap_lo = (q_axis - keys[lo]) ** 2 if lo >= 0 else math.inf
            gap_hi = (keys[hi] - q_axis) ** 2 if hi < n else math.inf
            if min(gap_lo, gap_hi) >= best:
                break
            if gap_lo <= gap_hi:
                px, py, pz = ordered[lo]
                lo -= 1
            else:
                px, py, pz = ordered[hi]
                hi += 1
            d2 = (px - qx) ** 2 + (py - qy) ** 2 + (pz - qz) ** 2
            if d2 < best:
                best = d2
        dist = math.sqrt(best)
        worst = max(worst, dist)
        total += dist
    return worst, total / len(queries)


def _triangle_area(vertices: list, triangles: list) -> float | None:
    """Sum of the triangle areas; ``None`` if a triangle leaves the pool."""
    n = len(vertices)
    area = 0.0
    for i, j, k in triangles:
        if i >= n or j >= n or k >= n:
            return None
        ax, ay, az = vertices[i]
        bx, by, bz = vertices[j]
        cx, cy, cz = vertices[k]
        ux, uy, uz = bx - ax, by - ay, bz - az
        vx, vy, vz = cx - ax, cy - ay, cz - az
        nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
        area += 0.5 * math.sqrt(nx * nx + ny * ny + nz * nz)
    return area


def _mesh_side(data: bytes) -> tuple[dict, list]:
    if not _is_container(data):
        return _reason("not a CATIA V5 container"), []
    try:
        _summary, vertices, triangles = _export_data(data)
    except ExportError as exc:
        return _reason(f"mesh declined by the exporter: {exc.error_class}"), []
    except (TimeoutError, MemoryError):
        raise
    except Exception as exc:  # a decoder failure is data
        return _reason(f"mesh not decoded: {type(exc).__name__}"), []
    out: dict = {
        "status": "ok",
        "vertex_count": len(vertices),
        "triangle_count": len(triangles),
    }
    if not triangles:
        out["area_note"] = "area/closure skipped: the mesh has no triangles (vertex pool only)"
        return out, vertices
    area = _triangle_area(vertices, triangles)
    if area is None:
        out["area_note"] = "area/closure skipped: a triangle references outside the vertex pool"
        return out, vertices
    if not math.isfinite(area):
        out["area_note"] = "area/closure skipped: a vertex coordinate is not finite"
        return out, vertices
    out["area"] = round(area, 6)
    stats = mesh_lib.mesh_stats(triangles)
    out["mesh_closed"] = stats.closed
    out["boundary_edges"] = stats.boundary_edges
    return out, vertices


def section_mesh(a: bytes, b: bytes) -> dict:
    (ra, pa), (rb, pb) = _mesh_side(a), _mesh_side(b)
    if ra["status"] != "ok" or rb["status"] != "ok":
        return _skipped(ra, rb)
    out: dict = {"status": "ok", "a": ra, "b": rb, "diff": {}}
    for key in ("vertex_count", "triangle_count", "area", "mesh_closed"):
        if key in ra and key in rb:
            out["diff"][key] = {"a": ra[key], "b": rb[key], "changed": ra[key] != rb[key]}
    pa, pb = ([p for p in side if all(map(math.isfinite, p))] for side in (pa, pb))
    if not pa or not pb:
        out["distance_note"] = "distance skipped: both meshes need vertices"
        return out
    sa, sb = _sample(pa), _sample(pb)
    out["distance_method"] = "exact nearest vertex on a stride sample"
    out["distance_sample"] = {"cap": SAMPLE_CAP, "a": len(sa), "b": len(sb)}
    out["distance"] = {}
    for name, x, y in (("a_to_b", sa, sb), ("b_to_a", sb, sa)):
        dmax, dmean = _nearest_stats(x, y)
        out["distance"][name] = {"max": round(dmax, 6), "mean": round(dmean, 6)}
    return out


# ---------------------------------------------------------------------------
# the document


def diff_sections(a_bytes, b_bytes) -> dict:
    """The prototype's sections for two documents, as one JSON-ready dict."""
    a = _as_bytes(a_bytes)
    b = _as_bytes(b_bytes)
    return {
        "schema": SECTIONS_SCHEMA,
        "document_name": section_document_name(a, b),
        "containers": section_containers(a, b),
        "mesh": section_mesh(a, b),
        "limits": [
            "mesh: the stored tessellation, not the B-Rep; area is the triangle sum",
            f"distance: nearest vertex on at most {SAMPLE_CAP} stride-sampled vertices per side, not point-to-face",
            "containers: a changed guid alone means the document was saved again",
        ],
    }


def sections_text(sections: dict) -> str:
    """Deterministic plain-text rendering of :func:`diff_sections`."""
    lines = []
    name = sections["document_name"]
    if name["status"] != "ok":
        lines.append(f"document name: {name['reason']}")
    else:
        mark = "changed" if name["changed"] else "same"
        lines.append(f"document name: {mark}: A={name['a']!r} B={name['b']!r}")
    cont = sections["containers"]
    if cont["status"] != "ok":
        lines.append(f"containers: {cont['reason']}")
    else:
        lines.append(
            f"containers: A={cont['count_a']} B={cont['count_b']}; "
            f"added {cont['added'] or 'none'}; removed {cont['removed'] or 'none'}; "
            f"changed {len(cont['changed'])}"
        )
        for key, fields in cont["changed"].items():
            lines.append(f"  changed {key}: {', '.join(sorted(fields))}")
    geo = sections["mesh"]
    if geo["status"] != "ok":
        lines.append(f"mesh: {geo['reason']}")
    else:
        for key, val in geo["diff"].items():
            mark = "changed" if val["changed"] else "same"
            lines.append(f"mesh {key}: {mark}: A={val['a']} B={val['b']}")
        for side in ("a", "b"):
            if geo[side].get("area_note"):
                lines.append(f"mesh {side.upper()}: {geo[side]['area_note']}")
        if "distance" in geo:
            dist = geo["distance"]
            lines.append(
                f"mesh distance ({geo['distance_method']}, <= {SAMPLE_CAP} per side): "
                f"A->B max={dist['a_to_b']['max']} mean={dist['a_to_b']['mean']}; "
                f"B->A max={dist['b_to_a']['max']} mean={dist['b_to_a']['mean']}"
            )
        if geo.get("distance_note"):
            lines.append(f"mesh: {geo['distance_note']}")
    return "\n".join(lines)
