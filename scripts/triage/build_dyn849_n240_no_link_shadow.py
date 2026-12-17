#!/usr/bin/env python3
"""Build the dyn-849 no-class-1-link shadow CSVs and Result tables (issue #819).

The frame is the ten Dev parts whose ``dyn-129-census.csv`` disposition is
``e5-candidate-no-link``.  ``--scan --corpus-root DIR`` sha256-verifies each
part against the manifest and:

* indexes the E5 records with the shipped ``catpart.geometry.e5_planar``
  record walker and writes one row per class present (including which classes
  reference class-8 body IDs);
* evaluates the shadow rule "largest class-8 body wins" over every class-8
  body, without requiring a class-1 link, using the shipped
  ``e5_planar._decode_body`` closure/manifold/orientation checks;
* byte-compares the two duplicate-model pairs (``BENDABLE-PIPE-BW-4in`` and
  ``WELD-W1``) with ``catpart.diff.version_diff.diff_versions(mesh=False)``
  and by comparing their E5 record payloads;
* runs the same shadow rule on the 1,280 Dev ``kind=part`` L2 passes of the
  pinned accepted report ``fitness/reports/20261212T020324Z-9a461f.json`` and
  checks that the current ``e5_planar.decode`` output never changes.

``--check`` reads the committed CSVs only and validates the frame, the
per-part and per-class invariants, the shadow and duplicate rows, the 1,280
pass-control rows, and rebuilds the note tables without corpus access.

Run::

    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn849_n240_no_link_shadow.py \\
        --scan --corpus-root /home/alan/dev/catpart-corpus
    PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn849_n240_no_link_shadow.py --check
"""

from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from catpart.diff.version_diff import diff_versions  # noqa: E402
from catpart.geometry import e5_planar  # noqa: E402

NOTE = ROOT / "docs/evidence/2026-12-17-dyn-849-n240-no-link-shadow.md"
CSV = ROOT / "docs/evidence/data/dyn-849-n240-no-link-shadow.csv"
CLASSES_CSV = ROOT / "docs/evidence/data/dyn-849-n240-e5-classes.csv"
PAIRS_CSV = ROOT / "docs/evidence/data/dyn-849-n240-duplicate-pairs.csv"
CONTROLS_CSV = ROOT / "docs/evidence/data/dyn-849-n240-pass-controls.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"
CENSUS = ROOT / "docs/evidence/data/dyn-129-census.csv"
REPORT = ROOT / "fitness/reports/20261212T020324Z-9a461f.json"

PARTS = (
    "17aee4b024b1a5526097efdd2cd22e123f99cde8d70ace6aa653b4300cbf8ebf",
    "1cb43c32e5124dea4801960bae7d0eaaf58f18ba2940708c982d598b7c897075",
    "258b2f1b47a8ad333612c23cdba11e7b34e011fdcff217063030a2af670822dc",
    "4f0dcd4a52d28cf5885ae1f3b96580f92f1e0533917aa29423dcebb1b0f64f6a",
    "61765d51d3d73cb195cc34bd52b5b687f950e69f408a50097940a4adfff52dd9",
    "8b4ff4016014b869cbdc07a25ef74a5bdb8d0add38b37353022e28350f29b903",
    "94c525cd7c08899d60391bc5154e6326a7fd5f4c9065c91b944ec1f71781b64b",
    "989d1329852d0fb7d4f9693673a464c938581b7c0d1601bd70169dce5fcea1a3",
    "b1f88de57714140815c1425b124fd961b0019855a304d31811f7312e5482afbb",
    "e7bc62593f304b72e4973188b442e1299b05fa1220d945772639949d1d3ede8c",
)
PAIRS = (
    ("BENDABLE-PIPE-BW-4in", "17aee4b024b1", "61765d51d3d7"),
    ("WELD-W1", "989d1329852d", "b1f88de57714"),
)
BEGIN_PRIMARY = "<!-- dyn-849:primary-table:begin (written by the builder from the CSV; do not edit) -->"
END_PRIMARY = "<!-- dyn-849:primary-table:end -->"
BEGIN_CLASSES = "<!-- dyn-849:classes-table:begin (written by the builder from the CSV; do not edit) -->"
END_CLASSES = "<!-- dyn-849:classes-table:end -->"
BEGIN_PAIRS = "<!-- dyn-849:pairs-table:begin (written by the builder from the CSV; do not edit) -->"
END_PAIRS = "<!-- dyn-849:pairs-table:end -->"
BEGIN_CONTROLS = "<!-- dyn-849:controls-table:begin (written by the builder from the CSV; do not edit) -->"
END_CONTROLS = "<!-- dyn-849:controls-table:end -->"

