# Issue tracker: GitHub

Issues and specs for this repo live as GitHub issues. Use the `gh` CLI for all operations.

Amended 2026-11-13 (Phase 5 hybrid, spec `docs/specs/phase5-viewer-spec.md` §9): the **design document** for a spec lives as a versioned repo file under `docs/specs/` — reviewable and correctable by git diff — while the **spec issue** still exists on GitHub, linking the doc and carrying the acceptance checklist; child tickets cite the doc's sections instead of restating its design.

## Conventions

- **Create an issue**: `gh issue create --title "..." --body "..."`. Use a heredoc for multi-line bodies.
- **Read an issue**: `gh issue view <number> --json number,title,body,labels,comments`.
- **List issues**: `gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'` with appropriate `--label` and `--state` filters.
- **Make an issue a sub-issue of a parent**: `gh issue create --parent <parent> ...`, or `gh issue edit <parent> --add-sub-issue <child>` afterwards (`gh` 2.94+). Older `gh`: `gh api --method POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>` (database id, as in **Blocking** below). Without sub-issues, put `Part of #<parent>` at the top of the child body.
- **Comment on an issue**: `gh issue comment <number> --body "..."`
- **Apply / remove labels**: `gh issue edit <number> --add-label "..."` / `--remove-label "..."`
- **Close**: merge the PR whose body says `Closes #<number>`. An issue is done when its "Done when" holds on `main`; code on a branch, or a script without the wiring the issue asks for, leaves it open. Close by hand only what no PR can close: work that will not be done (`gh issue close <number> --reason "not planned" --comment "..."`), or a decision the owner made (also `--reason "not planned"`, with the decision in the comment).

Infer the repo from `git remote -v`; `gh` does this automatically when run inside a clone.

## Issue templates

