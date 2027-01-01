"""The public site's fitness quotes, pinned to the committed rows.

The landing (``site/index.html``) and the results page (``site/results.html``)
print their headline figures in ``<span data-fig="...">`` cells: each cell
carries the committed value as text, so the pages read right without
JavaScript, and ``site/figures.js`` rewrites it live from the published
history (``site/fitness.js``). The rest is hand-written, so it drifts
silently: the old held-out tile kept ``90.16% / 55 of 61`` for the whole
stage-15 landing even though run ``20261113T231506Z-c2ab64`` moved the
scalar to ``56/61``.

These pins read every displayed L1/L2/L3 figure from the last accepted row
of ``fitness/history.jsonl`` (and baseline B from its own series), the
committed sources the rest of the ladder already trusts, and fail the gate
when a new accepted row is not mirrored on the site. L3 is construct
coverage, never a fitness percentage, and it is printed as its
decoded/negative/open split (never "N/N resolved"). The progress chart's
legend keeps the original 80% target and the 74.80% Phase 4 re-adjustment;
the current rate is never called a target or a bar.
Corpus-free by construction: the history and the pages are both committed
artifacts.

Formatting follows the pages' own convention: percentages to two
decimals, counts with thousands separators.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from catpart.fitness.history import load_last_accepted_row

REPO_ROOT = Path(__file__).resolve().parents[1]
HISTORY_PATH = REPO_ROOT / "fitness" / "history.jsonl"
INDEX_PATH = REPO_ROOT / "site" / "index.html"
RESULTS_PATH = REPO_ROOT / "site" / "results.html"
GRIND_PATH = REPO_ROOT / "site" / "grind.html"
FIGURES_PATH = REPO_ROOT / "site" / "figures.js"
#: Every page that prints ``data-fig`` cells, both languages.
FIG_PAGES = (
    INDEX_PATH,
    RESULTS_PATH,
    GRIND_PATH,
    REPO_ROOT / "site" / "es" / "index.html",
    REPO_ROOT / "site" / "es" / "results.html",
)
PUBLISH_PATH = REPO_ROOT / "scripts" / "publish_fitness.py"

#: One live figure cell: ``<span data-fig="l2.pct">92.69</span>``.
_FIG = re.compile(r'<span data-fig="(?P<key>[a-z0-9]+\.[a-z]+)">(?P<value>[^<]*)</span>')

#: The Phase 4 acceptance bar as the ROADMAP wrote it before the
#: pre-authorized revision (``docs/ROADMAP.md``, Phase 4 acceptance).
L2_ORIGINAL_BAR = 80

#: The bar the Phase 4 close re-adjusted to (2026-11-13, run
#: ``20261113T231506Z-c2ab64``; ``docs/evidence/2026-11-13-phase4-close.md``).
#: The current L2 rate is NOT a bar: the 2026-11-29 honesty audit found the
#: site printing "bar re-adjusted 90.30%", which these pins now forbid.
L2_READJUSTED_BAR = "74.80"
L2_READJUSTED_DATE = "2026-11-13"

def pct(rate: float) -> str:
    """A rate as the pages print it: two decimals, never a bare fraction."""
    return f"{rate * 100:.2f}"


def num(count: int) -> str:
    """A pass/total count as the index tiles print it (thousands separator)."""
    return f"{count:,}"


def last_row() -> dict:
    row = load_last_accepted_row(HISTORY_PATH)
    assert row is not None, f"{HISTORY_PATH}: no accepted row to quote"
    return row


def _heldout_v2_row() -> dict:
    lines = [ln for ln in HELDOUT_V2_HISTORY.read_text(encoding="utf-8").splitlines() if ln.strip()]
    return json.loads(lines[-1])


def expected_figures() -> dict[str, str]:
    """Every ``data-fig`` key, computed from the committed rows and printed
    the way the pages print it (independently of figures.js)."""
    row = last_row()
    scalars, day = row["scalars"], row["timestamp"][:10]
    l1, l2, held_out, l3 = (
        scalars["L1"]["dev"], scalars["L2"]["dev"], scalars["L2"]["held-out"], scalars["L3"],
    )
    v2 = _heldout_v2_row()
    base = baselines()
    prev = max(
        (b for b in base.values() if b.get("superseded_by") == "exact-dev"), key=lambda b: b["measured"]
    )
    return {
        "l1.clean": num(l1["clean"]), "l1.total": num(l1["total"]),
        "l1.pct": pct(l1["rate"]), "l1.date": day,
        "l2.pass": num(l2["pass"]), "l2.total": num(l2["total"]), "l2.pct": pct(l2["rate"]),
        "l2.fail": num(l2["total"] - l2["pass"]), "l2.date": day,
        "ho.pass": num(held_out["pass"]), "ho.total": num(held_out["total"]),
        "l3.decoded": num(l3["by_outcome"]["decoded"]),
        "l3.negative": num(l3["by_outcome"]["documented-negative"]),
        "l3.open": num(l3["by_outcome"]["documented-open"]),
        "l3.total": num(l3["total"]),
        "v2.pass": num(v2["L2"]["pass"]), "v2.total": num(v2["L2"]["total"]),
        "v2.pct": pct(v2["L2"]["pass"] / v2["L2"]["total"]),
        "v2.owners": num(v2["owners"]), "v2.date": v2["timestamp"][:10],
        "exact.count": num(base["exact-dev"]["count"]), "exact.total": num(base["exact-dev"]["total"]),
        "exact.pct": base["exact-dev"]["pct"], "exact.date": base["exact-dev"]["measured"],
        "exact.prev": num(prev["count"]),
        "parity.count": num(base["parity-wasm-dev"]["count"]),
        "parity.total": num(base["parity-wasm-dev"]["total"]),
        "parity.date": base["parity-wasm-dev"]["measured"],
        "parity.commit": base["parity-wasm-dev"]["commit"],
    }


def figures(path: Path) -> list[tuple[str, str]]:
    return [(m.group("key"), m.group("value")) for m in _FIG.finditer(path.read_text(encoding="utf-8"))]


def test_every_figure_cell_carries_the_committed_value() -> None:
    # The static text of each live cell is what a reader without JavaScript
    # sees, so it must already be the committed value, on every page and in
    # both languages.
    want = expected_figures()
    for path in FIG_PAGES:
        cells = figures(path)
        assert cells, f"{path}: no data-fig cells found"
        for key, value in cells:
            assert key in want, f"{path.name}: unknown figure {key!r}"
            assert value == want[key], f"{path.relative_to(REPO_ROOT)}: {key} shows {value}, the committed row says {want[key]}"
    landing = {key for key, _ in figures(INDEX_PATH)}
    assert {"l1.pct", "l1.clean", "l1.total", "l2.pct", "l2.pass", "l2.total",
            "ho.pass", "ho.total", "v2.pass", "v2.total", "l3.decoded"} <= landing


def test_l2_held_out_quote_names_its_scope_and_no_regression() -> None:
    # The legacy held-out split is one repository: the landing names it next
    # to the figure so the number is not read as a corpus-wide holdout.
    row = last_row()
    assert not row["no_regret"]["l2_held_out_fell"]
    page = INDEX_PATH.read_text(encoding="utf-8")
    card = re.search(r'<div class="pcard"><h3>Motor-V6 engine</h3>(.*?)</div>', page, re.S)
    assert card, f"{INDEX_PATH}: the Motor-V6 card changed shape"
    assert "Guilherme115/Motor-V6" in card.group(1)
    assert 'data-fig="ho.pass"' in card.group(1) and 'data-fig="ho.total"' in card.group(1)
    assert "never used to tune" in card.group(1)


def test_the_current_rate_is_never_called_a_bar_or_target() -> None:
    rate = pct(last_row()["scalars"]["L2"]["dev"]["rate"])
    for path in (*FIG_PAGES, REPO_ROOT / "site" / "exact-step.html"):
        text = " ".join(re.sub(r"<[^>]+>", " ", path.read_text(encoding="utf-8")).split())
        assert "bar re-adjusted" not in text, path.name
        assert f"{rate}% target" not in text and f"{rate}% bar" not in text, path.name
        assert "acceptance bar 80%" not in text, path.name


def _render_figures(fitness_js: str, page: str) -> dict[str, str]:
    """Run the published fitness.js and site/figures.js in node against a
    stub DOM built from the page's cells; return what each cell ends up as."""
    cells = [{"key": m.group("key"), "text": m.group("value")} for m in _FIG.finditer(page)]
    harness = (
        "const window = {};\n"
        f"const cells = {json.dumps(cells)};\n"
        "const nodes = cells.map(c => ({ textContent: c.text, getAttribute: () => c.key }));\n"
        "const document = { querySelectorAll: sel => sel === '[data-fig]' ? nodes : [] };\n"
        + fitness_js
        + "\n"
        + FIGURES_PATH.read_text(encoding="utf-8")
        + "\nprocess.stdout.write(JSON.stringify(nodes.map((n, i) => [cells[i].key, n.textContent])));\n"
    )
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    return dict(json.loads(done.stdout))


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_figures_js_fills_the_cells_from_the_live_history() -> None:
    # The live source: the published history document, not the static copy.
    publish = _publish_module()
    runs = publish._accepted_runs(publish.read_history(HISTORY_PATH))
    files = publish._site_files(REPO_ROOT, runs)
    page = files["index.html"].decode("utf-8")
    shown = _render_figures(files["fitness.js"].decode("utf-8"), page)
    want = expected_figures()
    assert shown and all(shown[k] == want[k] for k in shown), shown

    # Proven live, not coincidentally equal to the fallback: a different
    # payload rewrites the cell to its own rate.
    doc = publish._history_document(runs)
    doc["runs"][-1]["l2"]["dev"]["pct"] = 12.345
    fake = "window.FITNESS_HISTORY = " + json.dumps(doc) + ";"
    assert _render_figures(fake, page)["l2.pct"] == "12.35"

    # Unpublished (null history and null baseline B): the static text stays.
    unpublished = (REPO_ROOT / "site" / "fitness.js").read_text(encoding="utf-8")
    assert _render_figures(unpublished, page) == {
        m.group("key"): m.group("value") for m in _FIG.finditer(page)
    }