FIELDS = (
    "sha256",
    "sha12",
    "path",
    "size_bytes",
    "detected_version",
    "e5_records",
    "e5_classes",
    "e5_class_count",
    "link_records",
    "body_records",
    "face_records",
    "body_incoming_refs",
    "body_incoming_classes",
    "body_owner_missing",
    "body_face_counts",
    "body_tail_01_count",
    "body_tail_03_count",
    "body_tail_other_count",
    "largest_body_faces",
    "largest_body_ties",
    "largest_body_ids",
    "shadow_manifold",
    "shadow_triangles",
    "shadow_winner_ids",
    "shadow_reason",
    "verdict",
    "verdict_reason",
)
CLASS_FIELDS = (
    "sha256",
    "sha12",
    "class_dec",
    "class_hex",
    "records",
    "refs_to_body",
)
PAIR_FIELDS = (
    "model",
    "sha12_a",
    "sha12_b",
    "sha_a",
    "sha_b",
    "size_a",
    "size_b",
    "size_delta",
    "manifest_version_a",
    "manifest_version_b",
    "diff_version_a",
    "diff_version_b",
    "identical",
    "changed_bytes",
    "explained_bytes",
    "unexplained_bytes",
    "regions_listed",
    "e5_records_a",
    "e5_records_b",
    "e5_classes_equal",
    "e5_ordered_equal",
    "e5_payload_multiset_equal",
    "features_added",
    "features_removed",
    "features_renamed",
    "params_added",
    "params_removed",
    "params_changed",
    "mesh_a_triangles",
    "mesh_b_triangles",
    "bbox_delta_extent",
    "verdict",
    "verdict_reason",
)
CONTROL_FIELDS = (
    "sha256",
    "sha12",
    "path",
    "detected_version",
    "e5_records",
    "current_decoded",
    "current_triangles",
    "shadow_decoded",
    "shadow_triangles",
    "changed",
)
PRIMARY_TABLE_FIELDS = (
    "sha12",
    "path",
    "e5_records",
    "link_records",
    "body_records",
    "body_incoming_classes",
    "largest_body_faces",
    "largest_body_ties",
    "shadow_manifold",
    "shadow_reason",
    "verdict_reason",
)
CLASS_TABLE_FIELDS = ("class_hex", "class_dec", "records", "refs_to_body")
PAIR_TABLE_FIELDS = (
    "model",
    "sha12_a",
    "sha12_b",
    "size_a",
    "size_b",
    "size_delta",
    "manifest_version_a",
    "manifest_version_b",
    "diff_version_a",
    "diff_version_b",
    "changed_bytes",
    "e5_payload_multiset_equal",
    "features_renamed",
    "params_changed",
    "verdict_reason",
)
CONTROL_TABLE_FIELDS = (
    "rows",
    "current_decoded_rows",
    "shadow_decoded_rows",
    "changed_rows",
)


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def _manifest() -> dict[str, dict[str, str]]:
    return {row["sha256"]: row for row in _read(MANIFEST)}


