<!--
Agent PR template (N-950, #956). Fill every section below; leave none empty.
`scripts/agents/check_pr_body.py` fails a PR from an `agent/...` branch when a
section is missing or empty. These HTML comments do not count as content.
Write `none` where a section does not apply (and say why in one line).
-->

## Closes

<!-- One line per issue: `Closes #123`. -->

## Agent id

<!-- The id this agent claims with, e.g. the one in `agent/<agent-id>/...`. -->

## Claim

<!-- Link to the `/claim` comment on the issue, or `none` and why. -->

## Scope

<!-- The allowed paths from the issue, one glob per line. -->

## What changed

<!-- Before: what was true. After: what is true now. Files touched. -->

## Metric effect

<!-- `none`, or the committed `ab-*.csv` path that shows the change. -->

## Evidence files

<!-- Committed evidence notes / CSVs this PR adds or relies on, or `none`. -->

## Commands run and where

<!-- Each command and where it ran: `VM` (cloud-build) or `local`, per AGENTS.md "Build VM".
     Put each command in a code span: scripts/agents/verify_pr.py re-runs them from here. -->

## What this does NOT show

<!-- The limits of the evidence: what was not run, measured or proven. -->

## Checklist

- [ ] R-CHECK green (`scripts/check.sh`)
- [ ] No protected path touched
- [ ] No new skip or xfail, no deleted test
