#!/usr/bin/env python3
"""dyn-828 (N-641, #913): area census of the extended facet records by sub-family.

#71 measured Aston Martin Vulcan (an ``F_ext`` fidelity benchmark, never Dev,
``docs/design/heldout-v2.md`` section 2) at ``area_ratio`` 2.97 against its
reference, with the extended-header records carrying 64 % of the triangles.
This census asks the Dev corpus the question #913 poses: bucket the extended
records by their header bytes, report triangles and area per bucket, and find
a bucket whose emission doubles the surface (duplicated shells, coincident
re-listings, folded fans).

Sub-family (bucket).  Every record that
``catpart.geometry.composite.parse_extended_facet_records`` returns during the
real export is captured (the function and its escaped second pass are wrapped,
never changed) and keyed by its file offset.  Its bucket is
``<marker>-<form>-w<width>``:

* ``marker``: the header byte at +1 (0x43/45/46/47/4b/4d/4e/4f);
* ``form``: ``u8`` (fixed header, raw u8 counts table, the #62 law),
  ``p1g`` (fixed header, P1g-escaped counts table, #65), ``u16`` (fixed
  header, u16be counts table, #65) or ``esc`` (P1g-escaped header, #64);
* ``width``: the voted ref width in bytes (1, 2 or 3).

Measures, per emitted triangle (the export's own face side channel names the
record, ``catpart.geometry.export._export_data(track_faces=True)``; welded
loops of a record count for that record):

* ``area``: the triangle's area, in file units (mm);
* ``dup``: its unordered vertex-coordinate triple already appeared at an
  earlier position of the part's mesh (the stage-15 dedup identity);
* ``cover_other_same`` / ``cover_other_opp``: its centroid lies within
  ``COVER_TOL_MM`` of a triangle of a *different* face (plane distance and
  in-triangle test, both at the tolerance), with the same or the opposite
  facing.  A duplicated shell or a re-listed face is covered; an adjacent
  face is not (a centroid sits strictly inside its own triangle);
* ``cover_self``: the same test against another triangle of the *same*
  record (a folded fan or a strip that overlaps itself);
* ``minority`` (normal-bearing markers 0x4b/4d/4e/4f only): the triangle
  faces against the majority side of its record's stored normal.

``COVER_TOL_MM`` is the phase-4 snap (``SNAP_MM`` = 2e-3 mm of
``scripts/triage/fidelity_level_f.py``), reused, not tuned.

Fix candidate (post hoc, reported only).  Drop every emitted extended triangle
that is a coordinate duplicate of an earlier triangle (``dup``, either
winding: the stage-15 re-listing) or whose centroid is covered, at
``COVER_TOL_MM`` and with the SAME facing, by a triangle of another face at
an EARLIER position of the part's mesh (the stage-15 keeper rule: the
earlier emission keeps the surface).  Other opposite-facing coverage is left
alone: two coincident faces of opposite facing are the shared wall of two
closed bodies, and dropping one opens both.  Closure guard: when the part's
mesh is closed and the drop opens it, the drop is reverted for the whole
part (``guard = reverted-open``), the stage-15 fail-closed discipline.  The census reports how much
area that removes per bucket and part, and the per-part L2 gate
(``catpart.fitness.runner._score_export``'s checks, recomputed on the kept
triangles) before and after.  Nothing in ``src/`` changes.

What the census does NOT discriminate: it has no reference mesh (Dev carries
none), so it cannot tell a legitimate thin wall from a duplicated offset shell
when the offset exceeds ``COVER_TOL_MM``; a centroid test misses an overlap
that does not contain the covered triangle's centroid; records that the
parser returns in a pass the export later discards count as parsed, not
emitted; Vulcan is outside Dev and is not read here.

Memory.  Everything after the export works on arrays in blocks: the cover test
streams its (centroid, triangle) pairs and keeps four flags per triangle.  On
a part of millions of triangles (#71) that fits in what the export has already
taken and given back; the export's own peak, about 1 to 1.3 KB per triangle,
is the limit.

Usage::

    PYTHONPATH=src python3 scripts/triage/dyn828_extended_area_census.py \\
        --corpus-root /path/to/corpus-root          # writes the two CSVs + note tables
    PYTHONPATH=src python3 scripts/triage/dyn828_extended_area_census.py \\
        --part /path/to/benchmark.CATPart --out-dir /tmp/dyn828   # any file, not committed
    python3 scripts/triage/dyn828_extended_area_census.py --check
    python3 scripts/triage/dyn828_extended_area_census.py --selftest
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
DATA = ROOT / "docs/evidence/data"
PART_BUCKETS_CSV = DATA / "dyn-828-extended-part-buckets.csv"
PARTS_CSV = DATA / "dyn-828-extended-parts.csv"
# The --part run on the Aston Martin Vulcan (#71); a benchmark, never Dev.
VULCAN_PARTS_CSV = DATA / "dyn-828-vulcan-parts.csv"
VULCAN_BUCKETS_CSV = DATA / "dyn-828-vulcan-part-buckets.csv"
REOPEN_SHARE = 0.25
NOTE = ROOT / "docs/evidence/2026-12-15-dyn-828-extended-area-census.md"

COVER_TOL_MM = 2e-3  # SNAP_MM of scripts/triage/fidelity_level_f.py, unchanged
BIG_SPAN_CELLS = 4096  # a triangle over more grid cells is matched by its grown AABB
TRIANGLE_BLOCK = 1 << 18  # triangles handled at once (memory only, never the result)
PAIR_BLOCK = 1 << 20  # candidate pairs handled at once (memory only)
EXTENDED_MARKERS = (0x43, 0x45, 0x46, 0x47, 0x4B, 0x4D, 0x4E, 0x4F)
NORMAL_MARKERS = (0x4B, 0x4D, 0x4E, 0x4F)
HEADER_LEN = {0x43: 5, 0x45: 5, 0x46: 5, 0x4B: 5, 0x4D: 5, 0x4E: 5, 0x47: 6, 0x4F: 6}
FORMS = ("u8", "p1g", "u16", "esc")
L2_PASS = "pass"

PART_BUCKET_COLUMNS = (
    "sha12",
    "bucket",
    "records",
    "emitted_records",
    "triangles",
    "area",
    "dup_triangles",
    "dup_area",
    "cover_other_same_area",
    "cover_other_opp_area",
    "cover_self_area",
    "normal_records",
    "minority_area",
    "covered_triangles",
    "covered_area",
    "candidate_triangles",
    "candidate_area",
)
PART_COLUMNS = (
    "sha12",
    "local_path",
    "outcome",
    "triangles",
    "area",
    "extended_records",
    "extended_triangles",
    "extended_area",
    "covered_triangles",
    "covered_area",
    "guard",
    "candidate_triangles",
    "candidate_area",
    "l2_before",
    "l2_after",
    "closed_before",
    "closed_after",
)
AREA_COLUMNS = (
    "area",
    "dup_area",
    "cover_other_same_area",
    "cover_other_opp_area",
    "cover_self_area",
    "minority_area",
    "covered_area",
    "candidate_area",
)
COUNT_COLUMNS = (
    "records",
    "emitted_records",
    "triangles",
    "dup_triangles",
    "normal_records",
    "covered_triangles",
    "candidate_triangles",
)

BEGIN = "<!-- dyn-828 tables: BEGIN (generated by --write-note; do not edit) -->"
END = "<!-- dyn-828 tables: END -->"


def fmt_area(value: float) -> str:
    return f"{value:.3f}"


def bucket_name(marker: int, form: str, width: int) -> str:
    return f"0x{marker:02x}-{form}-w{width}"


def counts_form(data, rec) -> str:
    """The counts-table reading of a fixed-header record (see the docstring)."""
    k = rec.strips + rec.polygons
    base = rec.offset + HEADER_LEN[rec.marker] + 4 + (12 if rec.marker in NORMAL_MARKERS else 0)
    refs_start = rec.end - rec.width * len(rec.refs)
    table = refs_start - base
    if table == k and tuple(data[base:refs_start]) == tuple(rec.counts):
        return "u8"
    if table == 2 * k and tuple(
        int.from_bytes(data[base + 2 * j : base + 2 * j + 2], "big") for j in range(k)
    ) == tuple(rec.counts):
        return "u16"
    return "p1g"


# --- corpus mode ------------------------------------------------------------


class _Capture:
    """Wraps the two extended parsers; keeps every returned record's bucket by offset.

    Only the bucket's three terms are kept, not the record: its refs tuple
    would stay alive through the whole export.
    """

    def __init__(self, composite):
        self.composite = composite
        self.records: dict[int, tuple[int, str, int]] = {}
        self.escaped: set[int] = set()
        self.data = None
        self._orig_parse = composite.parse_extended_facet_records
        self._orig_escaped = composite._parse_escaped_extended_records

        def parse(*args, **kwargs):
            records, candidates = self._orig_parse(*args, **kwargs)
            for rec in records:
                if rec.offset not in self.records:
                    escaped_form = rec.offset in self.escaped
                    form = "esc" if escaped_form else counts_form(self.data, rec)
                    self.records[rec.offset] = (rec.marker, form, rec.width)
            return records, candidates

        def escaped(*args, **kwargs):
            records, tried = self._orig_escaped(*args, **kwargs)
            self.escaped.update(rec.offset for rec in records)
            return records, tried

        composite.parse_extended_facet_records = parse
        composite._parse_escaped_extended_records = escaped

    def reset(self, data) -> None:
        self.records = {}
        self.escaped = set()
        self.data = data

    def bucket(self, offset: int) -> str:
        marker, form, width = self.records[offset]
        return bucket_name(marker, "esc" if offset in self.escaped else form, width)


def blocks(total: int, size: int):
    """``slice`` objects of at most ``size`` positions covering ``range(total)``."""
    for start in range(0, total, size):
        yield slice(start, min(start + size, total))


def tri_geometry(np, V, T):
    """Unit normal, area and centroid of every triangle."""
    m = len(T)
    unit, area, cen = np.empty((m, 3)), np.empty(m), np.empty((m, 3))
    for s in blocks(m, TRIANGLE_BLOCK):
        a, b, c = V[T[s, 0]], V[T[s, 1]], V[T[s, 2]]
        cross = np.cross(b - a, c - a)
        norm = np.linalg.norm(cross, axis=1)
        with np.errstate(invalid="ignore", divide="ignore"):
            unit[s] = cross / norm[:, None]
        area[s] = 0.5 * norm
        cen[s] = (a + b + c) / 3.0
    return unit, area, cen


def coordinate_duplicates(np, V, T):
    """Per triangle: an earlier one has the same unordered coordinate triple."""
    order = np.lexsort(V.T)  # compares values, so -0.0 and 0.0 stay together
    ranked = V[order]
    fresh = np.ones(len(V), bool)
    fresh[1:] = (ranked[1:] != ranked[:-1]).any(axis=1)
    vertex = np.empty(len(V), np.int64)
    vertex[order] = np.cumsum(fresh)
    # A NaN coordinate equals nothing, itself included.
    never = np.isnan(V).any(axis=1)[T].any(axis=1)
    key = np.sort(vertex[T], axis=1)
    order = np.lexsort(key.T)  # stable: the earliest position leads its group
    ranked = key[order]
    dup = np.zeros(len(T), bool)
    dup[order[1:]] = (ranked[1:] == ranked[:-1]).all(axis=1)
    return dup & ~never


def expand_ranges(np, first, count, limit):
    """Every ``(owner, value)`` with ``value`` in ``first[owner] + range(count[owner])``.

    Yields index arrays of at most ``limit`` entries, splitting an owner when
    its own range is longer than that.
    """
    ends = np.cumsum(count)
    total = int(ends[-1]) if len(ends) else 0
    for s in blocks(total, limit):
        lo = int(np.searchsorted(ends, s.start, "right"))
        hi = int(np.searchsorted(ends, s.stop - 1, "right")) + 1
        start = ends[lo:hi] - count[lo:hi]
        taken = np.minimum(ends[lo:hi], s.stop) - np.maximum(start, s.start)
        owner = np.repeat(np.arange(lo, hi), taken)
        yield owner, first[owner] + np.arange(s.start, s.stop) - np.repeat(start, taken)


def cover_pairs(np, V, T, area, cen, query, tol, block=TRIANGLE_BLOCK, limit=PAIR_BLOCK):
    """Blocks of candidate (query triangle, other triangle) pairs of a uniform grid.

    A query's centroid lies in one grid cell; a triangle of positive area is a
    candidate for every query in a cell its AABB (grown by ``tol``) covers.  A
    triangle over more than ``BIG_SPAN_CELLS`` cells is a candidate only for
    the centroids inside that grown AABB.  The cell is the median AABB side.

    Only cells that hold a query are ever listed: the queries are sorted by
    cell, and a triangle's cells reach them as contiguous ranges, first of x
    planes, then of (x, y) columns, then of queries along z.  Cells are
    compared by their rank among the queries' cells, so no key overflows.
    """

    def bounds(ids):
        p, q, r = V[T[ids, 0]], V[T[ids, 1]], V[T[ids, 2]]
        lo = np.minimum(np.minimum(p, q), r) - tol
        return lo, np.maximum(np.maximum(p, q), r) + tol

    m = len(T)
    side = np.empty(m)
    for s in blocks(m, block):
        lo, hi = bounds(s)
        side[s] = (hi - lo).max(axis=1)
    cell = max(float(np.median(side)), tol)
    del side

    def ranked(values):
        """The distinct values and each value's rank among them."""
        return np.unique(values, return_inverse=True)

    planes = np.floor(cen[query] / cell).astype(np.int64)
    ux, qx = ranked(planes[:, 0])
    uy, qy = ranked(planes[:, 1])
    uz, qz = ranked(planes[:, 2])
    columns, qcol = ranked(qx * len(uy) + qy)
    cells = qcol * len(uz) + qz
    order = np.argsort(cells, kind="stable")
    cells = cells[order]
    by_cell = query[order]
    del planes, qx, qy, qz, qcol, order

    solid = np.nonzero(area > 0)[0]
    for s in blocks(len(solid), block):
        ids = solid[s]
        lo, hi = bounds(ids)
        i0 = np.floor(lo / cell).astype(np.int64)
        i1 = np.floor(hi / cell).astype(np.int64)
        big = (i1 - i0 + 1).astype(float).prod(axis=1) > BIG_SPAN_CELLS
        x0, y0, z0 = (np.searchsorted(u, i0[:, k], "left") for k, u in enumerate((ux, uy, uz)))
        x1, y1, z1 = (np.searchsorted(u, i1[:, k], "right") for k, u in enumerate((ux, uy, uz)))
        for tri, x in expand_ranges(np, x0, x1 - x0, limit):
            left = np.searchsorted(columns, x * len(uy) + y0[tri], "left")
            right = np.searchsorted(columns, x * len(uy) + y1[tri], "left")
            for row, column in expand_ranges(np, left, right - left, limit):
                owner = tri[row]
                left_z = np.searchsorted(cells, column * len(uz) + z0[owner], "left")
                right_z = np.searchsorted(cells, column * len(uz) + z1[owner], "left")
                for hit, position in expand_ranges(np, left_z, right_z - left_z, limit):
                    local = owner[hit]
                    pa, pb = by_cell[position], ids[local]
                    keep = pa != pb
                    wide = np.nonzero(big[local])[0]
                    if len(wide):
                        p, t = cen[pa[wide]], local[wide]
                        keep[wide] &= np.all((p >= lo[t]) & (p <= hi[t]), axis=1)
                    if keep.any():
                        yield pa[keep], pb[keep]


