# AGENTS.md

Entry point for agents: `docs/agents/START.md`.

## Agent & Subagent Rules

### Subagent Spawning Constraint (CRITICAL)
- **Do NOT spawn headless background subagents (`invoke_subagent`)**: Headless subagents do not provide UI cards in T3 Code, cannot be monitored or supervised in real time by the user, and do not provide wake notifications.
- **Execute directly in the active thread**: All orchestration, implementation, debugging, verification, and documentation work must be carried out directly in the main thread so the user has full transparency, oversight, and control.
- **Delegation only upon explicit user instruction**: If the user explicitly asks for delegated child tasks, use visible T3 Code tasks (`delegate_task` / `t3_thread_launch`) with dedicated cards, never unmonitored background subagents.

## Build VM

- **The GCP build VM is the default for heavy work.** Run `scripts/check.sh`, the `port/` cargo + wasm steps and corpus triage runs (sharded) with `cloud-build run -- '<command>'`, as in the recipes of `docs/agents/cloud-build.md`. This applies even where an older plan or handoff says to run them locally under `MemoryMax`/`CARGO_BUILD_JOBS` caps or the corpus `flock`. Builds, tests and corpus runs only, no agents there.
- Run locally only: a single test file or a quick `ruff`/`pytest -k`, the Playwright assembly viewer acceptance (the VM has no Playwright, so `check.sh` skips it there), or a fallback after `cloud-build` fails twice in a row. Say in the report which gate ran where.

## Evidence recounts

- **Do not write recount notes.** A recount of a committed evidence note moves no metric. Owner decision N-701 (#916), option (b): one nightly CI job that runs every corpus-free `--check` script in `scripts/triage/checks.toml` replaces recount tickets. That job is N-703 (#918) and is not built yet; until it lands, run the `--check` scripts yourself.
- To re-verify a note, run its builder with `--check`. If the note has no `--check` builder, add a `--check` mode to its builder (or a new builder) and register it in `scripts/triage/checks.toml`; do not write a note about it.
- `scripts/agents/check_recount_policy.py --check` enforces this: any `docs/evidence/*.md` whose name contains `recount` and is not listed in `docs/agents/recount-baseline.txt` (the notes committed before the rule) fails. It runs in `scripts/check.sh` through the registry and in CI through `tests/test_check_recount_policy.py`. Adding a name to the baseline is a policy exception and needs the owner.
