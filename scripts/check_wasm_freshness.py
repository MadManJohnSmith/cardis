#!/usr/bin/env python3
"""Verify that committed WASM packages match current Rust sources.

Cross-OS freshness check for CI and ``scripts/check.sh``:
1. Computes the canonical SHA-256 source digest over ``port/src/``,
   ``port/Cargo.toml``, and ``port/Cargo.lock`` (matching ``port/build.rs``).
2. Loads the committed ``port/pkg/`` WASM binary in Node and verifies that
   ``wasm_source_digest()`` matches the computed source digest.
3. Verifies ``port/pkg/`` and ``site/viewer/pkg/`` are byte-identical and
   contain no generated ``.gitignore``.
4. When ``--check-dir`` (e.g. ``port/target/wasm-pack-check``) is provided,
   verifies that all generated JS/TS/JSON bindings match ``port/pkg/``
   byte-for-byte and that the freshly built check-dir WASM reports the same
   source digest (without requiring cross-OS byte equality of ``port_bg.wasm``).

Read-only: never modifies tracked files in ``port/pkg/`` or ``site/viewer/pkg/``.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import struct
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_NODE_READ_DIGEST = """
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const pkgDir = process.argv[1];
const mod = await import(pathToFileURL(join(pkgDir, "port.js")).href);
if (typeof mod.wasm_source_digest !== "function") {
  console.error("wasm_source_digest export is missing (stale WASM bundle)");
  process.exit(2);
}
mod.initSync({ module: readFileSync(join(pkgDir, "port_bg.wasm")) });
process.stdout.write(String(mod.wasm_source_digest()) + "\\n");
""".strip()


def compute_source_digest(port_dir: Path) -> str:
    """Compute the deterministic SHA-256 digest matching ``port/build.rs``."""
    files: list[tuple[str, Path]] = [
        ("Cargo.lock", port_dir / "Cargo.lock"),
        ("Cargo.toml", port_dir / "Cargo.toml"),
    ]
    src_dir = port_dir / "src"
    if not src_dir.is_dir():
        raise FileNotFoundError(f"missing Rust source directory: {src_dir}")

    for path in src_dir.rglob("*"):
        if path.name == ".DS_Store" or not path.is_file():
            continue
        rel_posix = path.relative_to(port_dir).as_posix()
        files.append((rel_posix, path))

    files.sort(key=lambda item: item[0])

    hasher = hashlib.sha256()
    for rel_posix, path in files:
        contents = path.read_bytes()
        hasher.update(rel_posix.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(struct.pack("<Q", len(contents)))
        hasher.update(contents)
        hasher.update(b"\0")
    return hasher.hexdigest()


def read_wasm_digest(pkg_dir: Path) -> tuple[str | None, str | None]:
    """Load ``pkg_dir`` in Node and return ``(digest, error_message)``."""
    if shutil.which("node") is None:
        return None, "node is not on PATH; cannot read embedded WASM source digest"
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _NODE_READ_DIGEST, str(pkg_dir.resolve())],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip() or f"node exited {proc.returncode}"
        return None, f"failed to read wasm_source_digest() from {pkg_dir}: {detail}"
    digest = proc.stdout.strip()
    if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        return None, f"unexpected wasm_source_digest() output from {pkg_dir}: {digest!r}"
    return digest, None


def _dir_files(directory: Path, *, ignore: set[str] | None = None) -> dict[str, Path]:
    ignored = ignore or set()
    return {
        p.relative_to(directory).as_posix(): p
        for p in sorted(directory.rglob("*"))
        if p.is_file() and p.name not in ignored
    }


def check_pkg_sync(port_pkg: Path, viewer_pkg: Path) -> list[str]:
    """Verify ``port/pkg`` and ``site/viewer/pkg`` are byte-identical with no .gitignore."""
    errors: list[str] = []
    for label, pkg in (("port/pkg", port_pkg), ("site/viewer/pkg", viewer_pkg)):
        if not pkg.is_dir():
            errors.append(f"missing package directory: {label} ({pkg})")
        elif (pkg / ".gitignore").exists():
            errors.append(f"unexpected .gitignore in {label}; remove it via scripts/rebuild_wasm.sh")
    if errors:
        return errors

    files_a = _dir_files(port_pkg)
    files_b = _dir_files(viewer_pkg)
    if set(files_a) != set(files_b):
        only_a = sorted(set(files_a) - set(files_b))
        only_b = sorted(set(files_b) - set(files_a))
        errors.append(
            f"port/pkg and site/viewer/pkg file lists differ (only in port/pkg: {only_a}, "
            f"only in site/viewer/pkg: {only_b})"
        )
        return errors

    for rel, path_a in files_a.items():
        if path_a.read_bytes() != files_b[rel].read_bytes():
            errors.append(f"port/pkg/{rel} and site/viewer/pkg/{rel} differ")
    return errors


def check_bindings_match(port_pkg: Path, check_dir: Path, expected_digest: str) -> list[str]:
    """Verify generated JS/TS/JSON bindings match ``check_dir`` and digest agrees."""
    errors: list[str] = []
    if not check_dir.is_dir():
        return [f"missing wasm-pack check directory: {check_dir}"]

    ignore = {".gitignore", "port_bg.wasm"}
    committed = _dir_files(port_pkg, ignore=ignore)
    fresh = _dir_files(check_dir, ignore=ignore)
    if set(committed) != set(fresh):
        only_committed = sorted(set(committed) - set(fresh))
        only_fresh = sorted(set(fresh) - set(committed))
        errors.append(
            f"generated JS/TS bindings file list drifted vs {check_dir} "
            f"(only in port/pkg: {only_committed}, only in check-dir: {only_fresh})"
        )
    else:
        for rel, path_committed in committed.items():
            if path_committed.read_bytes() != fresh[rel].read_bytes():
                errors.append(f"generated binding port/pkg/{rel} differs from {check_dir}/{rel}")

    fresh_digest, err = read_wasm_digest(check_dir)
    if err is not None:
        errors.append(err)
    elif fresh_digest != expected_digest:
        errors.append(
            f"check-dir WASM digest ({fresh_digest}) does not match computed source digest "
            f"({expected_digest}); port/build.rs and scripts/check_wasm_freshness.py disagree"
        )
    return errors


def check_freshness(repo_root: Path, check_dir: Path | None = None) -> tuple[str, list[str]]:
    """Run all freshness checks and return ``(expected_digest, errors)``."""
    port_dir = repo_root / "port"
    port_pkg = port_dir / "pkg"
    viewer_pkg = repo_root / "site" / "viewer" / "pkg"

    expected_digest = compute_source_digest(port_dir)
    errors: list[str] = []

    errors.extend(check_pkg_sync(port_pkg, viewer_pkg))

    committed_digest, err = read_wasm_digest(port_pkg)
    if err is not None:
        errors.append(err)
    elif committed_digest != expected_digest:
        errors.append(
            f"committed WASM digest ({committed_digest}) does not match current Rust source "
            f"digest ({expected_digest})"
        )

    if check_dir is not None:
        errors.extend(check_bindings_match(port_pkg, check_dir, expected_digest))

    return expected_digest, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=REPO_ROOT,
        help="Repository root containing port/ and site/viewer/pkg/",
    )
    parser.add_argument(
        "--check-dir",
        type=Path,
        default=None,
        help="Optional wasm-pack check output dir (e.g. port/target/wasm-pack-check) to verify JS/TS bindings",
    )
    args = parser.parse_args()

    check_dir = args.check_dir
    if check_dir is not None and not check_dir.is_absolute():
        check_dir = args.repo_root / check_dir

    expected_digest, errors = check_freshness(args.repo_root, check_dir=check_dir)
    if errors:
        print("wasm-freshness: FAIL", file=sys.stderr)
        for item in errors:
            print(f"  - {item}", file=sys.stderr)
        print(
            "  Rebuild and sync both packages with: scripts/rebuild_wasm.sh",
            file=sys.stderr,
        )
        return 1

    print(f"wasm-freshness: OK (source digest: {expected_digest})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