def covers(np, V, T, unit, cen, pa, pb, tol):
    """Boolean per pair: the centroid of ``pa`` lies within ``tol`` of ``pb``."""
    corner = V[T[pb, 0]]
    nb = unit[pb]
    p = cen[pa]
    d = np.einsum("ij,ij->i", p - corner, nb)
    out = np.abs(d) <= tol
    near = np.nonzero(out)[0]  # few pairs share a plane: test the sides on those
    nb, a, b, c = nb[near], corner[near], V[T[pb[near], 1]], V[T[pb[near], 2]]
    proj = p[near] - d[near, None] * nb
    ok = np.ones(len(near), bool)
    for u, v in ((a, b), (b, c), (c, a)):
        edge = v - u
        side = np.einsum("ij,ij->i", np.cross(edge, proj - u), nb)
        ok &= side >= -tol * np.linalg.norm(edge, axis=1)
    out[near] = ok
    return out


def cover_flags(np, V, T, fid, unit, area, cen, query, tol, block=TRIANGLE_BLOCK, limit=PAIR_BLOCK):
    """Per triangle, whether a query centroid is covered by another triangle.

    Four boolean arrays: by another face with the same facing, by another face
    with the opposite facing, by the same face, and by another face with the
    same facing at an earlier position.
    """
    same, opposite, own, earlier = (np.zeros(len(T), bool) for _ in range(4))
    if not len(query):
        return same, opposite, own, earlier
    for pa, pb in cover_pairs(np, V, T, area, cen, query, tol, block, limit):
        hit = covers(np, V, T, unit, cen, pa, pb, tol)
        pa, pb = pa[hit], pb[hit]
        same_face = fid[pa] == fid[pb]
        facing = np.einsum("ij,ij->i", unit[pa], unit[pb]) > 0
        same[pa[~same_face & facing]] = True
        opposite[pa[~same_face & ~facing]] = True
        own[pa[same_face]] = True
        earlier[pa[~same_face & facing & (pb < pa)]] = True
    return same, opposite, own, earlier


