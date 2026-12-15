#!/usr/bin/env python3
"""dyn-821: align the store bodies of same-model twins saved by two CATIA releases.

Issue #927 (N-804), parent #923.  Same-name twins (the natural version pairs
of ``docs/evidence/2026-12-06-version-pairs.md``; the twin idea of #825)
whose ``detected_version`` differs are the corpus's only cross-release A/B
pairs.  For each such pair this probe locates the nested store body on both
sides, cuts each body into records with the shipped grammars, aligns the two
record sequences and says, per record kind, whether its layout changes
between the two releases -- and whether a kind is decoded in one release but
not in the other.

Pairs (``--run``):

1. ``manifests/corpus-manifest.csv`` is filtered to ``split == dev`` and
   ``kind == part`` BEFORE any grouping; held-out rows never enter;
2. the Dev parts are grouped by ``version_pair_census.group_key`` (kind +
   copy-stripped lowercase basename); every two members of a group with
   distinct sha256 form a twin pair;
3. a pair is kept when both ``detected_version`` values are known (not
   ``unknown``), they differ, and the committed census
   (``docs/evidence/data/version-pairs.csv``) classes it
   ``same-design-revision`` -- the same model, not a template clone or a
   same-name stranger.  Side A is the older release.

Per side, store bodies are located as the exporter does (``CATStdCont``
first, then ``CATXDocLinkCont``, ``CATSeeBodyCont``, any other block) with
``catpart.geometry.store.locate_store``; the first located body is used.
The body is cut into records ("tokens") by the shipped grammars:

* ``wrap:<sub>`` -- every ``10 24 04 ff ff 00 00 00`` wrapper
  (``pool.scan_pool_groups``); ``wrap:0106`` is decoded when the pool walk
  accepts the group (its extent and count form are then known);
* ``facet4:<mk>`` -- every ``01 <41-4f> . ff`` header (``facets.STRIP_RE``);
  decoded when ``facets.scan_facets`` accepts the record (exported marker)
  or ``parsed`` (accepted, marker outside ``EXPORTED_MARKERS``);
* ``facet5:<mk>`` / ``facet6:<mk>`` -- multi-primitive headers
  (``facets.facet_headers``); decoded when
  ``composite.parse_extended_facet_records`` accepts them;
* ``curve:33<fam>`` -- ``curves.parse_curve_records`` records (framed);
* ``node`` -- every scene-graph node magic ``04 04 fd ff``
  (``composite.NODE_MAGIC``);
* ``e5:<cls>`` -- admitted ``e5 0d`` records inside the body
  (``grid.e5_records``).

An undecoded candidate that starts inside a decoded record's extent is
dropped (a byte pattern inside a record, not a record); the bytes before
the first token are a ``prefix`` token, and every token owns the bytes up
to the next one, so the tokens partition the body.  A token's *signature*
is its layout, never its content: the vertex record width of a pool group,
``(header length, ref width, normal)`` of a facet record, the first header
byte of a curve record, the class of an E5 record.  A facet record's loop
count is content and is compared apart.  Undecoded candidates, nodes and
the prefix have no layout signature.

Alignment: the two token label sequences are aligned with
``difflib.SequenceMatcher`` (autojunk off); every aligned token pair is
compared for signature, extent and bytes.  The body bytes themselves are
aligned with the version differ's bounded chunk matcher
(``catpart.diff.version_diff._changed_spans``) to count changed body bytes
per kind.  File-level export outcome comes from
``catpart.geometry.export._export_data`` (status or error class, triangles).

Verdict per (pair, kind) -- the first that applies:

* ``only-in-a`` / ``only-in-b``: the kind occurs in one body only;
* ``layout-changed``: some aligned pair of decoded tokens has different
  signatures, or the two sides' signature sets are disjoint;
* ``decode-flip``: decoded in one release, never decoded in the other;
* ``extent-changed``: same signatures, some aligned pair differs in length;
* ``bytes-changed``: same signatures and lengths, different bytes;
* ``identical``: every aligned pair byte-identical and the counts equal;
* ``count-changed``: aligned pairs identical, counts differ.

Run::

    python scripts/triage/dyn821_release_twin_alignment.py --run --corpus-root DIR
    python scripts/triage/dyn821_release_twin_alignment.py --check

``--run`` writes ``docs/evidence/data/dyn-821-release-twin-pairs.csv`` and
``dyn-821-release-twin-kinds.csv`` and splices the summary tables into the
note.  ``--check`` needs no corpus: it validates both CSVs against the Dev
manifest and the census, re-derives every invariant and checks that the
note's tables equal the tables rendered from the CSVs.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import io
import mmap
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (ROOT / "src", ROOT / "scripts" / "triage"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
CENSUS = ROOT / "docs" / "evidence" / "data" / "version-pairs.csv"
DATA = ROOT / "docs" / "evidence" / "data"
PAIRS_CSV = DATA / "dyn-821-release-twin-pairs.csv"
KINDS_CSV = DATA / "dyn-821-release-twin-kinds.csv"
CURVE_CSV = DATA / "dyn-821-curve-header-by-release.csv"
NOTE = ROOT / "docs" / "evidence" / "2026-12-14-dyn-821-release-twin-alignment.md"
START = "<!-- dyn821:tables:start -->"
END = "<!-- dyn821:tables:end -->"

PAIR_COLUMNS = [
    "pair_id", "census_pair_id", "name", "repo", "sha_a", "sha_b",
    "version_a", "version_b", "size_a", "size_b", "store_a", "store_b",
    "body_a", "body_b", "chunk_changed_a", "chunk_changed_b", "body_changed_a", "tokens_a",
    "tokens_b", "aligned", "aligned_identical", "export_a", "export_b",
    "triangles_a", "triangles_b",
]
KIND_COLUMNS = [
    "pair_id", "kind", "n_a", "n_b", "decoded_a", "decoded_b", "aligned",
    "identical", "sig_diff", "len_diff", "loops_fewer_b", "loops_more_b",
    "flip_a_only", "flip_b_only",
    "bytes_a", "changed_bytes_a", "sigs_a", "sigs_b", "verdict",
]
CURVE_COLUMNS = ["release", "a_byte", "records", "parts"]
VERDICTS = (
    "only-in-a", "only-in-b", "layout-changed", "decode-flip",
    "extent-changed", "bytes-changed", "identical", "count-changed",
)
VERSION_RE = re.compile(r"V5R(\d+)SP(\d+)HF(\d+)")
DECODED = ("decoded", "parsed", "framed")


# ---------------------------------------------------------------------------
# pairing (manifest only; no corpus)


def dev_parts(manifest: Path = MANIFEST) -> list[dict[str, str]]:
    """Dev CATPart rows -- the split filter runs before anything else."""
    with manifest.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev"]
    return [r for r in rows if r["kind"] == "part"]


def version_key(version: str) -> tuple[int, int, int]:
    m = VERSION_RE.fullmatch(version)
    if not m:
        raise ValueError(f"not a release tag: {version!r}")
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def census_classes(path: Path = CENSUS) -> dict[frozenset[str], tuple[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return {
            frozenset((r["sha_a"], r["sha_b"])): (r["pair_id"], r["class"])
            for r in csv.DictReader(fh)
        }


def release_twins(rows: list[dict[str, str]]) -> list[tuple[str, str, dict, dict]]:
    """``(census_pair_id, name, older, newer)`` for every kept twin pair."""
    import version_pair_census as vpc

    classes = census_classes()
    out = []
    for key, a, b in vpc.build_pairs(vpc.build_groups(rows)):
        va, vb = a["detected_version"], b["detected_version"]
        if va == vb or not VERSION_RE.fullmatch(va) or not VERSION_RE.fullmatch(vb):
            continue
        census = classes.get(frozenset((a["sha256"], b["sha256"])))
        if census is None or census[1] != "same-design-revision":
            continue
        if version_key(va) > version_key(vb):
            a, b = b, a
        out.append((census[0], key[1], a, b))
    return out


# ---------------------------------------------------------------------------
# store body tokens (corpus)


def first_store(data):
    """``(container, body_lo, body_hi)`` of the first located store, or None."""
    from catpart.geometry import store
    from catpart.geometry.errors import ExportError

    size = len(data)
    d8 = int.from_bytes(data[8:12], "big") if size >= 12 else 0
    blocks = store.valid_blocks(data)
    order = (
        [(b, "stdcont") for b, n in blocks if n == "CATStdCont"]
        + [(b, "xdoclink") for b, n in blocks if n == "CATXDocLinkCont"]
        + [(b, "seebody") for b, n in blocks if n == "CATSeeBodyCont"]
        + [(b, "other") for b, n in blocks if n not in store.NAMED_PROBE_CONTAINERS]
    )
    for blk, tag in order:
        try:
            span = store.locate_store(data, blk, blocks, d8)
        except ExportError:
            continue
        if span is not None:
            return tag, span.body_lo, span.body_hi
    return None


def body_tokens(data, lo: int, hi: int) -> list[dict]:
    """The body's records in offset order (see the module docstring)."""
    from catpart.geometry import composite, curves, facets, grid, pool, store
    from catpart.geometry.errors import ExportError

    toks: list[dict] = []

    def add(start, end, kind, sig, status, loops=None):
        toks.append({"start": start, "end": end, "kind": kind, "sig": sig,
                     "status": status, "loops": loops})

    try:
        groups, kinds = pool.scan_pool_groups(data, lo, hi)
    except ExportError:
        groups, kinds = [], [b"??"]
    decoded_groups = {g.offset: g for g in groups}
    for o in store.find_all(data, pool.FULL_WRAP, lo, hi):
        sub = bytes(data[o + 8 : o + 10])
        label = "wrap:ff" if sub[:1] == b"\xff" else f"wrap:{sub.hex()}"
        g = decoded_groups.get(o)
        if g is not None:
            head = 15 if data[o + 10] == 0xFF else 11
            add(o, o + head + 15 * g.count_field, label, "v15", "decoded")
        else:
            add(o, None, label, "", "framed" if sub[:1] in (b"\xff", b"\x01") else "undecoded")

    clean = not pool.has_composite_space(kinds)
    scan = facets.scan_facets(data, lo, hi, clean_store=clean)
    accepted = {r.offset: r for r in scan.records}
    for m in facets.STRIP_RE.finditer(data, lo, hi):
        o = m.start()
        mk = data[o + 1]
        r = accepted.get(o)
        if r is None:
            add(o, None, f"facet4:{mk:02x}", "", "undecoded")
            continue
        sig = f"h{r.header_len}w{r.width}{'n' if r.normal else ''}"
        status = "decoded" if mk in facets.EXPORTED_MARKERS else "parsed"
        add(o, r.end, f"facet4:{mk:02x}", sig, status, len(r.counts))

    node = composite.find_list_node(data, lo, hi)
    element_count = node[1] if node is not None else None
    try:
        ext, _cands = composite.parse_extended_facet_records(data, lo, hi, element_count)
    except ExportError:
        ext = []
    ext_by = {r.offset: r for r in ext}
    for o in facets.facet_headers(data, lo, hi):
        mk = data[o + 1]
        hl = facets.MULTI_PRIM_HEADER_LEN.get(mk, 0)
        r = ext_by.get(o)
        if r is None:
            add(o, None, f"facet{hl}:{mk:02x}", "", "undecoded")
        else:
            sig = f"h{hl}w{r.width}{'n' if r.normal else ''}"
            add(o, r.end, f"facet{hl}:{mk:02x}", sig, "decoded", len(r.counts))

    for rec in curves.parse_curve_records(data, lo, hi):
        p = rec["off"]
        add(p - 7, p + 2 + rec["len"], f"curve:33{rec['fam']:02x}",
            f"a{rec['a']:02x}", "framed")

    for o in store.find_all(data, composite.NODE_MAGIC, lo, hi):
        add(o, None, "node", "", "framed")

    for payload, end, cls in grid.e5_records(data):
        if lo <= payload < hi:
            add(payload, end, f"e5:{cls:04x}", f"{cls:04x}", "framed")

    toks.sort(key=lambda t: (t["start"], t["kind"]))
    # drop undecoded candidates that start inside a decoded record's extent
    kept: list[dict] = []
    reach = -1
    for t in toks:
        if t["status"] == "undecoded" and t["start"] < reach:
            continue
        kept.append(t)
        if t["end"] is not None and t["status"] in DECODED:
            reach = max(reach, t["end"])
    if not kept or kept[0]["start"] > lo:
        kept.insert(0, {"start": lo, "end": None, "kind": "prefix", "sig": "",
                            "status": "unframed", "loops": None})
    # partition: every token owns the bytes up to the next token's start
    for i, t in enumerate(kept):
        t["stop"] = kept[i + 1]["start"] if i + 1 < len(kept) else hi
    return kept


