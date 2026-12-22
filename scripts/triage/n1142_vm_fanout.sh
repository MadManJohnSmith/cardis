#!/usr/bin/env bash
# Per-part fan-out of the N-1142 clean-facet census on the build VM (#1142).
#
#   cloud-build run --pull .runtime/n1142/ -- \
#     'bash scripts/triage/n1142_vm_fanout.sh 40'
#
# One process per Dev part, each in a shared cb-slot (40 slots), merged into
# .runtime/n1142/parts.jsonl.  Runs on the VM only (cb-slot, corpus, .venv).
set -uo pipefail
JOBS=${1:-40}
OUT=${2:-.runtime/n1142}
export OUT
mkdir -p "$OUT/rows"
rm -f "$OUT"/rows/*
.venv/bin/python - "$OUT/ids.txt" <<'PY'
import csv, sys
with open("manifests/corpus-manifest.csv", newline="") as handle:
    rows = [
        row["sha256"]
        for row in csv.DictReader(handle)
        if row["split"] == "dev" and row["kind"] == "part"
    ]
with open(sys.argv[1], "w") as handle:
    handle.write("\n".join(rows) + "\n")
print(len(rows), "Dev part ids")
PY
xargs -P "$JOBS" -I{} cb-slot bash -c '
  set -euo pipefail
  id=$1
  .venv/bin/python scripts/triage/n1142_clean_facets_census.py --part "$id" \
    --corpus-root "$HOME/dev/catpart-corpus" \
    > "$OUT/rows/$id.json" 2> "$OUT/rows/$id.err"
' _ {} < "$OUT/ids.txt"
status=$?
cat "$OUT"/rows/*.json > "$OUT/parts.jsonl" 2>/dev/null || true
rows=$(wc -l < "$OUT/parts.jsonl")
echo "rows=$rows xargs_status=$status"
for error in "$OUT"/rows/*.err; do
  if [ -s "$error" ]; then
    echo "FAILED $error" >&2
    tail -5 "$error" >&2
  fi
done
[ "$rows" -eq "$(wc -l < "$OUT/ids.txt")" ] || exit 1
