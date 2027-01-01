#!/usr/bin/env python3
"""Census of typed values in the framed object streams of the Dev parts (#83).

Runs ``catpart.parametric.typed_values`` over every Dev part and measures the
checks that do not depend on the decoder's own success: whether the string
references name the same attribute in two encodings, whether the stored type
names fit the type codes, whether the one-byte reals make unit axes, whether
mass and volume agree, and whether a relation uses what its signature
declares.

    python scripts/triage/typed_parameter_census.py --measure --corpus-root <root>
    python scripts/triage/typed_parameter_census.py --check

``--measure`` opens rows with ``split == dev`` and ``kind == part`` only.
``--check`` recomputes the summary CSV from the per-part CSV, without the corpus.
"""

from __future__ import annotations

import argparse
import collections
import csv
import io
import math
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.parametric import typed_values as tv  # noqa: E402
from catpart.parametric.spec_tree import framed_names, scan_spec_tree  # noqa: E402

DATA = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA / "typed-parameter-values-parts.csv"
TYPES_CSV = DATA / "typed-parameter-values-types.csv"
SUMMARY_CSV = DATA / "typed-parameter-values-summary.csv"
ORACLE_CSV = DATA / "spec-tree-oracle-files.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
CAMERA = ("viewAngle", "focus", "zoom")
#: Attribute ids below this are written in two bytes and shared by all files.
SHARED_ID_LIMIT = 0x1400
SHIFTS = (-1, 0, 1)


def _references(stream, data: bytes):
    """``(form, index, id, type word)`` of every attribute name reference."""
    for start, end in stream.objects:
        if data[start + 7 : start + 9] != b"\x7c\x06":
            continue
        try:
            body = start + 7 + tv._length(data, start + 7, end, 0x06)
            stop = body + tv._length(data, body, end, 0x07)
            cursor = tv._Cursor(data, body + 6, stop, stream.pool)
            while cursor.pos < stop - 1:
                head = tv._Cursor(data, cursor.pos, stop, stream.pool)
                tv._attribute(cursor)
                lead = head.byte()
                if lead == tv._LONG_REF:
                    form = "long"
                    index = int.from_bytes(head.take(4), "little") - 1
                else:
                    form, index = "short", lead - tv._SHORT_REF_BASE
                yield form, index, head.integer(), head.integer()
        except (tv._Malformed, IndexError):
            continue


def _has_plane_axes(m: tuple) -> bool:
    """Two unit vectors at right angles, before a point."""
    u, v = m[:3], m[3:6]
    wanted = ((u, u, 1.0), (v, v, 1.0), (u, v, 0.0))
    return all(
        math.isclose(sum(a * b for a, b in zip(p, q)), dot, abs_tol=1e-6)
        for p, q, dot in wanted
    )


def _inline_census(data: bytes, row: dict) -> None:
    """Typed records beside an inline name, for files with no framed stream."""
    codes = {0x07: "real", 0x08: "boolean", 0x1C: "integer"}
    for offset, _length, run in framed_names(data):
        if offset < 2 or data[offset - 2] != 0xFE:
            continue
        cursor = tv._Cursor(data, offset + len(run), len(data), [])
        try:
            cursor.integer()
            if cursor.data[cursor.pos] not in (0xE8, 0xE9):
                continue
            word = cursor.integer()
            code = word >> 8 & 0xFF
            plain = code in codes and word & tv._LIST_FLAG == 0
            if not plain or word & tv._EXTENDED_FLAG or cursor.byte() != 1:
                continue
            if cursor.absent():
                continue
            row[f"inline_{codes[code]}"] += 1
            tv._scalar(cursor, code)
            row[f"inline_{codes[code]}_closed"] += cursor.absent()
        except (tv._Malformed, IndexError):
            continue


