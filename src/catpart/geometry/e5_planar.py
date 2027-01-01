"""Fail-closed reconstruction of one directly linked E5 planar body.

This route consumes only the measured E5 record graph used by
``docs/evidence/2026-11-29-reference-plane-only.md`` and the follow-up
stepped-solid measurement in ``docs/evidence/2026-12-11-e5-planar-body.md``:
class-1 records link to class-8 bodies, a class-8 payload directly
references its class-0 faces, and each face references one class-0xc8
plane and one or more class-0x09 loops. Bounded class-0x96 p-curves and
class-0xff edge-use records provide the topological vertex IDs and planar
endpoints.

A document may carry several linked bodies (one per feature stage). The
selected body is the unique linked body with the largest face list: in
the measured documents the fused result of the last feature carries the
faces of every earlier stage, so it is the face-count maximum, while
initial pads and tool bodies carry six or fewer faces. A tie at the
maximum, a missing link target or an unknown record form returns no
mesh. The decoded shell is triangulated per face (convex loops, convex
holes bridged into the outer loop), then required to be one closed,
manifold, oriented shell with positive signed volume; orientation is
fixed by edge-use parity across shared edges, never by a centroid
half-space test, so non-convex solids (a boss rising through a hole in
the face below it) decode while inconsistent windings fail closed.

The class numbers are structural labels, not semantic names for CATIA
objects. Connectivity comes from the decoded edge-use vertex references;
no point cloud, display carrier or feature-tree relation is triangulated.
"""

from __future__ import annotations

import bisect
import collections
import dataclasses
import heapq
import itertools
import math
import struct

from catpart.geometry import e5_tokens, grid, mesh


FACE = 0x00
LOOP = 0x09
PARAMETER = 0x0E
PCURVE = 0x96
ARC_PCURVE = 0x97
SPLINE_PCURVE = 0xA0
COSINE_PCURVE = 0x9B
ELLIPSE_PCURVE = 0x98
EDGE_USE = 0xFF
CURVE = 0xC0
CIRCLE_CURVE = 0xBF
COMPOSITE_CURVE = 0xC1
LINK = 0x01
BODY = 0x08
PLANE = 0xC8
CYLINDER = 0xC9
CONE = 0xCA
SPHERE = 0xCB
TORUS = 0xCC
EXTRUSION = 0xD2
FILLET = 0xF1
UNBOUNDED_PARAMETER = 1e6
MAX_FACES = 2048
MAX_EDGES = 16384
MAX_FACE_VERTICES = 512
MAX_MID_POINTS = 65536
_ARC_STEP_RAD = math.pi / 12.0
MAX_ASSIGNMENT_NODES = 20000
MAX_MODEL_COORDINATE = grid.COORD_CEIL
_FACE_TAILS = (b"\x01\x00", b"\xff\xff", b"\x01\x00\x00", b"\xff\xff\x00")
_EDGE_USE_TAILS = (
    b"\x21",
    b"\x22",
    b"\x01",
    b"\x02",
    b"\x01\x00\x80",
    b"\xff\xff\x80",
    b"\x01\x00\x80\x02\x00\x80",
    b"\xff\xff\x80\x02\x00\x80",
    # Measured by N-250 (#820): the same tails with bit 0x08 set. The
    # parameter records of these edges key the curve and/or the form whose
    # value they carry; a value is never moved to another form.
    b"\x29",
    b"\x2a",
)

Vec3 = tuple[float, float, float]
Vec2 = tuple[float, float]
Triangle = tuple[int, int, int]


@dataclasses.dataclass(frozen=True)
class PlanarBodyMesh:
    """A single decoded E5 shell and the face IDs that own its triangles."""

    body_id: int
    face_ids: tuple[int, ...]
    vertices: tuple[Vec3, ...]
    triangles: tuple[Triangle, ...]
    triangle_face_ids: tuple[int, ...]
    # False when a plane loop needed the simple-polygon path
    # (non-convex or collinear intermediate vertices).
    planar_faces_convex: bool = True


@dataclasses.dataclass(frozen=True)
class _Edge:
    v0: int
    v1: int
    p0: Vec3
    p1: Vec3
    # Interior tessellation points of a curved edge, in v0 -> v1 order,
    # with the (u, v) parameter of every point on the edge (only set for
    # cylinder edges, whose faces triangulate in parameter space).
    mid_points: tuple[Vec3, ...] = ()
    edge_id: int = 0
    uv_points: tuple[Vec2, ...] = ()


@dataclasses.dataclass(frozen=True)
class _Face:
    face_id: int
    edges: tuple[_Edge, ...]


def decode(data) -> PlanarBodyMesh | None:
    """Return a mesh only for one fully resolved planar E5 body."""
    records = _record_index(data)
    if records is None:
        return None
    return _decode_records(records)


def _decode_records(records: dict[int, tuple[int, bytes]]) -> PlanarBodyMesh | None:
    candidates = list(dict.fromkeys(_linked_bodies(records)))
    if not candidates:
        candidates = list(dict.fromkeys(_unlinked_bodies(records)))
    if not candidates:
        return None
    max_faces = max(len(face_ids) for _, face_ids in candidates)
    winners = [candidate for candidate in candidates if len(candidate[1]) == max_faces]
    if len(winners) == 1:
        body_id, face_ids = winners[0]
        return _decode_body(body_id, face_ids, records)
    # Tied largest bodies: CATIA sometimes stores the same final
    # shape twice under renumbered records. Accept only when every
    # tied body decodes to the identical mesh.
    decoded = [
        _decode_body(body_id, face_ids, records) for body_id, face_ids in winners
    ]
    if any(mesh_body is None for mesh_body in decoded):
        return None
    signatures = {
        _mesh_signature(mesh_body) for mesh_body in decoded if mesh_body is not None
    }
    if len(signatures) != 1:
        return None
    return decoded[0]


def _mesh_signature(mesh_body: PlanarBodyMesh) -> object:
    # Quantized vertex set plus surface invariants (volume, area):
    # renumbered duplicate bodies compute ulp-identical coordinates
    # and may triangulate planar faces with different diagonals, but
    # the surface they bound is the same.
    vertices = [
        tuple(round(value, 9) for value in point) for point in mesh_body.vertices
    ]
    volume = abs(
        mesh.signed_volume(
            mesh_body.vertices, list(mesh_body.triangles), precise=True
        )
    )
    area = mesh.mesh_area(list(mesh_body.triangles), list(mesh_body.vertices))
    return (
        frozenset(vertices),
        round(volume, 4),
        round(area, 4),
    )


def _decode_body(
    body_id: int,
    face_ids: tuple[int, ...],
    records: dict[int, tuple[int, bytes]],
) -> PlanarBodyMesh | None:

    decoded_faces: list[tuple[int, int, int, tuple[_Face, ...]]] = []
    edge_count = 0
    for face_id in face_ids:
        decoded = _decode_face(face_id, records)
        if decoded is None:
            return None
        surface_id, surface_class, loops = decoded
        edge_count += sum(len(loop.edges) for loop in loops)
        if edge_count > MAX_EDGES:
            return None
        decoded_faces.append((face_id, surface_id, surface_class, loops))

    solved = _solve_vertex_coordinates(
        [loop for _, _, _, loops in decoded_faces for loop in loops]
    )
    if solved is None:
        return None
    coordinates, tolerance = solved

    # Interior arc points, keyed by (edge-use, segment index) so the two
    # faces sharing a curved edge tessellate it identically.
    mid_points: dict[tuple[str, int, int], Vec3] = {}
    for _, _, _, loops in decoded_faces:
        for loop in loops:
            for edge in loop.edges:
                for index, point in enumerate(edge.mid_points):
                    key = ("m", edge.edge_id, index)
                    prior = mid_points.setdefault(key, point)
                    if math.dist(prior, point) > tolerance:
                        return None
                    if len(mid_points) > MAX_MID_POINTS:
                        return None

    planar_faces_convex = True
    per_face_triangles: list[list[tuple[tuple[str, int, int], ...]]] = []
    # Torus caps and fillet patches have points inside them; those join the
    # arc points under keys of their own.
    for face_id, surface_id, surface_class, loops in decoded_faces:
        if surface_class == CYLINDER:
            basis = _cylinder_basis(records[surface_id][1])
            if basis is None:
                return None
        elif surface_class == CONE:
            cone_basis = _cone_basis(records[surface_id][1])
            if cone_basis is None:
                return None
        elif surface_class == EXTRUSION:
            if _d2_basis(records, surface_id) is None:
                return None
        elif surface_class == FILLET:
            fillet = _fillet_surface(records, surface_id)
            if fillet is None or not _edges_on_fillet(
                fillet, loops[0], coordinates, tolerance
            ):
                return None
            patch = _triangulate_fillet_patch(face_id, fillet, loops[0], coordinates)
            if patch is not None:
                triangles, inner_points = patch
                mid_points.update(inner_points)
                if len(mid_points) > MAX_MID_POINTS:
                    return None
                per_face_triangles.append(triangles)
                continue
        elif surface_class == SPHERE:
            sphere = records[surface_id]
            if _sphere_basis(sphere[1]) is None or not _edges_on_fillet(
                sphere, loops[0], coordinates, tolerance
            ):
                return None
            patch = _triangulate_fillet_patch(face_id, sphere, loops[0], coordinates)
            if patch is not None:
                triangles, inner_points = patch
                mid_points.update(inner_points)
                if len(mid_points) > MAX_MID_POINTS:
                    return None
                per_face_triangles.append(triangles)
                continue
        elif surface_class == TORUS:
            cap = _triangulate_torus_cap(
                face_id, records[surface_id][1], loops[0], coordinates
            )
            if cap is None and _edges_on_fillet(
                records[surface_id], loops[0], coordinates, tolerance
            ):
                cap = _triangulate_fillet_patch(
                    face_id, records[surface_id], loops[0], coordinates
                ) or _triangulate_curved_polygon(
                    face_id, records[surface_id], loops[0], coordinates
                )
            if cap is None:
                return None
            triangles, inner_points = cap
            mid_points.update(inner_points)
            if len(mid_points) > MAX_MID_POINTS:
                return None
            per_face_triangles.append(triangles)
            continue
        else:
            plane_basis = _plane_basis(records[surface_id][1])
            if plane_basis is None:
                return None
        if surface_class == CYLINDER and len(loops) > 1:
            triangles = _triangulate_cylinder_multiloop(
                records[surface_id][1], loops, coordinates, tolerance
            )
            if triangles is None:
                return None
            per_face_triangles.append(triangles)
            continue
        if surface_class in (CYLINDER, CONE, EXTRUSION, FILLET, SPHERE):
            triangles = _triangulate_cylinder_face(loops[0], coordinates)
            wall = fillet if surface_class == FILLET else records[surface_id]
            if wall[0] == CYLINDER and (
                triangles is None
                or _crosses_bore(wall[1], triangles, coordinates, mid_points)
            ):
                polygon = _triangulate_cylinder_polygon(
                    wall[1], loops[0], coordinates, tolerance
                )
                # A plain wall keeps the strip that it had before this route.
                if polygon is not None or surface_class == FILLET:
                    triangles = polygon
            if triangles is None and wall[0] == CONE:
                triangles = _triangulate_cone_tip(wall, loops[0], coordinates)
            twisted = (
                wall[0] == CONE
                and triangles is not None
                and _strip_is_twisted(wall, triangles, loops[0], coordinates)
            )
            if (triangles is None or twisted) and wall[0] in (CONE, TORUS, SPHERE):
                notched = _triangulate_curved_polygon(
                    face_id, wall, loops[0], coordinates
                )
                if notched is not None:
                    triangles, inner_points = notched
                    mid_points.update(inner_points)
            if triangles is None:
                return None
            per_face_triangles.append(triangles)
            continue
        polygons: list[tuple[list[tuple[str, int, int]], list[Vec2], float]] = []
        for loop in loops:
            sequence = _loop_sequence(loop, coordinates)
            if sequence is None:
                return None
            keys, points3 = sequence
            origin, u_axis, v_axis = plane_basis  # type: ignore[misc]
            points2 = [_project(point, origin, u_axis, v_axis) for point in points3]
            # Convex loops keep the strict path. Measured
            # Jack_Branch_3 plane faces also carry non-convex outer
            # loops (the bent branch end faces, with holes) and
            # convex loops with collinear intermediate vertices on
            # straight edges; those are accepted only when planar
            # and simple in projection, leaving the ear-clip area
            # equality and the closed-shell checks to validate the
            # triangulation.
            if not _is_planar_polygon(points3, tolerance):
                return None
            convex = _is_convex_polygon(points3, tolerance)
            if not convex and not _is_simple_polygon2d(points2):
                return None
            planar_faces_convex = planar_faces_convex and convex
            polygons.append((keys, points2, abs(_signed_area(points2))))
        triangles = _triangulate_loops(polygons)
        if triangles is None:
            return None
        per_face_triangles.append(triangles)

    all_vertex_ids = sorted(coordinates)
    if len(all_vertex_ids) + len(mid_points) < 4:
        return None
    vertices = tuple(coordinates[vertex_id] for vertex_id in all_vertex_ids) + tuple(
        mid_points[key] for key in sorted(mid_points)
    )
    if not all(
        math.isfinite(value) and abs(value) <= MAX_MODEL_COORDINATE
        for point in vertices
        for value in point
    ):
        return None
    vertex_index: dict[tuple[str, int, int], int] = {
        ("v", vertex_id, 0): index for index, vertex_id in enumerate(all_vertex_ids)
    }
    vertex_index.update(
        {
            key: len(all_vertex_ids) + offset
            for offset, key in enumerate(sorted(mid_points))
        }
    )
    indexed: list[list[Triangle]] = [
        [tuple(vertex_index[v] for v in triangle) for triangle in triangles]  # type: ignore[arg-type]
        for triangles in per_face_triangles
    ]
    triangles = _orient_shell(indexed)
    if triangles is None:
        return None
    stats = mesh.mesh_stats(triangles)
    if not stats.closed or not stats.manifold or not stats.oriented:
        return None
    if not _one_triangle_component(triangles):
        return None
    for triangle in triangles:
        area = mesh.triangle_area(triangle, vertices)
        if not math.isfinite(area) or area <= 0.0:
            return None
    signed_volume = mesh.signed_volume(vertices, triangles, precise=True)
    if signed_volume < 0.0:
        triangles = [(a, c, b) for a, b, c in triangles]
        signed_volume = -signed_volume
    if not math.isfinite(signed_volume) or signed_volume <= 0.0:
        return None
    triangle_face_ids = tuple(
        face_id
        for (face_id, _, _, _), triangles_for_face in zip(
            decoded_faces, indexed, strict=True
        )
        for _ in triangles_for_face
    )
    return PlanarBodyMesh(
        body_id=body_id,
        face_ids=tuple(face_ids),
        vertices=vertices,
        triangles=tuple(triangles),
        triangle_face_ids=triangle_face_ids,
        planar_faces_convex=planar_faces_convex,
    )


def _valid_body_faces(
    body_record: tuple[int, bytes],
    records: dict[int, tuple[int, bytes]],
) -> tuple[int, ...] | None:
    """Validate a class-8 body record's face list and tail."""
    if body_record[0] != BODY:
        return None
    body_refs = _references(body_record[1])
    if body_refs is None:
        return None
    face_ids = body_refs[0]
    tail = body_record[1][body_refs[1] :]
    # Measured body tails are count_token + 01 00 + 2*n + 2 bytes for an
    # n-face list.
    tail_count = _reference_token(tail, 0)
    if (
        len(face_ids) < 1
        or len(face_ids) > MAX_FACES
        or len(set(face_ids)) != len(face_ids)
        or tail_count is None
        or tail_count[0] != len(face_ids)
        or len(tail) - tail_count[1] != 2 * len(face_ids) + 4
        or tail[tail_count[1] : tail_count[1] + 2] != b"\x01\x00"
        or any(
            records.get(face_id, (None, None))[0] != FACE for face_id in face_ids
        )
    ):
        return None
    return tuple(face_ids)


def _linked_bodies(
    records: dict[int, tuple[int, bytes]],
) -> list[tuple[int, tuple[int, ...]]]:
    """Every class-1-linked class-8 body whose face list fully resolves."""
    candidates: list[tuple[int, tuple[int, ...]]] = []
    for record_class, payload in records.values():
        if record_class != LINK:
            continue
        link_refs = _references(payload)
        if link_refs is None or len(link_refs[0]) != 1 or link_refs[1] != len(payload):
            continue
        body_id = link_refs[0][0]
        body_record = records.get(body_id)
        if body_record is None:
            continue
        face_ids = _valid_body_faces(body_record, records)
        if face_ids is None:
            continue
        candidates.append((body_id, face_ids))
    return candidates


def _unlinked_bodies(
    records: dict[int, tuple[int, bytes]],
) -> list[tuple[int, tuple[int, ...]]]:
    """Every class-8 body whose face list fully resolves when no LINK exists."""
    candidates: list[tuple[int, tuple[int, ...]]] = []
    for body_id, body_record in records.items():
        face_ids = _valid_body_faces(body_record, records)
        if face_ids is not None:
            candidates.append((body_id, face_ids))
    return candidates


def _record_index(data) -> dict[int, tuple[int, bytes]] | None:
    """The E5 record index: ``CATPrtCont`` first, ``CATTTRSCont`` as fallback.

    Early files keep the standard B-rep stream in ``CATTTRSCont`` and leave
    ``CATPrtCont`` empty.  The second container is read only when the first
    yields no record at all: merging the two could repeat a record id, and
    ``_record_index`` fails closed on a repeat.  A repeated id inside the
    container that was read still returns ``None``.
    """
    records = _records_in(data, "CATPrtCont")
    if records is None:
        return None
    if not records:
        records = _records_in(data, "CATTTRSCont")
    return records or None


def _records_in(data, container) -> dict[int, tuple[int, bytes]] | None:
    records: dict[int, tuple[int, bytes]] = {}
    for lo, hi in grid.regions(data, container):
        for _run_start, payload, end, record_class in grid._records(data, lo, hi):
            start = payload - grid.E5_HEADER_BYTES
            record_id = struct.unpack_from("<I", data, start + 9)[0]
            if record_id in records:
                return None
            # The measured class table keys records by the low byte of the
            # u16 class field (0x0209 is the loop class 0x09).
            records[record_id] = (record_class & 0xFF, bytes(data[payload:end]))
    return records


def _reference_token(payload: bytes, offset: int) -> tuple[int, int] | None:
    return e5_tokens.compact(payload, offset, mode=e5_tokens.TagMode.E5_PLANAR)


def _references(payload: bytes) -> tuple[list[int], int] | None:
    return e5_tokens.references(payload, mode=e5_tokens.TagMode.E5_PLANAR)


