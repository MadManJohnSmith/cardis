#!/usr/bin/env python3
"""#85, the half that needs no CATIA: edit one typed real on every Dev file.

For each Dev file present under ``--corpus-root`` whose sha256 matches the
manifest (the split filter runs before any path is built), take the first
typed-real slot, add 1.0 to it with :func:`catpart.patch.apply_patches`, then
read both buffers again with the typed-value reader and count the values
that differ.  Nothing is written to disk but the CSV.

``--check`` re-derives the result table from the committed CSV.

Run: python3 -I scripts/triage/n85_typed_edit.py --corpus-root DIR
"""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart import patch  # noqa: E402
from catpart.parametric.typed_values import scan_typed_values  # noqa: E402

CSV_PATH = ROOT / "docs" / "evidence" / "data" / "n85-typed-edit.csv"
NOTE = ROOT / "docs" / "evidence" / "2027-01-01-n85-typed-edit.md"
FIELDS = ["sha12", "status", "slots", "owned_slots", "changed_bytes", "values_changed"]
BEGIN = "<!-- n85:result-table:begin -->"
END = "<!-- n85:result-table:end -->"


def measure(job: tuple[str, str]) -> dict:
    path, sha = job
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return {}
    row = dict.fromkeys(FIELDS, 0)
    row.update(sha12=sha[:12], status="no-slot")
    try:
        slots = [
            s for s in patch.list_editable_slots(data, typed=True)
            if s.kind == patch.KIND_TYPED_REAL
        ]
        row["slots"] = len(slots)
        row["owned_slots"] = sum(" > " in s.name for s in slots)
        if not slots:
            return row
        slot = slots[0]
        wanted = slot.current_value + 1.0
        result = patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, wanted)])
    except patch.PatchError:
        row["status"] = "refused"
        return row
    before = scan_typed_values(data).values
    after = scan_typed_values(result.data).values
    changed = sum(a != b for a, b in zip(before, after)) + abs(len(before) - len(after))
    row.update(
        status="edited" if changed == 1 else "other-values-changed",
        changed_bytes=result.changed_bytes,
        values_changed=changed,
    )
    return row


def table(rows: list[dict]) -> str:
    def count(status: str) -> int:
        return sum(r["status"] == status for r in rows)

    return "\n".join([
        "| Quantity | Value |",
        "| :--- | ---: |",
        f"| Dev files measured | {len(rows)} |",
        f"| with no typed-real slot | {count('no-slot')} |",
        f"| edited, exactly that value re-read as changed | {count('edited')} |",
        f"| edited, another value changed too | {count('other-values-changed')} |",
        f"| refused by the writer's checks | {count('refused')} |",
        f"| typed-real slots in all files | {sum(int(r['slots']) for r in rows)} |",
        f"| of which under a named owner chain | {sum(int(r['owned_slots']) for r in rows)} |",
    ])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    args = parser.parse_args(argv)
    if args.check:
        with CSV_PATH.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        if f"{BEGIN}\n{table(rows)}\n{END}" not in NOTE.read_text(encoding="utf-8"):
            print("n85: the note's table does not match the CSV")
            return 1
        print("n85: PASS")
        return 0
    if args.corpus_root is None:
        parser.error("--corpus-root is required unless --check")
    with (ROOT / "manifests" / "corpus-manifest.csv").open(newline="") as fh:
        dev = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["magic_ok"] == "yes"]
    todo = [
        (str(args.corpus_root / r["local_path"]), r["sha256"])
        for r in dev
        if (args.corpus_root / r["local_path"]).is_file()
    ]
    with concurrent.futures.ProcessPoolExecutor(args.jobs) as pool:
        rows = [row for row in pool.map(measure, todo) if row]
    with CSV_PATH.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(table([{k: str(v) for k, v in row.items()} for row in rows]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
