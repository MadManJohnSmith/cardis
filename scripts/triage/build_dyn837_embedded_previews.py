#!/usr/bin/env python3
"""Build the dyn-837 census of preview images embedded in Dev files (#925, N-802).

Frame: every Dev row of ``manifests/corpus-manifest.csv`` (parts and
products).  The manifest is filtered to ``split == dev`` before any path is
resolved, so no held-out file is opened.

``--scan`` reads each Dev file under ``--corpus-root`` and finds every PNG,
JPEG and BMP signature (``89 50 4E 47``, ``FF D8 FF``, ``42 4D``).  A
signature hit counts as an embedded image only when the bytes from it parse
as a whole image of that type and Pillow decodes them:

* PNG: the 8-byte signature, then chunks (4-byte length, 4-letter type)
  from ``IHDR`` to ``IEND``; the size runs to the end of ``IEND``;
* JPEG: marker segments from SOI; after each SOS the entropy-coded data
  is skipped (``FF 00``, ``FF FF`` fill and ``RSTn`` do not end it) until
  the next marker; the size runs to EOI (``FF D9``) inclusive;
* BMP: a 14-byte file header whose reserved words are zero, a DIB header
  size of 12, 40, 52, 56, 64, 108 or 124, a pixel-data offset inside the
  declared file size and that size inside the file.

A hit inside an image already accepted (e.g. an EXIF thumbnail) is not
counted again.  For each image the scan records its type, byte offset,
size, pixel dimensions and ``fg_fraction``: the share of pixels whose
largest RGB channel difference from the image's most common colour exceeds
``FG_DELTA`` (0 for a preview that is background only).  ``--png-dir``
(outside the repository) receives each image as a file for viewing; images
are never committed.  It writes:

* ``docs/evidence/data/dyn-837-embedded-images.csv``: one row per image
  (``sha256``, ``image_type``, ``offset``, ``size`` and the measures above);
* ``docs/evidence/data/dyn-837-scanned-files.csv``: one row per Dev
  manifest row: whether the file was present, raw signature hits per type
  and accepted images;
* ``docs/evidence/data/dyn-837-empty-mesh-previews.csv``: one row per
  dyn-810 ``empty-mesh`` part (the Dev parts that export zero triangles)
  with its previews and the manual columns ``preview_shows`` and
  ``description``.  A rescan keeps those two columns; they are written by
  a person (or agent) looking at the images, never by this script.

``--check`` needs no corpus: it checks the three CSVs' columns, that every
row is a Dev manifest row, that the empty-mesh rows are exactly the dyn-810
``empty-mesh`` rows, that the per-file and per-part image counts agree with
the image CSV, that every verdict is one of ``VERDICTS`` with a description,
and that the tables in the note are the ones the CSVs give.
"""

from __future__ import annotations

import argparse
import csv
import io
import re
import struct
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
FRAME_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-810-p50-negative-map.csv"
DYN822_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-822-render-check.csv"
DATA = ROOT / "docs" / "evidence" / "data"
IMAGES_CSV = DATA / "dyn-837-embedded-images.csv"
FILES_CSV = DATA / "dyn-837-scanned-files.csv"
EMPTY_CSV = DATA / "dyn-837-empty-mesh-previews.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-15-dyn-837-embedded-previews.md"
BEGIN = "<!-- dyn-837:result-tables:begin (written by the builder from the CSVs; do not edit) -->"
END = "<!-- dyn-837:result-tables:end -->"

TYPES = ("png", "jpeg", "bmp")
SIGNATURES = {"png": b"\x89PNG", "jpeg": b"\xff\xd8\xff", "bmp": b"BM"}
PNG_SIG = b"\x89PNG\r\n\x1a\n"
BMP_DIB_SIZES = (12, 40, 52, 56, 64, 108, 124)
FG_DELTA = 40
VERDICTS = ("shaded", "wireframe", "reference-only", "blank", "no-preview")

IMAGE_COLUMNS = [
    "sha256",
    "kind",
    "image_type",
    "offset",
    "size",
    "width",
    "height",
    "mode",
    "fg_fraction",
]
FILE_COLUMNS = [
    "sha256",
    "kind",
    "scanned",
    "png_sig_hits",
    "jpeg_sig_hits",
    "bmp_sig_hits",
    "images",
]
EMPTY_COLUMNS = [
    "sha256",
    "path",
    "dyn129_disposition",
    "dyn822_shape_visible",
    "previews",
    "max_fg_fraction",
    "preview_shows",
    "description",
]
JUDGEMENT = ("preview_shows", "description")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, columns: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as fh:
        return next(csv.reader(fh))


def dev_manifest() -> dict[str, dict[str, str]]:
    return {r["sha256"]: r for r in read_csv(MANIFEST) if r["split"] == "dev"}


