#!/usr/bin/env python3
"""Edit one parameter value byte in copies of 10 Dev parts (N-531, #893).

A scratch writer, not a product feature: the question is #86's, asked of our
own reader instead of CATIA.  For each selected Dev part one byte of one
dyn-14 parameter value site (the 8-byte little-endian float64 after the
``e6`` tag, ``catpart.parametric.spec_tree.scan_spec_tree``) is changed in a
copy, so the stored parameter no longer matches the stored tessellation and
B-rep.  Each copy is then read back: does it still pass L1 and L2, does the
reader report the new value, and which of our checks see that the geometry
is now stale.  Edited copies go to a ``tempfile.TemporaryDirectory`` and are
deleted after measurement; nothing is written to the corpus directory and
no edited file is committed.

Selection (deterministic).  Manifest rows are filtered to ``split == dev``
and ``kind == part`` before any path is built (held-out files are never
opened).  Rows are grouped by release (``detected_version[:5]``, ``unknown``
without a marker), each group ordered by sha256, and taken round-robin over
the groups in release order (R15 first, ``unknown`` last), testing the next
row of a group until one is eligible, until 10 are chosen.  A part is
eligible when it is present under ``--corpus-root`` and

* :func:`catpart.patch.list_editable_slots` lists at least one
  ``parameter_f64`` slot (one plausible ``e6`` payload in the 32-byte
  window, equal to the scanned value) whose name has a material bbox
  relation in the dyn-21 oracle (``radius``, ``diameter`` or ``extent``,
  ``spec_tree_value_oracle.dimensional_relation``): a dimension the
  geometry depends on, so a changed value makes the stored geometry stale;
  the site is the first such slot by offset;
* the original is an L1 clean parse and an L2 pass
  (``catpart.fitness.runner._classify_file`` / ``_measure_l2``), and the
  site's value fits its oracle bound on the original mesh (``bbox_ok ==
  yes``), so any later flag is caused by the edit.

Edit.  Byte 6 of the payload holds the low four bits of the float64
exponent (bits 52-55) and the top four mantissa bits.  Changing only that
nibble multiplies the value by a power of two and changes nothing else, so
every copy differs from the original in exactly one byte:

* ``double``: exponent + 1 (value x 2); exponent - 1 (x 0.5) when the low
  nibble is already 15, so the change stays inside the byte;
* ``max``: the low nibble set to 15, the largest factor that byte can give
  (x 2**(15 - nibble)), lowered one step at a time while the value would
  leave the plausible range (``|v| < 1e7``, the dyn-14 law).

The copy is produced by :func:`catpart.patch.apply_patches` (the shipped
fail-closed write primitive, which re-verifies the patched bytes) and
checked byte-for-byte against the one-byte change.

Checks per copy (variants CSV): the patch primitive's own verification;
L1 class; L2 status; whether ``scan_spec_tree`` and ``catpart-describe``
report the new value and every other spec-tree item is unchanged; which
``catpart-inspect`` report keys differ from the original's; whether the
round-trip writer's plan still covers every byte; whether the L2 PLY is
byte-identical to the original's (the tessellation was not regenerated);
the dyn-21 oracle bound check of the new value on the copy's own mesh
(``check_value``) and the dyn-14 naive suffix rule (``strict_check``); and
the dyn-21 revision-pair verdict of (original, copy) (``_pair_verdict``).

Run: python3 -I scripts/triage/n531_stale_parameter_edit.py --corpus-root DIR
(DIR contains ``corpus/``; a few minutes).  Writes
docs/evidence/data/dyn-811-stale-parameter-edit-raw.csv (one row per edited
copy) and docs/evidence/data/dyn-811-stale-parameter-selection-raw.csv (per
release: rows, rows tested and the first selection rule each tested row
failed); the note's table is built from them by
scripts/triage/build_dyn811_stale_parameter_edit.py.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import struct
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

import spec_tree_value_oracle as oracle  # noqa: E402

from catpart import patch, rewrite  # noqa: E402
from catpart.cli import build_inspect_report  # noqa: E402
from catpart.describe import describe  # noqa: E402
from catpart.fitness import runner  # noqa: E402
from catpart.parametric import spec_tree  # noqa: E402

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
RAW_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-811-stale-parameter-edit-raw.csv"
N_FILES = 10
#: The payload byte that holds the exponent's low nibble (little-endian f64).
EDIT_BYTE = 6
MATERIAL = ("radius", "diameter", "extent")
VARIANTS = ("double", "max")
SELECTION_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-811-stale-parameter-selection-raw.csv"
SELECTION_COLUMNS = [
    "release", "rows", "absent", "tested", "no_material_slot", "l1_not_clean",
    "l2_not_pass", "bound_not_ok", "chosen", "untested",
]

COLUMNS = [
    "sha12", "local_path", "release", "size_bytes", "param_name", "relation",
    "payload_offset", "variant", "byte_offset", "old_byte", "new_byte", "factor",
    "old_value", "new_value", "bytes_changed", "patch_verified", "l1_class",
    "l1_failure", "l2_status", "l2_failed_check", "spec_value_ok", "spec_others_same",
    "describe_value_ok", "inspect_diff_keys", "plan_covered_original", "plan_covered",
    "ply_identical",
    "bound", "bbox_ok", "strict_bound", "strict_ok", "pair_verdict",
]


def release(row: dict) -> str:
    version = row["detected_version"]
    return version[:5] if version.startswith("V5R") else "unknown"


def material_slot(data: bytes) -> patch.EditableSlot | None:
    """The first editable parameter slot (by offset) with a material relation."""
    names = {
        item.name for item in spec_tree.scan_spec_tree(data).items
        if item.kind == spec_tree.KIND_PARAMETER
        and oracle.dimensional_relation(item.name)[1] in MATERIAL
    }
    if not names:  # cheap pre-filter before the slot listing
        return None
    slots = [
        slot for slot in patch.list_editable_slots(data)
        if slot.kind == patch.KIND_PARAMETER_F64 and slot.name in names
    ]
    return min(slots, key=lambda slot: slot.offset) if slots else None


def export(path: Path, workdir: Path, label: str) -> tuple[dict, str, dict | None]:
    """L2 record, sha256 of the L2 PLY ("" if none) and the oracle's mesh measures."""
    out = workdir / f"{label}.ply"
    l2 = runner._measure_l2(path, out)  # noqa: SLF001
    ply = hashlib.sha256(out.read_bytes()).hexdigest() if out.is_file() else ""
    if out.is_file():
        out.unlink()
    status, _summary, measures = oracle.export_measures(path.read_bytes())
    return l2, ply, measures if status == "ok" else None


