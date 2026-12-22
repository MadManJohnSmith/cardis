#!/usr/bin/env bash
# Exact-STEP on a list of Dev parts with THIS checkout's code, on the build VM,
# compared per part with a base run.
#
#   scripts/agents/cohort.sh ARM LISTFILE [ENV=VAL ...]
#
# LISTFILE has a sha12 or sha256 first on each line (a CSV works). ENV=VAL
# reaches the emitter; COHORT_BASE=<absolute VM path or glob of jsonl files>, here
# or in the environment, names the base run (default ~/swarm/base/*.jsonl on the
# VM, made as docs/agents/swarm-brief.md says).
# Result: .runtime/ARM/parts.jsonl and .runtime/ARM/compare.csv in this checkout.
set -euo pipefail
[ $# -ge 2 ] || { sed -n '5,12p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 2; }
arm=$1 list=$2; shift 2
[[ $arm =~ ^[A-Za-z0-9][A-Za-z0-9._-]*$ ]] || { echo "cohort: bad arm name: $arm" >&2; exit 2; }
[ -r "$list" ] || { echo "cohort: cannot read $list" >&2; exit 2; }
ids=$(grep -oE '^[0-9a-f]{12}' "$list" | sort -u | paste -sd,) || true
[ -n "$ids" ] || { echo "cohort: no sha12 at the start of a line in $list" >&2; exit 2; }
[ -z "${COHORT_BASE:-}" ] || set -- "COHORT_BASE=$COHORT_BASE" "$@"
root=$(git rev-parse --show-toplevel); cd "$root"
# cloud-build's own default name and output directory: two machines do not share one.
name=$(hostname -s | tr '[:upper:]' '[:lower:]')-$(basename "$root")
conf=${CLOUD_BUILD_CONFIG:-$HOME/.config/cloud-build/config.env}
# shellcheck disable=SC1090
[ ! -f "$conf" ] || . "$conf"
cloud-build run --name "$name" --pull ".runtime/$arm/pull/$arm" -- \
  "$(printf '%q ' bash scripts/agents/cohort_vm.sh "$arm" "$ids" "$@")"
mkdir -p ".runtime/$arm"
cp "${CB_OUT:-$HOME/Downloads/cloud-build}/$name/$arm"/{parts.jsonl,compare.csv} ".runtime/$arm/"
echo "cohort: $root/.runtime/$arm/compare.csv"