def measure_part(job: tuple[str, str, str]):
    sha, version, path = job
    data = Path(path).read_bytes()
    row: collections.Counter = collections.Counter()
    types: collections.Counter = collections.Counter()
    names: collections.Counter = collections.Counter()
    start = data.find(b"OSMX")
    while start >= 0:
        try:
            stream = tv._stream(data, start)
        except (tv._Malformed, IndexError):
            pass
        else:
            row["objects"] += len(stream.objects)
            properties = collections.defaultdict(list)
            for first, last in stream.objects:
                row["literal_objects"] += data[first + 6] == tv._LITERAL_OBJECT
                try:
                    found, _ = tv._object(stream, data, first, last)
                except (tv._Malformed, IndexError):
                    continue
                for value in found:
                    if value.type_name in ("MASS", "VOLUME", "AREA") and value.value:
                        properties[value.type_name].append(value.value)
            for name in ("AREA", "VOLUME"):
                if len(properties[name]) == 1:
                    row[f"stored_{name.lower()}"] = properties[name][0]
            if len(properties["MASS"]) == len(properties["VOLUME"]) == 1:
                ratio = properties["MASS"][0] / properties["VOLUME"][0]
                row["mass_volume_pairs"] += 1
                row["mass_is_1000_volume"] += math.isclose(ratio, 1000, rel_tol=1e-9)
            for form, index, number, word in _references(stream, data):
                if number >= SHARED_ID_LIMIT or number <= 0x50:
                    continue
                for shift in SHIFTS:
                    if 0 <= index + shift < len(stream.pool):
                        text = stream.pool[index + shift]
                        names[form, shift, number, word & 0xFFFF, text] += 1
        start = data.find(b"OSMX", start + 1)
    decoded = tv.scan_typed_values(data)
    row["streams"] = decoded.streams
    row["streams_skipped"] = decoded.streams_skipped
    row["objects_unparsed"] = decoded.unparsed
    for value in decoded.values:
        row[f"{value.source}_{value.kind}"] += 1
        if value.source == tv.SOURCE_LITERAL:
            types[value.kind, value.type_name or "", value.is_set] += 1
            row["literal_set"] += value.is_set
            if value.is_set and value.type_name in ("LENGTH", "ANGLE"):
                row["length_angle_set"] += 1
        elif value.name == "DataBloc" and len(value.value) == 9:
            row["sketch_planes"] += 1
            row["sketch_planes_orthonormal"] += _has_plane_axes(value.value)
    for relation in decoded.relations:
        used = {int(n) for n in re.findall(r"#(\d+)_", relation.body)}
        row["relations"] += 1
        row["relations_declared"] += used <= set(
            tv.signature_parameters(relation.signature)
        )
    row["old_design_parameters"] = sum(
        item.name not in CAMERA for item in scan_spec_tree(data).parameters()
    )
    if not decoded.streams:
        _inline_census(data, row)
    return sha, version, row, types, names


PART_FIELDS = (
    "sha12 version streams streams_skipped objects objects_unparsed literal_objects "
    "literal_set length_angle_set literal_magnitude literal_real literal_integer literal_enumeration "
    "literal_string attribute_real attribute_integer attribute_boolean "
    "attribute_string relations relations_declared sketch_planes sketch_planes_orthonormal "
    "mass_volume_pairs mass_is_1000_volume old_design_parameters "
    "inline_real inline_real_closed inline_integer inline_integer_closed "
    "inline_boolean inline_boolean_closed"
).split()
#: Stored mass properties in SI units, kept as text in the per-part CSV.
PROPERTY_FIELDS = ("stored_volume", "stored_area")


