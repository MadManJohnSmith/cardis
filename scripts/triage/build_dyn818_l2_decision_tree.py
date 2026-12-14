#!/usr/bin/env python3
"""Build the dyn-818 feature CSV and the depth-3 L2 decision tree of its note (issue #930).

Question (N-807): do container-table and header features alone predict which
Dev parts fail L2?  A clean split would name a format feature behind a
failure family.  No LLM and no ML library: the tree is a small deterministic
CART (gini, depth 3) written here with the standard library.

Rows: the 1,381 Dev parts of ``manifests/corpus-manifest.csv``
(``split=dev``, ``kind=part``); no held-out file is opened (ADR-0005).

Label: ``l2.status`` of the part in the last accepted fitness report,
``fitness/reports/20261212T020324Z-9a461f.json`` (the dyn-129 frame,
1,280 pass / 101 fail).  ``disposition`` is copied from
``docs/evidence/data/dyn-129-census.csv`` for the failures; it is never a
feature.

Features, one row per part (read from the corpus file by
``--corpus-root``; the committed CSV is the input of everything else):

* ``file_size`` (bytes) and ``release`` (the ``Rnn`` of the manifest's
  ``detected_version``, -1 when unknown);
* the 32-byte header (:func:`catpart.header.parse_header`): ``hdr_dword8``,
  ``hdr_dword12``, ``hdr_ff8``, ``hdr_dword16``/``hdr_dword20`` (-1 on the
  ff x8 generation), ``magic_ok`` (magic ``V5_CFV2``);
* the container table (:func:`catpart.containers.parse_container_table`):
  ``n_records``, ``n_names``, rows per table id ``0x00040001`` and
  ``0x00050001``, ``weight_sum`` (sum of f2), ``max_stream_id`` (max f1)
  and one ``w_<name>`` column per container name present in at least
  :data:`MIN_PARTS` Dev parts: the f2 weight of that row, 0 when absent.
  The table carries no byte length per container; f2 is the per-row size
  column (law D2: the directory's cumulative counter is 1 + the prefix sum
  of f2), so it is the "size" used here.

Evaluation: a held-back fold of Dev chosen by sha256
(``int(sha256[:8], 16) % 5 == 0``), the tree trained on the other four
fifths; accuracy, per-class recall and the majority-class baseline on the
held-back fold, plus the same numbers for each of the five folds held back
in turn.

Run::

    PYTHONPATH=src python scripts/triage/build_dyn818_l2_decision_tree.py --corpus-root DIR  # CSV + note
    python scripts/triage/build_dyn818_l2_decision_tree.py           # note from the committed CSV
    python scripts/triage/build_dyn818_l2_decision_tree.py --check   # recompute, compare, write nothing
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "docs/evidence/data"
NOTE = ROOT / "docs/evidence/2026-12-14-dyn-818-l2-decision-tree.md"
CSV = DATA / "dyn-818-l2-tree-features.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"
CENSUS = DATA / "dyn-129-census.csv"
BEGIN = "<!-- dyn-818:result:begin (written by the builder from the CSV; do not edit) -->"
END = "<!-- dyn-818:result:end -->"

MIN_PARTS = 5
MAX_DEPTH = 3
MIN_LEAF = 5
FOLDS = 5
HELD_BACK = 0
EXPECTED = {"pass": 1280, "fail": 101}
ID_COLUMNS = ("sha256", "local_path", "l2_status", "failed_check", "disposition", "fold")
BASE_FEATURES = (
    "file_size", "release", "hdr_dword8", "hdr_dword12", "hdr_ff8", "hdr_dword16",
    "hdr_dword20", "magic_ok", "n_records", "n_names", "n_table_00040001",
    "n_table_00050001", "weight_sum", "max_stream_id",
)


def fold_of(sha: str) -> int:
    return int(sha[:8], 16) % FOLDS


def dev_parts() -> list[dict[str, str]]:
    with MANIFEST.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev" and r["kind"] == "part"]
    return sorted(rows, key=lambda r: r["sha256"])


def labels() -> dict[str, dict[str, str]]:
    """sha256 -> l2 status, failed check and dyn-129 disposition (Dev parts only)."""
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    with CENSUS.open(newline="", encoding="utf-8") as fh:
        census = {r["sha256"]: r for r in csv.DictReader(fh) if r["split"] == "dev"}
    by_sha = {f["sha256"]: f for f in report["files"] if f.get("split") == "dev"}
    out = {}
    for part in dev_parts():
        entry = by_sha[part["sha256"]]
        l2 = entry.get("l2") or {}
        status = l2.get("status")
        if status not in ("pass", "fail"):
            raise SystemExit(f"dyn-818: {part['sha256']} has no L2 status in {REPORT.name}")
        disposition = census.get(part["sha256"], {}).get("disposition", "") if status == "fail" else ""
        out[part["sha256"]] = {
            "l2_status": status,
            "failed_check": l2.get("failed_check") or l2.get("error_class") or "",
            "disposition": disposition,
        }
    counts = Counter(v["l2_status"] for v in out.values())
    if dict(counts) != EXPECTED:
        raise SystemExit(f"dyn-818: frame drifted, labels {dict(counts)} != {EXPECTED}")
    return out


# ---------------------------------------------------------------------------
# feature extraction (needs the corpus and PYTHONPATH=src)


def _release(version: str) -> int:
    m = re.match(r"V5R(\d+)", version or "")
    return int(m.group(1)) if m else -1


def extract(corpus_root: Path) -> list[dict[str, object]]:
    from catpart import containers, header

    lab = labels()
    rows: list[dict[str, object]] = []
    for part in dev_parts():
        sha = part["sha256"]
        data = (corpus_root / part["local_path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != sha:
            raise SystemExit(f"dyn-818: {part['local_path']} does not hash to its manifest sha256")
        info = header.parse_header(data[: header.HEADER_SIZE])
        records = containers.parse_container_table(data)
        weights: Counter[str] = Counter()
        for rec in records:
            weights[rec.name] += rec.weight
        row: dict[str, object] = {
            "sha256": sha,
            "local_path": part["local_path"],
            **lab[sha],
            "fold": fold_of(sha),
            "file_size": len(data),
            "release": _release(part["detected_version"]),
            "hdr_dword8": info.header_dword,
            "hdr_dword12": info.header_dword12,
            "hdr_ff8": int(info.ff8_at_16_24),
            "hdr_dword16": -1 if info.header_dword16 is None else info.header_dword16,
            "hdr_dword20": -1 if info.header_dword20 is None else info.header_dword20,
            "magic_ok": int(info.magic == "V5_CFV2"),
            "n_records": len(records),
            "n_names": len(weights),
            "n_table_00040001": sum(r.table_id == 0x00040001 for r in records),
            "n_table_00050001": sum(r.table_id == 0x00050001 for r in records),
            "weight_sum": sum(r.weight for r in records),
            "max_stream_id": max((r.stream_id for r in records), default=-1),
            "_weights": weights,
        }
        rows.append(row)
    seen: Counter[str] = Counter()
    for row in rows:
        seen.update(row["_weights"].keys())  # type: ignore[union-attr]
    names = sorted(n for n, k in seen.items() if k >= MIN_PARTS)
    for row in rows:
        weights = row.pop("_weights")
        for name in names:
            row[f"w_{name}"] = weights.get(name, 0)  # type: ignore[union-attr]
    return rows


def render_csv(rows: list[dict[str, object]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0]), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def read_csv() -> tuple[list[str], list[dict[str, str]]]:
    with CSV.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        fields = [f for f in (reader.fieldnames or []) if f not in ID_COLUMNS]
    return fields, rows


# ---------------------------------------------------------------------------
# CART: gini, binary splits "x <= t" at midpoints, deterministic ties


def _score(groups: list[Counter]) -> Fraction:
    """Sum over children of sum_k n_k^2 / n; maximising it minimises weighted gini."""
    total = Fraction(0)
    for g in groups:
        n = sum(g.values())
        if n:
            total += Fraction(sum(v * v for v in g.values()), n)
    return total


def _leaf_class(counts: Counter) -> str:
    return "fail" if counts["fail"] > counts["pass"] else "pass"


def grow(X: list[list[int]], y: list[str], idx: list[int], features: list[str], depth: int) -> dict:
    counts = Counter(y[i] for i in idx)
    node = {"n": len(idx), "pass": counts["pass"], "fail": counts["fail"], "predict": _leaf_class(counts)}
    if depth >= MAX_DEPTH or len(counts) < 2 or len(idx) < 2 * MIN_LEAF:
        return node
    parent = _score([counts])
    best = None  # (score, feature index, threshold)
    for f in range(len(features)):
        order = sorted(idx, key=lambda i: X[i][f])
        left: Counter = Counter()
        right = Counter(counts)
        for pos in range(len(order) - 1):
            i = order[pos]
            left[y[i]] += 1
            right[y[i]] -= 1
            a, b = X[i][f], X[order[pos + 1]][f]
            if a == b or pos + 1 < MIN_LEAF or len(order) - pos - 1 < MIN_LEAF:
                continue
            s = _score([left, right])
            if s > parent and (best is None or s > best[0]):
                best = (s, f, Fraction(a + b, 2))
    if best is None:
        return node
    _, f, t = best
    li = [i for i in idx if X[i][f] <= t]
    ri = [i for i in idx if X[i][f] > t]
    node.update(
        feature=features[f], f=f, threshold=t,
        left=grow(X, y, li, features, depth + 1), right=grow(X, y, ri, features, depth + 1),
    )
    return node


def predict(node: dict, x: list[int]) -> str:
    while "feature" in node:
        node = node["left"] if x[node["f"]] <= node["threshold"] else node["right"]
    return node["predict"]


def _fmt_t(t: Fraction) -> str:
    return str(t.numerator) if t.denominator == 1 else f"{float(t):g}"


def render_tree(node: dict, indent: str = "") -> list[str]:
    head = f"n={node['n']} pass={node['pass']} fail={node['fail']}"
    if "feature" not in node:
        return [f"{indent}leaf {head} -> {node['predict']}"]
    lines = [f"{indent}split {head}"]
    lines.append(f"{indent}  if {node['feature']} <= {_fmt_t(node['threshold'])}:")
    lines += render_tree(node["left"], indent + "    ")
    lines.append(f"{indent}  else ({node['feature']} > {_fmt_t(node['threshold'])}):")
    lines += render_tree(node["right"], indent + "    ")
    return lines


def leaves(node: dict, path: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], dict]]:
    if "feature" not in node:
        return [(path, node)]
    t = _fmt_t(node["threshold"])
    return leaves(node["left"], path + (f"{node['feature']} <= {t}",)) + leaves(
        node["right"], path + (f"{node['feature']} > {t}",)
    )


def leaf_of(node: dict, x: list[int]) -> int:
    k = 0
    while "feature" in node:
        if x[node["f"]] <= node["threshold"]:
            node = node["left"]
        else:
            k += _count_leaves(node["left"])
            node = node["right"]
    return k


def _count_leaves(node: dict) -> int:
    return 1 if "feature" not in node else _count_leaves(node["left"]) + _count_leaves(node["right"])


def evaluate(y: list[str], pred: list[str]) -> dict[str, object]:
    n = len(y)
    conf = Counter(zip(y, pred))
    acc = sum(conf[(c, c)] for c in ("pass", "fail")) / n
    rec = {c: (conf[(c, c)] / sum(conf[(c, p)] for p in ("pass", "fail")) if any(v == c for v in y) else float("nan"))
           for c in ("pass", "fail")}
    base = Counter(y)["pass"] / n
    return {"n": n, "acc": acc, "rec_pass": rec["pass"], "rec_fail": rec["fail"], "base": base, "conf": conf}


def pct(x: float) -> str:
    return f"{100 * x:.2f}%"


def result(features: list[str], rows: list[dict[str, str]]) -> str:
    X = [[int(r[f]) for f in features] for r in rows]
    y = [r["l2_status"] for r in rows]
    folds = [int(r["fold"]) for r in rows]
    out: list[str] = []

    def fit(k: int) -> tuple[dict, list[int], list[int]]:
        train = [i for i in range(len(rows)) if folds[i] != k]
        test = [i for i in range(len(rows)) if folds[i] == k]
        return grow(X, y, train, features, 0), train, test

    tree, train, test = fit(HELD_BACK)
    out.append(f"Features: {len(features)} columns ({len(BASE_FEATURES)} base + "
               f"{len(features) - len(BASE_FEATURES)} `w_<container>` columns); "
               f"depth {MAX_DEPTH}, min leaf {MIN_LEAF}, gini.")
    out.append("")
    out.append(f"Held-back fold {HELD_BACK} (`int(sha256[:8], 16) % {FOLDS} == {HELD_BACK}`): "
               f"train {len(train)} parts ({sum(y[i] == 'fail' for i in train)} fail), "
               f"test {len(test)} parts ({sum(y[i] == 'fail' for i in test)} fail).")
    out.append("")
    out.append("Tree (trained on the four other folds):")
    out.append("")
    out.append("```text")
    out += render_tree(tree)
    out.append("```")
    out.append("")
    ev_test = evaluate([y[i] for i in test], [predict(tree, X[i]) for i in test])
    ev_train = evaluate([y[i] for i in train], [predict(tree, X[i]) for i in train])
    out.append("| set | parts | accuracy | majority baseline (all pass) | recall pass | recall fail | fail caught / fail |")
    out.append("|---|---|---|---|---|---|---|")
    for name, ev in (("train (folds 1-4)", ev_train), (f"held-back fold {HELD_BACK}", ev_test)):
        conf = ev["conf"]
        nf = conf[("fail", "fail")] + conf[("fail", "pass")]
        out.append(f"| {name} | {ev['n']} | {pct(ev['acc'])} | {pct(ev['base'])} | {pct(ev['rec_pass'])} | "
                   f"{pct(ev['rec_fail'])} | {conf[('fail', 'fail')]} / {nf} |")
    out.append("")
    conf = ev_test["conf"]
    out.append(f"Held-back confusion (true -> predicted): pass->pass {conf[('pass', 'pass')]}, "
               f"pass->fail {conf[('pass', 'fail')]}, fail->fail {conf[('fail', 'fail')]}, "
               f"fail->pass {conf[('fail', 'pass')]}.")
    out.append("")
    out.append("Leaves of this tree over all 1,381 Dev parts, with the dyn-129 disposition of the failures:")
    out.append("")
    out.append("| leaf | path | predicts | pass | fail | fail dispositions |")
    out.append("|---|---|---|---|---|---|")
    lv = leaves(tree)
    per_leaf: list[Counter] = [Counter() for _ in lv]
    disp: list[Counter] = [Counter() for _ in lv]
    for i, r in enumerate(rows):
        k = leaf_of(tree, X[i])
        per_leaf[k][y[i]] += 1
        if y[i] == "fail":
            disp[k][r["disposition"] or "(none)"] += 1
    for k, (path, node) in enumerate(lv):
        ds = " ".join(f"{d}:{c}" for d, c in sorted(disp[k].items(), key=lambda kv: (-kv[1], kv[0]))) or "-"
        out.append(f"| {k} | {' and '.join(path) or '(root)'} | {node['predict']} | "
                   f"{per_leaf[k]['pass']} | {per_leaf[k]['fail']} | {ds} |")
    out.append("")
    out.append("Each fold held back in turn (a new tree per row; root split shown):")
    out.append("")
    out.append("| held back | test parts | test fail | accuracy | baseline | recall pass | recall fail | root split |")
    out.append("|---|---|---|---|---|---|---|---|")
    total = Counter()
    for k in range(FOLDS):
        t, _, te = fit(k) if k != HELD_BACK else (tree, train, test)
        pred = [predict(t, X[i]) for i in te]
        ev = evaluate([y[i] for i in te], pred)
        total.update(Counter(zip([y[i] for i in te], pred)))
        root = f"{t['feature']} <= {_fmt_t(t['threshold'])}" if "feature" in t else "(leaf)"
        out.append(f"| {k} | {ev['n']} | {sum(y[i] == 'fail' for i in te)} | {pct(ev['acc'])} | {pct(ev['base'])} | "
                   f"{pct(ev['rec_pass'])} | {pct(ev['rec_fail'])} | `{root}` |")
    n = sum(total.values())
    tp, fn = total[("fail", "fail")], total[("fail", "pass")]
    tn, fp = total[("pass", "pass")], total[("pass", "fail")]
    out.append(f"| pooled | {n} | {tp + fn} | {pct((tp + tn) / n)} | {pct((tn + fp) / n)} | "
               f"{pct(tn / (tn + fp))} | {pct(tp / (tp + fn))} | - |")
    out.append("")
    out.append("Two features the tree uses, over all 1,381 Dev parts:")
    out.append("")
    out.append("| feature | value | pass | fail | fail dispositions |")
    out.append("|---|---|---|---|---|")
    for col, label in (("w_CATCGRCont", "CATCGRCont row"), ("w_CATElectricalExtCont", "CATElectricalExtCont row")):
        for present in (False, True):
            sel = [r for r in rows if (int(r[col]) > 0) == present]
            c = Counter(r["l2_status"] for r in sel)
            d = Counter(r["disposition"] for r in sel if r["l2_status"] == "fail")
            ds = " ".join(f"{k}:{v}" for k, v in sorted(d.items(), key=lambda kv: (-kv[1], kv[0]))) or "-"
            out.append(f"| {label} | {'present' if present else 'absent'} | {c['pass']} | {c['fail']} | {ds} |")
    out.append("")
    repo = {r["sha256"]: r["repo"] for r in dev_parts()}
    fails = Counter(repo[r["sha256"]] for r in rows if r["l2_status"] == "fail")
    elec = Counter(repo[r["sha256"]] for r in rows if int(r["w_CATElectricalExtCont"]) > 0)
    out.append("Failures by manifest repo: " + ", ".join(f"`{k}` {v}" for k, v in
               sorted(fails.items(), key=lambda kv: (-kv[1], kv[0]))) + ".")
    out.append("Parts with a CATElectricalExtCont row by repo: " + ", ".join(
        f"`{k}` {v}" for k, v in sorted(elec.items(), key=lambda kv: (-kv[1], kv[0]))) + ".")
    return "\n".join(out) + "\n"


def splice(note: str, block: str) -> str:
    head, sep, rest = note.partition(BEGIN)
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"dyn-818: markers missing in {NOTE.relative_to(ROOT)}")
    return f"{head}{BEGIN}\n{block}{END}{tail}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    parser.add_argument("--corpus-root", type=Path, help="re-extract the feature CSV from this corpus root")
    args = parser.parse_args(argv)
    want: dict[Path, str] = {}
    if args.corpus_root is not None:
        rows = extract(args.corpus_root)
        want[CSV] = render_csv(rows)
        if not args.check:
            CSV.write_text(want[CSV], encoding="utf-8")
    features, rows_s = read_csv() if args.corpus_root is None or not args.check else (None, None)
    if rows_s is None:
        reader = csv.DictReader(io.StringIO(want[CSV]))
        rows_s = list(reader)
        features = [f for f in (reader.fieldnames or []) if f not in ID_COLUMNS]
    lab = labels()
    if {r["sha256"]: {k: r[k] for k in ("l2_status", "failed_check", "disposition")} for r in rows_s} != lab:
        raise SystemExit("dyn-818: CSV labels differ from the fitness report / dyn-129 census")
    if any(int(r["fold"]) != fold_of(r["sha256"]) for r in rows_s):
        raise SystemExit("dyn-818: CSV fold column differs from the sha256 rule")
    block = result(features, rows_s)
    want[NOTE] = splice(NOTE.read_text(encoding="utf-8"), block)
    if args.check:
        stale = [p.relative_to(ROOT).as_posix() for p, text in want.items()
                 if not p.is_file() or p.read_text(encoding="utf-8") != text]
        if stale:
            print(f"dyn-818: FAIL, out of date (rerun without --check): {', '.join(stale)}", file=sys.stderr)
            return 1
        print(f"dyn-818: ok, {len(rows_s)} row(s), {len(features)} feature(s)")
        return 0
    NOTE.write_text(want[NOTE], encoding="utf-8")
    sys.stdout.write(block)
    print(f"dyn-818: wrote {'the CSV and ' if args.corpus_root else ''}the note's result block")
    return 0


if __name__ == "__main__":
    sys.exit(main())
