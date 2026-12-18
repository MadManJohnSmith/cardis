"""The public site's hard-coded fitness quotes, pinned to the committed row.

``site/index.html`` carries the L1 headline as static markup; the L2 Dev
percentage carries a static fallback from the committed row and is
rewritten live from the embedded history payload (``site/fitness.js``). The rest is hand-written, so it drifts
silently: the L2 held-out tile kept ``90.16% / 55 of 61`` for the whole
stage-15 landing even though run ``20261113T231506Z-c2ab64`` moved the
scalar to ``56/61``.

This pin reads every displayed L1/L2 number from the last accepted row of
``fitness/history.jsonl`` — the committed source the rest of the ladder
already trusts — and fails the gate when a new accepted row is not
mirrored on the site. The L3 close is pinned the same way: the roadmap
pill and its support line quote the last row's ``L3`` block
(``resolved``/``total`` and every ``by_outcome`` count), and L3 is
construct coverage, never a fitness percentage, and it is printed as its
decoded/negative/open split (never "N/N resolved"). The chart legend and the
L2 Dev caption are pinned to the original 80% bar and the 74.80% Phase 4
re-adjustment; the current rate is never called a bar.
Corpus-free by construction: the history and the pages are both committed
artifacts.

Formatting follows the pages' own convention: percentages to two
decimals, pass/total counts with thousands separators on the index tiles.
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
GRIND_PATH = REPO_ROOT / "site" / "grind.html"
PUBLISH_PATH = REPO_ROOT / "scripts" / "publish_fitness.py"

#: One index stat tile: label, value cell (the unit span carries the '%'),
#: detail line. Pages never nest markup inside these three cells.
_STAT = re.compile(
    r'<div class="stat"><div class="k">(?P<label>[^<]+)</div>'
    r'<div class="v[^"]*"[^>]*>(?P<value>[^<]*)<span class="unit">%</span></div>'
    r'<div class="d">(?P<detail>[^<]*)</div></div>'
)

#: The roadmap's L3 support paragraph, captured as markup so the close-note
#: href is pinned alongside its visible text.
_L3_STATUS = re.compile(
    r'<p class="section-sub" id="l3-status">(?P<html>.*?)</p>', re.S
)

#: ``by_outcome`` keys as the support line spells them.
_L3_OUTCOME_LABEL = {
    "decoded": "decoded",
    "documented-negative": "documented negative",
    "documented-open": "documented open",
    "candidate": "candidate",
    "pending-merge": "pending-merge",
}

#: The Phase 4 acceptance bar as the ROADMAP wrote it before the
#: pre-authorized revision (``docs/ROADMAP.md``, Phase 4 acceptance).
L2_ORIGINAL_BAR = 80

#: The bar the Phase 4 close re-adjusted to (2026-11-13, run
#: ``20261113T231506Z-c2ab64``; ``docs/evidence/2026-11-13-phase4-close.md``).
#: The current L2 rate is NOT a bar: the 2026-11-29 honesty audit found the
#: site printing "bar re-adjusted 90.30%", which these pins now forbid.
L2_READJUSTED_BAR = "74.80"
L2_READJUSTED_DATE = "2026-11-13"

#: The held-out split's composition (one repository, two releases), quoted
#: next to its rate so the number is not read as a corpus-wide holdout.
HELD_OUT_SCOPE = "one repository (Guilherme115/Motor-V6, R20/R21)"

#: Dated Phase 7 close-out baseline; post-v1 exact STEP has its own status.
EXACT_STEP_SOLIDS_BASELINE = "Phase 7 close-out baseline: 0/1,442 exact STEP solids"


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


def l3_status(page: str) -> tuple[str, str]:
    """The L3 support paragraph: (visible text, raw markup)."""
    match = _L3_STATUS.search(page)
    assert match, f"{INDEX_PATH}: the L3 status paragraph changed shape"
    html = match.group("html")
    text = " ".join(re.sub(r"<[^>]+>", " ", html).split())
    return text, html


def stat_tiles(page: str) -> dict[str, tuple[str, str]]:
    tiles = {
        match.group("label").strip(): (match.group("value"), match.group("detail"))
        for match in _STAT.finditer(page)
    }
    assert tiles, f"{INDEX_PATH}: no stat tiles parsed — the tile markup changed shape"
    return tiles


def test_l1_tile_quotes_the_last_accepted_row() -> None:
    l1 = last_row()["scalars"]["L1"]
    dev, held_out = l1["dev"], l1["held-out"]
    value, detail = stat_tiles(INDEX_PATH.read_text(encoding="utf-8"))["L1 clean-parse (Dev)"]

    assert value == pct(dev["rate"])
    assert detail == (
        f"{num(dev['clean'])} / {num(dev['total'])} files"
        f" · held-out {held_out['clean']}/{held_out['total']}"
    )


def test_l2_held_out_tile_quotes_the_last_accepted_row() -> None:
    # The tile that drifted: static percentage plus pass/total prose.
    row = last_row()
    l2 = row["scalars"]["L2"]
    held_out = l2["held-out"]
    value, detail = stat_tiles(INDEX_PATH.read_text(encoding="utf-8"))["L2 held-out"]

    assert value == pct(held_out["rate"])
    assert not row["no_regret"]["l2_held_out_fell"]
    assert detail == (
        f"{held_out['pass']} / {held_out['total']} parts · {HELD_OUT_SCOPE}"
        " · no regression"
    )


def test_l2_dev_tile_has_a_static_fallback_from_the_committed_row() -> None:
    # The value cell carries the committed rate so the page reads without
    # JavaScript; fitness.js overwrites it live (pinned below). The caption
    # is static and must match the committed row.
    l2 = last_row()["scalars"]["L2"]
    dev = l2["dev"]
    value, detail = stat_tiles(INDEX_PATH.read_text(encoding="utf-8"))["L2 geometry-sanity (Dev)"]

    assert value == pct(dev["rate"])
    assert detail == (
        f"{num(dev['pass'])} / {num(dev['total'])} parts · non-empty mesh"
        f" · bar {L2_READJUSTED_BAR}% ({L2_READJUSTED_DATE}), original {L2_ORIGINAL_BAR}%"
    )
    assert "bar re-adjusted" not in detail, "the current rate is not a bar"


def _publish_module():
    spec = importlib.util.spec_from_file_location("publish_fitness", PUBLISH_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _render_stat_l2(fitness_js: str, page: str) -> str:
    """Run the published fitness.js and the index's inline script in node
    against a stub DOM; return what ends up in ``#stat-l2``."""
    tag = '<script src="common.js"></script>'
    inline = page[page.index(tag) + len(tag) :]
    inline = inline[inline.index("<script>") + len("<script>") : inline.index("</script>")]
    harness = (
        "const window = {}; const els = {'stat-l2': {innerHTML: 'STATIC'}};\n"
        "const document = {getElementById: (id) => els[id] || null};\n"
        + fitness_js
        + "\n"
        + inline
        + "\nprocess.stdout.write(els['stat-l2'].innerHTML);\n"
    )
    done = subprocess.run(
        ["node", "-e", harness], capture_output=True, text=True, timeout=30, check=False
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
def test_fitness_js_overwrites_the_l2_dev_cell_from_the_live_history() -> None:
    # The live source: the published history document, not the static copy.
    publish = _publish_module()
    runs = publish._accepted_runs(publish.read_history(HISTORY_PATH))
    files = publish._site_files(REPO_ROOT, runs)
    page = files["index.html"].decode("utf-8")
    shown = _render_stat_l2(files["fitness.js"].decode("utf-8"), page)
    assert shown == f'{pct(last_row()["scalars"]["L2"]["dev"]["rate"])}<span class="unit">%</span>'

    # Proven live, not coincidentally equal to the fallback: a different
    # payload rewrites the cell to its own rate.
    doc = publish._history_document(runs)
    doc["runs"][-1]["l2"]["dev"]["pct"] = 12.345
    fake = "window.FITNESS_HISTORY = " + json.dumps(doc) + ";"
    assert _render_stat_l2(fake, page) == '12.35<span class="unit">%</span>'

    # Unpublished (null history): the static fallback stays.
    unpublished = (REPO_ROOT / "site" / "fitness.js").read_text(encoding="utf-8")
    assert _render_stat_l2(unpublished, page) == "STATIC"


def test_l3_pill_and_support_quote_the_last_accepted_l3_row() -> None:
    # L3 is construct coverage, not a corpus percentage: the pill and the
    # support line mirror the resolved/total and by_outcome block of the
    # last accepted row (Phase 7 closed on run 20261118T171127Z-0882ce).
    l3 = last_row()["scalars"].get("L3")
    assert l3 is not None, "the last accepted row carries no L3 block to quote"
    page = INDEX_PATH.read_text(encoding="utf-8")
    resolved, total = l3["resolved"], l3["total"]

    by = l3["by_outcome"]
    assert by["decoded"] + by["documented-negative"] + by["documented-open"] == resolved
    assert (
        f'<span class="pill good">{by["decoded"]} decoded · {by["documented-negative"]} negative'
        f' · {by["documented-open"]} open · {EXACT_STEP_SOLIDS_BASELINE}</span>'
    ) in page
    assert f"{resolved}/{total} resolved" not in page, (
        "'resolved' reads as done; print the decoded/negative/open split instead"
    )

    text, html = l3_status(page)
    assert f"L3 construct coverage of the {total} frozen constructs" in text
    assert "recognized from CATIA's stored tessellation, not read as exact B-rep records" in text
    for key, label in _L3_OUTCOME_LABEL.items():
        count = l3["by_outcome"][key]
        assert f"{count} {label}" in text, (
            f"the L3 support line does not quote {key}={count}"
        )
    assert "%" not in text, "L3 is construct coverage; never print it as a percentage"
    assert "Phase 7 close-out measured 0/1,442 exact STEP solids on 2026-11-18" in text
    assert "later dyn-125 whole-Dev result is on the exact STEP progress page" in text
    assert "later dyn-125 whole-Dev result is on the exact STEP progress page" in text
    assert "docs/evidence/2026-11-18-phase7-close.md" in html


def test_l2_legend_names_the_original_bar_and_its_readjustment() -> None:
    # The legend called 80% the live acceptance bar while the L2 tile said
    # the bar had been re-adjusted — two contradictory claims about the
    # same scalar. Keep the original bar's name, print the re-adjustment
    # from the last accepted row, and keep the held-out population current.
    l2 = last_row()["scalars"]["L2"]
    dev, held_out = l2["dev"], l2["held-out"]
    page = INDEX_PATH.read_text(encoding="utf-8")

    assert (
        f"original {L2_ORIGINAL_BAR}% bar · re-adjusted to {L2_READJUSTED_BAR}%"
        f" at the Phase 4 close ({L2_READJUSTED_DATE})"
    ) in page
    assert f"re-adjusted to {pct(dev['rate'])}%" not in page
    assert "acceptance bar 80%" not in page
    assert f"L2 held-out ({held_out['total']} parts)" in page


def test_roadmap_pill_and_chart_legends_quote_the_committed_populations() -> None:
    # The L2 roadmap row and the two chart legend entries are the other
    # static quotes of the same scalar's pass/total pairs.
    l2 = last_row()["scalars"]["L2"]
    dev, held_out = l2["dev"], l2["held-out"]
    page = INDEX_PATH.read_text(encoding="utf-8")

    assert f'<span class="pill good">{pct(dev["rate"])}% current</span>' in page
    assert f"L2 dev ({num(dev['total'])} parts)" in page
    assert f"L2 held-out ({held_out['total']} parts)" in page


def test_every_static_percentage_on_the_index_is_in_the_committed_row() -> None:
    # The drift shape is a percentage from an older accepted row left
    # behind next to the current one. Whatever the markup grows, every
    # stat value and roadmap pill must still be one of the scalars the
    # last accepted row records.
    scalars = last_row()["scalars"]
    known = {
        pct(scalars["L1"]["dev"]["rate"]),
        pct(scalars["L1"]["held-out"]["rate"]),
        pct(scalars["L2"]["dev"]["rate"]),
        pct(scalars["L2"]["held-out"]["rate"]),
    }
    page = INDEX_PATH.read_text(encoding="utf-8")
    displayed = set(
        re.findall(r'<div class="v[^"]*"[^>]*>(\d+\.\d{2})<span class="unit">%</span>', page)
        + re.findall(r'<span class="pill[^"]*">(\d+\.\d{2})%', page)
    )

    assert displayed, "no static percentages found on site/index.html"
    assert displayed <= known, (
        f"site/index.html displays {sorted(displayed - known)} from an older "
        f"accepted row; the last accepted row records {sorted(known)}"
    )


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
    assert "96.16% (1,328/1,381 Dev)" in lead
    assert "100.00% (1,751/1,751)" in lead
    data = _grind_data()["classes"]["latest_row"]
    assert data["adjusted"]["L2"]["dev"] == {
        "pass": 1328,
        "total": 1381,
        "pct": 96.16,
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
    page = INDEX_PATH.read_text(encoding="utf-8")
    assert f"<td>{l1['clean']}/{l1['total']}</td><td>{l2['pass']}/{l2['total']}</td><td>{row['run_id']}" in page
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
        "site/index.html": INDEX_PATH,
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
    index = INDEX_PATH.read_text(encoding="utf-8")
    assert "530/1,381" in index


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
    page = INDEX_PATH.read_text(encoding="utf-8")
    report = _last_report()
    assert last_row()["run_id"] in page
    table = re.search(r'<table class="road" id="l2-versions">(.*?)</table>', page, re.S)
    assert table, f"{INDEX_PATH}: the by-version table changed shape"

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
    assert pass_total == last_row()["scalars"]["L2"]["dev"]["pass"] == 1280


def test_no_marker_rate_in_the_when_not_list_matches_the_table_row() -> None:
    # H2: the list printed the 2026-11-29 rate (164/240), the table another.
    page = INDEX_PATH.read_text(encoding="utf-8")
    nm = [f for f in _dev_l2_population(_last_report()) if _version_bucket(f["detected_version"]) == "No CNEXTINFOS marker"]
    passed = sum(1 for f in nm if f["l2"]["status"] == "pass")
    rate = f"{passed / len(nm) * 100:.1f}%"
    assert (passed, len(nm), rate) == (188, 240, "78.3%")
    assert f"{passed} ({rate})" in page
    assert f"only V5R8–R14 tokens) pass {rate}" in page
    assert "68.3%" not in page and "73.3%" not in page


def test_declined_geometry_count_agrees_across_the_index() -> None:
    # H3: 84 on the when-not list, 85 in the overlapping-counts sentence.
    page = INDEX_PATH.read_text(encoding="utf-8")
    declined = sum(
        1
        for f in _dev_l2_population(_last_report())
        if f["l2"]["status"] == "pass" and f["l2"]["quality"]["declined_total"] > 0
    )
    assert declined == 85
    assert f"{declined} passing parts declined geometry" in page
    assert f"{declined} passing Dev parts declined geometry" in page


def test_chart_and_phase4_window_make_no_unsupported_day_count() -> None:
    # H4: "3 days" (index) vs "four days" (grind) for a chart that plots every
    # accepted L2 row; the window is now stated by its committed dates.
    rows = [json.loads(line) for line in HISTORY_PATH.read_text(encoding="utf-8").splitlines()]
    l2_accepted = [r for r in rows if r["accepted"] and r["scalars"]["L2"]]
    first, last = l2_accepted[0]["timestamp"][:10], l2_accepted[-1]["timestamp"][:10]
    assert (first, last) == ("2026-11-10", "2026-12-12")
    index = INDEX_PATH.read_text(encoding="utf-8")
    assert f"accepted L2 runs, {first} to {last}" in index
    assert "3 days of the #34 grind" not in index
    grind = " ".join(GRIND_PATH.read_text(encoding="utf-8").split())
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


# --- N-401: the current whole-Dev measurement, published everywhere. ---

N401_SUMMARY = REPO_ROOT / "docs" / "evidence" / "data" / "n401-dev-summary.csv"


def test_n401_current_run_is_published_everywhere() -> None:
    with N401_SUMMARY.open(newline="", encoding="utf-8") as handle:
        rows = {row["row"]: row for row in csv.DictReader(handle)}
    row = rows["all_dev_parts"]
    exact, total = int(row["exact_ok"]), int(row["attempted"])
    assert total == 1381
    rate = f"{float(row['pct']):.2f}"
    for path in (
        INDEX_PATH,
        EXACT_STEP_PATH,
        PROGRESS_PATH,
        REPO_ROOT / "README.md",
        REPO_ROOT / "README.es.md",
    ):
        text = re.sub(r"\s*/\s*", "/", path.read_text(encoding="utf-8"))
        assert f"{exact}/{total:,}" in text, f"{path.name}: N-401 Dev count missing"
        assert f"{rate}%" in text, f"{path.name}: N-401 Dev rate missing"
    assert "n401-dev-parts.csv" in EXACT_STEP_PATH.read_text(encoding="utf-8")
    assert "n401-dev-parts.csv" in PROGRESS_PATH.read_text(encoding="utf-8")


# --- N-942: fitness/baselines.json, the locked headline figures. ---

BASELINES_PATH = REPO_ROOT / "fitness" / "baselines.json"
README_PATHS = (REPO_ROOT / "README.md", REPO_ROOT / "README.es.md")

#: The index quotes no parity figure; both READMEs do (the part viewer row).
SITE_QUOTES_NO = {"parity-rust", "parity-wasm"}


def baselines() -> dict[str, dict]:
    doc = json.loads(BASELINES_PATH.read_text(encoding="utf-8"))
    assert doc["schema"] == "fitness-baselines-v0"
    by_id = {b["id"]: b for b in doc["baselines"]}
    assert len(by_id) == len(doc["baselines"]), "duplicate baseline id"
    return by_id


def _flat(path: Path) -> str:
    """Page text with tags and the spacing around '/' dropped (`1,745 / 1,751`,
    ``99.66<span class="unit">%</span>``)."""
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = re.sub(r"<[^>]+>", "", text)
    return re.sub(r"\s*/\s*", "/", text)


def test_baselines_are_the_issue_set_with_sources_that_exist() -> None:
    base = baselines()
    assert set(base) == {
        "L1-dev", "L2-dev", "L3-decoded", "exact-dev", "exact-dev-dyn125",
        "parity-rust", "parity-wasm",
    }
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
    current = [b["metric"] for b in base.values() if b["status"] == "current"]
    assert sorted(current) == sorted(["L1", "L2", "L3", "exact"])


def test_parity_baselines_are_dated_not_current() -> None:
    # The published parity is the 2026-11-29 run at 93760ce, never re-measured;
    # dyn-829 later found Python != native Rust on 19 Dev parts.
    base = baselines()
    for key in ("parity-rust", "parity-wasm"):
        b = base[key]
        assert (b["status"], b["measured"], b["commit"]) == ("dated", "2026-11-29", "93760ce"), key
    stale = base["parity-rust"]["not_current"]
    assert (REPO_ROOT / stale["path"]).is_file()
    assert "1,362 of 1,381" in (REPO_ROOT / stale["path"]).read_text(encoding="utf-8")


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
    for key in ("exact-dev", "exact-dev-dyn125"):
        b = base[key]
        assert (b["count"], b["total"]) == _summary_all_dev(REPO_ROOT / b["source"]["data"]), key
    assert base["exact-dev"]["source"]["data"] == N401_SUMMARY.relative_to(REPO_ROOT).as_posix()
    assert base["exact-dev-dyn125"]["source"]["data"] == DYN125_SUMMARY.relative_to(REPO_ROOT).as_posix()

    rust = base["parity-rust"]
    with (REPO_ROOT / rust["source"]["data"]).open(newline="", encoding="utf-8") as handle:
        outcomes = [r["outcome"] for r in csv.DictReader(handle)]
    assert (outcomes.count("match"), len(outcomes)) == (rust["count"], rust["total"])

    wasm = base["parity-wasm"]
    data = json.loads((REPO_ROOT / wasm["source"]["data"]).read_text(encoding="utf-8"))
    assert (data["outcomes"].get("match", 0), data["compared"]) == (wasm["count"], wasm["total"])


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