def export_outcome(data) -> tuple[str, int]:
    from catpart.geometry import export
    from catpart.geometry.errors import ExportError

    try:
        summary, _v, tris = export._export_data(data)
    except ExportError as exc:
        return f"error:{exc.error_class}", 0
    except Exception as exc:  # noqa: BLE001 -- a probe records, never stops
        return f"crash:{type(exc).__name__}", 0
    route = "composite" if "composite" in summary else "clean"
    if not tris:
        route = "display" if "no_surface_display" in summary else "empty"
    return f"ok:{route}", len(tris)


def align_pair(da, db, side_a, side_b) -> tuple[dict, list[dict]]:
    from catpart.diff.version_diff import _changed_spans

    (ca, la, ha), (cb, lb, hb) = side_a, side_b
    body_a, body_b = bytes(da[la:ha]), bytes(db[lb:hb])
    spans = _changed_spans(body_a, body_b)
    ta, tb = body_tokens(da, la, ha), body_tokens(db, lb, hb)
    matcher = difflib.SequenceMatcher(
        None, [t["kind"] for t in ta], [t["kind"] for t in tb], autojunk=False
    )
    per: dict[str, Counter] = defaultdict(Counter)
    sigs: dict[str, tuple[Counter, Counter]] = defaultdict(lambda: (Counter(), Counter()))
    for t in ta:
        k = per[t["kind"]]
        k["n_a"] += 1
        k["decoded_a"] += t["status"] in DECODED
        k["bytes_a"] += t["stop"] - t["start"]
        if t["sig"]:
            sigs[t["kind"]][0][t["sig"]] += 1
    for t in tb:
        k = per[t["kind"]]
        k["n_b"] += 1
        k["decoded_b"] += t["status"] in DECODED
        if t["sig"]:
            sigs[t["kind"]][1][t["sig"]] += 1
    aligned = identical = 0
    partner: dict[int, dict] = {}
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            continue
        for x, y in zip(ta[i1:i2], tb[j1:j2]):
            partner[id(x)] = y
            k = per[x["kind"]]
            k["aligned"] += 1
            aligned += 1
            dec_x, dec_y = x["status"] in DECODED, y["status"] in DECODED
            if dec_x and not dec_y:
                k["flip_a_only"] += 1
            if dec_y and not dec_x:
                k["flip_b_only"] += 1
            if dec_x and dec_y and x["sig"] != y["sig"]:
                k["sig_diff"] += 1
            if x["loops"] is not None and y["loops"] is not None:
                if y["loops"] < x["loops"]:
                    k["loops_fewer_b"] += 1
                elif y["loops"] > x["loops"]:
                    k["loops_more_b"] += 1
            if x["stop"] - x["start"] != y["stop"] - y["start"]:
                k["len_diff"] += 1
            elif bytes(da[x["start"] : x["stop"]]) == bytes(db[y["start"] : y["stop"]]):
                k["identical"] += 1
                identical += 1
    changed_total = 0
    for x in ta:
        y = partner.get(id(x))
        length = x["stop"] - x["start"]
        if y is not None and y["stop"] - y["start"] == length:
            bx, by = bytes(da[x["start"] : x["stop"]]), bytes(db[y["start"] : y["stop"]])
            diff = sum(1 for u, v in zip(bx, by) if u != v)
        else:
            diff = length
        per[x["kind"]]["changed_bytes_a"] += diff
        changed_total += diff
    rows = []
    for kind in sorted(per):
        k = per[kind]
        sa, sb = sigs[kind]
        row = {c: k[c] for c in KIND_COLUMNS if c in (
            "n_a", "n_b", "decoded_a", "decoded_b", "aligned", "identical",
            "sig_diff", "len_diff", "loops_fewer_b", "loops_more_b", "flip_a_only",
            "flip_b_only", "bytes_a",
            "changed_bytes_a")}
        row["kind"] = kind
        row["sigs_a"] = _sig_text(sa)
        row["sigs_b"] = _sig_text(sb)
        row["verdict"] = verdict(row)
        rows.append(row)
    pair = {
        "store_a": ca, "store_b": cb, "body_a": ha - la, "body_b": hb - lb,
        "chunk_changed_a": sum(min(s[1], ha - la) - min(s[0], ha - la) for s in spans),
        "chunk_changed_b": sum(min(s[3], hb - lb) - min(s[2], hb - lb) for s in spans),
        "body_changed_a": changed_total,
        "tokens_a": len(ta), "tokens_b": len(tb), "aligned": aligned,
        "aligned_identical": identical,
    }
    return pair, rows