def edge_invariants(np, T):
    """``(manifold, closed)`` of ``catpart.geometry.mesh.mesh_stats``, on an array."""
    if not len(T):
        return True, True
    n = int(T.max()) + 1
    edges = np.empty(3 * len(T), np.int64)
    for k, (i, j) in enumerate(((0, 1), (1, 2), (2, 0))):
        low, high = np.minimum(T[:, i], T[:, j]), np.maximum(T[:, i], T[:, j])
        edges[k * len(T) : (k + 1) * len(T)] = low * n + high
    edges.sort()
    starts = np.nonzero(np.concatenate(([True], edges[1:] != edges[:-1])))[0]
    uses = np.diff(starts, append=len(edges))
    return bool((uses <= 2).all()), bool((uses == 2).all())


def l2_status(summary_mesh_ok: bool, triangles: int, degenerate: int, bbox_ok: bool) -> str:
    if triangles < 1:
        return "empty-mesh"
    if not summary_mesh_ok:
        return "not-manifold"
    if not bbox_ok:
        return "nonfinite-bbox"
    if degenerate > 0:
        return "degenerate"
    return L2_PASS


def measure_part(path: Path, capture, np):
    """(part row fields, {bucket: part-bucket fields}) for one Dev part."""
    import math
    import mmap

    from catpart.geometry.export import ExportError, _export_data
    from catpart.fitness.runner import MAX_DEGENERATE_TRIANGLES

    buckets: dict[str, dict] = {}

    def slot(name):
        if name not in buckets:
            buckets[name] = {k: 0 for k in COUNT_COLUMNS} | {k: 0.0 for k in AREA_COLUMNS}
        return buckets[name]

    with open(path, "rb") as fh:
        data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        capture.reset(data)
        try:
            summary, vertices, triangles, track = _export_data(data, track_faces=True)
            outcome = "ok"
        except ExportError as exc:
            summary = None
            outcome = exc.error_class
        rec_bucket = {off: capture.bucket(off) for off in capture.records}
        data.close()
    for name in rec_bucket.values():
        slot(name)["records"] += 1
    part = {
        "outcome": outcome,
        "triangles": 0,
        "area": 0.0,
        "extended_records": len(rec_bucket),
        "extended_triangles": 0,
        "extended_area": 0.0,
        "covered_triangles": 0,
        "covered_area": 0.0,
        "guard": "none",
        "candidate_triangles": 0,
        "candidate_area": 0.0,
        "l2_before": "export-failed",
        "l2_after": "export-failed",
        "closed_before": "",
        "closed_after": "",
    }
    if summary is None:
        return part, buckets
    # The export's lists take several times the arrays: free each once copied.
    V = np.asarray(vertices, dtype=float).reshape(-1, 3)
    del vertices
    T = np.asarray(triangles, dtype=np.int64).reshape(-1, 3)
    del triangles
    m = len(T)
    fid = np.asarray(track.tri_face_ids, dtype=np.int64) if m else np.zeros(0, np.int64)
    meta = track.face_meta
    del track
    face_offset = {}
    for f, info in meta.items():
        mk = info.get("source_marker")
        off = info.get("source_offset")
        if mk is not None and int(mk, 16) in EXTENDED_MARKERS and off in rec_bucket:
            face_offset[f] = off
    # Extended triangles in mesh order, and the bucket each belongs to.
    names = sorted(set(rec_bucket.values()))
    ext_faces = np.asarray(sorted(face_offset), dtype=np.int64)
    ext = np.isin(fid, ext_faces)
    ext_ids = np.nonzero(ext)[0]
    face_code = np.asarray(
        [names.index(rec_bucket[face_offset[f]]) for f in ext_faces.tolist()], dtype=np.int64
    )
    unit, area, cen = tri_geometry(np, V, T)
    part["triangles"] = m
    part["area"] = float(area.sum())
    bbox = summary["bounding_box"]
    bbox_ok = all(math.isfinite(v) for v in (*bbox["min"], *bbox["max"])) and all(
        bbox["min"][i] <= bbox["max"][i] for i in range(3)
    )
    deg_bad = summary["degenerate_triangle_count"] > MAX_DEGENERATE_TRIANGLES
    part["l2_before"] = l2_status(summary["mesh"]["manifold"], m, 1 if deg_bad else 0, bbox_ok)
    part["closed_before"] = str(bool(summary["mesh"]["closed"])).lower()
    if not ext.any():
        part["l2_after"] = part["l2_before"]
        part["closed_after"] = part["closed_before"]
        return part, buckets

    code = face_code[np.searchsorted(ext_faces, fid[ext_ids])]

    def add(count_key, area_key, flag=None):
        """Add the flagged extended triangles to their buckets, in mesh order."""
        ids, codes = ext_ids, code
        if flag is not None:
            chosen = flag[ext_ids]
            ids, codes = ext_ids[chosen], code[chosen]
        number = np.bincount(codes, minlength=len(names)).tolist()
        total = np.bincount(codes, weights=area[ids], minlength=len(names)).tolist()
        for name, n, value in zip(names, number, total):
            if count_key:
                buckets[name][count_key] += n
            buckets[name][area_key] += value

    # Coordinate duplicates (the stage-15 identity), earlier position wins.
    dup = coordinate_duplicates(np, V, T)
    query = np.nonzero(ext & (area > 0))[0]
    cov_same, cov_opp, cov_self, cov_earlier = cover_flags(
        np, V, T, fid, unit, area, cen, query, COVER_TOL_MM
    )
    del cen, query

    # Minority facing against the stored normal (normal-bearing records).
    minority = np.zeros(m, bool)
    stored = {
        f: meta[f]["stored_normal"]
        for f in face_offset
        if meta[f].get("stored_normal") is not None
    }
    normal_faces = set()
    if stored:
        faces = np.fromiter(stored, dtype=np.int64)
        vectors = np.asarray([stored[f] for f in faces.tolist()], dtype=float)
        order = np.argsort(faces)
        faces, vectors = faces[order], vectors[order]
        slot_of = np.searchsorted(faces, fid)
        slot_of = np.minimum(slot_of, len(faces) - 1)
        carries = faces[slot_of] == fid
        idx = np.nonzero(carries)[0]
        normal_faces = set(np.unique(fid[idx]).tolist())
        side = np.einsum("ij,ij->i", unit[idx], vectors[slot_of[idx]])
        pos = np.bincount(slot_of[idx], weights=np.where(side > 0, area[idx], 0.0), minlength=len(faces))
        neg = np.bincount(slot_of[idx], weights=np.where(side < 0, area[idx], 0.0), minlength=len(faces))
        positive_wins = pos[slot_of[idx]] >= neg[slot_of[idx]]
        minority[idx] = np.where(positive_wins, side < 0, side > 0)

    candidate = ext & (cov_earlier | dup)
    add("triangles", "area")
    add("dup_triangles", "dup_area", dup)
    add(None, "cover_other_same_area", cov_same)
    add(None, "cover_other_opp_area", cov_opp & ~cov_same)
    add(None, "cover_self_area", cov_self)
    add(None, "minority_area", minority)
    add("covered_triangles", "covered_area", candidate)
    emitted_faces: dict[str, set[int]] = {}
    for f in np.unique(fid[ext_ids]).tolist():
        emitted_faces.setdefault(rec_bucket[face_offset[f]], set()).add(f)
    for name, faces in emitted_faces.items():
        offsets = {face_offset[f] for f in faces}
        buckets[name]["emitted_records"] += len(offsets)
        buckets[name]["normal_records"] += len(
            {face_offset[f] for f in faces if f in normal_faces}
        )
    part["extended_triangles"] = int(ext.sum())
    part["extended_area"] = float(area[ext].sum())
    part["covered_triangles"] = int(candidate.sum())
    part["covered_area"] = float(area[candidate].sum())
    part["l2_after"] = part["l2_before"]
    part["closed_after"] = part["closed_before"]
    if candidate.any():
        manifold_before, closed_before = edge_invariants(np, T)
        manifold_after, closed_after = edge_invariants(np, T[~candidate])
        if closed_before and not closed_after:
            # The closure guard: a drop that opens a closed mesh is
            # reverted whole for the part (the stage-15 fail-closed
            # discipline).
            part["guard"] = "reverted-open"
            candidate[:] = False
        else:
            part["guard"] = "applied"
            if manifold_before != summary["mesh"]["manifold"] or closed_before != bool(summary["mesh"]["closed"]):
                part["guard"] = "applied-frame-differs"
            part["l2_after"] = l2_status(manifold_after, m - int(candidate.sum()), 1 if deg_bad else 0, bbox_ok)
            part["closed_after"] = str(closed_after).lower()
    part["candidate_triangles"] = int(candidate.sum())
    part["candidate_area"] = float(area[candidate].sum())
    add("candidate_triangles", "candidate_area", candidate)
    return part, buckets


