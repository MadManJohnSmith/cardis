#!/usr/bin/env python3
"""Profile the R-EXPORT path on 13bb5c0c4961 LedStrips_Smooth (issue #873).

The Dev part ``13bb5c0c4961`` (``LedStrips_Smooth.CATPart``, 190 MB) exceeds
the L2 300 s export cap.  ``--run --corpus-root DIR`` sha256-verifies the
part against ``manifests/corpus-manifest.csv`` and records:

* a ``python -X importtime -c "import catpart.cli"`` import profile, top
  modules by self microseconds, in
  ``docs/evidence/data/dyn-851-n462-ledstrips-importtime.csv``;
* a cProfile profile of the shipped ``build_export`` call (the exact
  ``catpart-export`` route), capped at ``--timeout-s`` (default 300 s), in
  ``docs/evidence/data/dyn-851-n462-ledstrips-profile.csv``: each row is
  either a ``summary`` metric or a ``function`` row with self and cumulative
  seconds plus both ranks.  The top function by self time is the named hot
  function.

``--check`` is corpus-free: it reads the two committed CSVs and the manifest,
validates the frame, ranks, summary/function/import agreement and the note's
Result table, and writes nothing.

Run::

    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn851_n462_ledstrips_export_profile.py \
        --run --corpus-root /home/alan/dev/catpart-corpus
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn851_n462_ledstrips_export_profile.py --check
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import os
import re
import resource
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "docs/evidence/2026-12-17-dyn-851-n462-ledstrips-export-profile.md"
CSV = ROOT / "docs/evidence/data/dyn-851-n462-ledstrips-export-profile.csv"
IMPORT_CSV = ROOT / "docs/evidence/data/dyn-851-n462-ledstrips-importtime.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
BEGIN = "<!-- dyn-851:result-table:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-851:result-table:end -->"

PART_SHA = "13bb5c0c49616ade04195bfe65e94473ef0e28eb8d3106a58dab8ada465b0e6f"
PART_SHA12 = PART_SHA[:12]
TIMEOUT_S = 300.0
MEM_KB = 8_000_000
SELF_TOP = 60
CUM_TOP = 20
IMPORT_TOP = 30
TABLE_SELF = 12
TABLE_IMPORT = 8
WRAPPER_NAMES = {
    "build_export",
    "_export_data",
    "_export_routes",
    "_export_store_data",
    "_export_store",
    "_export_composite_store",
}

PROFILE_FIELDS = (
    "record_kind",
    "self_rank",
    "cum_rank",
    "label",
    "file",
    "line",
    "ncalls",
    "self_s",
    "cum_s",
    "value",
    "unit",
)
IMPORT_FIELDS = ("rank", "module", "self_us", "cumulative_us")
SUMMARY_LABELS = (
    "part_sha256",
    "part_sha12",
    "part_path",
    "split",
    "detected_version",
    "reported_version",
    "size_bytes",
    "sha256_match",
    "profiler",
    "timeout_s",
    "wall_s",
    "timed_out",
    "status",
    "export_error_class",
    "export_triangles",
    "function_rows",
    "import_rows",
    "import_total_us",
    "import_hot_module",
    "import_hot_self_us",
    "hot_function",
    "hot_function_file",
    "hot_function_line",
    "hot_function_ncalls",
    "hot_function_self_s",
    "hot_function_cum_s",
    "hot_cumulative_function",
    "hot_cumulative_cum_s",
    "hot_cumulative_self_s",
)


class _AlarmTimeout(TimeoutError):
    """Raised from the SIGALRM handler while profiling."""


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _manifest_row(sha: str) -> dict[str, str]:
    for row in _read_csv(MANIFEST):
        if row["sha256"] == sha:
            return row
    raise SystemExit(f"dyn-851: {sha[:12]} is not in {MANIFEST.relative_to(ROOT)}")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _rel_file(filename: str) -> str:
    if filename.startswith("<"):
        return filename
    try:
        return Path(filename).resolve().relative_to(ROOT.resolve()).as_posix()
    except (OSError, ValueError):
        return filename


_IMPORT_RE = re.compile(r"^import time:\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(.*)$")


def _run_importtime() -> tuple[list[dict[str, str]], int]:
    env = os.environ.copy()
    path_prefix = str(ROOT / "src")
    env["PYTHONPATH"] = (
        path_prefix
        if not env.get("PYTHONPATH")
        else path_prefix + os.pathsep + env["PYTHONPATH"]
    )
    proc = subprocess.run(
        [sys.executable, "-X", "importtime", "-c", "import catpart.cli"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    entries = []
    for line in proc.stderr.splitlines():
        match = _IMPORT_RE.match(line)
        if not match:
            continue
        self_us, cumulative_us, module = match.groups()
        entries.append(
            {
                "module": module.strip(),
                "self_us": int(self_us),
                "cumulative_us": int(cumulative_us),
            }
        )
    if not entries:
        raise SystemExit("dyn-851: importtime produced no module lines")
    entries.sort(
        key=lambda row: (-row["self_us"], -row["cumulative_us"], row["module"])
    )
    ranked = [
        {
            "rank": str(index),
            "module": row["module"],
            "self_us": str(row["self_us"]),
            "cumulative_us": str(row["cumulative_us"]),
        }
        for index, row in enumerate(entries[:IMPORT_TOP], start=1)
    ]
    root_rows = [row for row in entries if row["module"] == "catpart.cli"]
    total_us = max(row["cumulative_us"] for row in (root_rows or entries))
    return ranked, total_us


def _profile_functions(stats_path: Path) -> list[dict[str, object]]:
    import pstats

    stats = pstats.Stats(str(stats_path))
    funcs: list[dict[str, object]] = []
    for (filename, line, name), (
        cc,
        _ncalls,
        self_s,
        cum_s,
        _callers,
    ) in stats.stats.items():
        funcs.append(
            {
                "name": name,
                "file": _rel_file(filename),
                "line": int(line),
                "ncalls": int(cc),
                "self_s": float(self_s),
                "cum_s": float(cum_s),
            }
        )
    if not funcs:
        raise SystemExit("dyn-851: cProfile produced no function rows")

    def key_self(row: dict[str, object]):
        return (
            -float(row["self_s"]),
            -float(row["cum_s"]),
            str(row["name"]),
            str(row["file"]),
            int(row["line"]),
        )

    def key_cum(row: dict[str, object]):
        return (
            -float(row["cum_s"]),
            -float(row["self_s"]),
            str(row["name"]),
            str(row["file"]),
            int(row["line"]),
        )

    for rank, row in enumerate(sorted(funcs, key=key_self), start=1):
        row["self_rank"] = rank
    for rank, row in enumerate(sorted(funcs, key=key_cum), start=1):
        row["cum_rank"] = rank
    selected = [
        row
        for row in funcs
        if int(row["self_rank"]) <= SELF_TOP or int(row["cum_rank"]) <= CUM_TOP
    ]
    selected.sort(
        key=lambda row: (
            int(row["self_rank"]),
            int(row["cum_rank"]),
            str(row["name"]),
            str(row["file"]),
            int(row["line"]),
        )
    )
    return selected


def _run_profile(
    corpus_root: Path, timeout_s: float
) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    manifest = _manifest_row(PART_SHA)
    if manifest["split"] != "dev" or manifest["kind"] != "part":
        raise SystemExit(f"dyn-851: {PART_SHA12} is not a Dev part")
    source = corpus_root / manifest["local_path"]
    if not source.is_file():
        raise SystemExit(f"dyn-851: missing part file {source}")
    actual_sha = _sha256_file(source)
    if actual_sha != PART_SHA:
        raise SystemExit(f"dyn-851: sha256 mismatch for {source}: {actual_sha}")

    import_rows, import_total_us = _run_importtime()
    sys.path.insert(0, str(ROOT / "src"))
    import catpart.geometry.export as geometry_export
    from catpart.geometry.errors import ExportError

    def _on_alarm(_signum: int, _frame: object) -> None:
        raise _AlarmTimeout(f"export exceeded {timeout_s:g}s cap")

    old_handler = signal.signal(signal.SIGALRM, _on_alarm)
    timed_out = False
    status = "error"
    error_class = ""
    triangles = ""
    wall_s = 0.0
    with tempfile.TemporaryDirectory(prefix="dyn-851-") as temp_dir:
        temp = Path(temp_dir)
        ply_path = temp / "out.ply"
        profile_path = temp / "profile.out"
        mem_bytes = MEM_KB * 1024
        resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
        import cProfile

        profiler = cProfile.Profile()
        started = time.perf_counter()
        try:
            signal.setitimer(signal.ITIMER_REAL, timeout_s)
            profiler.enable()
            try:
                summary = geometry_export.build_export(source, ply_path)
                status = "ok"
                triangles = str(int(summary.get("triangle_count", 0)))
            except _AlarmTimeout:
                timed_out = True
                status = "timeout"
                error_class = "timeout-cap"
            except ExportError as exc:
                status = "error"
                error_class = exc.error_class
            finally:
                profiler.disable()
                signal.setitimer(signal.ITIMER_REAL, 0.0)
            wall_s = time.perf_counter() - started
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0.0)
            signal.signal(signal.SIGALRM, old_handler)
            if not profile_path.exists():
                profiler.dump_stats(str(profile_path))
        func_rows = _profile_functions(profile_path)

    top_self = min(func_rows, key=lambda row: int(row["self_rank"]))
    non_wrapper = [row for row in func_rows if str(row["name"]) not in WRAPPER_NAMES]
    top_cum = min(non_wrapper or func_rows, key=lambda row: int(row["cum_rank"]))
    hot_import = import_rows[0]

    summary: dict[str, tuple[str, str]] = {
        "part_sha256": (PART_SHA, ""),
        "part_sha12": (PART_SHA12, ""),
        "part_path": (manifest["path"], ""),
        "split": (manifest["split"], ""),
        "detected_version": (manifest["detected_version"] or "unknown", ""),
        "reported_version": (manifest["reported_version"] or "unknown", ""),
        "size_bytes": (manifest["size_bytes"], "bytes"),
        "sha256_match": ("yes", ""),
        "profiler": ("cProfile", ""),
        "timeout_s": (f"{timeout_s:.6f}", "seconds"),
        "wall_s": (f"{wall_s:.6f}", "seconds"),
        "timed_out": ("true" if timed_out else "false", ""),
        "status": (status, ""),
        "export_error_class": (error_class, ""),
        "export_triangles": (triangles, "triangles"),
        "function_rows": (str(len(func_rows)), "rows"),
        "import_rows": (str(len(import_rows)), "rows"),
        "import_total_us": (str(import_total_us), "microseconds"),
        "import_hot_module": (str(hot_import["module"]), ""),
        "import_hot_self_us": (str(hot_import["self_us"]), "microseconds"),
        "hot_function": (str(top_self["name"]), ""),
        "hot_function_file": (str(top_self["file"]), ""),
        "hot_function_line": (str(top_self["line"]), "line"),
        "hot_function_ncalls": (str(top_self["ncalls"]), "calls"),
        "hot_function_self_s": (f"{float(top_self['self_s']):.6f}", "seconds"),
        "hot_function_cum_s": (f"{float(top_self['cum_s']):.6f}", "seconds"),
        "hot_cumulative_function": (str(top_cum["name"]), ""),
        "hot_cumulative_cum_s": (f"{float(top_cum['cum_s']):.6f}", "seconds"),
        "hot_cumulative_self_s": (f"{float(top_cum['self_s']):.6f}", "seconds"),
    }
    summary_rows = [
        {
            "record_kind": "summary",
            "self_rank": "",
            "cum_rank": "",
            "label": label,
            "file": "",
            "line": "",
            "ncalls": "",
            "self_s": "",
            "cum_s": "",
            "value": summary[label][0],
            "unit": summary[label][1],
        }
        for label in SUMMARY_LABELS
    ]
    function_rows = [
        {
            "record_kind": "function",
            "self_rank": str(row["self_rank"]),
            "cum_rank": str(row["cum_rank"]),
            "label": str(row["name"]),
            "file": str(row["file"]),
            "line": str(row["line"]),
            "ncalls": str(row["ncalls"]),
            "self_s": f"{float(row['self_s']):.6f}",
            "cum_s": f"{float(row['cum_s']):.6f}",
            "value": "",
            "unit": "",
        }
        for row in func_rows
    ]
    return summary_rows, function_rows, import_rows


def render_csv(
    rows: list[dict[str, str]], fields: tuple[str, ...] = PROFILE_FIELDS
) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _summary_map(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        if row.get("record_kind") == "summary":
            label = row.get("label", "")
            if not label:
                raise SystemExit("dyn-851: summary row without a label")
            out[label] = row
    return out


def _render_note_tables(
    summary: dict[str, dict[str, str]],
    function_rows: list[dict[str, str]],
    import_rows: list[dict[str, str]],
) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = [
        "### Measured run",
        "| metric | value | unit |",
        "|---|---|---|",
    ]
    for label in SUMMARY_LABELS:
        row = summary[label]
        lines.append(f"| {cell(label)} | {cell(row['value'])} | {cell(row['unit'])} |")

    selected = sorted(
        function_rows,
        key=lambda row: int(row["self_rank"]),
    )[:TABLE_SELF]
    lines += [
        "",
        "### Top functions by self time (cProfile)",
        "| self_rank | cum_rank | function | file:line | ncalls | self_s | cum_s |",
        "|---|---:|---:|---|---:|---:|---:|",
    ]
    for row in selected:
        lines.append(
            "| "
            + " | ".join(
                cell(v)
                for v in (
                    row["self_rank"],
                    row["cum_rank"],
                    row["label"],
                    f"{row['file']}:{row['line']}",
                    row["ncalls"],
                    row["self_s"],
                    row["cum_s"],
                )
            )
            + " |"
        )

    lines += [
        "",
        "### Top import modules by self time (python -X importtime)",
        "| rank | module | self_us | cumulative_us |",
        "|---:|---|---:|---:|",
    ]
    for row in import_rows[:TABLE_IMPORT]:
        lines.append(
            "| "
            + " | ".join(
                cell(v)
                for v in (
                    row["rank"],
                    row["module"],
                    row["self_us"],
                    row["cumulative_us"],
                )
            )
            + " |"
        )
    return "\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: result-table markers not found")
    return f"{head}{BEGIN}\n{table}\n{END}{tail}"


def validate(
    profile_rows: list[dict[str, str]],
    import_rows: list[dict[str, str]],
) -> list[str]:
    problems: list[str] = []
    if not profile_rows:
        return ["profile CSV is empty"]
    if list(profile_rows[0].keys()) != list(PROFILE_FIELDS):
        problems.append("profile CSV header mismatch")
    if import_rows and list(import_rows[0].keys()) != list(IMPORT_FIELDS):
        problems.append("import CSV header mismatch")

    summary = _summary_map(profile_rows)
    summary_count = sum(
        1 for row in profile_rows if row.get("record_kind") == "summary"
    )
    if summary_count != len(SUMMARY_LABELS):
        problems.append("summary row count differs from the summary labels")
    missing = [label for label in SUMMARY_LABELS if label not in summary]
    extra = sorted(set(summary) - set(SUMMARY_LABELS))
    if missing:
        problems.append(f"missing summary labels: {', '.join(missing)}")
    if extra:
        problems.append(f"unexpected summary labels: {', '.join(extra)}")
    if missing:
        return problems

    manifest = _manifest_row(PART_SHA)
    checks = {
        "part_sha256": manifest["sha256"],
        "part_sha12": PART_SHA12,
        "part_path": manifest["path"],
        "split": manifest["split"],
        "detected_version": manifest["detected_version"] or "unknown",
        "reported_version": manifest["reported_version"] or "unknown",
        "size_bytes": manifest["size_bytes"],
        "sha256_match": "yes",
        "profiler": "cProfile",
    }
    for label, expected in checks.items():
        if summary[label]["value"] != expected:
            problems.append(
                f"summary {label}={summary[label]['value']!r} != {expected!r}"
            )
    if manifest["split"] != "dev" or manifest["kind"] != "part":
        problems.append("part is not a Dev part in the manifest")

    status = summary["status"]["value"]
    timed_out = summary["timed_out"]["value"]
    if status not in ("ok", "timeout", "error"):
        problems.append(f"bad status {status!r}")
    if timed_out != ("true" if status == "timeout" else "false"):
        problems.append("timed_out does not match status")
    try:
        timeout_s = float(summary["timeout_s"]["value"])
        wall_s = float(summary["wall_s"]["value"])
    except ValueError:
        problems.append("timeout_s/wall_s are not numeric")
        timeout_s = wall_s = 0.0
    if timeout_s <= 0 or wall_s <= 0:
        problems.append("timeout_s/wall_s must be positive")
    if status == "timeout" and abs(wall_s - timeout_s) > 5.0:
        problems.append("timeout wall_s is not near timeout_s")
    if status != "timeout" and wall_s > timeout_s + 5.0:
        problems.append("completed run exceeded its timeout cap")
    if status != "ok" and summary["export_triangles"]["value"] not in ("", "0"):
        problems.append("non-ok run reports exported triangles")
    if status == "error" and not summary["export_error_class"]["value"]:
        problems.append("error run lacks export_error_class")
    if status == "ok" and summary["export_error_class"]["value"]:
        problems.append("ok run has an export_error_class")

    function_rows = [
        row for row in profile_rows if row.get("record_kind") == "function"
    ]
    other = {row.get("record_kind") for row in profile_rows} - {"summary", "function"}
    if other:
        problems.append(
            f"unexpected record_kind values: {sorted(x for x in other if x is not None)}"
        )
    if int(summary["function_rows"]["value"]) != len(function_rows):
        problems.append("function_rows does not match the function rows")
    if int(summary["import_rows"]["value"]) != len(import_rows):
        problems.append("import_rows does not match the import rows")

    seen_self: set[int] = set()
    seen_cum: set[int] = set()
    parsed: list[dict[str, object]] = []
    for row in function_rows:
        try:
            self_rank = int(row["self_rank"])
            cum_rank = int(row["cum_rank"])
            line = int(row["line"])
            ncalls = int(row["ncalls"])
            self_s = float(row["self_s"])
            cum_s = float(row["cum_s"])
        except (TypeError, ValueError):
            problems.append(f"non-numeric function row: {row.get('label')!r}")
            continue
        if self_rank < 1 or cum_rank < 1:
            problems.append("function ranks must be positive")
        if self_rank in seen_self:
            problems.append(f"duplicate self_rank {self_rank}")
        if cum_rank in seen_cum:
            problems.append(f"duplicate cum_rank {cum_rank}")
        seen_self.add(self_rank)
        seen_cum.add(cum_rank)
        if line < 0 or ncalls < 0 or self_s < 0 or cum_s < 0:
            problems.append(f"negative value on function {row.get('label')!r}")
        if self_s > cum_s + 1e-6:
            problems.append(f"self_s > cum_s on function {row.get('label')!r}")
        if not row["label"] or not row["file"]:
            problems.append("function row without label/file")
        parsed.append(
            {
                **row,
                "self_rank_i": self_rank,
                "cum_rank_i": cum_rank,
                "self_s_f": self_s,
                "cum_s_f": cum_s,
            }
        )
    if not parsed:
        problems.append("no function rows in profile")
        return problems

    expected_self_ranks = list(range(1, SELF_TOP + 1))
    present_self = {int(r["self_rank_i"]) for r in parsed}
    if not set(expected_self_ranks) <= present_self:
        problems.append("missing a top self-time rank")
    if not {
        int(r["cum_rank_i"]) for r in parsed if int(r["cum_rank_i"]) <= CUM_TOP
    } >= set(range(1, CUM_TOP + 1)):
        problems.append("missing a top cumulative-time rank")
    top_self = min(parsed, key=lambda row: int(row["self_rank_i"]))
    if top_self["label"] != summary["hot_function"]["value"]:
        problems.append("hot_function does not match self_rank 1")
    if (
        abs(
            float(top_self["self_s_f"]) - float(summary["hot_function_self_s"]["value"])
        )
        > 1e-6
    ):
        problems.append("hot_function_self_s mismatch")
    if (
        abs(float(top_self["cum_s_f"]) - float(summary["hot_function_cum_s"]["value"]))
        > 1e-6
    ):
        problems.append("hot_function_cum_s mismatch")
    if top_self["file"] != summary["hot_function_file"]["value"]:
        problems.append("hot_function_file mismatch")
    if str(top_self["line"]) != summary["hot_function_line"]["value"]:
        problems.append("hot_function_line mismatch")
    if str(top_self["ncalls"]) != summary["hot_function_ncalls"]["value"]:
        problems.append("hot_function_ncalls mismatch")

    non_wrapper = [r for r in parsed if str(r["label"]) not in WRAPPER_NAMES]
    top_cum = min(non_wrapper or parsed, key=lambda row: int(row["cum_rank_i"]))
    if top_cum["label"] != summary["hot_cumulative_function"]["value"]:
        problems.append("hot_cumulative_function mismatch")
    if (
        abs(float(top_cum["cum_s_f"]) - float(summary["hot_cumulative_cum_s"]["value"]))
        > 1e-6
    ):
        problems.append("hot_cumulative_cum_s mismatch")
    if (
        abs(
            float(top_cum["self_s_f"])
            - float(summary["hot_cumulative_self_s"]["value"])
        )
        > 1e-6
    ):
        problems.append("hot_cumulative_self_s mismatch")

    if not import_rows:
        problems.append("import CSV has no rows")
        return problems
    seen_ranks: set[int] = set()
    totals: list[int] = []
    for index, row in enumerate(import_rows, start=1):
        try:
            rank = int(row["rank"])
            self_us = int(row["self_us"])
            cumulative_us = int(row["cumulative_us"])
        except (TypeError, ValueError):
            problems.append(f"non-numeric import row: {row!r}")
            continue
        if rank != index:
            problems.append(f"import rank {rank} != row position {index}")
        if rank in seen_ranks:
            problems.append(f"duplicate import rank {rank}")
        seen_ranks.add(rank)
        if self_us < 0 or cumulative_us < 0 or self_us > cumulative_us:
            problems.append(f"bad import timings on {row.get('module')!r}")
        if not row.get("module"):
            problems.append("import row without module")
        totals.append(cumulative_us)
    first = import_rows[0]
    if first["module"] != summary["import_hot_module"]["value"]:
        problems.append("import_hot_module does not match rank 1")
    if first["self_us"] != summary["import_hot_self_us"]["value"]:
        problems.append("import_hot_self_us mismatch")
    try:
        import_total = int(summary["import_total_us"]["value"])
    except ValueError:
        problems.append("import_total_us is not an integer")
    else:
        if totals and import_total < max(totals):
            problems.append("import_total_us is below a module cumulative_us")
    if any(int(row["self_us"]) > int(row["cumulative_us"]) for row in import_rows):
        problems.append("import self_us exceeds cumulative_us")

    if problems:
        return problems
    try:
        if render_csv(profile_rows) != CSV.read_text(encoding="utf-8"):
            problems.append("profile CSV is not in canonical form")
        if render_csv(import_rows, IMPORT_FIELDS) != IMPORT_CSV.read_text(
            encoding="utf-8"
        ):
            problems.append("import CSV is not in canonical form")
        note = NOTE.read_text(encoding="utf-8")
        table = _render_note_tables(summary, function_rows, import_rows)
        if splice(note, table) != note:
            problems.append("note Result table is out of date")
    except SystemExit as exc:
        problems.append(str(exc))
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--run", action="store_true", help="profile the part and write the CSVs"
    )
    parser.add_argument(
        "--corpus-root", type=Path, default=Path("/home/alan/dev/catpart-corpus")
    )
    parser.add_argument("--timeout-s", type=float, default=TIMEOUT_S)
    parser.add_argument(
        "--check", action="store_true", help="validate committed outputs, write nothing"
    )
    args = parser.parse_args(argv)
    if args.run:
        summary_rows, function_rows, import_rows = _run_profile(
            args.corpus_root, args.timeout_s
        )
        profile_rows = summary_rows + function_rows
        CSV.parent.mkdir(parents=True, exist_ok=True)
        CSV.write_text(render_csv(profile_rows), encoding="utf-8")
        IMPORT_CSV.write_text(render_csv(import_rows, IMPORT_FIELDS), encoding="utf-8")
        summary = _summary_map(profile_rows)
        NOTE.write_text(
            splice(
                NOTE.read_text(encoding="utf-8"),
                _render_note_tables(summary, function_rows, import_rows),
            ),
            encoding="utf-8",
        )
    profile_rows = _read_csv(CSV)
    import_rows = _read_csv(IMPORT_CSV)
    problems = validate(profile_rows, import_rows)
    if problems:
        print("dyn-851: FAIL: " + "; ".join(problems), file=sys.stderr)
        return 1
    if args.check:
        print(
            f"dyn-851: ok, {len(profile_rows) - len(SUMMARY_LABELS)} function row(s), "
            f"{len(import_rows)} import row(s)"
        )
        return 0
    if not args.run:
        print(
            f"dyn-851: wrote {CSV.relative_to(ROOT)}, {IMPORT_CSV.relative_to(ROOT)} and the note table",
            file=sys.stderr,
        )
    else:
        summary = _summary_map(profile_rows)
        print(
            f"dyn-851: run {summary['status']['value']} wall={summary['wall_s']['value']}s "
            f"hot={summary['hot_function']['value']} "
            f"self={summary['hot_function_self_s']['value']}s "
            f"({CSV.relative_to(ROOT)}, {IMPORT_CSV.relative_to(ROOT)})"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