def _write(path: Path, header, rows) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def measure(root: Path, workers: int) -> None:
    jobs, missing = [], 0
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev" or row["kind"] != "part":
                continue
            path = root / row["local_path"]
            if path.exists():
                jobs.append((row["sha256"][:12], row["detected_version"], str(path)))
            else:
                missing += 1
    rows, types = [], collections.defaultdict(collections.Counter)
    names: collections.Counter = collections.Counter()
    with ProcessPoolExecutor(workers) as executor:
        for sha, version, row, kinds, refs in executor.map(
            measure_part, jobs, chunksize=8
        ):
            counts = [row[name] for name in PART_FIELDS[2:]]
            properties = [f"{row[name]:.9g}" for name in PROPERTY_FIELDS]
            rows.append([sha, version, *counts, *properties])
            for (kind, type_name, is_set), count in kinds.items():
                cell = types[kind, type_name]
                cell["parts_" + sha] = 1
                cell["set" if is_set else "unset"] += count
            names.update(refs)
    _write(PARTS_CSV, [*PART_FIELDS, *PROPERTY_FIELDS], rows)
    majority: dict = collections.defaultdict(collections.Counter)
    for (form, shift, number, word, text), count in names.items():
        if form == "short" and shift == 0:
            majority[number, word][text] += count
    table = [
        ["literal", kind, name, c["set"], c["unset"]]
        + [sum(key.startswith("parts_") for key in c)]
        for (kind, name), c in sorted(types.items())
    ]
    for form in ("short", "long"):
        for shift in SHIFTS:
            hit = total = 0
            for (a_form, a_shift, number, word, text), count in names.items():
                if (a_form, a_shift) != (form, shift) or (
                    number,
                    word,
                ) not in majority:
                    continue
                total += count
                hit += count * (majority[number, word].most_common(1)[0][0] == text)
            table.append(["reference", form, f"shift {shift}", hit, total - hit, ""])
    _write(TYPES_CSV, ["row", "kind", "name", "set", "unset", "parts"], table)
    print(f"{len(jobs)} parts measured, {missing} not on disk")


def _property_agreement(rows: list[dict]) -> list[list]:
    """Stored volume and area against the exported mesh (dyn-21 measures)."""
    with ORACLE_CSV.open(newline="", encoding="utf-8") as handle:
        meshes = {row["sha16"][:12]: row for row in csv.DictReader(handle)}
    out = []
    for name, per_si in (("volume", 1e9), ("area", 1e6)):
        pairs = []
        for row in rows:
            mesh = meshes.get(row["sha12"])
            stored = float(row[f"stored_{name}"]) * per_si
            if stored and mesh and float(mesh[name] or 0):
                pairs.append((stored, abs(float(mesh[name]))))
        shifted = zip(pairs, pairs[1:] + pairs[:1])
        control = [(stored, other) for (stored, _), (_, other) in shifted]
        for label, compared in (("", pairs), ("_control_next_part", control)):
            near = sum(math.isclose(a, b, rel_tol=0.02) for a, b in compared)
            out.append([f"{name}_compared{label}", len(compared), len(compared)])
            out.append([f"{name}_within_2_percent{label}", near, near])
    return out


def summary_text() -> str:
    with PARTS_CSV.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    out = [["measure", "count", "parts"], ["parts", len(rows), len(rows)]]
    for name in PART_FIELDS[2:]:
        counts = [int(row[name]) for row in rows]
        out.append([name, sum(counts), sum(count > 0 for count in counts)])
    gained = [
        row
        for row in rows
        if int(row["length_angle_set"]) and not int(row["old_design_parameters"])
    ]
    total = sum(int(row["length_angle_set"]) for row in gained)
    out.append(["length_angle_set_where_old_reader_has_none", total, len(gained)])
    unframed = [row for row in rows if not int(row["streams"])]
    out.append(["parts_without_framed_stream", len(unframed), len(unframed)])
    out.extend(_property_agreement(rows))
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(out)
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--measure", action="store_true")
    mode.add_argument("--check", action="store_true")
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    if args.measure:
        if args.corpus_root is None:
            parser.error("--measure needs --corpus-root")
        measure(args.corpus_root, args.workers)
        SUMMARY_CSV.write_text(summary_text(), encoding="utf-8")
        return 0
    if SUMMARY_CSV.read_text(encoding="utf-8") != summary_text():
        print(f"{SUMMARY_CSV.name} does not match {PARTS_CSV.name}", file=sys.stderr)
        return 1
    print("typed-parameter census: summary matches the per-part rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