_WORKER = {}


def _work(item):
    sha12, local_path, path = item
    if "np" not in _WORKER:
        import numpy as np

        from catpart.geometry import composite

        _WORKER["np"] = np
        _WORKER["capture"] = _Capture(composite)
    part, buckets = measure_part(Path(path), _WORKER["capture"], _WORKER["np"])
    return sha12, local_path, part, buckets


def dev_parts(corpus_root: Path):
    rows = []
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            path = corpus_root / row["local_path"]
            rows.append((row["sha256"][:12], row["local_path"], path))
    return rows


def run(items, jobs: int):
    """Part rows and part-bucket rows for ``(sha12, label, path)`` items."""
    import multiprocessing

    present = [(s, lp, str(p)) for s, lp, p in items]
    # One part runs here: a pool worker killed for its memory would hang the map.
    jobs = min(jobs, len(present))
    if jobs > 1:
        with multiprocessing.get_context("fork").Pool(jobs, maxtasksperchild=50) as pool:
            results = pool.map(_work, present, chunksize=4)
    else:
        results = [_work(it) for it in present]
    part_rows, bucket_rows = [], []
    for sha12, local_path, part, buckets in sorted(results):
        if not part["extended_records"]:
            continue
        row = {"sha12": sha12, "local_path": local_path} | part
        part_rows.append({k: _cell(row[k]) for k in PART_COLUMNS})
        for name in sorted(buckets):
            brow = {"sha12": sha12, "bucket": name} | buckets[name]
            bucket_rows.append({k: _cell(brow[k]) for k in PART_BUCKET_COLUMNS})
    return part_rows, bucket_rows


