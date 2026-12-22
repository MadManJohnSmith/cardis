#!/usr/bin/env bash
# N-250 edge-use tail census on the build VM, sharded over the Dev manifest.
# Usage (from the worktree): cloud-build run -- 'bash scripts/triage/n250_edge_tail_census_vm.sh'
# Env: SHARDS (default 12), TOTAL (Dev manifest rows, default 1751), OUTDIR.
# Writes $OUTDIR/shard-<i>.csv and $OUTDIR/sum-<i>.csv inside the synced checkout.
set -euo pipefail
SHARDS=${SHARDS:-12}
TOTAL=${TOTAL:-1751}
OUTDIR=${OUTDIR:-.runtime/tail}
mkdir -p "$OUTDIR"
seq 0 $((SHARDS - 1)) | xargs -P 12 -I{} cb-slot bash -c '
  i={}
  shards='"$SHARDS"'
  total='"$TOTAL"'
  out='"$OUTDIR"'
  chunk=$(( (total + shards - 1) / shards ))
  PYTHONPATH=src python3 scripts/triage/n250_edge_tail_census.py \
    --corpus-root "$HOME/catpart-corpus" \
    --offset $((i * chunk)) --limit $chunk \
    --out "$out/shard-$i.csv" --summary-out "$out/sum-$i.csv"
'
