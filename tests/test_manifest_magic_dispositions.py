"""Manifest ingest guard (N-106, #805): magic_ok=no rows need a disposition."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "check_manifest_magic_dispositions",
    ROOT / "scripts" / "triage" / "check_manifest_magic_dispositions.py",
)
assert _spec and _spec.loader
guard = importlib.util.module_from_spec(_spec)
sys.modules["check_manifest_magic_dispositions"] = guard
_spec.loader.exec_module(guard)

HEADER = ["sha256", "kind", "split", "local_path", "magic_ok"]
DISPOSED = "230b0591fc55dd46bfd7f90300f20dcb0a0e1b2cb58467e1c4c7e7b323a0f719"
NEW = "f" * 64


def _manifest(tmp_path: Path, *rows: tuple[str, ...]) -> Path:
    path = tmp_path / "manifest.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADER)
        for sha, magic, *split in rows:
            writer.writerow(
                [
                    sha,
                    "part",
                    split[0] if split else "dev",
                    f"corpus/x/{sha[:6]}.CATPart",
                    magic,
                ]
            )
    return path


def test_head_manifest_passes() -> None:
    failures, covered = guard.problems()
    assert failures == []
    assert len(covered) == 6
    assert {d for _, d, _ in covered} == {"honest-limit"}
    assert guard.main(["--check"]) == 0


def test_new_magic_no_row_without_disposition_fails(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, (DISPOSED, "no"), ("a" * 64, "yes"), (NEW, "no"))
    failures, covered = guard.problems(manifest)
    assert [sha for sha, _, _ in covered] == [DISPOSED]
    assert len(failures) == 1 and NEW[:12] in failures[0] and ":4:" in failures[0]
    assert guard.main(["--check", "--manifest", str(manifest)]) == 1


def test_empty_disposition_does_not_count(tmp_path: Path) -> None:
    source = tmp_path / "dispositions.csv"
    source.write_text(
        f"sha256,disposition\n{NEW},\n{DISPOSED},honest-limit\n", encoding="utf-8"
    )
    manifest = _manifest(tmp_path, (NEW, "no"), (DISPOSED, "no"))
    failures, _ = guard.problems(manifest, (source,))
    assert len(failures) == 1 and NEW[:12] in failures[0]


def test_a_new_source_admits_the_row(tmp_path: Path) -> None:
    source = tmp_path / "dispositions.csv"
    source.write_text(f"sha256,disposition\n{NEW},honest-limit\n", encoding="utf-8")
    manifest = _manifest(tmp_path, (NEW, "no"), (DISPOSED, "no"))
    sources = (*guard.DISPOSITION_SOURCES, source)
    assert guard.problems(manifest, sources)[0] == []
    argv = [
        "--check",
        "--manifest",
        str(manifest),
        "--dispositions",
        *map(str, sources),
    ]
    assert guard.main(argv) == 0


def test_unknown_magic_value_fails(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, (NEW, ""))
    failures, _ = guard.problems(manifest)
    assert len(failures) == 1 and "magic_ok=''" in failures[0]


def test_held_out_rows_are_not_gated(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, (NEW, "no", "held-out"), ("b" * 64, "", "held-out"))
    assert guard.problems(manifest) == ([], [])


def test_unknown_split_value_fails(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path, (NEW, "no", "Dev"))
    failures, _ = guard.problems(manifest)
    assert len(failures) == 1 and "split='Dev'" in failures[0]
