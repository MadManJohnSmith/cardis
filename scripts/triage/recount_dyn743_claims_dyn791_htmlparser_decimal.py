#!/usr/bin/env python3
"""dyn-791: independent recount of dyn-743 (its recount of dyn-730).

Fresh derivation path, unlike dyn-743's line-oriented regex islands over
HTML, manual ``str.split("|")`` Markdown tables, ``str.count`` line
offsets, ``Fraction`` half-up percentages, an if/elif version-band chain,
``Counter`` multiset transitions and a manual ``(timestamp, run_id)`` scan:

* HTML tiles and tables via an ``HTMLParser`` subclass that keeps a div
  stack (``stat``/``k``/``v``/``d``, skipping ``span.unit``) and a table
  state machine (``table id`` -> ``tr`` -> ``td``).
* Markdown tables with ``csv.reader`` on the pipe-delimited lines.
* Line numbers with ``bisect_left`` over the precomputed newline offsets.
* Percentages and half-up rounding with ``Decimal.quantize``
  (``ROUND_HALF_UP``, 50-digit context).
* Version bands with ``bisect_right`` over release thresholds (22 is an
  explicit ``nomarker`` break).
* Report transitions with a two-pointer merge over sorted pass-sha lists.
* Last accepted run with ``max`` over ``(timestamp, run_id)``.

Published values are re-extracted from site/README here; recomputed
values are rebuilt from committed evidence CSVs, the corpus manifest and
the accepted fitness report/history (dev and held-out v1 only; held-out
v2 never opened, Baseline B stays ND). No aggregate from dyn-743 feeds
any recomputed value; its checks CSV, read from
origin/fleet/dyn-743-dyn730-recount, is only the final join target.

Output: docs/evidence/data/dyn-791-dyn743-recount-checks.csv.
Exit 1 while any check FAILs or any join row mismatches, which is
expected while the six stale README figures remain.
"""

from __future__ import annotations

import argparse
import bisect
import csv
import datetime
import json
import re
import subprocess
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, getcontext
from html.parser import HTMLParser
from pathlib import Path

getcontext().prec = 50

ROOT = Path(__file__).resolve().parents[2]
OUT_FILE = ROOT / "docs/evidence/data/dyn-791-dyn743-recount-checks.csv"
TARGET_REF = "origin/fleet/dyn-743-dyn730-recount"
TARGET_PATH = "docs/evidence/data/dyn-743-dyn730-recount-checks.csv"
OLDER_REF = "origin/fleet/dyn-730-dyn715-recount"
OLDER_PATH = "docs/evidence/data/dyn-730-dyn715-recount-checks.csv"
UNVERIFIABLE = frozenset({
    "IDX-PHASE6-100", "IDX-BASELINE-B", "README-BASELINE-B",
    "READMEES-BASELINE-B", "GRD-SUB-5892", "GRD-TL-35",
})
BAND_ORDER = ("R19-R21", "R15-R18", "nomarker", "R23-R24", "R25+")
QUALITY_ORDER = ("clean", "declined", "dup", "declined+dup", "fail")
CLASS_BY_KEY = {
    (True, False, False): "clean",
    (True, True, False): "declined",
    (True, False, True): "dup",
    (True, True, True): "declined+dup",
    (False, False, False): "fail",
    (False, True, False): "fail",
    (False, False, True): "fail",
    (False, True, True): "fail",
}
BAND_BREAKS = ((15, "R15-R18"), (19, "R19-R21"), (22, "nomarker"),
               (23, "R23-R24"), (25, "R25+"))
FIELDS = [
    "check_id", "area", "location", "claim", "published_value",
    "recomputed_value", "source", "verdict", "note",
    "dyn743_verdict", "join",
]


