"""The reported, NON-GATING L2 coverage field (#78, plan N-642).

L2 counts pass/fail files: a part passes when its export is non-empty,
manifold, finite and free of degenerate triangles.  A change that adds
real surface to a part that already passed (the T3 relaxed families of
#61: +176,185 mm2 over 115 carriers, 0 manifold regressions) leaves the
L2 rate where it was.  This module measures what the rate cannot see and
the runner reports it next to the L2 verdicts; nothing here is read by
the scalars, ``accepted`` or the no-regret rule (ADR-0001).

#78 calls it the fidelity field.  In this repository *Fidelity* means
that the port's decode equals the Python reference's (GLOSSARY), so the
field is named after what the triage script already calls these
proxies, *coverage*.  It is not L3's construct coverage either.

The metric is the reference-free proxy of
``scripts/triage/measure_viewer_fidelity.py`` (2026-11-18 viewer audit),
recomputed from the PLY the export seam already wrote, so the Python and
the native engines feed it the same bytes:

- ``area_density`` = emitted triangle area / ``bbox_diag_mm**2``, where
  the bounding box is the decoded pool's (the same extents the L2
  plausibility check reads);
- ``used_vertex_fraction`` = pool vertices referenced by a triangle /
  pool vertices.

Per split the runner sums the densities of the L2-pass parts
(``area_density_sum``).  A part that gains surface raises it, a part
that loses surface lowers it, and a part that newly passes adds its own
density.  Blind spots (see the dyn-823 evidence note):

- the denominator is the part's own envelope, not its true surface: no
  ground truth exists in the corpus, so a low density is not a decode
  bug (sheet parts, wireframes) and a density is never a fidelity claim;
- area counts overlapping or duplicated triangles twice, so it can rise
  without new surface; triangle count, which rewards mesh density, is
  deliberately not the metric (slivers add almost no area);
- the split sum mixes two effects, per-part surface and the pass
  population, so compare two runs part by part (:func:`paired_delta`)
  whenever their pass sets differ;
- a new vertex outside the old pool extents grows the denominator, so a
  part can gain surface and lose density.
"""

from __future__ import annotations

import math
import statistics
import struct
from pathlib import Path

#: Decimal places kept in the committed report (the triage script's
#: rounding), so two runs over the same bytes diff cleanly.
DIGITS = 6

#: The header :func:`catpart.geometry.ply.write_binary_little_endian_ply`
#: writes, field by field; any other PLY is not read.
_VERTEX_PROPS = ("property float x", "property float y", "property float z")
_FACE_PROP = "property list uchar int vertex_indices"
_VERTEX_RECORD = struct.Struct("<fff")
_FACE_RECORD = struct.Struct("<Biii")


class PlyFormatError(ValueError):
    """The file is not a PLY in the exporter's own layout."""


