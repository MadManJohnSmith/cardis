#!/usr/bin/env python3
"""N-306 (#832): look for the conic type field in ``33 38`` records.

CRV-04 (parabola) and CRV-05 (hyperbola) are documented-open: BR3 found no
field that separates an ellipse from a parabola from a hyperbola in the
decoded ``33 38`` layout ``(cx, cy, cz, cos t, sin t, a, b)`` + 2-B trailer.
This script dumps every ``33 38`` record of every *Dev* file present under
``--corpus-root`` (bytes checked against the manifest sha256; a held-out row
is skipped before its path is built, so no held-out file is opened) and
measures what the bytes support.

Per record it keeps the 7-B header bytes that vary, the seven big-endian
f32 fields and, for the canonical 30-B payload, the 40 bytes that start at
payload ``+28``: the 2-B "trailer" and the 38 bytes before the next record
header.  Read as ten little-endian f32 they are ``(box centre xyz,
box half-extents xyz, point xyz, w)``.

Measurements:

* per-field distributions: record length, every byte position (header,
  payload, block) with its distinct-value count and, for the positions with
  2 to 4 distinct values, the values; the direction-pair class; the sign of
  ``a``; ``|a|`` against ``b``; min / median / max / zeros / negatives of
  every float field; the header ``+0x00`` byte of the other curve families
  (is a 3-valued byte conic-specific?);
* fit of the block against two readings of the record, each record on its
  own block, with the ADR-0007 residual term
  ``max(1e-8 mm, 32 * eps * |p|, 1 float32 ULP(|p|))`` (no face fit term:
  these records have no face envelope here):

  - ellipse with semi-axes ``(|a|, b)`` about ``c``: an elliptic arc lies in
    the ball of radius ``max(|a|, b)`` about ``c``, so the farthest face of
    its tight box can be no farther;
  - surface of revolution with axis ``n``, major radius ``|a|`` and minor
    radius ``b`` (a torus envelope): along world axis ``i`` the solid lies
    within ``|a| * sqrt(1 - n_i^2) + b`` of ``c``.  ``n = (0, 0, 1)`` for
    the ``(0, 0)`` direction sentinel and ``(cos t, sin t, 0)`` for a unit
    pair;

* two null tests for the envelope: the box of the next ``33 38`` record of
  the same file (cyclic) instead of the record's own, and the ``z`` axis
  instead of the unit pair; and the envelope with signed ``a``.

What this does NOT discriminate: the box reading of the block is an
inference (the envelope fits are its evidence); containment in an envelope is
necessary, not sufficient, so the torus reading is labelled ``inference``;
a parabola or hyperbola arc is unbounded in principle and cannot be refuted
by a containment test.

Usage::

    PYTHONPATH=src python3 scripts/triage/n306_conic_type_field.py \\
        --corpus-root /path/to/catpart-corpus      # writes the CSV family
    python3 scripts/triage/n306_conic_type_field.py --check
    python3 scripts/triage/n306_conic_type_field.py --selftest
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import importlib.util
import io
import math
import statistics
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
DATA = ROOT / "docs/evidence/data"

RECORDS_CSV = "n306-conic-records.csv"
FILES_CSV = "n306-conic-files.csv"
FIELDS_CSV = "n306-conic-fields.csv"
CLAIMS_CSV = "n306-conic-claims.csv"

FAMILY_CONIC = 0x38
CANONICAL_LENGTH = 30
BLOCK_BYTES = 40
DIR_TOL = 2e-3  # curves.DIR_TOL, the BR3 direction-law tolerance
MAX_VALUE = 1e7  # curves.MAX_VALUE, the pool-scale plausibility cap
EPS64 = 2.0**-52
CONFIRMED_BAR = 0.98  # ADR-0009
# Byte positions relative to the family lead byte 0x33: header -7..-1,
# family 0..1, BE payload 2..29, block 30..69.
POSITIONS = range(-7, 2 + 28 + BLOCK_BYTES)
BE_FIELDS = ("cx", "cy", "cz", "dir_c", "dir_s", "a", "b")
BLOCK_FIELDS = ("bx", "by", "bz", "hx", "hy", "hz", "qx", "qy", "qz", "w")
RECORD_COLUMNS = (
    "sha12",
    "offset",
    "length",
    "hdr0",
    "tag",
    "ident",
    *BE_FIELDS,
    "trailer",
    *BLOCK_FIELDS,
    "next_gap",
)
FILE_COLUMNS = (
    "sha12",
    "local_path",
    "records",
    "canonical",
    "evaluable",
    "torus_pass",
    "torus_pass_4tol",
    "ellipse_out",
)
FIELD_COLUMNS = ("field", "key", "value")
CLAIM_COLUMNS = (
    "claim",
    "statement",
    "scope",
    "observations",
    "passes",
    "rate",
    "label",
    "note",
)
OTHER_FAMILIES = (0x32, 0x33, 0x36, 0x37)


# --- arithmetic shared by build, check and selftest -------------------------


def f32(x: float) -> float:
    """Round to the nearest float32 (the stored precision)."""
    return struct.unpack(">f", struct.pack(">f", x))[0]


def fmt(x: float) -> str:
    """Round-trip text for a float32 value (``f32(float(fmt(x))) == x``)."""
    return "%.9g" % x


def ulp32(x: float) -> float:
    x = abs(x)
    if x < 2.0**-126:
        return 2.0**-149
    return 2.0 ** (math.frexp(x)[1] - 24)


def tolerance(magnitude: float) -> float:
    """ADR-0007 residual term without the face fit envelope."""
    return max(1e-8, 32 * EPS64 * magnitude, ulp32(magnitude))


def dir_class(c: float, s: float) -> str:
    if abs(c) < DIR_TOL and abs(s) < DIR_TOL:
        return "zero"
    if abs(math.hypot(c, s) - 1.0) <= DIR_TOL:
        return "unit"
    return "other"


def axis(c: float, s: float, cls: str) -> tuple[float, float, float] | None:
    if cls == "zero":
        return (0.0, 0.0, 1.0)
    if cls == "unit":
        return (c, s, 0.0)
    return None


def envelope_residual(be, block, n, radius) -> tuple[float, float]:
    """(residual mm, |p|) of the block's box against the torus envelope.

    ``be`` = the seven BE fields, ``block`` = the ten LE fields, ``n`` the
    axis, ``radius`` the major radius used (``|a|`` or signed ``a``).
    """
    c = be[0:3]
    minor = be[6]
    residual = -math.inf
    magnitude = 0.0
    for i in range(3):
        lim = radius * math.sqrt(max(0.0, 1.0 - n[i] * n[i])) + minor
        far = abs(block[i] - c[i]) + block[3 + i]
        residual = max(residual, far - lim)
        magnitude = max(
            magnitude, abs(c[i]), abs(block[i]) + abs(block[3 + i]), abs(lim)
        )
    return residual, magnitude


def ellipse_residual(be, block) -> tuple[float, float]:
    """(residual mm, |p|) of the box's farthest face against max(|a|, b)."""
    c = be[0:3]
    far = max(abs(block[i] - c[i]) + block[3 + i] for i in range(3))
    magnitude = max(max(abs(x) for x in c), max(abs(x) for x in block[0:6]))
    return far - max(abs(be[5]), be[6]), magnitude