def eligible(path: Path, workdir: Path) -> tuple[str, tuple[patch.EditableSlot, dict] | None]:
    """``(outcome, found)``: ``chosen`` with the slot and the original's
    measures, or the first selection rule the part fails."""
    data = path.read_bytes()
    slot = material_slot(data)
    if slot is None:
        return "no_material_slot", None
    if runner._classify_file(path)[0] != runner.CLASS_CLEAN:  # noqa: SLF001
        return "l1_not_clean", None
    l2, ply, measures = export(path, workdir, "original")
    if l2["status"] != runner.L2_PASS or measures is None:
        return "l2_not_pass", None
    if oracle.check_value(slot.name, slot.current_value, measures)["bbox_ok"] != "yes":
        return "bound_not_ok", None
    return "chosen", (slot, {"ply": ply, "measures": measures, "plan": plan_ok(data)})


def plan_ok(data: bytes) -> bool:
    """The round-trip writer's plan covers every byte with a complete walk."""
    try:
        plan = rewrite.plan_rewrite(data)
    except rewrite.RewriteError:
        return False
    return plan.covered and plan.walk_complete


def select(corpus_root: Path, workdir: Path) -> tuple[list[tuple[dict, patch.EditableSlot, dict]], list[dict]]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in sorted(rows, key=lambda r: r["sha256"]):
        groups[release(row)].append(row)
    order = sorted(groups, key=lambda k: (k == "unknown", k))
    cursor = dict.fromkeys(order, 0)
    stats = {k: dict(release=k, rows=len(groups[k]), **dict.fromkeys(SELECTION_COLUMNS[2:], 0)) for k in order}
    chosen: list[tuple[dict, patch.EditableSlot, dict]] = []
    while len(chosen) < N_FILES and any(cursor[k] < len(groups[k]) for k in order):
        for key in order:
            while len(chosen) < N_FILES and cursor[key] < len(groups[key]):
                row = groups[key][cursor[key]]
                cursor[key] += 1
                path = corpus_root / row["local_path"]
                if not path.is_file():
                    stats[key]["absent"] += 1
                    continue
                stats[key]["tested"] += 1
                outcome, found = eligible(path, workdir)
                stats[key][outcome] += 1
                if found is not None:
                    chosen.append((row, *found))
                    break
    for k in order:
        stats[k]["untested"] = len(groups[k]) - cursor[k]
    print("rows tested per release: " + ", ".join(f"{k} {stats[k]['tested']}/{len(groups[k])}" for k in order))
    return chosen, list(stats.values())


def edit_byte(payload: bytes, variant: str) -> tuple[int, float]:
    """The new value of payload byte 6 and the factor it applies."""
    old = payload[EDIT_BYTE]
    nibble = old >> 4
    value = struct.unpack("<d", payload)[0]
    if variant == "double":
        step = 1 if nibble < 15 else -1
    else:
        step = 15 - nibble
        while step > 0 and abs(value) * 2.0**step >= spec_tree.VALUE_CEIL:
            step -= 1
    if step == 0:
        raise SystemExit(f"no single-byte {variant} edit for value {value!r}")
    return ((nibble + step) << 4) | (old & 0x0F), 2.0**step


def spec_items(data: bytes) -> list[tuple[int, str, str, float | None]]:
    return [(i.offset, i.name, i.kind, i.value) for i in spec_tree.scan_spec_tree(data).items]


