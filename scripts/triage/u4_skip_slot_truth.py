#!/usr/bin/env python3
"""Check the U4 curve-entry (skip slot) law against data the file itself writes.

A skip slot of the composite point region has no f32 words.  Two tests,
neither of which assumes the dup-prev law:

- **encoding**: every written point is compared with the point written
  before it.  The first word it writes is the first coordinate that
  changed (longest-common-prefix coding); a write that repeated it would
  show that the writer does not always use the shortest form.
- **twins**: two stores whose facet records have the same markers, loop
  counts and loop lengths, and whose points agree (after one translation)
  at every loop position written in both, encode the same loops.  Where
  one store skips a position and the other writes it, the written point
  is the coordinate of the skip.  The candidate laws (the previous
  written element, the next one, the one before the previous) are scored
  against it, and so is the ``dup_pin_oracle`` verdict for the same
  position.

Dev rows of the manifest only.  Run::

    PYTHONPATH=src python scripts/triage/u4_skip_slot_truth.py <corpus-root>

Writes ``docs/evidence/data/dyn-990-u4-twin-positions.csv`` and
``docs/evidence/data/dyn-990-u4-encoding-parts.csv``.
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import signal
import struct
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.brep import curves as brep_curves  # noqa: E402
from catpart.geometry import composite, curves, dup_pin_oracle  # noqa: E402
from catpart.geometry.export import build_export  # noqa: E402

DATA = ROOT / "docs/evidence/data"
POSITIONS = DATA / "dyn-990-u4-twin-positions.csv"
PARTS = DATA / "dyn-990-u4-encoding-parts.csv"
POSITION_FIELDS = (
    "sha12", "store", "record", "position", "slot", "marker", "normal",
    "twins", "twins_in_other_parts", "prev_ok", "next_ok", "prev2_ok",
    "max_residual", "oracle",
)
PART_FIELDS = (
    "sha12", "status", "regions", "writes", "repeated_first_word", "skips",
    "leading_skips",
)
#: Table value -> index of the first coordinate the write stores.
FIRST_AXIS = {0: 0, 3: 1, 2: 2}
MIN_COMMON = 8
MIN_DISTINCT = 6
LAWS = ("prev", "next", "prev2")
PART_TIMEOUT_S = 600


def node_regions(data):
    """Every distinct list-node point region of the file that decodes."""
    seen = set()
    pos = data.find(composite.NODE_MAGIC)
    while pos >= 0:
        end = data.find(composite.NODE_MAGIC, pos + 4)
        payload = bytes(data[pos + 4 : end if end >= 0 else len(data)])
        tok = payload.find(composite.LIST_TOKEN)
        if 0 <= tok <= 64:
            try:
                count, _ = composite.read_count(payload, tok + 5)
                if 0 < count <= composite.MAX_ELEMENT_COUNT:
                    elements, _info = composite.decode_region(payload, count)
                    key = tuple(elements)
                    if key not in seen:
                        seen.add(key)
                        yield key
            except (composite.ExportError, IndexError):
                pass
        pos = data.find(composite.NODE_MAGIC, pos + 1)


def encoding_counts(regions) -> dict[str, int]:
    out = dict.fromkeys(PART_FIELDS[2:], 0)
    for elements in regions:
        out["regions"] += 1
        prev = None
        for value, point in elements:
            if point is None:
                out["skips"] += 1
                out["leading_skips"] += prev is None
                continue
            if prev is not None:
                axis = FIRST_AXIS[value]
                out["writes"] += 1
                out["repeated_first_word"] += (
                    struct.pack("<f", point[axis]) == struct.pack("<f", prev[axis])
                )
            prev = point
    return out


class _Timeout(BaseException):
    pass


def _alarm(*_):
    raise _Timeout()


def capture_stores(path: Path):
    """``(stores, status)``: each skip-bearing store as the exporter reads it."""
    found = {}
    orig = composite.parse_strip_records

    def spy(data, lo, hi, count, elements=None):
        result = orig(data, lo, hi, count, elements)
        if elements is not None and any(p is None for _v, p in elements):
            records = tuple(
                (marker, normal is not None, tuple(counts), tuple(refs))
                for _o, marker, normal, counts, refs, _w in result[0]
            )
            if records:
                found[(tuple(elements), records)] = lo
        return result

    composite.parse_strip_records = spy
    signal.signal(signal.SIGALRM, _alarm)
    signal.alarm(PART_TIMEOUT_S)
    status = "ok"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            build_export(path, Path(tmp) / "out.ply")
    except _Timeout:
        status = "timeout"
    except composite.ExportError:
        status = "no-export"
    finally:
        signal.alarm(0)
        composite.parse_strip_records = orig
    return [(lo, els, recs) for (els, recs), lo in found.items()], status


def measure_part(job):
    sha, path = job
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, "sha-mismatch", None, []
    regions = list(node_regions(data))
    stores, status = [], "ok"
    if any(p is None for els in regions for _v, p in els):
        stores, status = capture_stores(Path(path))
    return sha, status, encoding_counts(regions), stores


def pin(elements, slot: int, law: str):
    """The coordinate ``law`` gives the skip at ``slot`` (or ``None``)."""
    step = 1 if law == "next" else -1
    left = 2 if law == "prev2" else 1
    i = slot + step
    while 0 <= i < len(elements):
        point = elements[i][1]
        if point is not None:
            left -= 1
            if not left:
                return point
        i += step
    return None


def residual(a, b, shift) -> float:
    return max(abs(a[i] + shift[i] - b[i]) for i in range(3))


def tolerance(point) -> float:
    """Room for the f32 rounding of one translated copy."""
    return 2 * max(2e-3, 3e-7 * max(map(abs, point)))


def layout_key(elements, records):
    return len(elements), tuple((m, c, len(r)) for m, _n, c, r in records)


def twin_truth(a, b):
    """``(shift, truths)`` when stores ``a`` and ``b`` encode the same loops.

    ``a`` and ``b`` are ``(elements, records)``.  ``truths`` lists
    ``(record, position, slot, written point of b)`` for the loop
    positions ``a`` skips and ``b`` writes.  ``None`` when the two are
    not twins: too little in common, or one shared position that differs.
    """
    (els_a, recs_a), (els_b, recs_b) = a, b
    common, skipped = [], []
    for ri, (ra, rb) in enumerate(zip(recs_a, recs_b)):
        for k, (x, y) in enumerate(zip(ra[3], rb[3])):
            if x >= len(els_a) or y >= len(els_b) or els_b[y][1] is None:
                continue
            if els_a[x][1] is None:
                skipped.append((ri, k, x, els_b[y][1]))
            else:
                common.append((els_a[x][1], els_b[y][1]))
    if len(common) < MIN_COMMON or len({p for p, _q in common}) < MIN_DISTINCT:
        return None
    shift = tuple(common[0][1][i] - common[0][0][i] for i in range(3))
    if any(residual(p, q, shift) > tolerance(q) for p, q in common):
        return None
    return shift, skipped


def score(stores):
    """``{(sha, store, record, position): row}`` over every twin pair.

    ``stores`` is ``[(sha, lo, elements, records)]``.
    """
    groups = collections.defaultdict(list)
    for store in stores:
        groups[layout_key(store[2], store[3])].append(store)
    rows = {}
    for group in groups.values():
        for i, (sha, lo, els, recs) in enumerate(group):
            for j, (other, _lo, els_b, recs_b) in enumerate(group):
                if i == j:
                    continue
                found = twin_truth((els, recs), (els_b, recs_b))
                if found is None:
                    continue
                shift, truths = found
                for ri, k, slot, truth in truths:
                    row = rows.setdefault((sha, lo, ri, k), {
                        "slot": slot, "marker": recs[ri][0], "normal": recs[ri][1],
                        "twins": 0, "other": 0, "max_residual": 0.0,
                        **dict.fromkeys(LAWS, 0),
                    })
                    row["twins"] += 1
                    row["other"] += sha != other
                    for law in LAWS:
                        point = pin(els, slot, law)
                        if point is None:
                            continue
                        gap = residual(point, truth, shift)
                        row[law] += gap <= tolerance(truth)
                        if law == "prev":
                            row["max_residual"] = max(row["max_residual"], gap)
    return rows


def oracle_verdicts(path: Path, stores, keys):
    """``{(store, record, position): verdict}`` of the dup-pin oracle."""
    data = path.read_bytes()
    cset = dup_pin_oracle.curve_set(
        brep_curves.iter_curve_records(data, 0, len(data)), data
    )
    by_store = {lo: (els, recs) for _sha, lo, els, recs in stores}
    out = {}
    for lo, ri, k in keys:
        els, recs = by_store[lo]
        marker, _normal, counts, refs = recs[ri]
        start = 0
        for count in counts:
            if start <= k < start + count:
                break
            start += count
        loop = list(refs[start : start + count])
        pins, _kinds = curves.pin_skips(els)
        verdicts = dup_pin_oracle.classify_loop_skips(loop, els, pins, cset)
        # One verdict per skip position, in loop order.
        positions = [n for n, ref in enumerate(loop) if els[ref][1] is None]
        out[(lo, ri, k)] = verdicts[positions.index(k - start)].verdict
    return out


def write_csv(path: Path, fields, rows) -> None:
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("corpus_root", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args(argv)
    with (ROOT / "manifests/corpus-manifest.csv").open(newline="") as fh:
        dev = [
            r for r in csv.DictReader(fh)
            if r["split"] == "dev" and r["kind"] == "part"
        ]
    jobs = [(r["sha256"], str(args.corpus_root / r["local_path"])) for r in dev]
    missing = [j for j in jobs if not Path(j[1]).is_file()]
    jobs = sorted((j for j in jobs if Path(j[1]).is_file()),
                  key=lambda j: -Path(j[1]).stat().st_size)
    with Pool(args.workers, maxtasksperchild=8) as pool:
        results = sorted(pool.map(measure_part, jobs, chunksize=1))

    parts = [{"sha12": s[:12], "status": "not-here"} for s, _p in missing]
    stores = []
    for sha, status, counts, found in results:
        parts.append({"sha12": sha[:12], "status": status, **(counts or {})})
        stores += [(sha, *store) for store in sorted(found, key=lambda s: s[0])]
    write_csv(PARTS, PART_FIELDS, sorted(parts, key=lambda r: r["sha12"]))

    rows = score(stores)
    paths = dict(jobs)
    by_sha = collections.defaultdict(list)
    for sha, lo, ri, k in rows:
        by_sha[sha].append((lo, ri, k))
    verdicts = {}
    for sha, keys in sorted(by_sha.items()):
        mine = [s for s in stores if s[0] == sha]
        for key, verdict in oracle_verdicts(Path(paths[sha]), mine, keys).items():
            verdicts[(sha, *key)] = verdict

    out = []
    for (sha, lo, ri, k), row in sorted(rows.items()):
        share = {
            law: "yes" if row[law] == row["twins"] else "mixed" if row[law] else "no"
            for law in LAWS
        }
        out.append({
            "sha12": sha[:12], "store": lo, "record": ri, "position": k,
            "slot": row["slot"], "marker": f"0x{row['marker']:02x}",
            "normal": "stored" if row["normal"] else "none",
            "twins": row["twins"], "twins_in_other_parts": row["other"],
            "prev_ok": share["prev"], "next_ok": share["next"],
            "prev2_ok": share["prev2"],
            "max_residual": f"{row['max_residual']:.6f}",
            "oracle": verdicts[(sha, lo, ri, k)],
        })
    write_csv(POSITIONS, POSITION_FIELDS, out)
    print(f"parts {len(parts)}, stores {len(stores)}, loop positions {len(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
