#!/usr/bin/env bash
# Exact-STEP corpus run as a work queue, for the build VM (docs/agents/cloud-build.md).
# Small chunks instead of one fixed block per shard, so no core idles behind a
# slow block; `cb-slot` caps the OCCT processes of the whole VM, across agents.
#
#   TOTAL=600 [SPLIT=dev] [CHUNK=5] [OUT=.runtime/vm-run] \
#     [EMITTER=module:function] [MANIFEST=<csv>] bash scripts/triage/exact_step_vm_swarm.sh
set -euo pipefail
: "${TOTAL:?TOTAL = number of parts in the selection}"
SPLIT=${SPLIT:-dev}
CHUNK=${CHUNK:-5}
OUT=${OUT:-.runtime/vm-run}
EMITTER=${EMITTER:-exact_step_emitter:emit_exact_step}
MANIFEST=${MANIFEST:-manifests/corpus-manifest.csv}
command -v cb-slot >/dev/null || { echo "cb-slot not found: this runs on the build VM only" >&2; exit 2; }
mkdir -p "$OUT/chunks"
rm -f "$OUT"/chunks/*

run=(env PYTHONPATH=scripts/triage .venv/bin/python scripts/triage/exact_step_corpus_run.py
  --split "$SPLIT" --manifest "$MANIFEST"
  --corpus-root "$HOME/dev/catpart-corpus" --batch-size 25 --part-timeout-s 300
  --emitter "$EMITTER"
  --occ-python "$HOME/.local/share/catpart-occ/bin/python")

ulimit -Sv 8388608
failed=0
# Chunk names are zero-padded so the concatenation keeps the selection order.
seq 0 "$CHUNK" $((TOTAL - 1)) | xargs -P 40 -I{} bash -c '
  offset=$1 total=$2 chunk=$3 out=$4; shift 4
  limit=$(( total - offset < chunk ? total - offset : chunk ))
  name=$(printf "%s/chunks/%06d" "$out" "$offset")
  cb-slot "$@" --offset "$offset" --limit "$limit" --out-jsonl "$name.jsonl" >"$name.log" 2>&1
' _ {} "$TOTAL" "$CHUNK" "$OUT" "${run[@]}" || failed=1
[ "$failed" = 0 ] || echo "warning: a chunk failed (see $OUT/chunks/*.log); the merge pass reruns its missing parts" >&2

# Merge pass: skips every recorded part and writes summary and taxonomy.
cat "$OUT"/chunks/*.jsonl >"$OUT/$SPLIT-parts.jsonl"
cb-slot "${run[@]}" --limit "$TOTAL" --resume --out-jsonl "$OUT/$SPLIT-parts.jsonl" \
  --taxonomy-csv "$OUT/$SPLIT-taxonomy-raw.csv" --summary-json "$OUT/$SPLIT-summary.json"
