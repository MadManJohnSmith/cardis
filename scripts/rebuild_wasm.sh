#!/bin/bash
# Repeatable WASM rebuild script: builds the release web package with the
# pinned Rust toolchain (port/rust-toolchain.toml) and pinned wasm-pack
# (0.15.1, wasm-opt = false in port/Cargo.toml), strips generated .gitignore
# files, and synchronizes port/pkg/ and site/viewer/pkg/ together.
set -e -o pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if ! command -v cargo >/dev/null 2>&1; then
  echo "rebuild_wasm: FAIL — cargo not found on PATH." >&2
  echo "              Install rustup, then run 'rustup toolchain install' inside port/." >&2
  exit 1
fi

if ! command -v wasm-pack >/dev/null 2>&1; then
  echo "rebuild_wasm: FAIL — wasm-pack not found on PATH." >&2
  echo "              Install pinned wasm-pack 0.15.1 (see .github/workflows/ci.yml)." >&2
  exit 1
fi

echo "rebuild_wasm: building port/pkg via wasm-pack --target web --release"
(
  cd "$ROOT/port"
  wasm-pack build --target web --release --out-dir pkg
)

rm -f "$ROOT/port/pkg/.gitignore"
rm -rf "$ROOT/site/viewer/pkg"
cp -R "$ROOT/port/pkg" "$ROOT/site/viewer/pkg"
rm -f "$ROOT/site/viewer/pkg/.gitignore"

diff -q -r "$ROOT/port/pkg" "$ROOT/site/viewer/pkg"

if command -v node >/dev/null 2>&1; then
  DIGEST="$(node --input-type=module -e '
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
const pkgDir = process.argv[1];
const mod = await import(pathToFileURL(join(pkgDir, "port.js")).href);
mod.initSync({ module: readFileSync(join(pkgDir, "port_bg.wasm")) });
process.stdout.write(String(mod.wasm_source_digest()));
' "$ROOT/port/pkg")"
  echo "rebuild_wasm: OK — port/pkg and site/viewer/pkg synced (source digest: $DIGEST)"
else
  echo "rebuild_wasm: OK — port/pkg and site/viewer/pkg synced"
fi
