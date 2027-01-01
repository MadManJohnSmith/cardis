# Build VM (`cloud-build`)

Heavy builds and test suites run by default on a GCP spot VM (`c2d-standard-32`:
32 vCPU, 125 GiB, Ubuntu 26.04) instead of the local hosts (`AGENTS.md`,
"Build VM", lists the exceptions). On gallifrey, the
exact-STEP plan of 2026-12-06 had to cap the gate at `MemoryMax=8G` and
`CARGO_BUILD_JOBS=2`. The VM does not need those caps.

Measured on the VM on 2026-12-12 against `origin/main`: `bash scripts/check.sh`
(ruff, pytest, CSV checkers, `port/` cargo + wasm steps) finished **green in
246 s**, cold. The one-time setup below took 11 s.

**Rules**

- The VM is **for builds and tests only**. No agents run there and no
  credentials are stored there (no provider tokens, no `gh`). The agent stays on
  the local host and only calls `cloud-build run`.
- CI remains the authority (ADR-0003 still holds: fitness is published from a
  local run via `scripts/publish_fitness.py`, never from CI). A run on the build
  VM counts as a local run started by hand.
- The VM powers itself off after 10 idle minutes. If spot reclaims it, the
  command fails with an SSH error: retry, and `cloud-build` starts it again.
- `cloud-build run` ends with one line on stderr. `FIN rc=N`: the command ended
  with N. `NO EJECUTADO`: it never started. `INTERRUMPIDO` or `CONEXIÓN PERDIDA`:
  it may not have finished, so it is not a result. Read that line: behind
  `| tail` the shell sees the exit code of `tail`.
- A command longer than your shell's time limit runs detached:

  ```bash
  cloud-build job start --job gate -- 'bash scripts/check.sh'  # returns at once
  cloud-build job status                 # RUNNING, DONE rc=N or DEAD, and the age of the last output
  cloud-build job wait gate --timeout 540  # exits with the job's code; 75 = still running
  ```

  `job status` and `job wait` never start the VM: if it is off, nothing runs there.

## How it works

`cloud-build run -- <command>` syncs the current checkout to
`~/work/<host>-<folder>` on the VM and runs the command in the same relative
subdirectory. Git decides the file list (tracked + untracked-but-not-ignored).
The VM holds a minimal git repo with no history and one commit per sync, so
`git ls-files`/`git diff --cached` based tests and checkers work. Remote
`port/target`, `.venv` and caches persist between runs. `sccache` is shared.

Local prerequisites: `gcloud` signed in and `~/.config/cloud-build/config.env`
(TARDIS and gallifrey already have both). `cloud-build vm status` shows the state.

## One-time checkout setup on the VM

```bash
cloud-build run -- 'uv venv -p 3.14 .venv && uv pip install -p .venv -e ".[test,lint]" \
  && (cd port && rustup toolchain install) \
  && curl -sSLo /tmp/wasm-pack.tar.gz https://github.com/wasm-bindgen/wasm-pack/releases/download/v0.15.1/wasm-pack-v0.15.1-x86_64-unknown-linux-musl.tar.gz \
  && echo "410101009739b9d01c7d5affaaad6e9c9a24b4cba6791a4805db8e89b9bf7af2  /tmp/wasm-pack.tar.gz" | sha256sum -c - \
  && tar -xzf /tmp/wasm-pack.tar.gz -C /tmp \
  && install /tmp/wasm-pack-v0.15.1-x86_64-unknown-linux-musl/wasm-pack ~/.cargo/bin/wasm-pack'
```

These are the same pins as `.github/workflows/ci.yml`: Python 3.14, the
toolchain from `port/rust-toolchain.toml`, wasm-pack 0.15.1 sha256-verified, and
Node 22 (the VM default). Playwright is not installed, so `check.sh` skips the
assembly viewer acceptance step, as it does anywhere without it.

## Recipes

