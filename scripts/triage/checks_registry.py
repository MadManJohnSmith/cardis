#!/usr/bin/env python3
"""Registry of every committed evidence check (N-934, issue #950).

``scripts/triage/checks.toml`` lists every script under ``scripts/triage/``
that accepts ``--check`` (detected from its source), plus the CSV checkers
that ``scripts/check.sh`` ran from a hand list before the registry existed.
Each entry records how the script was probed:

* ``script``      -- repo-relative path;
* ``args``        -- the arguments the gate passes (usually ``["--check"]``);
* ``corpus_free`` -- ``true`` when the probe passed with no corpus reachable;
* ``seconds``     -- wall time of the last probe;
* ``status``      -- ``green``, ``fail`` or ``timeout`` (probe result);
* ``note``        -- for a non-green entry, the last line the script printed;
* ``rewrites``    -- a committed file the script rewrites in ``--check`` mode.
  Such an entry never runs in the gate, whatever its status; ``probe``
  keeps the field.

Failing and corpus-bound builders stay listed; they are not deleted.  The
local gate runs only the entries that are ``corpus_free`` and ``green``.

Run::

    python scripts/triage/checks_registry.py run           # the gate (check.sh)
    python scripts/triage/checks_registry.py run --report FILE  # plus a Markdown report
    python scripts/triage/checks_registry.py list          # gate commands
    python scripts/triage/checks_registry.py missing       # unregistered --check scripts
    python scripts/triage/checks_registry.py probe         # no-corpus pass
    python scripts/triage/checks_registry.py probe --with-corpus DIR --status fail timeout

``probe`` runs each entry once (``--timeout`` cap, default 300 s) and
rewrites ``checks.toml``.  The plain pass needs a host where no corpus is
reachable (it refuses if ``./corpus`` or a script's default corpus path
exists; on a host that has one, hide it, e.g. ``unshare -m`` plus a bind
mount of an empty directory).  Green there means ``corpus_free = true``.
A non-green entry gets ``corpus_free`` from a scan of its source for corpus
references, and can then be re-run with ``--with-corpus`` (exported as
``CATPART_CORPUS``/``CATPART_CORPUS_ROOT`` and linked as ``./corpus``):
green there means ``status = "green"``, ``corpus_free = false``.

The committed results come from a one-commit checkout with the corpus
hidden, as on the build VM (``docs/agents/cloud-build.md``), so a builder
that needs git history is listed as failing.  ``run`` fails when a check
changes a tracked file; ``probe`` warns.  A re-probe rewrites every note,
including the hand-written prefixes about git history.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import signal
import subprocess
import sys
import threading
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRIAGE = ROOT / "scripts" / "triage"
REGISTRY = TRIAGE / "checks.toml"
FLAG = "--check"
STATUSES = ("green", "fail", "timeout", "unprobed")
CORPUS_REF = re.compile(
    r"CATPART_CORPUS|local_path|--corpus|catpart-corpus|[\"']corpus[\"'/]"
)
DEFAULT_CORPUS_LITERAL = re.compile(r"[\"'](/[^\"'\s]*catpart-corpus)[\"']")
HEADER = """\
# Registry of every committed evidence check (N-934, issue #950).
# Written by `python scripts/triage/checks_registry.py probe`; see that
# script's docstring for the fields.  scripts/check.sh runs the entries with
# corpus_free = true and status = "green".  A script that accepts --check
# must have an entry here (tests/test_checks_registry.py).
"""


@dataclass
class Entry:
    script: str
    args: list[str] = field(default_factory=lambda: [FLAG])
    corpus_free: bool = False
    seconds: float = 0.0
    status: str = "unprobed"
    note: str = ""
    rewrites: str = ""

    @property
    def gated(self) -> bool:
        return self.corpus_free and self.status == "green" and not self.rewrites

    def command(self) -> list[str]:
        return [sys.executable, self.script, *self.args]


# --- detection ------------------------------------------------------------


def _strings(node: ast.AST) -> list[str]:
    return [
        n.value
        for n in ast.walk(node)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]


def accepts_check(path: Path) -> bool:
    """True when the script itself takes a ``--check`` flag.

    Counts ``parser.add_argument("--check", ...)`` and hand-rolled argv
    tests such as ``argv[1] == "--check"`` or ``"--check" in sys.argv``.
    A script that only passes ``--check`` on to another one does not count.
    """
    text = path.read_text(encoding="utf-8")
    if FLAG not in text:
        return False
    tree = ast.parse(text, filename=str(path))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_argument"
            and any(
                isinstance(a, ast.Constant) and a.value == FLAG for a in node.args
            )
        ):
            return True
        if isinstance(node, ast.Compare) and FLAG in _strings(node):
            return True
    return False


def scripts_with_check() -> list[str]:
    return sorted(
        p.relative_to(ROOT).as_posix()
        for p in TRIAGE.glob("*.py")
        if accepts_check(p)
    )


# --- registry file --------------------------------------------------------


def load(path: Path = REGISTRY) -> list[Entry]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return [Entry(**row) for row in data.get("check", [])]


def _toml_str(value: str) -> str:
    out = value.replace("\\", "\\\\").replace('"', '\\"')
    out = "".join(c if c.isprintable() else f"\\u{ord(c):04x}" for c in out)
    return f'"{out}"'


def dump(entries: list[Entry]) -> str:
    lines = [HEADER]
    for e in sorted(entries, key=lambda e: e.script):
        lines.append("[[check]]")
        lines.append(f"script = {_toml_str(e.script)}")
        lines.append("args = [" + ", ".join(_toml_str(a) for a in e.args) + "]")
        lines.append(f"corpus_free = {'true' if e.corpus_free else 'false'}")
        lines.append(f"seconds = {e.seconds:.1f}")
        lines.append(f"status = {_toml_str(e.status)}")
        if e.rewrites:
            lines.append(f"rewrites = {_toml_str(e.rewrites)}")
        if e.note:
            lines.append(f"note = {_toml_str(e.note)}")
        lines.append("")
    return "\n".join(lines)


def save(entries: list[Entry], path: Path = REGISTRY) -> None:
    path.write_text(dump(entries), encoding="utf-8")


# --- running --------------------------------------------------------------


def _run(cmd: list[str], env: dict[str, str], timeout: float) -> tuple[int | None, str, float]:
    """Run from the repo root; return (returncode or None on timeout, output, s)."""
    start = time.monotonic()
    proc = subprocess.Popen(
        cmd,
        cwd=ROOT,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
        rc: int | None = proc.returncode
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        out, _ = proc.communicate()
        rc = None
    return rc, out.decode("utf-8", "replace"), time.monotonic() - start


def _last_line(output: str) -> str:
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    line = lines[-1] if lines else "(no output)"
    line = line.replace(str(ROOT) + "/", "").replace(str(ROOT), ".")
    return line[:200]


def _tracked_changes() -> str:
    return subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=no"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()


def report(total: int, failed: dict[str, str]) -> str:
    """Markdown for the nightly job: the count, then one line per failure."""
    if not failed:
        return f"All {total} registry checks passed.\n"
    lines = [f"{len(failed)} registry failure(s) in {total} checks:", ""]
    for label, detail in sorted(failed.items()):
        # GitHub refuses a comment over 65,536 characters: keep each line short.
        detail = detail.replace("`", "'")[:200]
        lines.append(f"- `{label}`: `{detail}`")
    return "\n".join(lines) + "\n"


def cmd_run(args: argparse.Namespace) -> int:
    gate = [e for e in load() if e.gated]
    env = dict(os.environ)
    failed: dict[str, str] = {}
    lock = threading.Lock()

    def one(e: Entry) -> None:
        rc, out, secs = _run(e.command(), env, args.timeout)
        label = " ".join([e.script, *e.args])
        with lock:
            if rc == 0:
                print(f"check: ok   {secs:6.1f}s  {label}", flush=True)
            else:
                state = "timeout" if rc is None else f"exit {rc}"
                print(f"check: FAIL ({state}) {label}\n{out}", flush=True)
                failed[label] = f"{state}: {_last_line(out)}"

    print(f"check: registry gate, {len(gate)} entries, {args.jobs} job(s)", flush=True)
    before = _tracked_changes()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        list(pool.map(one, gate))
    after = _tracked_changes()
    if after != before:
        failed["tracked files changed during the run"] = after.replace("\n", " ")
    if args.report:
        args.report.write_text(report(len(gate), failed), encoding="utf-8")
    if failed:
        print(f"check: FAIL — {len(failed)} registry check(s) failed:", file=sys.stderr)
        for label, detail in sorted(failed.items()):
            print(f"        {label} ({detail})", file=sys.stderr)
        return 1
    return 0


def cmd_list(_: argparse.Namespace) -> int:
    for e in load():
        if e.gated:
            print(" ".join(["python", e.script, *e.args]))
    return 0


def cmd_missing(_: argparse.Namespace) -> int:
    registered = {e.script for e in load()}
    missing = [s for s in scripts_with_check() if s not in registered]
    for s in missing:
        print(s)
    return 1 if missing else 0


def _corpus_defaults() -> set[str]:
    found: set[str] = set()
    for p in TRIAGE.glob("*.py"):
        found.update(DEFAULT_CORPUS_LITERAL.findall(p.read_text(encoding="utf-8")))
    return found


def _nonempty(path: Path) -> bool:
    return path.is_dir() and any(path.iterdir())


def cmd_probe(args: argparse.Namespace) -> int:
    entries = {e.script: e for e in load()} if REGISTRY.exists() else {}
    for script in scripts_with_check():
        entries.setdefault(script, Entry(script=script))
    todo = [
        e
        for e in entries.values()
        if (not args.only or e.script in args.only)
        and (not args.status or e.status in args.status)
    ]
    env = {
        k: v for k, v in os.environ.items() if k not in ("CATPART_CORPUS", "CATPART_CORPUS_ROOT")
    }
    link = ROOT / "corpus"
    if args.with_corpus:
        corpus = Path(args.with_corpus).resolve()
        env["CATPART_CORPUS"] = env["CATPART_CORPUS_ROOT"] = str(corpus)
        made_link = not link.exists()
        if made_link:
            link.symlink_to(corpus / "corpus")
    else:
        reachable = [d for d in sorted(_corpus_defaults()) if _nonempty(Path(d))]
        if _nonempty(link):
            reachable.append(str(link))
        if reachable:
            print(
                f"probe: a corpus is reachable ({', '.join(reachable)}); "
                "the no-corpus pass would be wrong.",
                file=sys.stderr,
            )
            return 2
        env["CATPART_CORPUS"] = env["CATPART_CORPUS_ROOT"] = "/nonexistent-catpart-corpus"
    mode = "corpus" if args.with_corpus else "no-corpus"
    print(f"probe: {len(todo)} entries, {mode} pass, {args.jobs} job(s)", flush=True)
    try:
        with ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futs = {pool.submit(_run, e.command(), env, args.timeout): e for e in todo}
            for fut in as_completed(futs):
                e = futs[fut]
                rc, out, secs = fut.result()
                if rc == 0:
                    e.status, e.corpus_free, e.seconds, e.note = (
                        "green",
                        not args.with_corpus,
                        secs,
                        "",
                    )
                elif not args.with_corpus:
                    e.status = "timeout" if rc is None else "fail"
                    e.note = f"timeout after {args.timeout:.0f} s" if rc is None else _last_line(out)
                    e.seconds = secs
                    e.corpus_free = not CORPUS_REF.search(
                        (ROOT / e.script).read_text(encoding="utf-8")
                    )
                state = "green" if rc == 0 else ("timeout" if rc is None else "fail")
                print(f"probe: {mode:9s} {state:7s} {secs:6.1f}s {e.script}", flush=True)
                save(list(entries.values()))
    finally:
        if args.with_corpus and made_link:
            link.unlink()
    save(list(entries.values()))
    changed = _tracked_changes()
    if changed:
        print(f"probe: WARNING, the run changed tracked files:\n{changed}", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    run = sub.add_parser("run", help="run the corpus-free green entries")
    run.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    run.add_argument("--timeout", type=float, default=600)
    run.add_argument("--report", type=Path, metavar="FILE", help="write the result as Markdown")
    run.set_defaults(func=cmd_run)
    sub.add_parser("list", help="print the gate commands").set_defaults(func=cmd_list)
    sub.add_parser("missing", help="list --check scripts with no entry").set_defaults(
        func=cmd_missing
    )
    probe = sub.add_parser("probe", help="probe entries and rewrite checks.toml")
    probe.add_argument(
        "--with-corpus",
        metavar="DIR",
        help="corpus pass: an entry that goes green here gets corpus_free = false",
    )
    probe.add_argument("--timeout", type=float, default=300)
    probe.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    probe.add_argument("--only", nargs="+", help="probe only these scripts")
    probe.add_argument("--status", nargs="+", choices=STATUSES, help="probe only these statuses")
    probe.set_defaults(func=cmd_probe)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
