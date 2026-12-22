# CLAUDE.md

Entry point for agents: `docs/agents/START.md`.

## Agent & Subagent Rules

- **No headless subagents**: Do not spawn background subagents (`invoke_subagent`). Work directly in the active thread where the user can supervise and monitor all steps in real time. See `AGENTS.md`.
- **No recount notes**: a recount of a committed evidence note is replaced by the builder's `--check` mode and the nightly job (owner decision N-701, #916, option (b)); `scripts/agents/check_recount_policy.py` fails on a new `docs/evidence/*recount*.md`. See `AGENTS.md` § Evidence recounts.

## Agent skills

### Issue tracker

GitHub Issues on MadManJohnSmith/catpart-parser, via `gh`. See `docs/agents/issue-tracker.md`.

### Triage labels

Canonical role names as label strings: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` + `docs/adr/` at the repo root (created lazily when terms or decisions get resolved). See `docs/agents/domain.md`.
