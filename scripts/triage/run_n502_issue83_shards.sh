#!/usr/bin/env bash
# Sharded export + merge driver for the N-502 Issue #83 rerun (#883).
#
# One sequential issue83_verdict.py export is about four hours of CPU on the
# build VM and starves behind other cb-slot work, so the export phase is
# split over the product rows of the committed W9 join: every shard exports
# its own subset into its own runtime directory with `--export-only` (no
# verdict CSV), the parts JSONLs and STEP exports are merged back into one
# run directory, and the caller then runs the matcher once with
# `--skip-export` on the full join.  The matching criterion is untouched:
# the shards only schedule the same per-part emits.
#
# usage (from the checkout root on the build VM):
#   bash scripts/triage/run_n502_issue83_shards.sh [SHARDS] [PARALLEL]
#
# Env: W9_DIR, ORACLE_JSONL, RUN_ROOT (see below), PART_TIMEOUT_S.
set -euo pipefail

SHARDS=${1:-12}
PARALLEL=${2:-12}
W9_DIR=${W9_DIR:-$HOME/.local/state/catpart-parser/w9-sub/submarine-ssk-tr-1700-s42-ara-san-juan-1.snapshot.20}
ORACLE_JSONL=${ORACLE_JSONL:-$HOME/.local/state/catpart-parser/coding-plan/runs/dyn-26/oracle_solids.jsonl}
RUN_ROOT=${RUN_ROOT:-$HOME/.local/state/catpart-parser/coding-plan/runs/n502}
PART_TIMEOUT_S=${PART_TIMEOUT_S:-300}
JOIN=docs/evidence/data/catia-step-oracle-join.csv
SHARD_DIR=/tmp/n502-shards

export W9_DIR ORACLE_JSONL RUN_ROOT PART_TIMEOUT_S

mkdir -p "$SHARD_DIR"
SHARDS=$SHARDS JOIN=$JOIN SHARD_DIR=$SHARD_DIR python3 - <<'PY'
import csv, os
from pathlib import Path
count = int(os.environ["SHARDS"])
out = Path(os.environ["SHARD_DIR"])
with Path(os.environ["JOIN"]).open(newline="") as fh:
    reader = csv.DictReader(fh)
    fields, rows = reader.fieldnames, list(reader)
for i in range(count):
    with (out / f"shard-{i:02d}.csv").open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows[i::count])
print(f"shards: {count} from {len(rows)} join rows")
PY

ls "$SHARD_DIR"/*.csv | xargs -P "$PARALLEL" -I{} bash -c '
  set -euo pipefail
  shard=$(basename "$1" .csv)
  cb-slot .venv/bin/python scripts/triage/issue83_verdict.py \
    --w9-dir "$W9_DIR" --oracle-jsonl "$ORACLE_JSONL" --join-csv "$1" \
    --out-dir "$RUN_ROOT-$shard" --resume --export-only \
    --part-timeout-s "$PART_TIMEOUT_S" > "/tmp/$shard.log" 2>&1
' _ {}

MERGED="$RUN_ROOT-merged"
mkdir -p "$MERGED/exported"
: > "$MERGED/parts.jsonl"
for shard_dir in "$RUN_ROOT"-shard-*; do
  [ -d "$shard_dir" ] || continue
  cat "$shard_dir/parts.jsonl" >> "$MERGED/parts.jsonl" 2>/dev/null || true
  cp -n "$shard_dir"/exported/*.stp "$MERGED/exported/" 2>/dev/null || true
done
# Rows and exports of the earlier sequential attempt are kept too; the
# matcher de-duplicates rows by stem (later wins).
cat "$RUN_ROOT/parts.jsonl" >> "$MERGED/parts.jsonl" 2>/dev/null || true
cp -n "$RUN_ROOT"/exported/*.stp "$MERGED/exported/" 2>/dev/null || true
MERGED="$MERGED" python3 - <<'PY'
import json, os
from pathlib import Path
root = Path(os.environ["MERGED"])
rows = {}
for line in (root / "parts.jsonl").read_text().splitlines():
    if line.strip():
        row = json.loads(line)
        rows[row["stem"]] = row
with (root / "parts.jsonl").open("w") as fh:
    for stem in sorted(rows):
        fh.write(json.dumps(rows[stem]) + "\n")
print(f"merged: {len(rows)} parts, "
      f"{len(list((root / 'exported').glob('*.stp')))} STEP exports")
PY
