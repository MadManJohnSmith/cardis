# Swarm brief

For work split across several child agents. The orchestrator reads all of it;
its task for each child opens with "First read `docs/agents/swarm-brief.md`".

## Orchestrator

1. **One child, one issue, one worktree**: `delegate_task` with
   `isolation: "worktree"`. `opencode.json` denies OpenCode's own `subagent`
   tool, because its children share your checkout and stack their branches on
   each other (2026-12-19). An OpenCode agent file whose own rules allow `*`
   overrides that deny, so the rule holds there too.
2. **Put the base run on the VM** before any child measures, from a checkout of
   `origin/main`. `cohort.sh` compares against it:

   ```bash
   cloud-build run --name base -- 'uv venv -q -p 3.14 .venv && uv pip install -q -p .venv -e ".[test,lint]"'
   cloud-build job start --name base --job base -- 'TOTAL=1381 bash scripts/triage/exact_step_vm_swarm.sh \
     && mkdir -p ~/swarm/base && cp .runtime/vm-run/dev-parts.jsonl ~/swarm/base/'
   ```

3. **Liveness comes from `scripts/agents/swarm_status.py`.** Run it each time you
   report progress, and paste the lines you rely on. A `QUIET` child has stopped,
   whatever its thread says: read its last message, then resume it or take its
   result.
4. **Send a correction once**, by editing this file or your task text, then tell
   the children in flight to reread it.
5. **Integrate from `origin/main`**: one PR per issue, after reading the diff and
   the per-part rows. The PR closes the issue (`docs/agents/issue-tracker.md`,
   **Close**).

## Child

### Evidence

- Every number you write comes from a file you commit: a per-part CSV under
  `docs/evidence/data/`, made by a committed script or by the exact command in
  the note. "Not measured", "timed out" and "incomplete" are valid results.
- An existing note, CSV or commit message is a claim to check. If no data
  supports it, say so, then measure it or remove it.
- A negative result (ADR-0008) needs the lever implemented and run. A scan that
  finds nothing needs a planted positive that it does find, and must state every
  cap it applies (length, candidates, timeouts).
- Start a note with `scripts/agents/new_note.py`. It allocates a free `dyn-` id
  and the sections the guards read.
- When a test, tolerance or guard is in your way, report the blocker and leave it
  as it is.

### Measuring

- A list of parts against the base:
  `scripts/agents/cohort.sh <arm> <listfile> [ENV=VAL ...]`. Lists are in
  `docs/evidence/data/ab-samples/`: `dyn126-regression-200.csv` for losses,
  `speed-timing-50.csv` for timing. A `timeout` row can be VM load: rerun that
  part alone.
- Anything longer than your shell's time limit:
  `cloud-build job start -- '<command>'`, then `cloud-build job wait <id>`, with
  `--timeout <s>` below that limit and as many calls as it takes. Nothing wakes
  you when a job ends, so a turn that ends "waiting" is work that stopped.
- Read the last line `cloud-build run` prints. Only `FIN rc=0` is a pass.
- Fan out with `xargs -P 12 ... cb-slot <command>`: the VM is shared.
- For a timing claim, alternate the arms on the same parts, at least 3 repeats,
  and report medians and the load.

### Finishing

Commit on your worktree's branch. The orchestrator pushes, opens PRs and writes
to issues. Your last message, at most 25 lines:

- `VERDICT:` `GAIN`, `NEGATIVE (measured)`, `CONFIRMED`, `REFUTED` or
  `INCOMPLETE`;
- branch and head sha;
- commands run, parts measured, gained and lost by sha12;
- what is still not shown.
