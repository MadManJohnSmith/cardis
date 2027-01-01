#!/bin/bash
# Local merge gate (ticket #38): mirrors .github/workflows/ci.yml —
# pinned ruff + pytest over the corpus-free suite, plus the port/
# crate's cargo steps (Phase 5 spec §7, ticket #51) — before history
# reaches main. CI remains the authority; this script is the local copy
# of the same checks (see dispatch-recipes.md hard rules).
set -e -o pipefail
# Hook-safe root: a pre-push hook exports GIT_DIR, and `git rev-parse
# --show-toplevel` would then resolve to the hook's repository instead of
# this checkout (the gate must always test the tree it lives in).
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if [ -x .venv/bin/python ]; then
  PY=.venv/bin/python
  RUFF=.venv/bin/ruff
else
  PY=python3
  RUFF=ruff
  # A worktree without .venv must not pass silently against the system
  # interpreter (the stage-7 pipe-masking incident; 2026-11-13 retro
  # candidate 8 — the gate exercised a shadow environment and the
  # mismatch surfaced only as a skip-count difference).
  "$PY" -c "import catpart" 2>/dev/null || {
    echo "check: FAIL — no .venv here and the system python3 cannot import catpart." >&2
    echo "        Set up first: python -m venv .venv && .venv/bin/pip install -e '.[test,lint]'" >&2
    echo "        ('.[test]' alone misses the pinned ruff — review F3, ticket #51)." >&2
    exit 1
  }
fi
# Fail before the slow steps, not after them, when `npm ci` was never run here.
if [ ! -x node_modules/.bin/eslint ]; then
  echo "check: FAIL — node_modules/.bin/eslint not found." >&2
  echo "        Install the pinned JS linter first: npm ci" >&2
  exit 1
fi
echo "check: PY=$PY RUFF=$RUFF"
echo "check: ruff check ."
"$RUFF" check .
echo "check: pytest -n auto -q"
"$PY" -m pytest -n auto -q
# Evidence checks (N-934, #950): scripts/triage/checks.toml lists every
# committed CSV checker and every scripts/triage builder that takes --check,
# with its probe result; this runs the corpus-free green entries in parallel.
# Add a new checker to the registry, not here (tests/test_checks_registry.py).
echo "check: evidence registry (scripts/triage/checks.toml)"
"$PY" scripts/triage/checks_registry.py run
# dyn-48 see-body parity fixtures: the committed JSON stays Python-fresh.
echo "check: see-body parity fixtures"
"$PY" -m pytest -q tests/test_seebody_gp_parity_fixtures.py
# dyn-41: every repo-relative link in GLOSSARY.md and docs/adr/*.md resolves.
echo "check: glossary/ADR links"
"$PY" -m pytest -q tests/test_glossary_links.py
# Port crate (Phase 5 spec §7, ticket #51): the cargo steps mirror
# ci.yml's port job, same order. From V0 the Rust toolchain is a
# REQUIRED dev dependency — a machine without it fails the gate
# loudly here exactly as the CI job would fail; nothing skips
# silently.
if ! command -v cargo >/dev/null 2>&1; then
  echo "check: FAIL — cargo not found. From V0 the Rust toolchain is a" >&2
  echo "        required dev dependency (spec §7; ticket #51). Install" >&2
  echo "        rustup, then run 'rustup toolchain install' inside port/" >&2
  echo "        (port/rust-toolchain.toml pins channel, components and" >&2
  echo "        the wasm32 target)." >&2
  exit 1