```bash
# Full local merge gate (npm ci installs the pinned ESLint check.sh requires)
cloud-build run -- 'npm ci && bash scripts/check.sh'

# port/ crate steps (native + wasm32), mirroring CI
cloud-build run -- 'cd port && cargo build --locked && cargo build --locked --target wasm32-unknown-unknown \
  && cargo fmt --check && cargo clippy --locked --all-targets -- -D warnings \
  && cargo clippy --locked --target wasm32-unknown-unknown --all-targets -- -D warnings && cargo test --locked'

# wasm-pack web build, bringing the output back to ~/Downloads/cloud-build/<host>-catpart-parser/
cloud-build run --pull port/target/wasm-pack-check -- \
  'cd port && wasm-pack build --target web --release --out-dir target/wasm-pack-check'
```

## Corpus runs (fitness, L1/L2, exact-STEP triage)

### What is already on the VM

| Item | VM path | Source (gallifrey) |
|---|---|---|
| Corpus (12.6 GB) | `~/catpart-corpus`, symlinked as `/home/alan/dev/catpart-corpus` | `~/dev/catpart-corpus` |
| OCCT venv (Python 3.12, `cadquery-ocp==8.0.1.1.0` + the same pins) | `~/.local/share/catpart-occ` | `~/.local/share/catpart-occ` |
| Coding-plan runs and manifests | `~/.local/state/catpart-parser/coding-plan` | same path |
| TR-1700 oracle | `~/.local/state/catpart-parser/w9-sub` | same path |

The VM user is also `alan`, so every default that points at
`/home/alan/dev/catpart-corpus`, `CATPART_CORPUS` or
`~/.local/share/catpart-occ/bin/python` resolves unchanged. The other state
directories (`bench-submarine`, `bench-external`, `w6-laya`, …) were **not**
copied. Push one when a run needs it.

None of these are sync targets of `cloud-build run`. Refresh them from
gallifrey when they change (incremental, `--delete` mirrors removals):

```bash
cloud-build push ~/dev/catpart-corpus catpart-corpus
cloud-build push ~/.local/state/catpart-parser/coding-plan .local/state/catpart-parser/coding-plan
```

### Sharded exact-STEP runs

`exact_step_corpus_run.py` runs one sequential OCCT worker (`--workers` must be
1). On gallifrey the runs are serialized behind
`flock /tmp/catpart-corpus-run.lock` with `ulimit -Sv 8388608` and
`CARGO_BUILD_JOBS=2`. On the VM, split the selection with `--offset/--limit`
into parallel shards, then merge with `--resume`. The merge pass skips every
recorded part and writes the summary and taxonomy for the whole selection.

Run them as a work queue with `scripts/triage/exact_step_vm_swarm.sh`: chunks
of 5 parts, merged with `--resume`. `cb-slot` (installed on the VM) holds one of
40 slots shared by everything running there, so several agents can launch runs
at once without oversubscribing the 32 vCPUs. Use `cb-slot <command>` for any
other parallel fan-out too.

```bash
cloud-build run --pull .runtime/vm-run/ -- 'TOTAL=600 bash scripts/triage/exact_step_vm_swarm.sh'
```

`TOTAL` is the number of parts in the selection (`SPLIT` defaults to `dev`).
CPU is the limit, not RAM: 32 shards on 2026-12-19 peaked at 10 GB RSS in total
and 766 MB per process, on a VM with 128 GB.

The `--pull` brings `dev-parts.jsonl`, the taxonomy and the summary to
`~/Downloads/cloud-build/<host>-<checkout>/`. Copy them into the run directory
under `~/.local/state/catpart-parser/coding-plan/runs/<run>/` on gallifrey as
usual.

Other triage scripts follow the same pattern: anything that takes
`--offset/--limit` (for example `diag_unfitted_faces_dyn127.py`,
`dyn128_edge_spline_census.py`) can be sharded the same way. Scripts that write
to `docs/evidence/data` write inside the synced checkout on the VM, so pull that
directory back with `--pull`.

Fitness results: pull them back with `--pull` and publish them locally with
`scripts/publish_fitness.py` (ADR-0003).
