# CLAUDE.md

Entry point for agents: `docs/agents/START.md`.

## Agent & Subagent Rules

- **Subagents**: only when the user asks, through `delegate_task` with one worktree and one issue per child. See `AGENTS.md` § Subagents.
- **No recount notes**: a recount of a committed evidence note is replaced by the builder's `--check` mode and the nightly job (owner decision N-701, #916, option (b)); `scripts/agents/check_recount_policy.py` fails on a new `docs/evidence/*recount*.md`. See `AGENTS.md` § Evidence recounts.

## Agent skills

### Issue tracker

GitHub Issues on MadManJohnSmith/cardis, via `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Canonical role names as label strings: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root (created lazily when terms or decisions get resolved). See `docs/agents/domain.md`.
