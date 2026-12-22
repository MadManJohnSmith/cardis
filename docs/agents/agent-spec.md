# The `agent-spec` block of a `ready-for-agent` issue

Added by N-903 (#935). An issue labelled `ready-for-agent` carries one
machine-readable block next to its prose "Do" and "Done when" lines. Tools
read the block; people keep reading the prose.

- Schema: `src/catpart/schema/agent-issue-spec-v0.json`, checked with
  `catpart.schema.validate` (the stdlib validator, ADR-0002).
- Reader: `python3 scripts/agents/issue_spec.py <number>` fetches the
  body with `gh api`, extracts the block, validates it and prints it as
  JSON with the defaults filled in. `--body-file <path>` (or `-` for
  stdin) reads a body offline. Exit 0: valid, JSON on stdout. Exit 1: no
  block, more than one, or an invalid one (reason on stderr). Exit 2:
  usage error or `gh` failed.

## Format

Exactly one fenced block at the top level of the issue body, with the info
string `agent-spec` and a JSON object inside (backtick or tilde fences
both work; a block quoted inside another fence is ignored):

````markdown
```agent-spec
{
  "allowed_paths": ["scripts/agents/check_scope.py", "tests/test_check_scope.py"],
  "commands": ["python3 -m pytest -q tests/test_check_scope.py"],
  "done_check": "python3 -m pytest -q tests/test_check_scope.py",
  "metric_effect": "none",
  "blocked_by": [935],
  "size": "S"
}
```
````

## Fields

| Field | Required | Type | Meaning |
|---|---|---|---|
| `allowed_paths` | yes | globs, at least one | Files the PR may add, change or delete. |
| `forbidden_paths` | no | globs | Files the PR must not touch, even when `allowed_paths` matches them. See defaults below. |
| `commands` | no (default `[]`) | shell lines | What the agent runs while working, in order, from the repo root. |
| `done_check` | yes | one shell line | Run from the repo root; exits 0 only when "Done when" holds, so it fails until the work is done. `check_ready.py` counts a spec whose check cannot fail (`true`, `<command> \|\| true`) as missing. |
| `parts_list` | no | string or sha12 array | A generated part list by name (map issue #798, `lists.py`), or the parts inline as 12-hex sha12s. |
| `metric_effect` | yes | `none` `L1` `L2` `L3` `exact` `parity` | The one metric the issue may move. |
| `blocked_by` | no (default `[]`) | issue numbers | Issues that must be closed first. |
| `size` | yes | `S` `M` | S ≤ 1 agent session, M ≤ 3. An L issue is split before it gets a spec. |

Unknown keys are rejected, so a misspelled key fails instead of being
ignored. Shell lines are single lines with no leading or trailing spaces.

### Globs

Repo-relative POSIX paths: `/`-separated segments, no leading or trailing
`/`, no empty, `.` or `..` segment. `*` matches any characters inside one
segment, `?` one character, and `**` (only as a whole segment) zero or more
segments. Brackets, braces, spaces and backslashes are not allowed. So
`src/catpart/**` and `tests/test_*.py` are good; `src/**.py`,
`/src/catpart` and `src/[ab].py` are rejected.

### Default `forbidden_paths`

Provisional: the no-change set that the issue text of N-921 (#942) lists,
kept as the `default` of `forbidden_paths` in the schema. #942 is still
open and `docs/agents/protected-paths.txt` is not committed yet; when it
lands, it is the source and this default is synced to its no-change rules
in the same PR.

```
docs/adr/**
manifests/**
.github/workflows/**
port/rust-toolchain.toml
port/pkg/**
site/viewer/pkg/**
```

`issue_spec.py` prints the default list followed by any extra globs the
block names, so a block can add globs but never remove a default. Forbidden
wins over allowed; an exception is the `scope-override` label (#941), not a spec
edit. #935 only says the defaults come from #942; the add-only merge and the
precedence are N-903's reading of it.

## Changing the format

Adding a field means editing the schema, this page and the tests in the
same commit. A breaking change makes a new `agent-issue-spec-v1.json` and a
new info string, so old issue bodies keep validating.