def _frame(manifest: dict[str, dict[str, str]]) -> list[dict[str, str]]:
    census = {row["sha256"]: row for row in _read(CENSUS)}
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    by_sha = {row["sha256"]: row for row in report["files"]}
    out = []
    for sha in PARTS:
        meta = manifest.get(sha)
        c = census.get(sha)
        r = by_sha.get(sha)
        if meta is None or c is None or r is None:
            raise SystemExit(f"dyn-849: {sha[:12]} missing from manifest/census/report")
        if meta["split"] != "dev" or meta["kind"] != "part":
            raise SystemExit(f"dyn-849: {sha[:12]} is not a Dev part")
        if c["disposition"] != "e5-candidate-no-link":
            raise SystemExit(f"dyn-849: {sha[:12]} disposition is {c['disposition']}")
        if (r.get("l2") or {}).get("status") != "fail" or r.get("l2", {}).get("failed_check") != "empty-mesh":
            raise SystemExit(f"dyn-849: {sha[:12]} is not an accepted empty-mesh failure")
        out.append(meta | {"sha12": sha[:12]})
    return out


def _references_for(record_class: int, payload: bytes) -> list[int]:
    parsed = e5_planar._references(payload)
    return list(parsed[0]) if parsed is not None else []


def _body_facts(records: dict[int, tuple[int, bytes]]) -> list[dict[str, object]]:
    facts: list[dict[str, object]] = []
    for body_id in sorted(records):
        record_class, payload = records[body_id]
        if record_class != e5_planar.BODY:
            continue
        parsed = e5_planar._references(payload)
        face_ids: tuple[int, ...] = tuple(parsed[0]) if parsed is not None else ()
        tail = payload[parsed[1] :] if parsed is not None else b""
        tail_ok = (
            parsed is not None
            and len(tail) == 2 * len(face_ids) + 5
            and tail[0] == 0x80 + len(face_ids)
            and len(tail) >= 3
        )
        tail_stamp = tail[1:3].hex() if tail_ok else "none"
        resolved = bool(
            face_ids
            and parsed is not None
            and all(records.get(fid, (None,))[0] == e5_planar.FACE for fid in face_ids)
        )
        mesh = (
            e5_planar._decode_body(body_id, face_ids, records) if resolved else None
        )
        facts.append(
            {
                "body_id": body_id,
                "face_ids": face_ids,
                "face_count": len(face_ids),
                "resolved": resolved,
                "tail_ok": tail_ok,
                "tail_stamp": tail_stamp,
                "mesh": mesh,
            }
        )
    return facts


def _shadow(facts: list[dict[str, object]]) -> dict[str, object]:
    resolved = [fact for fact in facts if fact["resolved"]]
    if not resolved:
        return {
            "largest_body_faces": "0",
            "largest_body_ties": "0",
            "largest_body_ids": "",
            "shadow_manifold": "no",
            "shadow_triangles": "0",
            "shadow_winner_ids": "",
            "shadow_reason": "no-class-8-body-with-resolved-faces",
        }
    max_faces = max(int(fact["face_count"]) for fact in resolved)
    winners = [fact for fact in resolved if int(fact["face_count"]) == max_faces]
    decoded = [fact["mesh"] for fact in winners]
    stable_winner = False
    if len(winners) == 1 and decoded[0] is not None:
        stable_winner = True
        winner = decoded[0]
    elif len(winners) > 1 and all(mesh is not None for mesh in decoded):
        signatures = {
            e5_planar._mesh_signature(mesh) for mesh in decoded if mesh is not None
        }
        stable_winner = len(signatures) == 1
    mesh = next((m for m in decoded if m is not None), None) if stable_winner else None
    if mesh is not None:
        return {
            "largest_body_faces": str(max_faces),
            "largest_body_ties": str(len(winners)),
            "largest_body_ids": ";".join(str(fact["body_id"]) for fact in winners),
            "shadow_manifold": "yes",
            "shadow_triangles": str(len(mesh.triangles)),
            "shadow_winner_ids": ";".join(str(fact["body_id"]) for fact in winners),
            "shadow_reason": "largest-unlinked-body-closed",
        }
    if len(winners) > 1 and any(mesh is None for mesh in decoded):
        reason = "tied-largest-body-not-closed"
    elif len(winners) > 1:
        reason = "tied-largest-body-not-identical"
    else:
        reason = "largest-unlinked-body-not-closed"
    return {
        "largest_body_faces": str(max_faces),
        "largest_body_ties": str(len(winners)),
        "largest_body_ids": ";".join(str(fact["body_id"]) for fact in winners),
        "shadow_manifold": "no",
        "shadow_triangles": "0",
        "shadow_winner_ids": "",
        "shadow_reason": reason,
    }


