#!/usr/bin/env python3
"""Name the open mesh components of the N-453 rule-3 parts and what the cap retry did (#868).

Runs the production emitter on each part of ``n453-open-components.csv`` and
records, for the first extraction, the solids it kept, their volume and the
components it left out, then the result of the planar-cap retry::

    python scripts/triage/n453_open_components.py --corpus-root DIR            # rewrite the CSV
    python scripts/triage/n453_open_components.py --corpus-root DIR --check    # fail on any drift
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSV_PATH = ROOT / "docs/evidence/data/n453-open-components.csv"
COLUMNS = ["sha12", "solids", "kept_volume_mm3", "left_out", "caps", "boundary_edges_after_caps", "retry"]

sys.path[:0] = [str(ROOT / "src"), str(ROOT / "scripts" / "triage")]
import exact_step_emitter as emitter  # noqa: E402

from catpart.brep import exact_solid  # noqa: E402


def measure(sha12: str, path: Path) -> dict[str, object]:
    extractions, closures = [], []
    extract, close = exact_solid.extract_closed_components, emitter._apply_shell_closure

    def spy_extract(*args, **kwargs):
        extractions.append(extract(*args, **kwargs))
        return extractions[-1]

    def spy_close(*args, **kwargs):
        result = close(*args, **kwargs)
        if kwargs["planar_caps"]:
            closures.append(result[3])
        return result

    exact_solid.extract_closed_components, emitter._apply_shell_closure = spy_extract, spy_close
    try:
        export, _, _ = emitter.emit_exact_step(path)
    finally:
        exact_solid.extract_closed_components, emitter._apply_shell_closure = extract, close
    first, caps = extractions[0], closures[0] if closures else {}
    if export.metadata.get("rescue_dropped_components"):
        retry = "kept"
    elif caps.get("shell_closure_planar_caps"):
        retry = "refused after the caps"
    else:
        retry = "no cap closes it" if first.excluded else "not needed"
    return {
        "sha12": sha12,
        "solids": len(first.solids),
        "kept_volume_mm3": round(sum(c.signed_volume for s in first.solids for c in (s.outer, *s.voids)), 6),
        "left_out": ";".join(f"{c.triangle_count} triangles {c.reason}" for c in first.excluded),
        "caps": caps.get("shell_closure_planar_caps", 0),
        "boundary_edges_after_caps": caps.get("shell_closure_boundary_after", ""),
        "retry": retry,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)
    with (ROOT / "manifests/corpus-manifest.csv").open(newline="", encoding="utf-8") as handle:
        dev = {r["sha256"][:12]: r["local_path"] for r in csv.DictReader(handle) if r["split"] == "dev"}
    with CSV_PATH.open(newline="", encoding="utf-8") as handle:
        shas = [row["sha12"] for row in csv.DictReader(handle)]
    out = io.StringIO()
    writer = csv.DictWriter(out, COLUMNS, lineterminator="\n")
    writer.writeheader()
    for sha12 in shas:
        writer.writerow(measure(sha12, args.corpus_root / dev[sha12]))
    if not args.check:
        CSV_PATH.write_text(out.getvalue(), encoding="utf-8")
        return 0
    same = out.getvalue() == CSV_PATH.read_text(encoding="utf-8")
    print("n453-open-components.csv:", "OK" if same else "DRIFT")
    return 0 if same else 1


if __name__ == "__main__":
    raise SystemExit(main())
