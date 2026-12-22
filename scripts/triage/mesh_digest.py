#!/usr/bin/env python3
"""One Dev part: CPU seconds of ``export_mesh_with_faces`` and a digest of its whole result.

Run it once per part with the code of each side, then join the two outputs by sha12: an equal digest
means the same vertices, triangles and face groups in the same order.  ``--checkout`` is the code
under test, so one copy of this script measures both sides.

    mesh_digest.py --checkout <worktree> --corpus-root <dir> SHA12 [SHA12 ...]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
import time
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("sha12", nargs="+")
    args = parser.parse_args()

    sys.path.insert(0, str(args.checkout / "src"))
    from catpart.geometry.export import export_mesh_with_faces

    with (args.checkout / "manifests/corpus-manifest.csv").open(
        newline="", encoding="utf-8"
    ) as f:
        dev = {
            r["sha256"][:12]: r["local_path"]
            for r in csv.DictReader(f)
            if r["split"] == "dev"
        }
    out = csv.writer(sys.stdout, lineterminator="\n")
    for sha12 in args.sha12:
        data = (args.corpus_root / dev[sha12]).read_bytes()
        start = time.process_time()
        try:
            result = export_mesh_with_faces(data)
            triangles, digest = (
                len(result[2]),
                hashlib.sha256(repr(result).encode()).hexdigest()[:16],
            )
        except (
            Exception
        ) as error:  # a refusal is a result too: both sides must refuse the same way
            triangles, digest = 0, f"{type(error).__name__}: {error}"[:80]
        out.writerow([sha12, triangles, round(time.process_time() - start, 2), digest])
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