def _parameter_layouts(
    payload: bytes,
) -> tuple[list[int], list[tuple[list[float], list[int]]]] | None:
    """Every length-closing (values, markers) layout of a parameter record."""
    refs = _references(payload)
    if (
        refs is None
        or len(refs[0]) < 2
        or refs[1] >= len(payload)
    ):
        return None
    count_tag = payload[refs[1]]
    # Measured files use both one-byte counts (0x82 and 0x02) and u32
    # counts, with either no trailer or a three-byte trailer. For a small
    # count the leading byte alone is ambiguous, so select only a layout
    # whose exact payload length closes on one of those observed endings.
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
    decoded_layouts = []
    for count, offset in layouts:
        if count != len(refs[0]) or payload[offset + 12 * count :] not in (
            b"",
            b"\x00\x00\x00",
        ):
            continue
        decoded_layouts.append(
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
    return refs[0], decoded_layouts


def _parameter_map(payload: bytes) -> dict[int, float] | None:
    parsed = _parameter_layouts(payload)
    if parsed is None:
        return None
    ref_ids, layouts = parsed
    candidates = [
        values
        for values, markers in layouts
        if all(
            math.isfinite(value) and marker == 1
            for value, marker in zip(values, markers, strict=True)
        )
    ]
    if len(candidates) != 1:
        return None
    # A record may repeat one reference (measured by N-250, #820: 356
    # such records).  The repeated entries are one map entry only when
    # their values are equal; differing values fail closed.
    mapped: dict[int, float] = {}
    for ref_id, value in zip(ref_ids, candidates[0], strict=True):
        if mapped.setdefault(ref_id, value) != value:
            return None
    return mapped


def _parameter_entries(payload: bytes) -> dict[int, tuple[float, int]] | None:
    """Parameter values with their segment markers, for spline forms.

    Multi-segment spline endpoints are recorded per segment: the
    value is the offset inside segment ``marker`` (1-based) and the
    global parameter is the segment's left knot plus the value
    (measured on Jack_Frame e2794/e3608, whose end records carry
    markers 3 and 2 with the last segment's length as the value).
    Layouts are disambiguated fail-closed exactly as in
    ``_parameter_map``, plus bounded values and small markers.
    """
    parsed = _parameter_layouts(payload)
    if parsed is None:
        return None
    ref_ids, layouts = parsed
    candidates = []
    for values, markers in layouts:
        if all(
            math.isfinite(value)
            and abs(value) < UNBOUNDED_PARAMETER
            and 1 <= marker <= 1024
            for value, marker in zip(values, markers, strict=True)
        ):
            candidates.append((values, markers))
    if len(candidates) != 1:
        return None
    values, markers = candidates[0]
    entries: dict[int, tuple[float, int]] = {}
    for ref_id, value, marker in zip(ref_ids, values, markers, strict=True):
        if entries.setdefault(ref_id, (value, marker)) != (value, marker):
            return None
    return entries


_PLANE90_BYTE_AXES = {
    # byte -> (u-axis components, v-axis components) as signed
    # coordinate axes, measured on decoded disc/straight edges.
    46: ((1, 0, 0), (0, 1, 0)),
    53: ((0, 1, 0), (1, 0, 0)),
    29: ((0, 1, 0), (0, 0, 1)),
    43: ((0, 0, 1), (0, 1, 0)),
    51: ((0, 0, 1), (1, 0, 0)),
    30: ((1, 0, 0), (0, 0, 1)),
}


def _plane_basis(payload: bytes) -> tuple[Vec3, Vec3, Vec3] | None:
    if len(payload) == 90 and payload[0] == 0x80:
        # Compact axis-aligned form: origin, one selector byte, the
        # two axis signs, two 1.0 markers, then bounds. The byte
        # selects which coordinate axes (U, V) are, in which order;
        # the signs carry the axis directions.
        selector = _PLANE90_BYTE_AXES.get(payload[25])
        if selector is None:
            return None
        origin = struct.unpack_from("<3d", payload, 1)
        sign_u, sign_v, marker_a, marker_b = struct.unpack_from("<4d", payload, 26)
        if (
            not all(math.isfinite(value) for value in origin)
            or abs(sign_u) != 1.0
            or abs(sign_v) != 1.0
            or marker_a != 1.0
            or marker_b != 1.0
        ):
            return None
        (u_parts, v_parts) = selector
        u_axis = tuple(sign_u * part for part in u_parts)
        v_axis = tuple(sign_v * part for part in v_parts)
        return origin, u_axis, v_axis  # type: ignore[return-value]
    if len(payload) == 98 and payload[0] == 0x80:
        # Partial-axes variant: origin, selector byte, three stored
        # components, then markers/bounds. The byte selects which
        # components are stored and which are implicit zeros or a
        # signed unit axis (fitted on decoded straight edges).
        origin = struct.unpack_from("<3d", payload, 1)
        a, b, c, marker = struct.unpack_from("<4d", payload, 26)
        if not all(math.isfinite(value) for value in (a, b, c)) or marker != 1.0:
            return None
        if payload[25] == 14:
            u_axis, v_axis = (a, 0.0, 0.0), (0.0, b, c)
        elif payload[25] == 21:
            u_axis, v_axis = (0.0, a, 0.0), (b, 0.0, c)
        elif payload[25] == 28:
            u_axis, v_axis = (a, b, 0.0), (0.0, 0.0, c)
        elif payload[25] == 35:
            u_axis, v_axis = (0.0, 0.0, a), (b, c, 0.0)
        elif payload[25] == 42:
            u_axis, v_axis = (a, 0.0, b), (0.0, c, 0.0)
        elif payload[25] == 49:
            u_axis, v_axis = (0.0, a, b), (c, 0.0, 0.0)
        else:
            return None
        if (
            not all(math.isfinite(value) for value in origin)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) == 106 and payload[0] == 0x80:
        # Four stored components with the remaining U/V components
        # implicit zeros (selector bytes 36/9/18 measured on decoded
        # straight edges; other selectors fail closed).
        origin = struct.unpack_from("<3d", payload, 1)
        a, b, c, d, marker_a, marker_b = struct.unpack_from("<6d", payload, 26)
        if marker_a != 1.0 or marker_b != 1.0:
            return None
        if payload[25] == 36:
            u_axis, v_axis = (a, b, 0.0), (c, d, 0.0)
        elif payload[25] == 9:
            if b != 0.0 or c != 0.0 or abs(a) != 1.0 or d != 1.0:
                return None
            u_axis, v_axis = (0.0, a, 0.0), (0.0, 0.0, d)
        elif payload[25] == 18:
            if b != 0.0 or c != 0.0 or abs(a) != 1.0 or d != -1.0:
                return None
            u_axis, v_axis = (a, 0.0, 0.0), (0.0, 0.0, d)
        else:
            return None
        if (
            not all(math.isfinite(value) for value in origin)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) == 114 and payload[0] == 0x80 and payload[25] == 32:
        # Partial-axes variant: U stored in full, V stored in the
        # xy-plane (z implicit 0), then the two 1.0 markers.
        origin = struct.unpack_from("<3d", payload, 1)
        u_axis = struct.unpack_from("<3d", payload, 26)
        v_axis = (*struct.unpack_from("<2d", payload, 50), 0.0)
        markers = struct.unpack_from("<2d", payload, 66)
        if (
            not all(math.isfinite(value) for value in origin)
            or markers != (1.0, 1.0)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) == 122 and payload[0] == 0x80 and payload[25] == 0:
        # Explicit-axes variant: origin, zero byte, U, V, the two
        # 1.0 markers, then trailing writer fields the basis does
        # not consume. Orthonormality is enforced fail-closed.
        origin = struct.unpack_from("<3d", payload, 1)
        axes = struct.unpack_from("<6d", payload, 26)
        u_axis, v_axis = axes[:3], axes[3:]
        markers = struct.unpack_from("<2d", payload, 74)
        values = (*origin, *u_axis, *v_axis)
        if (
            not all(math.isfinite(value) for value in values)
            or markers != (1.0, 1.0)
            or abs(sum(value * value for value in u_axis) - 1.0) > 1e-9
            or abs(sum(value * value for value in v_axis) - 1.0) > 1e-9
            or abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9
        ):
            return None
        return origin, u_axis, v_axis
    if len(payload) != 121 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<15d", payload, 1)
    origin, u_axis, v_axis = values[:3], values[3:6], values[6:9]
    if not all(math.isfinite(value) for value in values):
        return None
    u_norm = sum(value * value for value in u_axis)
    v_norm = sum(value * value for value in v_axis)
    uv_dot = sum(u_axis[i] * v_axis[i] for i in range(3))
    if abs(u_norm - 1.0) > 1e-9 or abs(v_norm - 1.0) > 1e-9 or abs(uv_dot) > 1e-9:
        return None
    return origin, u_axis, v_axis


def _cylinder_basis(
    payload: bytes,
) -> tuple[Vec3, Vec3, Vec3, float, float, float, float, float] | None:
    """Parse a class-0xc9 cylinder surface (129 B / 16 f64, or the
    137 B / 17 f64 writer form with a trailing radius-half slot).

    Layout measured on the hole walls of passing controls: origin,
    U and V orthonormal axes, radius, u/v parameter limits, then
    the two 1.0 markers. Hole walls carry full-turn limits
    (``umax - umin == 2*pi*R``); fillet faces carry trimmed limits
    (a quarter turn on the measured pocket corners), so only the
    full-turn upper bound is enforced.
    """
    if len(payload) not in (129, 137) or payload[0] != 0x80:
        return None
    count = (len(payload) - 1) // 8
    values = struct.unpack_from(f"<{count}d", payload, 1)
    if not all(math.isfinite(value) for value in values):
        return None
    origin, u_axis, v_axis = values[:3], values[3:6], values[6:9]
    radius, u_min, u_max, v_min, v_max = values[9:14]
    if values[14] != 1.0 or values[15] != 1.0:
        return None
    u_norm = sum(value * value for value in u_axis)
    v_norm = sum(value * value for value in v_axis)
    uv_dot = sum(u_axis[i] * v_axis[i] for i in range(3))
    if abs(u_norm - 1.0) > 1e-9 or abs(v_norm - 1.0) > 1e-9 or abs(uv_dot) > 1e-9:
        return None
    if radius <= 0.0 or not u_min < u_max or not v_min < v_max:
        return None
    width = u_max - u_min
    if width > 2.0 * math.pi * radius * (1.0 + 1e-7):
        return None
    return origin, u_axis, v_axis, radius, u_min, u_max, v_min, v_max


def _cylinder_point(
    basis: tuple[Vec3, Vec3, Vec3, float, float, float, float, float],
    u: float,
    v: float,
) -> Vec3 | None:
    origin, u_axis, v_axis, radius, _u_min, _u_max, _v_min, _v_max = basis
    phi = u / radius
    axial = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    cos_phi, sin_phi = math.cos(phi), math.sin(phi)
    point = tuple(
        origin[i] + radius * (cos_phi * u_axis[i] + sin_phi * v_axis[i]) + v * axial[i]
        for i in range(3)
    )
    return point if all(math.isfinite(value) for value in point) else None


def _cone_basis(
    payload: bytes,
) -> (
    tuple[Vec3, Vec3, Vec3, Vec3, float, float, float, float, float, float, float]
    | None
):
    """Parse a class-0xca cone surface (185 B / 23 f64).

    Layout measured on the frustum of the passing control
    `Patin.CATPart` and the drill cones of `HolesWithChecksRules`:
    origin, orthonormal U/V/W axes (W the cone axis), the angle between
    the wall and the plane across the axis, base radius, angle limits
    closing on a full turn, slant-distance limits, the arc-length scale
    (surface u is angle times this scale), then the 1.0/0.0 markers and
    the repeated angle limits.
    """
    if len(payload) != 185 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<23d", payload, 1)
    if not all(math.isfinite(value) for value in values):
        return None
    origin, u_axis, v_axis, w_axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    wall_angle, radius, theta_min, theta_max, v_min, v_max, scale = values[12:19]
    if values[19] != 1.0 or values[20] != 0.0:
        return None
    if values[21] != theta_min or values[22] != theta_max:
        return None
    for axis in (u_axis, v_axis, w_axis):
        if abs(sum(value * value for value in axis) - 1.0) > 1e-9:
            return None
    dots = (
        sum(u_axis[i] * v_axis[i] for i in range(3)),
        sum(u_axis[i] * w_axis[i] for i in range(3)),
        sum(v_axis[i] * w_axis[i] for i in range(3)),
    )
    if any(abs(dot) > 1e-9 for dot in dots):
        return None
    cross = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    if any(abs(cross[i] - w_axis[i]) > 1e-9 for i in range(3)):
        return None
    if not 0.0 < wall_angle < math.pi / 2.0:
        return None
    if radius <= 0.0 or scale <= 0.0 or not theta_min < theta_max or not v_min < v_max:
        return None
    if theta_max - theta_min > 2.0 * math.pi * (1.0 + 1e-7):
        return None
    return (
        origin,
        u_axis,
        v_axis,
        w_axis,
        wall_angle,
        radius,
        scale,
        theta_min,
        theta_max,
        v_min,
        v_max,
    )


def _cone_point(
    basis: tuple[
        Vec3, Vec3, Vec3, Vec3, float, float, float, float, float, float, float
    ],
    u: float,
    v: float,
) -> Vec3 | None:
    origin, u_axis, v_axis, w_axis, wall_angle, radius, scale, *_limits = basis
    theta = u / scale
    if not math.isfinite(theta):
        return None
    ring_radius = radius + v * math.cos(wall_angle)
    axial = v * math.sin(wall_angle)
    cos_theta, sin_theta = math.cos(theta), math.sin(theta)
    point = tuple(
        origin[i]
        + ring_radius * (cos_theta * u_axis[i] + sin_theta * v_axis[i])
        + axial * w_axis[i]
        for i in range(3)
    )
    return point if all(math.isfinite(value) for value in point) else None


def _torus_basis(
    payload: bytes,
) -> tuple[Vec3, Vec3, Vec3, Vec3, float, float] | None:
    """Parse a class-0xcc torus surface (201 B / 25 f64).

    Layout measured by N-251 (``docs/evidence/2026-12-13-n251-torus-0xcc.md``)
    against the paired p-curves of the Dev corpus: centre, orthonormal
    U/V/W axes (W the torus axis, ``W = U x V``), major radius R, minor
    radius r. The remaining eleven words (angle limits, a repeated
    R/r pair and a last word) are not consumed. A degenerate record
    (non-orthonormal frame, a radius that is not positive) fails closed.

    A face reads it through a kind-2 fillet (N-250) or names it itself
    (a cap around the pole, #1197).
    """
    if len(payload) != 201 or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<25d", payload, 1)
    if not all(math.isfinite(value) for value in values):
        return None
    origin, u_axis, v_axis, w_axis = (values[i : i + 3] for i in (0, 3, 6, 9))
    major, minor = values[12], values[13]
    for axis in (u_axis, v_axis, w_axis):
        if abs(sum(value * value for value in axis) - 1.0) > 1e-9:
            return None
    dots = (
        sum(u_axis[i] * v_axis[i] for i in range(3)),
        sum(u_axis[i] * w_axis[i] for i in range(3)),
        sum(v_axis[i] * w_axis[i] for i in range(3)),
    )
    if any(abs(dot) > 1e-9 for dot in dots):
        return None
    cross = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    if any(abs(cross[i] - w_axis[i]) > 1e-9 for i in range(3)):
        return None
    if major <= 0.0 or minor <= 0.0:
        return None
    return origin, u_axis, v_axis, w_axis, major, minor  # type: ignore[return-value]


def _torus_point(
    basis: tuple[Vec3, Vec3, Vec3, Vec3, float, float],
    u: float,
    v: float,
) -> Vec3 | None:
    """Evaluate a decoded torus at surface (u, v).

    Both parameters are arc lengths: ``theta = u / R`` around the axis
    from U toward V, ``phi = v / r`` around the tube from the outward
    radial direction toward W (measured by N-251).
    """
    origin, u_axis, v_axis, w_axis, major, minor = basis
    theta = u / major
    phi = v / minor
    if not math.isfinite(theta) or not math.isfinite(phi):
        return None
    ring = major + minor * math.cos(phi)
    axial = minor * math.sin(phi)
    cos_theta, sin_theta = math.cos(theta), math.sin(theta)
    point = tuple(
        origin[i]
        + ring * (cos_theta * u_axis[i] + sin_theta * v_axis[i])
        + axial * w_axis[i]
        for i in range(3)
    )
    return point if all(math.isfinite(value) for value in point) else None


def _sphere_basis(payload: bytes) -> tuple[Vec3, Vec3, Vec3, Vec3, float] | None:
    """Parse a class-0xcb sphere surface (145 or 153 B / 18 or 19 f64).

    Centre, three axes scaled by the radius (right-handed, W the pole axis)
    and the radius as word 12.  The other words are not consumed.
    """
    if len(payload) not in (145, 153) or payload[0] != 0x80:
        return None
    values = struct.unpack_from("<13d", payload, 1)
    if not all(math.isfinite(value) for value in values):
        return None
    radius = values[12]
    if radius <= 0.0:
        return None
    u_axis, v_axis, w_axis = (
        tuple(value / radius for value in values[i : i + 3]) for i in (3, 6, 9)
    )
    for axis in (u_axis, v_axis, w_axis):
        if abs(sum(value * value for value in axis) - 1.0) > 1e-9:
            return None
    if abs(sum(u_axis[i] * v_axis[i] for i in range(3))) > 1e-9:
        return None
    cross = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    if any(abs(cross[i] - w_axis[i]) > 1e-9 for i in range(3)):
        return None
    return values[:3], u_axis, v_axis, w_axis, radius  # type: ignore[return-value]


def _sphere_point(
    basis: tuple[Vec3, Vec3, Vec3, Vec3, float],
    u: float,
    v: float,
) -> Vec3 | None:
    """Evaluate a decoded sphere at surface (u, v).

    Both parameters are arc lengths: ``theta = u / R`` around W from U
    toward V, ``phi = v / R`` from the U/V plane toward W.
    """
    origin, u_axis, v_axis, w_axis, radius = basis
    theta, phi = u / radius, v / radius
    if not math.isfinite(theta) or not math.isfinite(phi):
        return None
    ring, axial = radius * math.cos(phi), radius * math.sin(phi)
    cos_theta, sin_theta = math.cos(theta), math.sin(theta)
    point = tuple(
        origin[i]
        + ring * (cos_theta * u_axis[i] + sin_theta * v_axis[i])
        + axial * w_axis[i]
        for i in range(3)
    )
    return point if all(math.isfinite(value) for value in point) else None


def _plane_point(payload: bytes, u: float, v: float) -> Vec3 | None:
    basis = _plane_basis(payload)
    if basis is None:
        return None
    origin, u_axis, v_axis = basis
    point = tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3))
    return point if all(math.isfinite(value) for value in point) else None


def _pcurve96_coeffs(
    payload: bytes,
) -> tuple[float, float, float, float, float, float, tuple[float, ...]] | None:
    """Linear coefficients of a class-0x96 form, or None if unmeasured.

    Two writer forms: the 64-byte remainder carries a sentinel and a
    1.0 marker around the coefficients; the 48-byte form carries only
    (u0, v0, du, dv, native_start, native_end).
    """
    refs = _references(payload)
    if refs is None:
        return None
    remainder = len(payload) - refs[1]
    if remainder == 64:
        u0, v0, sentinel, du, dv, native_start, native_end, marker = struct.unpack_from(
            "<8d", payload, refs[1]
        )
        values = (u0, v0, sentinel, du, dv, native_start, native_end, marker)
        if sentinel > -1e250 or marker != 1.0:
            return None
    elif remainder == 48:
        u0, v0, du, dv, native_start, native_end = struct.unpack_from(
            "<6d", payload, refs[1]
        )
        values = (u0, v0, du, dv, native_start, native_end)
    else:
        return None
    return u0, v0, du, dv, native_start, native_end, values


def _arc97_cylinder_parameters(
    records: dict[int, tuple[int, bytes]],
    arc_id: int,
    candidate_id: int,
    candidate_surface_id: int,
    start_s: float,
    end_s: float,
) -> tuple[float, float] | None:
    """Convert 0x97 arc-length values to a paired cylinder p-curve's t.

    Measured law (direct-keyed cylinder rims across the corpus): a
    0x97 record carries the circle centre in its plane's (U, V)
    coordinates, the radius, and native arc-length limits; a point at
    arc length s sits at angle s/R from the plane U axis, rotating
    toward V. The same point on the paired cylinder sits at surface
    u = R*(phi0 + sign*s/R_arc), where phi0 is the plane U axis
    expressed in the cylinder frame and sign is +1 when the plane
    normal agrees with the cylinder axis. u is normalised into the
    surface range by whole turns, then t = (u - u0)/du for the
    candidate form. The centre must lie on the cylinder axis and the
    radii must agree (writer rounding only); anything else fails
    closed and the legacy raw attempt remains as fallback.
    """
    arc_record = records.get(arc_id)
    candidate_record = records.get(candidate_id)
    surface_record = records.get(candidate_surface_id)
    if arc_record is None or candidate_record is None or surface_record is None:
        return None
    if arc_record[0] != ARC_PCURVE or candidate_record[0] != PCURVE:
        return None
    if (
        not math.isfinite(start_s)
        or not math.isfinite(end_s)
        or start_s == end_s
        or abs(start_s) >= UNBOUNDED_PARAMETER
        or abs(end_s) >= UNBOUNDED_PARAMETER
    ):
        return None
    arc_refs = _references(arc_record[1])
    if arc_refs is None or len(arc_refs[0]) != 1:
        return None
    plane_record = records.get(arc_refs[0][0])
    if plane_record is None or plane_record[0] != PLANE:
        return None
    plane_basis = _plane_basis(plane_record[1])
    cylinder_basis = _cylinder_basis(surface_record[1])
    coeffs = _pcurve96_coeffs(candidate_record[1])
    if plane_basis is None or cylinder_basis is None or coeffs is None:
        return None
    remainder = len(arc_record[1]) - arc_refs[1]
    if remainder == 56:
        values = struct.unpack_from("<7d", arc_record[1], arc_refs[1])
    elif remainder == 64:
        values = struct.unpack_from("<8d", arc_record[1], arc_refs[1])
    else:
        return None
    centre_u, centre_v, _unused, arc_radius, s_min, s_max, marker = values[:7]
    if (
        not all(math.isfinite(value) for value in values)
        or arc_radius <= 0.0
        or s_min >= s_max
        or abs(s_min) >= UNBOUNDED_PARAMETER
        or abs(s_max) >= UNBOUNDED_PARAMETER
        or abs(marker - 1.0) > 1e-9
    ):
        return None
    plane_origin, plane_u, plane_v = plane_basis
    cyl_origin, cyl_u, cyl_v, radius, u_min, _u_max, _v_min, _v_max = cylinder_basis
    if abs(arc_radius - radius) > 1e-6 * max(1.0, radius):
        return None
    centre = tuple(
        plane_origin[i] + centre_u * plane_u[i] + centre_v * plane_v[i]
        for i in range(3)
    )
    relative = tuple(centre[i] - cyl_origin[i] for i in range(3))
    radial = math.hypot(
        sum(relative[i] * cyl_u[i] for i in range(3)),
        sum(relative[i] * cyl_v[i] for i in range(3)),
    )
    if radial > 1e-6 * max(1.0, radius, math.hypot(centre_u, centre_v)):
        return None
    axial = (
        cyl_u[1] * cyl_v[2] - cyl_u[2] * cyl_v[1],
        cyl_u[2] * cyl_v[0] - cyl_u[0] * cyl_v[2],
        cyl_u[0] * cyl_v[1] - cyl_u[1] * cyl_v[0],
    )
    plane_normal = (
        plane_u[1] * plane_v[2] - plane_u[2] * plane_v[1],
        plane_u[2] * plane_v[0] - plane_u[0] * plane_v[2],
        plane_u[0] * plane_v[1] - plane_u[1] * plane_v[0],
    )
    if (
        abs(sum(plane_u[i] * axial[i] for i in range(3))) > 1e-6
        or abs(sum(plane_v[i] * axial[i] for i in range(3))) > 1e-6
    ):
        return None
    sign_dot = sum(plane_normal[i] * axial[i] for i in range(3))
    if abs(abs(sign_dot) - 1.0) > 1e-6:
        return None
    direction = 1.0 if sign_dot > 0.0 else -1.0
    phi0 = math.atan2(
        sum(plane_u[i] * cyl_v[i] for i in range(3)),
        sum(plane_u[i] * cyl_u[i] for i in range(3)),
    )
    u_start = radius * (phi0 + direction * start_s / arc_radius)
    u_end = radius * (phi0 + direction * end_s / arc_radius)
    period = 2.0 * math.pi * radius
    # The 1e-9 nudge keeps a segment starting a rounding-error below
    # a whole-turn boundary from being shifted by an extra turn.
    shift = -math.floor((min(u_start, u_end) - u_min) / period + 1e-9) * period
    u_start += shift
    u_end += shift
    u0, _v0, du, _dv, _native_start, _native_end, _values = coeffs
    if du == 0.0 or not math.isfinite(du):
        return None
    t_start = (u_start - u0) / du
    t_end = (u_end - u0) / du
    if (
        t_start == t_end
        or not math.isfinite(t_start)
        or not math.isfinite(t_end)
        or abs(t_start) >= UNBOUNDED_PARAMETER
        or abs(t_end) >= UNBOUNDED_PARAMETER
    ):
        return None
    return (t_start, t_end) if t_start < t_end else (t_end, t_start)


def _arc_segments(angle: float) -> int | None:
    """Steps for an arc of ``angle`` radians, ``None`` past ``MAX_FACE_VERTICES``."""
    steps = angle / _ARC_STEP_RAD - 1e-9
    if not steps <= MAX_FACE_VERTICES:
        return None
    return max(1, math.ceil(steps))


