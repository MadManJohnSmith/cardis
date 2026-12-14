#!/usr/bin/env python3
"""dyn-796: independent recount of dyn-780's recount of dyn-759.

Every figure is re-derived from primary committed inputs only: the pinned
report ``fitness/reports/20261212T020324Z-9a461f.json`` (its per-file dev
entries), ``manifests/corpus-manifest.csv`` (dev rows) and
``docs/evidence/data/header-scan.csv`` (dev rows). No aggregate from
dyn-780 (or dyn-759/dyn-726/...) feeds the derivation; the report's own
``splits.dev`` aggregates and dyn-780's published CSV are only compared
against, never used as inputs. The dyn-142 CSV/note and HEAD sources are
claims under test.

The regeneration path differs from dyn-780's: frame counts come from
``collections.Counter`` over the per-file classifications (dyn-780 used
``bisect_left``/``bisect_right`` census over sorted classifications), the
L1 rate is rendered with ``Decimal.quantize`` (dyn-780 used printf-style
``"%0.5f"`` formatting), set equalities are proved by sorted-list equality
(dyn-780 proved both directional differences empty), the header-scan
margin is the builtin ``min`` for both column and recompute (dyn-780 used
``sorted(values)[0]``), dyn-142 note-table rows are split with
``line.split("|")`` (dyn-780 used ``re.findall``), >=32-byte errors are
rebuilt by ``sorted(failures)[0]`` over all collected failures (dyn-780
used ``heapq.heapify`` plus ``heappop``), the dword-neutralised magic
check is located by dict lookup on the invariant name (dyn-780 used a
list comprehension on the last hyphen token), the dword text bytes are
built with ``int.to_bytes(4, "big")`` (dyn-780 used a ``divmod`` byte
-extraction loop), the stub error is rendered under the ``ValueError``
class found by scanning ``inspect.getmro(type(exc))`` (dyn-780 rendered
it under the literal handler name), the ``INVARIANTS`` span is matched
over ``tokenize`` tokens by parenthesis depth (dyn-780 read the
``lineno``/``end_lineno`` of its annotated assignment node), the
length-guard line is the ``lineno`` of the AST ``If`` node inside
``parse_header`` (dyn-780 scanned source lines with a regex), the
runner's first ``except`` handler is found with breadth-first
``ast.walk`` (dyn-780 recorded it with an ``ast.NodeVisitor`` subclass),
and per-row regeneration walks the dyn-142 CSV rows in that CSV's file
order (dyn-780 walked manifest ``magic_ok=no`` rows by ascending
``size_bytes``). After derivation, the script compares against dyn-780's
published CSV field by field (``category``, ``subject``, ``expected``,
``observed``, ``result``); the comparison never feeds the derivation and
is skipped without failing when dyn-780's branch is unavailable (the CI
case, until its CSV lands in the tree). No corpus payload is read, only
``dev`` entries are inspected, and no held-out v2 file is touched.

Usage:
    python3 scripts/triage/recount_dyn796_dyn780_via_counter_decimal_and_tokenize.py --build
    python3 scripts/triage/recount_dyn796_dyn780_via_counter_decimal_and_tokenize.py --check
    python3 scripts/triage/recount_dyn796_dyn780_via_counter_decimal_and_tokenize.py --out PATH
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import inspect
import io
import json
import subprocess
import sys
import tokenize
from collections import Counter
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.fitness.invariants import INVARIANTS  # noqa: E402
from catpart.header import parse_header  # noqa: E402

REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
HEADER_SCAN = ROOT / "docs/evidence/data/header-scan.csv"
DYN142_CSV = ROOT / "docs/evidence/data/dyn-142-l1-fails.csv"
DYN142_MD = ROOT / "docs/evidence/2026-12-12-dyn-142-l1-fails.md"
TRIAGE_MD = ROOT / "docs/evidence/2026-11-07-container-triage.md"
HEADER_PY = ROOT / "src/catpart/header.py"
INVARIANTS_PY = ROOT / "src/catpart/fitness/invariants.py"
RUNNER_PY = ROOT / "src/catpart/fitness/runner.py"
# N-103 (#802): the pre-N-103 CSV stays byte-identical; this recount writes and
# checks dyn-806's superseding copy (build_dyn806_n103_supersedes_dyn142_recounts.py).
from build_dyn806_n103_supersedes_dyn142_recounts import as_published, supersede, superseding_csv  # noqa: E402

OUT = superseding_csv(ROOT / "docs/evidence/data/dyn-796-dyn780-recount-checks.csv")
PUBLISHED_LOCAL = ROOT / "docs/evidence/data/dyn-780-dyn759-recount-checks.csv"
PUBLISHED_REFS = (
    "origin/fleet/dyn-780-dyn759-recount",
    "origin/t3/dyn-780-dyn759-recount",
)
PUBLISHED_CSV = "docs/evidence/data/dyn-780-dyn759-recount-checks.csv"

COLUMNS = ("check_id", "category", "subject", "description", "expected", "observed", "result")
STUB = b"placeholder"


def esc(value: object) -> str:
    return str(value).replace("\n", "\\n").replace("\r", "\\r")


def read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def same_set(left: set[str], right: set[str]) -> bool:
    return sorted(left) == sorted(right)


def rate_5dp_decimal(clean: int, total: int) -> str:
    rate = (Decimal(clean) / Decimal(total)).quantize(
        Decimal("0.00001"), rounding=ROUND_HALF_UP
    )
    return str(rate)


def note_table_by_split(text: str) -> dict[str, dict[str, str]]:
    table: dict[str, dict[str, str]] = {}
    for line in text.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.split("|")[1:-1]]
        if len(cells) != 6:
            continue
        sha = cells[1]
        try:
            int(sha, 16)
        except ValueError:
            continue
        if len(sha) != 12:
            continue
        magic_cell = cells[4]
        magic = magic_cell.split("`")[1] if "`" in magic_cell else magic_cell.strip("`")
        table[sha] = {
            "path": cells[2].strip("`"),
            "classification": cells[3],
            "magic": magic,
            "size": cells[5],
        }
    return table


def invariants_span_by_tokenize(text: str) -> tuple[int, int]:
    start = 0
    depth = 0
    opened = False
    stream = tokenize.generate_tokens(io.StringIO(text).readline)
    for tok in stream:
        if not opened:
            if tok.type == tokenize.NAME and tok.string == "INVARIANTS":
                start = tok.start[0]
            elif tok.type == tokenize.OP and tok.string == "(" and start:
                opened = True
                depth = 1
            continue
        if tok.type == tokenize.OP and tok.string == "(":
            depth += 1
        elif tok.type == tokenize.OP and tok.string == ")":
            depth -= 1
            if depth == 0:
                return start, tok.end[0]
    return start, start


def guard_line_by_ast_if(text: str) -> int:
    tree = ast.parse(text)
    func = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "parse_header"
    )
    for node in ast.walk(func):
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if (
            isinstance(test, ast.Compare)
            and isinstance(test.left, ast.Call)
            and isinstance(test.left.func, ast.Name)
            and test.left.func.id == "len"
        ):
            return node.lineno
    return 0


def runner_first_except_by_walk(text: str) -> str:
    tree = ast.parse(text)
    func = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_classify_file"
    )
    for node in ast.walk(func):
        if isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name):
            return node.type.id
    return ""


class Checks:
    def __init__(self) -> None:
        self.rows: list[dict[str, str]] = []

    def add(
        self,
        category: str,
        subject: str,
        description: str,
        expected: object,
        observed: object,
        result: str | None = None,
    ) -> None:
        exp, obs = esc(expected), esc(observed)
        if result is None:
            result = "MATCH" if exp == obs else "MISMATCH"
        self.rows.append(
            {
                "check_id": f"K{len(self.rows) + 1:03d}",
                "category": category,
                "subject": subject,
                "description": description,
                "expected": exp,
                "observed": obs,
                "result": result,
            }
        )


def build() -> list[dict[str, str]]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    dev_entries = [entry for entry in report["files"] if entry.get("split") == "dev"]
    manifest_dev = [row for row in read_rows(MANIFEST) if row["split"] == "dev"]
    scan_dev = [row for row in read_rows(HEADER_SCAN) if row["split"] == "dev"]
    dyn142 = read_rows(DYN142_CSV)
    manifest_by_sha = {row["sha256"]: row for row in manifest_dev}
    dyn142_by_sha = {row["sha256"]: row for row in dyn142}
    report_by_sha = {entry["sha256"]: entry for entry in dev_entries}
    note_text = DYN142_MD.read_text(encoding="utf-8")
    checks = Checks()

    total = len(dev_entries)
    non_clean = [entry for entry in dev_entries if entry["classification"] != "clean"]
    class_counts: Counter[str] = Counter(entry["classification"] for entry in dev_entries)

    def census(label: str) -> int:
        return class_counts.get(label, 0)

    clean = census("clean")
    checks.add("report_frame", "dev", "per-file dev entries (Counter census on classifications)", 1751, total)
    checks.add("report_frame", "dev", "per-file dev clean (Counter census on classifications)", 1745, clean)
    checks.add("report_frame", "dev", "per-file dev non-clean (Counter census on classifications)", 6, total - clean)
    checks.add("report_frame", "dev", "per-file dev crash (Counter census on classifications)", 1, census("crash"))
    checks.add(
        "report_frame",
        "dev",
        "per-file dev missing-invariant (Counter census on classifications)",
        5,
        census("missing-invariant"),
    )
    checks.add(
        "report_frame",
        "dev",
        "per-file dev schema-invalid (Counter census on classifications)",
        0,
        census("schema-invalid"),
    )
    checks.add(
        "report_frame",
        "dev",
        "L1 dev rate 5dp (Decimal quantize ratio)",
        "0.99657",
        rate_5dp_decimal(clean, total) if total else "0.00000",
    )
    checks.add(
        "report_frame",
        "dev",
        "note states '<clean> clean / <total> total'",
        True,
        f"{clean} clean / {total} total" in note_text,
    )
    checks.add(
        "report_frame",
        "dev",
        "report splits.dev.files == per-file count",
        report["splits"]["dev"]["files"],
        total,
    )
    checks.add(
        "report_frame",
        "dev",
        "report splits.dev.clean == per-file clean",
        report["splits"]["dev"]["clean"],
        clean,
    )
    checks.add("report_frame", "dev", "note names the report run_id", True, report["run_id"] in note_text)

    magic_no_rows = [row for row in manifest_dev if row["magic_ok"] == "no"]
    magic_no_set = {row["sha256"] for row in magic_no_rows}
    non_clean_set = {entry["sha256"] for entry in non_clean}
    dyn142_set = {row["sha256"] for row in dyn142}
    report_dev_set = {entry["sha256"] for entry in dev_entries}
    checks.add("manifest_frame", "dev", "manifest dev rows", total, len(manifest_dev))
    checks.add(
        "manifest_frame",
        "dev",
        "manifest dev sha set == report dev sha set (sorted lists equal)",
        True,
        same_set(set(manifest_by_sha), report_dev_set),
    )
    checks.add("manifest_frame", "dev", "manifest dev magic_ok=no", 6, len(magic_no_set))
    checks.add(
        "manifest_frame",
        "dev",
        "manifest dev magic_ok=yes",
        clean,
        len([row for row in manifest_dev if row["magic_ok"] == "yes"]),
    )
    checks.add(
        "manifest_frame",
        "dev",
        "report dev non-clean set == manifest dev magic_ok=no set (sorted lists equal)",
        True,
        same_set(non_clean_set, magic_no_set),
    )
    checks.add(
        "manifest_frame",
        "dev",
        "dyn-142 CSV sha set == manifest dev magic_ok=no set (sorted lists equal)",
        True,
        same_set(dyn142_set, magic_no_set),
    )

    scan_set = {row["sha256"] for row in scan_dev}
    manifest_minus_scan = set(manifest_by_sha) - scan_set
    checks.add("header_scan", "dev", "header-scan dev rows == report dev clean", clean, len(scan_dev))
    checks.add(
        "header_scan",
        "dev",
        "manifest dev minus header-scan dev == report dev non-clean set (sorted lists equal)",
        True,
        same_set(manifest_minus_scan, non_clean_set),
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev rows with dword8_be < size_bytes",
        len(scan_dev),
        len([row for row in scan_dev if int(row["dword8_be"]) < int(row["size_bytes"])]),
    )
    column_values = [int(row["tail_delta"]) for row in scan_dev]
    recomputed_values = [int(row["size_bytes"]) - int(row["dword8_be"]) for row in scan_dev]
    column_min = min(column_values)
    recomputed_min = min(recomputed_values)
    tail_matches = recomputed_min == column_min and all(
        column == recomputed for column, recomputed in zip(column_values, recomputed_values)
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev min(tail_delta) >= 3138 and recomputed min(size_bytes-dword8_be) matches per row (triage note min)",
        True,
        column_min >= 3138 and tail_matches,
    )
    checks.add(
        "header_scan",
        "dev",
        "header-scan dev rows that are dyn-142 rows",
        0,
        len(scan_set & dyn142_set),
    )

    table = note_table_by_split(note_text)
    checks.add("note_table", "dyn-142", "note table rows parsed", 6, len(table))
    runner_first = runner_first_except_by_walk(RUNNER_PY.read_text(encoding="utf-8"))

    magic_check = dict(INVARIANTS)["magic-v5-cfv2"]
    regenerated: dict[str, dict[str, object]] = {}
    for dyn142_row in dyn142:
        sha = dyn142_row["sha256"]
        manifest_row = manifest_by_sha.get(sha, {})
        size = int(manifest_row.get("size_bytes", "-1"))
        rebuilt = {
            "header_dword": int(dyn142_row.get("header_dword") or 0),
            "file_size": size,
            "magic": dyn142_row.get("magic", "").rstrip("\x00"),
            "header_dword12": 0,
            "trailer": None,
            "containers": [],
            "kind": "unknown",
        }
        regen_entry: dict[str, object]
        if size >= 32:
            dword = int(dyn142_row.get("header_dword") or 0)
            tail = dword.to_bytes(4, "big").decode("latin-1")
            failures: list[tuple[int, str]] = []
            for index, (name, check) in enumerate(INVARIANTS):
                failure = check(rebuilt)
                if failure is not None:
                    failures.append((index, f"{name}: {failure}"))
            first_failure = sorted(failures)[0][1] if failures else None
            regen_entry = {
                "first_failure": first_failure,
                "magic_fails": magic_check(dict(rebuilt, header_dword=0)) is not None,
                "prefix": dyn142_row.get("magic", "") + tail,
                "tail_printable": all(
                    character.isprintable() or character in "\t\n\r" for character in tail
                ),
            }
        else:
            try:
                parse_header(STUB)
                regenerated_stub = "no exception"
            except ValueError as exc:
                handler_name = next(
                    klass.__name__ for klass in inspect.getmro(type(exc)) if klass is ValueError
                )
                regenerated_stub = f"{handler_name}: {exc}"
            regen_entry = {
                "stub_sha": hashlib.sha256(STUB).hexdigest(),
                "stub_len": len(STUB),
                "stub_magic": STUB[:8].decode(),
                "stub_error": regenerated_stub,
            }
        regenerated[sha] = regen_entry

    for entry in non_clean:
        sha = entry["sha256"]
        tag = sha[:12]
        row = dyn142_by_sha.get(sha, {})
        manifest_row = manifest_by_sha.get(sha, {})
        size = int(manifest_row.get("size_bytes", "-1"))
        regen = regenerated.get(sha, {})
        checks.add("per_row_join", tag, "report classification == CSV", row.get("classification"), entry.get("classification"))
        checks.add("per_row_join", tag, "report error == CSV", row.get("error"), entry.get("error"))
        checks.add("per_row_join", tag, "report path == CSV", row.get("path"), entry.get("path"))
        checks.add("per_row_join", tag, "manifest size == CSV", row.get("size_bytes"), manifest_row.get("size_bytes"))
        checks.add("per_row_join", tag, "manifest magic_ok", "no", manifest_row.get("magic_ok"))
        checks.add("per_row_join", tag, "CSV magic is not V5_CFV2", True, row.get("magic", "").rstrip("\x00") != "V5_CFV2")
        checks.add(
            "per_row_size_law",
            tag,
            "class from size (>=32 B invariant, <32 B guard)",
            "missing-invariant" if size >= 32 else "crash",
            row.get("classification"),
        )
        if size >= 32:
            checks.add(
                "per_row_regen",
                tag,
                "all INVARIANTS failures collected; sorted(failures)[0] index failure == reported first failure",
                entry.get("error"),
                regen.get("first_failure"),
            )
            checks.add(
                "per_row_regen",
                tag,
                "magic-v5-cfv2 located by dict lookup on invariant name also fails once the dword is neutralised",
                True,
                regen.get("magic_fails"),
            )
            checks.add(
                "per_row_regen",
                tag,
                f"dword8 bytes (int.to_bytes big-endian) continue the text; 12-byte prefix {regen.get('prefix')!r}",
                True,
                regen.get("tail_printable"),
            )
        else:
            checks.add("per_row_regen", tag, "sha256(b'placeholder') == row sha", sha, regen.get("stub_sha"))
            checks.add("per_row_regen", tag, "len(b'placeholder') == manifest size", size, regen.get("stub_len"))
            checks.add("per_row_regen", tag, "first 8 stub bytes == CSV magic", row.get("magic"), regen.get("stub_magic"))
            checks.add(
                "per_row_regen",
                tag,
                "parse_header(stub) via ValueError class from inspect.getmro rendering == report error",
                entry.get("error"),
                regen.get("stub_error"),
            )
            checks.add(
                "per_row_regen",
                tag,
                "HEAD runner class for the guard exception (first except handler found by ast.walk BFS in _classify_file)",
                "crash",
                "not-catia-container" if runner_first == "NotACatiaContainerError" else "crash",
                "SUPERSEDED (dyn-169, 162a43a)",
            )
        note_row = table.get(tag, {})
        checks.add("note_table", tag, "note classification == recount", entry.get("classification"), note_row.get("classification"))
        checks.add("note_table", tag, "note size == manifest size", size, note_row.get("size"))
        checks.add("note_table", tag, "note magic == CSV magic", esc(row.get("magic")), note_row.get("magic"))
        head, _, tail_path = note_row.get("path", "").partition("...")
        report_path = report_by_sha.get(sha, {}).get("path", "")
        checks.add(
            "note_table",
            tag,
            "report path matches note path (with '...' elision)",
            True,
            bool(note_row) and report_path.startswith(head) and report_path.endswith(tail_path),
        )

    names = [name for name, _check in INVARIANTS]
    checks.add(
        "source",
        "invariants.py",
        "header-dword check precedes magic check (defect candidate)",
        True,
        "header-dword-below-file-size" in names
        and "magic-v5-cfv2" in names
        and names.index("header-dword-below-file-size") < names.index("magic-v5-cfv2"),
    )
    start, end = invariants_span_by_tokenize(INVARIANTS_PY.read_text(encoding="utf-8"))
    checks.add(
        "source",
        "invariants.py",
        f"dyn-142 citation line 139 inside INVARIANTS tuple span {start}-{end} (tokenize parenthesis-depth match)",
        True,
        start <= 139 <= end,
    )
    guard_line = guard_line_by_ast_if(HEADER_PY.read_text(encoding="utf-8"))
    checks.add(
        "source",
        "header.py",
        "parse_header length-guard line == dyn-142 citation (AST If lineno inside parse_header)",
        46,
        guard_line,
        "MATCH" if guard_line == 46 else "STALE",
    )
    triage_text = TRIAGE_MD.read_text(encoding="utf-8")
    checks.add(
        "source",
        "container-triage",
        "triage note states 1818/1818 and 6 mislabeled",
        True,
        "1818/1818" in triage_text and "6 mislabeled" in triage_text,
    )
    return checks.rows


def published_rows() -> list[dict[str, str]] | None:
    if PUBLISHED_LOCAL.exists():
        return read_rows(PUBLISHED_LOCAL)
    for ref_name in PUBLISHED_REFS:
        ref = subprocess.run(
            ["git", "rev-parse", "--verify", "--quiet", ref_name],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        if ref.returncode == 0:
            blob = subprocess.run(
                ["git", "show", f"{ref_name}:{PUBLISHED_CSV}"],
                cwd=ROOT,
                check=True,
                capture_output=True,
                text=True,
            ).stdout
            return list(csv.DictReader(io.StringIO(blob)))
    return None


def compare_published(rows: list[dict[str, str]]) -> bool:
    published = published_rows()
    if published is None:
        print("dyn-780 published CSV unavailable: publication comparison skipped")
        return True
    fields = ("category", "subject", "expected", "observed", "result")
    differences = [
        (mine["check_id"], field, mine[field], theirs[field])
        for mine, theirs in zip(rows, published)
        for field in fields
        if mine[field] != theirs[field]
    ]
    if len(rows) != len(published):
        differences.append(("rows", "count", str(len(rows)), str(len(published))))
    if differences:
        print("published dyn-780 CSV differs from this recount:")
        for check_id, field, mine, theirs in differences[:10]:
            print(f"  {check_id} {field}: {mine!r} != {theirs!r}")
        return False
    print(f"published dyn-780 CSV reproduced field by field ({len(rows)} rows; description excluded)")
    return True


def write_rows(rows: list[dict[str, str]], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def summary(rows: list[dict[str, str]]) -> str:
    tally: dict[str, int] = {}
    for row in rows:
        key = row["result"].split(" ")[0]
        tally[key] = tally.get(key, 0) + 1
    return f"{len(rows)} checks: " + ", ".join(f"{key}={tally[key]}" for key in sorted(tally))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--build", action="store_true", help="rewrite the committed checks CSV")
    mode.add_argument("--check", action="store_true", help="compare against the committed checks CSV")
    mode.add_argument("--out", type=Path, default=None, help="write the checks CSV to this path")
    args = parser.parse_args()
    rows = supersede(build(), OUT)
    mismatch = any(row["result"].split(" ")[0] == "MISMATCH" for row in rows)
    published_ok = compare_published(as_published(rows, OUT))
    if args.build:
        write_rows(rows, OUT)
        print(f"wrote {OUT} ({summary(rows)})")
    elif args.out is not None:
        write_rows(rows, args.out)
        print(f"wrote {args.out} ({summary(rows)})")
    elif read_rows(OUT) != rows:
        print(f"{OUT} does not match the recount")
        return 1
    else:
        print(f"{OUT} reproduces byte for byte ({summary(rows)})")
    for row in rows:
        if row["result"] != "MATCH":
            print(f"  {row['check_id']} {row['subject']}: expected {row['expected']!r} observed {row['observed']!r} -> {row['result']}")
    return 1 if mismatch or not published_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