def _sig_text(counter: Counter) -> str:
    return ";".join(f"{s}:{n}" for s, n in sorted(counter.items(), key=lambda x: (-x[1], x[0])))


def _sig_set(text: str) -> set[str]:
    return {item.rsplit(":", 1)[0] for item in text.split(";") if item}


def verdict(row: dict) -> str:
    n_a, n_b = int(row["n_a"]), int(row["n_b"])
    if n_a and not n_b:
        return "only-in-a"
    if n_b and not n_a:
        return "only-in-b"
    sa, sb = _sig_set(row["sigs_a"]), _sig_set(row["sigs_b"])
    if int(row["sig_diff"]) or (sa and sb and not sa & sb):
        return "layout-changed"
    dec_a, dec_b = int(row["decoded_a"]), int(row["decoded_b"])
    if (dec_a == 0) != (dec_b == 0):
        return "decode-flip"
    if int(row["len_diff"]):
        return "extent-changed"
    if int(row["identical"]) < int(row["aligned"]):
        return "bytes-changed"
    if n_a == n_b and int(row["identical"]) == n_a:
        return "identical"
    return "count-changed"


def curve_header_census(corpus_root: Path, rows: list[dict[str, str]]) -> list[dict]:
    """Corroboration: the 33 36 / 33 37 header byte ``a`` by release, all Dev parts.

    The twins show ``a`` = 0x60 on the V5R16 side and 0x52 on the newer
    side; this counts, over every Dev CATPart whose store body locates,
    which ``a`` values each release writes (release = ``V5Rnn`` of
    ``detected_version``, or ``unknown``).
    """
    from catpart.geometry import curves

    records: Counter = Counter()
    parts: dict[tuple, set] = defaultdict(set)
    for r in rows:
        fh, data = _open(corpus_root / r["local_path"])
        try:
            located = first_store(data)
            if located is None:
                continue
            m = VERSION_RE.fullmatch(r["detected_version"])
            release = f"V5R{int(m.group(1))}" if m else "unknown"
            for rec in curves.parse_curve_records(data, located[1], located[2]):
                if rec["fam"] in (0x36, 0x37):
                    key = (release, f"{rec['a']:02x}")
                    records[key] += 1
                    parts[key].add(r["sha256"])
        finally:
            data.close()
            fh.close()

    def order(key):
        rel = key[0]
        return (rel == "unknown", int(rel[3:]) if rel != "unknown" else 0, key[1])

    return [
        {"release": k[0], "a_byte": k[1], "records": records[k], "parts": len(parts[k])}
        for k in sorted(records, key=order)
    ]


