"""dyn-837 (#925, N-802): embedded preview images, re-derived from its CSVs.

The corpus scan is not repeated here (CI has no corpus): the test checks that
the committed note's tables are exactly what the committed CSVs give, that
the CSVs agree with each other, and the image boundary parsers on synthetic
images wrapped in noise.
"""

from __future__ import annotations

import importlib.util
import io
import struct
import sys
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


def _image(fmt: str) -> bytes:
    from PIL import Image

    im = Image.new("RGB", (16, 12), (40, 40, 90))
    for x in range(4, 10):
        im.putpixel((x, 6), (255, 255, 0))
    buf = io.BytesIO()
    im.save(buf, format=fmt)
    return buf.getvalue()


@pytest.mark.parametrize("fmt,kind", [("PNG", "png"), ("JPEG", "jpeg"), ("BMP", "bmp")])
def test_finds_embedded_image_amid_noise(fmt: str, kind: str) -> None:
    pytest.importorskip("PIL")
    blob = _image(fmt)
    # Decoy signatures before the real image: none of them parses.
    noise = b"\x00BM\x01\x02\xff\xd8\xff\x00\x89PNG\x00" * 7
    data = noise + blob + noise
    hits, found = dyn837.find_images(data)
    assert hits[kind] >= 1
    assert len(found) == 1
    got_kind, off, size, w, h, _mode, fg = found[0]
    assert (got_kind, off, size, w, h) == (kind, len(noise), len(blob), 16, 12)
    assert fg > 0


def test_bmp_header_rejects_random_bm() -> None:
    data = b"BM" + struct.pack("<IHHII", 100, 0, 0, 54, 41) + bytes(100)
    assert dyn837.bmp_size(data, 0) is None  # DIB header size 41 is not a BMP


def test_truncated_jpeg_is_not_counted() -> None:
    pytest.importorskip("PIL")
    blob = _image("JPEG")
    assert dyn837.jpeg_size(blob, 0) == len(blob)
    assert dyn837.jpeg_size(blob[:-10], 0) is None