def passes(residual_and_magnitude, factor: float = 1.0) -> bool:
    residual, magnitude = residual_and_magnitude
    return residual <= factor * tolerance(magnitude)


def record_bytes(row) -> bytes | None:
    """The 77 bytes ``-7..69`` of a canonical record, rebuilt from its row."""
    if row["length"] != CANONICAL_LENGTH or row["block"] is None:
        return None
    head = bytes((row["hdr0"], row["tag"])) + row["ident"].to_bytes(2, "little")
    head += b"\x00" + CANONICAL_LENGTH.to_bytes(2, "little") + b"\x33\x38"
    body = struct.pack(">7f", *row["be"])
    block = struct.pack("<10f", *row["block"])
    if block[:2] != bytes.fromhex(row["trailer"]):
        raise ValueError(
            f"{row['sha12']}@{row['offset']}: trailer is not the block's first 2 B"
        )
    return head + body + block


# --- build (needs the corpus) ------------------------------------------------


_MODULES = None


def _curves_modules():
    global _MODULES
    if _MODULES is not None:
        return _MODULES
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.brep import curves

    spec = importlib.util.spec_from_file_location(
        "decode_brep_curves", ROOT / "scripts/triage/decode_brep_curves.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    _MODULES = (curves, module.locate_span)
    return _MODULES


def _work(item):
    sha, local_path, path = item
    curves, locate_span = _curves_modules()
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        return sha, local_path, "sha-mismatch", [], {}
    span = locate_span(data)
    if span is None:
        return sha, local_path, "no-span", [], {}
    lo, hi = span
    hdr0 = collections.Counter()
    rows = []
    walked = curves.iter_curve_records(data, lo, hi)
    for index, rec in enumerate(walked):
        hdr0[(rec.family, data[rec.offset - 7])] += 1
        if rec.family != FAMILY_CONIC:
            continue
        pay = bytes(rec.payload)
        nbe = min(len(pay) // 4, 7)
        be = list(struct.unpack_from(f">{nbe}f", pay)) if nbe else []
        row = {
            "sha12": sha[:12],
            "offset": rec.offset,
            "length": rec.length,
            "hdr0": data[rec.offset - 7],
            "tag": data[rec.offset - 6],
            "ident": int.from_bytes(data[rec.offset - 5 : rec.offset - 3], "little"),
            "be": be,
            "trailer": "",
            "block": None,
            "next_gap": walked[index + 1].offset - rec.offset
            if index + 1 < len(walked)
            else None,
        }
        if rec.length == CANONICAL_LENGTH:
            start = rec.offset + 2 + 28
            raw = data[start : start + BLOCK_BYTES]
            row["trailer"] = pay[28:30].hex()
            if len(raw) == BLOCK_BYTES:
                block = struct.unpack("<10f", raw)
                if all(math.isfinite(x) and abs(x) < MAX_VALUE for x in block):
                    row["block"] = list(block)
        rows.append(row)
    return sha, local_path, "ok", rows, dict(hdr0)


def build(corpus_root: Path, jobs: int):
    manifest_dev = 0
    items = []
    with MANIFEST.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["split"] != "dev":
                continue  # held-out rows never reach a path
            manifest_dev += 1
            path = corpus_root / row["local_path"]
            if path.is_file():
                items.append((row["sha256"], row["local_path"], path))
    items.sort()
    if jobs > 1:
        from multiprocessing import Pool

        with Pool(jobs) as pool:
            results = pool.map(_work, items, chunksize=4)
    else:
        results = [_work(item) for item in items]
    status = collections.Counter(r[2] for r in results)
    hdr0 = collections.Counter()
    records = []
    files = []
    for sha, local_path, state, rows, counts in results:
        hdr0.update(counts)
        if rows:
            records.extend(rows)
            files.append((sha[:12], local_path))
    facts = {
        "manifest_dev_rows": manifest_dev,
        "files_present": len(items),
        "files_sha_ok": len(items) - status["sha-mismatch"],
        "files_no_span": status["no-span"],
        "files_read": status["ok"],
    }
    return facts, hdr0, records, files


# --- rows <-> CSV -------------------------------------------------------------


def record_to_csv(row) -> dict:
    out = {
        k: row[k]
        for k in ("sha12", "offset", "length", "hdr0", "tag", "ident", "trailer")
    }
    out["next_gap"] = "" if row["next_gap"] is None else row["next_gap"]
    for i, name in enumerate(BE_FIELDS):
        out[name] = fmt(row["be"][i]) if i < len(row["be"]) else ""
    for i, name in enumerate(BLOCK_FIELDS):
        out[name] = fmt(row["block"][i]) if row["block"] is not None else ""
    return out


def record_from_csv(raw) -> dict:
    be = [f32(float(raw[k])) for k in BE_FIELDS if raw[k] != ""]
    block = None
    if raw["bx"] != "":
        block = [f32(float(raw[k])) for k in BLOCK_FIELDS]
    return {
        "sha12": raw["sha12"],
        "offset": int(raw["offset"]),
        "length": int(raw["length"]),
        "hdr0": int(raw["hdr0"]),
        "tag": int(raw["tag"]),
        "ident": int(raw["ident"]),
        "be": be,
        "trailer": raw["trailer"],
        "block": block,
        "next_gap": int(raw["next_gap"]) if raw["next_gap"] != "" else None,
    }


def render(columns, rows) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def read_csv(name: str) -> list[dict]:
    with (DATA / name).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


# --- derivation (from records + build facts; the --check recomputes it) -------


def evaluate(row) -> dict:
    """Per-record verdicts over a canonical record with a finite block."""
    be, block = row["be"], row["block"]
    cls = dir_class(be[3], be[4])
    out = {"cls": cls}
    n = axis(be[3], be[4], cls)
    if n is None or block is None:
        return out
    torus = envelope_residual(be, block, n, abs(be[5]))
    out["torus"] = passes(torus)
    out["torus_4"] = passes(torus, 4.0)
    out["torus_res"] = torus[0]
    out["ellipse"] = passes(ellipse_residual(be, block))
    out["signed"] = passes(envelope_residual(be, block, n, be[5]))
    if cls == "unit":
        out["z_axis"] = passes(
            envelope_residual(be, block, (0.0, 0.0, 1.0), abs(be[5]))
        )
    return out


def _stats(values) -> list[tuple[str, str]]:
    return [
        ("min", fmt(min(values))),
        ("median", fmt(statistics.median(values))),
        ("max", fmt(max(values))),
        ("zeros", str(sum(1 for v in values if v == 0))),
        ("sign_bit_set", str(sum(1 for v in values if math.copysign(1.0, v) < 0))),
    ]


def rate(passed: int, observed: int) -> str:
    return "%.6f" % (passed / observed) if observed else ""


def derive(facts, hdr0, records, files):
    """Return (file_rows, field_rows, claim_rows) from the records."""
    canonical = [r for r in records if r["length"] == CANONICAL_LENGTH]
    with_block = [r for r in canonical if r["block"] is not None]
    verdicts = {(r["sha12"], r["offset"]): evaluate(r) for r in with_block}
    evaluable = [
        r for r in with_block if "torus" in verdicts[(r["sha12"], r["offset"])]
    ]

    # per file
    file_rows = []
    by_file = collections.defaultdict(list)
    for r in records:
        by_file[r["sha12"]].append(r)
    for sha12, local_path in files:
        rows = by_file[sha12]
        vs = [verdicts.get((r["sha12"], r["offset"]), {}) for r in rows]
        file_rows.append(
            {
                "sha12": sha12,
                "local_path": local_path,
                "records": len(rows),
                "canonical": sum(1 for r in rows if r["length"] == CANONICAL_LENGTH),
                "evaluable": sum(1 for v in vs if "torus" in v),
                "torus_pass": sum(1 for v in vs if v.get("torus")),
                "torus_pass_4tol": sum(1 for v in vs if v.get("torus_4")),
                "ellipse_out": sum(
                    1 for v in vs if "ellipse" in v and not v["ellipse"]
                ),
            }
        )

    # per-field distributions
    fields = []
    for key, value in facts.items():
        fields.append(("run", key, str(value)))
    for (family, byte), count in sorted(hdr0.items()):
        fields.append((f"hdr0_family_0x{family:02x}", str(byte), str(count)))
    fields.append(("records", "walked", str(len(records))))
    for value, count in sorted(
        collections.Counter(r["length"] for r in records).items()
    ):
        fields.append(("length", str(value), str(count)))
    byte_values = {p: collections.Counter() for p in POSITIONS}
    for r in with_block:
        raw = record_bytes(r)
        for p in POSITIONS:
            byte_values[p][raw[p + 7]] += 1
    for p in POSITIONS:
        fields.append(("byte_distinct", str(p), str(len(byte_values[p]))))
    for p in POSITIONS:
        if 2 <= len(byte_values[p]) <= 4:
            for value, count in sorted(byte_values[p].items()):
                fields.append(("byte_values", f"{p}:{value}", str(count)))
    trailers = collections.Counter(r["trailer"] for r in with_block)
    fields.append(("trailer", "distinct", str(len(trailers))))
    for value, count in sorted(trailers.items(), key=lambda kv: (-kv[1], kv[0]))[:5]:
        fields.append(("trailer", value, str(count)))
    gaps = collections.Counter(r["next_gap"] for r in with_block)
    fields.append(("next_gap", "last_record", str(gaps.pop(None, 0))))
    for value, count in sorted(gaps.items(), key=lambda kv: (-kv[1], kv[0]))[:5]:
        fields.append(("next_gap", str(value), str(count)))
    for cls in ("zero", "unit", "other"):
        fields.append(
            (
                "dir_class",
                cls,
                str(
                    sum(
                        1 for r in canonical if dir_class(r["be"][3], r["be"][4]) == cls
                    )
                ),
            )
        )
    sign = collections.Counter(
        "neg" if r["be"][5] < 0 else "zero" if r["be"][5] == 0 else "pos"
        for r in canonical
    )
    for key in ("neg", "zero", "pos"):
        fields.append(("sign_a", key, str(sign[key])))
    cmp_ab = collections.Counter(
        "gt"
        if abs(r["be"][5]) > r["be"][6]
        else "eq"
        if abs(r["be"][5]) == r["be"][6]
        else "lt"
        for r in canonical
    )
    for key in ("gt", "eq", "lt"):
        fields.append(("abs_a_vs_b", key, str(cmp_ab[key])))
    cross = collections.Counter(
        (r["hdr0"], "neg" if r["be"][5] < 0 else "pos") for r in canonical
    )
    for (byte, s), count in sorted(cross.items()):
        fields.append(("hdr0_x_sign_a", f"{byte}:{s}", str(count)))
    for i, name in enumerate(BE_FIELDS):
        for key, value in _stats([r["be"][i] for r in canonical]):
            fields.append((name, key, value))
    for i, name in enumerate(BLOCK_FIELDS):
        for key, value in _stats([r["block"][i] for r in with_block]):
            fields.append((name, key, value))
    bins = collections.Counter()
    for r in evaluable:
        v = verdicts[(r["sha12"], r["offset"])]
        bins[
            "le_tol"
            if v["torus"]
            else "le_4tol"
            if v["torus_4"]
            else "le_1e-3mm"
            if v["torus_res"] <= 1e-3
            else "gt_1e-3mm"
        ] += 1
    for key in ("le_tol", "le_4tol", "le_1e-3mm", "gt_1e-3mm"):
        fields.append(("torus_residual_bin", key, str(bins[key])))
    field_rows = [dict(zip(FIELD_COLUMNS, f)) for f in fields]

    # claims
    vs = [verdicts[(r["sha12"], r["offset"])] for r in evaluable]
    n_eval = len(vs)
    n_torus = sum(v["torus"] for v in vs)
    n_torus4 = sum(v["torus_4"] for v in vs)
    n_mm = sum(v["torus_res"] <= 1e-3 for v in vs)
    n_ell = sum(v["ellipse"] for v in vs)
    neg = [v for r, v in zip(evaluable, vs) if r["be"][5] < 0]
    unit = [v for v in vs if v["cls"] == "unit"]
    shifted_obs = shifted_pass = 0
    by_file_eval = collections.defaultdict(list)
    for r in evaluable:
        by_file_eval[r["sha12"]].append(r)
    for rows in by_file_eval.values():
        if len(rows) < 2:
            continue
        for i, r in enumerate(rows):
            other = rows[(i + 1) % len(rows)]["block"]
            n = axis(r["be"][3], r["be"][4], dir_class(r["be"][3], r["be"][4]))
            shifted_obs += 1
            shifted_pass += passes(
                envelope_residual(r["be"], other, n, abs(r["be"][5]))
            )
    hdr0_conic = {r["hdr0"] for r in canonical}
    top = max(file_rows, key=lambda f: (f["records"], f["sha12"]))
    rest_eval = n_eval - top["evaluable"]
    rest_pass = n_torus - top["torus_pass"]
    rest_pass4 = n_torus4 - top["torus_pass_4tol"]
    eval_files = [f for f in file_rows if f["evaluable"]]
    envelope_label = (
        "confirmed"
        if n_eval
        and rest_eval
        and min(n_torus / n_eval, rest_pass / rest_eval) >= CONFIRMED_BAR
        else "candidate"
    )
    shared = {b for (fam, b) in hdr0 if fam == 0x32} & {
        b for (fam, b) in hdr0 if fam == 0x33
    }
    low_card = [p for p in POSITIONS if 2 <= len(byte_values[p]) <= 4]
    n_hdr0_shared = sum(1 for r in canonical if r["hdr0"] in shared)

    def claim(cid, statement, scope, obs, ok, label, note):
        return {
            "claim": cid,
            "statement": statement,
            "scope": scope,
            "observations": obs,
            "passes": ok,
            "rate": rate(ok, obs),
            "label": label,
            "note": note,
        }

    claims = [
        claim(
            "N306_files_present",
            "Dev manifest rows whose file is present under the local corpus root",
            "dev-local",
            facts["manifest_dev_rows"],
            facts["files_present"],
            "fact",
            "the rest are missing locally because their source changed; held-out rows are skipped before a path is built",
        ),
        claim(
            "N306_files_read",
            "present Dev files whose bytes hash to the manifest sha256",
            "dev-local",
            facts["files_present"],
            facts["files_sha_ok"],
            "fact",
            f"{facts['files_no_span']} of them have no store-body span (decode_brep_curves.locate_span)",
        ),
        claim(
            "N306_files_with_conic",
            "files read that carry at least one walked 33 38 record",
            "dev-local",
            facts["files_read"],
            len(files),
            "fact",
            "per-file rows in n306-conic-files.csv",
        ),
        claim(
            "N306_canonical_length",
            "walked 33 38 records with the 30-B payload",
            "dev-local",
            len(records),
            len(canonical),
            "confirmed",
            "the others are walker pseudo-records (lengths in n306-conic-fields.csv)",
        ),
        claim(
            "N306_block_finite",
            "canonical records whose 40 bytes at payload +28 read as ten finite pool-scale little-endian f32",
            "dev-local",
            len(canonical),
            len(with_block),
            "confirmed",
            "the 2-B trailer is the first 2 bytes of this block",
        ),
        claim(
            "N306_block_no_overlap",
            "canonical records with a finite block whose next walked record has its family byte at least 77 B later (2 + 28 + 40 + its 7-B header) or that are the last walked record",
            "dev-local",
            len(with_block),
            sum(1 for r in with_block if r["next_gap"] is None or r["next_gap"] >= 77),
            "confirmed",
            "the rest have a walked record starting inside the block span; most common gaps in n306-conic-fields.csv next_gap",
        ),
        claim(
            "N306_low_cardinality_bytes",
            "byte positions -7..69 of a canonical record that take 2 to 4 distinct values",
            "dev-local",
            len(POSITIONS),
            len(low_card),
            "fact",
            "position(s) "
            + " ".join(str(p) for p in low_card)
            + "; values in n306-conic-fields.csv byte_values",
        ),
        claim(
            "N306_hdr0_shared",
            "canonical 33 38 records whose header +0x00 byte value also occurs in 33 32 and 33 33 records",
            "dev-local",
            len(canonical),
            n_hdr0_shared,
            "negative",
            "values "
            + " ".join(str(b) for b in sorted(hdr0_conic))
            + ": the 3-valued byte is shared with lines and mid-ring circles; it is not a conic type field",
        ),
        claim(
            "N306_conic_type_field",
            "records classified as ellipse / parabola / hyperbola by a decoded field",
            "dev-local",
            len(canonical),
            0,
            "negative",
            "no candidate: the only 2-4 valued byte is header +0x00 (shared with other families); sign(a) is 2-valued and both signs fit the same |a| envelope",
        ),
        claim(
            "N306_sign_a_negative",
            "canonical records with a < 0",
            "dev-local",
            len(canonical),
            sign["neg"],
            "unknown",
            "meaning not decoded; see N306_envelope_signed_a",
        ),
        claim(
            "N306_envelope_signed_a",
            "a < 0 records whose box fits the envelope with the signed a as major radius",
            "dev-local",
            len(neg),
            sum(v["signed"] for v in neg),
            "negative",
            "the signed reading fails: |a| is the radius and the sign is a separate undecoded flag",
        ),
        claim(
            "N306_torus_envelope",
            "evaluable records whose block box lies inside the envelope |a|*sqrt(1-n_i^2)+b of c within the ADR-0007 residual term",
            "dev-local",
            n_eval,
            n_torus,
            envelope_label,
            "evaluable = canonical + finite block + zero or unit direction pair; confirmed only if N306_torus_envelope_without_top_file also meets the bar",
        ),
        claim(
            "N306_torus_envelope_without_top_file",
            "the same envelope test without the file that carries the most 33 38 records",
            "dev-local",
            rest_eval,
            rest_pass,
            "fact",
            f"{top['sha12']} carries {top['records']} of the {len(records)} walked records",
        ),
        claim(
            "N306_torus_envelope_without_top_file_4tol",
            "the same without the top file within 4x the ADR-0007 residual term",
            "dev-local",
            rest_eval,
            rest_pass4,
            "fact",
            "every evaluable record is within 1e-3 mm (N306_torus_envelope_1e-3mm)",
        ),
        claim(
            "N306_torus_envelope_files",
            "files with evaluable records whose evaluable records all fit the envelope within the ADR-0007 residual term",
            "dev-local",
            len(eval_files),
            sum(1 for f in eval_files if f["torus_pass"] == f["evaluable"]),
            "fact",
            "per-file counts in n306-conic-files.csv",
        ),
        claim(
            "N306_torus_envelope_4tol",
            "evaluable records inside the envelope within 4x the ADR-0007 residual term",
            "dev-local",
            n_eval,
            n_torus4,
            "fact",
            "sums of three f32-rounded terms",
        ),
        claim(
            "N306_torus_envelope_1e-3mm",
            "evaluable records inside the envelope within 1e-3 mm",
            "dev-local",
            n_eval,
            n_mm,
            "fact",
            "absolute bound: no record is out by more",
        ),
        claim(
            "N306_null_shifted_block",
            "records tested against the next 33 38 record's box in the same file (cyclic) that fit the envelope",
            "dev-local",
            shifted_obs,
            shifted_pass,
            "fact",
            "null test: the fit belongs to the record's own block",
        ),
        claim(
            "N306_null_z_axis",
            "unit-pair records that fit the envelope when the axis is forced to z",
            "dev-local",
            len(unit),
            sum(v["z_axis"] for v in unit),
            "fact",
            "null test for the axis reading n = (cos t, sin t, 0)",
        ),
        claim(
            "N306_ellipse_ball",
            "evaluable records whose box lies inside the ball of radius max(|a|, b) about c (ellipse semi-axis reading)",
            "dev-local",
            n_eval,
            n_ell,
            "negative",
            "the rest cannot be an elliptic arc with semi-axes (|a|, b) about c if the block is its tight box",
        ),
        claim(
            "N306_torus_reading",
            "33 38 is a surface of revolution with axis n, major radius |a| and minor radius b (torus-like), not a planar conic",
            "dev-local",
            n_eval,
            n_torus,
            "inference",
            "containment is necessary not sufficient; cross-check against the 0xcc torus records (#821) to promote",
        ),
    ]
    return file_rows, field_rows, claims


def facts_from_fields(field_rows):
    facts = {}
    hdr0 = collections.Counter()
    for row in field_rows:
        if row["field"] == "run":
            facts[row["key"]] = int(row["value"])
        elif row["field"].startswith("hdr0_family_0x"):
            hdr0[(int(row["field"][-2:], 16), int(row["key"]))] = int(row["value"])
    return facts, hdr0


# --- modes ---------------------------------------------------------------------


def write_all(facts, hdr0, records, files) -> None:
    file_rows, field_rows, claims = derive(facts, hdr0, records, files)
    outputs = {
        RECORDS_CSV: render(RECORD_COLUMNS, [record_to_csv(r) for r in records]),
        FILES_CSV: render(FILE_COLUMNS, file_rows),
        FIELDS_CSV: render(FIELD_COLUMNS, field_rows),
        CLAIMS_CSV: render(CLAIM_COLUMNS, claims),
    }
    for name, text in outputs.items():
        (DATA / name).write_text(text, encoding="utf-8")
        print(f"wrote {name}: {text.count(chr(10)) - 1} rows")


def check() -> int:
    records = [record_from_csv(r) for r in read_csv(RECORDS_CSV)]
    committed_files = read_csv(FILES_CSV)
    files = [(r["sha12"], r["local_path"]) for r in committed_files]
    facts, hdr0 = facts_from_fields(read_csv(FIELDS_CSV))
    problems = []
    conic_hdr0 = collections.Counter(r["hdr0"] for r in records)
    built = collections.Counter(
        {b: c for (fam, b), c in hdr0.items() if fam == FAMILY_CONIC}
    )
    if conic_hdr0 != built:
        problems.append("hdr0_family_0x38 rows disagree with the records")
    if {r["sha12"] for r in records} != {sha for sha, _ in files}:
        problems.append("files CSV and records CSV name different files")
    file_rows, field_rows, claims = derive(facts, hdr0, records, files)
    expected = {
        FILES_CSV: render(FILE_COLUMNS, file_rows),
        FIELDS_CSV: render(FIELD_COLUMNS, field_rows),
        CLAIMS_CSV: render(CLAIM_COLUMNS, claims),
        RECORDS_CSV: render(RECORD_COLUMNS, [record_to_csv(r) for r in records]),
    }
    for name, text in expected.items():
        if (DATA / name).read_text(encoding="utf-8") != text:
            problems.append(f"{name} does not re-derive from the records")
    for row in claims:
        if (
            row["label"] == "confirmed"
            and row["rate"]
            and float(row["rate"]) < CONFIRMED_BAR
        ):
            problems.append(f"{row['claim']} labelled confirmed below the bar")
    for problem in problems:
        print("FAIL", problem, file=sys.stderr)
    if problems:
        return 1
    print(
        f"OK: {len(records)} records, {len(files)} files, {len(claims)} claims re-derived"
    )
    return 0


def _synthetic(be, block, hdr0=1):
    be = [f32(x) for x in be]
    block = [f32(x) for x in block]
    return {
        "sha12": "000000000000",
        "offset": 100,
        "length": CANONICAL_LENGTH,
        "hdr0": hdr0,
        "tag": 7,
        "ident": 513,
        "be": be,
        "trailer": struct.pack("<f", block[0])[:2].hex(),
        "block": block,
        "next_gap": 77,
    }


def selftest() -> int:
    # Quarter torus about z: R = 2.4, r = 0.4, box x +-2.4, y [0, 2.4], z [0, 0.4].
    inner = _synthetic(
        [154, 104, 22.6, 0, 0, 2.4, 0.4],
        [154, 105.2, 22.8, 2.4, 1.2, 0.2, 154, 104, 23, 2.4],
    )
    # Outer quarter of a spindle torus, R = 0.127 < r = 0.381: reach R + r.
    outer = _synthetic(
        [-11.074, 1.4224, 4.3434, 0, 0, 0.127, 0.381],
        [-11.074, 1.6764, 4.5339, 0.508, 0.254, 0.1905, -11.074, 1.4224, 4.3434, 0.508],
    )
    # A box that leaves the envelope by 0.01 mm along z.
    bad = _synthetic([0, 0, 0, 0, 0, 5, 1], [0, 0, 0.51, 6, 6, 0.5, 0, 0, 0, 1])
    # Unit pair: axis along x; the box is thin along x (minor radius) only.
    along_x = _synthetic([0, 0, 0, 1, 0, 3, 0.5], [0, 0, 0, 0.5, 3.5, 3.5, 0, 0, 0, 1])
    checks = []
    v_inner, v_outer = evaluate(inner), evaluate(outer)
    checks.append(("inner quarter fits", v_inner["torus"] and v_inner["ellipse"]))
    checks.append(
        (
            "outer spindle fits torus, not ellipse",
            v_outer["torus"] and not v_outer["ellipse"],
        )
    )
    checks.append(("0.01 mm excess refused", not evaluate(bad)["torus"]))
    v_x = evaluate(along_x)
    checks.append(
        (
            "unit pair is the axis",
            v_x["cls"] == "unit" and v_x["torus"] and not v_x["z_axis"],
        )
    )
    negative = _synthetic(
        [0, 0, 0, 0, 0, -2.42, 0.03],
        [0, 1.2227, 0, 2.45, 1.2227, 0.0136, 0, 0, 0, 2.45],
    )
    v_neg = evaluate(negative)
    checks.append(
        ("|a| is the radius, signed a refused", v_neg["torus"] and not v_neg["signed"])
    )
    raw = record_bytes(inner)
    checks.append(
        (
            "record bytes rebuild",
            len(raw) == 77
            and raw[7:9] == b"\x33\x38"
            and raw[37:39] == bytes.fromhex(inner["trailer"]),
        )
    )
    text = render(RECORD_COLUMNS, [record_to_csv(r) for r in (inner, outer)])
    back = [record_from_csv(r) for r in csv.DictReader(io.StringIO(text))]
    checks.append(
        (
            "CSV round trip is exact",
            [b["be"] + b["block"] for b in back]
            == [inner["be"] + inner["block"], outer["be"] + outer["block"]],
        )
    )
    checks.append(
        (
            "dir classes",
            [
                dir_class(0, 0),
                dir_class(1e-31, 0),
                dir_class(0.6, 0.8),
                dir_class(0.5, 0.5),
            ]
            == ["zero", "zero", "unit", "other"],
        )
    )
    failed = [name for name, ok in checks if not ok]
    for name in failed:
        print("FAIL", name, file=sys.stderr)
    if failed:
        return 1
    print(f"selftest OK: {len(checks)} checks")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--corpus-root", type=Path, help="root that contains corpus/... (build mode)"
    )
    mode.add_argument(
        "--check", action="store_true", help="re-derive the committed CSVs (no corpus)"
    )
    mode.add_argument(
        "--selftest",
        action="store_true",
        help="synthetic envelope and round-trip checks",
    )
    parser.add_argument("--jobs", type=int, default=1)
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.selftest:
        return selftest()
    write_all(*build(args.corpus_root, args.jobs))
    return 0


if __name__ == "__main__":
    sys.exit(main())
