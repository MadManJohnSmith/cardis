#!/usr/bin/env python3
"""Python, native Rust and WASM on Dev products, clean and damaged.

The product counterpart of ``parity_damaged.py``, with the same damage kinds.
Each Dev ``.CATProduct`` is read unchanged and then damaged, and compared on
inspect, mesh export, the product decoder and the ownership tree (the damaged
file as the root, next to the clean products of its folder).

Build ``cargo build --release --bin fidelity-cli --example parity_dump`` in
``port/`` first, and keep ``port/pkg`` current.

Usage: parity_damaged_products.py <seed> <minutes> <corpus root> <work dir>
"""

import collections
import csv
import json
import os
import random
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

import parity_damaged as base  # reads the same four arguments
from catpart.fixtures_assembly import read_product_structure, resolve_owned_assembly

ROOT, W = base.ROOT, base.W
DUMP = ROOT + "/port/target/release/examples/parity_dump"
NODE = """
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
const { initSync, decode_product_structure } = await import(process.argv[1] + "/port.js");
initSync({ module: readFileSync(process.argv[1] + "/port_bg.wasm") });
const plain = (v) => v instanceof Map ? Object.fromEntries([...v].map(([k, x]) => [k, plain(x)]))
  : Array.isArray(v) ? v.map(plain) : v && typeof v === "object"
  ? Object.fromEntries(Object.entries(v).map(([k, x]) => [k, plain(x)])) : v;
for await (const path of createInterface({ input: process.stdin, crlfDelay: Infinity })) {
  let row;
  try { row = { ok: true, doc: plain(decode_product_structure(readFileSync(path))) }; }
  catch (e) { row = { ok: false, cls: e?.error_class ?? "TRAP", raw: String(e) }; }
  process.stdout.write(JSON.stringify(row) + "\\n");
}
"""
wasm = base.Worker(["node", "--input-type=module", "-e", NODE, ROOT + "/port/pkg"])


class Slow(BaseException):
    pass


def _alarm(*_):
    raise Slow()


def python_side(call):
    signal.alarm(60)
    try:
        return {"ok": True, "doc": json.loads(json.dumps(call()))}
    except ValueError:
        return {"ok": False, "cls": "refused"}
    except Slow:
        return {"ok": False, "cls": "TIMEOUT"}
    except Exception as e:
        return {"ok": False, "cls": "CRASH", "raw": f"{type(e).__name__}: {e}"[:160]}
    finally:
        signal.alarm(0)


def run(args):
    try:
        r = subprocess.run(args, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return {"ok": False, "cls": "TIMEOUT"}
    if r.returncode:
        return {"ok": False, "cls": "PANIC", "raw": r.stderr.decode(errors="replace")[-200:]}
    return {"ok": True, "doc": json.loads(r.stdout)}


def differ(side, python, other):
    if not python["ok"]:
        if other["ok"] or python["cls"] != "refused" or other["cls"] in ("TRAP", "PANIC", "TIMEOUT", "DIED"):
            return f"py={python['cls']} {side}={other.get('cls', 'ok')}"
        return None
    if not other["ok"]:
        return f"py=ok {side}={other['cls']}"
    a, b = python["doc"], dict(other["doc"])
    if side != "tree" and "instances" in b:
        b["undecodable_instances"] = sum(
            i["placement_status"] == "undecodable" for i in b["instances"]
        )
    if side == "wasm-product":
        a, b = base.nonull(a), base.nonull(b)
    return None if a == b else str(base.first_divergence(a, b))


def check_product(path, stem, folder):
    data = open(path, "rb").read()
    out = list(base.check(path))
    py = python_side(lambda: read_product_structure(data))
    nat = run([DUMP, "product", path])
    if nat["ok"] and set(nat["doc"]) == {"error"}:
        nat = {"ok": False, "cls": nat["doc"]["error"]}
    web = wasm.ask(path, 60)
    if "dead" in web:
        web = {"ok": False, "cls": web["dead"].upper()}
    elif web.get("cls") == "TRAP":
        wasm.kill()
    for side, other in (("native-product", nat), ("wasm-product", web)):
        d = differ(side, py, other)
        if d:
            out.append((side, d[:250], (py.get("raw") or "") + " | " + (other.get("raw") or "")))
    documents = dict(folder)
    documents[stem] = data
    with tempfile.TemporaryDirectory(dir=W) as tmp:
        for name, body in documents.items():
            Path(tmp, f"{name}.CATProduct").write_bytes(body)
        tree = python_side(lambda: resolve_owned_assembly(stem, documents))
        other = run([base.BIN, "tree", stem, tmp])
    d = differ("tree", tree, other)
    if d:
        out.append(("tree", d[:250], (tree.get("raw") or "") + " | " + (other.get("raw") or "")))
    return out


def main():
    signal.signal(signal.SIGALRM, _alarm)
    rng = random.Random(base.SEED)
    with open(ROOT + "/manifests/corpus-manifest.csv", newline="") as fh:
        rows = [
            r
            for r in csv.DictReader(fh)
            if r["split"] == "dev"
            and r["kind"] == "product"
            and os.path.isfile(os.path.join(base.CORPUS, r["local_path"]))
        ]
    folders = collections.defaultdict(dict)
    for r in rows:
        p = Path(base.CORPUS, r["local_path"])
        folders[p.parent][p.stem] = p.read_bytes()
    rng.shuffle(rows)
    log = open(f"{W}/run-{base.SEED}.jsonl", "w")
    cnt = collections.Counter()
    end = time.time() + 60 * base.MINUTES
    i = 0
    # every product once unchanged and seven times damaged, then repeat while time lasts
    while i < len(rows) or time.time() < end:
        r = rows[i % len(rows)]
        i += 1
        p = Path(base.CORPUS, r["local_path"])
        data = p.read_bytes()
        for j in range(8):
            kind, m = base.mutate(data, rng) if j else ("none", data)
            path = W + f"/case-{base.SEED}.CATProduct"
            Path(path).write_bytes(m)
            res = check_product(path, p.stem, folders[p.parent])
            cnt["cases"] += 1
            cnt[kind] += 1
            if res:
                cnt["bad"] += 1
                name = f"{base.SEED}-{r['sha256'][:12]}-{i}-{j}.bin"
                if len(os.listdir(W + "/bad")) < 400:
                    shutil.copy(path, f"{W}/bad/{name}")
                log.write(
                    json.dumps({"file": name, "sha": r["sha256"][:12], "kind": kind, "res": res})
                    + "\n"
                )
                log.flush()
        if i % 50 == 0:
            print(dict(cnt), "products", i, flush=True)
    print("END", dict(cnt), "products", i, "eligible", len(rows))


if __name__ == "__main__":
    main()
