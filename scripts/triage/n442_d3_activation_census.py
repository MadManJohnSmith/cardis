#!/usr/bin/env python3
"""N-442 D3 activation census (#859).

Counts, per part, how often the D3 retry path acts: the number of
``_interpolate_spline`` calls whose first (legacy chord-length)
collocation solve returns ``None`` and a retry therefore runs.  It runs
the emitter with a monkeypatched module, so ``exact_solid.py`` is never
edited, and ``--source <sha>`` executes
``git show <sha>:src/catpart/brep/exact_solid.py`` first, so the census
can be rerun after the lever is reverted.

    python scripts/triage/n442_d3_activation_census.py \
        --source 4450899c \
        --parts docs/evidence/data/n442-search-cause-parts.csv \
        --out /tmp/n442-activation.csv

Output columns: ``sha12,size_bytes,d3_activations,d3_edges``.  One
activation is one retried ``_interpolate_spline`` call; ``d3_edges`` is
the number of edges with at least one activation.
"""

from __future__ import annotations

import argparse
import csv
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts" / "triage"))

from exact_step_emitter import emit_exact_step  # noqa: E402

from catpart.brep import exact_solid as es  # noqa: E402

DEFAULT_CORPUS = Path.home() / "dev" / "catpart-corpus"
DEFAULT_MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"


def _instrument() -> dict[str, int]:
    """Wrap the spline helpers; returns the live per-edge counters."""
    interpolate = es._interpolate_spline
    solve = es._interpolation_solve
    build = es._build_edge_curve
    counts = {"legacy_pending": 0, "activations": 0, "edge_activations": 0}
    edges = {"activations": 0}

    def interpolate_spline(*args, **kwargs):
        counts["legacy_pending"] = 1 if kwargs.get("force_parameterizer") is None else 0
        return interpolate(*args, **kwargs)

    def interpolation_solve(*args, **kwargs):
        result = solve(*args, **kwargs)
        if counts["legacy_pending"]:
            counts["legacy_pending"] = 0
            if result is None:
                counts["activations"] += 1
                edges["activations"] += 1
        return result

    def build_edge_curve(*args, **kwargs):
        edges["activations"] = 0
        try:
            return build(*args, **kwargs)
        finally:
            counts["edge_activations"] += 1 if edges["activations"] else 0

    es._interpolate_spline = interpolate_spline
    es._interpolation_solve = interpolation_solve
    es._build_edge_curve = build_edge_curve
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="git ref whose exact_solid.py is instrumented")
    parser.add_argument("--parts", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--corpus-root", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    source = subprocess.run(
        ["git", "-C", str(ROOT), "show", f"{args.source}:src/catpart/brep/exact_solid.py"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    exec(compile(source, f"exact_solid@{args.source}", "exec"), es.__dict__)

    manifest = {
        row["sha256"]: row
        for row in csv.DictReader(args.manifest.open(newline=""))
        if row.get("kind") == "part" and "heldout" not in row.get("split", "")
    }
    parts = list(csv.DictReader(args.parts.open(newline="")))
    selected = []
    for part in parts:
        sha = (part.get("sha256") or part.get("sha12") or "")[:12]
        rows = [row for key, row in manifest.items() if key.startswith(sha)]
        if len(rows) != 1:
            raise SystemExit(f"{sha}: {len(rows)} manifest rows")
        selected.append(rows[0])
    selected.sort(key=lambda row: int(row["size_bytes"]))

    counts = _instrument()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["sha12", "size_bytes", "d3_activations", "d3_edges"])
        for row in selected:
            counts["activations"] = 0
            counts["edge_activations"] = 0
            emit_exact_step(
                args.corpus_root / row["local_path"],
                merge_cosurface=True,
                tol_mm=1e-3,
                shell_closure=True,
                planar_caps=False,
                absorb_slivers=False,
            )
            writer.writerow(
                [
                    row["sha256"][:12],
                    row["size_bytes"],
                    counts["activations"],
                    counts["edge_activations"],
                ]
            )
            handle.flush()
            print(
                f"{row['sha256'][:12]} {row['size_bytes']} "
                f"d3={counts['activations']} edges={counts['edge_activations']}",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