fi
cd port
echo "check: cargo build (native)"
cargo build --locked
echo "check: cargo build (wasm32-unknown-unknown)"
cargo build --locked --target wasm32-unknown-unknown
echo "check: cargo fmt --check (port)"
cargo fmt --check
echo "check: cargo clippy -D warnings (port, native all-targets)"
cargo clippy --locked --all-targets -- -D warnings
echo "check: cargo clippy -D warnings (port, wasm32-unknown-unknown all-targets)"
cargo clippy --locked --target wasm32-unknown-unknown --all-targets -- -D warnings
echo "check: cargo test (port)"
SPEC_TREE_PARITY_REQUIRE=1 cargo test --locked
# V4 (ticket #43, spec §7 step 6): the shipped-artifact steps mirror
# ci.yml's port job — wasm-pack pinned 0.15.1 (recorded on the ticket
# per §2.1). The build goes to a check dir OUTSIDE the committed pkg/
# (port/pkg/ + site/viewer/pkg/ are reviewed artifacts; refreshing them
# is a deliberate maintainer step, never a gate side effect). The Node
# tests RUN the shipped artifact on the §7 fixture subset. Playwright
# stays LOCAL (scripts/viewer_acceptance.py — never CI, §7).
if ! command -v wasm-pack >/dev/null 2>&1; then
  echo "check: FAIL — wasm-pack not found. From V4 it is a required dev" >&2
  echo "        dependency for these steps (spec §7 step 6; ticket #43)." >&2
  echo "        Install the pinned release:" >&2
  echo "        curl -sSLO https://github.com/wasm-bindgen/wasm-pack/releases/download/v0.15.1/wasm-pack-v0.15.1-x86_64-unknown-linux-musl.tar.gz" >&2
  echo "        (sha256 410101009739b9d01c7d5affaaad6e9c9a24b4cba6791a4805db8e89b9bf7af2;" >&2
  echo "        untar and put wasm-pack on PATH)." >&2
  exit 1
fi
if ! command -v node >/dev/null 2>&1; then
  echo "check: FAIL — node not found. Node.js (v22 in CI) is a required dev" >&2
  echo "        dependency for wasm-pack test --node, viewer tests, WASM" >&2
  echo "        freshness, and strict WASM parity checks." >&2
  echo "        Install Node.js 22 (e.g. via nvm: 'nvm install 22') and put" >&2
  echo "        node on PATH." >&2
  exit 1
fi
echo "check: wasm-pack build --target web --release (check dir)"
wasm-pack build --target web --release --out-dir target/wasm-pack-check
WASM_MAX_BYTES=1050000
WASM_BYTES=$(wc -c < target/wasm-pack-check/port_bg.wasm)
echo "check: port_bg.wasm size (${WASM_BYTES} bytes <= ${WASM_MAX_BYTES} ceiling)"
if [ "$WASM_BYTES" -gt "$WASM_MAX_BYTES" ]; then
  echo "check: FAIL — port_bg.wasm is ${WASM_BYTES} bytes (ceiling ${WASM_MAX_BYTES})." >&2
  echo "        Verify [profile.release] in port/Cargo.toml (opt-level, lto, strip)." >&2
  exit 1
fi
echo "check: wasm-pack test --node (the shipped artifact runs)"
wasm-pack test --node
# V4 review F1 (ticket #43, 2026-11-14): the two committed pkg copies
# must never drift — the shipped viewer (site/viewer/pkg/, what
# gh-pages serves verbatim) stays byte-identical to the built crate
# (port/pkg/). Refresh both together or neither.
echo "check: pkg sync (port/pkg vs site/viewer/pkg)"
cd "$ROOT"
diff -q -r port/pkg site/viewer/pkg || {
  echo "check: FAIL — port/pkg and site/viewer/pkg have diverged." >&2
  echo "        Rebuild with scripts/rebuild_wasm.sh to refresh BOTH copies together." >&2
  exit 1
}
# JavaScript syntax, bug-only ESLint, and Node.js frontend tests (mirroring ci.yml's port job).
echo "check: JavaScript syntax (node --check)"
node scripts/check_js_syntax.mjs
echo "check: JavaScript lint (eslint)"
./node_modules/.bin/eslint --max-warnings 0 site scripts tests
echo "check: node --test tests/*.mjs"
node --test tests/*.mjs
echo "check: WASM freshness (source digest, pkg sync, JS/TS bindings)"
"$PY" scripts/check_wasm_freshness.py --check-dir port/target/wasm-pack-check
echo "check: synthetic Python / Native Rust / WASM product parity"
PRODUCT_PARITY_REQUIRE=1 "$PY" -m pytest -v tests/test_product_parity.py
echo "check: synthetic Python / Native Rust / WASM geometry parity"
GEOMETRY_PARITY_REQUIRE=1 "$PY" -m pytest -v tests/test_geometry_parity.py
echo "check: synthetic Python / Native Rust byte-map parity"
BYTE_MAP_PARITY_REQUIRE=1 "$PY" -m pytest -v tests/test_byte_map_rust_parity.py

# Phase 6 retro (candidate 1): wire Playwright acceptance test if installed.
if "$PY" -c "import playwright" >/dev/null 2>&1; then
  echo "check: python scripts/assembly_viewer_acceptance.py"
  "$PY" scripts/assembly_viewer_acceptance.py
else
  echo "check: SKIP assembly viewer acceptance — playwright not installed in $PY."
fi
