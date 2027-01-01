"""Stdlib-only RGBA PNG encoder (zlib + struct).

Produces deterministic 8-bit RGBA (color type 6) PNG streams with no
ancillary timestamps or metadata chunks so identical pixel buffers always
serialize to identical bytes.
"""

from __future__ import annotations

import struct
import zlib
from typing import BinaryIO

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_COLOR_TYPE_RGBA = 6
_BIT_DEPTH_8 = 8
_ZLIB_LEVEL = 6


def _pack_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Pack a single PNG chunk: length + type + payload + CRC32."""
    crc = zlib.crc32(chunk_type)
    crc = zlib.crc32(data, crc) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_rgba_png(width: int, height: int, pixels: bytes | bytearray | memoryview) -> bytes:
    """Encode a flat row-major RGBA buffer into PNG bytes.

    ``pixels`` must contain exactly ``width * height * 4`` bytes in
    top-to-bottom, left-to-right ``(R, G, B, A)`` order.
    """
    if width < 1 or height < 1:
        raise ValueError(f"invalid PNG dimensions: {width}x{height}")
    row_bytes = width * 4
    expected = row_bytes * height
    view = memoryview(pixels)
    if len(view) != expected:
        raise ValueError(
            f"RGBA buffer length mismatch: expected {expected} bytes for "
            f"{width}x{height}, got {len(view)}"
        )

    # Prepend filter-type byte 0 (None) to each scanline using slice copies.
    stride = row_bytes + 1
    raw = bytearray(stride * height)
    for y in range(height):
        src_start = y * row_bytes
        dst_start = y * stride
        raw[dst_start] = 0
        raw[dst_start + 1 : dst_start + stride] = view[src_start : src_start + row_bytes]

    ihdr = struct.pack(
        ">IIBBBBB",
        width,
        height,
        _BIT_DEPTH_8,
        _COLOR_TYPE_RGBA,
        0,  # compression method: deflate
        0,  # filter method: adaptive
        0,  # interlace method: none
    )
    idat = zlib.compress(bytes(raw), level=_ZLIB_LEVEL)
    return (
        PNG_SIGNATURE
        + _pack_chunk(b"IHDR", ihdr)
        + _pack_chunk(b"IDAT", idat)
        + _pack_chunk(b"IEND", b"")
    )


def write_rgba_png(
    fh: BinaryIO,
    width: int,
    height: int,
    pixels: bytes | bytearray | memoryview,
) -> None:
    """Write a deterministic RGBA PNG to the open binary handle ``fh``."""
    fh.write(encode_rgba_png(width, height, pixels))
