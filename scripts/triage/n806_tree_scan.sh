# Run 2026-12-21 in /tmp/opencode/h885-929: repo-search metadata in reposearch.jsonl, candidate list in treecand.repos.
# Lists .CATPart blobs (case-insensitive) per repo through the git trees API; output trees.tsv.
#!/usr/bin/env bash
# List .CATPart files (case-insensitive) in the default branch of each candidate repo via the git trees API.
set -u
cd /tmp/opencode/h885-929
mkdir -p trees
: > trees.tsv
: > tree_fail.txt
while IFS= read -r r; do
  br=$(jq -r --arg r "$r" 'select(.fullName==$r) | .defaultBranch' reposearch.jsonl | head -1)
  if [ -z "$br" ] || [ "$br" = "null" ]; then br=main; fi
  f="trees/$(printf '%s' "$r" | tr '/' '__').json"
  if [ ! -s "$f" ]; then
    gh api "repos/$r/git/trees/$br?recursive=1" > "$f" 2>err.txt || true
  fi
  if ! jq -e '.tree' "$f" >/dev/null 2>&1; then
    rm -f "$f"
    printf '%s\tERROR\t%s\n' "$r" "$(tr '\n' ' ' < err.txt | cut -c1-160)" >> tree_fail.txt
    continue
  fi
  trunc=$(jq -r '.truncated // false' "$f")
  n=$(jq '[.tree[] | select(.type=="blob") | select(.path|ascii_downcase|endswith(".catpart"))] | length' "$f")
  bytes=$(jq '[.tree[] | select(.type=="blob") | select(.path|ascii_downcase|endswith(".catpart")) | .size] | add // 0' "$f")
  printf '%s\t%s\t%s\t%s\t%s\n' "$r" "$br" "$n" "$bytes" "$trunc" >> trees.tsv
done < treecand.repos
echo DONE > tree_scan.done