def build(corpus_root: Path, jobs: int):
    items = dev_parts(corpus_root)
    present = [it for it in items if it[2].is_file()]
    part_rows, bucket_rows = run(present, jobs)
    return part_rows, bucket_rows, len(items), len(items) - len(present)


def _cell(value) -> str:
    if isinstance(value, float):
        return fmt_area(value)
    return str(value)


def render_csv(columns, rows) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


# --- the note's tables, re-derived from the committed CSVs -----------------


def read_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def aggregate(bucket_rows):
    """{bucket: totals} plus "ALL", every area summed from the 3-decimal cells."""
    totals: dict[str, dict] = {}
    for row in bucket_rows:
        for name in (row["bucket"], "ALL"):
            t = totals.setdefault(
                name, {k: 0 for k in COUNT_COLUMNS} | {k: 0.0 for k in AREA_COLUMNS} | {"parts": set()}
            )
            for k in COUNT_COLUMNS:
                t[k] += int(row[k])
            for k in AREA_COLUMNS:
                t[k] += float(row[k])
            if int(row["triangles"]):
                t["parts"].add(row["sha12"])
    return totals


def pct(part: float, whole: float) -> str:
    return f"{100.0 * part / whole:.2f}" if whole else "0.00"


def render_tables(part_rows, bucket_rows) -> str:
    totals = aggregate(bucket_rows)
    every = totals["ALL"]
    lines = [
        "| Bucket | Records | Emitted | Parts | Triangles | Area (mm²) | Share of ext. area % | Dup. coord. % | Covered, same facing % | Covered, opposite % | Self-overlap % | Minority facing % | Eligible % | Candidate % |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    names = sorted((n for n in totals if n != "ALL"), key=lambda n: (-totals[n]["area"], n))
    for name in names + ["ALL"]:
        t = totals[name]
        label = "**all**" if name == "ALL" else f"`{name}`"
        lines.append(
            f"| {label} | {t['records']:,} | {t['emitted_records']:,} | {len(t['parts']):,} | "
            f"{t['triangles']:,} | {t['area']:,.3f} | {pct(t['area'], every['area'])} | "
            f"{pct(t['dup_area'], t['area'])} | {pct(t['cover_other_same_area'], t['area'])} | "
            f"{pct(t['cover_other_opp_area'], t['area'])} | {pct(t['cover_self_area'], t['area'])} | "
            f"{pct(t['minority_area'], t['area'])} | {pct(t['covered_area'], t['area'])} | "
            f"{pct(t['candidate_area'], t['area'])} |"
        )
    ok = [r for r in part_rows if r["outcome"] == "ok"]
    flips = [r for r in ok if r["l2_before"] != r["l2_after"]]
    to_pass = sum(1 for r in flips if r["l2_after"] == L2_PASS)
    closed_flips = sum(1 for r in ok if r["closed_before"] != r["closed_after"])
    touched = [r for r in ok if int(r["candidate_triangles"])]
    reverted = [r for r in ok if r["guard"] == "reverted-open"]
    eligible_area = sum(float(r["covered_area"]) for r in ok)
    part_area = sum(float(r["area"]) for r in ok)
    ext_area = sum(float(r["extended_area"]) for r in ok)
    cand_area = sum(float(r["candidate_area"]) for r in ok)
    lines += [
        "",
        "| Part frame | Value |",
        "|---|---:|",
        f"| Dev parts with at least one extended record | {len(part_rows):,} |",
        f"| of which exported | {len(ok):,} |",
        f"| L2 pass before / after the candidate | {sum(r['l2_before'] == L2_PASS for r in ok):,} / {sum(r['l2_after'] == L2_PASS for r in ok):,} |",
        f"| L2 status changes (to pass) | {len(flips):,} ({to_pass:,}) |",
        f"| closed-mesh changes | {closed_flips:,} |",
        f"| parts with eligible triangles / candidate applied / reverted by the closure guard | {len(touched) + len(reverted):,} / {len(touched):,} / {len(reverted):,} |",
        f"| mesh area of these parts (mm²) | {part_area:,.3f} |",
        f"| extended area (mm²), share of mesh area % | {ext_area:,.3f}, {pct(ext_area, part_area)} |",
        f"| eligible area (mm²), share of mesh area % | {eligible_area:,.3f}, {pct(eligible_area, part_area)} |",
        f"| candidate area (mm²), share of mesh area % | {cand_area:,.3f}, {pct(cand_area, part_area)} |",
    ]
    shares = []
    for r in bucket_rows:
        ar = float(r["area"])
        flagged = max(float(r["dup_area"]), float(r["cover_other_same_area"]))
        if ar > 0 and flagged > 0:
            shares.append((flagged / ar, flagged, r))
    shares.sort(key=lambda x: (-x[1], x[2]["sha12"], x[2]["bucket"]))
    lines += [
        "",
        "| sha12 | Bucket | Bucket area in part (mm²) | Dup. coord. % | Covered, same facing % | Covered, opposite % |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for _share, _flagged, r in shares[:10]:
        ar = float(r["area"])
        lines.append(
            f"| `{r['sha12']}` | `{r['bucket']}` | {ar:,.3f} | {pct(float(r['dup_area']), ar)} | "
            f"{pct(float(r['cover_other_same_area']), ar)} | {pct(float(r['cover_other_opp_area']), ar)} |"
        )
    half = sum(1 for share, _f, _r in shares if share >= 0.45)
    lines += [
        "",
        f"Part × bucket rows with duplicate or same-facing covered area ≥ 45 % of the bucket's area in the part: {half:,} of {len(bucket_rows):,}.",
    ]
    top = sorted(touched, key=lambda r: (-float(r["candidate_area"]), r["sha12"]))[:10]
    if top:
        lines += [
            "",
            "| sha12 | Mesh area (mm²) | Extended area % | Candidate area % | L2 before → after |",
            "|---|---:|---:|---:|---|",
        ]
        for r in top:
            lines.append(
                f"| `{r['sha12']}` | {float(r['area']):,.3f} | {pct(float(r['extended_area']), float(r['area']))} | "
                f"{pct(float(r['candidate_area']), float(r['area']))} | {r['l2_before']} → {r['l2_after']} |"
            )
    return "\n".join(lines) + "\n"


def splice(note: str, tables: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: table markers not found")
    return head + BEGIN + "\n" + tables + END + tail


def consistency(part_rows, bucket_rows) -> list[str]:
    """The invariants the note relies on, re-checked from the CSVs."""
    errors = []
    by_part: dict[str, dict] = {}
    for row in bucket_rows:
        t = by_part.setdefault(row["sha12"], {"records": 0, "triangles": 0, "candidate_triangles": 0})
        for k in t:
            t[k] += int(row[k])
        if int(row["emitted_records"]) > int(row["records"]):
            errors.append(f"{row['sha12']} {row['bucket']}: emitted > records")
        for k in AREA_COLUMNS[1:]:
            if float(row[k]) > float(row["area"]) + 1e-3 * (1 + len(AREA_COLUMNS)):
                errors.append(f"{row['sha12']} {row['bucket']}: {k} > area")
    for row in part_rows:
        t = by_part.get(row["sha12"])
        if t is None:
            errors.append(f"{row['sha12']}: no bucket rows")
            continue
        for k, col in (("records", "extended_records"), ("triangles", "extended_triangles"),
                       ("candidate_triangles", "candidate_triangles")):
            if t[k] != int(row[col]):
                errors.append(f"{row['sha12']}: {col} {row[col]} != bucket sum {t[k]}")
        if row["outcome"] == "ok" and row["l2_before"] == L2_PASS and row["l2_after"] != L2_PASS:
            errors.append(f"{row['sha12']}: the candidate breaks L2 ({row['l2_after']})")
    if set(by_part) != {r["sha12"] for r in part_rows}:
        errors.append("part rows and bucket rows name different parts")
    return errors


def vulcan_errors(part_rows, bucket_rows) -> list[str]:
    """The Vulcan rows add up, and no bucket reaches the reopen criterion."""
    errors = consistency(part_rows, bucket_rows)
    for row in bucket_rows:
        for k in ("dup_area", "cover_other_same_area"):
            if float(row[k]) >= REOPEN_SHARE * float(row["area"]):
                errors.append(f"{row['sha12']} {row['bucket']}: {k} reaches the reopen criterion")
    return errors


def check() -> int:
    part_rows = read_csv(PARTS_CSV)
    bucket_rows = read_csv(PART_BUCKETS_CSV)
    errors = consistency(part_rows, bucket_rows)
    errors += vulcan_errors(read_csv(VULCAN_PARTS_CSV), read_csv(VULCAN_BUCKETS_CSV))
    note = NOTE.read_text(encoding="utf-8")
    if note != splice(note, render_tables(part_rows, bucket_rows)):
        errors.append(f"{NOTE.relative_to(ROOT)}: tables drift from the CSVs (re-run --write-note)")
    for e in errors:
        print("FAIL", e)
    if not errors:
        totals = aggregate(bucket_rows)["ALL"]
        print(
            f"dyn-828 check: OK — {len(part_rows)} parts, {totals['records']} records, "
            f"{totals['triangles']} emitted triangles, area {totals['area']:.3f} mm²"
        )
    return 1 if errors else 0


def write_note() -> int:
    part_rows = read_csv(PARTS_CSV)
    bucket_rows = read_csv(PART_BUCKETS_CSV)
    note = NOTE.read_text(encoding="utf-8")
    NOTE.write_text(splice(note, render_tables(part_rows, bucket_rows)), encoding="utf-8")
    print(f"dyn-828: wrote the tables of {NOTE.relative_to(ROOT)}")
    return 0


# --- selftest ----------------------------------------------------------------


def selftest() -> int:
    import numpy as np

    failures = []
    # Two unit squares in z=0, the second a coincident re-listing, plus an
    # adjacent square in z=0 and a square offset by 1 mm in z.
    V = np.array(
        [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
         [2, 0, 0], [2, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1]], dtype=float
    )
    T = np.array([[0, 1, 2], [0, 2, 3], [0, 2, 1], [1, 4, 5], [6, 7, 8]], dtype=np.int64)
    unit, area, cen = tri_geometry(np, V, T)
    pairs = set()
    for pa, pb in cover_pairs(np, V, T, area, cen, np.arange(len(T)), COVER_TOL_MM):
        hit = covers(np, V, T, unit, cen, pa, pb, COVER_TOL_MM)
        pairs.update(zip(pa[hit].tolist(), pb[hit].tolist()))
    if (2, 0) not in pairs or (0, 2) not in pairs:
        failures.append(f"coincident re-listing must cover both ways: {sorted(pairs)}")
    if any(3 in p for p in pairs):
        failures.append("an adjacent triangle must not be covered")
    if any(4 in p for p in pairs):
        failures.append("a 1 mm offset triangle must not be covered at 2e-3 mm")
    if l2_status(True, 0, 0, True) != "empty-mesh" or l2_status(True, 5, 0, True) != L2_PASS:
        failures.append("l2_status order")
    if bucket_name(0x4F, "u8", 3) != "0x4f-u8-w3":
        failures.append("bucket_name")
    for f in failures:
        print("FAIL", f)
    print("dyn-828 selftest:", "FAIL" if failures else "OK")
    return 1 if failures else 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--corpus-root", type=Path, help="corpus root (contains corpus/...)")
    parser.add_argument(
        "--part",
        type=Path,
        action="append",
        help="census these files instead of Dev (e.g. an F_ext benchmark); needs --out-dir",
    )
    parser.add_argument("--out-dir", type=Path, help="where --part writes its two CSVs")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--check", action="store_true", help="re-derive the note tables from the CSVs")
    parser.add_argument("--write-note", action="store_true", help="rewrite the note tables from the CSVs")
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.selftest:
        return selftest()
    if args.write_note:
        return write_note()
    if args.part:
        if not args.out_dir or args.out_dir.resolve() == DATA.resolve():
            parser.error("--part needs an --out-dir outside docs/evidence/data")
        import hashlib

        items = []
        for p in args.part:
            with p.open("rb") as fh:
                items.append((hashlib.file_digest(fh, "sha256").hexdigest()[:12], str(p), p))
        part_rows, bucket_rows = run(items, args.jobs)
        args.out_dir.mkdir(parents=True, exist_ok=True)
        (args.out_dir / PARTS_CSV.name).write_text(render_csv(PART_COLUMNS, part_rows), encoding="utf-8")
        (args.out_dir / PART_BUCKETS_CSV.name).write_text(
            render_csv(PART_BUCKET_COLUMNS, bucket_rows), encoding="utf-8"
        )
        print(render_tables(part_rows, bucket_rows), end="")
        return 0
    if not args.corpus_root:
        parser.error("--corpus-root is required to build")
    part_rows, bucket_rows, total, missing = build(args.corpus_root, args.jobs)
    PARTS_CSV.write_text(render_csv(PART_COLUMNS, part_rows), encoding="utf-8")
    PART_BUCKETS_CSV.write_text(render_csv(PART_BUCKET_COLUMNS, bucket_rows), encoding="utf-8")
    print(
        f"dyn-828: {total} Dev parts in the manifest, {missing} missing locally, "
        f"{len(part_rows)} with extended records; wrote {PARTS_CSV.relative_to(ROOT)} "
        f"and {PART_BUCKETS_CSV.relative_to(ROOT)}"
    )
    if NOTE.is_file():
        write_note()
    return 0


if __name__ == "__main__":
    sys.exit(main())