def empty_mesh_frame() -> list[dict[str, str]]:
    return sorted(
        (r for r in read_csv(FRAME_CSV) if r["l2_class_today"] == "empty-mesh"),
        key=lambda r: r["sha256"],
    )


# --- image boundaries ---------------------------------------------------------


def png_size(data: bytes, off: int) -> int | None:
    """Bytes of the PNG at ``off`` up to the end of IEND, or None."""
    if data[off : off + 8] != PNG_SIG:
        return None
    i, first = off + 8, True
    while i + 12 <= len(data):
        length = struct.unpack(">I", data[i : i + 4])[0]
        ctype = data[i + 4 : i + 8]
        if not re.fullmatch(rb"[A-Za-z]{4}", ctype) or (first and ctype != b"IHDR"):
            return None
        first = False
        i += 12 + length
        if i > len(data):
            return None
        if ctype == b"IEND":
            return i - off
    return None


def jpeg_size(data: bytes, off: int) -> int | None:
    """Bytes of the JPEG at ``off`` up to EOI inclusive, or None."""
    n = len(data)
    i = off + 2
    while i + 2 <= n:
        if data[i] != 0xFF:
            return None
        while i < n and data[i] == 0xFF:
            i += 1
        if i >= n:
            return None
        marker = data[i]
        i += 1
        if marker == 0xD9:
            return i - off
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0x00 or i + 2 > n:
            return None
        length = struct.unpack(">H", data[i : i + 2])[0]
        if length < 2:
            return None
        i += length
        if marker == 0xDA:
            j = i
            while True:
                j = data.find(b"\xff", j)
                if j < 0 or j + 1 >= n:
                    return None
                nxt = data[j + 1]
                if nxt == 0xFF:
                    j += 1
                elif nxt == 0x00 or 0xD0 <= nxt <= 0xD7:
                    j += 2
                else:
                    break
            i = j
    return None


def bmp_size(data: bytes, off: int) -> int | None:
    """The declared size of a plausible BMP at ``off``, or None."""
    if off + 18 > len(data):
        return None
    fsize, r1, r2, pix, dib = struct.unpack("<IHHII", data[off + 2 : off + 18])
    if r1 or r2 or dib not in BMP_DIB_SIZES:
        return None
    if fsize < 14 + dib or off + fsize > len(data) or not 14 + dib <= pix <= fsize:
        return None
    return fsize


SIZERS = {"png": png_size, "jpeg": jpeg_size, "bmp": bmp_size}


def measure(blob: bytes):
    """(width, height, mode, fg_fraction) of a decodable image, else None."""
    from PIL import Image

    try:
        im = Image.open(io.BytesIO(blob))
        im.load()
    except Exception:
        return None
    rgb = im.convert("RGB")
    w, h = rgb.size
    colors = rgb.getcolors(w * h) or []
    if not colors:
        return None
    bg = max(colors)[1]
    fg = sum(c for c, px in colors if max(abs(a - b) for a, b in zip(px, bg)) > FG_DELTA)
    return w, h, im.mode, round(fg / (w * h), 4)


def find_images(data: bytes, decode=measure):
    """Signature hits per type and the accepted images, by offset.

    ``decode`` (default ``measure``) returns the image measures or None; a
    test can pass a stub so the boundary parsers run without Pillow.
    """
    hits: dict[str, list[int]] = {
        t: [m.start() for m in re.finditer(re.escape(s), data)] for t, s in SIGNATURES.items()
    }
    found, spans = [], []
    for off, kind in sorted((o, t) for t, offs in hits.items() for o in offs):
        if any(a <= off < b for a, b in spans):
            continue
        size = SIZERS[kind](data, off)
        if size is None:
            continue
        m = decode(data[off : off + size])
        if m is None:
            continue
        spans.append((off, off + size))
        found.append((kind, off, size) + m)
    return {t: len(v) for t, v in hits.items()}, found


# --- scan ---------------------------------------------------------------------


