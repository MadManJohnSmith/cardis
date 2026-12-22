"""Give a face made of facets the curved surface that the file stores (#1217).

The mesh of a small sphere, torus, cylinder or cone can reach the writer as
many flat faces, or as narrow strips that fit a cylinder.  Every vertex is on
the fitted surface, so Rules 1 to 3 let it pass, but between the vertices it
is not the surface of the model (dyn-901 counted 49 such parts).

The E5 records of the file have the true surfaces, the planes too.  A triangle
is *false* when its corners are on a stored curved surface that it follows,
its face is somewhere else between the corners, and that face is not a stored
plane.
:func:`stored_pieces` collects the false triangles of each stored surface with
their neighbours on the same one, and :func:`join_facets` makes one face of
each piece.  The emitter keeps the result only when the writer takes it.
"""

from __future__ import annotations

import dataclasses
import math
import struct
from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Any

from catpart.brep import surface_fit as sf
from catpart.brep.exact_types import FaceGroup, FaceSurface
from catpart.brep.stored_surfaces import StoredSurface, _stored_surface
from catpart.geometry import e5_planar

Point3 = tuple[float, float, float]
Plane = tuple[Point3, Point3]
Triangle = tuple[int, int, int]

#: A face this far from the stored surface, between its vertices, is false.
#: Twice the vertex gate, so that rounding in the file does not count.
APART_MM = 2e-3
#: Smallest cosine between a facet and the surface under it.  A flat end has
#: its corners on the cylinder too, but it stands across it.
FOLLOWS = 0.5
#: A flat face with more corners is a flat of the model: a facet has 3 or 4.
FACET_CORNERS = 4


def _plane(payload: bytes) -> Plane | None:
    """A point and the normal of a class-0xc8 plane, or None.

    ``e5_planar._plane_basis`` feeds the mesh and reads only the forms that it
    was measured on.  They all follow one law: byte 25 is a mask of the six
    numbers of the U and V axes that are zero and left out, as in the compact
    cylinder of :mod:`catpart.brep.stored_surfaces`.
    """
    basis = e5_planar._plane_basis(payload)
    if basis is not None:
        return basis[0], sf._cross(basis[1], basis[2])
    if len(payload) < 74 or payload[0] != 0x80 or payload[25] > 0x3F:
        return None
    absent = payload[25]
    count = 6 - absent.bit_count()
    if len(payload) != 74 + 8 * count:
        return None
    values = iter(struct.unpack_from(f"<{count + 2}d", payload, 26))
    axes = [0.0 if absent >> bit & 1 else next(values) for bit in range(6)]
    origin, u_axis, v_axis = struct.unpack_from("<3d", payload, 1), axes[:3], axes[3:]
    if (
        tuple(values) != (1.0, 1.0)
        or not all(map(math.isfinite, (*origin, *axes)))
        or abs(sf._dot(u_axis, u_axis) - 1.0) > 1e-9
        or abs(sf._dot(v_axis, v_axis) - 1.0) > 1e-9
        or abs(sf._dot(u_axis, v_axis)) > 1e-9
    ):
        return None
    return origin, sf._cross(u_axis, v_axis)


def read_e5_surfaces(data) -> tuple[tuple[StoredSurface, ...], tuple[Plane, ...]]:
    """The curved surfaces and the planes of the E5 records.

    A real flat on a shaft looks like a facet when its plane is not known. So
    a part with a plane record that cannot be read has no surfaces here, and
    the framed records are left out: no plane is read there.
    """
    curved: dict[Any, StoredSurface] = {}
    planes: dict[Plane, None] = {}
    for record_class, payload in (e5_planar._record_index(data) or {}).values():
        if record_class == e5_planar.PLANE:
            plane = _plane(payload)
            if plane is None:
                return (), ()
            planes[plane] = None
        elif (surface := _stored_surface(record_class, payload)) is not None:
            curved[surface.entity, *surface.params.values()] = surface
    return tuple(curved.values()), tuple(planes)


def _middles(corners: Sequence[Point3]) -> list[Point3]:
    """The middle of a triangle and of its three edges."""
    a, b, c = corners
    return [
        tuple(sum(values) / len(values) for values in zip(*points))  # type: ignore[misc]
        for points in ((a, b, c), (a, b), (b, c), (c, a))
    ]


def _as_stored(surface: FaceSurface) -> StoredSurface | None:
    """A fitted curved surface with the methods of a stored one."""
    params = surface.params
    if surface.entity == "SPHERICAL_SURFACE":
        return StoredSurface(surface.entity, params["center"], (0.0, 0.0, 1.0), params)
    if surface.entity in ("CYLINDRICAL_SURFACE", "CONICAL_SURFACE", "TOROIDAL_SURFACE"):
        return StoredSurface(surface.entity, params["origin"], params["axis"], params)
    return None