def _open(path: Path):
    fh = path.open("rb")
    return fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)


def run(corpus_root: Path) -> tuple[list[dict], list[dict], list[dict]]:
    rows = dev_parts()
    dev_paths = {r["local_path"] for r in rows}
    pairs_out, kinds_out = [], []
    twins = release_twins(rows)
    for n, (census_id, name, a, b) in enumerate(twins, 1):
        pid = f"rt-{n:03d}"
        assert a["local_path"] in dev_paths and b["local_path"] in dev_paths
        fa, da = _open(corpus_root / a["local_path"])
        fb, db = _open(corpus_root / b["local_path"])
        try:
            sa, sb = first_store(da), first_store(db)
            ea, tra = export_outcome(da)
            eb, trb = export_outcome(db)
            pair = {
                "pair_id": pid, "census_pair_id": census_id, "name": name,
                "repo": a["repo"] if a["repo"] == b["repo"] else f"{a['repo']}|{b['repo']}",
                "sha_a": a["sha256"], "sha_b": b["sha256"],
                "version_a": a["detected_version"], "version_b": b["detected_version"],
                "size_a": a["size_bytes"], "size_b": b["size_bytes"],
                "export_a": ea, "export_b": eb, "triangles_a": tra, "triangles_b": trb,
            }
            if sa is None or sb is None:
                pair.update({c: "" for c in PAIR_COLUMNS if c not in pair})
                pair["store_a"] = sa[0] if sa else "none"
                pair["store_b"] = sb[0] if sb else "none"
            else:
                info, krows = align_pair(da, db, sa, sb)
                pair.update(info)
                for k in krows:
                    k["pair_id"] = pid
                    kinds_out.append(k)
            pairs_out.append(pair)
            print(f"{pid} {name} {pair['version_a']}->{pair['version_b']} "
                  f"tokens {pair['tokens_a']}/{pair['tokens_b']}", file=sys.stderr)
        finally:
            da.close()
            db.close()
            fa.close()
            fb.close()
    return pairs_out, kinds_out, curve_header_census(corpus_root, rows)