New issues start from one of three forms in `.github/ISSUE_TEMPLATE/` (N-705, #920). Each asks for the fields every N-issue of the road-to-100% plan (#798) carries: Plan ID, parent, context with `path:line`, parts list, reproduce command, done-when and blocked-by.

- **Lever** (`lever.yml`): a change that may move one metric (L1, L2, L3, exact STEP or parity). Adds size, metric and the change to try, plus an optional `agent-spec` block (`docs/agents/agent-spec.md`).
- **Census shard** (`census-shard.yml`): one measurement over one row range of a generated part list, committing a per-part CSV; moves no metric. Sibling shards are separate issues under one parent.
- **Owner decision** (`owner-decision.yml`): a choice only the owner makes. Adds the numbered options, a recommendation and what the answer unblocks; no agent takes it.

All three open with the `needs-triage` label; triage adds `ready-for-agent` (and the `agent-spec` block) when the issue is ready. With `gh`, pick a form with `gh issue create --template "Lever"` (or `"Census shard"`, `"Owner decision"`).

## Pull requests as a triage surface

**PRs as a request surface: no.** _(Set to `yes` if this repo treats external PRs as feature requests; `/triage` reads this flag.)_

When set to `yes`, PRs run through the same labels and states as issues, using the `gh pr` equivalents:

- **Read a PR**: `gh pr view <number> --comments` and `gh pr diff <number>` for the diff.
- **List external PRs for triage**: `gh api --paginate 'repos/{owner}/{repo}/pulls?state=open' --jq '.[] | select(.author_association | IN("OWNER","MEMBER","COLLABORATOR") | not) | {number, title, author: .user.login, author_association, labels: [.labels[].name]}'`.
- **Comment / label / close**: `gh pr comment`, `gh pr edit --add-label`/`--remove-label`, `gh pr close`.

GitHub shares one number space across issues and PRs, so a bare `#42` may be either: resolve with `gh pr view 42` and fall back to `gh issue view 42`.

## When a skill says "publish to the issue tracker"

Create a GitHub issue.

## When a skill says "fetch the relevant ticket"

Read it as in **Read an issue** above.

## Wayfinding operations

Used by `/wayfinder`. The **map** is a single issue with **child** issues as tickets.

- **Map**: a single issue labelled `wayfinder:map`, holding the Notes / Decisions-so-far / Fog body. `gh issue create --label wayfinder:map`.
- **Child ticket**: an issue linked to the map as a GitHub sub-issue (see **Make an issue a sub-issue of a parent**). Where sub-issues aren't enabled, add the child to a task list in the map body and put `Part of #<map>` at the top of the child body. Labels: `wayfinder:<type>` (`research`/`prototype`/`grilling`/`task`). Once claimed, the ticket carries the `claimed` label and a live `/claim` comment naming the driving agent (see **Claim**).
- **Blocking**: GitHub's **native issue dependencies**, the canonical, UI-visible representation. Add an edge with `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`, where `<blocker-db-id>` is the blocker's numeric **database id** (`gh api repos/<owner>/<repo>/issues/<n> --jq .id`, _not_ the `#number` or `node_id`). GitHub reports `issue_dependencies_summary.blocked_by` (open blockers only, the live gate). Where dependencies aren't available, fall back to a `Blocked by: #<n>, #<n>` line at the top of the child body. A ticket is unblocked when every blocker is closed.
- **Frontier query**: list the map's open children (`gh issue list --state open`, scoped to the map's sub-issues / task list), drop any with an open blocker (`issue_dependencies_summary.blocked_by > 0`, or an open issue in the `Blocked by` line) or a live claim; first in map order wins. An issue without the `claimed` label is unclaimed; for one with it, `scripts/agents/claim.py status <n> --json` says whether the claim is still live (`"claimed": true`) or has expired. An assignee alone no longer marks an issue as taken.
- **Preflight**: `scripts/agents/preflight.py <n> --agent <agent-id>` before claiming, and again before starting work (N-905, #937). Read-only; it prints the issue's state and labels, its open blockers (native dependencies), its live claim (replayed by `claim.py`), the open PRs whose body cites `#<n>` or whose diff touches the issue's `allowed_paths` (from its `agent-spec` block; skipped without one), and, for every `` `path::function` `` the body cites (with its `(Lnnn)`), the function's line at the pin (`--pin`, else the body's `main @ <sha>`, else `680a563`) and at HEAD, flagged `MOVED` past 5 lines or `VANISHED`. Exit 1 means stop: an open blocker, a live claim by another id (any live claim without `--agent`; a `/release` that a filter rewrote, such as `·/·r·elease`, is not a command, so that claim runs to its `until`), or a cited function gone at HEAD; a move or an overlapping PR only warns. `--json` prints one object.
- **Claim**: `scripts/agents/claim.py claim <n> --agent <agent-id>`, the session's first write. Every agent pushes from the same GitHub account, so `--add-assignee @me` cannot tell them apart; the claim lives in the thread instead (N-910, #938):
  - The script posts `/claim agent=<agent-id> until=<UTC ISO-8601>` as a comment (default `until`: 8 h from now; `--hours` or `--until` to change it) and adds the label `claimed`. It prints the branch to use: `agent/<agent-id>/<n>-<slug>`.
  - The thread is replayed in comment order; while a claim is live, a `/claim` or `/release` from another id is ignored. If two agents race, the later comment loses: that agent's script deletes its comment and exits 1, naming the holder and its `until`. Exit 1 always means another agent holds the issue; pick another one.
  - `renew <n> --agent <agent-id>` posts a new `/claim` from the same id with a later `until`. Renew before `until`: at `until` the claim expires by itself and anyone may claim the issue.
  - `release <n> --agent <agent-id>` posts `/release agent=<agent-id>` and removes the label; do it when you stop working on the issue. `status <n>` prints the live claim, if any.
- **Verify a PR**: `scripts/agents/verify_pr.py --pr <n>` re-runs, in a throwaway worktree of the PR head, the commands its body declares under `## Commands run and where`, and compares every file under `## Evidence files` (and any tracked file the re-run changed) byte for byte with the committed one (N-951, #957). The body is untrusted, so only allow-listed shapes run, as argument lists with no shell: a script with an entry in `scripts/triage/checks.toml` and its own or read-only flags (`--check`, `--selftest`, `--summary`, `--jobs N`, `--corpus-root <placeholder>` filled from `--corpus-root DIR`), `checks_registry.py run|list|missing`, `pytest` on `tests/...` targets, `ruff check` and `scripts/check.sh`; anything else is named and not run. `scripts/check.sh` and a full-suite `pytest` run only with `--heavy`, on the Build VM. It prints `reproduced`, `differs` (first differing line), `failed` or `partial` (with what was not re-run and why); `--dry-run` runs nothing, `--json` prints one object, `--post` adds the one-line result as a PR comment. Exit 0 only for `reproduced`. Write each command in a code span so the script finds it.
- **Resolve**: `gh issue comment <n> --body "<answer>"`, then `gh issue close <n>`, then append a context pointer (gist + link) to the map's Decisions-so-far.
