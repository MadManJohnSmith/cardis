# START: one entry document for agents

Read this first. `AGENTS.md` and `CLAUDE.md` point here. Dated history: [agent wiki](wiki/index.md).

## 1. Pick

1. Frontier query (`docs/agents/issue-tracker.md`): list the map's open children, drop any with an open blocker or a live claim; first in map order wins.
2. Claim it: `scripts/agents/claim.py claim <n> --agent <agent-id>` (posts `/claim`, adds `claimed`). Branch printed: `agent/<agent-id>/<n>-<slug>`.
3. An issue without `ready-for-agent` is not yours to take.
4. Several issues at once, with child agents: `docs/agents/swarm-brief.md`.

## 2. Preflight

`scripts/agents/preflight.py <n> --agent <agent-id>` before claiming and again before starting. Exit 1 = stop: open blocker, live claim by another id, or a cited function gone at HEAD. A move or overlapping PR only warns.

## 3. Rules

- Split rules (ADR-0005): Dev only; never open/decode/inspect a held-out v2 file.
- No-regret (ADR-0001): L1/L2/L3 move only through an accepted no-regret fitness row.
- Exact metric (ADR-0006/0007): exact-STEP rate moves only under the preregistered OCCT metric, Rules 1-3, with the tolerance law.
- Negative results are deliverables (ADR-0008): commit the evidence note + CSV, never silently drop.
- Python ≡ Rust ≡ WASM: changes under `src/catpart/geometry/` or `version.py`/`containers.py` need the matching `port/src/` change, rebuilt synced WASM artifacts (`scripts/rebuild_wasm.sh`), fresh bindings (`python scripts/check_wasm_freshness.py`), and green parity (`SPEC_TREE_PARITY_REQUIRE=1`, `PRODUCT_PARITY_REQUIRE=1`, `GEOMETRY_PARITY_REQUIRE=1`, `BYTE_MAP_PARITY_REQUIRE=1`, plus `python scripts/fidelity_run.py --fixtures` and `python scripts/wasm_parity.py --files <parts> --out /tmp/wasm.json`).
- Part lists: `sha12  local_path  [extra]` from committed CSVs via the list generator attached to the map issue (#798); resolve a sha12 with `grep ^<sha12> manifests/corpus-manifest.csv`.

## 4. Commands

Run them from the repo root with the venv active (`python` is `.venv/bin/python`).

- R-CHECK: `scripts/check-fast.sh` while iterating; `scripts/check.sh` before the PR, on the build VM: `cloud-build run -- 'scripts/check.sh'` (enforces `cargo`, `wasm-pack`, `node --test tests/*.mjs`, `scripts/check_wasm_freshness.py`, and all four strict `*_PARITY_REQUIRE=1` suites).
- R-WASM (rebuild and verify synced WASM packages): `scripts/rebuild_wasm.sh`, then `python scripts/check_wasm_freshness.py`.
- R-PARITY (strict parity suites matching CI `port`):
  - `cd port && SPEC_TREE_PARITY_REQUIRE=1 cargo test --locked --test spec_tree_parity`
  - `PRODUCT_PARITY_REQUIRE=1 python -m pytest -v tests/test_product_parity.py`
  - `GEOMETRY_PARITY_REQUIRE=1 python -m pytest -v tests/test_geometry_parity.py`
  - `BYTE_MAP_PARITY_REQUIRE=1 python -m pytest -v tests/test_byte_map_rust_parity.py`
- R-EXPORT (L2 of one part): `catpart-export <file> -o /tmp/out.ply > /tmp/out.json`, then `jq .quality /tmp/out.json`.
- R-EXACT (one part): `python scripts/triage/exact_step_emitter.py --part <file> --out-stp /tmp/p.stp --validate --json`.
- R-EXACT-SLICE (Dev slice, Rules 1-3): `python scripts/triage/exact_step_corpus_run.py --manifest manifests/corpus-manifest.csv --corpus-root <root> --split dev --limit <n> --offset <k> --out-jsonl /tmp/x.jsonl --emitter exact_step_emitter:emit_exact_step --part-timeout-s 300`.
- R-FIT (the owner's corpus machine only, never CI): `python -m catpart.fitness --manifest manifests/corpus-manifest.csv --corpus-root . --fitness-dir fitness`.
- A/B for a metric claim: `python scripts/agents/ab_run.py --base <sha> --head <sha> --sample <name> --level both`.
- A list of Dev parts against a base run, part by part: `scripts/agents/cohort.sh <arm> <listfile>`.
- Heavy work (cargo, wasm, corpus triage) runs on the build VM per `docs/agents/cloud-build.md`; single test files and quick ruff/pytest locally.

## 5. PR contents

A PR must contain: the change, tests, the evidence note + CSV for any metric claim, and a body that fills every section of `.github/pull_request_template.md`, among them `## Commands run and where` and `## Evidence files`. Check it with `python scripts/agents/check_pr_body.py --body-file <file>`. Reviewers read `CODING_STANDARDS.md`.

## 6. `agent:small` lane

Issues labelled `agent:small` are one or two files, under 100 changed
lines, with a `done_check` that prints PASS/FAIL, no corpus run and no
metric effect. Prefer them for weaker models.

## 7. Stop conditions

Stop and comment on the issue when: blocked by an open dependency; claimed by another agent; scope exceeded (a file outside `allowed_paths`); a figure cannot be derived from a committed file; or a cited function vanishes at HEAD. Do not force a fourth review round; rethink the approach instead.