def scan(corpus_root: Path, png_dir: Path | None) -> int:
    if png_dir is not None:
        png_dir = png_dir.resolve()
        if png_dir.is_relative_to(ROOT):
            raise SystemExit("dyn-837: --png-dir must be outside the repository")
        png_dir.mkdir(parents=True, exist_ok=True)
    dev = dev_manifest()
    images, files = [], []
    for sha in sorted(dev):
        m = dev[sha]
        path = corpus_root / m["local_path"]
        row = {"sha256": sha, "kind": m["kind"], "scanned": "no"}
        row.update({f"{t}_sig_hits": "" for t in TYPES} | {"images": ""})
        if path.is_file():
            data = path.read_bytes()
            hits, found = find_images(data)
            row.update({"scanned": "yes", "images": len(found)})
            row.update({f"{t}_sig_hits": hits[t] for t in TYPES})
            for kind, off, size, w, h, mode, fg in found:
                images.append(
                    {"sha256": sha, "kind": m["kind"], "image_type": kind, "offset": off,
                     "size": size, "width": w, "height": h, "mode": mode, "fg_fraction": fg}
                )
                if png_dir is not None:
                    ext = {"jpeg": "jpg"}.get(kind, kind)
                    (png_dir / f"{sha[:12]}-{off}.{ext}").write_bytes(data[off : off + size])
        files.append(row)
    write_csv(IMAGES_CSV, IMAGE_COLUMNS, images)
    write_csv(FILES_CSV, FILE_COLUMNS, files)

    kept = {r["sha256"]: r for r in read_csv(EMPTY_CSV)} if EMPTY_CSV.is_file() else {}
    dyn822 = {r["sha256"]: r["shape_visible"] for r in read_csv(DYN822_CSV)}
    by_sha: dict[str, list[dict[str, object]]] = {}
    for im in images:
        by_sha.setdefault(im["sha256"], []).append(im)
    empty = []
    for r in empty_mesh_frame():
        sha = r["sha256"]
        if sha not in dev:
            raise SystemExit(f"dyn-837: {sha[:12]} is not a Dev manifest row")
        ims = by_sha.get(sha, [])
        row = {
            "sha256": sha,
            "path": r["path"],
            "dyn129_disposition": r["dyn129_disposition"],
            "dyn822_shape_visible": dyn822.get(sha, ""),
            "previews": len(ims),
            "max_fg_fraction": max((float(i["fg_fraction"]) for i in ims), default=""),
            "preview_shows": "no-preview" if not ims else "",
            "description": "",
        }
        old = kept.get(sha)
        if old:
            row.update({k: old[k] for k in JUDGEMENT if old.get(k)})
        empty.append(row)
    write_csv(EMPTY_CSV, EMPTY_COLUMNS, empty)
    scanned = sum(f["scanned"] == "yes" for f in files)
    print(f"dyn-837: {scanned}/{len(files)} Dev files scanned, {len(images)} images, "
          f"{len(empty)} empty-mesh rows")
    return 0


# --- tables and check ---------------------------------------------------------


def _int(v: str) -> int:
    return int(v) if v else 0


