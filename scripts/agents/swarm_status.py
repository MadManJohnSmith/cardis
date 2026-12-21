#!/usr/bin/env python3
"""What is alive right now, per worktree and on the build VM.

    python scripts/agents/swarm_status.py [--quiet-min 20] [--days 3] [--no-vm]

One line per worktree of this clone, from evidence on disk only:

* ``LIVE``  -- a process runs inside the worktree (its command and age are
  printed), or something was written there in the last ``--quiet-min``
  minutes;
* ``QUIET`` -- neither.  Nothing there is waiting for you: read the child's
  last message and resume it or take its result.

``written`` is the newest of the last commit, the uncommitted files and
``.runtime/``.  ``unpushed`` counts commits that no remote branch has.
A ``sleep`` or an ``ssh`` that hangs also counts as a process: look at its age.

Then the detached VM jobs, from ``cloud-build job status``, which never
starts the VM: a VM that is off runs nothing.  Exit 0 when something is
alive, 1 when nothing is.

A thread that says "completed" may have ended its turn while a measurement
was still running, and one that says "running" may be dead (both happened in
the swarm of 2026-12-19).  Report work as running only with this output.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Process:
    cwd: Path
    age_s: float
    command: str


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True
    ).stdout


def worktrees(root: Path) -> list[tuple[Path, str]]:
    """(path, branch or short sha) of every worktree of the clone."""
    found = []
    for block in git(root, "worktree", "list", "--porcelain").strip().split("\n\n"):
        fields = dict(line.partition(" ")[::2] for line in block.splitlines())
        if "prunable" in fields or "bare" in fields:
            continue
        name = fields.get("branch", "").removeprefix("refs/heads/") or fields["HEAD"][:8]
        found.append((Path(fields["worktree"]), name))
    return found


def processes(proc: Path = Path("/proc")) -> list[Process]:
    """Processes of this user, without this script and its ancestors."""
    mine, pid = set(), os.getpid()
    while pid > 1:
        mine.add(pid)
        pid = int((proc / str(pid) / "stat").read_text().rpartition(")")[2].split()[1])
    uptime = float((proc / "uptime").read_text().split()[0])
    tick = os.sysconf("SC_CLK_TCK")
    found = []
    for entry in proc.iterdir():
        if not entry.name.isdigit() or int(entry.name) in mine:
            continue
        try:
            cwd = Path(os.readlink(entry / "cwd"))
            command = (entry / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
            start = int((entry / "stat").read_text().rpartition(")")[2].split()[19])
        except OSError:
            continue  # it ended, or it belongs to another user
        found.append(Process(cwd, uptime - start / tick, " ".join(command.split())))
    return found


def owner(cwd: Path, trees: list[Path]) -> Path | None:
    """The innermost worktree that holds ``cwd`` (worktrees can be nested)."""
    inside = [t for t in trees if cwd == t or t in cwd.parents]
    return max(inside, key=lambda t: len(t.parts), default=None)


def last_write(tree: Path) -> float:
    """Newest mtime of the last commit, the uncommitted files and .runtime/."""
    times = [float(git(tree, "log", "-1", "--format=%ct"))]
    changed = git(tree, "status", "--porcelain", "-z", "--no-renames", "--untracked-files=all")
    paths = [tree / record[3:] for record in changed.split("\0") if record]
    paths += (tree / ".runtime").rglob("*")
    for path in paths:
        try:
            times.append(path.lstat().st_mtime)
        except OSError:
            continue  # deleted
    return max(times)


def age(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 120:
        return f"{minutes}m"
    return f"{minutes // 60}h" if minutes < 48 * 60 else f"{minutes // 1440}d"


def vm_jobs() -> tuple[bool, str]:
    """(something runs, text) of the build VM's detached jobs."""
    if not shutil.which("cloud-build"):
        return False, "cloud-build is not installed here"
    try:
        done = subprocess.run(
            ["cloud-build", "job", "status"], capture_output=True, text=True, timeout=90
        )
    except subprocess.TimeoutExpired:
        return False, "UNKNOWN: the VM did not answer in 90 s"
    text = (done.stdout.strip() or done.stderr.strip()) or f"no output (rc={done.returncode})"
    return any(line.split()[1:2] == ["RUNNING"] for line in done.stdout.splitlines()), text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--quiet-min", type=float, default=20, help="minutes without a write before QUIET")
    parser.add_argument("--days", type=float, default=3, help="hide QUIET worktrees untouched for longer")
    parser.add_argument("--no-vm", action="store_true", help="skip the build VM")
    parser.add_argument("--root", type=Path, default=ROOT, help="a checkout of the clone")
    args = parser.parse_args(argv)

    trees = worktrees(args.root)
    paths = [path for path, _ in trees]
    running: dict[Path, list[Process]] = {}
    for process in processes():
        tree = owner(process.cwd, paths)
        if tree:
            running.setdefault(tree, []).append(process)

    now, alive, hidden = time.time(), False, 0
    for path, branch in trees:
        busy = sorted(running.get(path, []), key=lambda p: -p.age_s)
        written = now - last_write(path)
        live = bool(busy) or written < args.quiet_min * 60
        if not live and written > args.days * 86400:
            hidden += 1
            continue
        alive |= live
        unpushed = git(path, "rev-list", "--count", "HEAD", "--not", "--remotes").strip()
        print(f"{'LIVE ' if live else 'QUIET'} {branch}  written {age(written)} ago  "
              f"unpushed {unpushed}  processes {len(busy)}  {path}")
        if busy:
            print(f"      oldest, {age(busy[0].age_s)}: {busy[0].command[:110]}")
    if hidden:
        print(f"({hidden} worktrees untouched for more than {args.days:g} days not shown)")
    if not args.no_vm:
        vm_alive, text = vm_jobs()
        alive |= vm_alive
        print("VM jobs:", *text.splitlines(), sep="\n  ")
    return 0 if alive else 1


if __name__ == "__main__":
    sys.exit(main())
