#!/usr/bin/env python3
"""Rename the save-time ``document_name`` in copies of 10 Dev parts (N-530, #892).

A scratch writer, not a product feature: for each selected Dev file the
identity block's name2 (``catpart.identity``, payload-blocks.md 5.2) is
replaced by a longer name, and every documented length/offset field that
the size change makes stale is listed and rewritten.  Edited copies go to a
``tempfile.TemporaryDirectory`` and are deleted after measurement; nothing
is written to the corpus directory and no edited file is committed.

Selection (deterministic).  Manifest rows are filtered to ``split == dev``
and ``kind == part`` before any path is built (held-out files are never
opened).  A file is eligible when it is present under ``--corpus-root``, is
a clean L1 parse, carries a non-null ``document_name``, ends with the
``CB__END`` trailer, has the ff x 8 header (single tail region), and
:func:`catpart.rewrite.plan_rewrite` covers every byte with a complete
primary catalog walk (so every catalog region record is known) on which
every stored copy of each region length agrees (laws W2/W3, end block).  Eligible
files are grouped by release (``detected_version[:5]``, ``unknown`` for no
marker), each group ordered by sha256, and taken round-robin over the
groups in release order until 10 are chosen.

Edit.  ``<stem>.<ext>`` becomes ``<stem>_N530.<ext>`` (+5 bytes): the old
name bytes ``[s, s + n)`` are replaced in place, so every byte at or after
``s + n`` moves by +5.

Fields (one row of the fields CSV per field instance that changes):

- ``identity-name2-len``  the tag34 u8 length before name2 (payload-blocks.md
  5.2, D2);
- ``header-dword8``       the tail region start, u32be at 8 (header.md 1.1,
  law H1);
- ``trailer-B``           the registration block offset, u32be at size-32
  (trailer.md 4.1, TR-B-lt-d8), when B moves;
- ``catalog-X``           the xrec X (u32be, entry + 85) of every catalog
  region that starts after the edit (tail-catalog.md 2.3);
- ``catalog-Y``           every stored copy of the length of the region
  that contains the edit: hdr84 Y (entry + 13), xrec Y twice (entry + 89,
  + 93) and the previous entry's fil87 Ynext (entry + 113; for the first
  named entry, the entry-0 record + 1), laws W2/W3;
- ``trailer-C-D``/``endblock-Y`` the final region's length copies, only when
  the edit falls inside the final region [B, B + C).

The identity block's own framing byte (``22 <u8>``, payload-blocks.md 5.1)
is recorded per file (``block_u8_after_22``) but not rewritten.

Header dword12 and trailer G (the tail length) never change: the tail is not
edited.  Each copy is measured in variants (variants CSV): ``none`` (edit
only), ``full`` (every field above) and ``full-minus-<family>`` (all but
one family).  Per variant: the fitness runner's L1 class
(``catpart.fitness.runner._classify_file``), whether the reader reports the
new name, whether the round-trip writer's plan still covers every byte with
a complete walk of the same entry count, and which report keys differ from
the original's.

Run: python3 -I scripts/triage/n530_rename_integrity_fields.py --corpus-root DIR
(DIR contains ``corpus/``; a few seconds).  Writes
docs/evidence/data/dyn-805-rename-fields-raw.csv and
docs/evidence/data/dyn-805-rename-variants-raw.csv; the note's table is
built from them by scripts/triage/build_dyn805_rename_integrity_fields.py.
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart import header, identity, rewrite, trailer  # noqa: E402
from catpart.cli import build_inspect_report  # noqa: E402
from catpart.fitness import runner  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
DATA = ROOT / "docs" / "evidence" / "data"
FIELDS_CSV = DATA / "dyn-805-rename-fields-raw.csv"
VARIANTS_CSV = DATA / "dyn-805-rename-variants-raw.csv"
N_FILES = 10
SUFFIX = "_N530"

FIELD_COLUMNS = [
    "sha12", "family", "field", "offset", "encoding", "old_value", "new_value", "region",
]
VARIANT_COLUMNS = [
    "sha12", "local_path", "release", "size_bytes", "old_name", "new_name", "delta",
    "edit_offset", "edit_region", "block_u8_after_22", "variant", "l1_class", "l1_failure", "name_read",
    "name_ok", "registration_at_b", "catalog_maps", "catalog_y_copies_agree", "plan_covered",
    "plan_walk_complete", "report_diff_keys",
]
FAMILIES = (
    "identity-name2-len", "header-dword8", "trailer-B", "catalog-X", "catalog-Y",
    "trailer-C-D", "endblock-Y",
)


def release(row: dict) -> str:
    version = row["detected_version"]
    return version[:5] if version.startswith("V5R") else "unknown"


def walk_entries(tail: bytes) -> tuple[int, list[tuple[int, rewrite.CatalogEntry]]] | None:
    """The primary catalog walk of :func:`catpart.rewrite.walk_catalog`, with
    each entry's base offset in the tail and the entry-0 record offset.

    Returns ``None`` unless the walk completes (selection requires it).
    """
    limit = len(tail) - 36
    at, position, entry0 = 72, None, None
    while at < limit:
        name = rewrite._name_field(tail, at, relaxed=False)  # noqa: SLF001
        if name is not None:
            record = tail[at - 72 : at - 55]
            if len(record) == 17 and record[0] == 0x01 and rewrite._u32be(record, 5) == 0:  # noqa: SLF001
                position, entry0 = name[1], at - 72
                break
        at += 1
    if position is None:
        return None
    entries = []
    xrec = rewrite._XREC_AT  # noqa: SLF001
    fixed = rewrite._ENTRY_FIXED  # noqa: SLF001
    while True:
        if position + fixed > len(tail) or position + xrec > limit:
            break
        if tail[position + xrec] != 0x01:
            return None
        if position + fixed >= limit:
            break
        read = rewrite._entry_at(tail, position, relaxed=False)  # noqa: SLF001
        if read is None:
            return None
        entries.append((position, read[0]))
        position = read[1]
    return entry0, entries


def identity_name2(data: bytes) -> tuple[int, int] | None:
    """``(length_byte_offset, length)`` of the identity block's name2 field.

    The same walk as :func:`catpart.identity.parse_document_name` (D1/D2),
    returning where the field lies instead of its text.
    """
    blocks = []
    pos = data.find(identity.STORAGE_WORD)
    while pos >= 0:
        blk = pos - 2 if data[pos - 2 : pos] == identity.BLOCK_TAG else pos
        if identity._read_name1(data, blk) == identity.IDENTITY_NAME:  # noqa: SLF001
            blocks.append(blk)
        pos = data.find(identity.STORAGE_WORD, pos + 1)
    if len(blocks) != 1:
        return None
    bi = data.find(identity.UNICODE_STRING, blocks[0], blocks[0] + 64)
    p = bi + 24 + data[bi + 23]
    return p + 8, data[p + 8]


def block_u8_after_22(data: bytes) -> int:
    """The ``<u8>`` of the identity block's ``80 01 00 00 00 00 22 <u8> 00 00 00``
    framing (payload-blocks.md 5.1): recorded to show whether it tracks the
    name length (it would then be one more field to rewrite)."""
    len_at, _ = identity_name2(data)
    bi = data.rfind(identity.UNICODE_STRING, 0, len_at)
    at = data.rfind(b"\x80\x01\x00\x00\x00\x00\x22", bi - 32, bi)
    return data[at + 7] if at >= 0 else -1


def eligible(data: bytes) -> bool:
    if identity.parse_document_name(data) is None or identity_name2(data) is None:
        return False
    if trailer.parse_trailer(data) is None:
        return False
    if not header.parse_header(data[: header.HEADER_SIZE]).ff8_at_16_24:
        return False
    try:
        plan = rewrite.plan_rewrite(data)
    except rewrite.RewriteError:
        return False
    if not plan.covered or not plan.walk_complete:
        return False
    return catalog_state(data)[1]


def select(corpus_root: Path) -> list[dict]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: r["sha256"]):
        path = corpus_root / row["local_path"]
        if not path.is_file():
            continue
        if not eligible(path.read_bytes()):
            continue
        if runner._classify_file(path)[0] != runner.CLASS_CLEAN:  # noqa: SLF001
            continue
        groups[release(row)].append(row)
    order = sorted(groups, key=lambda k: (k == "unknown", k))
    print("eligible per release: " + ", ".join(f"{k} {len(groups[k])}" for k in order))
    chosen: list[dict] = []
    depth = 0
    while len(chosen) < N_FILES and any(depth < len(groups[k]) for k in order):
        for key in order:
            if depth < len(groups[key]) and len(chosen) < N_FILES:
                chosen.append(groups[key][depth])
        depth += 1
    return chosen


def plan_fields(data: bytes, new_name: bytes) -> tuple[list[dict], int, int, str]:
    """Every field instance the edit makes stale, with its new value."""
    len_at, old_len = identity_name2(data)
    start, end = len_at + 1, len_at + 1 + old_len
    delta = len(new_name) - old_len
    size = len(data)
    d8 = int.from_bytes(data[8:12], "big")
    tail = data[d8:]
    entry0, entries = walk_entries(tail)
    tr = trailer.parse_trailer(data)
    fields: list[dict] = []

    def add(family, field, offset, enc, old, new, region=""):
        fields.append(dict(family=family, field=field, offset=offset, encoding=enc,
                           old_value=old, new_value=new, region=region))

    def moved(x: int) -> int:
        return x + delta if x >= end else x

    add("identity-name2-len", "tag34 len before name2", len_at, "u8", old_len, old_len + delta)
    add("header-dword8", "tail region start", 8, "u32be", d8, moved(d8))
    if moved(tr.registration_offset) != tr.registration_offset:
        add("trailer-B", "registration offset", size - 32, "u32be",
            tr.registration_offset, moved(tr.registration_offset))
    edit_region = ""
    for i, (base, entry) in enumerate(entries):
        if entry.x >= end:
            add("catalog-X", "xrec X", d8 + base + 85, "u32be", entry.x, entry.x + delta,
                entry.name)
        elif entry.x <= start < entry.x + entry.y:
            edit_region = entry.name
            new_y = entry.y + delta
            prev = d8 + entry0 + 1 if i == 0 else d8 + entries[i - 1][0] + 113
            for label, at in (("hdr84 Y", d8 + base + 13), ("xrec Y", d8 + base + 89),
                              ("xrec Y copy", d8 + base + 93), ("previous fil87 Ynext", prev)):
                add("catalog-Y", label, at, "u32be", entry.y, new_y, entry.name)
    b, c = tr.registration_offset, tr.c
    if b <= start < b + c:
        edit_region = "(trailer xrec)"
        last = d8 + entries[-1][0] + 113
        for label, at in (("trailer C", size - 28), ("trailer D", size - 24)):
            add("trailer-C-D", label, at, "u32be", c, c + delta, edit_region)
        add("catalog-Y", "previous fil87 Ynext", last, "u32be", c, c + delta, edit_region)
        add("endblock-Y", "end block Y", size - 117 + 13, "u32be", c, c + delta, edit_region)
    for f in fields:  # every listed field holds the value we think it does
        width = 1 if f["encoding"] == "u8" else 4
        have = int.from_bytes(data[f["offset"] : f["offset"] + width], "big")
        if have != f["old_value"]:
            raise SystemExit(f"field {f['field']} at {f['offset']}: {have} != {f['old_value']}")
    return fields, start, end, edit_region


def build_copy(data: bytes, new_name: bytes, start: int, end: int, fields: list[dict]) -> bytes:
    delta = len(new_name) - (end - start)
    out = bytearray(data[:start] + new_name + data[end:])
    for f in fields:
        at = f["offset"] + (delta if f["offset"] >= end else 0)
        width = 1 if f["encoding"] == "u8" else 4
        out[at : at + width] = f["new_value"].to_bytes(width, "big")
    return bytes(out)


def catalog_state(data: bytes) -> tuple[list[tuple[int, int]] | None, bool]:
    """The region records ``(X, Y)`` the catalog names (entries, then the
    trailer's ``(B, C)``) and whether every stored copy of each Y agrees.

    The copies are the W2/W3 laws and the end block (tail-catalog.md 2.2-2.3):
    hdr84 Y == xrec Y, each fil87 Ynext == the next region's Y (the entry-0
    record for the first named entry; trailer C for the last), end block Y
    == trailer C == trailer D.  ``(None, False)`` when the walk fails.
    """
    tr = trailer.parse_trailer(data)
    d8 = int.from_bytes(data[8:12], "big")
    walked = walk_entries(data[d8:]) if tr is not None and d8 <= len(data) else None
    if walked is None:
        return None, False
    entry0, entries = walked
    tail = data[d8:]
    u32 = rewrite._u32be  # noqa: SLF001
    regions = [(e.x, e.y) for _, e in entries] + [(tr.registration_offset, tr.c)]
    ys = [y for _, y in regions]
    ok = tr.c == tr.d and u32(tail, len(tail) - 117 + 13) == tr.c
    ok = ok and u32(tail, entry0 + 1) == ys[0]
    for i, (base, entry) in enumerate(entries):
        ok = ok and u32(tail, base + 13) == entry.y and u32(tail, base + 113) == ys[i + 1]
    return regions, ok


def measure(path: Path, original: dict, new_name: str, expected: list[tuple[int, int]]) -> dict:
    l1, failure, report = runner._classify_file(path)  # noqa: SLF001
    if report is None:
        report = {}
    data = path.read_bytes()
    try:
        plan = rewrite.plan_rewrite(data)
        covered, complete = plan.covered, plan.walk_complete
    except rewrite.RewriteError:
        covered = complete = False
    regions, y_copies = catalog_state(data)
    diff = sorted(k for k in set(original) | set(report) if original.get(k) != report.get(k))
    name = report.get("document_name")
    registration = (report.get("trailer") or {}).get("registration")
    return dict(
        l1_class=l1, l1_failure=failure or "", name_read="" if name is None else name,
        name_ok=name == new_name, registration_at_b=registration is not None,
        catalog_maps=regions == expected, catalog_y_copies_agree=y_copies,
        plan_covered=covered, plan_walk_complete=complete, report_diff_keys=" ".join(diff),
    )


def run(corpus_root: Path) -> tuple[list[dict], list[dict]]:
    field_rows: list[dict] = []
    variant_rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="n530-") as tmp:
        workdir = Path(tmp)
        for row in select(corpus_root):
            sha12 = row["sha256"][:12]
            src = corpus_root / row["local_path"]
            data = src.read_bytes()
            old = identity.parse_document_name(data)
            stem, dot, ext = old.rpartition(".")
            new = f"{stem}{SUFFIX}{dot}{ext}"
            fields, start, end, region = plan_fields(data, new.encode("ascii"))
            original = build_inspect_report(src)
            delta = len(new) - len(old)
            expected = [
                (x + delta if x >= end else x, y + delta if x <= start < x + y else y)
                for x, y in catalog_state(data)[0]
            ]
            for f in fields:
                field_rows.append({"sha12": sha12, **f})
            families = [fam for fam in FAMILIES if any(f["family"] == fam for f in fields)]
            variants = {"none": [], "full": fields}
            for fam in families:
                variants[f"full-minus-{fam}"] = [f for f in fields if f["family"] != fam]
            for label, chosen in variants.items():
                out = workdir / f"{sha12}.CATPart"
                out.write_bytes(build_copy(data, new.encode("ascii"), start, end, chosen))
                result = measure(out, original, new, expected)
                out.unlink()
                variant_rows.append(dict(
                    sha12=sha12, local_path=row["local_path"], release=release(row),
                    size_bytes=len(data), old_name=old, new_name=new,
                    delta=delta, edit_offset=start, edit_region=region,
                    block_u8_after_22=block_u8_after_22(data),
                    variant=label, **result,
                ))
    return field_rows, variant_rows


def write(path: Path, columns: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True,
                        help="directory containing corpus/ (manifest local_path root)")
    args = parser.parse_args(argv)
    fields, variants = run(args.corpus_root.resolve())
    write(FIELDS_CSV, FIELD_COLUMNS, fields)
    write(VARIANTS_CSV, VARIANT_COLUMNS, variants)
    files = len({v["sha12"] for v in variants})
    full_ok = sum(1 for v in variants if v["variant"] == "full" and v["l1_class"] == runner.CLASS_CLEAN)
    print(f"n530: {files} files, {len(fields)} field rows; full variant L1 clean {full_ok}/{files}")
    print(f"  {FIELDS_CSV.relative_to(ROOT)}\n  {VARIANTS_CSV.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
