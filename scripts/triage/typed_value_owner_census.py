#!/usr/bin/env python3
"""Census of the owners of typed values in the Dev parts (#83).

``catpart.parametric.typed_values`` reads from each stream which object owns
which.  This script measures the checks that the decoder does not use: whether
the class number beside an owner fits the stored type, whether the owner lists
the child among its own links, whether instance numbers repeat under one
owner, whether a radius is the radius of a circle in the same sketch, and
whether the paths CATIA wrote into relation texts lead to one value.

    python scripts/triage/typed_value_owner_census.py --measure --corpus-root <root>
    python scripts/triage/typed_value_owner_census.py --check

``--measure`` opens rows with ``split == dev`` and ``kind == part`` only.
``--check`` recomputes the summary CSV from the other two, without the corpus.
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

DATA = ROOT / "docs" / "evidence" / "data"
PARTS_CSV = DATA / "typed-value-owners-parts.csv"
PATHS_CSV = DATA / "typed-value-owners-paths.csv"
SUMMARY_CSV = DATA / "typed-value-owners-summary.csv"
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"

PART_FIELDS = (
    "sha12 version streams streams_linked objects "
    "literals literals_owned literals_at_root literals_unresolved "
    "class_checked class_agrees class_shifted_checked class_shifted_agrees "
    "owner_links owner_in_stream owner_list_read owner_lists_child "
    "next_object_read next_object_lists_child "
    "shifted_owner_read shifted_owner_lists_child "
    "numbered repeated_under_one_owner repeated_in_stream "
    "radius_checked radius_in_own_sketch radius_control_checked "
    "radius_control_in_own_sketch radius_in_next_sketch"
).split()
PATH_FIELDS = ["sha12", "path", "literals_with_that_name", "literals_on_that_path"]
#: A path CATIA wrote into a text: a body, then objects, then the value.
_PATH = re.compile(r"PartBody\\([^`]+?)(?=`| PartBody\\|\s*$)")
_ID_THEN_NAME = (0x09, 0xFD)


def _targets(stream, data: bytes, first: int, last: int, record) -> set | None:
    """The ids an object links to, from the second half of its link record.

    The list flag of an attribute is in the object; its targets are here.
    ``None`` when the list does not close.
    """
    body = first + 7 + tv._length(data, first + 7, last, 0x06)
    stop = body + tv._length(data, body, last, 0x07)
    cursor = tv._Cursor(data, body + 6, stop, stream.pool)
    lists: dict[str, bool] = {}
    while cursor.pos < stop - 1:
        head = tv._Cursor(data, cursor.pos, stop, stream.pool)
        tv._attribute(cursor)
        name = head.text()
        head.integer()
        lists[name] = bool(head.integer() & tv._LIST_FLAG)
    cursor = tv._Cursor(data, *record, stream.pool)
    found: set = set()

    def target() -> bool:
        form = data[cursor.pos]
        if form in (0x05, *_ID_THEN_NAME):
            cursor.take(1)
        there = data[cursor.pos] != tv._ABSENT
        found.add(tv._link(cursor))
        if form in _ID_THEN_NAME:
            cursor.text()  # an attribute of the target
        return there

    while cursor.pos < cursor.end - 1:
        name = cursor.text()
        if lists[name] and data[cursor.pos] != 0xFD:
            count = cursor.integer()
            if count:
                cursor.byte()
            for _ in range(count):
                if target():
                    cursor.integer()
        else:
            target()
    if cursor.byte() != tv._ABSENT:
        raise tv._Malformed
    return found


def _class_number(cursor, version: int) -> int | None:
    bits = cursor.byte()
    if bits & 1 or version < tv._TWO_TEXT_VERSION:
        return None
    if version >= tv._CLASS_FORM_VERSION:
        return cursor.integer() if bits & 4 and cursor.byte() == 1 else None
    return cursor.integer() if bits & 2 else None


def _records(stream, data: bytes) -> list[dict]:
    """Per object with records: identity, owner id, class number, targets."""
    pos, end = stream.links
    out = []
    for first, last in stream.objects:
        stop = pos + tv._length(data, pos, end, 0x09)
        if data[first + 7 : first + 9] == b"\x7c\x06":
            try:
                number, node = tv._identity(stream, data, first, last, None)
                cursor = tv._Cursor(data, pos + 6, stop, stream.pool)
                owner = tv._owner_link(cursor, stream.version)
                tv._length(data, cursor.pos, stop, 0x0A)
                row = {"id": number, "node": node, "owner": owner}
                head = tv._Cursor(data, pos + 6, stop, stream.pool)
                row["class"] = _class_number(head, stream.version)
                try:
                    span = (cursor.pos + 6, stop)
                    row["targets"] = _targets(stream, data, first, last, span)
                except (tv._Malformed, IndexError, KeyError):
                    row["targets"] = None
                out.append(row)
            except (tv._Malformed, IndexError):
                pass
        pos = stop
    return out


def _count_classes(rows: list[dict], shift: int) -> tuple[int, int]:
    """How many class numbers go with the most frequent type of that number."""
    seen: dict = collections.defaultdict(collections.Counter)
    for row, other in zip(rows, rows[shift:]):
        if row["class"] is not None:
            seen[row["class"]][other["node"].type_name] += 1
    return (
        sum(sum(types.values()) for types in seen.values()),
        sum(max(types.values()) for types in seen.values()),
    )


def _measure_stream(stream, data: bytes, out: collections.Counter) -> None:
    rows = _records(stream, data)
    by_id = {row["id"]: row for row in rows}
    ordered = sorted(by_id)
    after = dict(zip(ordered, ordered[1:] + ordered[:1]))
    for name, shift in (("class", 0), ("class_shifted", 1)):
        checked, agrees = _count_classes(rows, shift)
        out[f"{name}_checked"] += checked
        out[f"{name}_agrees"] += agrees

    def lists(name: str, owner_id, child: dict) -> None:
        targets = by_id.get(owner_id, {}).get("targets")
        if targets is not None:
            out[f"{name}_read"] += 1
            out[f"{name}_lists_child"] += child["id"] in targets

    under_owner: collections.Counter = collections.Counter()
    in_stream: collections.Counter = collections.Counter()
    for row, following in zip(rows, rows[1:] + rows[:1]):
        node, owner = row["node"], row["owner"]
        if node.number is not None:
            under_owner[owner, node.type_name, node.name, node.number] += 1
            in_stream[node.type_name, node.name, node.number] += 1
        if owner is None:
            continue
        out["owner_links"] += 1
        if owner not in by_id:
            continue
        out["owner_in_stream"] += 1
        targets = by_id[owner]["targets"]
        if targets is None:
            continue
        out["owner_list_read"] += 1
        out["owner_lists_child"] += row["id"] in targets
        lists("next_object", after[owner], row)
        lists("shifted_owner", following["owner"], row)
    out["numbered"] += sum(under_owner.values())
    out["repeated_under_one_owner"] += sum(n - 1 for n in under_owner.values())
    out["repeated_in_stream"] += sum(n - 1 for n in in_stream.values())


def _sketch(value) -> int | None:
    return next((o.offset for o in value.owners if o.type_name == "PRTSketch"), None)


def _measure_radii(values, out: collections.Counter) -> None:
    """Radius constraints against the circles of their own and the next sketch."""
    circles: dict[int, list[float]] = collections.defaultdict(list)
    radii = []
    for value in values:
        if not value.owners or (sketch := _sketch(value)) is None:
            continue
        holder = value.owners[0].type_name
        if value.name == "DataBloc" and holder == "2DCircle" and len(value.value) > 3:
            circles[sketch].append(value.value[3])
        if (value.name, value.type_name) == ("Radius", "LENGTH") and value.is_set:
            radii.append((sketch, value.value))
    order = sorted(circles)

    def near(sketch: int, radius: float) -> bool:
        return any(math.isclose(radius, r, rel_tol=1e-6) for r in circles[sketch])

    for sketch, radius in radii:
        if sketch not in order:
            continue
        own = near(sketch, radius)
        out["radius_checked"] += 1
        out["radius_in_own_sketch"] += own
        if len(order) > 1:
            other = order[(order.index(sketch) + 1) % len(order)]
            out["radius_control_checked"] += 1
            out["radius_control_in_own_sketch"] += own
            out["radius_in_next_sketch"] += near(other, radius)


def _labels(value, depth: int) -> set[str]:
    """What CATIA may have shown for one owner.

    A constraint carries the name of its value.  A text written before the
    object got its alias holds the name and number it had.
    """
    owner = value.owners[depth]
    name = value.name if owner.type_name == "ConstraintDYS" else owner.name
    return {owner.alias or "", f"{name}.{owner.number}"}


def _check_paths(sha: str, values, pools: list[list[str]]) -> list[list]:
    literals = [v for v in values if v.source == tv.SOURCE_LITERAL and v.owners]
    paths = {p.strip() for pool in pools for text in pool for p in _PATH.findall(text)}
    rows = []
    for path in sorted(paths):
        *holders, name = path.split("\\")
        named = [v for v in literals if v.name == name]
        if not named or not holders:
            continue  # a path to an object, not to a value
        hits = sum(
            len(v.owners) >= len(holders)
            and all(h in _labels(v, i) for i, h in enumerate(reversed(holders)))
            for v in named
        )
        rows.append([sha, path, len(named), hits])
    return rows


def measure_part(job: tuple[str, str, str]):
    sha, version, path = job
    data = Path(path).read_bytes()
    out: collections.Counter = collections.Counter()
    pools = []
    start = data.find(tv._STREAM_MAGIC)
    while start >= 0:
        try:
            stream = tv._stream(data, start)
        except (tv._Malformed, IndexError):
            pass
        else:
            out["streams"] += 1
            out["objects"] += len(stream.objects)
            pools.append(stream.pool)
            try:
                _measure_stream(stream, data, out)
                out["streams_linked"] += 1
            except tv._Malformed:
                pass
        start = data.find(tv._STREAM_MAGIC, start + 1)
    values = tv.scan_typed_values(data, owners=True).values
    for value in values:
        if value.source != tv.SOURCE_LITERAL:
            continue
        out["literals"] += 1
        if value.owners is None:
            out["literals_unresolved"] += 1
        else:
            out["literals_owned" if value.owners else "literals_at_root"] += 1
    _measure_radii(values, out)
    row = [sha, version, *(out[name] for name in PART_FIELDS[2:])]
    return row, _check_paths(sha, values, pools)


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
    parts, paths = [], []
    with ProcessPoolExecutor(workers) as executor:
        for row, found in executor.map(measure_part, jobs, chunksize=8):
            parts.append(row)
            paths.extend(found)
    _write(PARTS_CSV, PART_FIELDS, parts)
    _write(PATHS_CSV, PATH_FIELDS, paths)
    print(f"{len(jobs)} parts measured, {missing} not on disk")


def summary_text() -> str:
    with PARTS_CSV.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    out = [["measure", "count", "parts"], ["parts", len(rows), len(rows)]]
    for name in PART_FIELDS[2:]:
        counts = [int(row[name]) for row in rows]
        out.append([name, sum(counts), sum(count > 0 for count in counts)])
    with PATHS_CSV.open(newline="", encoding="utf-8") as handle:
        paths = list(csv.DictReader(handle))
    single = [row for row in paths if int(row["literals_on_that_path"]) == 1]
    for name, chosen in (("paths", paths), ("paths_with_one_value", single)):
        out.append([name, len(chosen), len({row["sha12"] for row in chosen})])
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
        print(f"{SUMMARY_CSV.name} does not match its source CSVs", file=sys.stderr)
        return 1
    print("typed-value owner census: summary matches the per-part rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
