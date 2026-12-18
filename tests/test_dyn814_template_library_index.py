"""The dyn-814 template library index (issue #894, prep for #87).

Reads only the committed index CSV and the corpus manifest, so it runs in
CI without the corpus: every sha256 is a Dev CATPart of the manifest, and
the index covers pad, pocket and hole.  The selection itself is rebuilt by
``scripts/triage/build_dyn814_template_library_index.py --corpus-root DIR``.
"""

from __future__ import annotations

import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "docs/evidence/data/dyn-814-template-library-index.csv"
MANIFEST = ROOT / "manifests/corpus-manifest.csv"


def _rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_every_sha256_is_a_dev_part_of_the_manifest() -> None:
    manifest = {row["sha256"]: row for row in _rows(MANIFEST)}
    index = _rows(INDEX)
    assert len(index) == 20
    assert len({row["sha256"] for row in index}) == 20
    for row in index:
        entry = manifest.get(row["sha256"])
        assert entry is not None, f"{row['sha256']}: not in the manifest"
        assert entry["split"] == "dev", f"{row['sha256']}: not Dev"
        assert entry["kind"] == "part"
        assert (row["repo"], row["path"], row["size_bytes"]) == (
            entry["repo"], entry["path"], entry["size_bytes"]
        )


def test_index_covers_pad_pocket_and_hole() -> None:
    index = _rows(INDEX)
    covered = {t for row in index for t in row["feature_types"].split(";")}
    assert {"pad", "pocket", "hole"} <= covered
    for row in index:
        assert row["picked_for"] in row["feature_types"].split(";")
        assert row["description"]
    assert [row["rank"] for row in index] == [str(n) for n in range(1, 21)]