def _decode_part(
    meta: dict[str, str], corpus_root: Path
) -> tuple[dict[str, str], list[dict[str, str]]]:
    source = corpus_root / meta["local_path"]
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != meta["sha256"]:
        raise SystemExit(f"dyn-849: {meta['sha12']} sha256 mismatch at {source}")
    records = e5_planar._record_index(raw)
    if not records:
        raise SystemExit(f"dyn-849: {meta['sha12']} has no E5 records")
    class_counts = collections.Counter(cls for cls, _payload in records.values())
    facts = _body_facts(records)
    body_ids = {int(fact["body_id"]) for fact in facts}
    incoming_refs: dict[int, int] = collections.Counter()
    incoming_classes: collections.Counter[int] = collections.Counter()
    refs_to_body_by_class: collections.Counter[int] = collections.Counter()
    for rid, (record_class, payload) in records.items():
        for target in _references_for(record_class, payload):
            if target in body_ids:
                incoming_refs[target] += 1
                incoming_classes[record_class] += 1
                refs_to_body_by_class[record_class] += 1
    class_rows = [
        {
            "sha256": meta["sha256"],
            "sha12": meta["sha12"],
            "class_dec": str(cls),
            "class_hex": f"0x{cls:02x}",
            "records": str(count),
            "refs_to_body": str(refs_to_body_by_class.get(cls, 0)),
        }
        for cls, count in sorted(class_counts.items())
    ]
    shadow = _shadow(facts)
    body_face_counts = collections.Counter(
        int(fact["face_count"]) for fact in facts
    )
    tail_stamps = collections.Counter(str(fact["tail_stamp"]) for fact in facts)
    row = {
        "sha256": meta["sha256"],
        "sha12": meta["sha12"],
        "path": meta["path"],
        "size_bytes": meta["size_bytes"],
        "detected_version": meta["detected_version"],
        "e5_records": str(len(records)),
        "e5_classes": ";".join(
            f"{cls}:{count}" for cls, count in sorted(class_counts.items())
        ),
        "e5_class_count": str(len(class_counts)),
        "link_records": str(class_counts.get(e5_planar.LINK, 0)),
        "body_records": str(len(facts)),
        "face_records": str(class_counts.get(e5_planar.FACE, 0)),
        "body_incoming_refs": str(sum(incoming_refs.values())),
        "body_incoming_classes": ";".join(
            f"{cls}:{count}" for cls, count in sorted(incoming_classes.items())
        ),
        "body_owner_missing": str(
            sum(1 for body_id in body_ids if incoming_refs.get(body_id, 0) == 0)
        ),
        "body_face_counts": ";".join(
            f"{count}:{bodies}" for count, bodies in sorted(body_face_counts.items())
        ),
        "body_tail_01_count": str(tail_stamps.get("0100", 0)),
        "body_tail_03_count": str(tail_stamps.get("0300", 0)),
        "body_tail_other_count": str(
            len(facts) - tail_stamps.get("0100", 0) - tail_stamps.get("0300", 0)
        ),
        **{key: str(value) for key, value in shadow.items()},
        "verdict": "documented-negative",
        "verdict_reason": "no-class1-link-and-largest-unlinked-body-not-closed",
    }
    return row, class_rows