def describe_value(path: Path, offset: int) -> float | None:
    """The value ``catpart-describe`` reports for the item at ``offset``
    (``None`` when the capped list does not show it)."""
    block = describe(path, mesh=False).to_dict()["parameters"]
    values = [item["value"] for item in block["items"] if item["offset"] == offset]
    return values[0] if values else None


def site_offset(items: list, slot: patch.EditableSlot) -> int:
    """The name offset of the spec-tree parameter item that owns ``slot``."""
    return max(
        offset for offset, name, kind, _value in items
        if offset < slot.offset and name == slot.name and kind == spec_tree.KIND_PARAMETER
    )


def measure_copy(path: Path, workdir: Path, original: dict, slot, new_value: float) -> dict:
    data = path.read_bytes()
    l1, failure, report = runner._classify_file(path)  # noqa: SLF001
    l2, ply, measures = export(path, workdir, "copy")
    at = site_offset(original["items"], slot)
    items = spec_items(data)
    spec_value = next((i[3] for i in items if i[0] == at), None)
    others = [i for i in items if i[0] != at]
    original_others = [i for i in original["items"] if i[0] != at]
    report = report or {}
    diff = sorted(k for k in set(original["report"]) | set(report)
                  if original["report"].get(k) != report.get(k))
    check = oracle.check_value(slot.name, new_value, measures)
    strict_bound, strict_ok = oracle.strict_check(slot.name, new_value, measures)
    relation = oracle.dimensional_relation(slot.name)[1]
    pair = oracle._pair_verdict(  # noqa: SLF001
        slot.name, relation, slot.current_value, new_value,
        ("ok", original["measures"]), ("ok" if measures else "no-mesh", measures),
    )
    described = describe_value(path, at)
    return dict(
        l1_class=l1, l1_failure=(failure or "").split(":", 1)[0],
        l2_status=l2["status"], l2_failed_check=l2["failed_check"] or l2["error_class"] or "",
        spec_value_ok=spec_value == new_value, spec_others_same=others == original_others,
        describe_value_ok="not-shown" if described is None else described == round(new_value, 9),
        inspect_diff_keys=" ".join(diff), plan_covered_original=original["plan"],
        plan_covered=plan_ok(data),
        ply_identical=bool(ply) and ply == original["ply"],
        bound=oracle.fmt(check["bound"]) if check["bound"] != "" else "",
        bbox_ok=check["bbox_ok"],
        strict_bound=oracle.fmt(strict_bound) if strict_bound != "" else "",
        strict_ok=strict_ok, pair_verdict=pair["verdict"],
    )


def run(corpus_root: Path) -> tuple[list[dict], list[dict]]:
    out_rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="n531-") as tmp:
        workdir = Path(tmp)
        chosen, stats = select(corpus_root, workdir)
        for row, slot, base in chosen:
            sha12 = row["sha256"][:12]
            src = corpus_root / row["local_path"]
            data = src.read_bytes()
            original = {
                "items": spec_items(data),
                "report": build_inspect_report(src),
                **base,
            }
            payload = data[slot.offset : slot.offset + 8]
            for variant in VARIANTS:
                new_byte, factor = edit_byte(payload, variant)
                expected = bytearray(data)
                expected[slot.offset + EDIT_BYTE] = new_byte
                new_value = struct.unpack_from("<d", expected, slot.offset)[0]
                try:
                    result = patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, new_value)])
                    copy, verified = result.data, True
                except patch.PatchError:
                    copy, verified = bytes(expected), False
                if copy != bytes(expected):
                    raise SystemExit(f"{sha12} {variant}: patch output is not the one-byte edit")
                out = workdir / f"{sha12}.CATPart"
                out.write_bytes(copy)
                measured = measure_copy(out, workdir, original, slot, new_value)
                out.unlink()
                out_rows.append(dict(
                    sha12=sha12, local_path=row["local_path"], release=release(row),
                    size_bytes=len(data), param_name=slot.name,
                    relation=oracle.dimensional_relation(slot.name)[1],
                    payload_offset=slot.offset, variant=variant,
                    byte_offset=slot.offset + EDIT_BYTE, old_byte=f"{payload[EDIT_BYTE]:02x}",
                    new_byte=f"{new_byte:02x}", factor=repr(factor),
                    old_value=repr(slot.current_value), new_value=repr(new_value),
                    bytes_changed=sum(a != b for a, b in zip(data, copy)),
                    patch_verified=verified, **measured,
                ))
                print(f"  {sha12} {variant}: {slot.name} {slot.current_value!r} -> {new_value!r} "
                      f"L1 {measured['l1_class']} L2 {measured['l2_status']} bbox {measured['bbox_ok']}")
    return out_rows, stats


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
    rows, stats = run(args.corpus_root.resolve())
    write(RAW_CSV, COLUMNS, rows)
    write(SELECTION_CSV, SELECTION_COLUMNS, stats)
    files = len({r["sha12"] for r in rows})
    print(f"n531: {files} files, {len(rows)} edited copies")
    print(f"  {RAW_CSV.relative_to(ROOT)}\n  {SELECTION_CSV.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
