# AGENTS.md

Entry point for agents: `docs/agents/START.md`.

## Subagents

- Work in the active thread, where the user can follow it, unless they ask for delegation or a swarm.
- When they do, start each child with T3 Code's `delegate_task` and `isolation: "worktree"`, one issue per child, and follow `docs/agents/swarm-brief.md`. That gives the child a card the user can open and a checkout of its own. Your harness's native subagent tool gives neither, so leave it unused here.

## Build VM

- **The GCP build VM is the default for heavy work.** Run `scripts/check.sh`, the `port/` cargo + wasm steps and corpus triage runs (sharded) with `cloud-build run -- '<command>'`, as in the recipes of `docs/agents/cloud-build.md`. This applies even where an older plan or handoff says to run them locally under `MemoryMax`/`CARGO_BUILD_JOBS` caps or the corpus `flock`. Builds, tests and corpus runs only, no agents there.
- Run locally only: a single test file or a quick `ruff`/`pytest -k`, the quick viewer checks (`diff -q -r port/pkg site/viewer/pkg`, `npm run check:js`, and `node --test tests/*.mjs`, which also run in `scripts/check.sh` and CI's `port` job), the Playwright assembly viewer acceptance (the VM has no Playwright, so `check.sh` skips it there), or a fallback after `cloud-build` fails twice in a row. Say in the report which gate ran where.
- To install the pinned JavaScript linter and run the exact JS syntax + ESLint checks used by CI and `scripts/check.sh`, run `npm ci` once, then `npm run check:js` (which executes `node scripts/check_js_syntax.mjs` and `./node_modules/.bin/eslint --max-warnings 0 site scripts tests`).
- `scripts/check.sh` mirrors CI's `port` job: it requires `cargo`, `wasm-pack`, and `node` on `PATH`, and enforces `diff -q -r port/pkg site/viewer/pkg`, `npm run check:js`, `node --test tests/*.mjs`, `python scripts/check_wasm_freshness.py --check-dir port/target/wasm-pack-check`, and all four strict parity suites (`SPEC_TREE_PARITY_REQUIRE=1`, `PRODUCT_PARITY_REQUIRE=1`, `GEOMETRY_PARITY_REQUIRE=1`, and `BYTE_MAP_PARITY_REQUIRE=1`).
- Standalone WASM and strict parity commands (run on the build VM for heavy cargo/wasm work, or locally for quick targeted checks):
  - Rebuild and sync `port/pkg/` and `site/viewer/pkg/`: `scripts/rebuild_wasm.sh`
  - Verify WASM source digest, pkg sync, and JS/TS bindings: `python scripts/check_wasm_freshness.py`
  - Strict Rust spec-tree parity: `cd port && SPEC_TREE_PARITY_REQUIRE=1 cargo test --locked --test spec_tree_parity`
  - Strict product parity: `PRODUCT_PARITY_REQUIRE=1 python -m pytest -v tests/test_product_parity.py`
  - Strict geometry parity: `GEOMETRY_PARITY_REQUIRE=1 python -m pytest -v tests/test_geometry_parity.py`
  - Strict Rust byte-map parity: `BYTE_MAP_PARITY_REQUIRE=1 python -m pytest -v tests/test_byte_map_rust_parity.py`

## Python 3.11 compatibility

- CI runs `pytest` on both boundary versions (`3.11` and `3.14`) while keeping `lint`, `evidence`, and `binary-guard` on Python 3.14.
- To verify Python 3.11 compatibility locally before pushing:
  - With a local Python 3.11 interpreter: `python3.11 -m venv .venv311 && .venv311/bin/pip install -e '.[test]' && .venv311/bin/python -m pytest -q`
  - Or with `uv`: `uv venv --python 3.11 .venv311 && uv pip install --python .venv311/bin/python -e '.[test]' && .venv311/bin/python -m pytest -q`

## Evidence recounts

- **Do not write recount notes.** A recount of a committed evidence note moves no metric. Owner decision N-701 (#916), option (b): one nightly CI job that runs every corpus-free `--check` script in `scripts/triage/checks.toml` replaces recount tickets. That job is `.github/workflows/evidence-nightly.yml` (N-703, #918); it reports a failure as a comment on #915. `python scripts/triage/checks_registry.py run` runs the same checks by hand.
- To re-verify a note, run its builder with `--check`. If the note has no `--check` builder, add a `--check` mode to its builder (or a new builder) and register it in `scripts/triage/checks.toml`; do not write a note about it.
- `scripts/agents/check_recount_policy.py --check` enforces this: any `docs/evidence/*.md` whose name contains `recount` and is not listed in `docs/agents/recount-baseline.txt` (the notes committed before the rule) fails. It runs in `scripts/check.sh` through the registry and in CI through `tests/test_check_recount_policy.py`. Adding a name to the baseline is a policy exception and needs the owner.

## Pre-commit hook

Enable the repo's fast local pre-commit hook once per clone (it applies to every worktree of that clone):

```sh
git config core.hooksPath scripts/hooks
```

`scripts/hooks/pre-commit` runs path-gated guards at commit time for early parity with CI:

- **Binary guard**: runs `scripts/agents/check_catia_binaries.py --staged` to block staged CATIA file suffixes (`.CATPart`, `.CATProduct`, `.CATShape`, `.CATDrawing`, `.CGR`, `.model`) and any staged blob starting with the `V5_CFV2\0` magic bytes.
- **Python lint**: runs `ruff check` on staged `*.py` files.
- **Rust formatting**: runs `rustfmt --check --edition 2024` on staged `port/*.rs` files.
- **JavaScript syntax & lint**: runs `node --check` and pinned `eslint --max-warnings 0` on staged first-party `*.js` and `*.mjs` blobs (excluding `port/pkg/*`, `site/viewer/pkg/*`, and `site/viewer/three.module.min.js`).
- **Evidence notes**: runs `check_note_figures.py`, `dyn_ids.py --check`, and `check_recount_policy.py --check` when touching `docs/evidence/*.md`, `docs/evidence/dyn-ids.csv`, or `docs/agents/recount-baseline.txt`.
- **Triage checks registry**: runs `tests/test_checks_registry.py` when touching `scripts/triage/*`.
- **WASM package sync**: runs `diff -q -r port/pkg site/viewer/pkg` when touching `port/pkg/*` or `site/viewer/pkg/*`.
- **Site chrome**: runs `python3 scripts/site_chrome.py --check` when touching `site/*.html`, `site/*/*.html`, `site/sitemap.xml`, `site/robots.txt`, or `scripts/site_chrome.py`.
- **Evidence data**: runs `python3 scripts/build_evidence_data.py --check` when touching `docs/evidence/data/*.csv`, `site/evidence-data/*`, or `scripts/build_evidence_data.py`.

## Binary guard

- `python3 scripts/agents/check_catia_binaries.py --staged` checks staged paths and Git index blobs for prohibited CATIA suffixes (`.catpart`, `.catproduct`, `.catshape`, `.catdrawing`, `.cgr`, `.model`) and the `V5_CFV2\x00` header (ADR-0003). `scripts/hooks/pre-commit` runs it automatically on every commit using the Python standard library only (no `.venv` required).
- `python3 scripts/agents/check_catia_binaries.py --tracked` scans all tracked files, sharing the exact same rules with the CI `binary-guard` job (`tests/test_fixturegen.py::test_no_real_catia_binaries_staged`).

## Test weakening guard

- Run the static check locally against `main` (or `HEAD^1`) before opening a PR: `python scripts/agents/check_test_weakening.py --base main --head HEAD`.
- Add `--collect` to also compare collected `pytest`, `cargo`, and `node --test` counts in detached worktrees (matching `.github/workflows/test-guard.yml`): `python scripts/agents/check_test_weakening.py --base main --head HEAD --collect`.
