"""Long-lived contracts for the bounded E5 planar-body export route.

The fixture is a CATPart-shaped byte stream assembled from the measured
class-1 -> class-8 -> class-0 face graph. The exporter may emit triangles
only when edge-use vertex IDs and bounded plane p-curves close as one
convex, closed shell; unresolved or unbounded variants remain unmeshed.
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import pytest

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import build_export, e5_planar, mesh
from catpart.schema import load_schema
from catpart.schema.validate import validate

import fixtures_gen


POINTS = (
    (-1.0, -1.0, -1.0),
    (1.0, -1.0, -1.0),
    (1.0, 1.0, -1.0),
    (-1.0, 1.0, -1.0),
    (-1.0, -1.0, 1.0),
    (1.0, -1.0, 1.0),
    (1.0, 1.0, 1.0),
    (-1.0, 1.0, 1.0),
)
FACES = (
    (0, 3, 2, 1),  # z-
    (4, 5, 6, 7),  # z+
    (0, 1, 5, 4),  # y-
    (3, 7, 6, 2),  # y+
    (0, 4, 7, 3),  # x-
    (1, 2, 6, 5),  # x+
)


def _ref(value: int) -> bytes:
    if value < 0x80:
        return bytes((0x80 + value,))
    if value <= 0xFFFF:
        return b"\x18" + struct.pack("<H", value)
    raise ValueError(
        "synthetic record IDs stay within the measured u16 reference dialect"
    )


def _refs(values: tuple[int, ...]) -> bytes:
    if len(values) > 0x7F:
        raise ValueError(
            "synthetic reference lists stay within the measured count dialect"
        )
    return bytes((0x80 + len(values),)) + b"".join(_ref(value) for value in values)


def _record(record_id: int, record_class: int, payload: bytes) -> bytes:
    return (
        b"\xe5\x0d\x03"
        + struct.pack("<HII", record_class, len(payload), record_id)
        + payload
    )


def _cube_part(
    *,
    native_end: float = 1.0,
    extra_link: bool = False,
    parameter_mismatch: bool = False,
    scale: float = 1.0,
    container: bytes = b"CATPrtCont",
    empty_before: bytes | None = None,
    duplicate_in: bytes | None = None,
) -> bytes:
    """Build a six-face cube using observed E5 reference and trailer forms."""
    records: list[bytes] = []
    # Start above the one-byte reference range to exercise the measured
    # 0x18 + u16 record-reference token in the positive route.
    next_id = 200
    points3 = tuple(tuple(scale * value for value in point) for point in POINTS)

    def alloc() -> int:
        nonlocal next_id
        value = next_id
        next_id += 1
        return value

    link_id, body_id = alloc(), alloc()
    face_ids = tuple(alloc() for _ in FACES)
    plane_ids = tuple(alloc() for _ in FACES)
    loop_ids = tuple(alloc() for _ in FACES)
    vertex_ids = tuple(alloc() for _ in POINTS)

    records.append(_record(link_id, 0x0001, _refs((body_id,))))
    records.append(
        _record(
            body_id,
            0x0008,
            _refs(face_ids) + bytes.fromhex("8601000100ffff0100ffffffff0100ffff"),
        )
    )
    if extra_link:
        records.append(_record(alloc(), 0x0001, _refs((body_id,))))

    for face_index, face_vertices in enumerate(FACES):
        plane_id = plane_ids[face_index]
        loop_id = loop_ids[face_index]
        points = [points3[index] for index in face_vertices]
        origin = points[0]
        u_delta = tuple(points[1][axis] - origin[axis] for axis in range(3))
        v_delta = tuple(points[3][axis] - origin[axis] for axis in range(3))
        u_length = math.sqrt(sum(value * value for value in u_delta))
        v_length = math.sqrt(sum(value * value for value in v_delta))
        u_axis = tuple(value / u_length for value in u_delta)
        v_axis = tuple(value / v_length for value in v_delta)
        plane_values = (
            *origin,
            *u_axis,
            *v_axis,
            1.0,
            1.0,
            -1_000_000.0,
            1_000_000.0,
            -1_000_000.0,
            1_000_000.0,
        )
        records.append(
            _record(plane_id, 0x00C8, b"\x80" + struct.pack("<15d", *plane_values))
        )

        edge_refs: list[int] = []
        for edge_index in range(4):
            start_index = face_vertices[edge_index]
            end_index = face_vertices[(edge_index + 1) % 4]
            start_point, end_point = points3[start_index], points3[end_index]
            start_local = (
                sum(
                    (start_point[axis] - origin[axis]) * u_axis[axis]
                    for axis in range(3)
                ),
                sum(
                    (start_point[axis] - origin[axis]) * v_axis[axis]
                    for axis in range(3)
                ),
            )
            end_local = (
                sum(
                    (end_point[axis] - origin[axis]) * u_axis[axis] for axis in range(3)
                ),
                sum(
                    (end_point[axis] - origin[axis]) * v_axis[axis] for axis in range(3)
                ),
            )
            pcurve_id, edge_id, curve_id = alloc(), alloc(), alloc()
            start_parameter_id, end_parameter_id = alloc(), alloc()
            pcurve = _refs((plane_id,)) + struct.pack(
                "<8d",
                *start_local,
                -6.637330037401465e302,
                end_local[0] - start_local[0],
                end_local[1] - start_local[1],
                0.0,
                native_end,
                1.0,
            )

            def parameter(value: float) -> bytes:
                paired_value = value + 1.0 if parameter_mismatch else value
                return (
                    _refs((curve_id, pcurve_id))
                    + b"\x02"
                    + struct.pack("<dI", value, 1)
                    + struct.pack("<dI", paired_value, 1)
                    + b"\x00\x00\x00"
                )

            edge_use = _refs(
                (
                    curve_id,
                    vertex_ids[start_index],
                    vertex_ids[end_index],
                    start_parameter_id,
                    end_parameter_id,
                )
            ) + (b"\x01\x00\x80" if edge_index % 2 else b"\x21")

            records.extend(
                (
                    _record(pcurve_id, 0x0096, pcurve),
                    _record(edge_id, 0x00FF, edge_use),
                    _record(curve_id, 0x00C0, _refs((pcurve_id,)) + b"\x00"),
                    _record(start_parameter_id, 0x000E, parameter(0.0)),
                    _record(end_parameter_id, 0x000E, parameter(native_end)),
                )
            )
            edge_refs.extend((pcurve_id, edge_id))

        loop_payload = _refs((*edge_refs, plane_id)) + bytes.fromhex(
            "8401000100ffffffff0100ffff010001000100010001000100ffff0100ffff0000"
        )
        records.append(_record(loop_id, 0x0209, loop_payload))
        face_tail = b"\x01\x00" if face_index % 2 == 0 else b"\xff\xff"
        records.append(
            _record(
                face_ids[face_index], 0x0000, _refs((plane_id, loop_id)) + face_tail
            )
        )

    body = b"".join(records)
    payload = b""
    if empty_before is not None:
        payload += fixtures_gen.storage_property_block(empty_before, b"CATContainer") + b"\x00" * 64
    payload += fixtures_gen.storage_property_block(container, b"CATContainer") + b"\x00" * 64 + body
    if duplicate_in is not None:
        payload += (
            fixtures_gen.storage_property_block(duplicate_in, b"CATContainer")
            + b"\x00" * 64
            + body
        )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def test_bounded_e5_body_exports_a_closed_mesh_that_passes_the_existing_l2_gate(
    tmp_path: Path,
) -> None:
    part = tmp_path / "bounded-planar-body.CATPart"
    part.write_bytes(_cube_part())

    summary = build_export(part, tmp_path / "bounded-planar-body.ply")
    validate(summary, load_schema("export-summary-v1"))
    l2 = _score_export(summary)

    assert l2["status"] == L2_PASS
    assert summary["vertex_count"] == 8
    assert summary["triangle_count"] == 12
    assert summary["degenerate_triangle_count"] == 0
    assert summary["mesh"] == {
        "edge_count": 18,
        "manifold": True,
        "closed": True,
        "oriented": True,
        "boundary_edge_count": 0,
    }
    assert summary["e5_planar_body"]["body_selection"] == "unique-largest-linked-body"
    assert summary["e5_planar_body"]["planar_faces_convex"] is True
    assert summary["warnings"][-1]["class"] == "e5-planar-body-meshed"


def test_e5_index_reads_catttrscont_when_catprtcont_is_empty() -> None:
    # Early files keep the standard B-rep stream in CATTTRSCont and leave
    # an empty CATPrtCont block before it (measured on Dev: dyn-857 census).
    # The same cube bytes decode only after the fallback is read.
    decoded = e5_planar.decode(
        _cube_part(container=b"CATTTRSCont", empty_before=b"CATPrtCont")
    )
    assert decoded is not None
    assert len(decoded.triangles) == 12


def test_e5_index_keeps_catprtcont_first_so_a_second_container_cannot_collide() -> None:
    # The fallback is read only when CATPrtCont yields no record: two copies
    # of the same body would repeat every record id, and a naive merge would
    # fail closed. The first container alone must still decode.
    data = _cube_part(duplicate_in=b"CATTTRSCont")
    decoded = e5_planar.decode(data)
    assert decoded is not None
    assert len(decoded.triangles) == 12


def test_e5_body_decoder_uses_the_catia_record_graph_and_keeps_edge_faces() -> None:
    decoded = e5_planar.decode(_cube_part())

    assert decoded is not None
    assert len(decoded.face_ids) == 6
    assert len(decoded.vertices) == 8
    assert len(decoded.triangles) == 12
    assert set(decoded.triangle_face_ids) == set(decoded.face_ids)
    stats = mesh.mesh_stats(decoded.triangles)
    assert stats.closed and stats.manifold and stats.oriented


def test_unbounded_pcurve_and_ambiguous_root_do_not_produce_a_mesh() -> None:
    assert e5_planar.decode(_cube_part(native_end=1_000_000.0)) is None
    assert e5_planar.decode(_cube_part(parameter_mismatch=True)) is None
    assert e5_planar.decode(_cube_part(scale=100_001.0)) is None


def test_large_ambiguous_endpoint_search_fails_closed_without_python_recursion() -> (
    None
):
    edge = e5_planar._Edge(
        v0=1,
        v1=2,
        p0=(0.0, 0.0, 0.0),
        p1=(1.0, 0.0, 0.0),
    )
    face = e5_planar._Face(face_id=3, edges=(edge,) * 1100)

    assert e5_planar._solve_vertex_coordinates([face]) is None


STEPPED_POINTS = (
    (-2.0, -1.0, 0.0),
    (2.0, -1.0, 0.0),
    (2.0, 1.0, 0.0),
    (-2.0, 1.0, 0.0),
    (-2.0, -1.0, 1.0),
    (2.0, -1.0, 1.0),
    (2.0, 1.0, 1.0),
    (-2.0, 1.0, 1.0),
    (-1.0, -0.5, 2.0),
    (1.0, -0.5, 2.0),
    (1.0, 0.5, 2.0),
    (-1.0, 0.5, 2.0),
    (-1.0, -0.5, 1.0),
    (1.0, -0.5, 1.0),
    (1.0, 0.5, 1.0),
    (-1.0, 0.5, 1.0),
)
# Each face is a list of loops; the base top face carries the boss
# footprint as a second (hole) loop, as in a fused stepped solid.
STEPPED_FACES = (
    ((3, 2, 1, 0),),
    ((0, 1, 5, 4),),
    ((3, 7, 6, 2),),
    ((0, 4, 7, 3),),
    ((1, 2, 6, 5),),
    ((4, 5, 6, 7), (12, 13, 14, 15)),
    ((12, 13, 9, 8),),
    ((15, 11, 10, 14),),
    ((12, 8, 11, 15),),
    ((13, 14, 10, 9),),
    ((8, 9, 10, 11),),
)


def _stepped_part(*, tie_largest_body: bool = False) -> bytes:
    """Build a fused base+boss part: three linked bodies, 11-face largest."""
    records: list[bytes] = []
    next_id = 200

    def alloc() -> int:
        nonlocal next_id
        value = next_id
        next_id += 1
        return value

    def body_tail(face_count: int) -> bytes:
        return (
            bytes((0x80 + face_count,))
            + b"\x01\x00"
            + b"\xff\xff" * face_count
            + b"\xff\xff"
        )

    face_ids = tuple(alloc() for _ in STEPPED_FACES)
    vertex_ids = tuple(alloc() for _ in STEPPED_POINTS)
    fused_id = alloc()
    records.append(
        _record(fused_id, 0x0008, _refs(face_ids) + body_tail(len(face_ids)))
    )
    records.append(_record(alloc(), 0x0001, _refs((fused_id,))))
    for subset in (face_ids[:6], face_ids[5:]):
        subset_id = alloc()
        records.append(
            _record(subset_id, 0x0008, _refs(subset) + body_tail(len(subset)))
        )
        records.append(_record(alloc(), 0x0001, _refs((subset_id,))))
    if tie_largest_body:
        tied_id = alloc()
        records.append(
            _record(tied_id, 0x0008, _refs(face_ids) + body_tail(len(face_ids)))
        )
        records.append(_record(alloc(), 0x0001, _refs((tied_id,))))

    for face_index, loops in enumerate(STEPPED_FACES):
        plane_id = alloc()
        outer = [STEPPED_POINTS[index] for index in loops[0]]
        origin = outer[0]
        u_delta = tuple(outer[1][axis] - origin[axis] for axis in range(3))
        v_delta = tuple(outer[-1][axis] - origin[axis] for axis in range(3))
        u_length = math.sqrt(sum(value * value for value in u_delta))
        v_length = math.sqrt(sum(value * value for value in v_delta))
        u_axis = tuple(value / u_length for value in u_delta)
        v_axis = tuple(value / v_length for value in v_delta)
        plane_values = (
            *origin,
            *u_axis,
            *v_axis,
            1.0,
            1.0,
            -1_000_000.0,
            1_000_000.0,
            -1_000_000.0,
            1_000_000.0,
        )
        records.append(
            _record(plane_id, 0x00C8, b"\x80" + struct.pack("<15d", *plane_values))
        )
        loop_ids: list[int] = []
        for loop in loops:
            edge_refs: list[int] = []
            for edge_index in range(len(loop)):
                start = STEPPED_POINTS[loop[edge_index]]
                end = STEPPED_POINTS[loop[(edge_index + 1) % len(loop)]]
                start_local = (
                    sum(
                        (start[axis] - origin[axis]) * u_axis[axis] for axis in range(3)
                    ),
                    sum(
                        (start[axis] - origin[axis]) * v_axis[axis] for axis in range(3)
                    ),
                )
                end_local = (
                    sum((end[axis] - origin[axis]) * u_axis[axis] for axis in range(3)),
                    sum((end[axis] - origin[axis]) * v_axis[axis] for axis in range(3)),
                )
                pcurve_id, edge_id, curve_id = alloc(), alloc(), alloc()
                start_parameter_id, end_parameter_id = alloc(), alloc()

                def parameter(value: float) -> bytes:
                    return (
                        _refs((curve_id, pcurve_id))
                        + b"\x02"
                        + struct.pack("<dI", value, 1)
                        + struct.pack("<dI", value, 1)
                        + b"\x00\x00\x00"
                    )

                pcurve = _refs((plane_id,)) + struct.pack(
                    "<8d",
                    *start_local,
                    -6.637330037401465e302,
                    end_local[0] - start_local[0],
                    end_local[1] - start_local[1],
                    0.0,
                    1.0,
                    1.0,
                )
                edge_use = (
                    _refs(
                        (
                            curve_id,
                            vertex_ids[loop[edge_index]],
                            vertex_ids[loop[(edge_index + 1) % len(loop)]],
                            start_parameter_id,
                            end_parameter_id,
                        )
                    )
                    + b"\x21"
                )
                records.extend(
                    (
                        _record(pcurve_id, 0x0096, pcurve),
                        _record(edge_id, 0x00FF, edge_use),
                        _record(curve_id, 0x00C0, _refs((pcurve_id,)) + b"\x00"),
                        _record(start_parameter_id, 0x000E, parameter(0.0)),
                        _record(end_parameter_id, 0x000E, parameter(1.0)),
                    )
                )
                edge_refs.extend((pcurve_id, edge_id))
            loop_id = alloc()
            loop_ids.append(loop_id)
            records.append(
                _record(
                    loop_id,
                    0x0209,
                    _refs((*edge_refs, plane_id))
                    + bytes.fromhex(
                        "8401000100ffffffff0100ffff010001000100010001000100ffff0100ffff0000"
                    ),
                )
            )
        records.append(
            _record(
                face_ids[face_index],
                0x0000,
                _refs((plane_id, *loop_ids)) + b"\x01\x00",
            )
        )

    payload = (
        fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + b"".join(records)
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def _signed_volume(summary_vertices, triangles) -> float:
    return math.fsum(
        (
            summary_vertices[a][0]
            * (
                summary_vertices[b][1] * summary_vertices[c][2]
                - summary_vertices[b][2] * summary_vertices[c][1]
            )
            + summary_vertices[a][1]
            * (
                summary_vertices[b][2] * summary_vertices[c][0]
                - summary_vertices[b][0] * summary_vertices[c][2]
            )
            + summary_vertices[a][2]
            * (
                summary_vertices[b][0] * summary_vertices[c][1]
                - summary_vertices[b][1] * summary_vertices[c][0]
            )
        )
        / 6.0
        for a, b, c in triangles
    )


def test_stepped_body_with_a_holed_top_face_exports_the_fused_solid(
    tmp_path: Path,
) -> None:
    part = tmp_path / "stepped-planar-body.CATPart"
    part.write_bytes(_stepped_part())

    decoded = e5_planar.decode(_stepped_part())
    assert decoded is not None
    assert len(decoded.face_ids) == 11
    assert len(decoded.vertices) == 16
    assert len(decoded.triangles) == 28
    assert _signed_volume(decoded.vertices, decoded.triangles) == 10.0

    summary = build_export(part, tmp_path / "stepped-planar-body.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert _score_export(summary)["status"] == L2_PASS
    assert summary["triangle_count"] == 28
    assert summary["warnings"][-1]["class"] == "e5-planar-body-meshed"


def test_tied_largest_bodies_decoding_identically_produce_one_mesh() -> None:
    decoded = e5_planar.decode(_stepped_part(tie_largest_body=True))
    assert decoded is not None
    assert len(decoded.vertices) == 16
    assert len(decoded.triangles) == 28
    assert _signed_volume(decoded.vertices, decoded.triangles) == 10.0


def test_mesh_signature_distinguishes_different_geometry() -> None:
    one = e5_planar.PlanarBodyMesh(
        body_id=1,
        face_ids=(1,),
        vertices=((0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        triangle_face_ids=(1,),
    )
    other = e5_planar.PlanarBodyMesh(
        body_id=2,
        face_ids=(1,),
        vertices=((0.0, 0.0, 0.0), (2.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        triangles=((0, 1, 2),),
        triangle_face_ids=(1,),
    )
    assert e5_planar._mesh_signature(one) != e5_planar._mesh_signature(other)


def _plane90_payload(selector: int, sign_u: float, sign_v: float) -> bytes:
    return (
        b"\x80"
        + struct.pack("<3d", 1.0, 2.0, 3.0)
        + bytes((selector,))
        + struct.pack(
            "<8d",
            sign_u,
            sign_v,
            1.0,
            1.0,
            -10_000_000.0,
            10_000_000.0,
            -10_000_000.0,
            10_000_000.0,
        )
    )


def test_compact_plane_form_selects_signed_coordinate_axes() -> None:
    # Measured on the 90-byte plane records of passing controls and
    # the Part2 discs: the selector byte picks the (U, V) coordinate
    # axes and the two signs carry their directions.
    expected = {
        46: ((1.0, 0.0, 0.0), (0.0, -1.0, 0.0)),
        53: ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0)),
        29: ((0.0, 1.0, 0.0), (0.0, 0.0, -1.0)),
        43: ((0.0, 0.0, 1.0), (0.0, -1.0, 0.0)),
        51: ((0.0, 0.0, 1.0), (-1.0, 0.0, 0.0)),
        30: ((1.0, 0.0, 0.0), (0.0, 0.0, -1.0)),
    }
    for selector, (u_axis, v_axis) in expected.items():
        basis = e5_planar._plane_basis(_plane90_payload(selector, 1.0, -1.0))
        assert basis == ((1.0, 2.0, 3.0), u_axis, v_axis)
    # An unmeasured selector or a non-unit sign fails closed.
    assert e5_planar._plane_basis(_plane90_payload(99, 1.0, 1.0)) is None
    assert e5_planar._plane_basis(_plane90_payload(46, 2.0, 1.0)) is None


def _barrel_part() -> bytes:
    """Build a solid cylinder: two half-cylinder faces, two disc faces.

    Record forms follow the measured hole-wall law: a class-0xc9
    cylinder surface (origin, axes, radius, u/v limits), class-0x96
    p-curves on the cylinder, class-0x97 arc p-curves on the discs,
    class-0xbf circle curves pairing them, and three-reference
    parameter records keyed by curve and both p-curves.
    """
    records: list[bytes] = []
    next_id = 200

    def alloc() -> int:
        nonlocal next_id
        value = next_id
        next_id += 1
        return value

    def parameters(refs: tuple[int, ...], values: tuple[float, ...]) -> bytes:
        payload = _refs(refs) + struct.pack("<I", len(refs))
        for value in values:
            payload += struct.pack("<dI", value, 1)
        return payload

    radius, height = 2.0, 3.0
    # Seam vertices: A/B at z=0 (phi 0/pi), C/D at z=height.
    vertex_a, vertex_b, vertex_c, vertex_d = alloc(), alloc(), alloc(), alloc()
    cylinder_id = alloc()
    cylinder_values = (
        0.0,
        0.0,
        height,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        radius,
        0.0,
        2.0 * math.pi * radius,
        -3.41,
        0.41,
        1.0,
        1.0,
    )
    records.append(
        _record(
            cylinder_id,
            0x00C9,
            b"\x80" + struct.pack("<16d", *cylinder_values),
        )
    )
    planes = {}
    for name, z_value in (("bottom", 0.0), ("top", height)):
        plane_id = alloc()
        planes[name] = plane_id
        plane_values = (
            0.0,
            0.0,
            z_value,
            1.0,
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            1.0,
            1.0,
            -1_000_000.0,
            1_000_000.0,
            -1_000_000.0,
            1_000_000.0,
        )
        records.append(
            _record(plane_id, 0x00C8, b"\x80" + struct.pack("<15d", *plane_values))
        )

    def arc_edge(
        first_vertex: int, second_vertex: int, v_cyl: float, u_center: float
    ) -> dict:
        """One semicircular rim edge shared by a disc and a wall face."""
        cyl_pcurve = alloc()
        records.append(
            _record(
                cyl_pcurve,
                0x0096,
                _refs((cylinder_id,))
                + struct.pack(
                    "<8d",
                    u_center,
                    v_cyl,
                    -6.637330037401465e302,
                    -1.0,
                    0.0,
                    -math.pi,
                    math.pi,
                    1.0,
                ),
            )
        )
        plane_pcurve = alloc()
        disc_plane = planes["top"] if v_cyl == 0.0 else planes["bottom"]
        records.append(
            _record(
                plane_pcurve,
                0x0097,
                _refs((disc_plane,))
                + struct.pack(
                    "<7d",
                    0.0,
                    0.0,
                    0.0,
                    radius,
                    u_center,
                    u_center + math.pi * radius,
                    1.0,
                ),
            ),
        )
        curve_id = alloc()
        records.append(
            _record(
                curve_id,
                0x00BF,
                _refs((plane_pcurve, cyl_pcurve)) + b"\x00" * 8,
            )
        )
        u_start = u_center + math.pi * radius
        u_end = u_start + math.pi * radius
        start_parameter = alloc()
        end_parameter = alloc()
        records.append(
            _record(
                start_parameter,
                0x000E,
                parameters(
                    (curve_id, plane_pcurve, cyl_pcurve),
                    (u_start, u_start, -math.pi),
                ),
            )
        )
        records.append(
            _record(
                end_parameter,
                0x000E,
                parameters(
                    (curve_id, plane_pcurve, cyl_pcurve),
                    (u_end, u_end, math.pi),
                ),
            )
        )
        edge_id = alloc()
        records.append(
            _record(
                edge_id,
                0x00FF,
                _refs(
                    (
                        curve_id,
                        first_vertex,
                        second_vertex,
                        start_parameter,
                        end_parameter,
                    )
                )
                + b"\x21",
            )
        )
        return {
            "edge": edge_id,
            "cyl_pcurve": cyl_pcurve,
            "plane_pcurve": plane_pcurve,
            "first": first_vertex,
            "second": second_vertex,
        }

    def axial_edge(first_vertex: int, second_vertex: int, u_const: float) -> dict:
        cyl_pcurve = alloc()
        records.append(
            _record(
                cyl_pcurve,
                0x0096,
                _refs((cylinder_id,))
                + struct.pack(
                    "<8d",
                    u_const,
                    -height / 2.0,
                    -6.637330037401465e302,
                    0.0,
                    -1.0,
                    -1.61,
                    1.61,
                    1.0,
                ),
            )
        )
        curve_id = alloc()
        records.append(_record(curve_id, 0x00C0, _refs((cyl_pcurve,)) + b"\x00" * 8))
        start_parameter = alloc()
        end_parameter = alloc()
        records.append(
            _record(
                start_parameter,
                0x000E,
                parameters((curve_id, cyl_pcurve), (-height / 2.0, -height / 2.0)),
            )
        )
        records.append(
            _record(
                end_parameter,
                0x000E,
                parameters((curve_id, cyl_pcurve), (height / 2.0, height / 2.0)),
            )
        )
        edge_id = alloc()
        records.append(
            _record(
                edge_id,
                0x00FF,
                _refs(
                    (
                        curve_id,
                        first_vertex,
                        second_vertex,
                        start_parameter,
                        end_parameter,
                    )
                )
                + b"\x21",
            )
        )
        return {"edge": edge_id, "cyl_pcurve": cyl_pcurve}

    # Top rim: arc through +y (phi 0..pi), arc through -y (phi pi..2pi).
    top_arc_a = arc_edge(vertex_d, vertex_c, 0.0, math.pi)
    top_arc_b = arc_edge(vertex_c, vertex_d, 0.0, 3.0 * math.pi)
    bottom_arc_a = arc_edge(vertex_b, vertex_a, -height, math.pi)
    bottom_arc_b = arc_edge(vertex_a, vertex_b, -height, 3.0 * math.pi)
    seam_c = axial_edge(vertex_c, vertex_a, 0.0)
    seam_d = axial_edge(vertex_d, vertex_b, 2.0 * math.pi)

    def loop_record(pairs: list[tuple[int, int]], surface_id: int) -> int:
        loop_id = alloc()
        refs: list[int] = []
        for pcurve_id, edge_id in pairs:
            refs.extend((pcurve_id, edge_id))
        records.append(
            _record(
                loop_id,
                0x0209,
                _refs((*refs, surface_id)) + b"\x00" * (9 + 6 * len(pairs)),
            )
        )
        return loop_id

    face_ids = tuple(alloc() for _ in range(4))
    body_id = alloc()
    records.append(
        _record(
            body_id,
            0x0008,
            _refs(face_ids)
            + bytes((0x80 + len(face_ids),))
            + b"\x01\x00"
            + b"\xff\xff" * len(face_ids)
            + b"\xff\xff",
        )
    )
    records.append(_record(alloc(), 0x0001, _refs((body_id,))))

    def face_record(face_id: int, surface_id: int, loop_ids: list[int]) -> None:
        records.append(
            _record(
                face_id,
                0x0000,
                _refs((surface_id, *loop_ids)) + b"\x01\x00",
            )
        )

    face_record(
        face_ids[0],
        planes["top"],
        [
            loop_record(
                [
                    (top_arc_a["plane_pcurve"], top_arc_a["edge"]),
                    (top_arc_b["plane_pcurve"], top_arc_b["edge"]),
                ],
                planes["top"],
            )
        ],
    )
    face_record(
        face_ids[1],
        planes["bottom"],
        [
            loop_record(
                [
                    (bottom_arc_a["plane_pcurve"], bottom_arc_a["edge"]),
                    (bottom_arc_b["plane_pcurve"], bottom_arc_b["edge"]),
                ],
                planes["bottom"],
            )
        ],
    )
    face_record(
        face_ids[2],
        cylinder_id,
        [
            loop_record(
                [
                    (top_arc_a["cyl_pcurve"], top_arc_a["edge"]),
                    (seam_d["cyl_pcurve"], seam_d["edge"]),
                    (bottom_arc_a["cyl_pcurve"], bottom_arc_a["edge"]),
                    (seam_c["cyl_pcurve"], seam_c["edge"]),
                ],
                cylinder_id,
            )
        ],
    )
    face_record(
        face_ids[3],
        cylinder_id,
        [
            loop_record(
                [
                    (top_arc_b["cyl_pcurve"], top_arc_b["edge"]),
                    (seam_c["cyl_pcurve"], seam_c["edge"]),
                    (bottom_arc_b["cyl_pcurve"], bottom_arc_b["edge"]),
                    (seam_d["cyl_pcurve"], seam_d["edge"]),
                ],
                cylinder_id,
            )
        ],
    )

    payload = (
        fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + b"".join(records)
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def _cone_frustum_part(height: float = 2.0) -> bytes:
    """Build a cone frustum: two half-cone faces, two disc faces.

    Record forms follow the measured class-0xca law: a 185-byte cone
    surface (origin, axes, wall angle, base radius, angle limits,
    slant limits, arc-length scale), 48-byte 0x96 forms on the cone
    (u = angle * scale, v = slant distance), 0x97 arc p-curves on
    the discs, and 0xbf circle curves pairing them.
    """
    records: list[bytes] = []
    next_id = 200

    def alloc() -> int:
        nonlocal next_id
        value = next_id
        next_id += 1
        return value

    def parameters(refs: tuple[int, ...], values: tuple[float, ...]) -> bytes:
        payload = _refs(refs) + struct.pack("<I", len(refs))
        for value in values:
            payload += struct.pack("<dI", value, 1)
        return payload

    radius_bottom, radius_top = 1.0, 3.0
    wall_angle = math.atan2(height, radius_top - radius_bottom)
    slant_top = height / math.sin(wall_angle)
    scale = 1.75
    vertex_a, vertex_b, vertex_c, vertex_d = alloc(), alloc(), alloc(), alloc()
    cone_id = alloc()
    cone_values = (
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        wall_angle,
        radius_bottom,
        0.0,
        2.0 * math.pi,
        0.0,
        slant_top + 0.2,
        scale,
        1.0,
        0.0,
        0.0,
        2.0 * math.pi,
    )
    records.append(
        _record(cone_id, 0x00CA, b"\x80" + struct.pack("<23d", *cone_values))
    )
    planes = {}
    for name, z_value in (("bottom", 0.0), ("top", height)):
        plane_id = alloc()
        planes[name] = plane_id
        plane_values = (
            0.0,
            0.0,
            z_value,
            1.0,
            0.0,
            0.0,
            0.0,
            1.0,
            0.0,
            1.0,
            1.0,
            -1_000_000.0,
            1_000_000.0,
            -1_000_000.0,
            1_000_000.0,
        )
        records.append(
            _record(plane_id, 0x00C8, b"\x80" + struct.pack("<15d", *plane_values))
        )

    def arc_edge(
        first_vertex: int,
        second_vertex: int,
        slant_v: float,
        theta_start: float,
        theta_end: float,
        ring_radius: float,
    ) -> dict:
        """One semicircular rim edge shared by a disc and a cone face."""
        cone_pcurve = alloc()
        records.append(
            _record(
                cone_pcurve,
                0x0096,
                _refs((cone_id,))
                + struct.pack(
                    "<6d",
                    theta_start * scale,
                    slant_v,
                    (theta_end - theta_start) * scale,
                    0.0,
                    0.0,
                    1.0,
                ),
            )
        )
        plane_pcurve = alloc()
        disc_plane = planes["top"] if slant_v else planes["bottom"]
        records.append(
            _record(
                plane_pcurve,
                0x0097,
                _refs((disc_plane,))
                + struct.pack(
                    "<7d",
                    0.0,
                    0.0,
                    0.0,
                    ring_radius,
                    theta_start * ring_radius,
                    theta_end * ring_radius,
                    1.0,
                ),
            )
        )
        curve_id = alloc()
        records.append(
            _record(
                curve_id,
                0x00BF,
                _refs((plane_pcurve, cone_pcurve)) + b"\x00" * 8,
            )
        )
        arc_start = theta_start * ring_radius
        arc_end = theta_end * ring_radius
        start_parameter = alloc()
        end_parameter = alloc()
        records.append(
            _record(
                start_parameter,
                0x000E,
                parameters(
                    (curve_id, plane_pcurve, cone_pcurve), (arc_start, arc_start, 0.0)
                ),
            )
        )
        records.append(
            _record(
                end_parameter,
                0x000E,
                parameters(
                    (curve_id, plane_pcurve, cone_pcurve), (arc_end, arc_end, 1.0)
                ),
            )
        )
        edge_id = alloc()
        records.append(
            _record(
                edge_id,
                0x00FF,
                _refs(
                    (
                        curve_id,
                        first_vertex,
                        second_vertex,
                        start_parameter,
                        end_parameter,
                    )
                )
                + b"\x21",
            )
        )
        return {
            "edge": edge_id,
            "cone_pcurve": cone_pcurve,
            "plane_pcurve": plane_pcurve,
            "first": first_vertex,
            "second": second_vertex,
        }

    def slant_edge(first_vertex: int, second_vertex: int, theta: float) -> dict:
        cone_pcurve = alloc()
        records.append(
            _record(
                cone_pcurve,
                0x0096,
                _refs((cone_id,))
                + struct.pack(
                    "<6d",
                    theta * scale,
                    0.0,
                    0.0,
                    1.0,
                    0.0,
                    slant_top + 0.2,
                ),
            )
        )
        curve_id = alloc()
        records.append(_record(curve_id, 0x00C0, _refs((cone_pcurve,)) + b"\x00" * 8))
        start_parameter = alloc()
        end_parameter = alloc()
        records.append(
            _record(
                start_parameter,
                0x000E,
                parameters((curve_id, cone_pcurve), (0.0, 0.0)),
            )
        )
        records.append(
            _record(
                end_parameter,
                0x000E,
                parameters((curve_id, cone_pcurve), (slant_top, slant_top)),
            )
        )
        edge_id = alloc()
        records.append(
            _record(
                edge_id,
                0x00FF,
                _refs(
                    (
                        curve_id,
                        first_vertex,
                        second_vertex,
                        start_parameter,
                        end_parameter,
                    )
                )
                + b"\x21",
            )
        )
        return {"edge": edge_id, "cone_pcurve": cone_pcurve}

    # Bottom rim at slant 0 (radius 1), top rim at slant_top (radius 3).
    bottom_arc_a = arc_edge(vertex_a, vertex_b, 0.0, 0.0, math.pi, radius_bottom)
    bottom_arc_b = arc_edge(
        vertex_b, vertex_a, 0.0, math.pi, 2.0 * math.pi, radius_bottom
    )
    top_arc_a = arc_edge(vertex_c, vertex_d, slant_top, 0.0, math.pi, radius_top)
    top_arc_b = arc_edge(
        vertex_d, vertex_c, slant_top, math.pi, 2.0 * math.pi, radius_top
    )
    seam_c = slant_edge(vertex_a, vertex_c, 0.0)
    seam_d = slant_edge(vertex_b, vertex_d, math.pi)

    def loop_record(pairs: list[tuple[int, int]], surface_id: int) -> int:
        loop_id = alloc()
        refs: list[int] = []
        for pcurve_id, edge_id in pairs:
            refs.extend((pcurve_id, edge_id))
        records.append(
            _record(
                loop_id,
                0x0209,
                _refs((*refs, surface_id)) + b"\x00" * (9 + 6 * len(pairs)),
            )
        )
        return loop_id

    face_ids = tuple(alloc() for _ in range(4))
    body_id = alloc()
    records.append(
        _record(
            body_id,
            0x0008,
            _refs(face_ids)
            + bytes((0x80 + len(face_ids),))
            + b"\x01\x00"
            + b"\xff\xff" * len(face_ids)
            + b"\xff\xff",
        )
    )
    records.append(_record(alloc(), 0x0001, _refs((body_id,))))

    def face_record(face_id: int, surface_id: int, loop_ids: list[int]) -> None:
        records.append(
            _record(
                face_id,
                0x0000,
                _refs((surface_id, *loop_ids)) + b"\x01\x00",
            )
        )

    face_record(
        face_ids[0],
        planes["top"],
        [
            loop_record(
                [
                    (top_arc_a["plane_pcurve"], top_arc_a["edge"]),
                    (top_arc_b["plane_pcurve"], top_arc_b["edge"]),
                ],
                planes["top"],
            )
        ],
    )
    face_record(
        face_ids[1],
        planes["bottom"],
        [
            loop_record(
                [
                    (bottom_arc_a["plane_pcurve"], bottom_arc_a["edge"]),
                    (bottom_arc_b["plane_pcurve"], bottom_arc_b["edge"]),
                ],
                planes["bottom"],
            )
        ],
    )
    face_record(
        face_ids[2],
        cone_id,
        [
            loop_record(
                [
                    (top_arc_a["cone_pcurve"], top_arc_a["edge"]),
                    (seam_d["cone_pcurve"], seam_d["edge"]),
                    (bottom_arc_a["cone_pcurve"], bottom_arc_a["edge"]),
                    (seam_c["cone_pcurve"], seam_c["edge"]),
                ],
                cone_id,
            )
        ],
    )
    face_record(
        face_ids[3],
        cone_id,
        [
            loop_record(
                [
                    (top_arc_b["cone_pcurve"], top_arc_b["edge"]),
                    (seam_c["cone_pcurve"], seam_c["edge"]),
                    (bottom_arc_b["cone_pcurve"], bottom_arc_b["edge"]),
                    (seam_d["cone_pcurve"], seam_d["edge"]),
                ],
                cone_id,
            )
        ],
    )

    payload = (
        fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + b"".join(records)
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def test_cone_frustum_exports_a_closed_mesh_at_the_tessellated_volume(
    tmp_path: Path,
) -> None:
    part = tmp_path / "cone-frustum.CATPart"
    part.write_bytes(_cone_frustum_part())

    decoded = e5_planar.decode(_cone_frustum_part())
    assert decoded is not None
    assert len(decoded.face_ids) == 4
    # 4 seam vertices plus 11 interior points on each of the 4 arcs.
    assert len(decoded.vertices) == 48
    bottom_area = 0.5 * 24 * 1.0**2 * math.sin(2.0 * math.pi / 24)
    top_area = 9.0 * bottom_area
    expected_volume = (
        2.0 / 3.0 * (bottom_area + top_area + math.sqrt(bottom_area * top_area))
    )
    assert _signed_volume(decoded.vertices, decoded.triangles) == pytest.approx(
        expected_volume, rel=1e-9
    )

    summary = build_export(part, tmp_path / "cone-frustum.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert _score_export(summary)["status"] == L2_PASS
    assert summary["warnings"][-1]["class"] == "e5-planar-body-meshed"


def test_cylinder_body_exports_a_closed_mesh_at_the_tessellated_volume(
    tmp_path: Path,
) -> None:
    part = tmp_path / "cylinder-body.CATPart"
    part.write_bytes(_barrel_part())

    decoded = e5_planar.decode(_barrel_part())
    assert decoded is not None
    assert len(decoded.face_ids) == 4
    # 4 seam vertices plus 11 interior points on each of the 4 arcs.
    assert len(decoded.vertices) == 48
    expected_volume = 3.0 * 0.5 * 24 * 2.0**2 * math.sin(2.0 * math.pi / 24)
    assert _signed_volume(decoded.vertices, decoded.triangles) == pytest.approx(
        expected_volume, rel=1e-9
    )

    summary = build_export(part, tmp_path / "cylinder-body.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert _score_export(summary)["status"] == L2_PASS
    assert summary["warnings"][-1]["class"] == "e5-planar-body-meshed"


def test_arc97_conversion_offsets_by_plane_phase_and_fails_closed_off_axis() -> None:
    # Mirrors a measured Jack quarter rim: the arc plane's U axis is
    # -V of the cylinder frame, so s=16.49..32.99 on the arc is
    # u=0..16.49 on the cylinder, normalised into the surface range
    # [65.97, 131.95) and expressed in the paired form's t.
    cyl_u = (0.0, -0.5603948401265484, 0.8282255871195602)
    cyl_v = (0.0, 0.8282255871195602, 0.5603948401265484)
    plane_id, cyl_id, arc_id, cand_id = 10, 11, 12, 13
    plane_payload = b"\x80" + struct.pack(
        "<15d",
        0.0,
        0.0,
        0.0,
        *tuple(-value for value in cyl_v),
        *cyl_u,
        1.0,
        1.0,
        -1e6,
        1e6,
        -1e6,
        1e6,
    )
    cyl_payload = b"\x80" + struct.pack(
        "<16d",
        0.0,
        0.0,
        0.0,
        *cyl_u,
        *cyl_v,
        10.5,
        65.97344572538567,
        131.94689145077135,
        -37.16773306879855,
        0.0,
        1.0,
        1.0,
    )
    arc_payload = _refs((plane_id,)) + struct.pack(
        "<7d", 0.0, 0.0, 0.0, 10.5, 0.0, 65.97344572538567, 1.0
    )
    cand_payload = _refs((cyl_id,)) + struct.pack(
        "<8d",
        82.4668071567321,
        0.0,
        -1e301,
        1.0,
        0.0,
        -16.493361431346422,
        16.493361431346422,
        1.0,
    )
    records = {
        plane_id: (e5_planar.PLANE, plane_payload),
        cyl_id: (e5_planar.CYLINDER, cyl_payload),
        arc_id: (e5_planar.ARC_PCURVE, arc_payload),
        cand_id: (e5_planar.PCURVE, cand_payload),
    }
    converted = e5_planar._arc97_cylinder_parameters(
        records, arc_id, cand_id, cyl_id, 16.493361431346415, 32.98672286269283
    )
    assert converted is not None
    assert converted[0] == pytest.approx(-16.493361431346422, abs=1e-9)
    assert converted[1] == pytest.approx(0.0, abs=1e-9)

    off_axis = _refs((plane_id,)) + struct.pack(
        "<7d", 1.0, 0.0, 0.0, 10.5, 0.0, 65.97344572538567, 1.0
    )
    records[arc_id] = (e5_planar.ARC_PCURVE, off_axis)
    assert (
        e5_planar._arc97_cylinder_parameters(
            records, arc_id, cand_id, cyl_id, 16.493361431346415, 32.98672286269283
        )
        is None
    )


def test_cylinder_strip_merges_a_split_arc_chain() -> None:
    coordinates = {
        0: (0.0, 0.0, 0.0),
        1: (1.0, 0.0, 0.0),
        2: (2.0, 0.0, 0.0),
        3: (2.0, 1.0, 0.0),
        4: (0.0, 1.0, 0.0),
    }

    def edge(v0: int, v1: int, mids: tuple = ()) -> e5_planar._Edge:
        return e5_planar._Edge(
            v0=v0,
            v1=v1,
            p0=coordinates[v0],
            p1=coordinates[v1],
            mid_points=mids,
        )

    top = (edge(0, 1, ((0.5, 0.1, 0.0),)), edge(1, 2, ((1.5, 0.1, 0.0),)))
    bottom = edge(3, 4, ((1.5, 0.9, 0.0), (1.0, 0.9, 0.0), (0.5, 0.9, 0.0)))
    loop = e5_planar._Face(
        face_id=1,
        edges=(edge(2, 3), bottom, edge(4, 0), top[1], top[0]),
    )
    triangles = e5_planar._triangulate_cylinder_face(loop, coordinates)
    assert triangles is not None
    assert len(triangles) == 8

    # Unequal chain counts (measured on Jack_Frame's spline-rimmed
    # patches, whose sides may also be stepped polylines) zip the
    # boundary halves together instead of failing closed.
    def uedge(v0: int, v1: int, edge_id: int, mids: tuple = ()) -> e5_planar._Edge:
        return e5_planar._Edge(
            v0=v0,
            v1=v1,
            p0=coordinates[v0],
            p1=coordinates[v1],
            mid_points=mids,
            edge_id=edge_id,
        )

    short_bottom = e5_planar._Face(
        face_id=1,
        edges=(
            uedge(2, 3, 30),
            uedge(3, 4, 31, ((1.0, 0.9, 0.0), (0.5, 0.9, 0.0))),
            uedge(4, 0, 32),
            uedge(1, 2, 33, ((1.5, 0.1, 0.0),)),
            uedge(0, 1, 34, ((0.5, 0.1, 0.0),)),
        ),
    )
    zipped = e5_planar._triangulate_cylinder_face(short_bottom, coordinates)
    assert zipped is not None
    assert len(zipped) == 7
    assert all(len(set(triangle)) == 3 for triangle in zipped)


def test_vertex_solver_allows_writer_rounding_within_relative_floor() -> None:
    def solve(offset: float):
        first = e5_planar._Edge(v0=1, v1=2, p0=(0.0, 0.0, 0.0), p1=(100.0, 0.0, 0.0))
        second = e5_planar._Edge(
            v0=2, v1=3, p0=(100.0 + offset, 0.0, 0.0), p1=(100.0, 10.0, 0.0)
        )
        return e5_planar._solve_vertex_coordinates(
            [e5_planar._Face(face_id=1, edges=(first, second))]
        )

    solved = solve(5e-6)
    assert solved is not None
    assert solved[0][2] == (100.0, 0.0, 0.0)
    assert solve(1e-3) is None


def test_nonconvex_and_collinear_plane_loops_triangulate_without_slivers() -> None:
    bowtie = [(0.0, 0.0), (2.0, 2.0), (2.0, 0.0), (0.0, 2.0)]
    assert not e5_planar._is_simple_polygon2d(bowtie)

    ell = [(0.0, 0.0), (4.0, 0.0), (4.0, 1.0), (1.0, 1.0), (1.0, 4.0), (0.0, 4.0)]
    assert e5_planar._is_simple_polygon2d(ell)
    triangles = e5_planar._triangulate_loops(
        [(list(range(6)), ell, abs(e5_planar._signed_area(ell)))]
    )
    assert triangles is not None
    assert sum(
        abs(e5_planar._signed_area([ell[a], ell[b], ell[c]])) for a, b, c in triangles
    ) == pytest.approx(7.0)

    # Measured Jack_Branch_3 face 1758 loop in plane coordinates:
    # intermediate vertices on both long edges, collinear to within
    # writer noise. The greedy scan alone leaves that collinear
    # triple as a sliver final triangle; the rotation retry in
    # _ear_clip must clean it up.
    rectangle = [
        (173.11080246907645, 35.85530750268275),
        (-1.432704842134588e-08, 35.8553075464618),
        (8.812021090582324e-15, 34.54288306879825),
        (-5.059415792361339e-10, -1.770145885515717e-05),
        (-5.0287707947270696e-14, -1.312442701458444),
        (173.1108024833949, -1.312442634730298),
        (173.11080248383456, -1.7634730712681326e-05),
        (173.11080248339493, 34.54288306879825),
    ]
    clipped = e5_planar._ear_clip(rectangle, list(range(8)))
    assert clipped is not None
    areas = [
        abs(e5_planar._signed_area([rectangle[a], rectangle[b], rectangle[c]]))
        for a, b, c in clipped
    ]
    assert sum(areas) == pytest.approx(abs(e5_planar._signed_area(rectangle)))
    assert min(areas) > 1e-6


def _plane121_payload() -> bytes:
    return b"\x80" + struct.pack(
        "<15d",
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        1.0,
        1.0,
        -1_000_000.0,
        1_000_000.0,
        -1_000_000.0,
        1_000_000.0,
    )


def _a0_payload(
    surface_id: int,
    knots: tuple[float, ...],
    us: tuple[float, ...],
    vs: tuple[float, ...],
    dus: tuple[float, ...],
    dvs: tuple[float, ...],
    acc_u: tuple[float, ...],
    acc_v: tuple[float, ...],
) -> bytes:
    span_count = len(us)
    remainder = (
        struct.pack("<7I", 5, 0, 0, span_count, 0, 0, 0)
        + struct.pack(f"<{span_count - 1}d", *knots[1:])
        + struct.pack(
            f"<{span_count + 1}I",
            *((6,) + (3,) * (span_count - 2) + (6, span_count)),
        )
        + struct.pack(f"<{4 * span_count}d", *(us + vs + dus + dvs))
        + struct.pack("<H", 1)
        + struct.pack(f"<{2 * span_count}d", *(acc_u + acc_v))
        + struct.pack("<2d", 0.0, knots[-1])
    )
    return _refs((surface_id,)) + remainder


def test_spline_a0_quintic_and_segment_parameter_entries() -> None:
    # u(t) = t, v(t) = 0.1 t^2 on the xy-plane, knots at 0/1.5/3.
    # The end parameter record addresses segment 2 with the local
    # value 1.5 (the measured multi-segment encoding), which the
    # marker-1 parameter map rejects.
    surface_id, pcurve_id, curve_id = 10, 11, 12
    v0_id, v1_id, start_id, end_id = 13, 14, 15, 16
    payload = _a0_payload(
        surface_id,
        (0.0, 1.5, 3.0),
        (0.0, 1.5, 3.0),
        (0.0, 0.225, 0.9),
        (1.0, 1.0, 1.0),
        (0.0, 0.3, 0.6),
        (0.0, 0.0, 0.0),
        (0.2, 0.2, 0.2),
    )

    def parameter(entries: tuple[tuple[float, int], ...]) -> bytes:
        body = _refs((curve_id, pcurve_id)) + struct.pack("<I", len(entries))
        for value, marker in entries:
            body += struct.pack("<dI", value, marker)
        return body

    records = {
        surface_id: (e5_planar.PLANE, _plane121_payload()),
        pcurve_id: (e5_planar.SPLINE_PCURVE, payload),
        curve_id: (e5_planar.CURVE, _refs((pcurve_id,)) + b"\x00"),
        start_id: (
            e5_planar.PARAMETER,
            parameter(((0.0, 1), (0.0, 1))),
        ),
        end_id: (
            e5_planar.PARAMETER,
            parameter(((1.5, 2), (1.5, 2))),
        ),
        17: (
            e5_planar.EDGE_USE,
            _refs((curve_id, v0_id, v1_id, start_id, end_id)) + b"\x21",
        ),
    }
    edge = e5_planar._decode_edge(pcurve_id, 17, records)
    assert edge is not None
    assert edge.p0 == pytest.approx((0.0, 0.0, 0.0))
    assert edge.p1 == pytest.approx((3.0, 0.9, 0.0))
    assert any(
        point[0] == pytest.approx(1.5) and point[1] == pytest.approx(0.225)
        for point in edge.mid_points
    )
    # A corrupted trailer fails the spline form closed.
    corrupt = payload[:-8] + struct.pack("<d", 99.0)
    assert (
        e5_planar._spline_a0_points(
            corrupt,
            surface_id,
            records[surface_id],
            0.0,
            3.0,
        )
        is None
    )


def test_cosine_9b_plane_cylinder_pair_agrees_exactly() -> None:
    # Cylinder (axis z, R=2) cut by the z=0 plane: v(t) == 0 on the
    # cylinder, (2cos(t/2), 2sin(t/2)) on the plane, t = cylinder u.
    cyl_id, plane_id = 10, 11
    cyl_payload = b"\x80" + struct.pack(
        "<16d",
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        2.0,
        0.5,
        3.5,
        -5.0,
        5.0,
        1.0,
        1.0,
    )
    header = struct.pack("<4d", 0.5, 2.8, 0.5, 3.5)
    fixed = b"\x01\x00\x01\x00" + b"\x00" * 16 + b"\xf0\x3f" + b"\x00" * 8 + b"\x02\x00"
    cyl_pc_payload = (
        _refs((cyl_id,)) + header + fixed + struct.pack("<4d", 0.0, 0.0, 0.5, 0.0)
    )
    plane_pc_payload = (
        _refs((plane_id,))
        + header
        + struct.pack("<H", 2)
        + struct.pack("<4d", 2.0, 0.0, 0.5, 0.0)
        + struct.pack("<H", 2)
        + struct.pack("<4d", 2.0, math.pi / 2, 0.5, 0.0)
    )
    cyl_record = (e5_planar.CYLINDER, cyl_payload)
    plane_record = (e5_planar.PLANE, _plane121_payload())
    cyl_points = e5_planar._cosine_9b_points(
        cyl_pc_payload, cyl_id, cyl_record, 0.5, 2.5
    )
    plane_points = e5_planar._cosine_9b_points(
        plane_pc_payload, plane_id, plane_record, 0.5, 2.5
    )
    assert cyl_points is not None and plane_points is not None
    assert len(cyl_points[0]) == len(plane_points[0])
    for cyl_point, plane_point in zip(cyl_points[0], plane_points[0], strict=True):
        assert cyl_point == pytest.approx(plane_point, abs=1e-12)
    # The shared header's cylinder range pair is enforced on the
    # cylinder form, and the fixed section must match exactly.
    bad_header = (
        _refs((cyl_id,))
        + struct.pack("<4d", 0.5, 2.8, 0.4, 3.5)
        + fixed
        + struct.pack("<4d", 0.0, 0.0, 0.5, 0.0)
    )
    assert e5_planar._cosine_9b_points(bad_header, cyl_id, cyl_record, 0.5, 2.5) is None
    bad_fixed = cyl_pc_payload[:20] + b"\xff" + cyl_pc_payload[21:]
    assert e5_planar._cosine_9b_points(bad_fixed, cyl_id, cyl_record, 0.5, 2.5) is None


def _ellipse98_payload(
    surface_id: int,
    centre: tuple[float, float],
    semi_a: float,
    semi_b: float,
    tilt: float,
) -> bytes:
    total = 2.0 * math.pi * math.hypot(semi_a, semi_b)
    return (
        _refs((surface_id,))
        + struct.pack("<2d", *centre)
        + struct.pack("<2I", 1, 1)
        + struct.pack("<3d", semi_a, semi_b, tilt)
        + struct.pack("<d", 0.0)
        + struct.pack("<2d", total, 1.0)
    )


def test_ellipse98_and_extruded_d2_surface_evaluate_the_measured_law() -> None:
    # Mirrors the ContouringInstance rim: ellipse centre (50, -40),
    # semi-axes 30/20, tilt = pi, extruded along +z by v in [0, 20].
    plane_id, ellipse_id, curve_id, d2_id = 10, 11, 12, 13
    total = 2.0 * math.pi * math.hypot(30.0, 20.0)
    plane_record = (e5_planar.PLANE, _plane121_payload())
    payload = _ellipse98_payload(plane_id, (50.0, -40.0), 30.0, 20.0, math.pi)
    evaluated = e5_planar._ellipse98_points(
        payload, plane_id, plane_record, 0.0, total / 2.0
    )
    assert evaluated is not None
    points, _uv = evaluated
    assert points[0] == pytest.approx((20.0, -40.0, 0.0))
    assert points[-1] == pytest.approx((80.0, -40.0, 0.0))
    assert points[len(points) // 2] == pytest.approx((50.0, -60.0, 0.0), abs=1e-9)
    # A broken marker fails the ellipse form closed.
    corrupt = payload[:-8] + struct.pack("<d", 2.0)
    assert (
        e5_planar._ellipse98_points(corrupt, plane_id, plane_record, 0.0, 1.0) is None
    )

    records = {
        plane_id: plane_record,
        ellipse_id: (e5_planar.ELLIPSE_PCURVE, payload),
        curve_id: (e5_planar.CURVE, _refs((ellipse_id,)) + b"\x00"),
        d2_id: (
            e5_planar.EXTRUSION,
            _refs((curve_id,))
            + struct.pack("<3d", 0.0, 0.0, 1.0)
            + struct.pack("<3d", 0.0, 20.0, 1.0)
            + struct.pack("<3d", 0.0, 0.0, total)
            + struct.pack("<2I", 1, 1),
        ),
    }
    basis = e5_planar._d2_basis(records, d2_id)
    assert basis is not None
    assert e5_planar._d2_point(basis, 0.0, 10.0) == pytest.approx((20.0, -40.0, 10.0))
    assert e5_planar._d2_point(basis, total / 2.0, 20.0) == pytest.approx(
        (80.0, -40.0, 20.0)
    )
    # Other profile kinds (tail pair other than (1, 1)) fail closed.
    records[d2_id] = (
        e5_planar.EXTRUSION,
        _refs((curve_id,))
        + struct.pack("<3d", 0.0, 0.0, 1.0)
        + struct.pack("<3d", 0.0, 20.0, 1.0)
        + struct.pack("<3d", 0.0, 0.0, total)
        + struct.pack("<2I", 1, 2),
    )
    assert e5_planar._d2_basis(records, d2_id) is None


def test_existing_mesh_routes_keep_priority_over_the_e5_fallback(
    tmp_path: Path,
) -> None:
    part = tmp_path / "facet-mesh.CATPart"
    part.write_bytes(fixtures_gen.build_fixture("part", seed=7, variant="geometry"))

    summary = build_export(part, tmp_path / "facet-mesh.ply")

    assert summary["triangle_count"] == 12
    assert all(
        warning["class"] != "e5-planar-body-meshed" for warning in summary["warnings"]
    )


def test_arc_steps_round_before_the_limit_like_the_port() -> None:
    """The port has the same cases in ``arc_steps_round_before_the_limit``."""
    step = math.pi / 12.0
    limit = e5_planar.MAX_FACE_VERTICES
    assert e5_planar._arc_segments(0.0) == 1
    assert e5_planar._arc_segments(2.5 * step) == 3
    assert e5_planar._arc_segments((limit + 5e-10) * step) == limit
    assert e5_planar._arc_segments((limit + 1e-6) * step) is None
    # Finite, but the number of steps is not.
    assert e5_planar._arc_segments(1.7e308) is None


def _c_ring_polygon(n: int) -> tuple[list[tuple[float, float]], list[int]]:
    """Build an N-vertex thin C-ring with half its vertices reflex."""
    half = n // 2
    points: list[tuple[float, float]] = []
    for i in range(half):
        ang = 0.1 + (2.0 * math.pi - 0.2) * i / (half - 1)
        points.append((10.0 * math.cos(ang), 10.0 * math.sin(ang)))
    for i in range(half - 1, -1, -1):
        ang = 0.1 + (2.0 * math.pi - 0.2) * i / (half - 1)
        points.append((9.5 * math.cos(ang), 9.5 * math.sin(ang)))
    return points, list(range(len(points)))


def _triangle_area_sum(
    points: list[tuple[float, float]],
    triangles: list[tuple[int, int, int]],
) -> float:
    return math.fsum(
        0.5 * e5_planar._orientation(points[a], points[b], points[c])
        for a, b, c in triangles
    )


def test_indexed_ear_clip_once_handles_thin_c_rings_up_to_512() -> None:
    for n in (64, 128, 256, 512):
        points, ids = _c_ring_polygon(n)
        triangles = e5_planar._ear_clip_once(points, ids)
        assert triangles is not None
        assert len(triangles) == n - 2
        expected_area = e5_planar._signed_area(points)
        assert _triangle_area_sum(points, triangles) == pytest.approx(
            expected_area, rel=1e-9, abs=1e-9
        )
        assert all(
            e5_planar._orientation(points[a], points[b], points[c]) > 0.0
            for a, b, c in triangles
        )


def test_ear_clip_handles_unavoidable_and_recoverable_slivers() -> None:
    # Unavoidable micro-edge sliver (AABB max orientation <= epsilon): returns
    # immediately without retrying all N - 1 rotations.
    n = 65
    unavoidable: list[tuple[float, float]] = [
        (math.cos(2.0 * math.pi * i / (n - 1)), math.sin(2.0 * math.pi * i / (n - 1)))
        for i in range(n - 1)
    ]
    unavoidable.insert(
        1,
        (
            unavoidable[0][0] + 1e-11 * (unavoidable[1][0] - unavoidable[0][0]),
            unavoidable[0][1] + 1e-11 * (unavoidable[1][1] - unavoidable[0][1]),
        ),
    )
    ids = list(range(len(unavoidable)))
    tris_unavoidable = e5_planar._ear_clip(unavoidable, ids)
    assert tris_unavoidable is not None
    assert len(tris_unavoidable) == n - 2

    # 1e-8 micro-edge on a 65-gon: still finishes cleanly and preserves area.
    micro = list(unavoidable)
    micro[1] = (
        micro[0][0] + 1e-8 * (micro[2][0] - micro[0][0]),
        micro[0][1] + 1e-8 * (micro[2][1] - micro[0][1]),
    )
    tris_micro = e5_planar._ear_clip(micro, ids)
    assert tris_micro is not None
    assert len(tris_micro) == n - 2
    assert _triangle_area_sum(micro, tris_micro) == pytest.approx(
        e5_planar._signed_area(micro), rel=1e-9, abs=1e-9
    )

    # Recoverable collinear-tail sliver: rotation 0 leaves three collinear
    # vertices as the last triangle, while a rotated start produces all clean
    # triangles (> epsilon).
    recoverable = [
        (0.0, 0.0),
        (1.0, 0.0),
        (2.0, 0.0),
        (2.0, 1.0),
        (0.0, 1.0),
    ]
    rec_ids = list(range(len(recoverable)))
    tris_rec = e5_planar._ear_clip(recoverable, rec_ids)
    assert tris_rec is not None
    assert len(tris_rec) == 3
    scale = max(1.0, *(abs(v) for p in recoverable for v in p))
    eps = 1e-9 * scale * scale
    assert all(
        e5_planar._orientation(recoverable[a], recoverable[b], recoverable[c]) > eps
        for a, b, c in tris_rec
    )


def test_triangulate_loops_visible_bridges_multiple_holes_with_coincident_vertices() -> (
    None
):
    def make_hole(
        cx: float, cy: float, radius: float, sides: int, base: int
    ) -> tuple[list[int], list[tuple[float, float]], float]:
        pts = [
            (
                cx + radius * math.cos(2.0 * math.pi * i / sides),
                cy + radius * math.sin(2.0 * math.pi * i / sides),
            )
            for i in range(sides)
        ]
        return list(range(base, base + sides)), pts, abs(e5_planar._signed_area(pts))

    outer_pts = [(-30.0, -30.0), (30.0, -30.0), (30.0, 30.0), (-30.0, 30.0)]
    ordered = [
        (list(range(4)), outer_pts, abs(e5_planar._signed_area(outer_pts))),
        make_hole(-15.0, -10.0, 3.0, 6, 100),
        make_hole(12.0, -12.0, 3.5, 5, 200),
        make_hole(10.0, 14.0, 2.5, 6, 300),
        make_hole(-12.0, 12.0, 4.0, 5, 400),
    ]
    triangles = e5_planar._triangulate_loops_visible(ordered)
    assert triangles is not None
    # Outer (4) + 4 holes (22) + 2 bridge edges per hole => N + 2H - 2 = 4 + 22 + 8 - 2 = 32
    assert len(triangles) == 32


def test_ear_clip_narrow_handles_c_ring_and_collinear_diagonal_guard() -> None:
    points, _ = _c_ring_polygon(256)
    triangles = e5_planar._ear_clip_narrow(points)
    assert triangles is not None
    assert len(triangles) == 254
    assert _triangle_area_sum(points, triangles) == pytest.approx(
        e5_planar._signed_area(points), rel=1e-9, abs=1e-9
    )

    # Strip with collinear vertices along the bottom rim: narrow-first clipping
    # must not skip collinear vertices on the diagonal and must stay valid.
    strip = [
        (0.0, 0.0),
        (1.0, 0.0),
        (2.0, 0.0),
        (3.0, 0.0),
        (3.0, 2.0),
        (2.0, 2.0),
        (1.0, 2.0),
        (0.0, 2.0),
    ]
    strip_tris = e5_planar._ear_clip_narrow(strip)
    assert strip_tris is not None
    assert len(strip_tris) == len(strip) - 2
    assert _triangle_area_sum(strip, strip_tris) == pytest.approx(6.0, abs=1e-9)


def test_triangulate_cylinder_polygon_fifo_flips_stay_within_arc_limit() -> None:
    # Build a stepped cylinder wall loop spanning 90 degrees (6 arc steps)
    # with a taller middle section so it is not a simple strip and triggers
    # ear_clip_narrow + FIFO edge-flip refinement.
    radius = 10.0
    cylinder_payload = b"\x80" + struct.pack(
        "<16d",
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        radius,
        0.0,
        2.0 * math.pi * radius,
        -10.0,
        20.0,
        1.0,
        1.0,
    )
    steps = 12
    angles = [0.5 * math.pi * i / steps for i in range(steps + 1)]
    bottom = [(radius * math.cos(a), radius * math.sin(a), 0.0) for a in angles]
    top = [
        (
            radius * math.cos(a),
            radius * math.sin(a),
            6.0 + (4.0 if 3 <= i <= 9 else 0.0),
        )
        for i, a in reversed(list(enumerate(angles)))
    ]
    ring_pts = bottom + top
    coords = {i + 1: pt for i, pt in enumerate(ring_pts)}
    edges = tuple(
        e5_planar._Edge(
            v0=i + 1,
            v1=((i + 1) % len(ring_pts)) + 1,
            p0=ring_pts[i],
            p1=ring_pts[(i + 1) % len(ring_pts)],
            edge_id=100 + i,
        )
        for i in range(len(ring_pts))
    )
    loop = e5_planar._Face(face_id=1, edges=edges)
    tris = e5_planar._triangulate_cylinder_polygon(
        cylinder_payload, loop, coords, tolerance=1e-4
    )
    assert tris is not None
    assert len(tris) == len(ring_pts) - 2
    assert not e5_planar._crosses_bore(cylinder_payload, tris, coords, {})


def test_ear_clip_takes_the_first_clean_rotation() -> None:
    # Two rotations that open with the same two ears can still differ: the
    # scan starts elsewhere. Neither may be skipped on the other's failure.
    points = [
        (4.000000000000027, 2.999999999999955),
        (1.9999999999999556, 3.000000000000062),
        (-7.703461567158281e-14, 3.0000000000000004),
        (6.967210897947953e-14, 6.93603439455837e-14),
        (5.000000000000074, -3.5882961235152706e-14),
        (9.999999999999906, -4.354966642186724e-14),
        (9.999999999999929, 3.0000000000000524),
        (7.999999999999924, 3.000000000000075),
        (5.999999999999945, 2.9999999999999516),
    ]
    assert e5_planar._ear_clip(points, list(range(len(points)))) == [(1, 2, 3), (0, 1, 3), (0, 3, 4), (0, 4, 5), (5, 6, 7), (5, 7, 8), (5, 8, 0)]


def test_ear_clip_narrow_is_blocked_by_a_convex_vertex_on_the_diagonal() -> None:
    # Rim noise of 1e-7 leaves a vertex convex by more than the tolerance and
    # still within it of another ear's diagonal.
    points = [
        (-8.617957086889113e-08, 2.999999982732403),
        (-3.62790533286151e-08, -5.584720782131589e-08),
        (4.999999982850626, 2.1675712385159992e-08),
        (10.000000065302524, -6.651186568642857e-08),
        (9.999999922958462, 2.9999999103530595),
        (8.333333428158777, 2.9999999844308127),
        (6.666666740752721, 3.000000048061508),
        (4.999999911824293, 3.000000018965045),
        (3.333333390345013, 3.000000044486353),
        (1.6666666579570237, 2.999999986055221),
    ]
    assert e5_planar._ear_clip_narrow(points) == [(9, 0, 1), (3, 4, 5), (3, 5, 6), (8, 9, 1), (8, 1, 2), (7, 8, 2), (6, 7, 2), (6, 2, 3)]


def test_cylinder_polygon_flips_sweep_the_triangles_in_order() -> None:
    # Two diagonals can be turned in either order with different results.
    radius = 10.0
    axis = (0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0)
    payload = b"\x80" + struct.pack(
        "<16d", *axis, radius, 0.0, 2.0 * math.pi * radius, -10.0, 20.0, 1.0, 1.0
    )
    ring = [
        (radius * math.cos(u / radius), radius * math.sin(u / radius), float(v))
        for u, v in [(0.0, 0.0), (2.4, 0.0), (3.7, -2.0), (4.0, 0.0), (4.3, 0.0), (6.0, 1.0), (6.0, 6.0), (4.4, 8.0), (3.5, 5.0), (3.2, 9.0), (2.5, 5.0), (0.0, 4.0)]
    ]
    edges = tuple(
        e5_planar._Edge(
            v0=i + 1,
            v1=(i + 1) % len(ring) + 1,
            p0=point,
            p1=ring[(i + 1) % len(ring)],
            edge_id=100 + i,
        )
        for i, point in enumerate(ring)
    )
    triangles = e5_planar._triangulate_cylinder_polygon(
        payload,
        e5_planar._Face(face_id=1, edges=edges),
        {i + 1: point for i, point in enumerate(ring)},
        tolerance=1e-4,
    )
    assert [tuple(key[1] for key in triangle) for triangle in triangles] == [
        (10, 11, 2),
        (3, 4, 9),
        (6, 7, 8),
        (5, 6, 8),
        (4, 5, 8),
        (4, 8, 9),
        (10, 2, 3),
        (3, 9, 10),
        (12, 1, 2),
        (12, 2, 11),
    ]


def _sphere_payload(
    radius: float,
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bytes:
    """Build a 153-byte class-0xcb sphere payload."""
    values = (
        *origin,
        radius,
        0.0,
        0.0,
        0.0,
        radius,
        0.0,
        0.0,
        0.0,
        radius,
        radius,
        0.0,
        2.0 * math.pi,
        -0.5 * math.pi,
        0.5 * math.pi,
        radius,
        0.0,
    )
    return b"\x80" + struct.pack("<19d", *values)


def _hemisphere_part(
    *,
    radius: float = 2.0,
    sphere_radius: float | None = None,
    omit_link: bool = False,
) -> bytes:
    """Build a 3-face closed hemisphere (2 top-level 0xcb sphere halves + 1 plane cap)."""
    records: list[bytes] = []
    next_id = 300

    def alloc() -> int:
        nonlocal next_id
        value = next_id
        next_id += 1
        return value

    r_geom = radius
    r_surf = radius if sphere_radius is None else sphere_radius

    sphere_id = alloc()
    records.append(_record(sphere_id, 0x00CB, _sphere_payload(r_surf)))

    plane_id = alloc()
    plane_values = (
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        1.0,
        1.0,
        -1_000_000.0,
        1_000_000.0,
        -1_000_000.0,
        1_000_000.0,
    )
    records.append(
        _record(plane_id, 0x00C8, b"\x80" + struct.pack("<15d", *plane_values))
    )

    vertex_a, vertex_b, vertex_pole = alloc(), alloc(), alloc()

    def parameter(
        curve_id: int, forms: tuple[int, ...], value: float
    ) -> int:
        pid = alloc()
        body = (
            _refs((curve_id, *forms))
            + struct.pack("<I", len(forms) + 1)
            + struct.pack("<dI", value, 1)
            + b"".join(struct.pack("<dI", value, 1) for _ in forms)
        )
        records.append(_record(pid, 0x000E, body))
        return pid

    def equator_edge(
        start_v: int, end_v: int, theta0: float, theta1: float
    ) -> dict[str, int]:
        plane_arc_id = alloc()
        sphere_line_id = alloc()
        curve_id = alloc()
        edge_id = alloc()
        u0, u1 = theta0 * r_geom, theta1 * r_geom
        arc_payload = _refs((plane_id,)) + struct.pack(
            "<7d",
            0.0,
            0.0,
            0.0,
            r_geom,
            u0,
            u1,
            1.0,
        )
        records.append(_record(plane_arc_id, 0x0097, arc_payload))
        line_payload = _refs((sphere_id,)) + struct.pack(
            "<6d", 0.0, 0.0, 1.0, 0.0, u0, u1
        )
        records.append(_record(sphere_line_id, 0x0096, line_payload))
        records.append(
            _record(
                curve_id,
                0x00BF,
                _refs((plane_arc_id, sphere_line_id)) + b"\x00" * 8,
            )
        )
        p0 = parameter(curve_id, (plane_arc_id, sphere_line_id), u0)
        p1 = parameter(curve_id, (plane_arc_id, sphere_line_id), u1)
        records.append(
            _record(
                edge_id,
                0x00FF,
                _refs((curve_id, start_v, end_v, p0, p1)) + b"\x21",
            )
        )
        return {
            "plane_pcurve": plane_arc_id,
            "sphere_pcurve": sphere_line_id,
            "edge": edge_id,
        }

    def meridian_edge(
        start_v: int, end_v: int, theta: float
    ) -> dict[str, int]:
        line_id = alloc()
        curve_id = alloc()
        edge_id = alloc()
        v1 = 0.5 * math.pi * r_geom
        line_payload = _refs((sphere_id,)) + struct.pack(
            "<6d", theta * r_geom, 0.0, 0.0, 1.0, 0.0, v1
        )
        records.append(_record(line_id, 0x0096, line_payload))
        records.append(_record(curve_id, 0x00C0, _refs((line_id,)) + b"\x00" * 8))
        p0 = parameter(curve_id, (line_id,), 0.0)
        p1 = parameter(curve_id, (line_id,), v1)
        records.append(
            _record(
                edge_id,
                0x00FF,
                _refs((curve_id, start_v, end_v, p0, p1)) + b"\x21",
            )
        )
        return {"sphere_pcurve": line_id, "edge": edge_id}

    eq_pos = equator_edge(vertex_a, vertex_b, 0.0, math.pi)
    eq_neg = equator_edge(vertex_b, vertex_a, math.pi, 2.0 * math.pi)
    mer_0 = meridian_edge(vertex_a, vertex_pole, 0.0)
    mer_pi = meridian_edge(vertex_b, vertex_pole, math.pi)

    def loop_record(pairs: list[tuple[int, int]], surface_id: int) -> int:
        loop_id = alloc()
        refs: list[int] = []
        for pcurve_id, edge_id in pairs:
            refs.extend((pcurve_id, edge_id))
        records.append(
            _record(
                loop_id,
                0x0209,
                _refs((*refs, surface_id)) + b"\x00" * (9 + 6 * len(pairs)),
            )
        )
        return loop_id

    face_ids = tuple(alloc() for _ in range(3))
    body_id = alloc()
    records.append(
        _record(
            body_id,
            0x0008,
            _refs(face_ids)
            + bytes((0x80 + len(face_ids),))
            + b"\x01\x00"
            + b"\xff\xff" * len(face_ids)
            + b"\xff\xff",
        )
    )
    if not omit_link:
        records.append(_record(alloc(), 0x0001, _refs((body_id,))))

    def face_record(face_id: int, surface_id: int, loop_ids: list[int]) -> None:
        records.append(
            _record(
                face_id,
                0x0000,
                _refs((surface_id, *loop_ids)) + b"\x01\x00",
            )
        )

    face_record(
        face_ids[0],
        plane_id,
        [
            loop_record(
                [
                    (eq_pos["plane_pcurve"], eq_pos["edge"]),
                    (eq_neg["plane_pcurve"], eq_neg["edge"]),
                ],
                plane_id,
            )
        ],
    )
    face_record(
        face_ids[1],
        sphere_id,
        [
            loop_record(
                [
                    (eq_pos["sphere_pcurve"], eq_pos["edge"]),
                    (mer_pi["sphere_pcurve"], mer_pi["edge"]),
                    (mer_0["sphere_pcurve"], mer_0["edge"]),
                ],
                sphere_id,
            )
        ],
    )
    face_record(
        face_ids[2],
        sphere_id,
        [
            loop_record(
                [
                    (eq_neg["sphere_pcurve"], eq_neg["edge"]),
                    (mer_0["sphere_pcurve"], mer_0["edge"]),
                    (mer_pi["sphere_pcurve"], mer_pi["edge"]),
                ],
                sphere_id,
            )
        ],
    )

    payload = (
        fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + b"".join(records)
    )
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600,
    )


def test_top_level_sphere_three_face_hemisphere_decodes_and_passes_l2(
    tmp_path: Path,
) -> None:
    """Top-level 0xcb sphere faces and <4-face closed bodies decode cleanly."""
    data = _hemisphere_part(radius=2.0, omit_link=False)
    decoded = e5_planar.decode(data)
    assert decoded is not None
    assert len(decoded.face_ids) == 3
    stats = mesh.mesh_stats(decoded.triangles)
    assert stats.closed and stats.manifold and stats.oriented
    expected_volume = (2.0 / 3.0) * math.pi * (2.0**3)
    volume = _signed_volume(decoded.vertices, decoded.triangles)
    assert volume == pytest.approx(expected_volume, rel=0.03)

    part = tmp_path / "hemisphere.CATPart"
    part.write_bytes(data)
    summary = build_export(part, tmp_path / "hemisphere.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert _score_export(summary)["status"] == L2_PASS

    # Fail closed when edges do not lie on the sphere surface.
    bad_sphere = _hemisphere_part(radius=2.0, sphere_radius=2.5, omit_link=False)
    assert e5_planar.decode(bad_sphere) is None


def test_unlinked_body_omitting_link_record_decodes_closed_solid(
    tmp_path: Path,
) -> None:
    """Valid closed bodies without a class-1 LINK record still decode cleanly."""
    data = _hemisphere_part(radius=2.0, omit_link=True)
    decoded = e5_planar.decode(data)
    assert decoded is not None
    assert len(decoded.face_ids) == 3
    stats = mesh.mesh_stats(decoded.triangles)
    assert stats.closed and stats.manifold and stats.oriented

    part = tmp_path / "unlinked-hemisphere.CATPart"
    part.write_bytes(data)
    summary = build_export(part, tmp_path / "unlinked-hemisphere.ply")
    validate(summary, load_schema("export-summary-v1"))
    assert _score_export(summary)["status"] == L2_PASS


def test_multiloop_cylinder_face_triangulates_hole_and_fails_closed_outside() -> None:
    """Multi-loop cylinder faces triangulate outer-minus-hole in (u, v) space."""
    radius = 5.0
    cylinder_payload = b"\x80" + struct.pack(
        "<17d",
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        0.0,
        0.0,
        1.0,
        0.0,
        radius,
        0.0,
        2.0 * math.pi * radius,
        0.0,
        10.0,
        1.0,
        1.0,
        0.0,
    )

    def cyl_pt(theta: float, z: float) -> tuple[float, float, float]:
        return (radius * math.cos(theta), radius * math.sin(theta), z)

    def uv_rect_loop(
        base_v: int,
        base_e: int,
        t0: float,
        t1: float,
        z0: float,
        z1: float,
        n_arc: int,
        coords: dict[int, tuple[float, float, float]],
    ) -> e5_planar._Face:
        v0, v1, v2, v3 = base_v, base_v + 1, base_v + 2, base_v + 3
        coords[v0] = cyl_pt(t0, z0)
        coords[v1] = cyl_pt(t1, z0)
        coords[v2] = cyl_pt(t1, z1)
        coords[v3] = cyl_pt(t0, z1)
        bot_mids = tuple(
            cyl_pt(t0 + (t1 - t0) * i / n_arc, z0) for i in range(1, n_arc)
        )
        top_mids = tuple(
            cyl_pt(t1 + (t0 - t1) * i / n_arc, z1) for i in range(1, n_arc)
        )
        edges = (
            e5_planar._Edge(v0, v1, coords[v0], coords[v1], bot_mids, base_e),
            e5_planar._Edge(v1, v2, coords[v1], coords[v2], (), base_e + 1),
            e5_planar._Edge(v2, v3, coords[v2], coords[v3], top_mids, base_e + 2),
            e5_planar._Edge(v3, v0, coords[v3], coords[v0], (), base_e + 3),
        )
        return e5_planar._Face(face_id=1, edges=edges)

    coords: dict[int, tuple[float, float, float]] = {}
    outer = uv_rect_loop(10, 100, 0.0, math.pi / 3.0, 0.0, 10.0, 8, coords)
    hole = uv_rect_loop(20, 200, math.pi / 9.0, 2.0 * math.pi / 9.0, 3.0, 7.0, 4, coords)

    triangles = e5_planar._triangulate_cylinder_multiloop(
        cylinder_payload, (outer, hole), coords, 1e-6
    )
    assert triangles is not None
    # Outer loop has 2*(8+1) = 18 vertices, hole has 2*(4+1) = 10 vertices -> 18 + 10 = 28 triangles.
    assert len(triangles) == 28

    # Hole outside the outer loop must fail closed.
    bad_coords: dict[int, tuple[float, float, float]] = {}
    outer_ok = uv_rect_loop(10, 100, 0.0, math.pi / 3.0, 0.0, 10.0, 8, bad_coords)
    outside_hole = uv_rect_loop(
        20, 200, math.pi / 9.0, 2.0 * math.pi / 9.0, 12.0, 15.0, 4, bad_coords
    )
    assert (
        e5_planar._triangulate_cylinder_multiloop(
            cylinder_payload, (outer_ok, outside_hole), bad_coords, 1e-6
        )
        is None
    )


@pytest.mark.parametrize("sides, tries", [(10, 10), (251, 251), (1000, 17), (5000, 2)])
def test_ear_clip_bounds_the_rotations_of_a_large_polygon(
    monkeypatch: pytest.MonkeyPatch, sides: int, tries: int
) -> None:
    # A damaged part can give a loop of hundreds of corners that never clips;
    # every rotation of it is quadratic.
    calls: list[int] = []
    monkeypatch.setattr(
        e5_planar, "_ear_clip_once", lambda points, ids, start=0: calls.append(start)
    )
    points = [
        (math.cos(2 * math.pi * k / sides), math.sin(2 * math.pi * k / sides))
        for k in range(sides)
    ]
    assert e5_planar._ear_clip(points, list(range(sides))) is None
    assert len(calls) == tries
