#!/usr/bin/env python3
"""Python == Rust on three surfaces no corpus run had compared.

Dev files only (held-out rows are never read):

* ``bytemap``: the byte map of every ``part`` of 3 MB or more;
* ``product``: the single-document product decoder on every ``product``;
* ``tree``: the assembly ownership walk from every ``product``, over the
  products of its own repository directory.

The native side is ``port/examples/parity_dump.rs`` and ``fidelity-cli tree``
(build both first: ``cargo build --release --bin fidelity-cli --example
parity_dump`` in ``port/``). Documents are compared as parsed JSON.

    parity_unmeasured.py --corpus-root DIR --out CSV
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from catpart.byte_map import map_document_bytes
from catpart.fixtures_assembly import read_product_structure, resolve_owned_assembly

ROOT = Path(__file__).resolve().parents[2]
TARGET = ROOT / "port" / "target" / "release"
LARGE = 3_000_000


def native(*args: str) -> object:
    proc = subprocess.run(args, capture_output=True, text=True, timeout=900, check=False)
    if proc.returncode != 0:
        return {"crash": proc.stderr.strip()[-200:]}
    return json.loads(proc.stdout)


def first_difference(a: object, b: object, path: str = "$") -> str:
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                return f"{path}.{key}: present in {'python' if key in a else 'rust'} only"
            if a[key] != b[key]:
                return first_difference(a[key], b[key], f"{path}.{key}")
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            return f"{path}: {len(a)} items in python, {len(b)} in rust"
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return first_difference(x, y, f"{path}[{i}]")
    return f"{path}: {str(a)[:60]!r} != {str(b)[:60]!r}"


def dev_rows(corpus: Path, kind: str) -> tuple[list[dict[str, str]], int]:
    have, absent = [], 0
    with open(ROOT / "manifests" / "corpus-manifest.csv", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["split"] != "dev" or row["kind"] != kind:
                continue
            path = corpus / row["local_path"]
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]:
                have.append(row)
            else:
                absent += 1
    return have, absent


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", choices=("bytemap", "product", "tree"))
    args = parser.parse_args()
    dump = str(TARGET / "examples" / "parity_dump")
    parts, parts_absent = dev_rows(args.corpus_root, "part")
    products, products_absent = dev_rows(args.corpus_root, "product")
    results: list[tuple[str, str, str, str]] = []

    def record(check: str, sha: str, python: object, rust: object) -> None:
        same = python == rust
        detail = "" if same else first_difference(python, rust)
        results.append((check, sha, "same" if same else "diff", detail))

    if args.only in (None, "bytemap"):
        for row in parts:
            path = args.corpus_root / row["local_path"]
            if path.stat().st_size < LARGE:
                continue
            python = map_document_bytes(path.read_bytes()).to_dict()
            record("bytemap", row["sha256"], json.loads(json.dumps(python)), native(dump, "bytemap", str(path)))

    if args.only in (None, "product"):
        for row in products:
            path = args.corpus_root / row["local_path"]
            try:
                python = json.loads(json.dumps(read_product_structure(path.read_bytes())))
            except ValueError:
                python = {"error": "refused"}
            rust = native(dump, "product", str(path))
            if "instances" in rust:
                # Python's one extra key is a count of the instances it lists.
                rust["undecodable_instances"] = sum(
                    i["placement_status"] == "undecodable" for i in rust["instances"]
                )
            if "error" in python and isinstance(rust, dict) and "error" in rust:
                rust = {"error": "refused"}
            record("product", row["sha256"], python, rust)

    if args.only in (None, "tree"):
        folders: dict[tuple[str, str], list[dict[str, str]]] = {}
        for row in products:
            folder = (row["repo"], str(Path(row["local_path"]).parent))
            folders.setdefault(folder, []).append(row)
        cli = str(TARGET / "fidelity-cli")
        for rows in folders.values():
            paths = [args.corpus_root / row["local_path"] for row in rows]
            # The CLI keys a document by its file stem and reads only this suffix.
            with tempfile.TemporaryDirectory() as tmp:
                documents = {}
                for path in paths:
                    data = path.read_bytes()
                    (Path(tmp) / f"{path.stem}.CATProduct").write_bytes(data)
                    documents[path.stem] = data
                for row, path in zip(rows, paths):
                    python = json.loads(json.dumps(resolve_owned_assembly(path.stem, documents)))
                    record("tree", row["sha256"], python, native(cli, "tree", path.stem, tmp))

    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(("check", "sha256", "verdict", "detail"))
        writer.writerows(sorted(results))
    print(Counter((check, verdict) for check, _, verdict, _ in results))
    print(f"absent or changed upstream: {parts_absent} parts, {products_absent} products")
    return 0 if all(r[2] == "same" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
