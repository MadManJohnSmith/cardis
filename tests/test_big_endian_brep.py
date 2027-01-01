"""The E5 B-rep stream written big-endian (#806)."""

import struct
from pathlib import Path

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import big_endian_brep, build_export, e5_planar, grid

import fixtures_gen
from test_e5_planar import _cube_part


def _swap(data: bytes, width: int) -> bytes:
    return b"".join(data[at : at + width][::-1] for at in range(0, len(data), width))


def _big(cls: int, payload: bytes) -> bytes:
    """The payload of one little-endian record in the big-endian form."""
    if cls == e5_planar.PLANE:
        return payload[:1] + _swap(payload[1:], 8)
    refs = e5_planar._references(payload)
    if cls not in (0x96, 0x0E, 0x200, 0x1FF, 0x208, 0x209):
        return payload
    head, tail = payload[: refs[1]], payload[refs[1] :]
    if cls == 0x96:
        return head + _swap(tail, 8)
    if cls == 0x0E:
        entries = b"".join(
            tail[at : at + 8][::-1] + tail[at + 8 : at + 12][::-1]
            for at in range(4, len(tail), 12)
        )
        return head + tail[:4][::-1] + entries
    if cls == 0x200:
        return head + tail[1::-1] + b"\x01"
    if cls == 0x1FF:
        return head + tail[1::-1] + tail[2:]
    count = e5_planar._reference_token(tail, 0)[1]
    return head + tail[:count] + _swap(tail[count:], 2)


def big_endian_cube() -> bytes:
    """The E5 cube of ``test_e5_planar`` with its stream byte-swapped."""
    cube = _cube_part()
    ((lo, hi),) = grid.regions(cube)
    stream = b""
    for _run, payload, end, cls in grid._records(cube, lo, hi):
        start = payload - grid.E5_HEADER_BYTES
        record_id = struct.unpack_from("<I", cube, start + 9)[0]
        body = _big(cls, cube[payload:end])
        stream += cube[start : start + 3]
        stream += struct.pack(">HII", cls, len(body), record_id) + body
    return fixtures_gen.build_catpart(
        header_dword=0x0000_0100,
        payload=fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
        + b"\x00" * 64
        + stream,
        pad_before_table=0x600,
    )


def test_the_stream_decodes_like_the_little_endian_one() -> None:
    part = big_endian_cube()
    assert e5_planar.decode(part) is None
    body = big_endian_brep.decode(part)
    assert body is not None
    assert body.vertices == e5_planar.decode(_cube_part()).vertices
    assert body.triangles == e5_planar.decode(_cube_part()).triangles


def test_a_little_endian_stream_is_not_read() -> None:
    assert big_endian_brep.frame_records(_cube_part()) is None


def test_a_repeated_id_refuses_the_stream() -> None:
    part = bytearray(big_endian_cube())
    first = part.index(b"\xe5\x0d")
    second = part.index(b"\xe5\x0d", first + 13)
    part[second + 9 : second + 13] = part[first + 9 : first + 13]
    assert big_endian_brep.frame_records(bytes(part)) is None


def test_the_export_meshes_a_big_endian_stream(tmp_path: Path) -> None:
    part = tmp_path / "big.CATPart"
    part.write_bytes(big_endian_cube())
    summary = build_export(part, tmp_path / "big.ply")
    assert _score_export(summary)["status"] == L2_PASS
    assert (summary["vertex_count"], summary["triangle_count"]) == (8, 12)
