#!/usr/bin/env python3
"""Scaffold a new evidence note, its builder and their registry rows (N-932, #948).

    python scripts/agents/new_note.py --topic <slug> --issue <n>

allocates the next free ``dyn-<id>`` (``scripts/agents/dyn_ids.py --next``,
N-933) and writes:

* ``docs/evidence/<date>-dyn-<id>-<slug>.md``: the note, with ``sources:``
  front matter naming its CSV (N-931, checked by
  ``scripts/agents/check_note_figures.py``) and the sections Question,
  Method and reproduce, Result, What this does NOT show, Reopen criterion
  (ADR-0008) and Sources.  The Result table sits between two marker
  comments and is generated from the CSV by the builder;
* ``scripts/triage/build_dyn<id>_<slug>.py``: a builder skeleton.  Plain run
  writes ``docs/evidence/data/dyn-<id>-<slug>.csv`` and the note's table
  from ``build()``; ``--check`` recomputes both and fails on any
  difference, writing nothing;
* ``docs/evidence/data/dyn-<id>-<slug>.csv``: the builder's first output
  (header only: ``build()`` starts empty);
* a row in ``docs/evidence/dyn-ids.csv`` (id, family, note, issue, date);
* an entry in ``scripts/triage/checks.toml`` (N-934), from one probe of the
  builder's ``--check`` (no corpus involved), so the gate runs it.

Every path the note cites exists once these files are committed, so the
note passes ``scripts/agents/check_refs.py`` as scaffolded.  The scaffold
refuses to overwrite a file.  After filling in ``build()``, rerun the
builder and re-probe its entry::

    python scripts/triage/build_dyn<id>_<slug>.py
    python scripts/triage/checks_registry.py probe --only scripts/triage/build_dyn<id>_<slug>.py

``--offline`` allocates from the local tree only (see ``dyn_ids.py``); two
agents that allocate at once can still collide, and ``dyn_ids.py --check``
then fails for the second one to merge.
"""

from __future__ import annotations

import argparse
import datetime as dt
import importlib.util
import re
import subprocess
import sys
import time
from pathlib import Path

import dyn_ids

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = Path("scripts/triage/checks.toml")
ADR_0008 = "docs/adr/0008-honest-negative-evidence-policy.md"
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
SECTIONS = (
    "Question",
    "Method and reproduce",
    "Result",
    "What this does NOT show",
    "Reopen criterion (ADR-0008)",
    "Sources",
)