def _foot(surface: StoredSurface, point: Point3) -> Point3:
    """The point of the surface nearest to ``point``."""
    normal, distance = surface.normal(point), surface.distance(point)
    if normal is None:
        return point
    return min(
        (
            tuple(point[i] + step * normal[i] for i in range(3))
            for step in (distance, -distance)
        ),
        key=surface.distance,
    )  # type: ignore[return-value]


def _corner_count(vertices: Sequence[Point3], triangles: Sequence[Triangle]) -> int:
    """Boundary vertices of a face where the boundary turns."""
    sides = Counter(
        frozenset((triangle[i], triangle[i - 1])) for triangle in triangles for i in range(3)
    )
    beside = defaultdict(list)
    for side, count in sides.items():
        if count == 1 and len(side) == 2:
            a, b = side
            beside[a].append(b)
            beside[b].append(a)
    corners = 0
    for vertex, others in beside.items():
        if len(others) == 2:
            before, after = (
                sf._unit(sf._sub(vertices[other], vertices[vertex])) for other in others
            )
            if before and after and sf._dot(before, after) < -1.0 + 1e-9:
                continue
        corners += 1
    return corners


class _Mesh:
    """Which triangle is on which stored surface, each asked once."""

    def __init__(self, vertices, triangles, stored, tol_mm):
        self.vertices = vertices
        self.triangles = triangles
        self.stored = stored
        self.tol_mm = tol_mm
        self._near: dict[tuple[int, int], bool] = {}

    def corners(self, index: int) -> list[Point3]:
        return [self.vertices[ref] for ref in self.triangles[index]]

    def corners_on(self, index: int, number: int) -> bool:
        for ref in self.triangles[index]:
            near = self._near.get((ref, number))
            if near is None:
                near = self.stored[number].distance(self.vertices[ref]) <= self.tol_mm
                self._near[ref, number] = near
            if not near:
                return False
        return True

    def follows(self, index: int, number: int) -> bool:
        if not self.corners_on(index, number):
            return False
        corners = self.corners(index)
        facet = sf._unit(sf._triangle_cross(tuple(corners)))
        normal = self.stored[number].normal(_middles(corners)[0])
        return bool(facet and normal) and abs(sf._dot(facet, normal)) >= FOLLOWS

    def is_flat(self, index: int, number: int, planes: Sequence[Plane]) -> bool:
        """Whether a triangle between others of the surface is a stored flat.

        A triangle that closes a gap can be on a stored plane by chance, as one
        across a ball is on a plane through its centre. Then its third corner is
        on the short arc over its longest side.
        """
        corners = self.corners(index)
        if not any(
            all(
                abs(sf._dot(sf._sub(corner, origin), normal)) <= self.tol_mm
                for corner in corners
            )
            for origin, normal in planes
        ):
            return False
        if self.follows(index, number):
            return True
        side = max(math.dist(corners[i], corners[i - 1]) for i in range(3))
        height = math.hypot(*sf._triangle_cross(tuple(corners))) / side if side else 0.0
        rise = max(map(self.stored[number].distance, _middles(corners)[1:]))
        return height > rise + self.tol_mm


