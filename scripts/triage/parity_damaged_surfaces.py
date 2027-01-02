#!/usr/bin/env python3
"""Python against Rust on the byte map and the spec tree of damaged Dev files.

``parity_damaged.py`` and ``parity_damaged_products.py`` compare neither.
Every Dev part and product under 1.5 MB is read unchanged and then with the
same damage kinds. A reading that takes Python more than 30 s is reported.

Build ``cargo build --release --example parity_dump`` in ``port/`` first.

Usage: parity_damaged_surfaces.py <seed> <minutes> <corpus root> <work dir>
"""

import collections
import csv
import json
import os
import random
import signal
import struct
import subprocess
import sys
import time
from pathlib import Path

from catpart.byte_map import map_document_bytes
from catpart.parametric.spec_tree import scan_spec_tree

ROOT = Path(__file__).resolve().parents[2]
DUMP = str(ROOT / "port" / "target" / "release" / "examples" / "parity_dump")
PYTHON = {
    "bytemap": lambda d: map_document_bytes(d).to_dict(),
    "spectree": lambda d: scan_spec_tree(d).to_dict(),
}


def _alarm(*_):
    raise TimeoutError


def mutate(d, rng):
    n = len(d)
    kind = rng.choice(["trunc", "bits", "dword", "dword", "zero", "del", "dup"])
    at = (
        rng.randrange(n)
        if rng.random() < 0.5
        else n - 1 - int(rng.random() ** 2 * min(n - 1, 60000))
    )
    b = bytearray(d)
    m = rng.choice([1, 4, 16, 64, 256, 4096])
    if kind == "trunc":
        return kind, bytes(b[:at])
    if kind == "bits":
        for _ in range(rng.choice([1, 2, 8, 64])):
            b[rng.randrange(n)] ^= 1 << rng.randrange(8)
    elif kind == "dword":
        for _ in range(rng.choice([1, 1, 4, 16])):
            i = min(
                n - 4,
                rng.randrange(n)
                if rng.random() < 0.3
                else max(0, at - rng.randrange(8000)),
            )
            v = rng.choice(
                [
                    0,
                    1,
                    0xFFFFFFFF,
                    0x7FFFFFFF,
                    0x80000000,
                    0xFFFF,
                    0x10000,
                    n,
                    n - 1,
                    rng.getrandbits(32),
                ]
            )
            if i >= 0:
                b[i : i + 4] = struct.pack(rng.choice(["<I", ">I"]), v & 0xFFFFFFFF)
    elif kind == "zero":
        b[at : at + m] = bytes(len(b[at : at + m]))
    elif kind == "del":
        del b[at : at + m]
    else:
        b[at:at] = b[at : at + m]
    return kind, bytes(b)


def check(path: str, data: bytes) -> list[dict]:
    out = []
    for name, reader in PYTHON.items():
        signal.alarm(30)
        try:
            python = json.loads(json.dumps(reader(data)))
        except Exception as exc:  # noqa: BLE001
            python = {"crash": type(exc).__name__}
        finally:
            signal.alarm(0)
        try:
            run = subprocess.run(
                [DUMP, name, path], capture_output=True, timeout=60, check=False
            )
            rust = (
                json.loads(run.stdout)
                if run.returncode == 0
                else {"crash": run.stderr.decode("utf-8", "replace")[-200:]}
            )
        except subprocess.TimeoutExpired:
            rust = {"crash": "timeout"}
        if python != rust or "crash" in python:
            out.append({"surface": name, "python": _short(python, rust)})
    return out


def _short(a, b, path="$") -> str:
    if isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(set(a) | set(b)):
            if a.get(key) != b.get(key):
                return _short(a.get(key), b.get(key), f"{path}.{key}")
    if isinstance(a, list) and isinstance(b, list):
        if len(a) == len(b):
            for i, (x, y) in enumerate(zip(a, b)):
                if x != y:
                    return _short(x, y, f"{path}[{i}]")
        return f"{path}: {len(a)} items in python, {len(b)} in rust"
    return f"{path}: {str(a)[:100]!r} != {str(b)[:100]!r}"


def main() -> None:
    seed, minutes, corpus, work = sys.argv[1:5]
    seed = int(seed)
    work = Path(work)
    (work / "bad").mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    with open(ROOT / "manifests" / "corpus-manifest.csv", newline="", encoding="utf-8") as fh:
        rows = [
            r
            for r in csv.DictReader(fh)
            if r["split"] == "dev" and (Path(corpus) / r["local_path"]).is_file()
        ]
    rng.shuffle(rows)
    signal.signal(signal.SIGALRM, _alarm)
    count = collections.Counter()
    end = time.time() + 60 * float(minutes) if float(minutes) else None
    case = work / f"case-{seed}.bin"
    with open(work / f"run-{seed}.jsonl", "w", encoding="utf-8") as log:
        for row in rows:
            if end and time.time() > end:
                break
            original = (Path(corpus) / row["local_path"]).read_bytes()
            if len(original) >= 1_500_000:
                continue
            count["files"] += 1
            for index in range(8):
                kind, data = ("none", original) if index == 0 else mutate(original, rng)
                case.write_bytes(data)
                count["cases"] += 1
                count[kind] += 1
                found = check(str(case), data)
                if found:
                    count["diverging"] += 1
                    keep = work / "bad" / f"{seed}-{row['sha256'][:12]}-{index}.bin"
                    if count["diverging"] <= 200:
                        os.replace(case, keep)
                    log.write(json.dumps({"file": keep.name, "kind": kind, "found": found}) + "\n")
                    log.flush()
            if count["files"] % 50 == 0:
                print(dict(count), flush=True)
    print("END", dict(count))


if __name__ == "__main__":
    main()