def read_export_ply(path: Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Read the exporter's binary little-endian PLY back as ``(pool, triangles)``.

    Only the layout the export seam writes is accepted (float32 x/y/z,
    one ``uchar int`` index list of length 3 per face); anything else
    raises :class:`PlyFormatError` instead of being guessed at.
    """
    data = Path(path).read_bytes()
    end = data.find(b"end_header\n")
    if not data.startswith(b"ply\n") or end < 0:
        raise PlyFormatError("not a PLY file")
    lines = [line.strip() for line in data[:end].decode("ascii").splitlines()]
    if "format binary_little_endian 1.0" not in lines:
        raise PlyFormatError("not a binary little-endian PLY")
    n_vertices = n_faces = None
    props: list[str] = []
    for line in lines:
        if line.startswith("element vertex "):
            n_vertices = int(line.split()[2])
        elif line.startswith("element face "):
            n_faces = int(line.split()[2])
        elif line.startswith("property "):
            props.append(line)
    if n_vertices is None or n_faces is None or props != [*_VERTEX_PROPS, _FACE_PROP]:
        raise PlyFormatError("PLY layout is not the exporter's")
    body = memoryview(data)[end + len(b"end_header\n") :]
    vertex_bytes = 12 * n_vertices
    face_bytes = _FACE_RECORD.size * n_faces
    if len(body) != vertex_bytes + face_bytes:
        raise PlyFormatError("PLY body length does not match its header")
    pool = list(struct.iter_unpack("<fff", body[:vertex_bytes]))
    triangles: list[tuple[int, int, int]] = []
    for count, a, b, c in _FACE_RECORD.iter_unpack(body[vertex_bytes:]):
        if count != 3:
            raise PlyFormatError(f"face with {count} vertices")
        triangles.append((a, b, c))
    return pool, triangles


def triangle_area(a, b, c) -> float:
    """Euclidean area of one triangle (half the cross-product norm)."""
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    cx = uy * vz - uz * vy
    cy = uz * vx - ux * vz
    cz = ux * vy - uy * vx
    return 0.5 * math.sqrt(cx * cx + cy * cy + cz * cz)


def measure_mesh(pool, triangles) -> dict:
    """The per-part coverage record of one exported mesh.

    ``pool`` is the decoded vertex pool (unused vertices included, the
    PLY's vertex element), ``triangles`` the emitted index triples.
    Ratios with a zero denominator are ``None``: an empty pool or a
    zero-size envelope has no defined density.
    """
    n_pool = len(pool)
    used = {index for tri in triangles for index in tri if 0 <= index < n_pool}
    area = math.fsum(
        triangle_area(pool[a], pool[b], pool[c])
        for a, b, c in triangles
        if 0 <= a < n_pool and 0 <= b < n_pool and 0 <= c < n_pool
    )
    if n_pool:
        xs, ys, zs = zip(*pool)
        diag = math.sqrt(
            (max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2 + (max(zs) - min(zs)) ** 2
        )
    else:
        diag = 0.0
    density = area / (diag * diag) if diag > 0 and math.isfinite(diag) else None
    return {
        "area_mm2": round(area, DIGITS),
        "bbox_diag_mm": round(diag, DIGITS),
        "area_density": None if density is None else round(density, DIGITS),
        "pool_vertices": n_pool,
        "used_vertices": len(used),
        "used_vertex_fraction": round(len(used) / n_pool, DIGITS) if n_pool else None,
    }


def _quantize_f32_vertices(vertices) -> list[tuple[float, float, float]]:
    """Quantize vertex triples through little-endian float32 (``<fff``)."""
    pack = _VERTEX_RECORD.pack
    unpack = _VERTEX_RECORD.unpack
    return [unpack(pack(x, y, z)) for x, y, z in vertices]


def measure_quantized_mesh(vertices, triangles) -> dict | None:
    """In-memory equivalent of :func:`measure_ply` over decoded ``(vertices, triangles)``.

    Quantizes vertices through little-endian float32 (``<fff``) so the
    result matches :func:`measure_ply` bit-for-bit without writing or
    reading a scratch PLY file. Returns ``None`` on non-finite results
    or quantization errors (matching :func:`measure_ply`'s contract).
    """
    try:
        pool = _quantize_f32_vertices(vertices)
        record = measure_mesh(pool, triangles)
    except (ValueError, OverflowError, struct.error):
        return None
    if not all(
        value is None or math.isfinite(value)
        for value in (record["area_mm2"], record["bbox_diag_mm"], record["area_density"])
    ):
        return None
    return record


def measure_ply(path: Path) -> dict | None:
    """:func:`measure_mesh` over an export PLY, or ``None`` when it cannot be read.

    ``None`` never aborts a run: a coverage value that cannot be measured
    is reported as missing, the L2 verdict beside it stands.
    """
    try:
        pool, triangles = read_export_ply(path)
    except (OSError, ValueError, struct.error):
        return None
    record = measure_mesh(pool, triangles)
    if not all(
        value is None or math.isfinite(value)
        for value in (record["area_mm2"], record["bbox_diag_mm"], record["area_density"])
    ):
        return None
    return record


def split_block(l2_records: list[dict]) -> dict:
    """The per-split coverage aggregate over the L2-pass parts.

    ``parts`` counts the pass parts with a coverage record,
    ``unmeasured`` the pass parts without one (no readable PLY).  Sums
    use :func:`math.fsum` and medians are over the parts that have the
    value; both are ``None`` when nothing was measured.
    """
    passing = [record for record in l2_records if record.get("status") == "pass"]
    measured = [record["coverage"] for record in passing if record.get("coverage")]
    densities = [f["area_density"] for f in measured if f["area_density"] is not None]
    fractions = [
        f["used_vertex_fraction"] for f in measured if f["used_vertex_fraction"] is not None
    ]

    def rounded(value: float | None) -> float | None:
        return None if value is None else round(value, DIGITS)

    return {
        "parts": len(measured),
        "unmeasured": len(passing) - len(measured),
        "area_mm2_sum": rounded(math.fsum(f["area_mm2"] for f in measured)) if measured else None,
        "area_density_sum": rounded(math.fsum(densities)) if densities else None,
        "area_density_median": rounded(statistics.median(densities)) if densities else None,
        "used_vertex_fraction_median": (
            rounded(statistics.median(fractions)) if fractions else None
        ),
    }


def paired_delta(base_files: list[dict], new_files: list[dict]) -> dict:
    """Compare two reports' ``files`` part by part (the per-run delta).

    Pairs parts by SHA-256 that pass L2 with a coverage record in both
    runs, so a change in the pass population cannot hide or fake a gain.
    ``gained``/``lost`` count parts whose density moved up/down.
    """

    def by_sha(files: list[dict]) -> dict[str, dict]:
        out = {}
        for record in files:
            l2 = record.get("l2") or {}
            coverage = l2.get("coverage")
            if l2.get("status") == "pass" and coverage and coverage["area_density"] is not None:
                out[record["sha256"]] = coverage
        return out

    base, new = by_sha(base_files), by_sha(new_files)
    common = sorted(base.keys() & new.keys())
    deltas = [new[sha]["area_density"] - base[sha]["area_density"] for sha in common]
    return {
        "paired_parts": len(common),
        "gained": sum(1 for d in deltas if d > 0),
        "lost": sum(1 for d in deltas if d < 0),
        "area_density_delta": round(math.fsum(deltas), DIGITS),
        "area_mm2_delta": round(
            math.fsum(new[sha]["area_mm2"] - base[sha]["area_mm2"] for sha in common), DIGITS
        ),
    }