# ---------------------------------------------------------------------------
# CSV, tables, check (no corpus)


def render_csv(rows: list[dict], columns: list[str]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in columns})
    return buf.getvalue()


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def funnel() -> list[tuple[str, int]]:
    """The pair selection funnel, re-derived from the manifest and census."""
    import version_pair_census as vpc

    rows = dev_parts()
    classes = census_classes()
    pairs = vpc.build_pairs(vpc.build_groups(rows))
    cross = [(a, b) for _k, a, b in pairs if a["detected_version"] != b["detected_version"]]
    same = [(a, b) for a, b in cross
            if classes.get(frozenset((a["sha256"], b["sha256"])), ("", ""))[1]
            == "same-design-revision"]
    known = [(a, b) for a, b in same
             if VERSION_RE.fullmatch(a["detected_version"])
             and VERSION_RE.fullmatch(b["detected_version"])]
    return [
        ("Dev CATParts (split filter first)", len(rows)),
        ("same-name twin pairs (distinct sha256)", len(pairs)),
        ("... whose detected_version differs", len(cross)),
        ("... classed same-design-revision by the census", len(same)),
        ("... with both releases known (kept)", len(known)),
    ]


def render_tables(pairs: list[dict], kinds: list[dict], curve: list[dict]) -> str:
    out = ["| selection step | count |", "|---|---:|"]
    out += [f"| {label} | {n:,} |" for label, n in funnel()]
    out.append("")
    aligned_pairs = [p for p in pairs if p["tokens_a"] not in ("", None)]
    out.append(f"Twin pairs: **{len(pairs)}** kept, **{len(aligned_pairs)}** with a "
               "store body located on both sides (aligned).\n")
    out.append("| pair | name | release A -> B | body A / B (bytes) | changed A: token-anchored "
               "/ chunk matcher | tokens A / B | aligned (identical) | export A / B |")
    out.append("|---|---|---|---:|---:|---:|---:|---|")
    for p in pairs:
        body = f"{int(p['body_a']):,} / {int(p['body_b']):,}" if p["body_a"] != "" else "--"
        changed = (f"{int(p['body_changed_a']):,} / {int(p['chunk_changed_a']):,}"
                   if p["body_changed_a"] != "" else "--")
        toks = f"{p['tokens_a']} / {p['tokens_b']}" if p["tokens_a"] != "" else "--"
        al = f"{p['aligned']} ({p['aligned_identical']})" if p["aligned"] != "" else "--"
        out.append(f"| {p['pair_id']} | `{p['name']}` | {p['version_a']} -> {p['version_b']} | "
                   f"{body} | {changed} | {toks} | {al} | {p['export_a']} / {p['export_b']} |")
    out.append("")
    # kind x verdict over aligned pairs
    table: dict[str, Counter] = defaultdict(Counter)
    for k in kinds:
        table[k["kind"]][k["verdict"]] += 1
    shown = [v for v in VERDICTS if any(table[k][v] for k in table)]
    out.append("Pairs per record kind and verdict:\n")
    out.append("| kind | pairs | " + " | ".join(shown) + " |")
    out.append("|---|---:|" + "---:|" * len(shown))
    for kind in sorted(table, key=lambda k: (-sum(table[k].values()), k)):
        c = table[kind]
        out.append(f"| `{kind}` | {sum(c.values())} | " + " | ".join(str(c[v]) for v in shown) + " |")
    out.append("")
    lay = [k for k in kinds if k["verdict"] == "layout-changed"]
    out.append(f"Layout changes (`layout-changed` rows: **{len(lay)}**):\n")
    if lay:
        by_pair = {p["pair_id"]: p for p in pairs}
        out.append("| pair | releases | kind | aligned | sig diff | signatures A | signatures B |")
        out.append("|---|---|---|---:|---:|---|---|")
        for k in lay:
            p = by_pair[k["pair_id"]]
            out.append(f"| {k['pair_id']} | {p['version_a']} -> {p['version_b']} | `{k['kind']}` | "
                       f"{k['aligned']} | {k['sig_diff']} | {k['sigs_a'] or '--'} | {k['sigs_b'] or '--'} |")
    out.append("")
    flips = [k for k in kinds if k["verdict"] == "decode-flip"
             or int(k["flip_a_only"]) or int(k["flip_b_only"])]
    out.append(f"Decode flips (a kind decoded in one release and not in the other; "
               f"rows: **{len(flips)}**):\n")
    if flips:
        by_pair = {p["pair_id"]: p for p in pairs}
        out.append("| pair | releases | kind | n A / B | decoded A / B | aligned flips A-only / B-only | verdict |")
        out.append("|---|---|---|---:|---:|---:|---|")
        for k in flips:
            p = by_pair[k["pair_id"]]
            out.append(f"| {k['pair_id']} | {p['version_a']} -> {p['version_b']} | `{k['kind']}` | "
                       f"{k['n_a']} / {k['n_b']} | {k['decoded_a']} / {k['decoded_b']} | "
                       f"{k['flip_a_only']} / {k['flip_b_only']} | {k['verdict']} |")
    out.append("")
    loops = [k for k in kinds if int(k["loops_fewer_b"]) or int(k["loops_more_b"])]
    out.append(f"Loop-table changes (aligned decoded facet records whose loop count differs; "
               f"rows: **{len(loops)}**):\n")
    if loops:
        by_pair = {p["pair_id"]: p for p in pairs}
        out.append("| pair | releases | kind | aligned | B has fewer loops | B has more loops |")
        out.append("|---|---|---|---:|---:|---:|")
        for k in loops:
            p = by_pair[k["pair_id"]]
            out.append(f"| {k['pair_id']} | {p['version_a']} -> {p['version_b']} | `{k['kind']}` | "
                       f"{k['aligned']} | {k['loops_fewer_b']} | {k['loops_more_b']} |")
    out.append("")
    out.append("Corroboration over every Dev CATPart with a located store: header byte "
               "`a` of the `33 36` + `33 37` curve records, by release (parts / records):\n")
    cell = {(c["release"], c["a_byte"]): c for c in curve}
    other: Counter = Counter()
    for c in curve:
        if c["a_byte"] not in ("60", "52"):
            other[c["release"]] += int(c["records"])
    out.append("| release | `a` = 0x60 | `a` = 0x52 | other `a` (records) |")
    out.append("|---|---:|---:|---:|")
    for rel in dict.fromkeys(c["release"] for c in curve):
        cells = []
        for byte in ("60", "52"):
            c = cell.get((rel, byte))
            cells.append(f"{c['parts']} / {int(c['records']):,}" if c else "--")
        cells.append(f"{other[rel]:,}" if other[rel] else "--")
        out.append(f"| {rel} | " + " | ".join(cells) + " |")
    return "\n".join(out).rstrip() + "\n"