def _pcurve96_points(
    payload: bytes,
    surface_id: int,
    surface_record: tuple[int, bytes],
    start_parameter: float,
    end_parameter: float,
    records: dict[int, tuple[int, bytes]] | None = None,
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """Evaluate one class-0x96 p-curve between its parameter records.

    Endpoints come from the edge-use parameter values, not the
    p-curve's native extent (the axial hole-wall edges measure the
    difference: parameters \u00b110 against a \u00b110.31 extent). A
    cylinder arc is subdivided at \u226415\u00b0 steps so the rim points
    are shared with the adjacent planar faces' hole loops.
    """
    refs = _references(payload)
    if refs is None or refs[0] != [surface_id]:
        return None
    coeffs = _pcurve96_coeffs(payload)
    if coeffs is None:
        return None
    u0, v0, du, dv, native_start, native_end, values = coeffs
    if (
        not all(math.isfinite(value) for value in values)
        or native_start >= native_end
        or abs(native_start) >= UNBOUNDED_PARAMETER
        or abs(native_end) >= UNBOUNDED_PARAMETER
        or not math.isfinite(start_parameter)
        or not math.isfinite(end_parameter)
        or abs(start_parameter) >= UNBOUNDED_PARAMETER
        or abs(end_parameter) >= UNBOUNDED_PARAMETER
        or start_parameter >= end_parameter
    ):
        return None
    if surface_record[0] == PLANE:
        basis = _plane_basis(surface_record[1])
        if basis is None:
            return None
        origin, u_axis, v_axis = basis
        points = []
        for parameter in (start_parameter, end_parameter):
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3))
            if not all(math.isfinite(value) for value in point):
                return None
            points.append(point)
        return tuple(points), ()
    if surface_record[0] == CYLINDER:
        basis = _cylinder_basis(surface_record[1])
        if basis is None:
            return None
        radius = basis[3]
        delta_phi = abs(du * (end_parameter - start_parameter)) / radius
        segments = _arc_segments(delta_phi)
        if segments is None:
            return None
        points: list[Vec3] = []
        uv_points: list[Vec2] = []
        for index in range(segments + 1):
            parameter = start_parameter + (end_parameter - start_parameter) * (
                index / segments
            )
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = _cylinder_point(basis, u, v)
            if point is None:
                return None
            points.append(point)
            uv_points.append((u, v))
        return tuple(points), tuple(uv_points)
    if surface_record[0] == CONE:
        basis = _cone_basis(surface_record[1])
        if basis is None:
            return None
        scale = basis[6]
        delta_theta = abs(du * (end_parameter - start_parameter)) / scale
        segments = _arc_segments(delta_theta)
        if segments is None:
            return None
        points: list[Vec3] = []
        uv_points: list[Vec2] = []
        for index in range(segments + 1):
            parameter = start_parameter + (end_parameter - start_parameter) * (
                index / segments
            )
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = _cone_point(basis, u, v)
            if point is None:
                return None
            points.append(point)
            uv_points.append((u, v))
        return tuple(points), tuple(uv_points)
    if surface_record[0] in (TORUS, SPHERE):
        if surface_record[0] == TORUS:
            basis, locate = _torus_basis(surface_record[1]), _torus_point
        else:
            basis, locate = _sphere_basis(surface_record[1]), _sphere_point
        if basis is None:
            return None
        # A sphere is the torus with one radius for both angles.
        major, minor = basis[4], basis[-1]
        delta_theta = abs(du * (end_parameter - start_parameter)) / major
        delta_phi = abs(dv * (end_parameter - start_parameter)) / minor
        segments = _arc_segments(max(delta_theta, delta_phi))
        if segments is None:
            return None
        points = []
        uv_points = []
        for index in range(segments + 1):
            parameter = start_parameter + (end_parameter - start_parameter) * (
                index / segments
            )
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = locate(basis, u, v)
            if point is None:
                return None
            points.append(point)
            uv_points.append((u, v))
        return tuple(points), tuple(uv_points)
    if surface_record[0] == EXTRUSION:
        if records is None:
            return None
        basis = _d2_basis(records, surface_id)
        if basis is None:
            return None
        scale = basis[4][5]
        delta_theta = abs(du * (end_parameter - start_parameter)) / scale
        segments = _arc_segments(delta_theta)
        if segments is None:
            return None
        points: list[Vec3] = []
        uv_points: list[Vec2] = []
        for index in range(segments + 1):
            parameter = start_parameter + (end_parameter - start_parameter) * (
                index / segments
            )
            u, v = u0 + du * parameter, v0 + dv * parameter
            point = _d2_point(basis, u, v)
            if point is None:
                return None
            points.append(point)
            uv_points.append((u, v))
        return tuple(points), tuple(uv_points)
    return None


#: Centre (u, v), semi-axes, tilt, parameter scale and native range.
_Ellipse = tuple[float, float, float, float, float, float, float, float]


def _ellipse98(payload: bytes) -> _Ellipse | None:
    """Parse a class-0x98 ellipse p-curve.

    Measured layout (ContouringInstance and RAIL records): centre
    (cx, cy) in surface parameters, the (1, 1) u32 pair, semi-axes
    a/b, the tilt of the first axis from u, the native range
    (start, end), and the 1.0 marker; an 8-byte writer trailer may
    follow the marker. The angle at parameter t is t/scale from the
    first axis, and scale is hypot(a, b): a whole ellipse ends at
    2*pi*scale to writer rounding.
    """
    refs = _references(payload)
    if refs is None or len(refs[0]) != 1:
        return None
    remainder = payload[refs[1] :]
    if len(remainder) not in (72, 80):
        return None
    centre_u, centre_v = struct.unpack_from("<2d", remainder, 0)
    if struct.unpack_from("<2I", remainder, 16) != (1, 1):
        return None
    semi_a, semi_b = struct.unpack_from("<2d", remainder, 24)
    tilt, start, end, marker = struct.unpack_from("<4d", remainder, 40)
    if (
        not all(
            math.isfinite(value)
            for value in (centre_u, centre_v, semi_a, semi_b, tilt, start, end)
        )
        or semi_a <= 0.0
        or semi_b <= 0.0
        or not 0.0 <= start < end
        or marker != 1.0
    ):
        return None
    scale = math.hypot(semi_a, semi_b)
    if end > 2.0 * math.pi * scale * (1.0 + 1e-6):
        return None
    return centre_u, centre_v, semi_a, semi_b, tilt, scale, start, end


def _ellipse98_uv(ellipse: _Ellipse, parameter: float) -> Vec2:
    """The (u, v) point of a decoded class-0x98 ellipse."""
    centre_u, centre_v, semi_a, semi_b, tilt, scale, _start, _end = ellipse
    angle = parameter / scale
    along, across = semi_a * math.cos(angle), semi_b * math.sin(angle)
    cos_tilt, sin_tilt = math.cos(tilt), math.sin(tilt)
    return (
        centre_u + along * cos_tilt - across * sin_tilt,
        centre_v + along * sin_tilt + across * cos_tilt,
    )


def _ellipse98_points(
    payload: bytes,
    surface_id: int,
    surface_record: tuple[int, bytes],
    start_parameter: float,
    end_parameter: float,
    records: dict[int, tuple[int, bytes]] | None = None,
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """Evaluate a class-0x98 ellipse p-curve on its plane surface."""
    refs = _references(payload)
    if refs is None or refs[0] != [surface_id] or surface_record[0] != PLANE:
        return None
    ellipse = _ellipse98(payload)
    basis = _plane_basis(surface_record[1])
    if ellipse is None or basis is None:
        return None
    if (
        not math.isfinite(start_parameter)
        or not math.isfinite(end_parameter)
        or abs(start_parameter) >= UNBOUNDED_PARAMETER
        or abs(end_parameter) >= UNBOUNDED_PARAMETER
        or start_parameter >= end_parameter
    ):
        return None
    scale = ellipse[5]
    segments = _arc_segments((end_parameter - start_parameter) / scale)
    if segments is None:
        return None
    origin, u_axis, v_axis = basis
    points: list[Vec3] = []
    for index in range(segments + 1):
        parameter = start_parameter + (end_parameter - start_parameter) * (
            index / segments
        )
        u, v = _ellipse98_uv(ellipse, parameter)
        point = tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3))
        if not all(math.isfinite(value) for value in point):
            return None
        points.append(point)
    return tuple(points), ()


def _d2_basis(
    records: dict[int, tuple[int, bytes]], surface_id: int
) -> (
    tuple[
        Vec3,
        float,
        float,
        float,
        _Ellipse,
        tuple[Vec3, Vec3, Vec3],
    ]
    | None
):
    """Parse a class-0xd2 extruded surface with an ellipse profile.

    Measured layout (ContouringInstance): an 80-byte remainder with
    the unit extrusion direction, (vmin, vmax, 1.0), (0, 0, umax)
    and the (1, 1) tail pair, referencing one class-0xc0 curve whose
    single p-curve is a class-0x98 ellipse on a plane. The surface
    point is profile(u) + v * direction; any other profile kind or
    tail fails closed.
    """
    record = records.get(surface_id)
    if record is None or record[0] != EXTRUSION:
        return None
    refs = _references(record[1])
    if refs is None or len(refs[0]) != 1:
        return None
    remainder = record[1][refs[1] :]
    if len(remainder) != 80:
        return None
    direction = struct.unpack_from("<3d", remainder, 0)
    v_min, v_max, v_marker = struct.unpack_from("<3d", remainder, 24)
    u_zero_a, u_zero_b, u_max = struct.unpack_from("<3d", remainder, 48)
    if (
        not all(math.isfinite(value) for value in (*direction, v_min, v_max, u_max))
        or abs(sum(value * value for value in direction) - 1.0) > 1e-9
        or v_marker != 1.0
        or not v_min < v_max
        or u_zero_a != 0.0
        or u_zero_b != 0.0
        or u_max <= 0.0
        or struct.unpack_from("<2I", remainder, 72) != (1, 1)
    ):
        return None
    curve_record = records.get(refs[0][0])
    if curve_record is None or curve_record[0] != CURVE:
        return None
    curve_refs = _references(curve_record[1])
    if curve_refs is None or len(curve_refs[0]) != 1:
        return None
    profile_record = records.get(curve_refs[0][0])
    if profile_record is None or profile_record[0] != ELLIPSE_PCURVE:
        return None
    ellipse = _ellipse98(profile_record[1])
    profile_refs = _references(profile_record[1])
    if ellipse is None or profile_refs is None or len(profile_refs[0]) != 1:
        return None
    plane_record = records.get(profile_refs[0][0])
    if plane_record is None or plane_record[0] != PLANE:
        return None
    plane_basis = _plane_basis(plane_record[1])
    if plane_basis is None:
        return None
    return direction, v_min, v_max, u_max, ellipse, plane_basis


def _d2_point(
    basis: tuple[
        Vec3,
        float,
        float,
        float,
        _Ellipse,
        tuple[Vec3, Vec3, Vec3],
    ],
    u: float,
    v: float,
) -> Vec3 | None:
    direction, _v_min, _v_max, _u_max, ellipse, plane_basis = basis
    origin, u_axis, v_axis = plane_basis
    profile_u, profile_v = _ellipse98_uv(ellipse, u)
    point = tuple(
        origin[i] + profile_u * u_axis[i] + profile_v * v_axis[i] + v * direction[i]
        for i in range(3)
    )
    return point if all(math.isfinite(value) for value in point) else None


def _surface_uv_point(
    surface_record: tuple[int, bytes],
    u: float,
    v: float,
    records: dict[int, tuple[int, bytes]] | None = None,
    surface_id: int | None = None,
) -> tuple[Vec3, Vec2 | None] | None:
    """Evaluate one surface at (u, v); the uv rides along on curved faces."""
    if surface_record[0] == PLANE:
        point = _plane_point(surface_record[1], u, v)
        return (point, None) if point is not None else None
    if surface_record[0] == CYLINDER:
        basis = _cylinder_basis(surface_record[1])
        if basis is None:
            return None
        point = _cylinder_point(basis, u, v)
        return (point, (u, v)) if point is not None else None
    if surface_record[0] == CONE:
        basis = _cone_basis(surface_record[1])
        if basis is None:
            return None
        point = _cone_point(basis, u, v)
        return (point, (u, v)) if point is not None else None
    if surface_record[0] == TORUS:
        basis = _torus_basis(surface_record[1])
        if basis is None:
            return None
        point = _torus_point(basis, u, v)
        return (point, (u, v)) if point is not None else None
    if surface_record[0] == SPHERE:
        basis = _sphere_basis(surface_record[1])
        if basis is None:
            return None
        point = _sphere_point(basis, u, v)
        return (point, (u, v)) if point is not None else None
    if surface_record[0] == EXTRUSION:
        if records is None or surface_id is None:
            return None
        basis = _d2_basis(records, surface_id)
        if basis is None:
            return None
        point = _d2_point(basis, u, v)
        return (point, (u, v)) if point is not None else None
    return None


def _spline_a0_range(payload: bytes) -> tuple[float, float]:
    """The native range of a class-0xa0 spline: the last two words."""
    return struct.unpack_from("<2d", payload, len(payload) - 16)


def _spline_a0(
    payload: bytes,
) -> (
    tuple[
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
        tuple[float, ...],
    ]
    | None
):
    """Parse a class-0xa0 spline p-curve (quintic Hermite in (u, v)).

    Measured layout (Jack_Frame, cross-validated between paired
    cylinder forms to ~6e-6 and corpus-wide over the Dev records):
    a seven-u32 header (5, 0, 0, n, 0, 0, 0), n-1 interior knots,
    the multiplicity section (6, 3, ..., 3, 6, n), then grouped f64
    arrays u, v, du/dt, dv/dt at the knots, a u16=1 flag, the second
    derivatives d2u/dt2, d2v/dt2, and a trailer with the native range,
    (0.0, T) or a trimmed part of it. The curve is the quintic Hermite
    spline matching values, first and second derivatives at every knot;
    any structural deviation fails closed.
    """
    refs = _references(payload)
    if refs is None or len(refs[0]) != 1:
        return None
    remainder = payload[refs[1] :]
    if len(remainder) < 42:
        return None
    head = struct.unpack_from("<7I", remainder, 0)
    span_count = head[3]
    if (
        head != (5, 0, 0, span_count, 0, 0, 0)
        or span_count < 2
        or len(remainder) != 42 + 60 * span_count
    ):
        return None
    knots = (0.0,) + struct.unpack_from(f"<{span_count - 1}d", remainder, 28)
    if not all(
        math.isfinite(value) and 0.0 < value < UNBOUNDED_PARAMETER
        for value in knots[1:]
    ) or any(knots[index] >= knots[index + 1] for index in range(len(knots) - 1)):
        return None
    multiplicities = struct.unpack_from(
        f"<{span_count + 1}I", remainder, 28 + 8 * (span_count - 1)
    )
    if multiplicities != (6,) + (3,) * (span_count - 2) + (6, span_count):
        return None
    start = 24 + 12 * span_count
    values = struct.unpack_from(f"<{4 * span_count}d", remainder, start)
    tail = start + 32 * span_count
    if struct.unpack_from("<H", remainder, tail)[0] != 1:
        return None
    accelerations = struct.unpack_from(f"<{2 * span_count}d", remainder, tail + 2)
    native_start, native_end = _spline_a0_range(payload)
    if not 0.0 <= native_start < native_end <= knots[-1] or not all(
        math.isfinite(value) for value in (*values, *accelerations)
    ):
        return None
    return (
        knots,
        values[:span_count],
        values[span_count : 2 * span_count],
        values[2 * span_count : 3 * span_count],
        values[3 * span_count :],
        accelerations[:span_count],
        accelerations[span_count:],
    )


def _quintic_coeffs(
    p0: float, p1: float, m0: float, m1: float, a0: float, a1: float, h: float
) -> tuple[float, float, float, float, float, float]:
    """Quintic in s=(t-t0)/h matching values/derivatives at both ends."""
    c0 = p0
    c1 = h * m0
    c2 = h * h * a0 / 2.0
    r0 = p1 - c0 - c1 - c2
    r1 = h * m1 - c1 - 2.0 * c2
    r2 = h * h * a1 - 2.0 * c2
    s1 = r1 - 3.0 * r0
    s2 = r2 - 6.0 * r0
    c5 = (s2 - 6.0 * s1) / 2.0
    c4 = s1 - 2.0 * c5
    c3 = r0 - c4 - c5
    return c0, c1, c2, c3, c4, c5