def _checks_registry():
    """``scripts/triage/checks_registry.py`` as a module (it is not a package)."""
    if "checks_registry" in sys.modules:
        return sys.modules["checks_registry"]
    path = Path(__file__).resolve().parents[1] / "triage" / "checks_registry.py"
    spec = importlib.util.spec_from_file_location("checks_registry", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["checks_registry"] = module
    spec.loader.exec_module(module)
    return module


def paths(n: int, slug: str, date: str) -> dict[str, Path]:
    """Repo-relative paths of the scaffolded files."""
    return {
        "note": dyn_ids.EVIDENCE / f"{date}-dyn-{n}-{slug}.md",
        "csv": dyn_ids.EVIDENCE / "data" / f"dyn-{n}-{slug}.csv",
        "builder": Path("scripts/triage") / f"build_dyn{n}_{slug.replace('-', '_')}.py",
    }


def markers(n: int) -> tuple[str, str]:
    return (
        f"<!-- dyn-{n}:result-table:begin (written by the builder from the CSV; do not edit) -->",
        f"<!-- dyn-{n}:result-table:end -->",
    )


def note_text(n: int, slug: str, issue: int, date: str, title: str) -> str:
    p = paths(n, slug, date)
    builder, data = p["builder"].as_posix(), p["csv"].as_posix()
    begin, end = markers(n)
    return f"""\
---
sources:
  - {data}
---
# dyn-{n}: {title} ({date})

Issue #{issue}.

## Question

<!-- One or two sentences: what is measured, on which parts, and what answer
would count as yes or no.  Write the question before the result. -->
TODO

## Method and reproduce

<!-- Inputs (committed CSVs only, or the run that produced them), the cohort,
what build() computes, and any tolerance with the ADR that allows it. -->
`{builder}` writes
`{data}` and the table under Result from the
same rows; `--check` recomputes both and writes nothing.

```sh
python {builder}
python {builder} --check
```

## Result

<!-- Every figure in prose is a cell, a row count or arithmetic over the CSV
(ADR-0008 rule 1); list every CSV it comes from under `sources:` at the top.
scripts/agents/check_note_figures.py checks the integers >= 10, fractions
and percentages here; tag any other one [derived: <formula>].  A negative
result is a result: state it. -->
{begin}
{end}

TODO

## What this does NOT show

<!-- The limits: parts, versions or splits not covered, effects not measured,
claims a reader might draw that the data does not support. -->
TODO

## Reopen criterion (ADR-0008)

<!-- The measured evidence that would reopen this result, and the experiment
that would produce it (ADR-0008 rule 2). -->
TODO

## Sources

- `{data}` (generated)
- `{builder}`
- `{ADR_0008}`
- Issue #{issue}
"""


def builder_text(n: int, slug: str, issue: int, date: str) -> str:
    p = paths(n, slug, date)
    builder, data, note = (p[k].as_posix() for k in ("builder", "csv", "note"))
    begin, end = markers(n)
    return f'''\
#!/usr/bin/env python3
"""Build the dyn-{n} CSV and the Result table of its note (issue #{issue}).

Scaffolded by scripts/agents/new_note.py.  Fill in FIELDS and build(); the
rest writes and checks the outputs:

* {data}
* the table between the markers under Result in
  {note}

Run::

    python {builder}          # write both
    python {builder} --check  # recompute, compare, write nothing

After changing build(), re-probe the registry entry::

    python scripts/triage/checks_registry.py probe --only {builder}
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOTE = ROOT / "{note}"
CSV = ROOT / "{data}"
BEGIN = "{begin}"
END = "{end}"

# TODO: the CSV columns.
FIELDS = ("key", "value")


def build() -> list[dict[str, str]]:
    """The CSV rows, one dict per row keyed by FIELDS, in a stable order.

    TODO: read committed inputs only (ADR-0008 rule 1), so --check can
    recompute the rows anywhere.
    """
    return []


def render_csv(rows: list[dict[str, str]]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=FIELDS, lineterminator="\\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def render_table(rows: list[dict[str, str]]) -> str:
    def cell(value: object) -> str:
        return str(value).replace("|", "\\\\|").replace("\\n", " ")

    lines = ["| " + " | ".join(FIELDS) + " |", "|" + "---|" * len(FIELDS)]
    lines += ["| " + " | ".join(cell(row[f]) for f in FIELDS) + " |" for row in rows]
    return "\\n".join(lines)


def splice(note: str, table: str) -> str:
    """The note with the text between BEGIN and END replaced by the table."""
    head, sep, rest = note.partition(BEGIN + "\\n")
    _, sep2, tail = rest.partition(END)
    if not sep or not sep2:
        raise SystemExit(f"{{NOTE.relative_to(ROOT)}}: result-table markers not found")
    return f"{{head}}{{BEGIN}}\\n{{table}}\\n{{END}}{{tail}}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="compare, write nothing")
    args = parser.parse_args(argv)
    rows = build()
    want = {{CSV: render_csv(rows), NOTE: splice(NOTE.read_text(encoding="utf-8"), render_table(rows))}}
    if args.check:
        stale = [
            path.relative_to(ROOT).as_posix()
            for path, text in want.items()
            if not path.is_file() or path.read_text(encoding="utf-8") != text
        ]
        if stale:
            print(f"dyn-{n}: FAIL, out of date (rerun without --check): {{', '.join(stale)}}", file=sys.stderr)
            return 1
        print(f"dyn-{n}: ok, {{len(rows)}} row(s)")
        return 0
    for path, text in want.items():
        path.write_text(text, encoding="utf-8")
    print(f"dyn-{n}: wrote {{CSV.relative_to(ROOT)}} and the note's table, {{len(rows)}} row(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''


def _probe(root: Path, builder: Path) -> tuple[int, str, float]:
    """Run the builder once to write, then time its ``--check``."""
    write = subprocess.run(
        [sys.executable, builder.as_posix()], cwd=root, capture_output=True, text=True, check=False
    )
    if write.returncode != 0:
        return write.returncode, (write.stdout + write.stderr).strip(), 0.0
    start = time.monotonic()
    check = subprocess.run(
        [sys.executable, builder.as_posix(), "--check"],
        cwd=root, capture_output=True, text=True, check=False,
    )
    return check.returncode, (check.stdout + check.stderr).strip(), time.monotonic() - start


def scaffold(
    root: Path,
    topic: str,
    issue: int,
    *,
    date: str | None = None,
    title: str | None = None,
    offline: bool = False,
) -> tuple[int, dict[str, Path]]:
    """Write the note, the builder, its output and both registry rows.

    Returns the allocated id and the repo-relative paths from ``paths()``.
    """
    if not SLUG.fullmatch(topic):
        raise SystemExit(f"new_note: --topic must be a lowercase slug like 'edge-fallback', not {topic!r}")
    if issue <= 0:
        raise SystemExit("new_note: --issue must be a positive issue number")
    date = date or dt.date.today().isoformat()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError
        dt.date.fromisoformat(date)
    except ValueError:
        raise SystemExit(f"new_note: --date must be YYYY-MM-DD, not {date!r}") from None
    n = dyn_ids.next_free_id(root, offline=offline)
    p = paths(n, topic, date)
    taken = [rel.as_posix() for rel in p.values() if (root / rel).exists()]
    if taken:
        raise SystemExit(f"new_note: refusing to overwrite {', '.join(taken)}")

    (root / p["csv"]).parent.mkdir(parents=True, exist_ok=True)
    (root / p["builder"]).parent.mkdir(parents=True, exist_ok=True)
    title = title or topic.replace("-", " ").capitalize()
    (root / p["note"]).write_text(note_text(n, topic, issue, date, title), encoding="utf-8")
    builder = root / p["builder"]
    builder.write_text(builder_text(n, topic, issue, date), encoding="utf-8")
    builder.chmod(0o755)

    rc, out, seconds = _probe(root, p["builder"])
    if rc != 0:
        for rel in p.values():
            (root / rel).unlink(missing_ok=True)
        raise SystemExit(f"new_note: the scaffolded builder failed (exit {rc}), nothing kept:\n{out}")

    rows = dyn_ids.load(root)
    rows.append(dyn_ids.Row(id=n, family=dyn_ids.stem(p["note"].as_posix()), note=p["note"].as_posix(),
                            issue=str(issue), date=date))
    (root / dyn_ids.CSV_PATH).write_text(dyn_ids.dump(rows), encoding="utf-8")

    cr = _checks_registry()
    entries = cr.load(root / REGISTRY)
    entries.append(cr.Entry(script=p["builder"].as_posix(), args=["--check"], corpus_free=True,
                            seconds=seconds, status="green"))
    (root / REGISTRY).write_text(cr.dump(entries), encoding="utf-8")
    return n, p


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--topic", required=True, help="lowercase slug, e.g. edge-fallback")
    parser.add_argument("--issue", required=True, type=int, help="the GitHub issue the note answers")
    parser.add_argument("--date", help="YYYY-MM-DD for the file name (default: today)")
    parser.add_argument("--title", help="note title after 'dyn-<id>: ' (default: from the slug)")
    parser.add_argument("--offline", action="store_true", help="allocate the id from the local tree only")
    parser.add_argument("--root", type=Path, default=ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    n, made = scaffold(args.root.resolve(), args.topic, args.issue, date=args.date, title=args.title,
                       offline=args.offline)
    print(f"new_note: dyn-{n}")
    for key in ("note", "builder", "csv"):
        print(f"  {key:8s} {made[key].as_posix()}")
    print(f"  rows     {dyn_ids.CSV_PATH.as_posix()}, {REGISTRY.as_posix()}")
    print("Next: fill in the note and build(), rerun the builder, then re-probe:\n"
          f"  python scripts/triage/checks_registry.py probe --only {made['builder'].as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
