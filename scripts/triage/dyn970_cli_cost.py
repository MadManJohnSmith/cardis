#!/usr/bin/env python3
"""dyn-970: cost of ``properties``, ``render`` and ``diff`` on large Dev parts.

``sweep OUT.csv N`` runs the three commands on the N largest Dev parts present
(``diff`` compares a part with itself) and records CPU seconds, peak RSS and a
hash of the output.  ``identity OUT.csv`` checks, on every Dev file present,
that ``framed_names`` yields what the ``{2,64}`` pattern yielded.
"""
import csv
import hashlib
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]


def dev_files():
    with open(ROOT / "manifests" / "corpus-manifest.csv", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if r["split"] == "dev"]
    rows = [r for r in rows if (ROOT / r["local_path"]).is_file()]
    return sorted(rows, key=lambda r: (-int(r["size_bytes"]), r["sha256"]))


def sweep(out, count):
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    with open(out, "w", newline="") as fh, tempfile.TemporaryDirectory() as tmp:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["sha256", "size", "command", "rc", "cpu_s", "rss_mb", "output_sha16"])
        for row in dev_files()[:count]:
            part = str(ROOT / row["local_path"])
            png = os.path.join(tmp, "out.png")
            for command, args in (
                ("properties", [part]),
                ("render", [part, "-o", png]),
                ("diff", [part, part]),
            ):
                if os.path.exists(png):
                    os.unlink(png)
                with open(os.path.join(tmp, "stdout"), "wb+") as stdout:
                    proc = subprocess.Popen(
                        [sys.executable, "-m", f"catpart.{command}", *args]
                        if command == "diff"
                        else [os.path.join(os.path.dirname(sys.executable), f"cardis-{command}"), *args],
                        stdout=stdout,
                        stderr=subprocess.DEVNULL,
                        env=env,
                    )
                    _, status, usage = os.wait4(proc.pid, 0)
                    stdout.seek(0)
                    # ``render`` prints the temporary output path: hash the PNG.
                    digest = hashlib.sha256(b"" if command == "render" else stdout.read())
                if command == "render" and os.path.exists(png):
                    digest.update(pathlib.Path(png).read_bytes())
                writer.writerow([
                    row["sha256"], row["size_bytes"], command,
                    os.waitstatus_to_exitcode(status),
                    f"{usage.ru_utime + usage.ru_stime:.2f}",
                    round(usage.ru_maxrss / 1024), digest.hexdigest()[:16],
                ])
                fh.flush()


def identity(out):
    sys.path.insert(0, str(ROOT / "src"))
    from catpart.parametric import spec_tree

    def old(data):
        pattern = spec_tree.re.compile(b"[" + spec_tree.NAME_CHARS + b"]{2,64}")
        for match in pattern.finditer(data):
            run, start = match.group(), match.start()
            length = len(run) + 1
            if spec_tree.MIN_LEN <= length <= spec_tree.MAX_LEN and start >= 1 and data[start - 1] == length:
                yield start, length, run

    with open(out, "w", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["sha256", "names", "same"])
        for row in dev_files():
            data = (ROOT / row["local_path"]).read_bytes()
            before = list(old(data))
            writer.writerow([row["sha256"], len(before), int(before == list(spec_tree.framed_names(data)))])


if __name__ == "__main__":
    if sys.argv[1] == "sweep":
        sweep(sys.argv[2], int(sys.argv[3]))
    else:
        identity(sys.argv[2])