def _spline_a0_points(
    payload: bytes,
    surface_id: int,
    surface_record: tuple[int, bytes],
    start_parameter: float,
    end_parameter: float,
    records: dict[int, tuple[int, bytes]] | None = None,
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """Evaluate a class-0xa0 spline p-curve between parameter values.

    Sampling subdivides each knot segment by its t-extent only, so
    the paired form on the adjacent face (same knots and parameter
    range, different surface) produces the identical point count.
    """
    refs = _references(payload)
    if refs is None or refs[0] != [surface_id]:
        return None
    parsed = _spline_a0(payload)
    if parsed is None:
        return None
    knots, us, vs, dus, dvs, acc_u, acc_v = parsed
    if (
        not math.isfinite(start_parameter)
        or not math.isfinite(end_parameter)
        or abs(start_parameter) >= UNBOUNDED_PARAMETER
        or abs(end_parameter) >= UNBOUNDED_PARAMETER
        or start_parameter >= end_parameter
    ):
        return None
    tolerance = 1e-9 * max(1.0, knots[-1])
    if start_parameter < knots[0] - tolerance or end_parameter > knots[-1] + tolerance:
        return None
    start_parameter = max(start_parameter, knots[0])
    end_parameter = min(end_parameter, knots[-1])
    # The t step adapts to the parameter range so long splines
    # (measured T=138 on the contouring ellipse rim) stay near 128
    # segments instead of one point per 0.35 t-units; the count is a
    # function of the shared knots/range only, keeping paired forms
    # point-identical.
    t_step = max(0.35, (end_parameter - start_parameter) / 128.0)
    parameters: list[float] = []
    for index in range(len(knots) - 1):
        seg_start = max(start_parameter, knots[index])
        seg_end = min(end_parameter, knots[index + 1])
        if seg_end <= seg_start:
            continue
        subdivisions = max(1, math.ceil((seg_end - seg_start) / t_step))
        first = 1 if parameters else 0
        for step in range(first, subdivisions + 1):
            parameters.append(seg_start + (seg_end - seg_start) * (step / subdivisions))
    if not parameters or len(parameters) > MAX_FACE_VERTICES:
        return None
    points: list[Vec3] = []
    uv_points: list[Vec2] = []
    for parameter in parameters:
        index = min(max(bisect.bisect_right(knots, parameter) - 1, 0), len(knots) - 2)
        h = knots[index + 1] - knots[index]
        fraction = (parameter - knots[index]) / h
        u_coeffs = _quintic_coeffs(
            us[index],
            us[index + 1],
            dus[index],
            dus[index + 1],
            acc_u[index],
            acc_u[index + 1],
            h,
        )
        v_coeffs = _quintic_coeffs(
            vs[index],
            vs[index + 1],
            dvs[index],
            dvs[index + 1],
            acc_v[index],
            acc_v[index + 1],
            h,
        )
        u = u_coeffs[5]
        for coeff in reversed(u_coeffs[:-1]):
            u = u * fraction + coeff
        v = v_coeffs[5]
        for coeff in reversed(v_coeffs[:-1]):
            v = v * fraction + coeff
        evaluated = _surface_uv_point(surface_record, u, v, records, surface_id)
        if evaluated is None:
            return None
        point, uv = evaluated
        points.append(point)
        if uv is not None:
            uv_points.append(uv)
    return tuple(points), tuple(uv_points)


#: Marks of a ratio of cosine groups: ``u16 3, u16 2`` before the numerator
#: and ``u16 2`` before the denominator.
_RATIO_HEAD = b"\x03\x00\x02\x00"
_RATIO_SPLIT = b"\x02\x00"
_RATIO_BYTES = 70


def _cosine_ratio(
    remainder: bytes, offset: int
) -> tuple[float, float, float, float, float, float] | None:
    """``(amplitude, phase, offset, den_amplitude, den_phase, den_offset,``
    ``wave)`` of one ratio, without a pole; the wave is returned last."""
    if (
        remainder[offset : offset + 4] != _RATIO_HEAD
        or remainder[offset + 36 : offset + 38] != _RATIO_SPLIT
    ):
        return None
    num = struct.unpack_from("<4d", remainder, offset + 4)
    den = struct.unpack_from("<4d", remainder, offset + 38)
    if (
        not all(math.isfinite(value) for value in (*num, *den))
        or num[2] <= 0.0
        or num[2] != den[2]
        or not abs(den[0]) < abs(den[3])
    ):
        return None
    return num[0], num[1], num[3], den[0], den[1], den[3], num[2]


def _ratio_at(ratio: tuple[float, ...], parameter: float) -> float:
    amplitude, phase, offset, den_amplitude, den_phase, den_offset, wave = ratio
    angle = wave * parameter
    return (amplitude * math.cos(angle - phase) + offset) / (
        den_amplitude * math.cos(angle - den_phase) + den_offset
    )


def _conic_9b_points(
    payload: bytes,
    surface_id: int,
    surface_record: tuple[int, bytes],
    start_parameter: float,
    end_parameter: float,
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """A class-0x9b rim between a plane and a cone.

    The curve is a conic, so each coordinate is a ratio of two cosine
    groups. On the cone u is the parameter and only v is a ratio; on the
    plane both are. Measured on ``fou``: the two forms of each rim give
    the same points within 2e-14 mm.
    """
    refs = _references(payload)
    if refs is None or refs[0] != [surface_id]:
        return None
    remainder = payload[refs[1] :]
    if (
        not math.isfinite(start_parameter)
        or not math.isfinite(end_parameter)
        or not -UNBOUNDED_PARAMETER < start_parameter < end_parameter
        or not end_parameter < UNBOUNDED_PARAMETER
        or len(remainder) < 32
    ):
        return None
    head = struct.unpack_from("<4d", remainder, 0)
    if not all(math.isfinite(value) for value in head):
        return None
    # The first pair of the header is the range of this rim.
    slack = 1e-9 * max(1.0, abs(head[0]), abs(head[1]))
    if start_parameter < head[0] - slack or end_parameter > head[1] + slack:
        return None
    if surface_record[0] == CONE:
        fixed = b"\x01\x00\x01\x00" + b"\x00" * 16 + b"\xf0\x3f"
        basis = _cone_basis(surface_record[1])
        if len(remainder) != 54 + _RATIO_BYTES or remainder[32:54] != fixed:
            return None
        v_ratio = _cosine_ratio(remainder, 54)
        if (
            basis is None
            or v_ratio is None
            or abs(v_ratio[6] - 1.0 / basis[6]) > 1e-9 * v_ratio[6]
        ):
            return None
        u_ratio = None
    elif surface_record[0] == PLANE:
        if len(remainder) != 32 + 2 * _RATIO_BYTES:
            return None
        u_ratio = _cosine_ratio(remainder, 32)
        v_ratio = _cosine_ratio(remainder, 32 + _RATIO_BYTES)
        if u_ratio is None or v_ratio is None or u_ratio[6] != v_ratio[6]:
            return None
    else:
        return None
    segments = _arc_segments(v_ratio[6] * (end_parameter - start_parameter))
    if segments is None:
        return None
    points: list[Vec3] = []
    uv_points: list[Vec2] = []
    for step in range(segments + 1):
        parameter = start_parameter + (end_parameter - start_parameter) * (
            step / segments
        )
        u = parameter if u_ratio is None else _ratio_at(u_ratio, parameter)
        evaluated = _surface_uv_point(surface_record, u, _ratio_at(v_ratio, parameter))
        if evaluated is None:
            return None
        point, uv = evaluated
        points.append(point)
        if uv is not None:
            uv_points.append(uv)
    return tuple(points), tuple(uv_points)


def _cosine_9b_points(
    payload: bytes,
    surface_id: int,
    surface_record: tuple[int, bytes],
    start_parameter: float,
    end_parameter: float,
    records: dict[int, tuple[int, bytes]] | None = None,
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """Evaluate a class-0x9b cosine p-curve (plane/cylinder rims).

    Measured on Jack_Frame: the parameter is the cylinder's u. On
    the cylinder the v coordinate is one cosine group
    ``A*cos(k*t - phase) + offset`` with ``k == 1/R`` and u == t
    (the leading fixed section), preceded by a shared header whose
    last pair is the cylinder's (umin, umax). On the paired plane
    both coordinates are cosine groups sharing the same k. Paired
    forms reproduce each other to ~1e-14; the fixed cylinder header
    section, group tags, header ordering and k are enforced
    fail-closed.
    """
    refs = _references(payload)
    if refs is None or refs[0] != [surface_id]:
        return None
    remainder = payload[refs[1] :]
    if surface_record[0] == CONE or len(remainder) == 32 + 2 * _RATIO_BYTES:
        return _conic_9b_points(
            payload, surface_id, surface_record, start_parameter, end_parameter
        )
    if (
        not math.isfinite(start_parameter)
        or not math.isfinite(end_parameter)
        or abs(start_parameter) >= UNBOUNDED_PARAMETER
        or abs(end_parameter) >= UNBOUNDED_PARAMETER
        or start_parameter >= end_parameter
        or len(remainder) < 32
    ):
        return None
    head_a, head_b, head_c, head_d = struct.unpack_from("<4d", remainder, 0)
    if (
        not all(math.isfinite(value) for value in (head_a, head_b, head_c, head_d))
        or not head_a < head_b
        or not head_c < head_d
    ):
        return None
    if surface_record[0] == CYLINDER:
        fixed = (
            b"\x01\x00\x01\x00" + b"\x00" * 16 + b"\xf0\x3f" + b"\x00" * 8 + b"\x02\x00"
        )
        if len(remainder) != 96 or remainder[32:64] != fixed:
            return None
        basis = _cylinder_basis(surface_record[1])
        # The header repeats the surface's u range; the writer can round it
        # differently by a few ulp.
        if basis is None or not all(
            math.isclose(head, bound, rel_tol=1e-12, abs_tol=1e-12)
            for head, bound in ((head_c, basis[4]), (head_d, basis[5]))
        ):
            return None
        amplitude, phase, wave_number, offset = struct.unpack_from("<4d", remainder, 64)
        if (
            not all(
                math.isfinite(value)
                for value in (amplitude, phase, wave_number, offset)
            )
            or amplitude < 0.0
            or wave_number <= 0.0
            or abs(wave_number - 1.0 / basis[3]) > 1e-9 * wave_number
        ):
            return None

        def located(parameter: float) -> tuple[float, float]:
            return parameter, amplitude * math.cos(
                wave_number * parameter - phase
            ) + offset

    elif surface_record[0] == PLANE:
        if (
            len(remainder) != 100
            or struct.unpack_from("<H", remainder, 32)[0] != 2
            or struct.unpack_from("<H", remainder, 66)[0] != 2
        ):
            return None
        u_amp, u_phase, u_wave, u_off = struct.unpack_from("<4d", remainder, 34)
        v_amp, v_phase, v_wave, v_off = struct.unpack_from("<4d", remainder, 68)
        if (
            not all(
                math.isfinite(value)
                for value in (
                    u_amp,
                    u_phase,
                    u_wave,
                    u_off,
                    v_amp,
                    v_phase,
                    v_wave,
                    v_off,
                )
            )
            or u_amp < 0.0
            or v_amp < 0.0
            or u_wave <= 0.0
            or u_wave != v_wave
        ):
            return None
        wave_number = u_wave

        def located(parameter: float) -> tuple[float, float]:
            return (
                u_amp * math.cos(u_wave * parameter - u_phase) + u_off,
                v_amp * math.cos(v_wave * parameter - v_phase) + v_off,
            )

    else:
        return None
    segments = _arc_segments(wave_number * (end_parameter - start_parameter))
    if segments is None:
        return None
    points: list[Vec3] = []
    uv_points: list[Vec2] = []
    for step in range(segments + 1):
        parameter = start_parameter + (end_parameter - start_parameter) * (
            step / segments
        )
        u, v = located(parameter)
        evaluated = _surface_uv_point(surface_record, u, v, records, surface_id)
        if evaluated is None:
            return None
        point, uv = evaluated
        points.append(point)
        if uv is not None:
            uv_points.append(uv)
    return tuple(points), tuple(uv_points)


def _decode_face(
    face_id: int, records: dict[int, tuple[int, bytes]]
) -> tuple[int, int, tuple[_Face, ...]] | None:
    """Decode one face's surface (plane, cylinder or cone) and its loops."""
    face_record = records.get(face_id)
    if face_record is None or face_record[0] != FACE:
        return None
    face_refs = _references(face_record[1])
    if (
        face_refs is None
        or len(face_refs[0]) < 2
        or face_record[1][face_refs[1] :] not in _FACE_TAILS
    ):
        return None
    surface_id, loop_ids = face_refs[0][0], face_refs[0][1:]
    surface_record = records.get(surface_id)
    if surface_record is None:
        return None
    if surface_record[0] == FILLET:
        # Kinds 1 to 3 have a measured surface; any other kind fails closed.
        if _fillet_surface(records, surface_id) is None:
            return None
    elif surface_record[0] not in (
        PLANE,
        CYLINDER,
        CONE,
        EXTRUSION,
        TORUS,
        SPHERE,
    ):
        return None
    if surface_record[0] not in (PLANE, CYLINDER) and len(loop_ids) != 1:
        return None

    loops: list[_Face] = []
    for loop_id in loop_ids:
        loop = None
        if _fillet_torus(records, surface_id) is not None:
            loop = _decode_fillet_loop(loop_id, surface_id, records)
        if loop is None:
            loop = _decode_loop(loop_id, surface_id, records)
        if loop is None:
            return None
        loops.append(_Face(face_id=face_id, edges=loop))
    return surface_id, surface_record[0], tuple(loops)


#: The class of ref0 for each measured kind of 0xf1 fillet.
_FILLET_KINDS = {1: CYLINDER, 2: TORUS, 3: SPHERE}


def _fillet_surface(
    records: dict[int, tuple[int, bytes]], surface_id: int
) -> tuple[int, bytes] | None:
    """The ref0 surface of a 0xf1 fillet: cylinder, torus or sphere."""
    surface = records.get(surface_id)
    if surface is None or surface[0] != FILLET:
        return None
    refs = _references(surface[1])
    if refs is None or not refs[0] or len(surface[1]) < refs[1] + 2:
        return None
    kind = struct.unpack_from("<H", surface[1], refs[1])[0]
    base = records.get(refs[0][0])
    if base is None or kind not in _FILLET_KINDS or base[0] != _FILLET_KINDS[kind]:
        return None
    return base


def _fillet_torus(
    records: dict[int, tuple[int, bytes]], surface_id: int
) -> tuple[int, bytes] | None:
    """The ref0 0xcc torus of a kind-2 0xf1 fillet, or None."""
    base = _fillet_surface(records, surface_id)
    return base if base is not None and base[0] == TORUS else None


def _flatten_curve_forms(
    records: dict[int, tuple[int, bytes]], ref_ids: list[int], depth: int = 0
) -> list[int]:
    """Flatten composite-curve references to p-curve candidates.

    The class-0xc1 form lists class-0xc0 sub-curves, each in turn
    listing its p-curve forms (measured on Jack_Branch_3); plain
    forms list p-curves directly and pass through.
    """
    collected: list[int] = []
    for ref_id in ref_ids:
        record = records.get(ref_id)
        if (
            record is not None
            and record[0] in (CURVE, CIRCLE_CURVE, COMPOSITE_CURVE)
            and depth < 3
        ):
            sub_refs = _references(record[1])
            if sub_refs is not None:
                collected.extend(
                    _flatten_curve_forms(records, sub_refs[0], depth + 1)
                )
                continue
        collected.append(ref_id)
    return collected


def _line_intersection(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> tuple[float, float] | None:
    """Intersection of two (u0, v0, du, dv) lines, or None when parallel."""
    u0, v0, du, dv = first
    u1, v1, eu, ev = second
    determinant = du * ev - dv * eu
    if abs(determinant) < 1e-12:
        return None
    delta_u, delta_v = u1 - u0, v1 - v0
    t = (delta_u * ev - delta_v * eu) / determinant
    return u0 + du * t, v0 + dv * t


def _form_point(
    records: dict[int, tuple[int, bytes]], form_id: int, value: float
) -> Vec3 | None:
    """The 3D point of a class-0x96 form at one parameter value."""
    form = records.get(form_id)
    if form is None or form[0] != PCURVE or abs(value) >= UNBOUNDED_PARAMETER:
        return None
    coeffs = _pcurve96_coeffs(form[1])
    refs = _references(form[1])
    if coeffs is None or refs is None or len(refs[0]) != 1:
        return None
    if not all(math.isfinite(word) for word in coeffs[6]):
        return None
    surface = records.get(refs[0][0])
    if surface is not None and surface[0] == FILLET:
        surface = _fillet_surface(records, refs[0][0])
    if surface is None:
        return None
    decoded = _surface_uv_point(
        surface, coeffs[0] + coeffs[2] * value, coeffs[1] + coeffs[3] * value
    )
    return None if decoded is None else decoded[0]


def _is_straight_form(records: dict[int, tuple[int, bytes]], form_id: int) -> bool:
    """True for a class-0x96 line on a plane or a cylinder generator."""
    form = records.get(form_id)
    if form is None or form[0] != PCURVE:
        return False
    coeffs = _pcurve96_coeffs(form[1])
    refs = _references(form[1])
    if coeffs is None or refs is None or len(refs[0]) != 1:
        return False
    surface = records.get(refs[0][0])
    if surface is None:
        return False
    return surface[0] == PLANE or (surface[0] == CYLINDER and coeffs[2] == 0.0)


def _split_keyed_endpoints(
    records: dict[int, tuple[int, bytes]],
    form_ids: list[int],
    start_values: dict[int, float],
    end_values: dict[int, float],
) -> tuple[Vec3, Vec3] | None:
    """Endpoints of a straight edge whose two ends key different forms.

    Measured by N-250 (#820) on Bague-Vissage-Propu edge 0x7e1f: two
    coaxial cylinders share a generator, the start record keys one form
    and the end record the other. Each value stays with its own form.
    Two points are the whole edge only when it is straight, so an edge
    with any curved form is left to the attempts below.
    """
    if any(form_id in start_values and form_id in end_values for form_id in form_ids):
        return None
    if not all(_is_straight_form(records, form_id) for form_id in form_ids):
        return None
    ends = []
    for values in (start_values, end_values):
        points = (
            _form_point(records, form_id, values[form_id])
            for form_id in form_ids
            if form_id in values
        )
        point = next((point for point in points if point is not None), None)
        if point is None:
            return None
        ends.append(point)
    return ends[0], ends[1]


def _vertex_truth(
    records: dict[int, tuple[int, bytes]], vertex_id: int
) -> Vec3 | None:
    """The point of the first 0x96 form that the vertex's parameter records key."""
    vertex = records.get(vertex_id)
    if vertex is None or vertex[0] != 0xFE:
        return None
    refs = _references(vertex[1])
    if refs is None:
        return None
    for ref_id in refs[0]:
        record = records.get(ref_id)
        if record is None or record[0] != 0x0D:
            continue
        vertex_refs = _references(record[1])
        if vertex_refs is None:
            continue
        for parameter_id in vertex_refs[0]:
            parameter = records.get(parameter_id)
            if parameter is None or parameter[0] != PARAMETER:
                continue
            mapped = _parameter_map(parameter[1])
            if not mapped:
                continue
            for form_id, value in mapped.items():
                point = _form_point(records, form_id, value)
                if point is not None:
                    return point
    return None


def _decode_fillet_loop(
    loop_id: int,
    surface_id: int,
    records: dict[int, tuple[int, bytes]],
) -> tuple[_Edge, ...] | None:
    """Decode a kind-2 fillet loop as a rectangle of the ref0 torus.

    The 0x96 boundary lines are axes of the torus parameter plane and the
    loop's 82+6e bounds are the rectangle (N-250: measured on the seven
    kind-2 fillet faces).  A boundary edge reuses the points the sibling
    form's own decode gives, so the shared edge carries the same keys as
    the neighbouring face; when no sibling decodes, the edge is the
    straight segment between its two corners.
    """
    loop_record = records.get(loop_id)
    if loop_record is None or loop_record[0] != LOOP:
        return None
    torus_record = _fillet_torus(records, surface_id)
    if torus_record is None:
        return None
    basis = _torus_basis(torus_record[1])
    if basis is None:
        return None
    loop_refs = _references(loop_record[1])
    if loop_refs is None:
        return None
    edge_refs = list(loop_refs[0])
    if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
        edge_refs = edge_refs[:-1]
    if len(edge_refs) % 2 == 1 or len(edge_refs) < 8:
        return None
    edge_count = len(edge_refs) // 2
    tail_length = len(loop_record[1]) - loop_refs[1]
    bounds = None
    if tail_length == 82 + 6 * edge_count:
        bounds = struct.unpack_from(
            "<4d", loop_record[1], loop_refs[1] + 9 + 6 * edge_count
        )
    elif tail_length != 9 + 6 * edge_count:
        return None
    edge_data = []
    lines = []
    for pcurve_id, edge_id in zip(edge_refs[::2], edge_refs[1::2], strict=True):
        edge = records.get(edge_id)
        if edge is None or edge[0] != EDGE_USE:
            return None
        use_refs = _references(edge[1])
        if (
            use_refs is None
            or len(use_refs[0]) != 5
            or edge[1][use_refs[1] :] not in _EDGE_USE_TAILS
        ):
            return None
        curve_id, v0, v1, _start_id, _end_id = use_refs[0]
        curve = records.get(curve_id)
        if (
            v0 == v1
            or curve is None
            or curve[0] not in (CURVE, CIRCLE_CURVE, COMPOSITE_CURVE)
            or (curve_refs := _references(curve[1])) is None
        ):
            return None
        forms = _flatten_curve_forms(records, curve_refs[0])
        pcurve = records.get(pcurve_id)
        if pcurve_id not in forms or pcurve is None or pcurve[0] != PCURVE:
            return None
        coeffs = _pcurve96_coeffs(pcurve[1])
        pcurve_refs = _references(pcurve[1])
        if (
            coeffs is None
            or pcurve_refs is None
            or pcurve_refs[0] != [surface_id]
            or not all(math.isfinite(value) for value in coeffs[6])
        ):
            return None
        lines.append(coeffs[:4])
        edge_data.append((pcurve_id, edge_id, v0, v1, forms))
    if bounds is None:
        corners = []
        for index in range(len(lines)):
            corner = _line_intersection(lines[index - 1], lines[index])
            if corner is None or not all(math.isfinite(value) for value in corner):
                return None
            corners.append(corner)
        bounds = (
            min(corner[0] for corner in corners),
            min(corner[1] for corner in corners),
            max(corner[0] for corner in corners),
            max(corner[1] for corner in corners),
        )
    u_min, v_min, u_max, v_max = bounds
    if (
        not all(math.isfinite(value) for value in bounds)
        or u_min >= u_max
        or v_min >= v_max
        or u_max - u_min > 2.0 * math.pi * basis[4]
        or v_max - v_min > 2.0 * math.pi * basis[5]
    ):
        return None
    rectangle = [
        (u_min, v_min),
        (u_max, v_min),
        (u_max, v_max),
        (u_min, v_max),
    ]
    corner_points = [_torus_point(basis, u, v) for u, v in rectangle]
    if any(point is None for point in corner_points):
        return None
    unique_vertices = sorted(
        {vertex for _pc, _eu, v0, v1, _forms in edge_data for vertex in (v0, v1)}
    )
    if len(unique_vertices) != 4:
        return None
    # ADR-0007 residual law, owned by the exact-solid gate; deferred
    # because catpart.brep imports catpart.geometry.
    from catpart.brep.exact_solid import _corner_residual_limit

    assigned: dict[int, tuple[float, float]] = {}
    taken: set[int] = set()
    for vertex_id in unique_vertices:
        truth = _vertex_truth(records, vertex_id)
        if truth is None:
            return None
        distances = [math.dist(truth, point) for point in corner_points]
        best = min(range(4), key=lambda index: distances[index])
        if best in taken:
            return None
        if distances[best] > _corner_residual_limit((), truth):
            return None
        taken.add(best)
        assigned[vertex_id] = rectangle[best]
    edges: list[_Edge] = []
    for pcurve_id, edge_id, v0, v1, forms in edge_data:
        sibling = None
        for form_id in forms:
            if form_id == pcurve_id or form_id not in records:
                continue
            form = records[form_id]
            form_refs = _references(form[1])
            if form_refs is None or len(form_refs[0]) != 1:
                continue
            form_surface = records.get(form_refs[0][0])
            if (
                form_surface is None
                or _fillet_torus(records, form_refs[0][0]) is not None
            ):
                # Both sides of a seam of two kind-2 fillets are placed by their
                # own patch rectangle, never by one side's parameter value.
                continue
            decoded = _decode_edge(form_id, edge_id, records)
            if decoded is not None:
                sibling = decoded
                break
        if sibling is not None:
            p0, p1, mid_points = sibling.p0, sibling.p1, sibling.mid_points
        else:
            p0 = _torus_point(basis, *assigned[v0])
            p1 = _torus_point(basis, *assigned[v1])
            mid_points = ()
            if p0 is None or p1 is None:
                return None
        edges.append(
            _Edge(
                v0=v0,
                v1=v1,
                p0=p0,
                p1=p1,
                mid_points=mid_points,
                edge_id=edge_id,
            )
        )
    return tuple(edges)


def _decode_loop(
    loop_id: int,
    surface_id: int,
    records: dict[int, tuple[int, bytes]],
) -> tuple[_Edge, ...] | None:
    loop_record = records.get(loop_id)
    if loop_record is None or loop_record[0] != LOOP:
        return None
    loop_refs = _references(loop_record[1])
    if loop_refs is None:
        return None
    edge_refs = list(loop_refs[0])
    # Two measured writer forms: the newer form appends the surface
    # reference after the edge pairs (9+6e tail); the older form
    # omits it and carries a 7+6e tail (both Jack frames).
    if len(edge_refs) % 2 == 1 and edge_refs[-1] == surface_id:
        edge_refs = edge_refs[:-1]
        tail_bytes = 9
    elif len(edge_refs) % 2 == 0:
        tail_bytes = 7
    else:
        return None
    edge_count = len(edge_refs) // 2
    tail_length = len(loop_record[1]) - loop_refs[1]
    if edge_count < 2:
        return None
    if tail_length != tail_bytes + 6 * edge_count:
        # Measured long loop form on class-0xd2 faces: the standard
        # 9+6e structured tail followed by the loop's trimmed
        # (u, v) bounds and a constant trailer (82+6e total).
        # Accepted only on extrusion surfaces whose bounds are
        # finite, ordered, and inside the surface ranges.
        surface_record = records.get(surface_id)
        if (
            tail_bytes != 9
            or tail_length != 82 + 6 * edge_count
            or surface_record is None
            or surface_record[0] not in (EXTRUSION, FILLET)
        ):
            return None
        tail = loop_record[1][loop_refs[1] :]
        bounds = struct.unpack_from("<4d", tail, 9 + 6 * edge_count)
        if not all(math.isfinite(value) for value in bounds):
            return None
        u_min, v_min, u_max, v_max = bounds
        if not (u_min < u_max and v_min < v_max):
            return None
        if surface_record[0] == EXTRUSION and u_min < 0.0:
            return None
        basis = _d2_basis(records, surface_id)
        if basis is not None:
            _direction, surf_v_min, surf_v_max, surf_u_max, _ellipse, _plane = basis
            scale = max(1.0, surf_u_max, abs(surf_v_min), abs(surf_v_max))
            tolerance = 1e-9 * scale
            if (
                u_max > surf_u_max + tolerance
                or v_min < surf_v_min - tolerance
                or v_max > surf_v_max + tolerance
            ):
                return None

    edges: list[_Edge] = []
    on_fillet = _fillet_surface(records, surface_id) is not None
    for pcurve_id, edge_id in zip(edge_refs[::2], edge_refs[1::2], strict=True):
        if on_fillet:
            pcurve_id = _support_form(records, pcurve_id, edge_id)
        edge = _decode_edge(pcurve_id, edge_id, records)
        if edge is None:
            return None
        edges.append(edge)
    return tuple(edges)


def _support_form(
    records: dict[int, tuple[int, bytes]], pcurve_id: int, edge_id: int
) -> int:
    """The form of a fillet's edge on the face that the fillet leaves from.

    The file stores the edge once per face, and two splines of one edge
    agree only to their own fit. The fillet takes the points of the other
    face, as ``_decode_fillet_loop`` does, so both faces share them. The
    form of the fillet itself is used between two fillets.
    """
    edge = records.get(edge_id)
    refs = None if edge is None else _references(edge[1])
    curve = None if not refs or not refs[0] else records.get(refs[0][0])
    curve_refs = None if curve is None else _references(curve[1])
    if curve_refs is None:
        return pcurve_id
    forms = _flatten_curve_forms(records, curve_refs[0])
    if pcurve_id not in forms:
        return pcurve_id
    for form_id in forms:
        form = records.get(form_id)
        form_refs = None if form is None else _references(form[1])
        if form_refs is None or len(form_refs[0]) != 1:
            continue
        surface = records.get(form_refs[0][0])
        if surface is not None and surface[0] in (PLANE, CYLINDER, CONE):
            return form_id
    return pcurve_id


def _trimmed_range(
    records: dict[int, tuple[int, bytes]],
    form_id: int,
    curve_id: int,
    start_values: dict[int, float],
    end_values: dict[int, float],
) -> tuple[float, float] | None:
    """The range of a 0x96 form whose keyed values do not run upward.

    Two cases, both measured on the vertices of all Dev E5 records: the
    form is keyed at both ends and runs downward along the edge, or one end
    carries the curve's value alone, equal to a native end of the form,
    while the other end carries the same value for the curve and the form.
    A range equal to the native one is left to the native attempt.
    """
    form = records.get(form_id)
    if form is None or form[0] != PCURVE:
        return None
    coeffs = _pcurve96_coeffs(form[1])
    if coeffs is None:
        return None
    native = coeffs[4], coeffs[5]
    start, end = start_values.get(form_id), end_values.get(form_id)
    tolerance = 1e-9 * max(1.0, *(abs(value) for value in native))
    if start is None and end is None:
        return None
    if start is None or end is None:
        keyed, bare = (start_values, end_values)
        if start is None:
            keyed, bare = end_values, start_values
        if len(bare) != 1 or curve_id not in bare:
            return None
        if keyed.get(curve_id) != keyed[form_id]:
            return None
        other = bare[curve_id]
        if all(abs(other - value) > tolerance for value in native):
            return None
        low, high = sorted((keyed[form_id], other))
    elif start > end:
        low, high = end, start
    else:
        return None
    if abs(low - native[0]) <= tolerance and abs(high - native[1]) <= tolerance:
        return None
    return low, high


def _first_points(
    records: dict[int, tuple[int, bytes]],
    attempts: list[tuple[int, float, float]],
    surface_classes: tuple[int, ...],
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """The points of the first attempt whose form lies on one of the classes."""
    points_and_uv = None
    for candidate_id, start_parameter, end_parameter in attempts:
        candidate = records.get(candidate_id)
        if candidate is None or candidate[0] not in (
            PCURVE,
            SPLINE_PCURVE,
            COSINE_PCURVE,
            ELLIPSE_PCURVE,
        ):
            continue
        candidate_refs = _references(candidate[1])
        if candidate_refs is None or len(candidate_refs[0]) != 1:
            continue
        surface_record = records.get(candidate_refs[0][0])
        if surface_record is None:
            continue
        if surface_record[0] == FILLET:
            # N-250: a fillet is its ref0 surface; the p-curve keeps the
            # fillet id as its surface key, the ref0 payload does the maths.
            surface_record = _fillet_surface(records, candidate_refs[0][0])
            if surface_record is None:
                continue
        elif surface_record[0] not in surface_classes:
            continue
        if candidate[0] == PCURVE:
            evaluator = _pcurve96_points
        elif candidate[0] == SPLINE_PCURVE:
            evaluator = _spline_a0_points
        elif candidate[0] == ELLIPSE_PCURVE:
            evaluator = _ellipse98_points
        else:
            evaluator = _cosine_9b_points
        points_and_uv = evaluator(
            candidate[1],
            candidate_refs[0][0],
            surface_record,
            start_parameter,
            end_parameter,
            records,
        )
        if points_and_uv is not None:
            break
    return points_and_uv


def _vertex_trimmed_range(
    records: dict[int, tuple[int, bytes]],
    form_id: int,
    vertices: tuple[int, int],
    values: tuple[dict[int, float], dict[int, float]],
) -> tuple[float, float] | None:
    """The range of a 0x96 form that only one end of the edge keys.

    The other end is the native end that gives the point of its vertex.
    Measured on the cone rims of ``fou``, where that end carries the value
    of a paired form alone, and the whole native range is a half turn.
    """
    form = records.get(form_id)
    if form is None or form[0] != PCURVE:
        return None
    coeffs = _pcurve96_coeffs(form[1])
    keyed = [index for index in (0, 1) if form_id in values[index]]
    if coeffs is None or len(keyed) != 1:
        return None
    native = coeffs[4], coeffs[5]
    value = values[keyed[0]][form_id]
    slack = 1e-9 * max(1.0, *(abs(end) for end in native))
    if not native[0] + slack < value < native[1] - slack:
        return None
    truth = _vertex_truth(records, vertices[1 - keyed[0]])
    if truth is None:
        return None
    found = []
    for end in native:
        point = _form_point(records, form_id, end)
        if point is not None and math.dist(point, truth) <= 1e-7 * max(
            1.0, *(abs(value) for value in truth)
        ):
            found.append(end)
    if len(found) != 1:
        return None
    return min(value, found[0]), max(value, found[0])


def _decode_edge(
    pcurve_id: int,
    edge_id: int,
    records: dict[int, tuple[int, bytes]],
) -> _Edge | None:
    """Decode one edge-use from any p-curve its curve record lists.

    The curve record names one p-curve per adjacent face (a planar
    0x96, a cylinder 0x96, a planar arc 0x97 paired with the cylinder
    0x96, a class-0xa0 quintic spline, or a class-0x9b cosine rim on
    a plane/cylinder pair). Endpoints are evaluated from the first
    listed form whose parameter values the edge-use records carry;
    a lone 0x97 arc has no measured evaluation and fails closed.
    """
    edge_use = records.get(edge_id)
    if edge_use is None or edge_use[0] != EDGE_USE:
        return None
    edge_refs = _references(edge_use[1])
    if (
        edge_refs is None
        or len(edge_refs[0]) != 5
        or edge_use[1][edge_refs[1] :] not in _EDGE_USE_TAILS
    ):
        return None
    curve_id, v0, v1, start_parameter_id, end_parameter_id = edge_refs[0]
    curve_record = records.get(curve_id)
    start_record = records.get(start_parameter_id)
    end_record = records.get(end_parameter_id)
    if (
        v0 == v1
        or curve_record is None
        or curve_record[0] not in (CURVE, CIRCLE_CURVE, COMPOSITE_CURVE)
        or (curve_refs := _references(curve_record[1])) is None
        or start_record is None
        or start_record[0] != PARAMETER
        or end_record is None
        or end_record[0] != PARAMETER
    ):
        return None

    flattened_refs = _flatten_curve_forms(records, curve_refs[0])
    if pcurve_id not in flattened_refs:
        return None
    start_values = _parameter_map(start_record[1])
    end_values = _parameter_map(end_record[1])

    points_and_uv: tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None = None
    candidate_order = [pcurve_id] + [
        candidate for candidate in flattened_refs if candidate != pcurve_id
    ]
    # Spline/cosine forms may carry per-segment parameter entries
    # (see _parameter_entries) that the marker-1 map rejects; only
    # edges listing such a form may fall back to entry-driven values.
    start_entries = end_entries = None
    if any(
        (record := records.get(candidate_id)) is not None
        and record[0] in (SPLINE_PCURVE, COSINE_PCURVE)
        for candidate_id in candidate_order
    ):
        start_entries = _parameter_entries(start_record[1])
        end_entries = _parameter_entries(end_record[1])
    if (start_values is None and start_entries is None) or (
        end_values is None and end_entries is None
    ):
        return None

    def candidate_surface(candidate_id: int) -> tuple[int, int] | None:
        record = records.get(candidate_id)
        if record is None or record[0] not in (
            PCURVE,
            SPLINE_PCURVE,
            COSINE_PCURVE,
            ELLIPSE_PCURVE,
        ):
            return None
        record_refs = _references(record[1])
        if record_refs is None or len(record_refs[0]) != 1:
            return None
        surface = records.get(record_refs[0][0])
        if surface is None:
            return None
        return record_refs[0][0], surface[0]

    ends = _split_keyed_endpoints(
        records, flattened_refs, start_values or {}, end_values or {}
    )
    if ends is not None:
        return _Edge(v0=v0, v1=v1, p0=ends[0], p1=ends[1], edge_id=edge_id)

    # Attempt order: parameter-keyed forms in listed order (own
    # form first, then paired forms), then cylinder forms driven
    # by 0x97-arc-keyed values (below), then native ranges in
    # listed order. The pocket axial edges measure why native
    # ranges must not jump ahead of a parameter-keyed paired form:
    # the native range of the loop's own fillet form spans the
    # full wall height while the trimmed paired values stop at
    # the intermediate floor vertex.
    attempts: list[tuple[int, float, float]] = []
    # Two-reference records carry one value per referencing form.
    # The forms agree only up to measurable equivalences: exact
    # agreement (to writer rounding, 1 ulp on cone rims), a whole
    # number of surface turns (PCB-Coiffe rims: the arc form's
    # parameter sits one full turn from the curve's), or — when no
    # curved candidate can be driven by the other form's values —
    # a constant origin offset between the two forms
    # (Support-Servo straight edges). Anything else stays rejected.
    if (
        start_values is not None
        and end_values is not None
        and len(start_values) == 2
        and len(end_values) == 2
    ):
        start_pair = tuple(start_values.values())
        end_pair = tuple(end_values.values())
        d_start = abs(start_pair[0] - start_pair[1])
        d_end = abs(end_pair[0] - end_pair[1])
        scale = max(1.0, *(abs(v) for v in (*start_pair, *end_pair)))
        tolerance = 1e-9 * scale
        periods: list[float] = []
        has_curved = False
        for candidate_id in flattened_refs:
            surface = candidate_surface(candidate_id)
            if surface is None:
                continue
            surface_id, surface_class = surface
            if surface_class == CYLINDER:
                has_curved = True
                basis = _cylinder_basis(records[surface_id][1])
                if basis is not None:
                    periods.append(2.0 * math.pi * basis[3])
            elif surface_class == CONE:
                has_curved = True
                cone_basis = _cone_basis(records[surface_id][1])
                if cone_basis is not None:
                    periods.append(2.0 * math.pi * cone_basis[6])
        agrees = d_start <= tolerance and d_end <= tolerance
        if not agrees:
            agrees = any(
                abs(d_start - round(d_start / period) * period) <= tolerance
                and abs(d_end - round(d_end / period) * period) <= tolerance
                for period in periods
            )
        if not agrees and (
            not has_curved
            or all(_is_straight_form(records, form_id) for form_id in flattened_refs)
        ):
            agrees = abs(d_start - d_end) <= tolerance
        if not agrees:
            return None
    for candidate_id in candidate_order:
        start_parameter = (start_values or {}).get(candidate_id)
        end_parameter = (end_values or {}).get(candidate_id)
        if start_parameter is None or end_parameter is None:
            continue
        if candidate_surface(candidate_id) is None:
            continue
        attempts.append((candidate_id, start_parameter, end_parameter))
    # A form can be keyed downward along its edge, and one end can carry
    # only the curve's value when that end is the native end of the form.
    # Both were ignored before, and the native range below was used.
    for candidate_id in candidate_order:
        trimmed = _trimmed_range(
            records, candidate_id, curve_id, start_values or {}, end_values or {}
        )
        if trimmed is not None:
            attempts.append((candidate_id, *trimmed))
    # Entry-driven spline/cosine attempts: global t is the segment's
    # left knot plus the stored local value (marker 1 is the first
    # segment, whose left knot is 0). Cosine forms record a single
    # segment, so their entries must carry marker 1.
    for candidate_id in candidate_order:
        record = records.get(candidate_id)
        if record is None or candidate_surface(candidate_id) is None:
            continue
        start_entry = (start_entries or {}).get(candidate_id)
        end_entry = (end_entries or {}).get(candidate_id)
        if start_entry is None or end_entry is None:
            continue
        if record[0] == SPLINE_PCURVE:
            parsed = _spline_a0(record[1])
            if parsed is None:
                continue
            knots = parsed[0]
            tolerance = 1e-9 * max(1.0, knots[-1])
            converted = []
            for local, marker in (start_entry, end_entry):
                if not 1 <= marker <= len(knots) - 1:
                    converted = []
                    break
                segment_length = knots[marker] - knots[marker - 1]
                if local < -tolerance or local > segment_length + tolerance:
                    converted = []
                    break
                converted.append(knots[marker - 1] + local)
            if len(converted) == 2 and converted[0] < converted[1]:
                attempts.append((candidate_id, converted[0], converted[1]))
            elif len(converted) == 2:
                # Keyed downward, like _trimmed_range.
                low, high = _spline_a0_range(record[1])
                if converted[1] > low + tolerance or converted[0] < high - tolerance:
                    attempts.append((candidate_id, converted[1], converted[0]))
        elif record[0] == COSINE_PCURVE:
            if (
                start_entry[1] == 1
                and end_entry[1] == 1
                and (start_entry[0] < end_entry[0])
            ):
                attempts.append((candidate_id, start_entry[0], end_entry[0]))
    # Measured on the Holes disc rims: parameter records are keyed
    # by the planar 0x97 arc form (and the curve), not by the paired
    # cylinder p-curve. The values are arc lengths on the shared rim
    # circle, measured from the arc plane's own U axis, so they are
    # converted to the cylinder surface's u (and then to the paired
    # form's t) by _arc97_cylinder_parameters before driving it:
    # passing the raw values as t coincides only when the paired
    # form has u0 == 0 and du == 1 with aligned axes (the Holes and
    # pocket rims), and misplaces Jack_Branch_3, whose forms carry
    # a mid-range u0. The raw attempt below stays as a fallback for
    # arc forms whose plane basis is unavailable. Values keyed by
    # another 0x96 form belong to that form's own parameter scale
    # (the pocket axial edges measure the misplacement), and cone
    # forms consume their own scaled parameter, so both keep the
    # direct/native attempts.
    for candidate_id in candidate_order:
        record = records.get(candidate_id)
        if record is None or record[0] != PCURVE:
            continue
        surface = candidate_surface(candidate_id)
        if surface is None or surface[1] != CYLINDER:
            continue
        for source_id in candidate_order:
            if source_id == candidate_id:
                continue
            source_record = records.get(source_id)
            if source_record is None or source_record[0] != ARC_PCURVE:
                continue
            start_s = (start_values or {}).get(source_id)
            end_s = (end_values or {}).get(source_id)
            if start_s is None or end_s is None:
                continue
            converted = _arc97_cylinder_parameters(
                records, source_id, candidate_id, surface[0], start_s, end_s
            )
            if converted is not None:
                attempts.append((candidate_id, converted[0], converted[1]))
    for candidate_id in candidate_order:
        record = records.get(candidate_id)
        if record is None or record[0] != PCURVE:
            continue
        surface = candidate_surface(candidate_id)
        if surface is None or surface[1] != CYLINDER:
            continue
        for source_id in candidate_order:
            if source_id == candidate_id:
                continue
            source_record = records.get(source_id)
            if source_record is None or source_record[0] != ARC_PCURVE:
                continue
            start_parameter = (start_values or {}).get(source_id)
            end_parameter = (end_values or {}).get(source_id)
            if start_parameter is None or end_parameter is None:
                continue
            attempts.append((candidate_id, start_parameter, end_parameter))

    def native_attempt(pcurve_record_id: int) -> None:
        record = records.get(pcurve_record_id)
        if record is None or candidate_surface(pcurve_record_id) is None:
            return
        if record[0] == PCURVE:
            coeffs = _pcurve96_coeffs(record[1])
            if coeffs is None:
                return
            attempts.append((pcurve_record_id, coeffs[4], coeffs[5]))
        elif record[0] == SPLINE_PCURVE:
            parsed = _spline_a0(record[1])
            if parsed is None:
                return
            attempts.append((pcurve_record_id, *_spline_a0_range(record[1])))

    for candidate_id in candidate_order:
        trimmed = _vertex_trimmed_range(
            records,
            candidate_id,
            (v0, v1),
            tuple(
                values
                or {
                    form_id: value
                    for form_id, (value, marker) in (entries or {}).items()
                    if marker == 1
                }
                for values, entries in (
                    (start_values, start_entries),
                    (end_values, end_entries),
                )
            ),
        )
        if trimmed is not None:
            attempts.append((candidate_id, *trimmed))
    for candidate_id in candidate_order:
        native_attempt(candidate_id)
    points_and_uv = _first_points(
        records, attempts, (PLANE, CYLINDER, CONE, EXTRUSION, SPHERE)
    )
    if points_and_uv is None:
        points_and_uv = _torus_edge_points(
            records, flattened_refs, start_values or {}, end_values or {}
        )
    if points_and_uv is None:
        # Forms that lie on a torus itself, when nothing else
        # gives the edge.
        points_and_uv = _first_points(records, attempts, (TORUS,))
    if points_and_uv is None:
        return None
    points, uv_points = points_and_uv
    return _Edge(
        v0=v0,
        v1=v1,
        p0=points[0],
        p1=points[-1],
        mid_points=points[1:-1],
        edge_id=edge_id,
        uv_points=uv_points,
    )


def _arc97_points(
    records: dict[int, tuple[int, bytes]], arc_id: int, start_s: float, end_s: float
) -> tuple[Vec3, ...] | None:
    """Points of a 0x97 arc between two arc lengths, on its own plane.

    The law is the one ``_arc97_cylinder_parameters`` uses: the point at arc
    length s is at angle ``s / R`` from the plane U axis, toward V.
    """
    arc_record = records.get(arc_id)
    if arc_record is None or arc_record[0] != ARC_PCURVE:
        return None
    arc_refs = _references(arc_record[1])
    if arc_refs is None or len(arc_refs[0]) != 1:
        return None
    plane_record = records.get(arc_refs[0][0])
    if plane_record is None or plane_record[0] != PLANE:
        return None
    basis = _plane_basis(plane_record[1])
    if basis is None or len(arc_record[1]) - arc_refs[1] not in (56, 64):
        return None
    centre_u, centre_v, _unused, radius = struct.unpack_from(
        "<4d", arc_record[1], arc_refs[1]
    )
    if (
        not all(math.isfinite(value) for value in (centre_u, centre_v, radius))
        or radius <= 0.0
        or not abs(start_s) < UNBOUNDED_PARAMETER
        or not abs(end_s) < UNBOUNDED_PARAMETER
        or start_s == end_s
    ):
        return None
    origin, u_axis, v_axis = basis
    segments = _arc_segments(abs(end_s - start_s) / radius)
    if segments is None:
        return None
    points = []
    for index in range(segments + 1):
        angle = (start_s + (end_s - start_s) * (index / segments)) / radius
        u = centre_u + radius * math.cos(angle)
        v = centre_v + radius * math.sin(angle)
        points.append(
            tuple(origin[i] + u * u_axis[i] + v * v_axis[i] for i in range(3))
        )
    return tuple(points)  # type: ignore[return-value]


def _torus_profile(
    basis: tuple[Vec3, Vec3, Vec3, Vec3, float, float], point: Vec3
) -> tuple[float, float]:
    """(distance to the torus axis, height along it) of a point."""
    origin, _u_axis, _v_axis, w_axis, _major, _minor = basis
    relative = [point[i] - origin[i] for i in range(3)]
    height = sum(relative[i] * w_axis[i] for i in range(3))
    across = [relative[i] - height * w_axis[i] for i in range(3)]
    return math.sqrt(sum(across[i] * across[i] for i in range(3))), height


def _torus_edge_points(
    records: dict[int, tuple[int, bytes]],
    form_ids: list[int],
    start_values: dict[int, float],
    end_values: dict[int, float],
) -> tuple[tuple[Vec3, ...], tuple[Vec2, ...]] | None:
    """Points of an edge that is an axis line of a 0xcc torus.

    Measured on the domed head of NewScrew (#1197). A meridian is keyed by
    its own torus form, and its values can run downward. A parallel is keyed
    by the 0x97 arc of the plane at its other side: the arc gives the points,
    and each one must be on the parallel. The native range of the torus form
    is never used: the two halves of one rim share it.
    """
    for form_id in form_ids:
        form = records.get(form_id)
        if form is None or form[0] != PCURVE:
            continue
        coeffs = _pcurve96_coeffs(form[1])
        refs = _references(form[1])
        if coeffs is None or refs is None or len(refs[0]) != 1:
            continue
        torus = records.get(refs[0][0])
        if torus is None or torus[0] != TORUS:
            continue
        basis = _torus_basis(torus[1])
        if basis is None:
            return None
        _u0, v0, du, dv = coeffs[:4]
        if du == 0.0 and dv != 0.0:
            start = start_values.get(form_id)
            end = end_values.get(form_id)
            if start is None or end is None:
                continue
            return _pcurve96_points(
                form[1], refs[0][0], torus, min(start, end), max(start, end)
            )
        if dv != 0.0 or du == 0.0:
            continue
        major, minor = basis[4], basis[5]
        if not math.isfinite(v0 / minor):
            return None
        ring = major + minor * math.cos(v0 / minor)
        height = minor * math.sin(v0 / minor)
        for arc_id in form_ids:
            start = start_values.get(arc_id)
            end = end_values.get(arc_id)
            if start is None or end is None:
                continue
            points = _arc97_points(records, arc_id, start, end)
            if points is None:
                continue
            limit = 1e-6 * max(1.0, minor)
            for point in points:
                radial, axial = _torus_profile(basis, point)
                if (
                    not abs(radial - abs(ring)) <= limit
                    or not abs(axial - height) <= limit
                ):
                    return None
            return points, ()
    return None


def _dot(a: Vec3, b: Vec3) -> float:
    return sum(a[i] * b[i] for i in range(3))


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _tube_angle(
    basis: tuple[Vec3, Vec3, Vec3, Vec3, float, float], point: Vec3, limit: float
) -> float | None:
    """Angle around the tube of a point on the outer side of the torus.

    The outer side is the part of a spindle torus that faces away from the
    axis. A point off the torus, or on the part inside, gives None.
    """
    radial, height = _torus_profile(basis, point)
    major, minor = basis[4], basis[5]
    if not abs(math.hypot(radial - major, height) - minor) <= limit:
        return None
    return math.atan2(height, radial - major)


def _triangulate_torus_cap(
    face_id: int,
    payload: bytes,
    loop: _Face,
    coordinates: dict[int, Vec3],
) -> (
    tuple[
        list[tuple[tuple[str, int, int], ...]],
        dict[tuple[str, int, int], Vec3],
    ]
    | None
):
    """Triangulate the part of a torus between a parallel and its pole.

    Measured on NewScrew (#1197): the torus is a spindle one, so its tube
    crosses the axis, and the face is bounded by one rim arc and by the two
    meridians from the ends of the rim to that pole. The rows of the
    meridians and the columns of the rim give the grid, whose inner points
    are on the torus. Every row stays on the outer side, moves one way along
    the tube, and ends on the two meridians; the rim turns one way and not
    more than one turn. Any other loop fails closed.
    """
    basis = _torus_basis(payload)
    order = _cycle_edge_order(loop.edges)
    if basis is None or order is None or len(order) != 3:
        return None
    origin, _u_axis, _v_axis, w_axis, major, minor = basis
    if minor <= major:
        return None
    limit = 1e-6 * max(1.0, minor)
    poles = [
        vertex
        for vertex in sorted({end for edge in loop.edges for end in (edge.v0, edge.v1)})
        if _torus_profile(basis, coordinates[vertex])[0] <= limit
    ]
    if len(poles) != 1:
        return None
    # Start the walk at the pole: meridian, rim, meridian.
    walk = []
    for edge, forward in order:
        entries = _edge_entries(edge, coordinates)
        walk.append(entries if forward else entries[::-1])
    while walk[0][0][0] != ("v", poles[0], 0):
        walk = walk[1:] + walk[:1]
    first, rim, last = walk[0], walk[1], walk[2][::-1]
    if len(first) != len(last) or len(first) < 2 or len(rim) < 3:
        return None

    tube = [_tube_angle(basis, point, limit) for _key, point, _uv in first]
    if None in tube:
        return None
    moves = [after - before for before, after in itertools.pairwise(tube)]
    if not (all(move > 0.0 for move in moves) or all(move < 0.0 for move in moves)):
        return None

    rim_radius, rim_height = _torus_profile(basis, rim[0][1])
    across = []
    for _key, point, _uv in rim:
        radial, height = _torus_profile(basis, point)
        if (
            not abs(radial - rim_radius) <= limit
            or not abs(height - rim_height) <= limit
        ):
            return None
        across.append(
            tuple(point[i] - origin[i] - rim_height * w_axis[i] for i in range(3))
        )
    turns = [
        math.atan2(_dot(w_axis, _cross(before, after)), _dot(before, after))
        for before, after in itertools.pairwise(across)
    ]
    if not (all(turn > 0.0 for turn in turns) or all(turn < 0.0 for turn in turns)):
        return None
    if abs(math.fsum(turns)) > 2.0 * math.pi * (1.0 + 1e-7):
        return None

    inner: dict[tuple[str, int, int], Vec3] = {}
    previous = [first[0][0]] * len(rim)
    triangles: list[tuple[tuple[str, int, int], ...]] = []
    for row in range(1, len(first)):
        radial, height = _torus_profile(basis, first[row][1])
        if not radial > limit:
            return None
        points = [
            tuple(
                origin[i] + height * w_axis[i] + side[i] * (radial / rim_radius)
                for i in range(3)
            )
            for side in across
        ]
        if (
            not math.dist(points[0], first[row][1]) <= limit
            or not math.dist(points[-1], last[row][1]) <= limit
        ):
            return None
        if row == len(first) - 1:
            current = [key for key, _point, _uv in rim]
        else:
            current = [first[row][0]]
            for point in points[1:-1]:
                key = ("f", face_id, len(inner))
                inner[key] = point  # type: ignore[assignment]
                current.append(key)
            current.append(last[row][0])
        for column in range(len(rim) - 1):
            if row > 1:
                triangles.append(
                    (previous[column], current[column + 1], previous[column + 1])
                )
            triangles.append((previous[column], current[column], current[column + 1]))
        previous = current
    return triangles, inner


def _cycle_edge_order(
    edges: tuple[_Edge, ...],
) -> list[tuple[_Edge, bool]] | None:
    """Walk a loop's edges in cycle order: (edge, traversed v0 -> v1)."""
    adjacency: dict[int, list[int]] = collections.defaultdict(list)
    for index, edge in enumerate(edges):
        adjacency[edge.v0].append(index)
        adjacency[edge.v1].append(index)
    if any(len(incident) != 2 for incident in adjacency.values()):
        return None
    start_vertex = min(adjacency)
    current = start_vertex
    previous_edge = None
    visited = [start_vertex]
    order: list[tuple[_Edge, bool]] = []
    used: set[int] = set()
    while True:
        candidates = [index for index in adjacency[current] if index != previous_edge]
        if not candidates:
            return None
        edge_index = min(candidates) if previous_edge is None else candidates[0]
        if edge_index in used:
            return None
        used.add(edge_index)
        edge = edges[edge_index]
        forward = current == edge.v0
        order.append((edge, forward))
        following = edge.v1 if forward else edge.v0
        if following == start_vertex:
            break
        if following in visited:
            return None
        visited.append(following)
        current, previous_edge = following, edge_index
    if len(order) != len(edges):
        return None
    return order


def _edge_entries(
    edge: _Edge, coordinates: dict[int, Vec3]
) -> list[tuple[tuple[str, int, int], Vec3, Vec2 | None]]:
    """One edge's points in geometric v0 -> v1 order.

    The endpoint assignment solver may flip an edge (its p0 lands on
    v1), so orientation is read from the solved coordinates, never
    from the raw p0/p1 order.
    """
    flipped = math.dist(coordinates[edge.v0], edge.p0) > math.dist(
        coordinates[edge.v0], edge.p1
    )
    points = [edge.p0, *edge.mid_points, edge.p1]
    keys_p0_order = (
        [("v", edge.v1, 0)]
        + [("m", edge.edge_id, index) for index in range(len(edge.mid_points))]
        + [("v", edge.v0, 0)]
        if flipped
        else [("v", edge.v0, 0)]
        + [("m", edge.edge_id, index) for index in range(len(edge.mid_points))]
        + [("v", edge.v1, 0)]
    )
    uv_list: list[Vec2 | None] = list(edge.uv_points) if edge.uv_points else []
    entries: list[tuple[tuple[str, int, int], Vec3, Vec2 | None]] = []
    for index, (key, point) in enumerate(zip(keys_p0_order, points, strict=True)):
        if key[0] == "v":
            point = coordinates[key[1]]
        entries.append((key, point, uv_list[index] if uv_list else None))
    if flipped:
        entries.reverse()
    return entries


def _loop_sequence(
    loop: _Face, coordinates: dict[int, Vec3]
) -> tuple[list[tuple[str, int, int]], list[Vec3]] | None:
    """Cycle keys and 3D points with curved-edge interiors inserted."""
    order = _cycle_edge_order(loop.edges)
    if order is None:
        return None
    first_edge, first_forward = order[0]
    start_vertex = first_edge.v0 if first_forward else first_edge.v1
    keys: list[tuple[str, int, int]] = [("v", start_vertex, 0)]
    points3: list[Vec3] = [coordinates[start_vertex]]
    for edge, forward in order:
        entries = _edge_entries(edge, coordinates)
        if not forward:
            entries.reverse()
        for key, point, _uv in entries[1:]:
            if key == keys[-1]:
                continue
            keys.append(key)
            points3.append(point)
    if keys[-1] == keys[0]:
        keys.pop()
        points3.pop()
    if len(keys) > MAX_FACE_VERTICES:
        return None
    return keys, points3


def _is_convex_polygon2d(points2: list[Vec2]) -> bool:
    """Convexity in parameter space; collinear edge points allowed."""
    if len(points2) < 3:
        return False
    scale = max(1.0, *(abs(value) for point in points2 for value in point))
    epsilon = 1e-9 * scale * scale
    signs = set()
    for index in range(len(points2)):
        turn = _orientation(
            points2[index - 1], points2[index], points2[(index + 1) % len(points2)]
        )
        if abs(turn) > epsilon:
            signs.add(turn > 0.0)
    return len(signs) == 1


def _triangulate_cylinder_face(
    loop: _Face, coordinates: dict[int, Vec3]
) -> list[tuple[tuple[str, int, int], ...]] | None:
    """Triangulate a cylinder face as an arc-by-axial strip.

    The measured hole-wall faces are rectangles in parameter space:
    two arc chains (subdivided) joined by two axial edges. Quads
    between corresponding arc points keep the tessellation on the
    cylinder surface instead of fanning chords across it. An arc
    chain may be split into consecutive edges (measured on
    Jack_Branch_3, whose quarter-circle rim edges meet at an
    intermediate vertex on one side only); the merged chains must
    carry the same number of points.

    Jack_Frame's spline-rimmed patches generalize this: the two
    chains may carry different point counts and a side may be a
    stepped polyline of straight edges (measured uv boundary of
    face 5420). Those triangulate by zipping the boundary's two
    halves (chain + side) against each other at matching arc-length
    fractions, which reduces to the quad strip when the halves are
    sampled symmetrically.
    """
    order = _cycle_edge_order(loop.edges)
    if order is None or len(order) < 4:
        return None
    keys_per_edge: list[list[tuple[str, int, int]]] = []
    points_per_edge: list[list[Vec3]] = []
    for edge, forward in order:
        entries = _edge_entries(edge, coordinates)
        if not forward:
            entries.reverse()
        keys_per_edge.append([key for key, _point, _uv in entries])
        points_per_edge.append([point for _key, point, _uv in entries])
    is_arc = [len(keys) >= 3 for keys in keys_per_edge]
    if not any(is_arc):
        return None
    # Rotate the cycle so an arc edge comes first; the walk start
    # vertex is arbitrary.
    start = is_arc.index(True)
    keys_per_edge = keys_per_edge[start:] + keys_per_edge[:start]
    points_per_edge = points_per_edge[start:] + points_per_edge[:start]
    is_arc = is_arc[start:] + is_arc[:start]

    def two_chain_strip() -> list[tuple[tuple[str, int, int], ...]] | None:
        chains: list[list[tuple[str, int, int]]] = []
        axials: list[list[tuple[str, int, int]]] = []
        current: list[tuple[str, int, int]] = []
        for arc_flag, keys in zip(is_arc, keys_per_edge, strict=True):
            if arc_flag:
                current.extend(keys if not current else keys[1:])
            elif len(keys) == 2 and current:
                chains.append(current)
                current = []
                axials.append(keys)
            else:
                return None
        if current:
            chains.append(current)
        if len(chains) != 2 or len(axials) != 2:
            return None
        if axials[0] != [chains[0][-1], chains[1][0]] or axials[1] != [
            chains[1][-1],
            chains[0][0],
        ]:
            return None
        first_arc, second_arc = chains
        if len(first_arc) != len(second_arc) or len(first_arc) < 3:
            return None
        second_arc.reverse()
        triangles: list[tuple[tuple[str, int, int], ...]] = []
        for index in range(len(first_arc) - 1):
            triangles.append(
                (first_arc[index], first_arc[index + 1], second_arc[index + 1])
            )
            triangles.append(
                (first_arc[index], second_arc[index + 1], second_arc[index])
            )
        return triangles

    strip = two_chain_strip()
    if strip is not None:
        return strip

    # Generalized zipper: maximal runs must alternate arc/straight
    # exactly twice (chain, side, chain, side).
    runs: list[tuple[bool, list[tuple[str, int, int]], list[Vec3]]] = []
    for arc_flag, keys, points in zip(
        is_arc, keys_per_edge, points_per_edge, strict=True
    ):
        if runs and runs[-1][0] == arc_flag:
            runs[-1][1].extend(keys[1:])
            runs[-1][2].extend(points[1:])
        else:
            runs.append((arc_flag, list(keys), list(points)))
    if len(runs) != 4 or not runs[0][0] or runs[1][0] or not runs[2][0] or runs[3][0]:
        return None
    chain_a, side_a, chain_b, side_b = runs
    half_a_keys = chain_a[1] + side_a[1][1:]
    half_a_points = chain_a[2] + side_a[2][1:]
    half_b_keys = side_b[1][::-1] + chain_b[1][::-1][1:]
    half_b_points = side_b[2][::-1] + chain_b[2][::-1][1:]
    if (
        len(half_a_keys) < 2
        or len(half_b_keys) < 2
        or half_a_keys[0] != half_b_keys[0]
        or half_a_keys[-1] != half_b_keys[-1]
    ):
        return None

    def fractions(points: list[Vec3]) -> list[float] | None:
        cumulative = [0.0]
        for first, second in itertools.pairwise(points):
            cumulative.append(cumulative[-1] + math.dist(first, second))
        if cumulative[-1] <= 0.0 or not math.isfinite(cumulative[-1]):
            return None
        return [value / cumulative[-1] for value in cumulative]

    frac_a = fractions(half_a_points)
    frac_b = fractions(half_b_points)
    if frac_a is None or frac_b is None:
        return None
    # The halves share both endpoints, so the corner wedges are
    # emitted explicitly as (A0, a1, b1) / (a_last-1, B1, b_last-1)
    # and the zipper proper runs between the interior points. (A
    # fan from the corner would create a diagonal between the
    # corner and the next chain junction -- the same vertex pair
    # the neighbouring face's ear clip uses when it skips the
    # boundary mid-point between them, which fails the manifold
    # check on the combined shell.)
    triangles: list[tuple[tuple[str, int, int], ...]] = [
        (half_a_keys[0], half_a_keys[1], half_b_keys[1]),
        (half_a_keys[-2], half_a_keys[-1], half_b_keys[-2]),
    ]
    if any(len(set(triangle)) != 3 for triangle in triangles):
        return None
    index_a = index_b = 1
    while index_a < len(half_a_keys) - 2 or index_b < len(half_b_keys) - 2:
        if index_b >= len(half_b_keys) - 2 or (
            index_a < len(half_a_keys) - 2
            and frac_a[index_a + 1] <= frac_b[index_b + 1]
        ):
            triangles.append(
                (half_a_keys[index_a], half_a_keys[index_a + 1], half_b_keys[index_b])
            )
            index_a += 1
        else:
            triangles.append(
                (half_a_keys[index_a], half_b_keys[index_b + 1], half_b_keys[index_b])
            )
            index_b += 1
    return triangles


def _ear_clip_narrow(points: list[Vec2]) -> list[tuple[int, int, int]] | None:
    """Ear clip a simple polygon, the ear that is narrowest along u first.

    ``_ear_clip`` takes the first ear, so on a strip it fans one rim from a
    corner and is left with the collinear points of the other.
    """
    n = len(points)
    if n < 3:
        return []
    order = list(range(n))
    if _signed_area(points) < 0.0:
        order.reverse()
    scale = max(1.0, *(abs(value) for point in points for value in point))
    epsilon = 1e-9 * scale * scale
    width_unit = 1e-6 * scale

    prev_idx = [0] * n
    next_idx = [0] * n
    rank = [0] * n
    alive = [True] * n
    version = [0] * n
    for pos, vertex in enumerate(order):
        prev_idx[vertex] = order[(pos - 1) % n]
        next_idx[vertex] = order[(pos + 1) % n]
        rank[vertex] = pos

    # The remaining vertices by u, to look up those an ear can reach.
    by_u = sorted((points[vertex][0], vertex) for vertex in order)
    heap: list[tuple[int, int, int, int]] = []
    for vertex in order:
        a = points[prev_idx[vertex]]
        b = points[vertex]
        c = points[next_idx[vertex]]
        if _orientation(a, b, c) > epsilon:
            width = max(a[0], b[0], c[0]) - min(a[0], b[0], c[0])
            # Equal arc steps differ in the last bits: compare them rounded.
            heap.append((math.floor(width / width_unit + 0.5), rank[vertex], 0, vertex))
    heapq.heapify(heap)

    triangles: list[tuple[int, int, int]] = []
    remaining_count = n
    deferred: list[tuple[int, int, int, int]] = []
    while remaining_count > 2:
        deferred.clear()
        chosen: tuple[int, int, int] | None = None
        while heap:
            entry = heapq.heappop(heap)
            _rw, _r, ver, vertex = entry
            if not alive[vertex] or version[vertex] != ver:
                continue
            prev = prev_idx[vertex]
            foll = next_idx[vertex]
            a = points[prev]
            b = points[vertex]
            c = points[foll]
            area = _orientation(a, b, c)
            min_x = min(a[0], b[0], c[0])
            max_x = max(a[0], b[0], c[0])
            min_y = min(a[1], b[1], c[1])
            max_y = max(a[1], b[1], c[1])
            span = max(max_x - min_x, max_y - min_y)
            pad = 2.0 * (epsilon / area) * span
            lo_x = min_x - pad
            hi_x = max_x + pad
            lo_y = min_y - pad
            hi_y = max_y + pad
            # A point on the new diagonal would leave a flat remainder.
            blocked = False
            # Every remaining vertex, not only the reflex ones: a convex one
            # within ``epsilon`` of the ear's edge blocks it too.
            for position in range(bisect.bisect_left(by_u, (lo_x, -1)), len(by_u)):
                x, candidate = by_u[position]
                if x > hi_x:
                    break
                if candidate == prev or candidate == vertex or candidate == foll:
                    continue
                p = points[candidate]
                if p[1] < lo_y or p[1] > hi_y:
                    continue
                if (
                    _orientation(a, b, p) >= -epsilon
                    and _orientation(b, c, p) >= -epsilon
                    and _orientation(c, a, p) >= -epsilon
                ):
                    blocked = True
                    break
            if blocked:
                deferred.append(entry)
            else:
                chosen = (prev, vertex, foll)
                break
        if chosen is None:
            return None
        for entry in deferred:
            heapq.heappush(heap, entry)
        prev, vertex, foll = chosen
        triangles.append((prev, vertex, foll))
        next_idx[prev] = foll
        prev_idx[foll] = prev
        alive[vertex] = False
        del by_u[bisect.bisect_left(by_u, (points[vertex][0], vertex))]
        remaining_count -= 1
        if remaining_count > 2:
            for neighbor in (prev, foll):
                version[neighbor] += 1
                a = points[prev_idx[neighbor]]
                b = points[neighbor]
                c = points[next_idx[neighbor]]
                if _orientation(a, b, c) > epsilon:
                    width = max(a[0], b[0], c[0]) - min(a[0], b[0], c[0])
                    heapq.heappush(
                        heap,
                        (
                            math.floor(width / width_unit + 0.5),
                            rank[neighbor],
                            version[neighbor],
                            neighbor,
                        ),
                    )
    return triangles


def _unwrap(value: float, near: float, period: float) -> float:
    """``value`` moved by whole periods to within half a period of ``near``."""
    while value - near > period / 2.0:
        value -= period
    while near - value > period / 2.0:
        value += period
    return value


def _crosses_bore(
    payload: bytes,
    triangles: list[tuple[tuple[str, int, int], ...]],
    coordinates: dict[int, Vec3],
    mid_points: dict[tuple[str, int, int], Vec3],
) -> bool:
    """True when a triangle of a cylinder wall turns more than two arc steps."""
    basis = _cylinder_basis(payload)
    if basis is None:
        return True
    origin, u_axis, v_axis = basis[:3]
    limit = 2.0 * _ARC_STEP_RAD * (1.0 + 1e-9)
    for triangle in triangles:
        angles = []
        for key in triangle:
            point = coordinates[key[1]] if key[0] == "v" else mid_points[key]
            relative = tuple(point[i] - origin[i] for i in range(3))
            angles.append(
                math.atan2(
                    sum(relative[i] * v_axis[i] for i in range(3)),
                    sum(relative[i] * u_axis[i] for i in range(3)),
                )
            )
        turn = 2.0 * math.pi
        if any(
            abs(_unwrap(angles[k], angles[k - 1], turn) - angles[k - 1]) > limit
            for k in range(3)
        ):
            return True
    return False


def _triangulate_cylinder_polygon(
    payload: bytes,
    loop: _Face,
    coordinates: dict[int, Vec3],
    tolerance: float,
) -> list[tuple[tuple[str, int, int], ...]] | None:
    """Triangulate a cylinder face that is no strip, in its (u, v) plane.

    Measured on the outer wall of Support-Servo-Para: ten edges, with a tall
    middle and two low ends. The polygon is ear clipped, narrow ears first,
    and then a diagonal is turned while the other diagonal of its two
    triangles is shorter along ``u``. So the triangles follow the wall and do
    not cut across it. A face where some triangle still turns more than two
    arc steps fails closed.
    """
    basis = _cylinder_basis(payload)
    sequence = _loop_sequence(loop, coordinates)
    if basis is None or sequence is None:
        return None
    keys, points3 = sequence
    origin, u_axis, v_axis, radius = basis[:4]
    w_axis = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    points: list[Vec2] = []
    for point in (*points3, points3[0]):
        relative = tuple(point[i] - origin[i] for i in range(3))
        x = sum(relative[i] * u_axis[i] for i in range(3))
        y = sum(relative[i] * v_axis[i] for i in range(3))
        if abs(math.hypot(x, y) - radius) > tolerance:
            return None
        u = radius * math.atan2(y, x)
        if points:
            u = _unwrap(u, points[-1][0], 2.0 * math.pi * radius)
        points.append((u, sum(relative[i] * w_axis[i] for i in range(3))))
    # A loop that goes around the axis is no polygon in this plane.
    closing = points.pop()
    if abs(closing[0] - points[0][0]) > radius or not _is_simple_polygon2d(points):
        return None
    # The ear clip compares with the size of the coordinates.
    first_u, first_v = points[0]
    points = [(u - first_u, v - first_v) for u, v in points]
    clipped = _ear_clip_narrow(points)
    if clipped is None:
        return None
    triangles = [list(triangle) for triangle in clipped]
    owner = {
        (triangle[k], triangle[(k + 1) % 3]): index
        for index, triangle in enumerate(triangles)
        for k in range(3)
    }
    scale = max(1.0, *(abs(value) for point in points for value in point))
    epsilon = 1e-9 * scale * scale
    # Sweep the triangles in order until a sweep turns nothing, as if all were
    # looked at each time.  A turn changes only its two triangles and the
    # answer for those across their sides, so only they are looked at again:
    # later in this sweep when ahead of it, in the next one otherwise.
    sweep = list(range(len(triangles)))
    following: list[int] = []
    queued = [True] * len(triangles)
    sweeps = 0
    while sweep and sweeps < len(points) * len(points):
        index = heapq.heappop(sweep)
        queued[index] = False
        for k in range(3):
            a, b, c = (triangles[index][(k + step) % 3] for step in range(3))
            other = owner.get((b, a))
            if other is None:
                continue
            d = next(v for v in triangles[other] if v not in (a, b))
            if (
                abs(points[c][0] - points[d][0])
                >= abs(points[a][0] - points[b][0]) - 1e-9 * scale
                or _orientation(points[c], points[a], points[d]) <= epsilon
                or _orientation(points[d], points[b], points[c]) <= epsilon
            ):
                continue
            triangles[index] = [c, a, d]
            triangles[other] = [d, b, c]
            del owner[(a, b)], owner[(b, a)]
            for owned, triangle in ((index, (c, a, d)), (other, (d, b, c))):
                for step in range(3):
                    owner[(triangle[step], triangle[(step + 1) % 3])] = owned
            across = (owner.get((q, p)) for p, q in ((c, a), (a, d), (d, b), (b, c)))
            for touched in (index, other, *across):
                if touched is not None and not queued[touched]:
                    queued[touched] = True
                    heapq.heappush(sweep if touched > index else following, touched)
            break
        if not sweep:
            sweep, following = following, sweep
            sweeps += 1
    for triangle in triangles:
        along = [points[vertex][0] for vertex in triangle]
        if max(along) - min(along) > 2.0 * _ARC_STEP_RAD * radius * (1.0 + 1e-9):
            return None
    return [(keys[a], keys[b], keys[c]) for a, b, c in triangles]


def _triangulate_cylinder_multiloop(
    payload: bytes,
    loops: tuple[_Face, ...],
    coordinates: dict[int, Vec3],
    tolerance: float,
) -> list[tuple[tuple[str, int, int], ...]] | None:
    """Triangulate a multi-loop cylinder face (outer boundary + holes) in (u, v)."""
    basis = _cylinder_basis(payload)
    if basis is None or len(loops) < 2:
        return None
    origin, u_axis, v_axis, radius = basis[:4]
    w_axis = (
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    )
    period = 2.0 * math.pi * radius
    projected: list[tuple[list[tuple[str, int, int]], list[Vec2], float]] = []
    for loop in loops:
        sequence = _loop_sequence(loop, coordinates)
        if sequence is None:
            return None
        keys, points3 = sequence
        points: list[Vec2] = []
        for point in (*points3, points3[0]):
            relative = tuple(point[i] - origin[i] for i in range(3))
            x = sum(relative[i] * u_axis[i] for i in range(3))
            y = sum(relative[i] * v_axis[i] for i in range(3))
            if abs(math.hypot(x, y) - radius) > tolerance:
                return None
            u = radius * math.atan2(y, x)
            if points:
                u = _unwrap(u, points[-1][0], period)
            points.append((u, sum(relative[i] * w_axis[i] for i in range(3))))
        closing = points.pop()
        if abs(closing[0] - points[0][0]) > radius or not _is_simple_polygon2d(points):
            return None
        projected.append((keys, points, abs(_signed_area(points))))

    ordered = sorted(projected, key=lambda polygon: -polygon[2])
    outer_points = ordered[0][1]
    outer_u_mid = 0.5 * (
        min(point[0] for point in outer_points) + max(point[0] for point in outer_points)
    )
    first_u, first_v = outer_points[0]

    polygons: list[tuple[list[tuple[str, int, int]], list[Vec2], float]] = []
    all_keys: list[tuple[str, int, int]] = []
    all_points: list[Vec2] = []
    key_index: dict[tuple[str, int, int], int] = {}
    for index, (keys, points, area) in enumerate(ordered):
        if index == 0:
            shift = 0.0
        else:
            hole_u_mid = 0.5 * (
                min(point[0] for point in points) + max(point[0] for point in points)
            )
            shift = round((outer_u_mid - hole_u_mid) / period) * period
        shifted = [(u + shift - first_u, v - first_v) for u, v in points]
        polygons.append((keys, shifted, area))
        for key, uv in zip(keys, shifted, strict=True):
            if key in key_index:
                return None
            key_index[key] = len(all_keys)
            all_keys.append(key)
            all_points.append(uv)

    triangulated = _triangulate_loops(polygons)  # type: ignore[arg-type]
    if triangulated is None:
        return None
    triangles = [[key_index[a], key_index[b], key_index[c]] for a, b, c in triangulated]
    owner: dict[tuple[int, int], int] = {}
    for index, triangle in enumerate(triangles):
        for k in range(3):
            edge = (triangle[k], triangle[(k + 1) % 3])
            if edge in owner:
                return None
            owner[edge] = index
    scale = max(1.0, *(abs(value) for point in all_points for value in point))
    epsilon = 1e-9 * scale * scale
    for _ in range(len(all_points) * len(all_points)):
        turned = False
        for index in range(len(triangles)):
            for k in range(3):
                a, b, c = (triangles[index][(k + step) % 3] for step in range(3))
                other = owner.get((b, a))
                if other is None:
                    continue
                d = next(v for v in triangles[other] if v not in (a, b))
                if (
                    abs(all_points[c][0] - all_points[d][0])
                    >= abs(all_points[a][0] - all_points[b][0]) - 1e-9 * scale
                    or _orientation(all_points[c], all_points[a], all_points[d]) <= epsilon
                    or _orientation(all_points[d], all_points[b], all_points[c]) <= epsilon
                ):
                    continue
                triangles[index] = [c, a, d]
                triangles[other] = [d, b, c]
                del owner[(a, b)], owner[(b, a)]
                for owned, triangle in ((index, (c, a, d)), (other, (d, b, c))):
                    for step in range(3):
                        owner[(triangle[step], triangle[(step + 1) % 3])] = owned
                turned = True
                break
        if not turned:
            break
    for triangle in triangles:
        along = [all_points[vertex][0] for vertex in triangle]
        if max(along) - min(along) > 2.0 * _ARC_STEP_RAD * radius * (1.0 + 1e-9):
            return None
    return [(all_keys[a], all_keys[b], all_keys[c]) for a, b, c in triangles]


def _ball_centre(
    surface: tuple[int, bytes], point: Vec3
) -> tuple[Vec3, float] | None:
    """Centre and radius of the rolling ball of a torus or sphere at a point."""
    if surface[0] == SPHERE:
        sphere = _sphere_basis(surface[1])
        return None if sphere is None else (sphere[0], sphere[4])
    torus = _torus_basis(surface[1])
    if torus is None:
        return None
    origin, _u_axis, _v_axis, w_axis, major, minor = torus
    relative = tuple(point[i] - origin[i] for i in range(3))
    height = sum(relative[i] * w_axis[i] for i in range(3))
    across = tuple(relative[i] - height * w_axis[i] for i in range(3))
    radial = math.sqrt(sum(value * value for value in across))
    if radial <= 0.0:
        return None
    return tuple(
        origin[i] + across[i] * (major / radial) for i in range(3)
    ), minor  # type: ignore[return-value]


def _edges_on_fillet(
    surface: tuple[int, bytes],
    loop: _Face,
    coordinates: dict[int, Vec3],
    tolerance: float,
) -> bool:
    """True when the edges of a fillet lie on its torus or sphere.

    They can take the points of the other face (``_support_form``), and the
    inner points come from this surface. If the two do not agree, the shell
    still closes, so nothing else would refuse it.
    """
    if surface[0] not in (TORUS, SPHERE):
        return True
    for edge in loop.edges:
        for _key, point, _uv in _edge_entries(edge, coordinates):
            ball = _ball_centre(surface, point)
            if ball is None or abs(math.dist(point, ball[0]) - ball[1]) > tolerance:
                return False
    return True


def _fillet_uv(surface: tuple[int, bytes], point: Vec3) -> Vec2 | None:
    """Inverse of the torus or sphere map, both angles in the principal branch.

    At a pole of a sphere ``u`` has no meaning and is returned as NaN.
    """
    if surface[0] == SPHERE:
        basis = _sphere_basis(surface[1])
        major = 0.0
    else:
        basis = _torus_basis(surface[1])
        major = 0.0 if basis is None else basis[4]
    if basis is None:
        return None
    origin, u_axis, v_axis, w_axis = basis[:4]
    relative = tuple(point[i] - origin[i] for i in range(3))
    x = sum(relative[i] * u_axis[i] for i in range(3))
    y = sum(relative[i] * v_axis[i] for i in range(3))
    z = sum(relative[i] * w_axis[i] for i in range(3))
    radial = math.hypot(x, y)
    v = basis[-1] * math.atan2(z, radial - major)
    if radial <= 1e-7 * basis[4]:
        return math.nan, v
    return basis[4] * math.atan2(y, x), v


def _chain_at(chain: list[Vec2], fraction: float) -> Vec2:
    """A point of a (u, v) polyline, by the index of its points."""
    position = fraction * (len(chain) - 1)
    index = min(int(position), len(chain) - 2)
    rest = position - index
    (u0, v0), (u1, v1) = chain[index], chain[index + 1]
    return u0 + (u1 - u0) * rest, v0 + (v1 - v0) * rest


def _triangulate_fillet_patch(
    face_id: int,
    surface: tuple[int, bytes],
    loop: _Face,
    coordinates: dict[int, Vec3],
) -> (
    tuple[
        list[tuple[tuple[str, int, int], ...]],
        dict[tuple[str, int, int], Vec3],
    ]
    | None
):
    """Triangulate a doubly curved fillet with inner points on its surface.

    The patch has four sides, or three that meet at a pole of the sphere,
    which is then the fourth side. A Coons grid of the sides in (u, v) gives
    the inner points, and each side is joined to the grid point by point, so
    the edge points stay the ones that the neighbour uses. A patch that is
    one step wide has no inner point and is left to the strip.
    """
    if surface[0] not in (TORUS, SPHERE):
        return None
    order = _cycle_edge_order(loop.edges)
    if order is None or len(order) not in (3, 4):
        return None
    evaluate = _torus_point if surface[0] == TORUS else _sphere_point
    basis = (_torus_basis if surface[0] == TORUS else _sphere_basis)(surface[1])
    if basis is None:
        return None
    turns = (2.0 * math.pi * basis[4], 2.0 * math.pi * basis[-1])
    sides: list[tuple[list[tuple[str, int, int]], list[Vec2]]] = []
    points3: dict[tuple[str, int, int], Vec3] = {}
    last: Vec2 | None = None
    for edge, forward in order:
        entries = _edge_entries(edge, coordinates)
        if not forward:
            entries.reverse()
        keys = [key for key, _point, _uv in entries]
        located: list[Vec2] = []
        for key, point, _uv in entries:
            points3[key] = point
            uv = _fillet_uv(surface, point)
            if uv is None:
                return None
            u, v = uv
            if last is not None:
                if not math.isnan(u) and not math.isnan(last[0]):
                    u = _unwrap(u, last[0], turns[0])
                v = _unwrap(v, last[1], turns[1])
            located.append((u, v))
            last = (last[0] if math.isnan(u) and last is not None else u, v)
        sides.append((keys, located))
    # The pole: its u on each side is the one of the meridian that ends there.
    for index in range(len(sides)):
        _keys, uvs = sides[index]
        next_keys, next_uvs = sides[(index + 1) % len(sides)]
        if math.isnan(uvs[-1][0]):
            uvs[-1] = (uvs[-2][0], uvs[-1][1])
            next_uvs[0] = (next_uvs[1][0], next_uvs[0][1])
            sides.insert(index + 1, ([next_keys[0]], [uvs[-1], next_uvs[0]]))
            break
    if len(sides) != 4 or any(
        math.isnan(u) for _keys, uvs in sides for u, _v in uvs
    ):
        return None
    # The walk must close in (u, v) too: no hidden turn around an axis.
    if math.dist(sides[-1][1][-1], sides[0][1][0]) > 1e-6 * max(turns):
        return None
    bottom, right = sides[0], sides[1]
    top = (sides[2][0][::-1], sides[2][1][::-1])
    left = (sides[3][0][::-1], sides[3][1][::-1])
    columns = max(len(bottom[0]), len(top[0])) - 1
    rows = max(len(left[0]), len(right[0])) - 1
    if columns < 2 or rows < 2:
        return None
    corners = (bottom[1][0], bottom[1][-1], top[1][0], top[1][-1])
    inner: dict[tuple[str, int, int], Vec3] = {}
    grid_keys: list[list[tuple[str, int, int]]] = []
    for row in range(1, rows):
        t = row / rows
        line = []
        for column in range(1, columns):
            s = column / columns
            along = (_chain_at(bottom[1], s), _chain_at(top[1], s))
            across = (_chain_at(left[1], t), _chain_at(right[1], t))
            uv = [
                (1.0 - t) * along[0][i]
                + t * along[1][i]
                + (1.0 - s) * across[0][i]
                + s * across[1][i]
                - (1.0 - s) * (1.0 - t) * corners[0][i]
                - s * (1.0 - t) * corners[1][i]
                - (1.0 - s) * t * corners[2][i]
                - s * t * corners[3][i]
                for i in range(2)
            ]
            point = evaluate(basis, uv[0], uv[1])  # type: ignore[arg-type]
            if point is None:
                return None
            key = ("f", face_id, len(inner))
            inner[key] = point
            line.append(key)
        grid_keys.append(line)
    points3.update(inner)
    triangles: list[tuple[tuple[str, int, int], ...]] = []
    for lower, upper in itertools.pairwise(grid_keys):
        for column in range(len(lower) - 1):
            triangles.append((lower[column], lower[column + 1], upper[column + 1]))
            triangles.append((lower[column], upper[column + 1], upper[column]))
    for keys, line in (
        (bottom[0], grid_keys[0]),
        (right[0], [row[-1] for row in grid_keys]),
        (top[0][::-1], grid_keys[-1][::-1]),
        (left[0][::-1], [row[0] for row in grid_keys][::-1]),
    ):
        steps = len(line) + 1
        outer = inside = 0
        while outer < len(keys) - 1 or inside < len(line) - 1:
            if inside == len(line) - 1 or (
                outer < len(keys) - 1
                and (outer + 1) * steps <= (inside + 2) * (len(keys) - 1)
            ):
                triangles.append((keys[outer], keys[outer + 1], line[inside]))
                outer += 1
            else:
                triangles.append((keys[outer], line[inside + 1], line[inside]))
                inside += 1
    if not _one_sense(surface, triangles, points3):
        return None
    return triangles, inner


def _cone_uv(
    basis: tuple[
        Vec3, Vec3, Vec3, Vec3, float, float, float, float, float, float, float
    ],
    point: Vec3,
) -> Vec2:
    """Inverse of the cone map; u is NaN at the apex."""
    origin, u_axis, v_axis, w_axis, wall_angle, radius, scale, *_limits = basis
    relative = tuple(point[i] - origin[i] for i in range(3))
    x = sum(relative[i] * u_axis[i] for i in range(3))
    y = sum(relative[i] * v_axis[i] for i in range(3))
    height = sum(relative[i] * w_axis[i] for i in range(3))
    # The slant distance, from both parts of the generator.
    slant = height * math.sin(wall_angle) + (math.hypot(x, y) - radius) * math.cos(
        wall_angle
    )
    if math.hypot(x, y) <= 1e-7 * scale:
        return math.nan, slant
    return scale * math.atan2(y, x), slant


def _cone_inward(
    basis: tuple[
        Vec3, Vec3, Vec3, Vec3, float, float, float, float, float, float, float
    ],
    point: Vec3,
) -> Vec3:
    """A point one unit from ``point`` against the outward normal of the cone."""
    origin, u_axis, v_axis, w_axis, wall_angle, *_rest = basis
    theta = math.atan2(
        sum((point[i] - origin[i]) * v_axis[i] for i in range(3)),
        sum((point[i] - origin[i]) * u_axis[i] for i in range(3)),
    )
    return tuple(
        point[i]
        - math.sin(wall_angle)
        * (math.cos(theta) * u_axis[i] + math.sin(theta) * v_axis[i])
        + math.cos(wall_angle) * w_axis[i]
        for i in range(3)
    )  # type: ignore[return-value]


def _triangulate_cone_tip(
    surface: tuple[int, bytes], loop: _Face, coordinates: dict[int, Vec3]
) -> list[tuple[tuple[str, int, int], ...]] | None:
    """Fan a cone face that is two rulings and one rim, from the apex.

    u has no meaning at the apex, so no (u, v) route takes this face.
    Measured on the drill points of the ``CAAMaiUdfForMfgHole`` block.
    """
    basis = _cone_basis(surface[1])
    if basis is None or len(loop.edges) != 3:
        return None
    for rim in loop.edges:
        rulings = [edge for edge in loop.edges if edge is not rim]
        if any(edge.mid_points for edge in rulings):
            continue
        shared = {rulings[0].v0, rulings[0].v1} & {rulings[1].v0, rulings[1].v1}
        if len(shared) != 1:
            continue
        apex = shared.pop()
        ends = {v for edge in rulings for v in (edge.v0, edge.v1)} - {apex}
        if apex in (rim.v0, rim.v1) or ends != {rim.v0, rim.v1}:
            continue
        if not math.isnan(_cone_uv(basis, coordinates[apex])[0]):
            continue
        keys = [key for key, _point, _uv in _edge_entries(rim, coordinates)]
        return [(("v", apex, 0), a, b) for a, b in itertools.pairwise(keys)]
    return None


def _strip_is_twisted(
    surface: tuple[int, bytes],
    triangles: list[tuple[tuple[str, int, int], ...]],
    loop: _Face,
    coordinates: dict[int, Vec3],
) -> bool:
    """True when a side of a strip triangle turns more than two arc steps.

    The zipper pairs two rims of different point counts by length along the
    rim and its side, which turns one rim against the other. The chords then
    cut far inside a cone. Measured on the neck of ``fou``: 74 degrees.
    """
    basis = _cone_basis(surface[1])
    if basis is None:
        return False
    # The angle about the axis; NaN at the apex, which compares as not wide.
    angles = {
        key: _cone_uv(basis, point)[0] / basis[6]
        for edge in loop.edges
        for key, point, _uv in _edge_entries(edge, coordinates)
    }
    return any(
        abs(math.remainder(angles[triangle[i - 1]] - angles[triangle[i]], math.tau))
        > 2.0 * _ARC_STEP_RAD * (1.0 + 1e-9)
        for triangle in triangles
        for i in range(3)
    )


def _one_sense(
    surface: tuple[int, bytes],
    triangles: list[tuple[tuple[str, int, int], ...]],
    points3: dict[tuple[str, int, int], Vec3],
) -> bool:
    """True when every triangle looks to the same side of the surface."""
    senses = set()
    cone = _cone_basis(surface[1]) if surface[0] == CONE else None
    for triangle in triangles:
        a, b, c = (points3[key] for key in triangle)
        centre = tuple((a[i] + b[i] + c[i]) / 3.0 for i in range(3))
        ball = (
            _ball_centre(surface, centre)  # type: ignore[arg-type]
            if cone is None
            else (_cone_inward(cone, centre), 0.0)  # type: ignore[arg-type]
        )
        if ball is None:
            return False
        first = tuple(b[i] - a[i] for i in range(3))
        second = tuple(c[i] - a[i] for i in range(3))
        normal = (
            first[1] * second[2] - first[2] * second[1],
            first[2] * second[0] - first[0] * second[2],
            first[0] * second[1] - first[1] * second[0],
        )
        facing = sum(normal[i] * (centre[i] - ball[0][i]) for i in range(3))
        if not math.isfinite(facing) or facing == 0.0:
            return False
        senses.add(facing > 0.0)
    return len(senses) == 1


def _in_circle(a: Vec2, b: Vec2, c: Vec2, d: Vec2) -> bool:
    """True when d lies inside the circle of the counterclockwise a, b, c."""
    rows = [(p[0] - d[0], p[1] - d[1]) for p in (a, b, c)]
    squares = [x * x + y * y for x, y in rows]
    determinant = (
        rows[0][0] * (rows[1][1] * squares[2] - squares[1] * rows[2][1])
        - rows[0][1] * (rows[1][0] * squares[2] - squares[1] * rows[2][0])
        + squares[0] * (rows[1][0] * rows[2][1] - rows[1][1] * rows[2][0])
    )
    return determinant > 1e-12


def _refine_in_angles(
    clipped: list[tuple[int, int, int]], points: list[Vec2], limit: float
) -> list[tuple[int, int, int]] | None:
    """Delaunay flips and midpoint splits of the inner edges of a polygon.

    ``clipped`` triangulates the polygon of the first points, each triangle
    counterclockwise. Inner edges are flipped to the Delaunay choice, and one
    that still spans more than ``limit`` is split; ``points`` grows with the
    midpoints. The edges of the polygon stay as they are, so a polygon with
    an edge far longer than ``limit`` can use up the points and give None.
    """
    count = len(points)
    triangles: dict[int, tuple[int, int, int]] = {}
    owners: dict[tuple[int, int], int] = {}
    pending: list[tuple[int, int]] = []
    serial = 0

    def add(triangle: tuple[int, int, int]) -> None:
        nonlocal serial
        triangles[serial] = triangle
        for i in range(3):
            owners[triangle[i], triangle[(i + 1) % 3]] = serial
            pending.append((triangle[i], triangle[(i + 1) % 3]))
        serial += 1

    def remove(number: int) -> None:
        triangle = triangles.pop(number)
        for i in range(3):
            del owners[triangle[i], triangle[(i + 1) % 3]]

    def apex(number: int, a: int, b: int) -> int:
        return next(index for index in triangles[number] if index not in (a, b))

    def flip() -> None:
        budget = 64 * (len(points) + 16)
        while pending and budget:
            a, b = pending.pop()
            if (a, b) not in owners or (b, a) not in owners:
                continue
            left, right = owners[a, b], owners[b, a]
            c, d = apex(left, a, b), apex(right, a, b)
            if (
                _orientation(points[c], points[a], points[d]) <= 1e-12
                or _orientation(points[d], points[b], points[c]) <= 1e-12
                or (d, c) in owners
                or (c, d) in owners
                or not _in_circle(points[a], points[b], points[c], points[d])
            ):
                continue
            budget -= 1
            remove(left)
            remove(right)
            add((c, a, d))
            add((d, b, c))
        pending.clear()

    for triangle in clipped:
        add(triangle)
    flip()
    while True:
        longest, split = limit * (1.0 + 1e-9), None
        # In the order of the triangles, so that a tie is broken the same way.
        for a, b in (
            (triangle[i], triangle[(i + 1) % 3])
            for triangle in triangles.values()
            for i in range(3)
        ):
            if (b, a) not in owners:
                continue
            span = max(
                abs(points[a][0] - points[b][0]), abs(points[a][1] - points[b][1])
            )
            if span > longest:
                longest, split = span, (a, b)
        if split is None:
            return [triangles[number] for number in sorted(triangles)]
        if len(points) - count >= MAX_FACE_VERTICES:
            return None
        a, b = split
        middle = len(points)
        points.append(
            (0.5 * (points[a][0] + points[b][0]), 0.5 * (points[a][1] + points[b][1]))
        )
        for first, second in ((a, b), (b, a)):
            number = owners[first, second]
            other = apex(number, a, b)
            remove(number)
            add((first, middle, other))
            add((middle, second, other))
        flip()


def _triangulate_curved_polygon(
    face_id: int,
    surface: tuple[int, bytes],
    loop: _Face,
    coordinates: dict[int, Vec3],
) -> (
    tuple[
        list[tuple[tuple[str, int, int], ...]],
        dict[tuple[str, int, int], Vec3],
    ]
    | None
):
    """Triangulate a torus or cone face that no strip or patch takes.

    The loop must be one simple polygon in (u, v). It is ear clipped, and
    then the inner edges that span more than two arc steps are split, with
    the new points on the surface. No edge of the loop is split, so the
    neighbouring faces keep the same points. Measured on ``fou``: a fillet
    with a notch in one side, and cone faces under a conic rim.
    """
    order = _cycle_edge_order(loop.edges)
    if surface[0] == TORUS:
        basis = _torus_basis(surface[1])
        if basis is None:
            return None
        major, minor = basis[4], basis[-1]
        evaluate = _torus_point
        turns = (2.0 * math.pi * major, 2.0 * math.pi * minor)
    elif surface[0] == CONE:
        basis = _cone_basis(surface[1])
        if basis is None:
            return None
        major = minor = basis[6]
        evaluate = _cone_point
        turns = (2.0 * math.pi * major, 0.0)
    else:
        return None
    if order is None:
        return None
    keys: list[tuple[str, int, int]] = []
    uvs: list[Vec2] = []
    points3: dict[tuple[str, int, int], Vec3] = {}
    for edge, forward in order:
        entries = _edge_entries(edge, coordinates)
        if not forward:
            entries.reverse()
        for key, point, _uv in entries[:-1]:
            uv = (
                _fillet_uv(surface, point)
                if surface[0] == TORUS
                else _cone_uv(basis, point)
            )
            if uv is None or math.isnan(uv[0]):
                return None
            u, v = uv
            if uvs:
                u = _unwrap(u, uvs[-1][0], turns[0])
                if turns[1]:
                    v = _unwrap(v, uvs[-1][1], turns[1])
            points3[key] = point
            keys.append(key)
            uvs.append((u, v))
    # The same bound as the other polygon route: ear clipping is not linear.
    if not 3 <= len(keys) <= MAX_FACE_VERTICES or len(set(keys)) != len(keys):
        return None
    # The walk must close in (u, v) too: no turn around an axis.
    closing = (
        _unwrap(uvs[0][0], uvs[-1][0], turns[0]),
        _unwrap(uvs[0][1], uvs[-1][1], turns[1]) if turns[1] else uvs[0][1],
    )
    if math.dist(closing, uvs[0]) > 1e-6 * max(turns):
        return None
    if not _is_simple_polygon2d(uvs):
        return None
    ids = list(range(len(uvs)))
    if _signed_area(uvs) < 0.0:
        ids.reverse()
    # A greedy scan can end with one straight side left over; another start
    # corner clears it.
    clipped = None
    for start in range(0, len(ids), max(1, len(ids) // 32)):
        turned = ids[start:] + ids[:start]
        clipped = _ear_clip([uvs[index] for index in turned], turned)
        if clipped is not None:
            break
    if clipped is None:
        return None
    angles = [(u / major, v / minor) for u, v in uvs]
    triangles = _refine_in_angles(clipped, angles, 2.0 * _ARC_STEP_RAD)
    if triangles is None:
        return None
    inner: dict[tuple[str, int, int], Vec3] = {}
    for angle in angles[len(keys) :]:
        point = evaluate(basis, angle[0] * major, angle[1] * minor)
        if point is None:
            return None
        key = ("f", face_id, len(inner))
        inner[key] = points3[key] = point
        keys.append(key)
    keyed = [tuple(keys[index] for index in triangle) for triangle in triangles]
    if not _one_sense(surface, keyed, points3):
        return None
    return keyed, inner


def _solve_vertex_coordinates(
    faces: list[_Face],
) -> tuple[dict[int, Vec3], float] | None:
    edges = [edge for face in faces for edge in face.edges]
    scale = max(
        1.0,
        *(
            abs(value)
            for edge in edges
            for point in (edge.p0, edge.p1)
            for value in point
        ),
    )
    # Writer rounding across independently stored surface records
    # (measured on Jack_Branch_3: the same vertex computed from a
    # cylinder record and a plane record agree only to ~8e-8 relative
    # to the model scale) dwarfs the ulp-level agreement of records
    # from a single feature, so the assignment tolerance carries a
    # relative floor well below the next measured inconsistency
    # group (per-vertex disagreement above 1e-3 in the Dev census).
    tolerance = max(64.0 * math.ulp(scale), 1e-7 * scale)
    solutions: list[dict[int, Vec3]] = []
    pending = [(0, {})]
    nodes = 0
    while pending and nodes < MAX_ASSIGNMENT_NODES and len(solutions) < 2:
        index, known = pending.pop()
        nodes += 1
        if index == len(edges):
            solutions.append(known)
            continue
        edge = edges[index]
        options = (
            ((edge.v0, edge.p0), (edge.v1, edge.p1)),
            ((edge.v0, edge.p1), (edge.v1, edge.p0)),
        )
        for assignment in reversed(options):
            updated = dict(known)
            consistent = True
            for vertex_id, point in assignment:
                prior = updated.get(vertex_id)
                if prior is not None and math.dist(prior, point) > tolerance:
                    consistent = False
                    break
                if prior is None:
                    updated[vertex_id] = point
            if consistent:
                pending.append((index + 1, updated))

    if pending or len(solutions) != 1:
        return None
    return solutions[0], tolerance


def _newell_normal(points: list[Vec3]) -> Vec3 | None:
    if len(points) < 3:
        return None
    normal = [0.0, 0.0, 0.0]
    for first, second in zip(points, points[1:] + points[:1], strict=True):
        normal[0] += (first[1] - second[1]) * (first[2] + second[2])
        normal[1] += (first[2] - second[2]) * (first[0] + second[0])
        normal[2] += (first[0] - second[0]) * (first[1] + second[1])
    if not all(math.isfinite(value) for value in normal):
        return None
    if sum(value * value for value in normal) == 0.0:
        return None
    return tuple(normal)  # type: ignore[return-value]


def _is_planar_polygon(points: list[Vec3], tolerance: float) -> bool:
    normal = _newell_normal(points)
    if normal is None:
        return False
    origin = points[0]
    norm = math.sqrt(sum(value * value for value in normal))
    return all(
        abs(sum(normal[i] * (point[i] - origin[i]) for i in range(3)))
        <= tolerance * norm
        for point in points
    )


def _is_simple_polygon2d(points: list[Vec2]) -> bool:
    """No proper crossing between nonadjacent segments."""
    count = len(points)
    for first in range(count):
        first_start = points[first]
        first_end = points[(first + 1) % count]
        for second in range(first + 1, count):
            if second == first + 1 or (first == 0 and second == count - 1):
                continue
            if _segments_cross(
                first_start,
                first_end,
                points[second],
                points[(second + 1) % count],
            ):
                return False
    return True


def _is_convex_polygon(points: list[Vec3], tolerance: float) -> bool:
    normal = _newell_normal(points)
    if normal is None:
        return False
    axis = max(range(3), key=lambda index: abs(normal[index]))
    projected = [
        tuple(point[index] for index in range(3) if index != axis) for point in points
    ]
    scale = max(1.0, *(abs(value) for point in projected for value in point))
    epsilon = tolerance * scale
    turns = []
    for index in range(len(projected)):
        a = projected[index - 1]
        b = projected[index]
        c = projected[(index + 1) % len(projected)]
        turn = (b[0] - a[0]) * (c[1] - b[1]) - (b[1] - a[1]) * (c[0] - b[0])
        if abs(turn) <= epsilon:
            return False
        turns.append(turn > 0.0)
    if len(set(turns)) != 1:
        return False
    origin = points[0]
    norm = math.sqrt(sum(value * value for value in normal))
    return all(
        abs(sum(normal[i] * (point[i] - origin[i]) for i in range(3)))
        <= tolerance * norm
        for point in points
    )


def _one_triangle_component(triangles: list[Triangle]) -> bool:
    if not triangles:
        return False
    disjoint = mesh.DisjointSet(len(triangles))
    owners: dict[tuple[int, int], int] = {}
    for triangle_index, (a, b, c) in enumerate(triangles):
        for first, second in ((a, b), (b, c), (c, a)):
            edge = mesh.edge_key(first, second)
            prior = owners.setdefault(edge, triangle_index)
            disjoint.union(prior, triangle_index)
    return len({disjoint.find(index) for index in range(len(triangles))}) == 1


def _project(point: Vec3, origin: Vec3, u_axis: Vec3, v_axis: Vec3) -> Vec2:
    delta = tuple(point[i] - origin[i] for i in range(3))
    return (
        sum(delta[i] * u_axis[i] for i in range(3)),
        sum(delta[i] * v_axis[i] for i in range(3)),
    )


def _signed_area(points2: list[Vec2]) -> float:
    return 0.5 * sum(
        points2[index][0] * points2[(index + 1) % len(points2)][1]
        - points2[(index + 1) % len(points2)][0] * points2[index][1]
        for index in range(len(points2))
    )


def _point_in_polygon(point: Vec2, polygon: list[Vec2]) -> bool:
    """Strict ray-casting membership; boundary points measure outside."""
    x, y = point
    inside = False
    for index in range(len(polygon)):
        x1, y1 = polygon[index]
        x2, y2 = polygon[(index + 1) % len(polygon)]
        if (y1 > y) != (y2 > y):
            x_cross = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < x_cross:
                inside = not inside
    return inside


def _orientation(a: Vec2, b: Vec2, c: Vec2) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _segments_cross(first: Vec2, second: Vec2, third: Vec2, fourth: Vec2) -> bool:
    """Proper crossings only; collinear touches are not crossings."""
    d1 = _orientation(third, fourth, first)
    d2 = _orientation(third, fourth, second)
    d3 = _orientation(first, second, third)
    d4 = _orientation(first, second, fourth)
    return ((d1 > 0.0) != (d2 > 0.0)) and ((d3 > 0.0) != (d4 > 0.0))


def _point_on_segment(point: Vec2, start: Vec2, end: Vec2) -> bool:
    if _orientation(start, end, point) != 0.0:
        return False
    return min(start[0], end[0]) <= point[0] <= max(start[0], end[0]) and min(
        start[1], end[1]
    ) <= point[1] <= max(start[1], end[1])


def _triangulate_loops(
    polygons: list[tuple[list[int], list[Vec2], float]],
) -> list[tuple[int, int, int]] | None:
    """Triangulate one face: the largest loop is the outer boundary.

    Every other loop must be a convex hole strictly inside it, pairwise
    disjoint from the remaining holes. Holes are bridged into the outer
    loop one at a time and the merged weakly-simple polygon is ear
    clipped; the result must reproduce outer-minus-holes area exactly.
    """
    ordered = sorted(polygons, key=lambda polygon: -polygon[2])
    outer_ids, outer_points, outer_area = ordered[0]
    holes = ordered[1:]
    if any(hole_area >= outer_area for _, _, hole_area in holes):
        return None
    for hole_ids, hole_points, _ in holes:
        if not all(_point_in_polygon(point, outer_points) for point in hole_points):
            return None
    for index, (_, first_points, _) in enumerate(holes):
        for second_points in (hole[1] for hole in holes[index + 1 :]):
            if any(
                _point_in_polygon(point, second_points) for point in first_points
            ) or any(
                _segments_cross(
                    first_points[i],
                    first_points[(i + 1) % len(first_points)],
                    second_points[j],
                    second_points[(j + 1) % len(second_points)],
                )
                for i in range(len(first_points))
                for j in range(len(second_points))
            ):
                return None

    if _signed_area(outer_points) < 0.0:
        outer_ids = outer_ids[::-1]
        outer_points = outer_points[::-1]
    merged_ids = list(outer_ids)
    merged_points = list(outer_points)
    hole_polygons = [points for _, points, _ in holes]
    for hole_ids, hole_points, _ in holes:
        if _signed_area(hole_points) > 0.0:
            hole_ids = hole_ids[::-1]
            hole_points = hole_points[::-1]
        merged = _bridge_hole(
            merged_ids,
            merged_points,
            outer_points,
            hole_polygons,
            hole_ids,
            hole_points,
        )
        if merged is None:
            return _triangulate_loops_visible(ordered)
        merged_ids, merged_points = merged

    # Fan when the loop is convex and some corner fans without a
    # degenerate triangle: collinear parameter-space points on a
    # straight UV edge (arc subdivisions of a cylinder face) stall
    # ear clipping, while their 3D triangles are valid and carry the
    # shared rim edges the adjacent faces need. The first corner is
    # tried first; a corner collinear with a straight edge's
    # intermediate vertices (measured on Jack_Branch_3 face 1758)
    # fans a sliver, so later corners are tried before falling back
    # to ear clipping.
    fan_scale = max(1.0, *(abs(value) for point in merged_points for value in point))
    fan_epsilon = 1e-9 * fan_scale * fan_scale
    triangles = None
    if not holes and _is_convex_polygon2d(outer_points):
        for centre in range(len(merged_ids)):
            rotated_points = merged_points[centre:] + merged_points[:centre]
            if all(
                _orientation(
                    rotated_points[0], rotated_points[index], rotated_points[index + 1]
                )
                > fan_epsilon
                for index in range(1, len(rotated_points) - 1)
            ):
                rotated_ids = merged_ids[centre:] + merged_ids[:centre]
                triangles = [
                    (rotated_ids[0], rotated_ids[index], rotated_ids[index + 1])
                    for index in range(1, len(rotated_ids) - 1)
                ]
                break
    if triangles is None:
        triangles = _ear_clip(merged_points, merged_ids)
    if triangles is not None and _reproduces_area(triangles, ordered):
        return triangles
    return _triangulate_loops_visible(ordered) if holes else None


def _reproduces_area(
    triangles: list[tuple[int, int, int]],
    polygons: list[tuple[list[int], list[Vec2], float]],
) -> bool:
    """True when the triangles cover the outer loop's area minus the holes'."""
    points_by_id: dict[int, Vec2] = {}
    for ids, points, _ in polygons:
        points_by_id.update(zip(ids, points, strict=True))
    triangulated_area = sum(
        abs(_signed_area([points_by_id[a], points_by_id[b], points_by_id[c]]))
        for a, b, c in triangles
    )
    expected_area = polygons[0][2] - sum(area for _, _, area in polygons[1:])
    return abs(triangulated_area - expected_area) <= max(
        1e-9 * triangulated_area, 1e-9
    )


def _bridge_hole_visible(
    merged_ids: list[int],
    merged_points: list[Vec2],
    outer_points: list[Vec2],
    remaining_holes: list[list[Vec2]],
    hole_ids: list[int],
    hole_points: list[Vec2],
) -> tuple[list[int], list[Vec2]] | None:
    """Bridge one hole at its rightmost vertex to a mutually visible vertex.

    Unlike :func:`_bridge_hole` the segment is tested against every hole not
    merged yet, so a bridge never crosses a hole. Only used when the present
    path returns no triangulation.
    """
    hole_start = max(
        range(len(hole_points)),
        key=lambda index: (hole_points[index][0], hole_points[index][1]),
    )
    hole_point = hole_points[hole_start]
    rotated_ids = [
        hole_ids[(hole_start + i) % len(hole_ids)] for i in range(len(hole_ids))
    ]
    rotated_points = [
        hole_points[(hole_start + i) % len(hole_points)]
        for i in range(len(hole_points))
    ]
    candidates = sorted(
        range(len(merged_points)),
        key=lambda index: math.dist(merged_points[index], hole_point),
    )
    for bridge_index in candidates:
        bridge_point = merged_points[bridge_index]
        if bridge_point == hole_point:
            continue
        midpoint = (
            (hole_point[0] + bridge_point[0]) / 2.0,
            (hole_point[1] + bridge_point[1]) / 2.0,
        )
        if not _point_in_polygon(midpoint, outer_points):
            continue
        if _segment_blocked(hole_point, bridge_point, merged_points, bridge_index):
            continue
        if _segment_blocked(hole_point, bridge_point, hole_points, hole_start):
            continue
        blocked = False
        for hole in remaining_holes:
            if any(
                _segments_cross(
                    hole_point,
                    bridge_point,
                    hole[index],
                    hole[(index + 1) % len(hole)],
                )
                for index in range(len(hole))
            ) or any(
                _point_on_segment(point, hole_point, bridge_point)
                for point in hole
                if point not in (hole_point, bridge_point)
            ):
                blocked = True
                break
        if blocked:
            continue
        return (
            merged_ids[: bridge_index + 1]
            + rotated_ids
            + [rotated_ids[0], merged_ids[bridge_index]]
            + merged_ids[bridge_index + 1 :],
            merged_points[: bridge_index + 1]
            + rotated_points
            + [hole_point, bridge_point]
            + merged_points[bridge_index + 1 :],
        )
    return None


def _triangulate_loops_visible(
    ordered: list[tuple[list[int], list[Vec2], float]],
) -> list[tuple[int, int, int]] | None:
    """Fallback: bridge the holes rightmost-first, then ear clip."""
    outer_ids, outer_points, _ = ordered[0]
    holes = ordered[1:]
    if _signed_area(outer_points) < 0.0:
        outer_ids = outer_ids[::-1]
        outer_points = outer_points[::-1]
    remaining = sorted(
        holes,
        key=lambda polygon: -max(point[0] for point in polygon[1]),
    )
    remaining_points = [points for _, points, _ in remaining]
    merged_ids = list(outer_ids)
    merged_points = list(outer_points)
    for index, (hole_ids, hole_points, _) in enumerate(remaining):
        if _signed_area(hole_points) > 0.0:
            hole_ids = hole_ids[::-1]
            hole_points = hole_points[::-1]
        merged = _bridge_hole_visible(
            merged_ids,
            merged_points,
            outer_points,
            remaining_points[index + 1 :],
            hole_ids,
            hole_points,
        )
        if merged is None:
            return None
        merged_ids, merged_points = merged
    triangles = _ear_clip(merged_points, merged_ids)
    if triangles is None or not _reproduces_area(triangles, ordered):
        return None
    return triangles


def _bridge_hole(
    merged_ids: list[int],
    merged_points: list[Vec2],
    outer_points: list[Vec2],
    hole_polygons: list[list[Vec2]],
    hole_ids: list[int],
    hole_points: list[Vec2],
) -> tuple[list[int], list[Vec2]] | None:
    """Splice one clockwise hole into the merged polygon by a bridge."""
    hole_start = max(
        range(len(hole_points)),
        key=lambda index: (hole_points[index][0], hole_points[index][1]),
    )
    hole_point = hole_points[hole_start]
    rotated_ids = [
        hole_ids[(hole_start + i) % len(hole_ids)] for i in range(len(hole_ids))
    ]
    rotated_points = [
        hole_points[(hole_start + i) % len(hole_points)]
        for i in range(len(hole_points))
    ]
    candidates = sorted(
        range(len(merged_points)),
        key=lambda index: math.dist(merged_points[index], hole_point),
    )
    for bridge_index in candidates:
        bridge_point = merged_points[bridge_index]
        if bridge_point == hole_point:
            continue
        midpoint = (
            (hole_point[0] + bridge_point[0]) / 2.0,
            (hole_point[1] + bridge_point[1]) / 2.0,
        )
        if not _point_in_polygon(midpoint, outer_points):
            continue
        if any(_point_in_polygon(midpoint, hole) for hole in hole_polygons):
            continue
        if _segment_blocked(hole_point, bridge_point, merged_points, bridge_index):
            continue
        if _segment_blocked(hole_point, bridge_point, hole_points, hole_start):
            continue
        return (
            merged_ids[: bridge_index + 1]
            + rotated_ids
            + [rotated_ids[0], merged_ids[bridge_index]]
            + merged_ids[bridge_index + 1 :],
            merged_points[: bridge_index + 1]
            + rotated_points
            + [hole_point, bridge_point]
            + merged_points[bridge_index + 1 :],
        )
    return None


def _segment_blocked(
    start: Vec2, end: Vec2, polygon: list[Vec2], endpoint_index: int
) -> bool:
    """True when a bridge segment crosses or passes through the polygon."""
    count = len(polygon)
    for index in range(count):
        if index in (endpoint_index, (endpoint_index - 1) % count):
            continue
        if _segments_cross(start, end, polygon[index], polygon[(index + 1) % count]):
            return True
    return any(
        _point_on_segment(point, start, end)
        for index, point in enumerate(polygon)
        if index != endpoint_index and point != start and point != end
    )


def _ear_clip(
    points: list[Vec2], vertex_ids: list[int]
) -> list[tuple[int, int, int]] | None:
    """Ear-clip, retrying rotations when the result has a sliver.

    The greedy scan can leave three collinear points as the final
    triangle (a near-degenerate sliver whose neighbours would have
    clipped cleanly in another order; measured on Jack_Branch_3
    face 1758). Rotating the polygon start changes the scan order;
    the first clean result wins, and the original result is kept
    when no rotation cleans up.
    """
    result = _ear_clip_once(points, vertex_ids)
    scale = max(1.0, *(abs(value) for point in points for value in point))
    epsilon = 1e-9 * scale * scale
    point_by_id = dict(zip(vertex_ids, points, strict=True))

    def clean(triangles: list[tuple[int, int, int]]) -> bool:
        return all(
            _orientation(point_by_id[a], point_by_id[b], point_by_id[c]) > epsilon
            for a, b, c in triangles
        )

    if result is not None and clean(result):
        return result
    n = len(points)
    min_x = min(p[0] for p in points)
    max_x = max(p[0] for p in points)
    min_y = min(p[1] for p in points)
    max_y = max(p[1] for p in points)
    # Only a first scan that succeeded can be returned without rotating.
    for i in range(n) if result is not None else ():
        a = points[i]
        b = points[(i + 1) % n]
        dx = b[0] - a[0]
        dy = b[1] - a[1]
        best_x = min_x if dy >= 0.0 else max_x
        best_y = max_y if dx >= 0.0 else min_y
        if dx * (best_y - a[1]) - dy * (best_x - a[0]) <= epsilon:
            return result
    for rotation in range(1, n):
        rotated = _ear_clip_once(points, vertex_ids, rotation)
        if rotated is not None:
            if clean(rotated):
                return rotated
            if result is None:
                result = rotated
    return result


def _ear_clip_once(
    points: list[Vec2],
    vertex_ids: list[int],
    start_offset: int = 0,
) -> list[tuple[int, int, int]] | None:
    n = len(points)
    if n < 3:
        return None
    # Ears must clear the same collinearity threshold as the convex
    # test: writer noise can make a collinear intermediate vertex
    # look like a sliver ear (measured on Jack_Branch_3 face 1758),
    # which then emits a near-degenerate triangle instead of
    # clipping the neighbouring corner first.
    scale = max(1.0, *(abs(value) for point in points for value in point))
    epsilon = 1e-9 * scale * scale

    prev_idx = [(i - 1) % n for i in range(n)]
    next_idx = [(i + 1) % n for i in range(n)]
    alive = [True] * n
    reflex: set[int] = {
        i
        for i in range(n)
        if _orientation(points[prev_idx[i]], points[i], points[next_idx[i]]) <= epsilon
    }

    head = start_offset % n
    remaining_count = n
    triangles: list[tuple[int, int, int]] = []
    guard = 0
    while remaining_count > 3:
        guard += 1
        if guard > n * n + 16:
            return None
        clipped = False
        current = head
        for _ in range(remaining_count):
            previous = prev_idx[current]
            following = next_idx[current]
            a = points[previous]
            b = points[current]
            c = points[following]
            if _orientation(a, b, c) <= epsilon:
                current = following
                continue
            min_x = min(a[0], b[0], c[0])
            max_x = max(a[0], b[0], c[0])
            min_y = min(a[1], b[1], c[1])
            max_y = max(a[1], b[1], c[1])
            blocked = False
            for index in reflex:
                if index == previous or index == current or index == following:
                    continue
                p = points[index]
                if p[0] < min_x or p[0] > max_x or p[1] < min_y or p[1] > max_y:
                    continue
                if (
                    _orientation(a, b, p) > 0.0
                    and _orientation(b, c, p) > 0.0
                    and _orientation(c, a, p) > 0.0
                ):
                    blocked = True
                    break
            if blocked:
                current = following
                continue
            triangles.append(
                (vertex_ids[previous], vertex_ids[current], vertex_ids[following])
            )
            next_idx[previous] = following
            prev_idx[following] = previous
            alive[current] = False
            reflex.discard(current)
            if current == head:
                head = following
            remaining_count -= 1
            for neighbor in (previous, following):
                if (
                    _orientation(
                        points[prev_idx[neighbor]],
                        points[neighbor],
                        points[next_idx[neighbor]],
                    )
                    <= epsilon
                ):
                    reflex.add(neighbor)
                else:
                    reflex.discard(neighbor)
            clipped = True
            break
        if not clipped:
            return None
    if remaining_count < 3 or not alive[head]:
        return None
    i0 = head
    i1 = next_idx[i0]
    i2 = next_idx[i1]
    triangles.append((vertex_ids[i0], vertex_ids[i1], vertex_ids[i2]))
    if _orientation(points[i0], points[i1], points[i2]) <= 0.0:
        return None
    return triangles


def _orient_shell(
    indexed_faces: list[list[Triangle]],
) -> list[Triangle] | None:
    """Flip whole faces until every shared edge runs in opposite senses."""
    edge_faces: dict[tuple[int, int], list[tuple[int, tuple[int, int]]]] = (
        collections.defaultdict(list)
    )
    for face_index, triangles in enumerate(indexed_faces):
        for triangle in triangles:
            for first, second in (
                (triangle[0], triangle[1]),
                (triangle[1], triangle[2]),
                (triangle[2], triangle[0]),
            ):
                key = (first, second) if first < second else (second, first)
                edge_faces[key].append((face_index, (first, second)))
    adjacency: dict[int, list[tuple[int, int]]] = collections.defaultdict(list)
    for uses in edge_faces.values():
        if len(uses) != 2:
            continue
        (first_face, first_direction), (second_face, second_direction) = uses
        if first_face == second_face:
            continue
        different_parity = 1 if first_direction == second_direction else 0
        adjacency[first_face].append((second_face, different_parity))
        adjacency[second_face].append((first_face, different_parity))
    parity: dict[int, int] = {}
    for start in range(len(indexed_faces)):
        if start in parity:
            continue
        parity[start] = 0
        stack = [start]
        while stack:
            face = stack.pop()
            for neighbour, different_parity in adjacency[face]:
                wanted = parity[face] ^ different_parity
                if neighbour in parity:
                    if parity[neighbour] != wanted:
                        return None
                else:
                    parity[neighbour] = wanted
                    stack.append(neighbour)
    triangles: list[Triangle] = []
    for face_index, face_triangles in enumerate(indexed_faces):
        for triangle in face_triangles:
            triangles.append(
                (triangle[0], triangle[2], triangle[1])
                if parity[face_index]
                else triangle
            )
    return triangles
