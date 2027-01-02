# Shadow A/B in one command: `scripts/agents/ab_run.py`

Many issues close with "0 losses on the dyn-126 200-part sample". This command
does that comparison: it runs two commits on one committed sample and writes
one CSV row per part.

```bash
python scripts/agents/ab_run.py --base origin/main --head HEAD \
    --sample dyn126-regression-200 --level both
```

- `--base`, `--head`: any commits. Each is checked out in a temporary git
  worktree (`catpart-ab-base`, `catpart-ab-head`), and that side runs only its
  own code (`PYTHONPATH=<worktree>/src:<worktree>/scripts/triage`).
- `--level l2` (default) runs R-EXPORT: the `catpart-export` seam scored by the
  L2 gate (`catpart.fitness.runner._measure_l2`). `--level exact` runs R-EXACT
  through `scripts/triage/exact_step_corpus_run.py` (Rules 1-3, the 300 s
  per-part timeout), sharded with `--offset/--limit`. `--level both` runs
  `l2` and `exact`. `--level parity` compares Python export against native Rust
  (`fidelity-cli export`) and shipped WASM (`scripts/wasm_parity_worker.mjs` on
  `site/viewer/pkg`) on summary, PLY bytes, vertex/triangle buffers,
  `triColors`, and `error_class`. `--level all` runs `l2`, `exact`, and `parity`.
- `--runner vm` (default) runs each side with `cloud-build run` against the
  VM's corpus (`docs/agents/cloud-build.md`). `--runner local --corpus-root DIR`
  runs on this host, after checking each sample file's size and SHA-256
  against the manifest. Add `--occ-python PATH` for `exact` when the OCCT
  interpreter is not `~/.local/share/catpart-occ/bin/python`.

## Samples

Committed in `docs/evidence/data/ab-samples/` (`sha256,local_path`), Dev parts
of `manifests/corpus-manifest.csv` only:

| Name | Parts | Source |
|---|---|---|
| `dyn126-regression-200` | 200 | `regression_exact_ok` rows of `docs/evidence/data/dyn-126-sample-parts.csv` |
| `dyn126-ncs-100` | 100 | `cohort_no_closed_shell` rows of the same CSV |
| `speed-timing-50` | 50 | first 50 Dev parts in path order, as `catpart.fitness.speed` takes `--limit 50` |

`python scripts/agents/ab_run.py --check` rebuilds them from those sources and
fails on any drift (registered in `scripts/triage/checks.toml`).

A PR's result file named after one of these samples must have a row for every
part of it (`scripts/agents/check_ab_file.py`). A host that holds only some of
the parts commits its run under a name of its own, for example
`speed-timing-50-present-13`.

## Output

`.runtime/ab/ab-<base7>-<head7>-<sample>.csv` (change with `--out-dir`):

| Column | Meaning |
|---|---|
| `sha256` | the part |
| `base_status`, `head_status` | `l2`: `pass`, `fail`, `timeout`, `error`; `exact`: `exact_ok`, `emitter_refused`, `validation_failed`, `error`; `missing` when the file was absent |
| `change` | `same`, `lost` (base passed, head does not), `gained`, `changed` (other differences), `missing` |
| `level` | `l2` or `exact` |
| `base_detail`, `head_detail` | the failed check or error class (`l2`), the primary cause (`exact`) |

The counts per level are printed as JSON. Exit code: 1 on any `lost`, 2 on a
usage or preflight error, a `missing` part or a side that did not run (a part
with no result, for example a crashed exact shard or no OCCT interpreter, or
every part of a level in `error`), 0 otherwise.

A run of a commit against itself must give 0 gained and 0 lost; the
determinism canary (`tests/test_determinism_canary.py`) checks the same
property on the synthetic fixtures in CI. A sample result is not a new
1,381-part rate: L1/L2/L3 and the exact-STEP rate still move only through the
fitness row and the preregistered metric (ADR-0001, ADR-0006).

## Committed run

`docs/evidence/data/ab-f99356f-f99356f-dyn126-regression-200.csv` is the
HEAD-vs-HEAD acceptance run of #952 (`f99356f` against itself, `--level both`,
`--runner local` on an agent host's Dev copy): 200 `same` per level, 0 gained,
0 lost. It is a local run started by hand, not a fitness run, and it replaces
no fitness row or exact-STEP rate. Its `l2` rows reproduce byte for byte with
`--level l2`; the `exact` rows need the OCCT interpreter.