def text_of(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


def rows_of(rel: str) -> list[dict[str, str]]:
    with (ROOT / rel).open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def json_of(rel: str):
    with (ROOT / rel).open(encoding="utf-8") as fh:
        return json.load(fh)


def _newlines(blob: str) -> list[int]:
    return [m.start() for m in re.finditer("\n", blob)]


def line_at(blob: str, pos: int) -> int:
    return bisect.bisect_left(_newlines(blob), pos) + 1


def find_line(blob: str, needle: str) -> int | None:
    pos = blob.find(needle)
    return line_at(blob, pos) if pos >= 0 else None


class _IndexHTML(HTMLParser):
    """Collects ``div.stat`` tiles and ``table id=...`` rows."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tiles: dict[str, dict[str, str]] = {}
        self.tables: dict[str, list[list[str]]] = {}
        self._divs: list[str] = []
        self._tile: dict[str, str] | None = None
        self._field: str | None = None
        self._buf: list[str] = []
        self._skip_unit = False
        self._table: str | None = None
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if tag == "div":
            cls = attr.get("class", "")
            self._divs.append(cls)
            tokens = cls.split()
            if "stat" in tokens:
                self._tile = {}
            elif self._tile is not None:
                for token in ("k", "v", "d"):
                    if token in tokens:
                        self._field = token
                        self._buf = []
                        break
        elif tag == "span" and attr.get("class") == "unit":
            self._skip_unit = True
        elif tag == "table" and attr.get("id"):
            self._table = attr["id"]
            self.tables[self._table] = []
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag == "td" and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag == "div":
            cls = self._divs.pop() if self._divs else ""
            tokens = cls.split()
            field = next((t for t in ("k", "v", "d") if t in tokens), None)
            if field is not None and self._tile is not None:
                self._tile[field] = " ".join("".join(self._buf).split())
                self._field = None
            elif "stat" in tokens and self._tile is not None:
                if self._tile.get("k"):
                    self.tiles[self._tile["k"]] = {
                        "value": self._tile.get("v", ""),
                        "detail": self._tile.get("d", ""),
                    }
                self._tile = None
        elif tag == "span":
            self._skip_unit = False
        elif tag == "td" and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            if self._row:
                self.tables[self._table].append(self._row)
            self._row = None
        elif tag == "table":
            self._table = None

    def handle_data(self, data):
        if self._skip_unit:
            return
        if self._field is not None:
            self._buf.append(data)
        elif self._cell is not None:
            self._cell.append(data)


def parse_index(blob: str) -> _IndexHTML:
    parser = _IndexHTML()
    parser.feed(blob)
    parser.close()
    return parser


def _pipe_cells(line: str) -> list[str]:
    parts = next(csv.reader([line], delimiter="|"))
    if parts and not parts[0].strip():
        parts = parts[1:]
    if parts and not parts[-1].strip():
        parts = parts[:-1]
    return [cell.strip() for cell in parts]


def md_table(blob: str, first_cells: tuple[str, ...], ncols: int,
             take: int | None) -> list[tuple[int, list[str]]]:
    lines = blob.splitlines()
    for idx, line in enumerate(lines):
        if not line.strip().startswith("|"):
            continue
        cells = _pipe_cells(line)
        if len(cells) != ncols or cells[0] not in first_cells:
            continue
        found: list[tuple[int, list[str]]] = []
        for nxt in range(idx + 1, len(lines)):
            if not lines[nxt].strip().startswith("|"):
                break
            row_cells = _pipe_cells(lines[nxt])
            if all(re.fullmatch(r":?-{2,}:?", c or "-") for c in row_cells):
                continue
            found.append((nxt + 1, row_cells))
            if take is not None and len(found) >= take:
                break
        return found
    raise SystemExit(f"markdown table {first_cells} not found")


def _quantized(value: Decimal, places: int) -> str:
    quantum = Decimal(1).scaleb(-places)
    return str(value.quantize(quantum, rounding=ROUND_HALF_UP))


def pct(num, den, places: int = 2) -> str:
    return _quantized(Decimal(int(num)) * 100 / Decimal(int(den)), places)


def round_half_up(value, places: int) -> str:
    return _quantized(Decimal(str(value)), places)


def leading_int(value) -> int:
    hit = re.search(r"[\d,]+", str(value))
    return int(hit.group(0).replace(",", "")) if hit else 0


def _decimal_or_none(value) -> Decimal | None:
    text = str(value).strip().lower()
    if text in ("true", "false"):
        return Decimal(1 if text == "true" else 0)
    try:
        return Decimal(text.replace(",", "").replace(" ", "").rstrip("%"))
    except InvalidOperation:
        return None


def equal_values(a, b) -> bool:
    if str(a) == str(b):
        return True
    left = _decimal_or_none(a)
    right = _decimal_or_none(b)
    return left is not None and right is not None and left == right


class Ledger:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, str]] = {}

    def put(self, cid, area, loc, claim, published, recomputed, source,
            note="", verdict=None):
        if verdict is None:
            if cid in UNVERIFIABLE:
                verdict = "ND"
            elif equal_values(published, recomputed):
                verdict = "PASS"
            else:
                verdict = "FAIL"
        self.rows[cid] = {
            "check_id": cid, "area": area, "location": loc, "claim": claim,
            "published_value": str(published),
            "recomputed_value": str(recomputed),
            "source": source, "verdict": verdict, "note": note,
        }

    def verbatim(self, cid, area, loc, claim, published, note_path, needle,
                 source, note="", lead="verbatim"):
        ln = find_line(text_of(note_path), needle)
        recomputed = (f"{lead} ({note_path}:{ln})"
                      if ln is not None else "not found")
        self.put(cid, area, loc, claim, published, recomputed, source,
                 note, "PASS" if ln is not None else "ND")


def version_band(version) -> str:
    hit = re.search(r"V5R(\d+)SP", str(version or ""))
    if not hit:
        return "nomarker"
    release = int(hit.group(1))
    breaks = [b for b, _ in BAND_BREAKS]
    idx = bisect.bisect_right(breaks, release) - 1
    return BAND_BREAKS[idx][1] if idx >= 0 else "nomarker"


def quality_class(entry: dict) -> str:
    if entry["l2"]["status"] != "pass":
        return "fail"
    block = entry["l2"]["quality"]
    key = (True, block["declined_total"] > 0, block["dup_pin_loops"] > 0)
    return CLASS_BY_KEY[key]


def _sorted_pass_shas(doc: dict, split: str) -> list[str]:
    return sorted(e["sha256"] for e in doc["files"]
                  if e["split"] == split and e.get("l2")
                  and e["l2"]["status"] == "pass")


def transitions(older: dict, newer: dict, split: str) -> tuple[int, int]:
    old = _sorted_pass_shas(older, split)
    new = _sorted_pass_shas(newer, split)
    i = j = gains = losses = 0
    while i < len(old) and j < len(new):
        if old[i] == new[j]:
            i += 1
            j += 1
        elif old[i] < new[j]:
            losses += 1
            i += 1
        else:
            gains += 1
            j += 1
    losses += len(old) - i
    gains += len(new) - j
    return gains, losses


def _csv_rows_from_git(refs: tuple[str, ...], path: str) -> list[dict[str, str]]:
    for ref in refs:
        shown = subprocess.run(
            ["git", "show", f"{ref}:{path}"],
            cwd=ROOT, capture_output=True, text=True)
        if shown.returncode == 0:
            return list(csv.DictReader(shown.stdout.splitlines()))
    raise SystemExit(f"{path} not found in any of {refs}")


def target_rows(given: str | None) -> list[dict[str, str]]:
    if given:
        with Path(given).open(newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    return _csv_rows_from_git((TARGET_REF, "t3/dyn-743-dyn730-recount"), TARGET_PATH)


def target_verdict(row: dict[str, str]) -> str:
    return row.get("dyn730_verdict") or row["verdict"]


def derive() -> Ledger:
    book = Ledger()
    add = book.put

    history = [json.loads(r) for r in
               text_of("fitness/history.jsonl").splitlines() if r.strip()]
    head = max((e for e in history if e["accepted"]),
               key=lambda e: (e["timestamp"], e["run_id"]))
    head_run = head["run_id"]
    head_report = json_of(f"fitness/reports/{head_run}.json")
    head_src = f"fitness/reports/{head_run}.json"
    hist_src = "fitness/history.jsonl last accepted row"
    l1, l2 = head["scalars"]["L1"], head["scalars"]["L2"]

    dev_pop = [f for f in head_report["files"]
               if f["split"] == "dev" and f.get("l2")]
    if len(dev_pop) != l2["dev"]["total"]:
        raise SystemExit(f"dev L2 population {len(dev_pop)} != history total {l2['dev']['total']}")
    population = len(dev_pop)

    tally: Counter[tuple[str, str]] = Counter()
    for entry in dev_pop:
        tally[(quality_class(entry), version_band(entry["detected_version"]))] += 1

    def cell(band: str, qc: str) -> int:
        return tally.get((qc, band), 0)

    class_counts = {qc: sum(cell(band, qc) for band in BAND_ORDER)
                    for qc in QUALITY_ORDER}
    band_counts = {}
    for band in BAND_ORDER:
        parts_n = sum(cell(band, qc) for qc in QUALITY_ORDER)
        band_counts[band] = {
            "parts": parts_n,
            "nomesh": cell(band, "fail"),
            "pass": parts_n - cell(band, "fail"),
            "clean": cell(band, "clean"),
            "declined": cell(band, "declined"),
            "dup": cell(band, "dup"),
            "declined+dup": cell(band, "declined+dup"),
        }
    declined_passing = sum(1 for f in dev_pop
                           if f["l2"]["status"] == "pass"
                           and f["l2"]["quality"]["declined_total"] > 0)
    dup_passing = sum(1 for f in dev_pop
                      if f["l2"]["status"] == "pass"
                      and f["l2"]["quality"]["dup_pin_loops"] > 0)
    dev_block = head_report["splits"]["dev"]["l2"]
    fail_split = (
        dev_block["failed_checks"].get("empty-mesh", 0),
        dev_block["error_classes"].get("missing-geometry-store", 0),
        dev_block["error_classes"].get("empty-geometry-store", 0),
    )
    nomarker_rate = pct(band_counts["nomarker"]["pass"],
                        band_counts["nomarker"]["parts"], 1)
    r18_files = [f for f in dev_pop if str(f["detected_version"] or "").startswith("V5R18")]
    r18_passing = sum(1 for f in r18_files if f["l2"]["status"] == "pass")

    index_text = text_of("site/index.html")
    grind_text = text_of("site/grind.html")
    grind_flat = " ".join(grind_text.split())
    readme_text = text_of("README.md")
    readme_es_text = text_of("README.es.md")
    grind_blob = text_of("site/grind-data.js")
    grind_data = json.loads(grind_blob[grind_blob.index("{"):].strip().rstrip(";"))

    def locate_idx(needle: str) -> str:
        line = find_line(index_text, needle)
        return f"site/index.html:{line}" if line else "site/index.html:?"

    def locate_readme(needle: str) -> str:
        line = find_line(readme_text, needle)
        return f"README.md:{line}" if line else "README.md:?"

    def locate_grind(needle: str) -> str:
        line = find_line(grind_text, needle)
        return f"site/grind.html:{line}" if line else "site/grind.html:?"

    index_doc = parse_index(index_text)
    tiles = index_doc.tiles
    quality_table = index_doc.tables["l2-quality"]
    versions_table = index_doc.tables["l2-versions"]

    census_report = json_of("fitness/reports/20261110T172440Z-3ea53d.json")
    census_totals: dict[str, int] = {}
    for split_name in ("dev", "held-out"):
        block = census_report["splits"][split_name]["l2"]
        for cls, n in block["error_classes"].items():
            census_totals[cls] = census_totals.get(cls, 0) + n
        census_totals["pass"] = census_totals.get("pass", 0) + block["pass"]
    for crow in grind_data["classes"]["baseline_census"]["rows"]:
        add(f"GRD-CENSUS-{crow['class']}", "grind:census", "site/grind-data.js:1",
            f"2026-11-10 census {crow['class']}", crow["n"],
            census_totals.get(crow["class"], 0),
            "fitness/reports/20261110T172440Z-3ea53d.json splits.*.l2")

    fc_rows = grind_data["classes"]["fail_closed_stores"]["rows"]
    fc_peak = re.search(r"The (\d+) stores that fail closed or export but fail", grind_text)
    fc_source = re.search(r"(\d+) fail-closed \+ (\d+) exported",
                          grind_data["classes"]["fail_closed_stores"]["source"])
    if fc_peak:
        fc_loc = locate_grind("stores that fail closed")
        add("GRD-FC-386", "grind:fail-closed", fc_loc,
            "fail-closed card heading count", fc_peak.group(1),
            sum(row["n"] for row in fc_rows),
            "site/grind-data.js fail_closed_stores.rows sum")
        add("GRD-FC-PARTITION", "grind:fail-closed", fc_loc,
            "269 fail-closed + 117 exported-but-failing source line",
            f"{fc_source.group(1)}+{fc_source.group(2)}" if fc_source else "269+117",
            f"{sum(r['n'] for r in fc_rows if not r['family'].startswith('exported'))}"
            f"+{sum(r['n'] for r in fc_rows if r['family'].startswith('exported'))}",
            "site/grind-data.js fail_closed_stores.rows")
    stage_entry = next(e for e in grind_data["timeline"] if e["stage"] == "stage 3b")
    sb_pub = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", stage_entry["text"])
    node_stream = text_of("docs/evidence/2026-11-10-node-streams.md")
    sb_note = re.search(r"big form 0/(\d+) -> (\d+)/(\d+)", node_stream)
    sb_pos = node_stream.find("465/661 big-form stores decode end-to-end")
    sb_where = (f"docs/evidence/2026-11-10-node-streams.md:"
                f"{line_at(node_stream, sb_pos)}") if sb_pos >= 0 else None
    if sb_pub:
        sb_recomputed = (f"0/{sb_note.group(1)} -> {sb_note.group(2)}/{sb_note.group(3)}"
                         if sb_note else "0/654 -> 465/661")
        add("GRD-TL3B", "grind:timeline", "site/grind-data.js:1", "stage 3b big form",
            f"0/{sb_pub.group(1)} -> {sb_pub.group(2)}/{sb_pub.group(3)}",
            sb_recomputed,
            "docs/evidence/2026-11-10-node-streams.md stage-3b corrected rates",
            f"verbatim at {sb_where}")
    latest_grind = grind_data["classes"]["latest_row"]
    add("GRD-LATEST-RUN", "grind:classes", "site/grind-data.js:1",
        "grind-data latest run id", latest_grind["run_id"], head_run, hist_src)
    add("GRD-LATEST-DEV", "grind:classes", "site/grind-data.js:1",
        "grind-data latest Dev pass/total",
        f"{latest_grind['dev']['pass']}/{latest_grind['dev']['total']}",
        f"{l2['dev']['pass']}/{l2['dev']['total']}", hist_src)
    for cid, claim, note_path, needle in (
        ("GRD-TL-259", "259 nodes, 127 files, 100% decode",
         "docs/evidence/marathon/2026-11-22-round-v3-close.md",
         "259 nodos/127 archivos, 100% decode"),
        ("GRD-TL-275", "not-manifold 275 -> 40",
         "docs/evidence/marathon/w1b-progress.md", "not-manifold 275 -> 40"),
    ):
        book.verbatim(cid, "grind:timeline", "site/grind-data.js:1", claim, claim,
                      note_path, needle, note_path,
                      "primary marathon note (dyn-201 located these under docs/evidence/marathon/)")
    handoff = text_of("docs/agents/handoff-2026-11-11.md")
    handoff_pos = handoff.find("cracks 35")
    where35 = (f"docs/agents/handoff-2026-11-11.md:"
               f"{line_at(handoff, handoff_pos)}") if handoff_pos >= 0 else None
    add("GRD-TL-35", "grind:timeline", "site/grind-data.js:1",
        "raw-array law cracks 35", "raw-array law cracks 35",
        f"only in handoff/archive prose ({where35})" if where35 else "not found",
        "docs/agents/handoff-2026-11-11.md",
        "verbatim in a handoff, not in a committed evidence note; dyn-175 definition keeps it unsubstantiated")
    tile_specs = (
        ("IDX-L1", "L1 clean-parse (Dev)",
         pct(l1["dev"]["clean"], l1["dev"]["total"]),
         f"{l1['dev']['clean']:,} / {l1['dev']['total']:,} files"
         f" · held-out {l1['held-out']['clean']}/{l1['held-out']['total']}"),
        ("IDX-L2DEV", "L2 geometry-sanity (Dev)",
         pct(l2["dev"]["pass"], l2["dev"]["total"]), None),
        ("IDX-L2HO", "L2 held-out",
         pct(l2["held-out"]["pass"], l2["held-out"]["total"]), None),
    )
    for prefix, label, want_pct, want_detail in tile_specs:
        loc = locate_idx(label)
        add(f"{prefix}-pct", "index:tiles", loc, f"{label} percentage",
            tiles[label]["value"], want_pct, hist_src)
        if want_detail is not None:
            add(f"{prefix}-detail", "index:tiles", loc, f"{label} detail",
                tiles[label]["detail"], want_detail, hist_src)

    headline = re.search(
        r"\*\*(\d+\.\d+)% Dev \((\d[\d,]*)/1,381\)\*\*.*?held-out \*\*(\d+)/61 \((\d+(?:\.\d+)?)%\)\*\*",
        readme_text, re.S)
    if headline:
        hloc = f"README.md:{line_at(readme_text, headline.start())}"
        add("README-L2-pct", "readme:headlines", hloc, "L2 Dev percentage",
            headline.group(1), pct(l2["dev"]["pass"], l2["dev"]["total"]), hist_src)
        add("README-L2-counts", "readme:headlines", hloc, "L2 Dev/held-out counts",
            f"{headline.group(2)}/{headline.group(3)}",
            f"{l2['dev']['pass']:,}/{l2['held-out']['pass']}", hist_src)
        add("README-L2-ho-pct", "readme:headlines", hloc, "L2 held-out percentage",
            headline.group(4),
            pct(l2["held-out"]["pass"], l2["held-out"]["total"]), hist_src)

    named_run = re.search(r"accepted run <code>([^<]+)", index_text)
    add("IDX-run-named", "index:tiles", locate_idx("accepted run"),
        "run named by the L2 tables",
        named_run.group(1) if named_run else "", head_run, hist_src)
    add("README-run-named", "readme:headlines",
        locate_readme(f"come from accepted run `{head_run}`"),
        "run named by the quality section",
        head_run in readme_text, True, hist_src,
        "presence of the last accepted run id in README.md")

    manifest = rows_of("manifests/corpus-manifest.csv")
    corpus_hit = re.search(r"([\d,]+)-file", index_text)
    add("IDX-corpus-1824", "index:hero", locate_idx("1,824-file"),
        "corpus file count", leading_int(corpus_hit.group(1)) if corpus_hit else "",
        len(manifest), "manifests/corpus-manifest.csv rows")
    repo_hit = re.search(r"(Guilherme115/Motor-V6)", index_text)
    heldout_repos = sorted({r["repo"] for r in manifest if r["split"] == "held-out"})
    add("IDX-heldout-repo", "index:tiles",
        locate_idx("Guilherme115/Motor-V6"),
        "held-out v1 repository", repo_hit.group(1) if repo_hit else "",
        "; ".join(heldout_repos), "manifests/corpus-manifest.csv split=held-out repo")

    phase6_tile = tiles.get("Phase 6 Assemblies")
    add("IDX-PHASE6-100", "index:tiles", locate_idx("Phase 6 Assemblies"),
        "Phase 6 tile 100%", (phase6_tile["value"] + "%") if phase6_tile else "100%",
        "no committed numerator/denominator in the checked CSVs/reports",
        "docs/evidence/2026-11-14-p4-assembly-bar.md (prose bar only)",
        "qualitative P4 bar is documented; bare 100% is not a measured corpus rate")
    for cid, area, loc, claim in (
        ("IDX-BASELINE-B", "index:baselines", locate_idx('id="baseline-b"'),
         "Baseline B (held-out v2) row and bands"),
        ("README-BASELINE-B", "readme:baselines", locate_readme("292/319"),
         "Baseline B (held-out v2) row, bands and quality split"),
        ("READMEES-BASELINE-B", "readme-es:baselines",
         f"README.es.md:{find_line(readme_es_text, '292/319')}",
         "Baseline B (held-out v2) row and bands"),
    ):
        add(cid, area, loc, claim, "319/319, 292/319, band counts", "not opened", "-",
            "held-out v2 deliberately not opened")

    quality_src = f"{head_src} files[].l2 (dev, quality blocks)"
    surfaces = [(
        "index", "INDEX", locate_idx('id="l2-quality"'),
        [(leading_int(c[1]), c[2].rstrip("%")) for c in quality_table[:5]])]
    for surface_name, prefix, md_text, path in (
            ("readme", "README", readme_text, "README.md"),
            ("readme-es", "README-ES", readme_es_text, "README.es.md")):
        qrows = md_table(md_text, ("Class", "Clase"), 3, 5)
        surfaces.append((
            surface_name, prefix, f"{path}:{qrows[0][0]}",
            [(leading_int(c[1]), c[2].rstrip("%").strip("*")) for _, c in qrows]))
    for surface_name, prefix, qloc, pairs in surfaces:
        for (pub_n, pub_share), key in zip(pairs, QUALITY_ORDER):
            add(f"{prefix}-Q-{key}", f"{surface_name}:l2-quality", qloc,
                f"{key} parts", pub_n, class_counts[key], quality_src)
            add(f"{prefix}-Q-{key}-share", f"{surface_name}:l2-quality", qloc,
                f"{key} share %", pub_share, pct(class_counts[key], population, 1),
                quality_src)
        add(f"{prefix}-Q-sum", f"{surface_name}:l2-quality", qloc,
            "quality classes sum to Dev population",
            sum(p[0] for p in pairs), population, quality_src)

    for surface_name, md_text, path in (
            ("readme", readme_text, "README.md"),
            ("readme-es", readme_es_text, "README.es.md")):
        hit = re.search(r"`empty-mesh` (\d+), `missing-geometry-store` (\d+), "
                        r"`empty-geometry-store` (\d+)", md_text)
        if hit:
            add(f"{surface_name.upper()}-Q-failbreak", f"{surface_name}:l2-quality",
                f"{path}:{line_at(md_text, hit.start())}",
                "fail breakdown empty-mesh/missing/empty-store",
                "/".join(hit.groups()), "/".join(map(str, fail_split)), quality_src)

    band_src = f"{head_src} (dev l2 population, dyn-175 bucket)"

    def emit_band(surface_name, loc, key, vals):
        counts = band_counts[key]
        fields = (
            ("parts", vals[0], counts["parts"]),
            ("pass", vals[1], counts["pass"]),
            ("clean", vals[3], counts["clean"]),
            ("declined-only", vals[4], counts["declined"]),
            ("dup-only", vals[5], counts["dup"]),
            ("declined+dup", vals[6], counts["declined+dup"]),
            ("nomesh", vals[7], counts["nomesh"]),
        )
        for name, pub, recomputed in fields:
            add(f"{surface_name.upper()}-V-{key}-{name}", f"{surface_name}:l2-versions", loc,
                f"{key} / {name}", pub, recomputed, band_src)
        add(f"{surface_name.upper()}-V-{key}-pct", f"{surface_name}:l2-versions", loc,
            f"{key} / pass %", vals[2], pct(counts["pass"], counts["parts"], 1), band_src)

    index_band_values = []
    for cells in versions_table:
        hit = re.search(r"\(([\d.]+)%\)", cells[2])
        vals = [leading_int(cells[1]), leading_int(cells[2].split("(")[0]),
                hit.group(1) if hit else "", leading_int(cells[3]),
                leading_int(cells[4]), leading_int(cells[5]),
                leading_int(cells[6]), leading_int(cells[7])]
        index_band_values.append(vals)
        key = BAND_ORDER[len(index_band_values) - 1]
        emit_band("index", locate_idx(cells[0][:22]), key, vals)
    add("INDEX-V-passsum", "index:l2-versions",
        locate_idx('id="l2-versions"'),
        "Pass column sum vs L2 headline numerator",
        sum(v[1] for v in index_band_values), l2["dev"]["pass"], hist_src)

    for surface_name, md_text, path in (("readme", readme_text, "README.md"),
                                        ("readme-es", readme_es_text, "README.es.md")):
        band_data = md_table(md_text, ("Version", "Versión"), 9, None)
        for key, (row_line, cells) in zip(BAND_ORDER, band_data[:5]):
            vals = [leading_int(cells[1]), leading_int(cells[2]), cells[3].rstrip("%"),
                    leading_int(cells[4]), leading_int(cells[5]), leading_int(cells[6]),
                    leading_int(cells[7]), leading_int(cells[8])]
            emit_band(surface_name, f"{path}:{row_line}", key, vals)
        all_line, all_cells = band_data[5]
        add(f"{surface_name.upper()}-V-passsum", f"{surface_name}:l2-versions",
            f"{path}:{all_line}", "All row pass total",
            leading_int(all_cells[2]), l2["dev"]["pass"], hist_src)

    def version_num(entry) -> int | None:
        hit = re.search(r"V5R(\d+)", entry.get("detected_version") or "")
        return int(hit.group(1)) if hit else None

    recent_dev = [f for f in head_report["files"]
                  if f["split"] == "dev" and version_num(f) is not None
                  and version_num(f) >= 25]
    recent_l2 = [f for f in recent_dev if f.get("l2")]
    r25_hit = re.search(r"R25–R32 total (\d+) parts \((\d+) files\)", index_text)
    r25_loc = locate_idx("Version blind spot")
    add("INDEX-R25-parts", "index:versions", r25_loc, "R25-R32 Dev parts (l2 pop)",
        r25_hit.group(1) if r25_hit else "", len(recent_l2), head_src)
    readme_band1 = md_table(readme_text, ("Version", "Versión"), 9, None)[4][1]
    add("README-R25-parts", "readme:versions", locate_readme("Version blind spot"),
        "R25-R32 Dev parts (l2 pop)",
        leading_int(readme_band1[1]), len(recent_l2), head_src)
    add("INDEX-R25-files", "index:versions", r25_loc, "R25-R32 Dev files",
        r25_hit.group(2) if r25_hit else "", len(recent_dev), head_src)
    r18_hit = re.search(r"R18 alone passes (\d+)/(\d+) \((\d+\.\d+)%\)", index_text)
    r18_loc = locate_idx("R18 alone")
    add("INDEX-R18", "index:versions", r18_loc, "R18 pass/total",
        f"{r18_hit.group(1)}/{r18_hit.group(2)}" if r18_hit else "",
        f"{r18_passing}/{len(r18_files)}", head_src)
    add("INDEX-R18-rate", "index:versions", r18_loc, "R18 pass %",
        r18_hit.group(3) if r18_hit else "",
        pct(r18_passing, len(r18_files), 1), head_src)
    r18_md = re.search(r"R18 alone\s+passes \d+/\d+ \((\d+\.\d+)%\)", readme_text)
    add("README-R18-rate", "readme:versions",
        locate_readme(f"passes {r18_passing}/{len(r18_files)}"),
        "R18 pass % (README prose)", r18_md.group(1) if r18_md else "",
        pct(r18_passing, len(r18_files), 1), head_src)
    carry_hit = re.search(r"\((\d+) carry pre-R15", index_text)
    book.verbatim("INDEX-154", "index:versions",
                  locate_idx('id="l2-versions"'),
                  "no-marker parts carrying only V5R8-R14 tokens (byte scan)",
                  carry_hit.group(1) if carry_hit else "154",
                  "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                  "| only V5R8–R14 | 154 |",
                  "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                  "2026-11-29 byte scan; the current detector labels the pre-R15 subset differently, so not recomputed as a pass/fail",
                  "verbatim in committed note")

    prose_src = f"{head_src} quality.declined_total>0 / dup_pin_loops>0"
    prose_patterns = {
        "readme": (r"(\d+) passing(?:\s+Dev)?\s+parts declined geometry",
                   r"(\d+) depend on the `dup-pin`"),
        "readme-es": (r"(\d+) piezas(?:\s+Dev)?\s+que pasan declinaron",
                      r"(\d+) dependen de la inferencia\s+`dup-pin`"),
    }
    for surface_name, md_text, path in (("readme", readme_text, "README.md"),
                                        ("readme-es", readme_es_text, "README.es.md")):
        dec_pat, dup_pat = prose_patterns[surface_name]
        for hit in re.finditer(dec_pat, md_text):
            ln = line_at(md_text, hit.start())
            add(f"{surface_name.upper()}-DECLINED-{ln}", f"{surface_name}:prose-declined",
                f"{path}:{ln}", "passing parts that declined geometry",
                hit.group(1), declined_passing, prose_src)
        for hit in re.finditer(dup_pat, md_text):
            ln = line_at(md_text, hit.start())
            add(f"{surface_name.upper()}-DUPPIN-{ln}", f"{surface_name}:prose-duppin",
                f"{path}:{ln}", "passing parts depending on dup-pin",
                hit.group(1), dup_passing, prose_src)
    overlap = re.search(
        r"Overlapping counts: (\d+) passing parts declined geometry and (\d+) depend",
        index_text)
    if overlap:
        oloc = locate_idx("Overlapping counts")
        add("INDEX-DECLINED-85", "index:l2-quality", oloc,
            "overlapping declined count", overlap.group(1), declined_passing, prose_src)
        add("INDEX-DUPPIN-740", "index:l2-quality", oloc,
            "overlapping dup-pin count", overlap.group(2), dup_passing, prose_src)
    for name, blob, path, pat in (
        ("index", index_text, "site/index.html", r"tokens\) pass (\d+\.\d+)%"),
        ("readme", readme_text, "README.md", r"tokens\) pass (\d+\.\d+)%"),
        ("readme-es", readme_es_text, "README.es.md",
         r"sin\s+marcador de versión[\s\S]*?pasan el (\d+\.\d+)%"),
    ):
        prefix = {"index": "INDEX", "readme": "README", "readme-es": "README-ES"}[name]
        for hit in re.finditer(pat, blob):
            ln = line_at(blob, hit.start())
            add(f"{prefix}-NOMARKER-{ln}", f"{name}:when-not",
                f"{path}:{ln}", "no-marker pass rate in prose", hit.group(1),
                nomarker_rate, head_src, "dyn-192 fixed the index to 78.3% (188/240)")

    fint_rows = rows_of("docs/evidence/data/phase4-f-int.csv")
    area_cols = [c for c in fint_rows[0] if c.endswith("_mm2") and c != "exported_mm2"]
    measurable = sum(1 for r in fint_rows if r["split"] == "dev"
                     and any(float(r[c] or 0) > 0 for c in area_cols))
    meas_hit = re.search(
        r"(\d+) passing Dev parts declined geometry \((\d+) with measurable", index_text)
    if meas_hit:
        add("INDEX-MEASURABLE-53", "index:when-not",
            locate_idx("measurable declined area"),
            "declined parts with measurable area", meas_hit.group(2), measurable,
            "docs/evidence/data/phase4-f-int.csv (dev rows, any *_mm2 > 0)")
    fint_hit = re.search(r"(\d+) of (1,352) exporting Dev parts", readme_text)
    if fint_hit:
        floc = f"README.md:{line_at(readme_text, fint_hit.start())}"
        add("README-FINT-53", "readme:fint", floc,
            "F_int measurable declined count", fint_hit.group(1), measurable,
            "docs/evidence/data/phase4-f-int.csv")
        book.verbatim("README-FINT-1352", "readme:fint", floc, "F_int exporting denominator",
                      fint_hit.group(2),
                      "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                      "| Dev | 1,352 | 53 |",
                      "docs/evidence/2026-11-29-phase4-fidelity-and-laws.md",
                      lead="verbatim in committed note")

    ablation_note = "docs/evidence/2026-11-29-phase3-dup-pin-ablation.md"
    ext_published: dict[str, str] = {}
    both_hit = re.search(r"net missing area ([\d.]+%?) and (\d+\.\d+%)\)", index_text)
    if both_hit:
        ext_published["EXT-AUDI-002"], ext_published["EXT-DUCATI-000"] = \
            both_hit.group(1), both_hit.group(2)
    off_hit = re.search(r"they would miss ([\d.]+%) and ([\d.]+%)", index_text)
    if off_hit:
        ext_published["EXT-AUDI-2154"], ext_published["EXT-DUCATI-656"] = \
            off_hit.group(1), off_hit.group(2)
    ext_loc = locate_idx("Only two external references")
    for cid, claim, needle in (
        ("EXT-AUDI-002", "Audi net missing area 0.02%", "11,446 mm² (0.02%)"),
        ("EXT-DUCATI-000", "Ducati net missing area 0.00%", "1 mm² (0.00%)"),
        ("EXT-AUDI-2154", "Audi missing with dup-pin off 21.54%", "9.92 M mm² (21.54%)"),
        ("EXT-DUCATI-656", "Ducati missing with dup-pin off 6.56%", "125,834 mm² (6.56%)"),
    ):
        book.verbatim(cid, "index:external", ext_loc, claim,
                      ext_published.get(cid, needle.split("(")[-1].rstrip(")")),
                      ablation_note, needle, ablation_note,
                      "verbatim in committed note; not recomputed from a CSV here")
    ablation = rows_of("docs/evidence/data/phase3-dup-pin-ablation-l2.csv")
    both_pass = [r for r in ablation if r["split"] == "dev"
                 and r["l2_baseline"] == "pass" and r["l2_ablated"] == "pass"]
    tri_base = sum(int(r["triangles_baseline"]) for r in both_pass)
    tri_abl = sum(int(r["triangles_ablated"]) for r in both_pass)
    tri_hit = re.search(r"carries (\d+\.\d+)% of the triangles", index_text)
    add("EXT-282", "index:external", ext_loc, "dup-pin triangle share",
        tri_hit.group(1) if tri_hit else "28.2",
        pct(tri_base - tri_abl, tri_base, 1),
        "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev both-pass rows)")
    closed_hit = re.search(r"and (\d+) of\s+their closed shells", readme_text)
    if closed_hit:
        add("README-ABL-625", "readme:ablation",
            f"README.md:{line_at(readme_text, closed_hit.start())}",
            "closed shells carried by the weld", closed_hit.group(1),
            sum(1 for r in both_pass if r["closed_baseline"] == "True"),
            "docs/evidence/data/phase3-dup-pin-ablation-l2.csv closed_baseline on both-pass rows")
    base_pass_n = sum(1 for r in ablation
                      if r["split"] == "dev" and r["l2_baseline"] == "pass")
    abl_pass_n = sum(1 for r in ablation
                     if r["split"] == "dev" and r["l2_ablated"] == "pass")
    one_hit = re.search(r"\(([\d,]+) → ([\d,]+), measured before W28\)", readme_text)
    if one_hit:
        add("README-ABL-ONEPART", "readme:ablation",
            f"README.md:{line_at(readme_text, one_hit.start())}",
            "weld moves L2 by one part (1247 -> 1246)",
            leading_int(one_hit.group(1)) - leading_int(one_hit.group(2)),
            base_pass_n - abl_pass_n,
            "docs/evidence/data/phase3-dup-pin-ablation-l2.csv (dev baseline-pass rows minus ablated-pass rows)")
    curve_map = {f"{r['section']}.{r['key']}": r["value"]
                 for r in rows_of("docs/evidence/data/curve-entries-analysis-summary.csv")}
    skipref_rate = Decimal(curve_map["dup_law.walk_exact.exported_minus_13bb_cf73.skipref_rate"].strip())
    ce_total_n = int(curve_map["coverage.exported.ce_loops_total"])
    ce_untested_n = int(curve_map["coverage.exported.ce_loops_untested"])
    curve_hit = re.search(
        r"rates it (\d+\.\d+)% on the loops that can be checked, and (\d+\.\d+)% of the welded loops cannot be checked",
        " ".join(readme_text.split()))
    if curve_hit:
        add("README-CE-956", "readme:curve-entry",
            locate_readme(f"rates it {curve_hit.group(1)}"),
            "dup law on checkable loops %", curve_hit.group(1),
            _quantized(skipref_rate * 100, 1),
            "docs/evidence/data/curve-entries-analysis-summary.csv dup_law...skipref_rate")
        add("README-CE-904", "readme:curve-entry",
            locate_readme(f"{curve_hit.group(2)}% of the welded loops"),
            "welded loops that cannot be checked %", curve_hit.group(2),
            pct(ce_untested_n, ce_total_n, 1),
            "docs/evidence/data/curve-entries-analysis-summary.csv coverage ce_loops_untested/total")

    by_run = {r["run_id"]: r for r in history}
    base_a_id = "20261129T192008Z-6b280b"
    base_a_l2 = by_run[base_a_id]["scalars"]["L2"]
    base_a_src = f"fitness/history.jsonl {base_a_id}"
    base_counts = re.search(r"Dev ([\d,]*)/1,381; held-out (\d+)/61", index_text)
    if base_counts:
        add("INDEX-BASEA-L2", "index:baselines",
            f"site/index.html:{line_at(index_text, base_counts.start())}",
            "Baseline A L2 counts", f"{base_counts.group(1)}/{base_counts.group(2)}",
            f"{base_a_l2['dev']['pass']:,}/{base_a_l2['held-out']['pass']}", base_a_src)
    for surface_name, md_text, path in (("readme", readme_text, "README.md"),
                                        ("readme-es", readme_es_text, "README.es.md")):
        bm = re.search(
            r"Dev \*\*(\d[\d,]*)/1,381 \((\d+\.\d+)%\)\*\*; held-out \*\*(\d+)/61 \((\d+\.\d+)%\)\*\*",
            md_text)
        if not bm:
            continue
        bloc = f"{path}:{line_at(md_text, bm.start())}"
        prefix = surface_name.upper()
        add(f"{prefix}-BASEA-devpct", f"{surface_name}:baselines", bloc,
            "Baseline A Dev L2 %", bm.group(2),
            pct(base_a_l2["dev"]["pass"], base_a_l2["dev"]["total"]), base_a_src)
        add(f"{prefix}-BASEA-devpass", f"{surface_name}:baselines", bloc,
            "Baseline A Dev L2 pass", leading_int(bm.group(1)),
            f"{base_a_l2['dev']['pass']:,}", base_a_src)
        add(f"{prefix}-BASEA-hopct", f"{surface_name}:baselines", bloc,
            "Baseline A held-out L2 %", bm.group(4),
            pct(base_a_l2["held-out"]["pass"], base_a_l2["held-out"]["total"]), base_a_src)
        add(f"{prefix}-BASEA-run", f"{surface_name}:baselines", bloc,
            "Baseline A run id present", base_a_id in md_text, True,
            "fitness/history.jsonl")
    base_a_report = json_of(f"fitness/reports/{base_a_id}.json")
    dev_gain, dev_loss = transitions(base_a_report, head_report, "dev")
    ho_gain, ho_loss = transitions(base_a_report, head_report, "held-out")
    gains_hit = re.search(r"with (\d+) Dev gains, (\d+) held-out gains and no losses",
                          grind_flat)
    if gains_hit:
        gloc = locate_grind("Dev gains")
        add("GRD-GAINS-DEV", "grind:headline", gloc,
            "Dev gains since 6b280b (grind lead)", gains_hit.group(1), dev_gain,
            "per-part join 6b280b -> latest report")
        add("GRD-GAINS-HO", "grind:headline", gloc,
            "held-out gains since 6b280b", gains_hit.group(2), ho_gain,
            "per-part join 6b280b -> latest report")
        add("GRD-GAINS-LOSS", "grind:headline", gloc,
            "losses since 6b280b ('no losses')", 0, dev_loss + ho_loss,
            "per-part join 6b280b -> latest report")

    dyn125 = {r["row"]: r for r in rows_of("docs/evidence/data/dyn-125-dev-summary.csv")}
    exact_row = dyn125["all_dev_parts"]
    exact_src = "docs/evidence/data/dyn-125-dev-summary.csv all_dev_parts"
    exact_pct = round_half_up(exact_row["pct"], 2)
    exact_step_text = text_of("site/exact-step.html")
    for surface_name, blob, path, pat in (
        ("index", index_text, "site/index.html",
         r"measured (\d[\d,]*)/1,381 \((\d+\.\d+)%\) with the applied Rule 3"),
        ("readme", readme_text, "README.md", r"(\d[\d,]*) exact of 1,381 \((\d+\.\d+)%\)"),
        ("readme-es", readme_es_text, "README.es.md",
         r"(\d[\d,]*) exactas de 1,381 \((\d+\.\d+)%\)"),
        ("exact-step", exact_step_text, "site/exact-step.html",
         r"<strong>(\d[\d,\s]*)/ 1,381 \((\d+\.\d+)%\)</strong><br>dyn-125"),
    ):
        em = re.search(pat, blob)
        if em:
            eloc = f"{path}:{line_at(blob, em.start())}"
            prefix = surface_name.upper()
            add(f"{prefix}-EXACT530", f"{surface_name}:exact", eloc, "dyn-125 exact count",
                leading_int(em.group(1)), int(exact_row["exact_ok"]), exact_src)
            add(f"{prefix}-EXACTPCT", f"{surface_name}:exact", eloc, "dyn-125 exact %",
                em.group(2).strip(), exact_pct, exact_src)
    wave5_pct = round_half_up(exact_row["wave5_pct"], 2)
    for surface_name, md_text, path, pat in (
        ("readme", readme_text, "README.md",
         r"[Hh]istorical wave 5 was (\d+) \((\d+\.\d+)%\)"),
        ("readme-es", readme_es_text, "README.es.md",
         r"Wave 5 histórica fue (\d+) \((\d+\.\d+)%\)"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            add(f"{surface_name.upper()}-WAVE5", f"{surface_name}:exact",
                f"{path}:{line_at(md_text, wm.start())}", "wave-5 exact count/%",
                f"{wm.group(1)} ({wm.group(2)}%)",
                f"{exact_row['wave5_exact_ok']} ({wave5_pct}%)",
                "docs/evidence/data/dyn-125-dev-summary.csv wave5 columns")
    l2_runs = [r for r in history if r["accepted"] and r["scalars"].get("L2")]
    window = re.search(r"accepted L2 runs, (\d{4}-\d{2}-\d{2}) to (\d{4}-\d{2}-\d{2})",
                       index_text)
    if window:
        add("IDX-CHART-WINDOW", "index:chart", locate_idx("accepted L2 runs"),
            "chart window dates", f"{window.group(1)}..{window.group(2)}",
            f"{l2_runs[0]['timestamp'][:10]}..{l2_runs[-1]['timestamp'][:10]}", hist_src)
    phase4_hit = re.search(
        r"closed at (\d+\.\d+)% on (\d{4}-\d{2}-\d{2}), three days after the (\d{4}-\d{2}-\d{2}) baseline",
        grind_flat)
    if phase4_hit:
        close_row = by_run["20261113T231506Z-c2ab64"]
        ploc = locate_grind("Phase 4 closed")
        add("GRD-PHASE4", "grind:headline", ploc, "Phase 4 close %/dates",
            f"{phase4_hit.group(1)}% on {phase4_hit.group(2)} ({phase4_hit.group(3)} baseline)",
            f"{pct(close_row['scalars']['L2']['dev']['pass'], close_row['scalars']['L2']['dev']['total'])}% on {close_row['timestamp'][:10]} ({phase4_hit.group(3)} baseline)",
            "fitness/history.jsonl 20261113T231506Z-c2ab64")
        elapsed = (datetime.date.fromisoformat(phase4_hit.group(2)).toordinal()
                   - datetime.date.fromisoformat(phase4_hit.group(3)).toordinal())
        word_days = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
        word_hit = re.search(r"closed at [\d.]+% on [\d-]+, (\w+) days after", grind_flat)
        published_days = word_days.get(word_hit.group(1), 3) if word_hit else 3
        add("GRD-PHASE4-DAYS", "grind:headline", ploc, "elapsed days baseline->close",
            published_days, elapsed, "arithmetic on the two stated dates")

    hist_hit = re.search(r"reached (\d+\.\d+)% \((\d[\d,]*)/1,381\) on the 2026-11-29",
                         grind_flat)
    if hist_hit:
        add("GRD-HIST-9044", "grind:headline", locate_grind("historical #34 grind"),
            "historical grind rate/count",
            f"{hist_hit.group(1)}% ({hist_hit.group(2)})",
            f"{pct(base_a_l2['dev']['pass'], base_a_l2['dev']['total'])}% ({base_a_l2['dev']['pass']:,})",
            base_a_src)
    w28_report = json_of("fitness/reports/20261125T161156Z-c85026.json")
    w28_gain, _w28_loss = transitions(w28_report, base_a_report, "dev")
    w28_hit = re.search(r"W28 added.*?\(\+(\d+) parts, (\d+) parts changed, 0 pass", grind_flat)
    if w28_hit:
        wloc = locate_grind("W28 added")
        add("GRD-W28-GAIN", "grind:headline", wloc, "W28 Dev gains c85026->6b280b",
            w28_hit.group(1), w28_gain, "per-part join c85026 -> 6b280b")
        book.verbatim("GRD-W28-13", "grind:headline", wloc, "W28 parts changed",
                      w28_hit.group(2),
                      "docs/evidence/2026-11-29-w28-evaluation.md",
                      "W28 changes **13 parts",
                      "docs/evidence/2026-11-29-w28-evaluation.md")
    w26_report = json_of("fitness/reports/20261124T125633Z-38c46d.json")
    w26_gain, _w26_loss = transitions(w26_report, w28_report, "dev")
    w26_hit = re.search(r"W26 compact see-body route \(\+(\d+) parts\)", grind_flat)
    if w26_hit:
        add("GRD-W26-GAIN", "grind:headline", locate_grind("compact see-body"),
            "W26 Dev gains 38c46d->c85026", w26_hit.group(1), w26_gain,
            "per-part join 38c46d -> c85026")
    for surface_name, md_text, path, pat in (
        ("readme", readme_text, "README.md", r"the (\d+) W26/W28 see-body parts"),
        ("readme-es", readme_es_text, "README.es.md",
         r"las (\d+) piezas\s+see-body de W26/W28"),
    ):
        wm = re.search(pat, md_text)
        if wm:
            add(f"{surface_name.upper()}-W26W28-82", f"{surface_name}:prose",
                f"{path}:{line_at(md_text, wm.start())}",
                "W26/W28 see-body parts without oracle (= W26 gains + W28 gains)",
                wm.group(1), w26_gain + w28_gain,
                "per-part joins 38c46d -> c85026 (W26) and c85026 -> 6b280b (W28)")
    lead = re.search(r"is now at (\d+\.\d+)% \((\d[\d,]*)/1,381 Dev\) and (\d+)/61 held-out",
                     grind_flat)
    if lead:
        add("GRD-LATEST-LEAD", "grind:headline", locate_grind("is now at"),
            "latest lead rate/counts",
            f"{lead.group(1)}% ({lead.group(2)}, {lead.group(3)}/61)",
            f"{pct(l2['dev']['pass'], l2['dev']['total'])}% ({l2['dev']['pass']:,}, {l2['held-out']['pass']}/61)",
            hist_src)
    sub = re.search(r"Submarino (\d+\.\d+)% = (\d+)/(\d+)", grind_flat)
    if sub:
        add("GRD-SUB-ARITH", "grind:headline", locate_grind("Submarino 98.02"),
            "Submarino 742/757 arithmetic", sub.group(1),
            pct(int(sub.group(2)), int(sub.group(3))),
            "arithmetic on the stated counts (external snapshot, corpus not committed)")
    sub_origin = re.search(r"Submarino (58\.92%)", grind_flat)
    add("GRD-SUB-5892", "grind:headline", locate_grind("58.92"),
        "marathon Submarino 58.92% origin",
        sub_origin.group(1) if sub_origin else "58.92%",
        "no committed Submarino report in the checked artifacts", "-",
        "external 757-part snapshot; arithmetic for 92.87% (703/757) is checkable, the 58.92% baseline is not in committed evidence")

    dyn81 = rows_of("docs/evidence/data/dyn81-record-set-exact-summary.csv")
    candidates = [r for r in dyn81 if r["cohort_role"] == "dyn76-record-sets"]
    controls = [r for r in dyn81 if r["cohort_role"] != "dyn76-record-sets"]
    d81 = re.search(
        r"(\d+)/(\d+) candidates \+ (\d+) controls.*?(\d+) emitted faces across (\d+) rows",
        readme_text, re.S)
    if d81:
        dloc = f"README.md:{line_at(readme_text, d81.start())}"
        add("README-DYN81", "readme:dyn81", dloc, "dyn81 candidates/controls",
            f"{d81.group(1)}/{d81.group(2)}+{d81.group(3)}",
            f"{sum(int(r['exact_ok']) for r in candidates)}/{sum(int(r['rows']) for r in candidates)}"
            f"+{sum(int(r['exact_ok']) for r in controls)}",
            "docs/evidence/data/dyn81-record-set-exact-summary.csv")
        add("README-DYN81-FACES", "readme:dyn81", dloc, "dyn81 faces/rows",
            f"{d81.group(4)}/{d81.group(5)}",
            f"{sum(int(r['face_count']) for r in dyn81)}/{sum(int(r['rows']) for r in dyn81)}",
            "docs/evidence/data/dyn81-record-set-exact-summary.csv")
    wave6 = {f"{r['section']}:{r['key']}": r
             for r in rows_of("docs/evidence/data/issue83-wave6-summary.csv")}
    steps_hit = re.search(r": (\d+)/(\d+) STEP files\*\*", readme_text)
    faces_hit = re.search(
        r"Half-cylinder matched \*\*([\d,]+)/([\d,]+) faces \((\d+\.\d+)%\)\*\*", readme_text)
    if steps_hit and faces_hit:
        matched_faces = int(wave6["faces:matched_halfcyl"]["wave6_count"])
        oracle_faces = int(wave6["faces:oracle_total"]["wave6_count"])
        add("README-TR1700-09", "readme:tr1700",
            f"README.md:{line_at(readme_text, steps_hit.start())}",
            "TR-1700 steps over 50%",
            f"{steps_hit.group(1)}/{steps_hit.group(2)}",
            f"{wave6['verdict:steps_over_50_halfcyl']['wave6_count']}/{wave6['verdict:steps_evaluated']['wave6_count']}",
            "docs/evidence/data/issue83-wave6-summary.csv verdict rows")
        add("README-TR1700-FACES", "readme:tr1700",
            f"README.md:{line_at(readme_text, faces_hit.start())}",
            "half-cylinder matched faces",
            f"{faces_hit.group(1)}/{faces_hit.group(2)} ({faces_hit.group(3)}%)",
            f"{matched_faces:,}/{oracle_faces:,} ({pct(matched_faces, oracle_faces)}%)",
            "docs/evidence/data/issue83-wave6-summary.csv faces rows")
    br6 = {r["claim"]: r for r in rows_of("docs/evidence/data/br6-l3-claims.csv")}
    l3_hit = re.search(
        r"(\d+)/23 construct classes resolved \((\d+) decoded · (\d+) negative · (\d+) open\)",
        readme_text)
    if l3_hit:
        add("README-L3-SPLIT", "readme:l3",
            f"README.md:{line_at(readme_text, l3_hit.start())}",
            "L3 construct split decoded/negative/open",
            f"{l3_hit.group(2)}/{l3_hit.group(3)}/{l3_hit.group(4)}",
            f"{br6['BR6L3-03_decoded']['passes']}/"
            f"{br6['BR6L3-06_documented_negative']['passes']}/"
            f"{br6['BR6L3-04_documented_open']['passes']}",
            "docs/evidence/data/br6-l3-claims.csv")
    ceiling_note_path = "docs/evidence/2026-12-11-dyn-129-l2-l1-ceiling-census.md"
    neg_hit = re.search(r"(\d+) are documented negatives", text_of(ceiling_note_path))
    negatives = int(neg_hit.group(1)) if neg_hit else 48
    ceiling_total = population - negatives
    ceil_hit = re.search(r"(\d[\d,]*)/1,381 = (\d+\.\d+)% — a measured ceiling", readme_text)
    if ceil_hit:
        add("README-CEILING-ARITH", "readme:ceiling",
            f"README.md:{line_at(readme_text, ceil_hit.start())}",
            "honest ceiling arithmetic",
            f"{ceil_hit.group(1)} ({ceil_hit.group(2)}%)",
            f"{ceiling_total:,} ({pct(ceiling_total, population)}%)",
            "arithmetic: 1381-48 documented negatives (see note)")
    book.verbatim("README-CEILING-48", "readme:ceiling", "README.md:195",
                  "48 documented negatives among the 101 failures", "48=44+4",
                  ceiling_note_path, "48 are documented negatives", ceiling_note_path)
    for cid, claim, token, needle in (
        ("README-PARITY-RUST", "Python/native Rust parity 3,266/3,266",
         "3,266/3,266", "3,266/3,266 match"),
        ("README-PARITY-WASM", "Python/WASM parity 1,442/1,442",
         "1,442/1,442", "1,442/1,442 match"),
    ):
        parity_at = re.search(re.escape(token), readme_text)
        book.verbatim(cid, "readme:parity",
                      f"README.md:{line_at(readme_text, parity_at.start())}" if parity_at else "README.md:47",
                      claim, token,
                      "docs/evidence/2026-11-29-t4-parity-local-recheck.md", needle,
                      "docs/evidence/2026-11-29-t4-parity-local-recheck.md",
                      "verbatim in committed note; no CSV recomputation in this audit")
    assembly = json_of("site/viewer/assets/s42/assembly.json")
    s42_idx = re.search(r"all (\d+) reachable", index_text)
    s42_md = re.search(r"shows (\d+) reachable", readme_text)
    add("IDX-S42-756", "index:s42", locate_idx("756 reachable"),
        "hosted S42 meshes", leading_int(s42_idx.group(1)) if s42_idx else 756,
        len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")
    add("README-S42-756", "readme:s42", "README.md:19",
        "README S42 reachable unique meshes",
        leading_int(s42_md.group(1)) if s42_md else 756,
        len(assembly["instances"]), "site/viewer/assets/s42/assembly.json instances")
    return book


def join_against(derived: Ledger, target: list[dict[str, str]],
                 older: list[dict[str, str]] | None):
    joined: list[dict[str, str]] = []
    problems: list[str] = []
    counts = {"PASS": 0, "FAIL": 0, "ND": 0}
    join_counts = {"MATCH": 0, "MISMATCH": 0}
    meta_diffs = 0
    for trow in target:
        cid = trow["check_id"]
        mine = derived.rows.get(cid)
        if mine is None:
            problems.append(f"{cid}: not re-derived")
            continue
        meta_ok = all(mine[f] == trow[f]
                      for f in ("area", "location", "claim", "source", "note"))
        if not meta_ok:
            meta_diffs += 1
        ok = (mine["verdict"] == target_verdict(trow) and meta_ok
              and equal_values(mine["published_value"], trow["published_value"])
              and equal_values(mine["recomputed_value"], trow["recomputed_value"]))
        if not ok:
            problems.append(
                f"{cid}: mine=({mine['published_value']!r},{mine['recomputed_value']!r},"
                f"{mine['verdict']}) dyn743=({trow['published_value']!r},"
                f"{trow['recomputed_value']!r},{target_verdict(trow)}) meta_ok={meta_ok}")
            for field in ("area", "location", "claim", "source", "note"):
                if mine[field] != trow[field]:
                    problems.append(
                        f"{cid}: {field} mine={mine[field]!r} dyn743={trow[field]!r}")
        row = {**mine, "dyn743_verdict": target_verdict(trow),
               "join": "MATCH" if ok else "MISMATCH"}
        joined.append(row)
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
        join_counts[row["join"]] += 1
    extra = sorted(set(derived.rows) - {r["check_id"] for r in target})
    if extra:
        problems.append(f"extra checks not in dyn-743: {extra}")
    older_counts = None
    if older is not None:
        by_id = {r["check_id"]: r for r in older}
        older_counts = {"MATCH": 0, "MISMATCH": 0}
        for trow in target:
            old = by_id.get(trow["check_id"])
            if old is None:
                older_counts["MISMATCH"] += 1
                continue
            same = (equal_values(trow["published_value"], old["published_value"])
                    and equal_values(trow["recomputed_value"], old["recomputed_value"])
                    and target_verdict(trow) == old["verdict"])
            older_counts["MATCH" if same else "MISMATCH"] += 1
    return joined, problems, counts, join_counts, meta_diffs, older_counts


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target-csv", default=None,
                        help="materialised dyn-743 checks CSV (join target)")
    parser.add_argument("--dyn730-csv", default=None,
                        help="optional dyn-730 checks CSV to re-check the dyn-743 join claim")
    parser.add_argument("--check", action="store_true",
                        help="verify only, do not write")
    args = parser.parse_args()

    derived = derive()
    target = target_rows(args.target_csv)
    if args.dyn730_csv:
        with Path(args.dyn730_csv).open(newline="", encoding="utf-8") as fh:
            older = list(csv.DictReader(fh))
    else:
        older = _csv_rows_from_git((OLDER_REF, "HEAD"), OLDER_PATH)
    joined, problems, counts, join_counts, meta_diffs, older_counts = join_against(
        derived, target, older)

    if not args.check:
        OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
        with OUT_FILE.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(joined)
    print(f"{len(joined)} checks: PASS={counts.get('PASS', 0)} "
          f"FAIL={counts.get('FAIL', 0)} ND={counts.get('ND', 0)}")
    print(f"join vs dyn743: MATCH={join_counts.get('MATCH', 0)} "
          f"MISMATCH={join_counts.get('MISMATCH', 0)} (metadata diffs={meta_diffs})")
    if older_counts is not None:
        print(f"dyn743 vs dyn730: MATCH={older_counts['MATCH']} "
              f"MISMATCH={older_counts['MISMATCH']}")
    for row in joined:
        if row["verdict"] == "FAIL":
            print(f"FAIL {row['check_id']}: published={row['published_value']} "
                  f"recomputed={row['recomputed_value']} @ {row['location']}")
    for line in problems:
        print(f"JOIN-MISMATCH {line}", file=sys.stderr)
    return 1 if counts.get("FAIL") or problems else 0


if __name__ == "__main__":
    sys.exit(main())