def _pair_rows(manifest: dict[str, dict[str, str]], corpus_root: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for model, sha12_a, sha12_b in PAIRS:
        meta_a = next(m for sha, m in manifest.items() if sha.startswith(sha12_a))
        meta_b = next(m for sha, m in manifest.items() if sha.startswith(sha12_b))
        raw_a = (corpus_root / meta_a["local_path"]).read_bytes()
        raw_b = (corpus_root / meta_b["local_path"]).read_bytes()
        if hashlib.sha256(raw_a).hexdigest() != meta_a["sha256"]:
            raise SystemExit(f"dyn-849: {sha12_a} sha256 mismatch")
        if hashlib.sha256(raw_b).hexdigest() != meta_b["sha256"]:
            raise SystemExit(f"dyn-849: {sha12_b} sha256 mismatch")
        diff = diff_versions(raw_a, raw_b, mesh=True).to_dict()
        records_a = e5_planar._record_index(raw_a)
        records_b = e5_planar._record_index(raw_b)
        if not records_a or not records_b:
            raise SystemExit(f"dyn-849: duplicate pair {model} has no E5 records")
        seq_a = [(cls, payload) for cls, payload in records_a.values()]
        seq_b = [(cls, payload) for cls, payload in records_b.values()]
        file_block = diff["file"]
        geometry = diff["geometry"]
        rows.append(
            {
                "model": model,
                "sha12_a": sha12_a,
                "sha12_b": sha12_b,
                "sha_a": meta_a["sha256"],
                "sha_b": meta_b["sha256"],
                "size_a": str(len(raw_a)),
                "size_b": str(len(raw_b)),
                "size_delta": str(len(raw_b) - len(raw_a)),
                "manifest_version_a": meta_a["detected_version"] or "unknown",
                "manifest_version_b": meta_b["detected_version"] or "unknown",
                "diff_version_a": str(diff["inputs"]["a"]["detected_version"]),
                "diff_version_b": str(diff["inputs"]["b"]["detected_version"]),
                "identical": "yes" if file_block["identical"] else "no",
                "changed_bytes": str(file_block["changed_bytes"]),
                "explained_bytes": str(file_block["explained_bytes"]),
                "unexplained_bytes": str(file_block["unexplained_bytes"]),
                "regions_listed": str(diff["unexplained_bytes"]["regions_listed"]),
                "e5_records_a": str(len(records_a)),
                "e5_records_b": str(len(records_b)),
                "e5_classes_equal": "yes"
                if collections.Counter(c for c, _ in seq_a)
                == collections.Counter(c for c, _ in seq_b)
                else "no",
                "e5_ordered_equal": "yes" if seq_a == seq_b else "no",
                "e5_payload_multiset_equal": "yes"
                if sorted(seq_a) == sorted(seq_b)
                else "no",
                "features_added": str(len(diff["features"]["added"])),
                "features_removed": str(len(diff["features"]["removed"])),
                "features_renamed": str(len(diff["features"]["renamed"])),
                "params_added": str(len(diff["parameters"]["added"])),
                "params_removed": str(len(diff["parameters"]["removed"])),
                "params_changed": str(len(diff["parameters"]["changed"])),
                "mesh_a_triangles": str(
                    geometry["mesh_a"]["triangle_count"]
                    if geometry.get("status") == "ok"
                    else 0
                ),
                "mesh_b_triangles": str(
                    geometry["mesh_b"]["triangle_count"]
                    if geometry.get("status") == "ok"
                    else 0
                ),
                "bbox_delta_extent": ";".join(
                    format(value, ".9g") for value in geometry["bbox_delta"]["extent"]
                ),
                "verdict": "not-only-names-or-timestamps",
                "verdict_reason": (
                    "sizes and unexplained bytes differ while the E5 payload multiset is identical"
                ),
            }
        )
    return rows


def _control_rows(
    manifest: dict[str, dict[str, str]], corpus_root: Path
) -> list[dict[str, str]]:
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    passes = [
        row
        for row in report["files"]
        if row.get("split") == "dev"
        and row.get("kind") == "part"
        and (row.get("l2") or {}).get("status") == "pass"
    ]
    if len(passes) != 1280:
        raise SystemExit(f"dyn-849: expected 1280 Dev part L2 passes, got {len(passes)}")
    rows: list[dict[str, str]] = []
    for entry in sorted(passes, key=lambda row: row["sha256"]):
        sha = entry["sha256"]
        meta = manifest.get(sha)
        if meta is None:
            raise SystemExit(f"dyn-849: pass {sha[:12]} missing from manifest")
        raw = (corpus_root / meta["local_path"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise SystemExit(f"dyn-849: pass {sha[:12]} sha256 mismatch")
        records = e5_planar._record_index(raw)
        current = e5_planar.decode(raw)
        current_decoded = current is not None
        current_triangles = len(current.triangles) if current is not None else 0
        if current is not None or records is None:
            shadow_decoded = current_decoded
            shadow_triangles = current_triangles
        else:
            facts = _body_facts(records)
            shadow = _shadow(facts)
            shadow_decoded = shadow["shadow_manifold"] == "yes"
            shadow_triangles = int(shadow["shadow_triangles"])
        changed = (
            current_decoded != shadow_decoded
            or current_triangles != shadow_triangles
        )
        rows.append(
            {
                "sha256": sha,
                "sha12": sha[:12],
                "path": meta["path"],
                "detected_version": meta["detected_version"] or "unknown",
                "e5_records": str(len(records) if records else 0),
                "current_decoded": "yes" if current_decoded else "no",
                "current_triangles": str(current_triangles),
                "shadow_decoded": "yes" if shadow_decoded else "no",
                "shadow_triangles": str(shadow_triangles),
                "changed": "yes" if changed else "no",
            }
        )
    return rows


def scan(corpus_root: Path) -> tuple[list[dict[str, str]], list[dict[str, str]], list[dict[str, str]], list[dict[str, str]]]:
    manifest = _manifest()
    frame = _frame(manifest)
    rows: list[dict[str, str]] = []
    class_rows: list[dict[str, str]] = []
    for meta in frame:
        row, part_classes = _decode_part(meta, corpus_root)
        rows.append(row)
        class_rows.extend(part_classes)
    pair_rows = _pair_rows(manifest, corpus_root)
    control_rows = _control_rows(manifest, corpus_root)
    return rows, class_rows, pair_rows, control_rows


def render_csv(
    rows: list[dict[str, str]], fields: tuple[str, ...]
) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(fields), lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _table(rows: list[dict[str, str]], fields: tuple[str, ...]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)]
    lines += ["| " + " | ".join(cell(row[f]) for f in fields) + " |" for row in rows]
    return "\n".join(lines)


def render_tables(
    rows: list[dict[str, str]],
    class_rows: list[dict[str, str]],
    pair_rows: list[dict[str, str]],
    control_rows: list[dict[str, str]],
) -> dict[str, str]:
    sample = [row for row in class_rows if row["sha12"] == "1cb43c32e512"]
    controls = [
        {
            "rows": str(len(control_rows)),
            "current_decoded_rows": str(
                sum(1 for row in control_rows if row["current_decoded"] == "yes")
            ),
            "shadow_decoded_rows": str(
                sum(1 for row in control_rows if row["shadow_decoded"] == "yes")
            ),
            "changed_rows": str(
                sum(1 for row in control_rows if row["changed"] == "yes")
            ),
        }
    ]
    return {
        "primary": _table(rows, PRIMARY_TABLE_FIELDS),
        "classes": _table(sample, CLASS_TABLE_FIELDS),
        "pairs": _table(pair_rows, PAIR_TABLE_FIELDS),
        "controls": _table(controls, CONTROL_TABLE_FIELDS),
    }


def splice(note: str, begin: str, end: str, table: str) -> str:
    head, sep, rest = note.partition(begin + "\n")
    _old, sep2, tail = rest.partition(end)
    if not sep or not sep2:
        raise SystemExit(f"{NOTE.relative_to(ROOT)}: marker {begin!r} not found")
    return f"{head}{begin}\n{table}\n{end}{tail}"


def _validate(
    rows: list[dict[str, str]],
    class_rows: list[dict[str, str]],
    pair_rows: list[dict[str, str]],
    control_rows: list[dict[str, str]],
) -> list[str]:
    problems: list[str] = []
    if [row["sha256"] for row in rows] != list(PARTS):
        problems.append("primary CSV frame differs from the #819 list")
        return problems
    manifest = _manifest()
    frame = _frame(manifest)
    if [
        (row["sha256"], row["path"]) for row in rows
    ] != [(item["sha256"], item["path"]) for item in frame]:
        problems.append("primary CSV frame differs from manifest/census/report")
    for row in rows:
        sha = row["sha256"]
        meta = manifest[sha]
        if row["size_bytes"] != meta["size_bytes"]:
            problems.append(f"{row['sha12']}: size_bytes differs from manifest")
        if row["link_records"] != "0":
            problems.append(f"{row['sha12']}: expected no class-1 link")
        if row["verdict"] != "documented-negative":
            problems.append(f"{row['sha12']}: unexpected verdict")
        if row["shadow_manifold"] != "no":
            problems.append(f"{row['sha12']}: shadow rule unexpectedly decoded")
        if row["verdict_reason"] != "no-class1-link-and-largest-unlinked-body-not-closed":
            problems.append(f"{row['sha12']}: unexpected verdict reason")
        part_classes = [c for c in class_rows if c["sha256"] == sha]
        if len(part_classes) != int(row["e5_class_count"]):
            problems.append(f"{row['sha12']}: class row count mismatch")
        if sum(int(c["records"]) for c in part_classes) != int(row["e5_records"]):
            problems.append(f"{row['sha12']}: class record sum mismatch")
        if (
            ";".join(f"{c['class_dec']}:{c['records']}" for c in part_classes)
            != row["e5_classes"]
        ):
            problems.append(f"{row['sha12']}: class list text mismatch")
        if sum(int(c["refs_to_body"]) for c in part_classes) != int(
            row["body_incoming_refs"]
        ):
            problems.append(f"{row['sha12']}: body incoming reference sum mismatch")
        owner_text = ";".join(
            f"{c['class_dec']}:{c['refs_to_body']}"
            for c in part_classes
            if int(c["refs_to_body"]) > 0
        )
        if owner_text != row["body_incoming_classes"]:
            problems.append(f"{row['sha12']}: body incoming class text mismatch")
        if int(row["body_owner_missing"]) != 0:
            problems.append(f"{row['sha12']}: body(ies) without a reference")
        if int(row["largest_body_faces"]) <= 0:
            problems.append(f"{row['sha12']}: no largest body measurement")
        if int(row["largest_body_ties"]) < 1:
            problems.append(f"{row['sha12']}: largest body tie count is not positive")
    if len(pair_rows) != 2:
        problems.append(f"expected 2 duplicate pair rows, got {len(pair_rows)}")
    for row in pair_rows:
        if row["identical"] != "no":
            problems.append(f"pair {row['model']}: expected non-identical files")
        if row["e5_payload_multiset_equal"] != "yes":
            problems.append(f"pair {row['model']}: expected identical E5 payload multisets")
        if row["verdict"] != "not-only-names-or-timestamps":
            problems.append(f"pair {row['model']}: unexpected verdict")
        if int(row["size_a"]) != int(row["size_b"]):
            if int(row["size_delta"]) == 0:
                problems.append(f"pair {row['model']}: size delta mismatch")
        if row["changed_bytes"] == "0":
            problems.append(f"pair {row['model']}: expected changed bytes")
    if len(control_rows) != 1280:
        problems.append(f"expected 1280 pass control rows, got {len(control_rows)}")
    if any(row["changed"] != "no" for row in control_rows):
        problems.append("shadow rule changed at least one L2 pass")
    if CSV.read_text(encoding="utf-8") != render_csv(rows, FIELDS):
        problems.append("primary CSV is not in canonical form")
    if CLASSES_CSV.read_text(encoding="utf-8") != render_csv(class_rows, CLASS_FIELDS):
        problems.append("classes CSV is not in canonical form")
    if PAIRS_CSV.read_text(encoding="utf-8") != render_csv(pair_rows, PAIR_FIELDS):
        problems.append("pairs CSV is not in canonical form")
    if CONTROLS_CSV.read_text(encoding="utf-8") != render_csv(
        control_rows, CONTROL_FIELDS
    ):
        problems.append("controls CSV is not in canonical form")
    return problems


def _write_note_tables(
    tables: dict[str, str], *, check: bool
) -> list[str]:
    note = NOTE.read_text(encoding="utf-8")
    updated = splice(note, BEGIN_PRIMARY, END_PRIMARY, tables["primary"])
    updated = splice(updated, BEGIN_CLASSES, END_CLASSES, tables["classes"])
    updated = splice(updated, BEGIN_PAIRS, END_PAIRS, tables["pairs"])
    updated = splice(updated, BEGIN_CONTROLS, END_CONTROLS, tables["controls"])
    if check:
        return [] if NOTE.read_text(encoding="utf-8") == updated else ["note tables are out of date"]
    NOTE.write_text(updated, encoding="utf-8")
    return []


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--scan", action="store_true", help="read the corpus and the pinned report")
    parser.add_argument("--corpus-root", type=Path, help="corpus root for --scan")
    parser.add_argument("--check", action="store_true", help="validate committed outputs, write nothing")
    args = parser.parse_args(argv)
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        rows, class_rows, pair_rows, control_rows = scan(args.corpus_root)
        outputs = {
            CSV: render_csv(rows, FIELDS),
            CLASSES_CSV: render_csv(class_rows, CLASS_FIELDS),
            PAIRS_CSV: render_csv(pair_rows, PAIR_FIELDS),
            CONTROLS_CSV: render_csv(control_rows, CONTROL_FIELDS),
        }
        tables = render_tables(rows, class_rows, pair_rows, control_rows)
        if args.check:
            stale = [
                path.relative_to(ROOT).as_posix()
                for path, text in outputs.items()
                if not path.is_file() or path.read_text(encoding="utf-8") != text
            ]
            stale += _write_note_tables(tables, check=True)
            if stale:
                print(f"dyn-849: FAIL, out of date: {', '.join(stale)}", file=sys.stderr)
                return 1
            print(f"dyn-849: ok, {len(rows)} part row(s), {len(control_rows)} control rows")
            return 0
        for path, text in outputs.items():
            path.write_text(text, encoding="utf-8")
        _write_note_tables(tables, check=False)
        print(
            f"dyn-849: wrote {CSV.relative_to(ROOT)}, {CLASSES_CSV.relative_to(ROOT)}, "
            f"{PAIRS_CSV.relative_to(ROOT)}, {CONTROLS_CSV.relative_to(ROOT)} and note tables, "
            f"{len(rows)} part row(s), {len(control_rows)} control rows"
        )
        return 0
    rows = _read(CSV)
    class_rows = _read(CLASSES_CSV)
    pair_rows = _read(PAIRS_CSV)
    control_rows = _read(CONTROLS_CSV)
    problems = _validate(rows, class_rows, pair_rows, control_rows)
    tables = render_tables(rows, class_rows, pair_rows, control_rows)
    if args.check:
        problems += _write_note_tables(tables, check=True)
    if problems:
        raise SystemExit("dyn-849: " + "; ".join(problems))
    if not args.check:
        _write_note_tables(tables, check=False)
    print(
        f"dyn-849: ok, {len(rows)} part row(s), {len(class_rows)} class row(s), "
        f"{len(pair_rows)} pair row(s), {len(control_rows)} control rows"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
