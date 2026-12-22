#!/usr/bin/env bash
# The VM half of scripts/agents/cohort.sh: cohort_vm.sh ARM SHA12,SHA12,... [ENV=VAL ...]
set -euo pipefail
command -v cb-slot >/dev/null || { echo "cb-slot not found: this runs on the build VM only" >&2; exit 2; }
arm=$1 ids=$2; shift 2
for kv in "$@"; do export "${kv?}"; done
[ -x .venv/bin/python ] || { uv venv -q -p 3.14 .venv && uv pip install -q -p .venv -e ".[test,lint]"; }
out=.runtime/$arm; rm -rf "$out"; pull=$out/pull/$arm; mkdir -p "$out/p" "$pull"
.venv/bin/python scripts/agents/cohort_compare.py select --ids "$ids" --out-dir "$out/p"
ulimit -Sv 8388608
# 12 per agent: the 300 s part timeout is wall clock, so an overloaded VM
# turns slow parts into timeouts.
printf '%s\0' "$out"/p/*.csv | xargs -0 -P 12 -I{} bash -c '
  b=${1%.csv}
  cb-slot env PYTHONPATH=scripts/triage:src .venv/bin/python scripts/triage/exact_step_corpus_run.py \
    --split dev --manifest "$1" --corpus-root "$HOME/dev/catpart-corpus" --part-timeout-s 300 \
    --emitter exact_step_emitter:emit_exact_step \
    --occ-python "$HOME/.local/share/catpart-occ/bin/python" \
    --out-jsonl "$b.jsonl" >"$b.log" 2>&1' _ {} ||
  echo "cohort: a part's run failed; compare.csv lists it as missing (see $PWD/$out/p/*.log)" >&2
find "$out/p" -name '*.jsonl' -exec cat {} + > "$pull/parts.jsonl"
# shellcheck disable=SC2086 -- COHORT_BASE may be a glob
.venv/bin/python scripts/agents/cohort_compare.py compare --ids "$ids" \
  --arm "$pull/parts.jsonl" --out "$pull/compare.csv" --base ${COHORT_BASE:-$HOME/swarm/base/*.jsonl}