def _publish_module():
    spec = importlib.util.spec_from_file_location("publish_fitness", PUBLISH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_l3_is_printed_as_its_split_never_as_a_percentage() -> None:
    # L3 is construct coverage, not a corpus percentage: the results card
    # and the landing print the decoded/negative/open split of the last
    # accepted row (Phase 7 closed on run 20261118T171127Z-0882ce).
    l3 = last_row()["scalars"].get("L3")
    assert l3 is not None, "the last accepted row carries no L3 block to quote"
    by = l3["by_outcome"]
    assert by["decoded"] + by["documented-negative"] + by["documented-open"] == l3["resolved"]
    for path in FIG_PAGES:
        text = path.read_text(encoding="utf-8")
        assert f"{l3['resolved']}/{l3['total']} resolved" not in text, (
            "'resolved' reads as done; print the decoded/negative/open split instead"
        )
    page = RESULTS_PATH.read_text(encoding="utf-8")
    card = re.search(r'<article class="r research">\s*<div class="big"><span data-fig="l3\.decoded">.*?</article>', page, re.S)
    assert card, f"{RESULTS_PATH}: the L3 card changed shape"
    html = card.group(0)
    for key in ("l3.decoded", "l3.negative", "l3.open", "l3.total"):
        assert f'data-fig="{key}"' in html, key
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    assert "%" not in text, "L3 is construct coverage; never print it as a percentage"
    assert f"CATIA stores geometry as {l3['total']} kinds of records" in text
    assert "recognized from CATIA's stored triangles, not read as exact records" in text
    assert re.search(r'<span data-fig="l3\.decoded">\d+</span> decoded</b>', INDEX_PATH.read_text(encoding="utf-8"))


def test_l2_legend_names_the_original_bar_and_its_readjustment() -> None:
    # The chart legend keeps the original 80% target and prints the
    # re-adjustment with its date; the held-out and Dev populations it
    # labels are the last accepted row's.
    l2 = last_row()["scalars"]["L2"]
    dev, held_out = l2["dev"], l2["held-out"]
    page = GRIND_PATH.read_text(encoding="utf-8")
    legend = re.search(r'<div class="legend">(.*?)</div>', page, re.S)
    assert legend, f"{GRIND_PATH}: the chart legend changed shape"
    text = " ".join(re.sub(r"<[^>]+>", " ", legend.group(1)).split())
    assert f"Original {L2_ORIGINAL_BAR}% target" in text
    assert f"{L2_READJUSTED_BAR}% target set at the Phase 4 close ({L2_READJUSTED_DATE})" in text
    assert f"{pct(dev['rate'])}%" not in text, "the current rate is not a target"
    assert f"Dev parts ({num(dev['total'])})" in text
    assert f"Held-out parts ({held_out['total']})" in text


def test_every_headline_percentage_is_a_committed_figure() -> None:
    # The drift shape is a percentage from an older run left behind next to
    # the current one. Every big two-decimal percentage on the landing and
    # the results page must be one the committed sources record.
    scalars = last_row()["scalars"]
    v2 = _heldout_v2_row()["L2"]
    known = {
        pct(scalars["L1"]["dev"]["rate"]),
        pct(scalars["L2"]["dev"]["rate"]),
        pct(v2["pass"] / v2["total"]),
        baselines()["exact-dev"]["pct"],
    }
    for path in FIG_PAGES[:2]:
        page = path.read_text(encoding="utf-8")
        shown = set(re.findall(
            r'<div class="(?:n|big)">(?:<span data-fig="[^"]+">)?(\d+\.\d{2})(?:</span>)?<small>%', page
        ))
        assert shown, f"{path.name}: no headline percentages found"
        assert shown <= known, f"{path.name} displays {sorted(shown - known)}; committed: {sorted(known)}"


def test_grind_headline_quotes_the_last_accepted_l2_rate() -> None:
    # grind.html's lead sentence states the climb's current endpoint; it is
    # the only other page quoting a fitness percentage in prose.
    l2 = last_row()["scalars"]["L2"]
    lead = " ".join(GRIND_PATH.read_text(encoding="utf-8").split())
    match = re.search(r"is now at (\d+\.\d{2})% ", lead)
    assert match, f"{GRIND_PATH}: the climb headline no longer quotes a percentage"
    assert match.group(1) == pct(l2["dev"]["rate"])


def test_grind_shows_adjusted_scalar_beside_the_raw_rate() -> None:
    # The raw rate stays the headline; the adjusted scalar credits the
    # committed documented negatives and is labelled as such (#801).
    lead = " ".join(GRIND_PATH.read_text(encoding="utf-8").split())
    assert "adjusted (documented negatives credited)" in lead
    assert "97.39% (1,345/1,381 Dev)" in lead
    assert "100.00% (1,751/1,751)" in lead
    data = _grind_data()["classes"]["latest_row"]
    assert data["adjusted"]["L2"]["dev"] == {
        "pass": 1345,
        "total": 1381,
        "pct": 97.39,
    }
    assert data["adjusted"]["L1"]["dev"] == {
        "clean": 1751,
        "total": 1751,
        "pct": 100.0,
    }


HELDOUT_V2_HISTORY = REPO_ROOT / "fitness" / "heldout-v2" / "history.jsonl"


def test_baseline_b_is_quoted_from_its_own_series() -> None:
    # Baseline B (held-out v2) has its own history; the site and README
    # quote its last row, never folded into baseline A's scalars.
    lines = [ln for ln in HELDOUT_V2_HISTORY.read_text(encoding="utf-8").splitlines() if ln.strip()]
    row = __import__("json").loads(lines[-1])
    l1, l2 = row["L1"], row["L2"]
    # The site's baseline B cells (v2.*) are pinned with every other figure
    # cell in test_every_figure_cell_carries_the_committed_value.
    assert l1["clean"] == l1["total"]
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert f"**{l2['pass']}/{l2['total']} ({pct(l2['rate'])}%)**" in readme
    # The README links to docs/results.md, which names the run beside the figure.
    assert "](docs/results.md)" in readme
    results = (REPO_ROOT / "docs" / "results.md").read_text(encoding="utf-8")
    assert f"**{l2['pass']}/{l2['total']} ({pct(l2['rate'])}%)**" in results
    assert row["run_id"] in results


# --- post-v1 exact STEP: pin the completed instrumented measurement. ---

DYN125_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "dyn-125-dev-summary.csv"
EXACT_STEP_PATH = REPO_ROOT / "site" / "exact-step.html"
PROGRESS_PATH = REPO_ROOT / "docs" / "exact-step-progress.md"


def dyn125_all_dev() -> dict[str, str]:
    with DYN125_SUMMARY.open(newline="", encoding="utf-8") as handle:
        rows = {row["row"]: row for row in csv.DictReader(handle)}
    row = rows["all_dev_parts"]
    assert row["attempted"] == "1381"
    return row


def test_dyn125_current_run_is_published_everywhere() -> None:
    row = dyn125_all_dev()
    exact, total = int(row["exact_ok"]), int(row["attempted"])
    rate = f"{float(row['pct']):.2f}"
    surfaces = {
        "site/exact-step.html": EXACT_STEP_PATH,
        "docs/exact-step-progress.md": PROGRESS_PATH,
        "README.md": REPO_ROOT / "README.md",
        "README.es.md": REPO_ROOT / "README.es.md",
    }
    for label, path in surfaces.items():
        text = re.sub(r"\s*/\s*", "/", path.read_text(encoding="utf-8"))
        assert f"{exact}/{total:,}" in text, f"{label}: current Dev count missing"
        assert f"{rate}%" in text, f"{label}: current Dev rate missing"

    # The instrumented run is the current measurement: its tolerance is
    # persisted per row, and the old wave-5 row stays historical.
    exact_page = EXACT_STEP_PATH.read_text(encoding="utf-8")
    assert "persisted per row" in exact_page
    assert "in progress" not in exact_page
    for stale in (
        "No full-Dev rerun has measured the current rules yet",
        "pending a full rerun",
    ):
        assert stale not in exact_page, f"site/exact-step.html still says {stale!r}"
    assert "Wave 5 was" in exact_page
    assert "dyn-125-dev-parts.csv" in exact_page
    progress = PROGRESS_PATH.read_text(encoding="utf-8")
    assert "dyn-125-dev-parts.csv" in progress
    assert "Historical wave 5 was" in progress
    assert "preflight wrapper validated all 1,381 payload hashes" in progress
    for readme in (REPO_ROOT / "README.md", REPO_ROOT / "README.es.md"):
        text = readme.read_text(encoding="utf-8")
        assert "Historical wave 5" in text or "Wave 5 histórica" in text
        assert "rerun is in progress" not in text
        assert "repetición instrumentada está\nen curso" not in text

    roadmap = (REPO_ROOT / "docs" / "ROADMAP.md").read_text(encoding="utf-8")
    progress = PROGRESS_PATH.read_text(encoding="utf-8")
    for text in (roadmap, progress):
        assert "instrumented" in text.lower()
        assert "0/1,442" in text
    assert "persisted per row" in exact_page


# --- dyn-192: figures the dyn-175 audit found stale, pinned to the report ---

GRIND_DATA_PATH = REPO_ROOT / "site" / "grind-data.js"


def _last_report() -> dict:
    row = last_row()
    return json.loads((REPO_ROOT / "fitness" / row["report"]).read_text(encoding="utf-8"))


def _version_bucket(detected_version: str | None) -> str:
    """The dyn-175 band definitions (``scripts/audit_site_remaining.py``)."""
    match = re.match(r"V5R(\d+)SP", detected_version or "")
    if not match:
        return "No CNEXTINFOS marker"
    n = int(match.group(1))
    if 19 <= n <= 21:
        return "R19–R21"
    if 15 <= n <= 18:
        return "R15–R18"
    if n in (23, 24):
        return "R23–R24"
    return "R25+"


def _cells(row_html: str) -> list[str]:
    return [
        re.sub(r"<[^>]+>", "", cell).strip()
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", row_html, re.S)
    ]


def _dev_l2_population(report: dict) -> list[dict]:
    return [f for f in report["files"] if f["split"] == "dev" and f.get("l2")]


def test_by_version_table_reproduces_the_last_accepted_report() -> None:
    # H1: the table reproduced the 2026-12-11 run, not the run it sits under.
    page = RESULTS_PATH.read_text(encoding="utf-8")
    report = _last_report()
    assert last_row()["run_id"] in page
    table = re.search(r'<table class="plain" id="l2-versions">(.*?)</table>', page, re.S)
    assert table, f"{RESULTS_PATH}: the by-version table changed shape"

    want: dict[str, dict[str, int]] = {}
    for f in _dev_l2_population(report):
        cell = want.setdefault(
            _version_bucket(f["detected_version"]),
            dict.fromkeys(("parts", "pass", "complete", "partial", "inferred", "mixed", "nomesh"), 0),
        )
        cell["parts"] += 1
        if f["l2"]["status"] != "pass":
            cell["nomesh"] += 1
            continue
        cell["pass"] += 1
        quality = f["l2"]["quality"]["status"]
        cell[{"partial+inferred": "mixed"}.get(quality, quality)] += 1

    seen = 0
    pass_total = 0
    for row_html in re.findall(r"<tr>(.*?)</tr>", table.group(1), re.S):
        cells = _cells(row_html)
        if not cells:  # header row
            continue
        label = next(b for b in want if cells[0].startswith(b))
        w = want[label]
        passed = f"{w['pass']:,} ({w['pass'] / w['parts'] * 100:.1f}%)".replace(".0%", "%")
        assert cells[1:] == [
            f"{w['parts']:,}",
            passed,
            str(w["complete"]),
            str(w["partial"]),
            str(w["inferred"]),
            str(w["mixed"]),
            str(w["nomesh"]),
        ], f"by-version row {label!r} does not match {last_row()['run_id']}"
        seen += 1
        pass_total += w["pass"]
    assert seen == len(want) == 5
    assert pass_total == last_row()["scalars"]["L2"]["dev"]["pass"] == 1297


def test_no_marker_rate_in_the_when_not_list_matches_the_table_row() -> None:
    # H2: the list printed the 2026-11-29 rate (164/240), the table another.
    results = RESULTS_PATH.read_text(encoding="utf-8")
    index = INDEX_PATH.read_text(encoding="utf-8")
    nm = [f for f in _dev_l2_population(_last_report()) if _version_bucket(f["detected_version"]) == "No CNEXTINFOS marker"]
    passed = sum(1 for f in nm if f["l2"]["status"] == "pass")
    rate = f"{passed / len(nm) * 100:.1f}%"
    assert (passed, len(nm), rate) == (203, 240, "84.6%")
    assert f"{passed} ({rate})" in results
    assert f"files with no version marker pass {rate}" in index
    for page in (results, index):
        assert "68.3%" not in page and "73.3%" not in page


def test_declined_geometry_count_agrees_across_the_site() -> None:
    # H3: 84 on the when-not list, 85 in the overlapping-counts sentence.
    page = " ".join(RESULTS_PATH.read_text(encoding="utf-8").split())
    page_es = " ".join((REPO_ROOT / "site" / "es" / "results.html").read_text(encoding="utf-8").split())
    declined = sum(
        1
        for f in _dev_l2_population(_last_report())
        if f["l2"]["status"] == "pass" and f["l2"]["quality"]["declined_total"] > 0
    )
    assert declined == 48
    assert f"{declined} passing parts skipped some geometry" in page
    assert f"{declined} piezas aprobadas omitieron parte de su geometría" in page_es


def test_chart_and_phase4_window_make_no_unsupported_day_count() -> None:
    # H4: "3 days" (index) vs "four days" (grind) for a chart that plots every
    # accepted L2 row; the window is now stated by its committed dates.
    rows = [json.loads(line) for line in HISTORY_PATH.read_text(encoding="utf-8").splitlines()]
    l2_accepted = [r for r in rows if r["accepted"] and r["scalars"]["L2"]]
    first, last = l2_accepted[0]["timestamp"][:10], l2_accepted[-1]["timestamp"][:10]
    assert (first, last) == ("2026-11-10", "2026-12-26")
    grind = " ".join(GRIND_PATH.read_text(encoding="utf-8").split())
    assert f"accepted L2 runs, {first} to {last}" in grind
    assert "3 days of the #34 grind" not in grind
    assert "four days" not in grind
    assert "on 2026-11-13, three days after the 2026-11-10 baseline" in grind
    by_run = {r["run_id"]: r["timestamp"][:10] for r in l2_accepted}
    assert by_run["20261110T172440Z-3ea53d"] == "2026-11-10"
    assert by_run["20261113T231506Z-c2ab64"] == "2026-11-13"


def _grind_data() -> dict:
    text = GRIND_DATA_PATH.read_text(encoding="utf-8")
    return json.loads(text[text.index("=") + 1 :].strip().rstrip(";"))


def test_fail_closed_card_heading_quotes_the_sum_of_its_rows() -> None:
    # H5: the heading said 93 over a table that sums to 386 (269 + 117).
    rows = _grind_data()["classes"]["fail_closed_stores"]["rows"]
    total = sum(r["n"] for r in rows)
    assert total == 386
    assert "269 fail-closed + 117 exported-but-failing" in _grind_data()["classes"]["fail_closed_stores"]["source"]
    grind = GRIND_PATH.read_text(encoding="utf-8")
    assert f"The {total} stores that fail closed or export but fail, partitioned" in grind
    assert "The 93 fail-closed stores" not in grind


def test_stage_3b_big_form_figure_is_the_review_corrected_note_figure() -> None:
    # H6: 464/650 is in no committed note; node-streams.md carries 465/661
    # (review F2 correction; 0/654 before) and 464/654 through the export seam.
    notes = (REPO_ROOT / "docs" / "evidence" / "2026-11-10-node-streams.md").read_text(encoding="utf-8")
    flat = " ".join(notes.split())
    assert "465/661 big-form stores decode end-to-end" in flat
    assert "big-form was 0/654 before this stage" in flat
    entry = next(t for t in _grind_data()["timeline"] if t["stage"] == "stage 3b")
    assert "big form 0/654 -> 465/661" in entry["text"]
    assert "464/650" not in entry["text"]


# --- dyn-980: the current whole-Dev measurement; dyn-939 is the one before it. ---

N401_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "n401-dev-summary.csv"
DYN890_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "dyn890-dev-summary.csv"
DYN930_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "dyn930-dev-summary.csv"
DYN936_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "dyn936-dev-summary.csv"
DYN938_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "dyn938-dev-summary.csv"
DYN939_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "dyn939-dev-summary.csv"
DYN980_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "dyn980-dev-summary.csv"


def test_n401_superseded_run_stays_published() -> None:
    _assert_run_is_published(
        N401_SUMMARY, "n401-dev-parts.csv", (EXACT_STEP_PATH, PROGRESS_PATH, *README_PATHS)
    )


def test_dyn890_superseded_run_stays_published() -> None:
    _assert_run_is_published(
        DYN890_SUMMARY, "dyn890-dev-parts.csv", (EXACT_STEP_PATH, PROGRESS_PATH, *README_PATHS)
    )


def test_dyn930_superseded_run_stays_published() -> None:
    _assert_run_is_published(
        DYN930_SUMMARY, "dyn930-dev-parts.csv", (EXACT_STEP_PATH, PROGRESS_PATH, *README_PATHS)
    )


def test_dyn936_superseded_run_stays_published() -> None:
    _assert_run_is_published(
        DYN936_SUMMARY, "dyn936-dev-parts.csv", (EXACT_STEP_PATH, PROGRESS_PATH, *README_PATHS)
    )


def test_dyn938_superseded_run_stays_published() -> None:
    _assert_run_is_published(
        DYN938_SUMMARY, "dyn938-dev-parts.csv", (EXACT_STEP_PATH, PROGRESS_PATH, *README_PATHS)
    )


def test_dyn939_superseded_run_stays_published() -> None:
    _assert_run_is_published(
        DYN939_SUMMARY, "dyn939-dev-parts.csv", (EXACT_STEP_PATH, PROGRESS_PATH, *README_PATHS)
    )
    # The landing shows the current run only; the results page quotes this
    # one as the step before it.
    with DYN939_SUMMARY.open(newline="", encoding="utf-8") as handle:
        exact = next(r["exact_ok"] for r in csv.DictReader(handle) if r["row"] == "all_dev_parts")
    results = " ".join(re.sub(r"<[^>]+>", "", RESULTS_PATH.read_text(encoding="utf-8")).split())
    assert f"up from {int(exact):,} in the run before" in results


def test_dyn980_current_run_is_published_everywhere() -> None:
    _assert_run_is_published(
        DYN980_SUMMARY,
        "dyn980-dev-parts.csv",
        (INDEX_PATH, EXACT_STEP_PATH, PROGRESS_PATH, *README_PATHS),
    )


def _assert_run_is_published(summary: Path, parts_csv: str, pages: tuple[Path, ...]) -> None:
    with summary.open(newline="", encoding="utf-8") as handle:
        rows = {row["row"]: row for row in csv.DictReader(handle)}
    row = rows["all_dev_parts"]
    exact, total = int(row["exact_ok"]), int(row["attempted"])
    assert total == 1381
    rate = f"{float(row['pct']):.2f}"
    for path in pages:
        text = _flat(path)
        assert f"{exact:,}/{total:,}" in text or f"{exact}/{total:,}" in text, f"{path.name}: {summary.name} Dev count missing"
        assert f"{rate}%" in text, f"{path.name}: {summary.name} Dev rate missing"
    assert parts_csv in EXACT_STEP_PATH.read_text(encoding="utf-8")
    assert parts_csv in PROGRESS_PATH.read_text(encoding="utf-8")


# --- N-942: fitness/baselines.json, the locked headline figures. ---

BASELINES_PATH = REPO_ROOT / "fitness" / "baselines.json"
README_PATHS = (REPO_ROOT / "README.md", REPO_ROOT / "README.es.md")

#: The landing quotes no parity figure (dated, see the parity pins below) and
#: no superseded run (dyn-125, N-401, dyn-890, dyn-930, dyn-936, dyn-938 and dyn-939 are on the exact STEP page); both READMEs do.
SITE_QUOTES_NO = {
    "parity-rust",
    "parity-wasm",
    "parity-wasm-dev",
    "parity-rust-dev",
    "exact-dev-dyn125",
    "exact-dev-n401",
    "exact-dev-dyn890",
    "exact-dev-dyn930",
    "exact-dev-dyn936",
    "exact-dev-dyn938",
    "exact-dev-dyn939",
}


def baselines() -> dict[str, dict]:
    doc = json.loads(BASELINES_PATH.read_text(encoding="utf-8"))
    assert doc["schema"] == "fitness-baselines-v0"
    by_id = {b["id"]: b for b in doc["baselines"]}
    assert len(by_id) == len(doc["baselines"]), "duplicate baseline id"
    return by_id


def _flat(path: Path) -> str:
    """Page text with tags and the spacing around '/' dropped (`1,745 / 1,751`,
    ``99.66<small>%</small>``); on HTML pages "1,745 of 1,751" reads as
    "1,745/1,751"."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = re.sub(r"<[^>]+>", "", text)
        text = re.sub(r"(\d)\s+of\s+(\d)", r"\1/\2", text)
    return re.sub(r"\s*/\s*", "/", text)


def test_baselines_are_the_issue_set_with_sources_that_exist() -> None:
    base = baselines()
    expected_ids = {
        "L1-dev", "L2-dev", "L3-decoded", "exact-dev", "exact-dev-dyn939", "exact-dev-dyn938", "exact-dev-dyn936",
        "exact-dev-dyn930", "exact-dev-dyn890", "exact-dev-n401", "exact-dev-dyn125",
        "parity-rust", "parity-wasm", "parity-wasm-dev",
    }
    if "parity-rust-dev" in base:
        expected_ids.add("parity-rust-dev")
    assert set(base) == expected_ids
    for b in base.values():
        assert 0 <= b["count"] <= b["total"], b["id"]
        if b["metric"] == "L3":
            assert b["pct"] is None, "L3 is construct coverage, never a percentage"
        else:
            assert b["pct"] == pct(b["count"] / b["total"]), b["id"]
        for key in ("path", "data"):
            if key in b["source"]:
                assert (REPO_ROOT / b["source"][key]).is_file(), f"{b['id']}: {b['source'][key]}"
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", b["measured"]), b["id"]
        assert b["status"] in {"current", "superseded", "dated"}
        if b["status"] == "superseded":
            assert base[b["superseded_by"]]["status"] == "current"
            assert base[b["superseded_by"]]["metric"] == b["metric"]
    current = {b["metric"] for b in base.values() if b["status"] == "current"}
    assert {"L1", "L2", "L3", "exact"} <= current <= {"L1", "L2", "L3", "exact", "parity"}


def test_parity_baselines_are_dated_not_current() -> None:
    # Full-corpus parity remains the 2026-11-29 run at 93760ce, marked dated.
    # The resolved 2026-12-15 dyn-829 E5 planar mismatch note is no longer cited.
    base = baselines()
    for key in ("parity-rust", "parity-wasm"):
        b = base[key]
        assert (b["status"], b["measured"], b["commit"]) == ("dated", "2026-11-29", "93760ce"), key
    assert "not_current" not in base["parity-rust"]
    dev_wasm = base["parity-wasm-dev"]
    assert re.fullmatch(r"[0-9a-f]{7,40}", dev_wasm["commit"])
    assert re.fullmatch(r"[0-9a-f]{64}", dev_wasm["wasm_source_digest"])


def test_fitness_baselines_are_the_last_accepted_row() -> None:
    # A new accepted row must move baselines.json in the same change.
    row, base = last_row(), baselines()
    scalars = row["scalars"]
    for key, metric, field in (("L1-dev", "L1", "clean"), ("L2-dev", "L2", "pass")):
        b = base[key]
        assert (b["count"], b["total"]) == (
            scalars[metric]["dev"][field], scalars[metric]["dev"]["total"]
        ), key
        assert b["source"] == {
            "kind": "fitness-row", "run_id": row["run_id"], "path": f"fitness/{row['report']}"
        }, key
    l3 = base["L3-decoded"]
    assert (l3["count"], l3["total"]) == (
        scalars["L3"]["by_outcome"]["decoded"], scalars["L3"]["total"]
    )
    assert l3["source"]["run_id"] == row["run_id"]


def _summary_all_dev(path: Path) -> tuple[int, int]:
    with path.open(newline="", encoding="utf-8") as handle:
        row = next(r for r in csv.DictReader(handle) if r["row"] == "all_dev_parts")
    return int(row["exact_ok"]), int(row["attempted"])


def test_exact_and_parity_baselines_are_their_committed_data() -> None:
    base = baselines()
    for key in ("exact-dev", "exact-dev-dyn939", "exact-dev-dyn938", "exact-dev-dyn936", "exact-dev-dyn930", "exact-dev-dyn890", "exact-dev-n401", "exact-dev-dyn125"):
        b = base[key]
        assert (b["count"], b["total"]) == _summary_all_dev(REPO_ROOT / b["source"]["data"]), key
    assert base["exact-dev"]["source"]["data"] == DYN980_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-dyn939"]["source"]["data"] == DYN939_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-dyn938"]["source"]["data"] == DYN938_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-dyn936"]["source"]["data"] == DYN936_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-dyn930"]["source"]["data"] == DYN930_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-dyn890"]["source"]["data"] == DYN890_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-n401"]["source"]["data"] == N401_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-dyn125"]["source"]["data"] == DYN125_SUMMARY.relative_to(REPO_ROOT).as_posix()

    rust = base["parity-rust"]
    with (REPO_ROOT / rust["source"]["data"]).open(newline="", encoding="utf-8") as handle:
        outcomes = [r["outcome"] for r in csv.DictReader(handle)]
    assert (outcomes.count("match"), len(outcomes)) == (rust["count"], rust["total"])

    wasm = base["parity-wasm"]
    data = json.loads((REPO_ROOT / wasm["source"]["data"]).read_text(encoding="utf-8"))
    assert (data["outcomes"].get("match", 0), data["compared"]) == (wasm["count"], wasm["total"])

    wasm_dev = base["parity-wasm-dev"]
    with (REPO_ROOT / wasm_dev["source"]["data"]).open(newline="", encoding="utf-8") as handle:
        dev_outcomes = [r["outcome"] for r in csv.DictReader(handle)]
    assert (dev_outcomes.count("match"), len(dev_outcomes)) == (wasm_dev["count"], wasm_dev["total"])


def test_site_and_both_readmes_quote_every_baseline() -> None:
    surfaces = {path.name: _flat(path) for path in (*README_PATHS, INDEX_PATH)}
    for b in baselines().values():
        for name, text in surfaces.items():
            if name == INDEX_PATH.name and b["id"] in SITE_QUOTES_NO:
                continue
            if b["metric"] == "L3":
                word = r"decodificad[ao]s" if name == "README.es.md" else "decoded"
                assert re.search(rf"\b{b['count']} {word}\b", text), f"{name}: {b['id']} missing"
                continue
            assert f"{num(b['count'])}/{num(b['total'])}" in text, f"{name}: {b['id']} count missing"
            if b["pct"] != "100.00":
                assert f"{b['pct']}%" in text, f"{name}: {b['id']} rate missing"


_LIVE_VIEWER_CLAIM_PATTERNS = (
    re.compile(r"the viewer on the site is that build", re.IGNORECASE),
    re.compile(r"el visor del sitio es esa versi[oó]n", re.IGNORECASE),
    re.compile(r"uses the same build that the\s+viewer on this site runs", re.IGNORECASE),
    re.compile(r"usa la misma versi[oó]n que ejecuta el\s+visor de este sitio", re.IGNORECASE),
)


def _check_viewer_parity_claim(
    base: dict[str, dict],
    viewer_digest: str,
    surfaces: dict[str, str],
) -> list[str]:
    """Verify published viewer parity claims against the embedded WASM source digest."""
    errors: list[str] = []
    dev_wasm = base.get("parity-wasm-dev")
    if dev_wasm is None:
        return ["fitness/baselines.json is missing parity-wasm-dev"]
    recorded_digest = dev_wasm.get("wasm_source_digest")
    status = dev_wasm.get("status")
    digest_matches = recorded_digest == viewer_digest
    if status == "current" and not digest_matches:
        errors.append(
            f"parity-wasm-dev is marked 'current' with wasm_source_digest={recorded_digest!r}, "
            f"but site/viewer/pkg embeds {viewer_digest!r}; run Dev parity or mark it 'dated'"
        )
    if not digest_matches:
        for name, text in surfaces.items():
            for pattern in _LIVE_VIEWER_CLAIM_PATTERNS:
                if pattern.search(text):
                    errors.append(
                        f"{name} claims the live viewer runs the verified parity build "
                        f"({dev_wasm.get('commit')}), but site/viewer/pkg embeds {viewer_digest[:12]} "
                        f"!= {str(recorded_digest)[:12]}"
                    )
    return errors


def test_results_pages_and_docs_quote_dev_parity_baseline() -> None:
    dev_wasm = baselines()["parity-wasm-dev"]
    count_str = f"{num(dev_wasm['count'])}/{num(dev_wasm['total'])}"
    pages = (
        REPO_ROOT / "README.md",
        REPO_ROOT / "README.es.md",
        REPO_ROOT / "docs" / "results.md",
        RESULTS_PATH,
        REPO_ROOT / "site" / "es" / "results.html",
    )
    for path in pages:
        flat = _flat(path)
        if path.suffix == ".html":
            flat = re.sub(r"(\d)\s+de\s+(\d)", r"\1/\2", flat)
        assert count_str in flat, f"{path.relative_to(REPO_ROOT)}: parity-wasm-dev count missing"
        assert dev_wasm["measured"] in flat, f"{path.relative_to(REPO_ROOT)}: parity-wasm-dev date missing"
        assert dev_wasm["commit"] in flat, f"{path.relative_to(REPO_ROOT)}: parity-wasm-dev commit missing"


def test_live_viewer_parity_claim_matches_wasm_source_digest() -> None:
    import os
    import sys

    if shutil.which("node") is None:
        if os.environ.get("GEOMETRY_PARITY_REQUIRE") == "1":
            pytest.fail("GEOMETRY_PARITY_REQUIRE=1 but node is not on PATH")
        return

    sys.path.insert(0, str(REPO_ROOT / "scripts"))
    import check_wasm_freshness as freshness  # noqa: E402

    source_digest = freshness.compute_source_digest(REPO_ROOT / "port")
    viewer_digest, err = freshness.read_wasm_digest(REPO_ROOT / "site" / "viewer" / "pkg")
    assert err is None and viewer_digest is not None, err
    assert viewer_digest == source_digest, (
        f"site/viewer/pkg embeds {viewer_digest}, but port/ computes {source_digest}; "
        "rebuild with scripts/rebuild_wasm.sh"
    )

    surface_paths = (
        REPO_ROOT / "README.md",
        REPO_ROOT / "README.es.md",
        REPO_ROOT / "docs" / "results.md",
        RESULTS_PATH,
        REPO_ROOT / "site" / "es" / "results.html",
    )
    surfaces = {
        str(p.relative_to(REPO_ROOT)): " ".join(_flat(p).split()) for p in surface_paths
    }
    errors = _check_viewer_parity_claim(baselines(), viewer_digest, surfaces)
    assert not errors, "\n".join(errors)


def test_viewer_parity_claim_guard_catches_stale_wasm_rebuild() -> None:
    base = baselines()
    recorded = base["parity-wasm-dev"]["wasm_source_digest"]
    rebuilt_digest = "f" * 64 if recorded != "f" * 64 else "0" * 64

    # 1. Rebuilding site/viewer/pkg while parity-wasm-dev is marked "current" fails.
    current_base = {
        **base,
        "parity-wasm-dev": {**base["parity-wasm-dev"], "status": "current"},
    }
    assert _check_viewer_parity_claim(current_base, rebuilt_digest, {})

    # 2. Claiming the live viewer runs the verified build on English or Spanish surfaces fails.
    stale_en = {"README.md": "1,381/1,381 Dev parts equal. The viewer on the site is that build"}
    stale_es = {"site/es/results.html": "usa la misma versión que ejecuta el visor de este sitio."}
    assert _check_viewer_parity_claim(base, rebuilt_digest, stale_en)
    assert _check_viewer_parity_claim(base, rebuilt_digest, stale_es)

    # 3. Matching digest with status "current" and live viewer claim passes.
    assert _check_viewer_parity_claim(current_base, recorded, stale_en) == []
    assert _check_viewer_parity_claim(current_base, recorded, stale_es) == []
