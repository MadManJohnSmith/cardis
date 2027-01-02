#!/usr/bin/env python3
"""Python, native Rust and WASM on damaged Dev parts (inspect and mesh export).

Every Dev part under 1.5 MB on disk is read unchanged once and then seven
damaged ways (truncation, bit flips, dwords, zeroed, cut or repeated span).
Build ``cargo build --release --bin fidelity-cli`` first.

Usage: parity_damaged.py <seed> <minutes> <corpus root> <work dir>
Writes ``run-<seed>.jsonl`` (one line per diverging case) and up to 400
diverging inputs under ``<work dir>/bad``.
"""

import sys, os, csv, json, random, struct, subprocess, select, hashlib, time, shutil, collections

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT + "/scripts")
from fidelity_run import first_divergence  # noqa: E402

SEED, MINUTES = int(sys.argv[1]), float(sys.argv[2])
CORPUS, W = os.path.abspath(sys.argv[3]), os.path.abspath(sys.argv[4])
os.makedirs(W + "/bad", exist_ok=True)
BIN = ROOT + "/port/target/release/fidelity-cli"


class Worker:
    def __init__(s, cmd):
        s.cmd = cmd
        s.p = None

    def ask(s, path, timeout):
        if s.p is None or s.p.poll() is not None:
            s.p = subprocess.Popen(
                s.cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
            )
        s.p.stdin.write((path + "\n").encode())
        buf = b""
        end = time.time() + timeout
        while not buf.endswith(b"\n"):
            r = select.select([s.p.stdout], [], [], max(0, end - time.time()))[0]
            chunk = os.read(s.p.stdout.fileno(), 1 << 16) if r else None
            if not chunk:
                s.kill()
                return {"dead": "timeout" if r == [] else "died"}
            buf += chunk
        return json.loads(buf)

    def kill(s):
        if s.p:
            s.p.kill()
            s.p.wait()
            s.p = None


py = Worker([sys.executable, ROOT + "/scripts/triage/parity_damaged_worker.py"])
wasm = Worker(
    [
        "node",
        "--stack-size=4000",
        ROOT + "/scripts/triage/parity_damaged_worker.mjs",
        ROOT + "/port/pkg",
    ]
)


def native(args):
    try:
        r = subprocess.run([BIN] + args, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        return {"ok": False, "cls": "TIMEOUT"}
    if r.returncode == 0:
        return {"ok": True, "doc": json.loads(r.stdout)}
    if r.returncode == 1:
        d = json.loads(r.stderr.splitlines()[-1])
        return {"ok": False, "cls": d["error_class"]}
    return {
        "ok": False,
        "cls": "PANIC",
        "raw": r.stderr.decode(errors="replace")[-300:],
    }


def check(path):
    p = py.ask(path, 60)
    if "dead" in p:
        return [("python", p["dead"], "")]
    out = []
    ply = W + f"/port-{os.getpid()}.ply"
    if os.path.exists(ply):
        os.remove(ply)
    n = {"inspect": native(["inspect", path]), "export": native(["export", path, ply])}
    if n["export"]["ok"]:
        n["export"]["ply"] = hashlib.sha256(open(ply, "rb").read()).hexdigest()
    w = wasm.ask(path, 60)
    if "dead" in w:
        w = {k: {"ok": False, "cls": w["dead"].upper()} for k in ("inspect", "export")}
    if any(w[k].get("cls") == "TRAP" for k in w):
        wasm.kill()
    for side, other in (("native", n), ("wasm", w)):
        for k in ("inspect", "export"):
            a, b = p[k], other[k]
            if b.get("cls") == "skipped":
                continue
            d = None
            if a["ok"] != b["ok"]:
                d = f"py={a.get('cls', 'ok')} {side}={b.get('cls', 'ok')}"
            elif not a["ok"]:
                if a["cls"] != b["cls"]:
                    d = f"py={a['cls']} {side}={b['cls']}"
            else:
                da = {x: y for x, y in a["doc"].items()}
                db = {
                    x: y
                    for x, y in b["doc"].items()
                    if x not in ("format", "output_path")
                }
                if side == "native":
                    d = first_divergence(da, db)
                else:
                    na, nb = nonull(da), nonull(db)
                    if na != nb:
                        d = "doc: " + str(first_divergence(na, nb))
                if d is None and k == "export":
                    keys = ("ply",) if side == "native" else ("v", "t")
                    if any(a[x] != b[x] for x in keys):
                        d = "mesh bytes differ"
            if d:
                out.append(
                    (
                        f"{side}-{k}",
                        d[:250],
                        (a.get("raw") or "") + " | " + (b.get("raw") or ""),
                    )
                )
    return out


def nonull(v):
    # JS has one number type: an integral double past 2**53 prints as digits
    # and parses back as an int
    if type(v) is int and abs(v) >= 2**53:
        return float(v)
    # serde-wasm-bindgen hands Rust's None to JS as undefined, so the key is absent
    if isinstance(v, dict):
        return {k: nonull(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [nonull(x) for x in v]
    return v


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


def parts():
    rows = [
        r
        for r in csv.DictReader(open(ROOT + "/manifests/corpus-manifest.csv"))
        if r["split"] == "dev" and r["kind"] == "part"
    ]
    return [r for r in rows if os.path.isfile(os.path.join(CORPUS, r["local_path"]))]


if __name__ == "__main__":
    seed, minutes = SEED, MINUTES
    rng = random.Random(seed)
    rows = [
        r
        for r in parts()
        if 16 < os.path.getsize(os.path.join(CORPUS, r["local_path"])) < 1_500_000
    ]
    rng.shuffle(rows)
    log = open(f"{W}/run-{seed}.jsonl", "w")
    cnt = collections.Counter()
    end = time.time() + 60 * minutes
    i = 0
    while time.time() < end:
        r = rows[i % len(rows)]
        i += 1
        d = open(os.path.join(CORPUS, r["local_path"]), "rb").read()
        for j in range(8):
            kind, m = mutate(d, rng) if j else ("none", d)
            if j == 7 and i % 25 == 0:
                kind, m = "tiny", d[: rng.randrange(0, 64)]
            path = W + f"/case-{seed}.CATPart"
            open(path, "wb").write(m)
            res = check(path)
            cnt["cases"] += 1
            cnt[kind] += 1
            if res:
                cnt["bad"] += 1
                name = f"{seed}-{r['sha256'][:12]}-{i}-{j}.bin"
                if len(os.listdir(W + "/bad")) < 400:
                    shutil.copy(path, f"{W}/bad/{name}")
                log.write(
                    json.dumps(
                        {
                            "file": name,
                            "sha": r["sha256"][:12],
                            "kind": kind,
                            "res": res,
                        }
                    )
                    + "\n"
                )
                log.flush()
        if i % 20 == 0:
            print(dict(cnt), "parts", i, flush=True)
    print("END", dict(cnt), "parts", i, "eligible", len(rows))
