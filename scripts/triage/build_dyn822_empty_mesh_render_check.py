#!/usr/bin/env python3
"""Build the dyn-822 "is it really empty?" render check (#931, N-808).

Frame: the 72 rows of ``docs/evidence/data/dyn-810-p50-negative-map.csv``
whose ``l2_class_today`` is ``empty-mesh`` (today's Dev L2 failures that
export zero triangles).  Every part is a Dev row of
``manifests/corpus-manifest.csv``; the manifest is filtered to
``split == dev`` before any path is resolved, so no held-out file is opened.

``--scan`` reads each Dev file and finds every maximal run of float triples
with the dyn-151 point predicate (``build_dyn151_store_probes._is_point``:
three finite little-endian float32 values, each with ``1e-2 < |v| < 1e5``)
at a 12-byte stride, at every byte offset of the whole file (dyn-151 only
measured inside located store spans).  A run longer than 50 points is kept.
The same bytes read at another float phase give a second, shifted run
(``y z x'`` instead of ``x y z``); a run whose byte span overlaps an already
kept, longer run by half or more is dropped as a phase duplicate.  Each kept
run is plotted, one PNG per part with three orthographic projections (XY,
XZ, YZ), into ``--png-dir`` (outside the repository; PNGs are never
committed).  It writes:

* ``docs/evidence/data/dyn-822-point-runs.csv`` -- one row per kept run:
  byte offset, point count, distinct points, ``diag_fraction``, whether it
  was plotted, bounding box;
* ``docs/evidence/data/dyn-822-render-check.csv`` -- one row per part: run
  counts and the manual judgement columns ``shape_visible`` (``yes``/``no``)
  and ``description``.  A rescan keeps the judgement columns already in the
  file; they are written by a person (or agent) looking at the PNGs, never
  by this script.

``--check`` needs no corpus: it checks the two CSVs' columns, that the part
list equals the dyn-810 ``empty-mesh`` rows (all Dev), that every judgement
is ``yes`` or ``no`` with a description, and that the per-part run counts
match the run CSV.  The judgement itself is manual and is not re-derived.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "manifests" / "corpus-manifest.csv"
FRAME_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-810-p50-negative-map.csv"
DYN151_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-151-store-probes.csv"
RUNS_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-822-point-runs.csv"
PARTS_CSV = ROOT / "docs" / "evidence" / "data" / "dyn-822-render-check.csv"

MIN_POINTS = 51  # "longer than 50 points"
LO, HI = 1e-2, 1e5  # the dyn-151 _is_point magnitude window
DIAG_TOL = 0.05
DIAG_CUT = 0.5
TOP = 12

RUN_COLUMNS = [
    "sha256",
    "run_index",
    "byte_offset",
    "n_points",
    "distinct_points",
    "diag_fraction",
    "plotted",
    "x_min",
    "x_max",
    "y_min",
    "y_max",
    "z_min",
    "z_max",
]
PART_COLUMNS = [
    "sha256",
    "path",
    "dyn129_disposition",
    "size_bytes",
    "dyn151_point_run",
    "runs_gt50",
    "phase_duplicates_dropped",
    "longest_run",
    "runs_plotted",
    "points_plotted",
    "shape_visible",
    "description",
]
JUDGEMENT = ("shape_visible", "description")


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def write_csv(path: Path, columns: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def frame() -> list[dict[str, str]]:
    """The dyn-810 empty-mesh rows joined to their Dev manifest rows."""
    dev = {r["sha256"]: r for r in read_csv(MANIFEST) if r["split"] == "dev"}
    rows = []
    for r in read_csv(FRAME_CSV):
        if r["l2_class_today"] != "empty-mesh":
            continue
        m = dev.get(r["sha256"])
        if m is None:
            raise SystemExit(f"dyn-822: {r['sha256'][:12]} is not a Dev manifest row")
        rows.append(
            {
                "sha256": r["sha256"],
                "path": r["path"],
                "dyn129_disposition": r["dyn129_disposition"],
                "size_bytes": m["size_bytes"],
                "local_path": m["local_path"],
            }
        )
    return sorted(rows, key=lambda r: r["sha256"])


def find_runs(data: bytes):
    """Maximal 12-byte-stride runs of dyn-151 points, longer than 50."""
    import numpy as np

    runs = []
    for phase in range(4):
        n = (len(data) - phase) // 4
        if n < 3:
            continue
        f = np.frombuffer(data, dtype="<f4", count=n, offset=phase)
        a = np.abs(f)
        with np.errstate(invalid="ignore"):
            ok = np.isfinite(f) & (a > LO) & (a < HI)
        trip = ok[:-2] & ok[1:-1] & ok[2:]
        for r in range(3):
            t = trip[r::3].astype(np.int8)
            if not t.any():
                continue
            d = np.diff(np.concatenate(([0], t, [0])))
            starts = np.flatnonzero(d == 1)
            ends = np.flatnonzero(d == -1)
            for s, e in zip(starts, ends):
                k = int(e - s)
                if k >= MIN_POINTS:
                    i0 = r + 3 * int(s)
                    pts = f[i0 : i0 + 3 * k].reshape(k, 3).astype(np.float64)
                    runs.append((phase + 4 * i0, k, pts))
    runs.sort(key=lambda x: (-x[1], x[0]))
    kept: list[tuple[int, int, object]] = []
    dropped = 0
    for off, k, pts in runs:
        lo, hi = off, off + 12 * k
        dup = False
        for koff, kk, _ in kept:
            ov = min(hi, koff + 12 * kk) - max(lo, koff)
            if ov * 2 >= hi - lo:
                dup = True
                break
        if dup:
            dropped += 1
        else:
            kept.append((off, k, pts))
    kept.sort(key=lambda x: x[0])
    return kept, dropped


def diag_fraction(pts) -> float:
    import numpy as np

    scale = np.abs(pts).max(axis=1)
    near = (np.abs(pts[:, 0] - pts[:, 1]) <= DIAG_TOL * scale) & (
        np.abs(pts[:, 1] - pts[:, 2]) <= DIAG_TOL * scale
    )
    return float(near.mean())


VIEWS = ((0, 1, "XY"), (0, 2, "XZ"), (1, 2, "YZ"))


def _draw(ax, pts, color, label: str) -> None:
    ax.plot(pts[:, 0], pts[:, 1], "-", lw=0.3, color=color, alpha=0.5)
    ax.scatter(pts[:, 0], pts[:, 1], s=2, color=color)
    ax.set_title(label, fontsize=8)
    ax.set_aspect("equal", adjustable="datalim")
    ax.tick_params(labelsize=6)


def plot(path: Path, title: str, runs) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, axes = plt.subplots(1, 3, figsize=(15, 5.4))
    cmap = plt.get_cmap("tab20")
    for ax, (i, j, lab) in zip(axes, VIEWS):
        for n, (_, _, pts) in enumerate(runs):
            _draw(ax, pts[:, [i, j]], cmap(n % 20), lab)
    fig.suptitle(title, fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


def plot_top(path: Path, title: str, runs) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    top = sorted(runs, key=lambda r: (-r[1], r[0]))[:TOP]
    fig, axes = plt.subplots(len(top), 3, figsize=(12, 3.2 * len(top)), squeeze=False)
    for row, (off, k, pts) in zip(axes, top):
        for ax, (i, j, lab) in zip(row, VIEWS):
            _draw(ax, pts[:, [i, j]], "tab:blue", f"@{off} n={k} {lab}")
    fig.suptitle(title, fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=70)
    plt.close(fig)


def scan(corpus_root: Path, png_dir: Path) -> int:
    parts = frame()
    old = {r["sha256"]: r for r in read_csv(PARTS_CSV)} if PARTS_CSV.exists() else {}
    d151 = {r["sha256"]: r["point_run"] for r in read_csv(DYN151_CSV)}
    png_dir.mkdir(parents=True, exist_ok=True)
    run_rows: list[dict[str, object]] = []
    part_rows: list[dict[str, object]] = []
    for p in parts:
        data = (corpus_root / p["local_path"]).read_bytes()
        runs, dropped = find_runs(data)
        shown = []
        for n, (off, k, pts) in enumerate(runs):
            lo, hi = pts.min(axis=0), pts.max(axis=0)
            dfrac = diag_fraction(pts)
            if dfrac < DIAG_CUT:
                shown.append((off, k, pts))
            run_rows.append(
                {
                    "sha256": p["sha256"],
                    "run_index": n,
                    "byte_offset": off,
                    "n_points": k,
                    "distinct_points": len({tuple(q) for q in pts.tolist()}),
                    "diag_fraction": f"{dfrac:.3f}",
                    "plotted": "yes" if dfrac < DIAG_CUT else "no",
                    "x_min": f"{lo[0]:.6g}",
                    "x_max": f"{hi[0]:.6g}",
                    "y_min": f"{lo[1]:.6g}",
                    "y_max": f"{hi[1]:.6g}",
                    "z_min": f"{lo[2]:.6g}",
                    "z_max": f"{hi[2]:.6g}",
                }
            )
        if shown:
            title = (
                f"{p['sha256'][:12]} {p['path']} ({len(shown)} of {len(runs)} "
                "run(s) > 50 points; scalar sequences left out)"
            )
            plot(png_dir / f"{p['sha256'][:12]}.png", title, shown)
            if len(shown) > TOP:
                plot_top(png_dir / f"{p['sha256'][:12]}-top.png", title, shown)
        prev = old.get(p["sha256"], {})
        part_rows.append(
            {
                "sha256": p["sha256"],
                "path": p["path"],
                "dyn129_disposition": p["dyn129_disposition"],
                "size_bytes": p["size_bytes"],
                "dyn151_point_run": d151.get(p["sha256"], ""),
                "runs_gt50": len(runs),
                "phase_duplicates_dropped": dropped,
                "longest_run": max((k for _, k, _ in runs), default=0),
                "runs_plotted": len(shown),
                "points_plotted": sum(k for _, k, _ in shown),
                **{c: prev.get(c, "") for c in JUDGEMENT},
            }
        )
        print(f"{p['sha256'][:12]} runs={len(runs)} dropped={dropped}", flush=True)
    write_csv(RUNS_CSV, RUN_COLUMNS, run_rows)
    write_csv(PARTS_CSV, PART_COLUMNS, part_rows)
    print(f"dyn-822: {len(part_rows)} parts, {len(run_rows)} run(s), PNGs in {png_dir}")
    return 0


def header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as fh:
        return next(csv.reader(fh))


def check() -> int:
    problems: list[str] = []
    for path, cols in ((RUNS_CSV, RUN_COLUMNS), (PARTS_CSV, PART_COLUMNS)):
        if header(path) != cols:
            problems.append(f"{path.name}: columns differ from {cols}")
    parts = read_csv(PARTS_CSV)
    runs = read_csv(RUNS_CSV)
    want = [p["sha256"] for p in frame()]
    got = [p["sha256"] for p in parts]
    if got != want:
        problems.append(
            f"{PARTS_CSV.name}: part list is not the {len(want)} dyn-810 empty-mesh "
            f"Dev rows in sha256 order (got {len(got)})"
        )
    per_part: dict[str, list[int]] = {}
    shown: dict[str, list[int]] = {}
    for r in runs:
        per_part.setdefault(r["sha256"], []).append(int(r["n_points"]))
        if int(r["n_points"]) < MIN_POINTS:
            problems.append(f"{RUNS_CSV.name}: run of {r['n_points']} points kept")
        if r["plotted"] != ("yes" if float(r["diag_fraction"]) < DIAG_CUT else "no"):
            problems.append(
                f"{RUNS_CSV.name}: plotted flag disagrees with diag_fraction"
            )
        if r["plotted"] == "yes":
            shown.setdefault(r["sha256"], []).append(int(r["n_points"]))
    for p in parts:
        sha = p["sha256"][:12]
        ks = per_part.get(p["sha256"], [])
        vs = shown.get(p["sha256"], [])
        if int(p["runs_gt50"]) != len(ks) or int(p["runs_plotted"]) != len(vs):
            problems.append(f"{sha}: run counts differ from {RUNS_CSV.name}")
        if int(p["points_plotted"]) != sum(vs):
            problems.append(f"{sha}: points_plotted differs from {RUNS_CSV.name}")
        if int(p["longest_run"]) != max(ks, default=0):
            problems.append(f"{sha}: longest_run differs from {RUNS_CSV.name}")
        if p["shape_visible"] not in ("yes", "no"):
            problems.append(f"{sha}: shape_visible must be yes or no")
        if not p["description"].strip():
            problems.append(f"{sha}: empty description")
        if p["shape_visible"] == "yes" and not vs:
            problems.append(f"{sha}: shape visible with no run to plot")
    if set(per_part) - set(got):
        problems.append(f"{RUNS_CSV.name}: runs for parts outside the frame")
    if problems:
        for msg in problems:
            print(f"dyn-822: FAIL {msg}", file=sys.stderr)
        return 1
    yes = sum(p["shape_visible"] == "yes" for p in parts)
    print(f"dyn-822: ok, {len(parts)} parts ({yes} shape visible), {len(runs)} run(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="offline CSV check")
    parser.add_argument("--scan", action="store_true", help="scan the Dev corpus")
    parser.add_argument("--corpus-root", type=Path, help="Dev corpus root")
    parser.add_argument(
        "--png-dir",
        type=Path,
        default=Path("/tmp/n808-png"),
        help="where the PNGs go (outside the repo)",
    )
    args = parser.parse_args(argv)
    if args.check:
        return check()
    if args.scan:
        if args.corpus_root is None:
            parser.error("--scan needs --corpus-root")
        if args.png_dir.resolve().is_relative_to(ROOT):
            parser.error("--png-dir must be outside the repository")
        return scan(args.corpus_root, args.png_dir)
    parser.error("give --scan or --check")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