def render_tables(images, files, empty) -> str:
    scanned = [f for f in files if f["scanned"] == "yes"]
    lines = [
        "| kind | Dev rows | scanned | without an image | images | PNG hits | JPEG hits | BMP hits |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for kind in ("part", "product"):
        fs = [f for f in files if f["kind"] == kind]
        sc = [f for f in fs if f["scanned"] == "yes"]
        lines.append(
            f"| {kind} | {len(fs)} | {len(sc)} | {sum(_int(f['images']) == 0 for f in sc)} | "
            f"{sum(_int(f['images']) for f in sc)} | "
            + " | ".join(str(sum(_int(f[f'{t}_sig_hits']) for f in sc)) for t in TYPES)
            + " |"
        )
    lines.append(
        f"| all | {len(files)} | {len(scanned)} | {sum(_int(f['images']) == 0 for f in scanned)} | "
        f"{len(images)} | "
        + " | ".join(str(sum(_int(f[f'{t}_sig_hits']) for f in scanned)) for t in TYPES)
        + " |"
    )
    lines += ["", "| image type | images | min size (B) | median size (B) | max size (B) | dimensions |",
              "|---|---|---|---|---|---|"]
    for t in TYPES:
        sizes = sorted(int(i["size"]) for i in images if i["image_type"] == t)
        dims = Counter(f"{i['width']}x{i['height']}" for i in images if i["image_type"] == t)
        if sizes:
            med = sizes[len(sizes) // 2]
            dim = ", ".join(f"{d} ({n})" for d, n in sorted(dims.items()))
            lines.append(f"| {t} | {len(sizes)} | {sizes[0]} | {med} | {sizes[-1]} | {dim} |")
        else:
            lines.append(f"| {t} | 0 | - | - | - | - |")
    per_file = Counter(_int(f["images"]) for f in scanned)
    lines += ["", "| images per scanned file | files |", "|---|---|"]
    lines += [f"| {k} | {per_file[k]} |" for k in sorted(per_file)]
    lines += ["", "| empty-mesh preview shows (manual verdict) | parts | dyn-822 shape visible: yes | no |",
              "|---|---|---|---|"]
    for v in VERDICTS:
        rs = [r for r in empty if r["preview_shows"] == v]
        yes = sum(r["dyn822_shape_visible"] == "yes" for r in rs)
        lines.append(f"| {v} | {len(rs)} | {yes} | {len(rs) - yes} |")
    lines.append(f"| all | {len(empty)} | {sum(r['dyn822_shape_visible'] == 'yes' for r in empty)} | "
                 f"{sum(r['dyn822_shape_visible'] != 'yes' for r in empty)} |")
    shaded = [r for r in empty if r["preview_shows"] == "shaded"]
    lines += ["", "| sha12 | part | dyn-129 disposition | dyn-822 | what the preview shows (manual) |",
              "|---|---|---|---|---|"]
    for r in shaded:
        part = r["path"].rsplit("/", 1)[-1].rsplit(".", 1)[0]
        lines.append(f"| {r['sha256'][:12]} | `{part}` | {r['dyn129_disposition']} | "
                     f"{r['dyn822_shape_visible']} | {r['description']} |")
    return "\n".join(lines)


def splice(note: str, tables: str) -> str:
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit("dyn-837: result-table markers not found in the note")
    return f"{head}{BEGIN}\n{tables}\n{END}{tail}"


def consistency(images, files, empty) -> list[str]:
    errs: list[str] = []
    dev = dev_manifest()
    for name, rows in (("images", images), ("files", files), ("empty", empty)):
        for r in rows:
            if r["sha256"] not in dev:
                errs.append(f"{name}: {r['sha256'][:12]} is not a Dev manifest row")
    if sorted(f["sha256"] for f in files) != sorted(dev):
        errs.append("files: rows are not exactly the Dev manifest rows")
    count = Counter(i["sha256"] for i in images)
    for f in files:
        if f["scanned"] == "yes":
            if _int(f["images"]) != count[f["sha256"]]:
                errs.append(f"files: {f['sha256'][:12]} images != image rows")
        elif f["scanned"] != "no" or count[f["sha256"]]:
            errs.append(f"files: {f['sha256'][:12]} unscanned row with images")
    for i in images:
        if i["image_type"] not in TYPES or int(i["size"]) <= 0 or int(i["offset"]) < 0:
            errs.append(f"images: bad row {i['sha256'][:12]}@{i['offset']}")
    if [r["sha256"] for r in empty] != [r["sha256"] for r in empty_mesh_frame()]:
        errs.append("empty: rows are not the dyn-810 empty-mesh rows")
    for r in empty:
        if _int(r["previews"]) != count[r["sha256"]]:
            errs.append(f"empty: {r['sha256'][:12]} previews != image rows")
        if r["preview_shows"] not in VERDICTS:
            errs.append(f"empty: {r['sha256'][:12]} verdict {r['preview_shows']!r}")
        elif (r["preview_shows"] == "no-preview") != (count[r["sha256"]] == 0):
            errs.append(f"empty: {r['sha256'][:12]} no-preview disagrees with the image rows")
        if not r["description"].strip():
            errs.append(f"empty: {r['sha256'][:12]} has no description")
    return errs


def check() -> int:
    errs = []
    for path, cols in ((IMAGES_CSV, IMAGE_COLUMNS), (FILES_CSV, FILE_COLUMNS), (EMPTY_CSV, EMPTY_COLUMNS)):
        if header(path) != cols:
            errs.append(f"{path.name}: columns differ from the builder's")
    if errs:
        print("\n".join(f"dyn-837: FAIL {e}" for e in errs), file=sys.stderr)
        return 1
    images, files, empty = read_csv(IMAGES_CSV), read_csv(FILES_CSV), read_csv(EMPTY_CSV)
    errs = consistency(images, files, empty)
    note = NOTE.read_text(encoding="utf-8")
    if note != splice(note, render_tables(images, files, empty)):
        errs.append(f"{NOTE.name}: tables out of date (rerun with --tables)")
    if errs:
        print("\n".join(f"dyn-837: FAIL {e}" for e in errs), file=sys.stderr)
        return 1
    print(f"dyn-837: ok, {len(images)} images, {len(files)} Dev rows, {len(empty)} empty-mesh rows")
    return 0


def write_tables() -> int:
    images, files, empty = read_csv(IMAGES_CSV), read_csv(FILES_CSV), read_csv(EMPTY_CSV)
    note = NOTE.read_text(encoding="utf-8")
    NOTE.write_text(splice(note, render_tables(images, files, empty)), encoding="utf-8")
    print("dyn-837: wrote the note's tables")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--scan", action="store_true", help="scan the Dev corpus, write the CSVs")
    mode.add_argument("--tables", action="store_true", help="write the note's tables from the CSVs")
    mode.add_argument("--check", action="store_true", help="check CSVs and note, write nothing")
    ap.add_argument("--corpus-root", type=Path, help="directory that holds corpus/... (local_path)")
    ap.add_argument("--png-dir", type=Path, help="write each image here (outside the repo)")
    args = ap.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            ap.error("--scan needs --corpus-root")
        return scan(args.corpus_root, args.png_dir)
    if args.tables:
        return write_tables()
    return check()


if __name__ == "__main__":
    sys.exit(main())