def stored_pieces(
    vertices: Sequence[Point3],
    groups: Sequence[FaceGroup],
    fitted: dict[Any, FaceSurface | None],
    stored: Sequence[StoredSurface],
    planes: Sequence[Plane],
    *,
    tol_mm: float,
) -> tuple[list[tuple[StoredSurface, list[int]]], list[Triangle], list[int]]:
    """The pieces with a false triangle, one per stored surface and region.

    Returns ``(surface, triangle indices)`` per piece, the flat triangle list
    the indices point into, and the group of each triangle.
    """
    triangles: list[Triangle] = []
    owner: list[int] = []
    for position, group in enumerate(groups):
        triangles += group.triangles
        owner += [position] * len(group.triangles)
    if not stored:
        return [], triangles, owner
    mesh = _Mesh(vertices, triangles, stored, tol_mm)

    #: false triangle -> the stored surfaces that it follows
    false: dict[int, list[int]] = {}
    #: group -> the stored surfaces that its fitted surface is on
    right: dict[int, set[int]] = defaultdict(set)
    #: groups that are neither a flat of the model nor on a stored surface
    loose: set[int] = set()
    first = 0
    for position, group in enumerate(groups):
        members = range(first, first + len(group.triangles))
        first = members.stop
        surface = fitted.get((group.face_id, group.component_id))
        if surface is None or not members:
            continue
        curved = _as_stored(surface)
        if curved is None and (
            surface.entity != "PLANE"
            or _corner_count(vertices, group.triangles) > FACET_CORNERS
            or any(
                all(
                    abs(sf._dot(sf._sub(vertices[ref], origin), normal)) <= tol_mm
                    for index in members
                    for ref in triangles[index]
                )
                for origin, normal in planes
            )
        ):
            continue
        loose.add(position)
        for index in members:
            if curved is not None and any(mesh.corners_on(index, n) for n in right[position]):
                continue
            numbers = [n for n in range(len(stored)) if mesh.follows(index, n)]
            if not numbers:
                continue
            middles = _middles(mesh.corners(index))
            if curved is not None:
                middles = [_foot(curved, point) for point in middles]
            same = {
                n
                for n in numbers
                if max(map(stored[n].distance, middles)) <= APART_MM
            }
            if same:
                right[position] |= same
            else:
                false[index] = numbers
        # One triangle of a cylinder can be on a torus that is tangent to it.
        if len(right.get(position, ())) > 1:
            on = {n: sum(mesh.corners_on(i, n) for i in members) for n in right[position]}
            right[position] = {n for n, count in on.items() if count == max(on.values())}
    if not false:
        return [], triangles, owner
    loose -= right.keys()

    beside: dict[frozenset[int], list[int]] = defaultdict(list)
    for index, triangle in enumerate(triangles):
        for i in range(3):
            beside[frozenset((triangle[i], triangle[i - 1]))].append(index)

    def neighbours(index: int) -> list[int]:
        triangle = triangles[index]
        return [
            other
            for i in range(3)
            for other in beside[frozenset((triangle[i], triangle[i - 1]))]
            if other != index
        ]

    pieces = []
    taken: set[int] = set()
    counts = Counter(number for numbers in false.values() for number in numbers)
    for number, _count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        for start in sorted(false):
            if start in taken or number not in false[start]:
                continue
            piece, waiting = {start}, [start]
            while waiting:
                for other in neighbours(waiting.pop()):
                    if other in piece or other in taken:
                        continue
                    if (
                        number in false.get(other, ())
                        or (owner[other] in loose and mesh.corners_on(other, number))
                        or (number in right[owner[other]] and mesh.follows(other, number))
                    ):
                        piece.add(other)
                        waiting.append(other)
            # A gap that the mesh closes with a triangle across the surface.
            for other in {other for index in piece for other in neighbours(index)} - piece:
                around = neighbours(other)
                if (
                    other not in taken
                    and len(around) == 3
                    and piece.issuperset(around)
                    and mesh.corners_on(other, number)
                    and not mesh.is_flat(other, number, planes)
                ):
                    piece.add(other)
            taken |= piece
            pieces.append((stored[number], sorted(piece)))

    # A face beside a piece takes its own stored surface too: a fitted radius
    # that is 1e-8 mm off no longer touches a torus that is tangent to it.
    members_of: dict[int, list[int]] = defaultdict(list)
    for index, position in enumerate(owner):
        members_of[position].append(index)
    whole = {owner[index] for index in taken}
    for position in sorted({owner[n] for index in taken for n in neighbours(index)} - whole):
        surface = fitted.get((groups[position].face_id, groups[position].component_id))
        for number in sorted(right.get(position, ())):
            if surface and stored[number].entity == surface.entity and all(
                mesh.corners_on(index, number) for index in members_of[position]
            ):
                pieces.append((stored[number], members_of[position]))
                break
    return pieces, triangles, owner


def join_facets(
    vertices: Sequence[Point3],
    groups: Sequence[FaceGroup],
    fitted: dict[Any, FaceSurface | None],
    pieces: Sequence[tuple[StoredSurface, list[int]]],
    triangles: Sequence[Triangle],
    owner: Sequence[int],
) -> tuple[tuple[FaceGroup, ...], dict[Any, FaceSurface | None]]:
    """The groups with each piece as one face on its stored surface."""
    taken = {index for _surface, piece in pieces for index in piece}
    rest: dict[int, list[Triangle]] = defaultdict(list)
    for index, triangle in enumerate(triangles):
        if index not in taken:
            rest[owner[index]].append(triangle)
    touched = {owner[index] for index in taken}
    out = [
        dataclasses.replace(group, triangles=tuple(rest[position]))
        if position in touched
        else group
        for position, group in enumerate(groups)
        if position not in touched or rest[position]
    ]
    surfaces = dict(fitted)
    ids = [group.face_id for group in groups if isinstance(group.face_id, int)]
    for face_id, (surface, piece) in enumerate(pieces, max(ids, default=-1) + 1):
        corners = [tuple(vertices[ref] for ref in triangles[index]) for index in piece]
        distances = [
            surface.distance(vertices[ref]) for ref in {r for i in piece for r in triangles[i]}
        ]
        group = dataclasses.replace(
            groups[owner[piece[0]]],
            face_id=face_id,
            triangles=tuple(triangles[index] for index in piece),
            stored_normal=None,
        )
        out.append(group)
        surfaces[face_id, group.component_id] = FaceSurface(
            entity=surface.entity,
            params=dict(surface.params),
            same_sense=sf._joint_axis_score(corners, surface.normal),
            provenance="decoded",
            rms_mm=math.sqrt(sum(d * d for d in distances) / len(distances)),
            max_mm=max(distances),
            curve_confirmed=True,
        )
    return tuple(out), surfaces
