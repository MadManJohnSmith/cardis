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
- `tests/test_example.py`

## What changed

Before: `example.py` printed nothing on an empty input.
After: it prints `empty` and exits 1. Files: `scripts/agents/example.py`, `tests/test_example.py`.

## Metric effect

none — tooling only, no parser output changes.

## Evidence files

none

## Commands run and where

- `ruff check .` (local)
- `python -m pytest -q tests/test_example.py` (local)
- `scripts/check.sh` (VM, `cloud-build run`)

## What this does NOT show

That the script behaves on a real GitHub event; only fixture bodies were run.

## Checklist

- [x] R-CHECK green (`scripts/check.sh`)
- [x] No protected path touched
- [x] No new skip or xfail, no deleted test
