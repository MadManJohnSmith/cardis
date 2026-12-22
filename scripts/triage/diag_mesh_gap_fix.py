#!/usr/bin/env python3
"""dyn-30 mesh-gap diagnosis: before/after export of the 32 gap parts.

The 32-part population is ``docs/evidence/data/mesh-gap-parts.csv`` (the
dyn-29 ``mesh-records-undecoded`` + ``see-body-records-unanchored``
classes, dev + TR-1700 only).  ``--run`` exports every part with the
shipped ``export_mesh_with_faces`` seam and writes one JSONL row per
part (triangles, face groups, closed shell, warnings, stage, error
class, seconds); the run is meant to be executed once on the pre-fix
tree and once on the fixed tree.  ``--build-gap`` joins the two JSONLs
into ``docs/evidence/data/mesh-gap-before-after.csv`` and
``--build-regression`` joins the seeded 40-part sample of
currently-exporting dev parts into
``docs/evidence/data/mesh-gap-regression-sample.csv``.

The regression sample is the fail-closed guard: a part that exported
before must export the same triangle and face-group counts after.

Usage::

    ulimit -Sv 6000000
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \\
        --out /tmp/mesh-gap-before.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \\
        --population regression --sample-size 40 --seed 30 \\
        --out /tmp/mesh-gap-reg-before.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-gap \\
        --before /tmp/mesh-gap-before.jsonl --after /tmp/mesh-gap-after.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-regression \\
        --before /tmp/mesh-gap-reg-before.jsonl \\
        --after /tmp/mesh-gap-reg-after.jsonl

CATIA binaries and the runtime JSONL are never committed; only the
joined CSVs are.

Round 2 (dyn-37) reuses the same runners on the round-1 open rows:
``--population round2`` reads them from the round-1 before/after CSV,
``--build-gap2`` writes ``mesh-gap2-before-after.csv``, ``--census``
measures the round-2 experiments per part (see-body count widths,
signature/adjacency, leading keeps; W17 pool pairing and multiregion
adoption) into ``mesh-gap2-census.csv``, and ``--exclude-csv`` keeps the
round-1 regression sample out of a new seeded draw:

    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \\
        --population round2 --out /tmp/mesh-gap2-before.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --run \\
        --population regression --seed 37 \\
        --exclude-csv docs/evidence/data/mesh-gap-regression-sample.csv \\
        --out /tmp/mesh-gap2-reg-before.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --build-gap2 \\
        --before /tmp/mesh-gap2-before.jsonl --after /tmp/mesh-gap2-after.jsonl
    .venv/bin/python scripts/triage/diag_mesh_gap_fix.py --census

Per-part isolation: each part runs in its own child process
(``--timeout`` seconds, default 300) so one crash or OOM cannot take the
run down and the 6 GB address-space cap stays per part.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import subprocess
import sys
import time
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "scripts/triage"))
DEFAULT_CORPUS_ROOT = Path("/home/alan/dev/catpart-corpus")
DEFAULT_PARTS = _REPO_ROOT / "docs/evidence/data/mesh-gap-parts.csv"
DEFAULT_MANIFEST = _REPO_ROOT / "manifests/corpus-manifest.csv"
DEFAULT_TR1700 = Path(
    "~/.local/state/catpart-parser/w9-sub/"
    "submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20/"
    "Submarine-Tr-1700-S42-Catia"
).expanduser()
DEFAULT_GAP_OUT = _REPO_ROOT / "docs/evidence/data/mesh-gap-before-after.csv"
DEFAULT_REG_OUT = _REPO_ROOT / "docs/evidence/data/mesh-gap-regression-sample.csv"
#: Round 2 (dyn-37): the round-1 open rows are the round-2 population and
#: the round-1 regression sample is excluded from the round-2 draw.
DEFAULT_ROUND1_GAP = DEFAULT_GAP_OUT
DEFAULT_ROUND1_REG = DEFAULT_REG_OUT
DEFAULT_GAP2_OUT = _REPO_ROOT / "docs/evidence/data/mesh-gap2-before-after.csv"
DEFAULT_REG2_OUT = _REPO_ROOT / "docs/evidence/data/mesh-gap2-regression-sample.csv"
DEFAULT_CENSUS_OUT = _REPO_ROOT / "docs/evidence/data/mesh-gap2-census.csv"

GAP_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "structural_class",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "closed_shell_before",
    "closed_shell_after",
    "outcome",
    "before_detail",
    "after_detail",
)
REG_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "seed",
    "triangles_before",
    "triangles_after",
    "face_groups_before",
    "face_groups_after",
    "identical",
)
CENSUS_COLUMNS = (
    "source",
    "part_id",
    "rel_path",
    "structural_class",
    "node_magics",
    "ff_tokens",
    "walk_exact_widths",
    "header_sig",
    "sag_angle_adjacent",
    "shipped_token_exact",
    "leading_keep_nodes",
    "pool_groups",
    "container_reps",
    "container_points",
    "pool_pairs_exact",
    "multiregion_reps",
    "multiregion_triangles",
    "multiregion_degenerate",
    "merged_manifold",
)


def part_path(source: str, rel_path: str, corpus_root: Path, tr1700_root: Path) -> Path:
    if source == "tr1700":
        return tr1700_root / Path(rel_path).name
    return corpus_root / rel_path


def export_one(path: Path) -> dict:
    """Export one part through the shipped seam; never raises."""
    import mmap

    from catpart.geometry import export
    from catpart.geometry.errors import ExportError

    row: dict = {
        "part_id": path.stem,
        "error_class": "",
        "vertices": 0,
        "triangles": 0,
        "face_groups": 0,
        "closed": "",
        "warnings": [],
        "stage": "",
        "detail": "",
    }
    try:
        with open(path, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            summary, vertices, triangles, groups = export.export_mesh_with_faces(data)
        finally:
            data.close()
    except ExportError as exc:
        row["error_class"] = exc.error_class
        row["detail"] = exc.detail[:400]
        return row
    except (OSError, MemoryError) as exc:  # unreadable / over the memory cap
        row["error_class"] = type(exc).__name__
        row["detail"] = str(exc)[:400]
        return row
    row.update(
        vertices=len(vertices),
        triangles=len(triangles),
        face_groups=len(groups),
        closed=bool(summary["mesh"]["closed"]),
        warnings=[w["class"] for w in summary["warnings"]],
        stage=(summary.get("composite") or {}).get("stage", ""),
    )
    return row


def _child(path: Path) -> dict:
    """Run export_one in this process (the child of --run)."""
    started = time.monotonic()
    row = export_one(path)
    row["seconds"] = round(time.monotonic() - started, 3)
    return row


def run_children(args: argparse.Namespace, paths: list[tuple[str, str, str]]) -> list[dict]:
    """Export every ``(source, part_id, rel_path)`` in its own child."""
    rows = []
    script = Path(__file__).resolve()
    for index, (source, part_id, rel_path) in enumerate(paths, start=1):
        path = part_path(source, rel_path, args.corpus_root, args.tr1700_root)
        print(f"[{index}/{len(paths)}] {source} {part_id[:12]} {path}", file=sys.stderr)
        if not path.exists():
            rows.append(
                {
                    "source": source,
                    "part_id": part_id,
                    "rel_path": rel_path,
                    "error_class": "missing-file",
                    "detail": str(path),
                    "vertices": 0,
                    "triangles": 0,
                    "face_groups": 0,
                    "closed": "",
                    "warnings": [],
                    "stage": "",
                    "seconds": 0.0,
                }
            )
            continue
        # The per-part child: this script with --child-export, so the
        # 6 GB ulimit and the timeout apply to one part at a time.
        try:
            proc = subprocess.run(
                [
                    sys.executable,
                    str(script),
                    "--child-export",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=args.timeout,
            )
            payload = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
            row = json.loads(payload) if payload else {}
        except subprocess.TimeoutExpired:
            row = {
                "error_class": "timeout",
                "detail": f"exceeded {args.timeout}s",
                "vertices": 0,
                "triangles": 0,
                "face_groups": 0,
                "closed": "",
                "warnings": [],
                "stage": "",
                "seconds": args.timeout,
            }
        row.setdefault("error_class", "")
        row.setdefault("detail", "")
        row.setdefault("vertices", 0)
        row.setdefault("triangles", 0)
        row.setdefault("face_groups", 0)
        row.setdefault("closed", "")
        row.setdefault("warnings", [])
        row.setdefault("stage", "")
        row.setdefault("seconds", 0.0)
        row.update(source=source, part_id=part_id, rel_path=rel_path)
        rows.append(row)
    return rows


def read_parts(path: Path) -> list[tuple[str, str, str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        return [
            (r["source"], r["part_id"], r["rel_path"], r["structural_class"])
            for r in reader
        ]


def regression_candidates(
    args: argparse.Namespace,
) -> list[tuple[str, str]]:
    """The manifest's dev parts in seeded order (size-capped).

    ``--exclude-csv`` drops part ids (the round-1 sample) so a later
    draw can never repeat them.
    """
    excluded: set[str] = set()
    if getattr(args, "exclude_csv", None) is not None:
        with args.exclude_csv.open(newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                excluded.add(row.get("part_id", ""))
    rows = []
    with args.manifest.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row.get("split") != "dev" or row.get("kind") != "part":
                continue
            if row.get("sha256") in excluded:
                continue
            try:
                size = int(row.get("size_bytes") or 0)
            except ValueError:
                continue
            if size <= 0 or size > args.max_bytes:
                continue
            rows.append((row["sha256"], row["local_path"]))
    rng = random.Random(args.seed)
    rng.shuffle(rows)
    return rows


def round2_parts(args: argparse.Namespace) -> list[tuple[str, str, str, str]]:
    """The round-2 population: every round-1 row whose outcome is open.

    The structural class is joined from the round-1 population CSV, so the
    round-2 list is derived, never hand-written.
    """
    classes = {pid: cls for _s, pid, _r, cls in read_parts(args.parts_csv)}
    rows = []
    with args.round1_gap.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["outcome"] != "open":
                continue
            rows.append(
                (
                    row["source"],
                    row["part_id"],
                    row["rel_path"],
                    classes[row["part_id"]],
                )
            )
    return rows


def run_regression(args: argparse.Namespace) -> list[dict]:
    """The seeded sample of the first ``--sample-size`` exporting parts."""
    rows = []
    tried = 0
    for sha, rel_path in regression_candidates(args):
        if len(rows) >= args.sample_size or tried >= args.max_tries:
            break
        tried += 1
        path = args.corpus_root / rel_path
        print(
            f"[try {tried}] {sha[:12]} {rel_path}",
            file=sys.stderr,
        )
        if not path.exists():
            continue
        path_id = sha
        exported = run_children(args, [("dev", path_id, rel_path)])
        row = exported[0]
        if row["triangles"] <= 0:
            continue
        rows.append(row)
    return rows


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> dict[str, dict]:
    out = {}
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            out[row["part_id"]] = row
    return out


def _closed(row: dict, triangles: int):
    """The shell verdict, or ``n/a`` for an empty mesh (a 0-triangle
    export is trivially "closed" in mesh_stats; that is not a shell)."""
    if not row or triangles == 0:
        return "n/a"
    return bool(row.get("closed"))


def _detail(row: dict) -> str:
    """One short cell naming why a run exported nothing (or how it did)."""
    if not row:
        return "missing-run"
    if row.get("error_class"):
        return row["error_class"]
    if row.get("stage"):
        return row["stage"]
    warnings = row.get("warnings") or []
    return "warn:" + ",".join(warnings) if warnings else ""


def _int(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def build_gap(args: argparse.Namespace, parts=None, out: Path | None = None) -> int:
    before = read_jsonl(args.before)
    after = read_jsonl(args.after)
    if parts is None:
        parts = read_parts(args.parts_csv)
    out = out or args.gap_out
    rows = []
    for source, part_id, rel_path, structural_class in parts:
        b = before.get(part_id) or {}
        a = after.get(part_id) or {}
        tb, ta = _int(b.get("triangles")), _int(a.get("triangles"))
        gb, ga = _int(b.get("face_groups")), _int(a.get("face_groups"))
        if ta > tb:
            outcome = "fixed"
        elif ta == tb == 0:
            outcome = "open"
        elif ta == tb:
            outcome = "unchanged"
        else:
            outcome = "regressed"
        rows.append(
            {
                "source": source,
                "part_id": part_id,
                "rel_path": rel_path,
                "structural_class": structural_class,
                "triangles_before": tb,
                "triangles_after": ta,
                "face_groups_before": gb,
                "face_groups_after": ga,
                "closed_shell_before": _closed(b, tb),
                "closed_shell_after": _closed(a, ta),
                "outcome": outcome,
                "before_detail": _detail(b),
                "after_detail": _detail(a),
            }
        )
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=GAP_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    fixed = sum(1 for r in rows if r["outcome"] == "fixed")
    print(f"wrote {out}: {len(rows)} rows, {fixed} fixed")
    return 0


def build_regression(args: argparse.Namespace) -> int:
    before = read_jsonl(args.before)
    after = read_jsonl(args.after)
    rows = []
    for part_id, b in before.items():
        a = after.get(part_id) or {}
        tb, ta = _int(b.get("triangles")), _int(a.get("triangles"))
        gb, ga = _int(b.get("face_groups")), _int(a.get("face_groups"))
        rows.append(
            {
                "source": b.get("source", "dev"),
                "part_id": part_id,
                "rel_path": b.get("rel_path", ""),
                "seed": args.seed,
                "triangles_before": tb,
                "triangles_after": ta,
                "face_groups_before": gb,
                "face_groups_after": ga,
                "identical": bool(b) and bool(a) and tb == ta and gb == ga,
            }
        )
    with args.reg_out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=REG_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    identical = sum(1 for r in rows if r["identical"])
    print(f"wrote {args.reg_out}: {len(rows)} rows, {identical} identical")
    return 0


def _seebody_census(data) -> dict:
    """The see-body experiment census of one part (round 2)."""
    import legacy_seebody_gp as seebody_gp

    magics = []
    pos = 0
    while True:
        p = data.find(b"\x04\x04\xfd\xff", pos)
        if p < 0:
            break
        magics.append(p)
        pos = p + 4
    ff_tokens = 0
    widths: set[int] = set()
    for p in magics:
        limit = min(len(data), p + 68)
        t = p + 4
        while True:
            t = data.find(b"\xff\xff", t, limit)
            if t < 0:
                break
            ff_tokens += 1
            for width in (1, 2, 3, 4):
                n_floats = int.from_bytes(data[t + 4 : t + 4 + width], "little")
                if (
                    seebody_gp._walk_vertex_region(
                        data, p, n_floats, t + 4 + width
                    )
                    is not None
                ):
                    widths.add(width)
            t += 2
    # sag = 0.2f, angle = pi/4: the pair the signature-optional variant
    # would key on.
    sag = b"\xcd\xcc\x4c\x3e"
    angle = b"\xdb\x0f\x49\x3f"
    pair = sag + angle
    adjacent = 0
    pos = 0
    while True:
        p = data.find(pair, pos)
        if p < 0:
            break
        adjacent += 1
        pos = p + 1
    nodes = seebody_gp._find_cgr_nodes(data)
    return {
        "node_magics": len(magics),
        "ff_tokens": ff_tokens,
        "walk_exact_widths": "|".join(str(w) for w in sorted(widths)),
        "header_sig": int(data.find(seebody_gp.CGR_HEADER_SIG) >= 0),
        "sag_angle_adjacent": adjacent,
        "shipped_token_exact": len(nodes),
        "leading_keep_nodes": sum(1 for node in nodes if node[3][0][1] is None),
    }


def _container_census(data) -> dict:
    """The W17 pairing census of one part (round 2)."""
    from collections import Counter

    from catpart.geometry import composite, mesh, pool, store
    from catpart.geometry.errors import ExportError

    row = {
        "pool_groups": 0,
        "container_reps": 0,
        "container_points": 0,
        "pool_pairs_exact": 0,
        "multiregion_reps": 0,
        "multiregion_triangles": 0,
        "multiregion_degenerate": 0,
        "merged_manifold": 0,
    }
    d8_outer = int.from_bytes(data[8:12], "big") if len(data) >= 12 else 0
    blocks = store.valid_blocks(data)
    stdcont = [b for b, nm in blocks if nm == "CATStdCont"]
    if not stdcont:
        return row
    try:
        span = store.locate_store(data, stdcont[0], blocks, d8_outer)
    except ExportError:
        return row
    if span is None:
        return row
    groups, _kinds = pool.scan_pool_groups(data, span.body_lo, span.body_hi)
    row["pool_groups"] = len(groups)
    containers = []
    for npos, payload, c1, _c2 in composite._scan_token_nodes(
        data, span.body_lo, span.body_hi
    ):
        try:
            composite._region_decode_with_extent(payload, c1)
            continue
        except ExportError:
            pass
        cont = composite._container_decode(payload, c1)
        if cont is not None:
            containers.append((npos, c1, cont[0]))
    row["container_reps"] = len(containers)
    row["container_points"] = sum(
        1 for _p, _c, elements in containers for _v, pt in elements if pt is not None
    )
    pairs = 0
    for k, (_p, _c, elements) in enumerate(containers):
        if k >= len(groups):
            break
        have = Counter(tuple(v) for v in groups[k].vertices)
        want = Counter(tuple(pt) for _v, pt in elements if pt is not None)
        if all(have[key] >= count for key, count in want.items()):
            pairs += 1
    row["pool_pairs_exact"] = pairs
    _status, result, _failure = composite._decode_multiregion(
        data, span.body_lo, span.body_hi
    )
    if result is not None:
        _points, triangles, degenerate, info, _offsets = result
        row["multiregion_reps"] = info.get("multiregion_reps", 0)
        row["multiregion_triangles"] = len(triangles)
        row["multiregion_degenerate"] = degenerate
        row["merged_manifold"] = int(mesh.mesh_stats(list(triangles)).manifold)
    return row


def census(args: argparse.Namespace) -> int:
    """Measure the round-2 experiments on every part; one CSV row each.

    Read-only: opens each part, fills the see-body columns for the
    see-body class and the W17 columns for the mesh-records class.  The
    numbers the round-2 evidence note quotes come from this CSV.
    """
    import mmap

    parts = round2_parts(args)
    rows = []
    for index, (source, part_id, rel_path, structural_class) in enumerate(parts, 1):
        path = part_path(source, rel_path, args.corpus_root, args.tr1700_root)
        print(f"[{index}/{len(parts)}] {source} {part_id[:12]}", file=sys.stderr)
        row = {column: "" for column in CENSUS_COLUMNS}
        row.update(
            source=source,
            part_id=part_id,
            rel_path=rel_path,
            structural_class=structural_class,
        )
        if not path.exists():
            continue
        try:
            with open(path, "rb") as fh:
                data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
            try:
                if structural_class == "see-body-records-unanchored":
                    row.update(_seebody_census(data))
                else:
                    row.update(_container_census(data))
            finally:
                data.close()
        except (OSError, MemoryError) as exc:
            print(f"  {type(exc).__name__}: {exc}", file=sys.stderr)
        rows.append(row)
    with args.census_out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CENSUS_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {args.census_out}: {len(rows)} rows")
    return 0


def selftest() -> int:
    """The CSV builders on synthetic JSONL rows (no corpus)."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "parts.csv").write_text(
            "source,part_id,rel_path,structural_class\n"
            "dev,p1,corpus/a.CATPart,mesh-records-undecoded\n"
            "tr1700,p2,tr1700/b.CATPart,see-body-records-unanchored\n",
            encoding="utf-8",
        )
        (tmp / "before.jsonl").write_text(
            json.dumps({"part_id": "p1", "triangles": 0, "face_groups": 0})
            + "\n"
            + json.dumps({"part_id": "p2", "triangles": 0, "face_groups": 0})
            + "\n",
            encoding="utf-8",
        )
        (tmp / "after.jsonl").write_text(
            json.dumps(
                {
                    "part_id": "p1",
                    "triangles": 12,
                    "face_groups": 3,
                    "closed": True,
                    "stage": "identity-attribute-table",
                }
            )
            + "\n"
            + json.dumps({"part_id": "p2", "triangles": 0, "face_groups": 0})
            + "\n",
            encoding="utf-8",
        )
        args = argparse.Namespace(
            before=tmp / "before.jsonl",
            after=tmp / "after.jsonl",
            parts_csv=tmp / "parts.csv",
            gap_out=tmp / "gap.csv",
        )
        assert build_gap(args) == 0
        with (tmp / "gap.csv").open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert [r["outcome"] for r in rows] == ["fixed", "open"], rows
        assert rows[0]["triangles_after"] == "12"
        # round 2: the population is the round-1 open rows, joined to
        # the population CSV's structural classes
        (tmp / "round1.csv").write_text(
            "source,part_id,rel_path,structural_class,outcome\n"
            "dev,p1,corpus/a.CATPart,mesh-records-undecoded,open\n"
            "dev,p2,corpus/b.CATPart,see-body-records-unanchored,fixed\n",
            encoding="utf-8",
        )
        args.round1_gap = tmp / "round1.csv"
        assert round2_parts(args) == [
            ("dev", "p1", "corpus/a.CATPart", "mesh-records-undecoded")
        ]
        args.gap2_out = tmp / "gap2.csv"
        assert build_gap(args, parts=round2_parts(args), out=args.gap2_out) == 0
        with (tmp / "gap2.csv").open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert len(rows) == 1 and rows[0]["outcome"] == "fixed", rows
        args.seed = 30
        args.reg_out = tmp / "reg.csv"
        (tmp / "reg-before.jsonl").write_text(
            json.dumps({"part_id": "r1", "triangles": 100, "face_groups": 9, "rel_path": "corpus/r.CATPart"})
            + "\n",
            encoding="utf-8",
        )
        (tmp / "reg-after.jsonl").write_text(
            json.dumps({"part_id": "r1", "triangles": 100, "face_groups": 9, "rel_path": "corpus/r.CATPart"})
            + "\n",
            encoding="utf-8",
        )
        args.before = tmp / "reg-before.jsonl"
        args.after = tmp / "reg-after.jsonl"
        assert build_regression(args) == 0
        with (tmp / "reg.csv").open(newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        assert rows and rows[0]["identical"] == "True", rows
    print("selftest ok")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", action="store_true", help="export the population")
    parser.add_argument(
        "--population",
        choices=("gap", "round2", "regression"),
        default="gap",
    )
    parser.add_argument("--parts-csv", type=Path, default=DEFAULT_PARTS)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS_ROOT)
    parser.add_argument("--tr1700-root", type=Path, default=DEFAULT_TR1700)
    parser.add_argument("--out", type=Path, help="the run's JSONL output")
    parser.add_argument("--limit", type=int, default=0, help="0 = all")
    parser.add_argument("--reuse-run", type=Path, help="re-export exactly an earlier run's parts")
    parser.add_argument("--timeout", type=int, default=300, help="per part, seconds")
    parser.add_argument("--sample-size", type=int, default=40)
    parser.add_argument("--seed", type=int, default=30)
    parser.add_argument("--max-bytes", type=int, default=2_000_000)
    parser.add_argument("--max-tries", type=int, default=400)
    parser.add_argument("--build-gap", action="store_true")
    parser.add_argument("--build-gap2", action="store_true")
    parser.add_argument("--build-regression", action="store_true")
    parser.add_argument("--census", action="store_true")
    parser.add_argument("--before", type=Path)
    parser.add_argument("--after", type=Path)
    parser.add_argument("--gap-out", type=Path, default=DEFAULT_GAP_OUT)
    parser.add_argument("--gap2-out", type=Path, default=DEFAULT_GAP2_OUT)
    parser.add_argument("--reg-out", type=Path, default=DEFAULT_REG_OUT)
    parser.add_argument("--census-out", type=Path, default=DEFAULT_CENSUS_OUT)
    parser.add_argument(
        "--round1-gap",
        type=Path,
        default=DEFAULT_ROUND1_GAP,
        help="the round-1 before/after CSV (round-2 population = its open rows)",
    )
    parser.add_argument(
        "--exclude-csv",
        type=Path,
        help="part ids never sampled (e.g. the round-1 regression sample)",
    )
    parser.add_argument("--child-export", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--selftest", action="store_true")
    args = parser.parse_args(argv)

    if args.child_export is not None:
        print(json.dumps(_child(args.child_export), sort_keys=True))
        return 0
    if args.selftest:
        return selftest()
    if args.build_gap:
        return build_gap(args)
    if args.build_gap2:
        return build_gap(args, parts=round2_parts(args), out=args.gap2_out)
    if args.build_regression:
        return build_regression(args)
    if args.census:
        return census(args)
    if args.run:
        if args.out is None:
            parser.error("--run needs --out")
        if args.reuse_run:
            # Re-export exactly the parts of an earlier run (the seeded
            # sample must keep its membership between the before and the
            # after tree).
            earlier = read_jsonl(args.reuse_run)
            triples = [
                (row.get("source", "dev"), part_id, row["rel_path"])
                for part_id, row in earlier.items()
            ]
            rows = run_children(args, triples)
            for row, (source, part_id, rel_path) in zip(rows, triples):
                row.update(source=source, part_id=part_id, rel_path=rel_path)
            write_jsonl(args.out, rows)
            print(f"wrote {args.out}: {len(rows)} rows")
            return 0
        if args.population in ("gap", "round2"):
            parts = (
                read_parts(args.parts_csv)
                if args.population == "gap"
                else round2_parts(args)
            )
            if args.limit:
                parts = parts[: args.limit]
            triples = [(s, p, r) for s, p, r, _c in parts]
            rows = run_children(args, triples)
            for row, (_s, _p, _r, cls) in zip(rows, parts):
                row["structural_class"] = cls
        else:
            rows = run_regression(args)
        write_jsonl(args.out, rows)
        print(f"wrote {args.out}: {len(rows)} rows")
        return 0
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
