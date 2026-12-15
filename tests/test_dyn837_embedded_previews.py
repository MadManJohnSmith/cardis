"""dyn-837 (#925, N-802): embedded preview images, re-derived from its CSVs.

The corpus scan is not repeated here (CI has no corpus): the test checks that
the committed note's tables are exactly what the committed CSVs give, that
the CSVs agree with each other, and the image boundary parsers on synthetic
images wrapped in noise (standard library only: CI installs no Pillow, so
the decode step is stubbed).
"""

from __future__ import annotations

import importlib.util
import struct
import sys
import zlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "dyn837_previews", ROOT / "scripts/triage/build_dyn837_embedded_previews.py"
)
assert _spec and _spec.loader
dyn837 = importlib.util.module_from_spec(_spec)
sys.modules["dyn837_previews"] = dyn837
_spec.loader.exec_module(dyn837)


def _csvs():
    return (
        dyn837.read_csv(dyn837.IMAGES_CSV),
        dyn837.read_csv(dyn837.FILES_CSV),
        dyn837.read_csv(dyn837.EMPTY_CSV),
    )


def test_note_tables_rederive_from_the_csvs() -> None:
    note = dyn837.NOTE.read_text(encoding="utf-8")
    assert note == dyn837.splice(note, dyn837.render_tables(*_csvs()))


def test_csvs_are_consistent() -> None:
    images, files, empty = _csvs()
    assert images and files and len(empty) == 72
    assert dyn837.consistency(images, files, empty) == []


def test_blank_verdict_matches_zero_foreground() -> None:
    for row in dyn837.read_csv(dyn837.EMPTY_CSV):
        if row["preview_shows"] == "blank":
            assert float(row["max_fg_fraction"]) == 0.0, row["sha256"][:12]
        elif row["preview_shows"] in ("shaded", "wireframe"):
            assert float(row["max_fg_fraction"]) > 0.0, row["sha256"][:12]


def test_check_passes() -> None:
    assert dyn837.check() == 0


def _png() -> bytes:
    """A minimal 2x1 RGB PNG built with the standard library."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    ihdr = struct.pack(">IIBBBBB", 2, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" + bytes([40, 40, 90, 255, 255, 0]))
    return dyn837.PNG_SIG + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _bmp() -> bytes:
    """A 2x1 24-bit BMP (rows padded to 4 bytes)."""
    pixels = bytes([90, 40, 40, 0, 255, 255]) + b"\x00\x00"
    dib = struct.pack("<IiiHHIIiiII", 40, 2, 1, 1, 24, 0, len(pixels), 2835, 2835, 0, 0)
    size = 14 + len(dib) + len(pixels)
    return b"BM" + struct.pack("<IHHI", size, 0, 0, 14 + len(dib)) + dib + pixels


def _jpeg() -> bytes:
    """A JPEG-shaped marker stream: APP0, SOS, entropy data with stuffed
    ``FF 00``, an ``RST0`` and ``FF FF`` fill, then EOI.  Not decodable; the
    boundary parser only reads its structure."""
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    sos = b"\xff\xda" + struct.pack(">H", 8) + b"\x01\x01\x00\x00\x3f\x00"
    entropy = b"\x12\xff\x00\x34\xff\xd0\x56\xff\xff\xd9"
    return b"\xff\xd8" + app0 + sos + entropy


IMAGES = {"png": _png, "jpeg": _jpeg, "bmp": _bmp}
NOISE = b"\x00BM\x01\x02\xff\xd8\xff\x00\x89PNG\x00" * 7


def _stub(blob: bytes):
    return (2, 1, "RGB", 0.5)


@pytest.mark.parametrize("kind", sorted(IMAGES))
def test_finds_embedded_image_amid_noise(kind: str) -> None:
    blob = IMAGES[kind]()
    assert dyn837.SIZERS[kind](blob, 0) == len(blob)
    data = NOISE + blob + NOISE
    hits, found = dyn837.find_images(data, decode=_stub)
    assert hits[kind] >= 1
    assert [f[:3] for f in found] == [(kind, len(NOISE), len(blob))]


@pytest.mark.parametrize("kind", sorted(IMAGES))
def test_truncated_image_is_not_counted(kind: str) -> None:
    blob = IMAGES[kind]()
    assert dyn837.SIZERS[kind](blob[:-3], 0) is None


def test_bmp_header_rejects_random_bm() -> None:
    data = b"BM" + struct.pack("<IHHII", 100, 0, 0, 54, 41) + bytes(100)
    assert dyn837.bmp_size(data, 0) is None  # DIB header size 41 is not a BMP

