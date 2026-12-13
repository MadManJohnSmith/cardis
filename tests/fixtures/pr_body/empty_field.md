<!--
Agent PR template (N-950, #956). Fill every section below; leave none empty.
-->

## Closes

Closes #123

## Agent id

sonnet-a7

## Claim

https://github.com/MadManJohnSmith/catpart-parser/issues/123#issuecomment-1

## Scope

- `scripts/agents/example.py`

## What changed

Before: `example.py` printed nothing on an empty input.
After: it prints `empty` and exits 1.

## Metric effect

none

## Evidence files

none

## Commands run and where

<!-- Each command and where it ran: `VM` (cloud-build) or `local`, per AGENTS.md "Build VM". -->

## What this does NOT show

That the script behaves on a real GitHub event.

## Checklist

- [x] R-CHECK green (`scripts/check.sh`)
- [x] No protected path touched
- [x] No new skip or xfail, no deleted test