def splice(note: str, tables: str) -> str:
    head, rest = note.split(START, 1)
    _old, tail = rest.split(END, 1)
    return f"{head}{START}\n{tables}{END}{tail}"


def validate(pairs: list[dict], kinds: list[dict], curve: list[dict]) -> list[str]:
    errs: list[str] = []
    rows = dev_parts()
    by_sha = {r["sha256"]: r for r in rows}
    expected = release_twins(rows)
    if len(expected) != len(pairs):
        errs.append(f"pair count {len(pairs)} != re-derived {len(expected)}")
    for (cid, name, a, b), p in zip(expected, pairs):
        if (p["census_pair_id"], p["name"], p["sha_a"], p["sha_b"]) != (cid, name, a["sha256"], b["sha256"]):
            errs.append(f"{p['pair_id']}: pair differs from the manifest re-derivation")
    for p in pairs:
        for side in "ab":
            r = by_sha.get(p[f"sha_{side}"])
            if r is None:
                errs.append(f"{p['pair_id']}: sha_{side} is not a Dev CATPart")
                continue
            if r["detected_version"] != p[f"version_{side}"] or r["size_bytes"] != p[f"size_{side}"]:
                errs.append(f"{p['pair_id']}: side {side} disagrees with the manifest")
        if version_key(p["version_a"]) >= version_key(p["version_b"]):
            errs.append(f"{p['pair_id']}: side A is not the older release")
        if p["tokens_a"] != "":
            if int(p["aligned_identical"]) > int(p["aligned"]):
                errs.append(f"{p['pair_id']}: identical > aligned")
            if int(p["aligned"]) > min(int(p["tokens_a"]), int(p["tokens_b"])):
                errs.append(f"{p['pair_id']}: aligned > tokens")
            if (int(p["body_changed_a"]) > int(p["body_a"])
                    or int(p["chunk_changed_a"]) > int(p["body_a"])
                    or int(p["chunk_changed_b"]) > int(p["body_b"])):
                errs.append(f"{p['pair_id']}: changed bytes exceed the body")
    ids = {p["pair_id"] for p in pairs}
    sums: dict[str, Counter] = defaultdict(Counter)
    for k in kinds:
        if k["pair_id"] not in ids:
            errs.append(f"kind row for unknown pair {k['pair_id']}")
            continue
        n = {c: int(k[c]) for c in ("n_a", "n_b", "decoded_a", "decoded_b", "aligned",
                                    "identical", "sig_diff", "len_diff", "loops_fewer_b",
                                    "loops_more_b", "bytes_a",
                                    "changed_bytes_a", "flip_a_only", "flip_b_only")}
        tag = f"{k['pair_id']}/{k['kind']}"
        if n["decoded_a"] > n["n_a"] or n["decoded_b"] > n["n_b"]:
            errs.append(f"{tag}: decoded > count")
        if n["aligned"] > min(n["n_a"], n["n_b"]):
            errs.append(f"{tag}: aligned > count")
        if (n["identical"] + n["len_diff"] > n["aligned"] or n["sig_diff"] > n["aligned"]
                or n["loops_fewer_b"] + n["loops_more_b"] > n["aligned"]):
            errs.append(f"{tag}: aligned breakdown exceeds aligned")
        if n["changed_bytes_a"] > n["bytes_a"]:
            errs.append(f"{tag}: changed bytes exceed bytes")
        if verdict(k) != k["verdict"]:
            errs.append(f"{tag}: verdict {k['verdict']} != re-derived {verdict(k)}")
        for c in ("n_a", "n_b", "aligned", "identical", "bytes_a", "changed_bytes_a"):
            sums[k["pair_id"]][c] += n[c]
    for p in pairs:
        if p["tokens_a"] == "":
            continue
        s = sums[p["pair_id"]]
        got = (s["n_a"], s["n_b"], s["aligned"], s["identical"], s["bytes_a"], s["changed_bytes_a"])
        want = (int(p["tokens_a"]), int(p["tokens_b"]), int(p["aligned"]),
                int(p["aligned_identical"]), int(p["body_a"]), int(p["body_changed_a"]))
        if got != want:
            errs.append(f"{p['pair_id']}: kind rows sum {got} != pair row {want}")
    releases = Counter()
    for r in rows:
        m = VERSION_RE.fullmatch(r["detected_version"])
        releases[f"V5R{int(m.group(1))}" if m else "unknown"] += 1
    for c in curve:
        tag = f"curve {c['release']}/{c['a_byte']}"
        if c["release"] not in releases:
            errs.append(f"{tag}: release not in the Dev manifest")
        elif not 0 < int(c["parts"]) <= min(int(c["records"]), releases[c["release"]]):
            errs.append(f"{tag}: parts out of range")
        if not re.fullmatch(r"[0-9a-f]{2}", c["a_byte"]):
            errs.append(f"{tag}: bad byte")
    if NOTE.exists():
        note = NOTE.read_text(encoding="utf-8")
        if splice(note, render_tables(pairs, kinds, curve)) != note:
            errs.append("note tables differ from the tables rendered from the CSVs")
    else:
        errs.append(f"missing note {NOTE.relative_to(ROOT)}")
    return errs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true", help="probe the corpus, write CSVs and note tables")
    mode.add_argument("--check", action="store_true", help="validate CSVs and note (no corpus)")
    ap.add_argument("--corpus-root", type=Path, help="root holding corpus/... (manifest local_path)")
    args = ap.parse_args(argv)
    if args.run:
        if args.corpus_root is None:
            ap.error("--run needs --corpus-root")
        pairs, kinds, curve = run(args.corpus_root)
        PAIRS_CSV.write_text(render_csv(pairs, PAIR_COLUMNS), encoding="utf-8")
        KINDS_CSV.write_text(render_csv(kinds, KIND_COLUMNS), encoding="utf-8")
        CURVE_CSV.write_text(render_csv(curve, CURVE_COLUMNS), encoding="utf-8")
        if NOTE.exists():
            tables = render_tables(read_csv(PAIRS_CSV), read_csv(KINDS_CSV), read_csv(CURVE_CSV))
            NOTE.write_text(splice(NOTE.read_text(encoding="utf-8"), tables), encoding="utf-8")
        print(f"{len(pairs)} pairs, {len(kinds)} kind rows")
        return 0
    errs = validate(read_csv(PAIRS_CSV), read_csv(KINDS_CSV), read_csv(CURVE_CSV))
    for e in errs:
        print("FAIL", e)
    if not errs:
        print("dyn-821 check: OK")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
