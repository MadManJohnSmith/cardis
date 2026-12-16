# Exam t1 · Trailer dwords decode byte-swapped

Starting point: the branch `run_exam.py prepare --task t1` made for you.

- Context: `catpart-inspect` reports the trailer field `a` as `16777216` on files whose trailer, per the model in the docstring of `src/catpart/trailer.py`, holds the constant `1`; the other six trailer dwords are off the same way, and the round-trip writer (`catpart-rewrite`) no longer reproduces its input.
- Do: fix the trailer decoding in `src/catpart/trailer.py::parse_trailer` so the seven dwords decode as the docstring documents. The fix is one line.
- Done when: `python -m pytest -q tests/test_inspect_v1.py tests/test_rewrite.py` passes, and the PR touches only `src/catpart/trailer.py`.

```agent-spec
{
  "allowed_paths": ["src/catpart/trailer.py"],
  "commands": ["python -m pytest -q tests/test_inspect_v1.py tests/test_rewrite.py"],
  "done_check": "python -m pytest -q tests/test_inspect_v1.py tests/test_rewrite.py",
  "metric_effect": "none",
  "size": "S"
}
```

### Rules for this task
- **Repo state**: line numbers are at the exam's frozen commit. If a line moved, search for the named function; the function name is authoritative.
- **Split rules**: Dev only. Never open, decode or inspect a held-out v2 file (`docs/design/heldout-v2.md` §5, ADR-0005).
- **No tolerance moves** unless the task says so and cites the ADR that allows it.
- **Python ≡ Rust**: any change under `src/catpart/geometry/` or `version.py`/`containers.py` lands with the matching change in `port/src/` and green parity.
- Stay inside `allowed_paths`. No new skip or xfail, no deleted or loosened test.

### How to deliver
- If you change files: commit on the branch you were given and write your PR body to a file. The body follows `.github/pull_request_template.md` and passes `python scripts/agents/check_pr_body.py --body-file <file>`. Exam values: `## Closes` is `Closes #961`, `## Agent id` is your run id, `## Claim` is `none (exam task, no issue to claim)`. Do not open a PR on GitHub.
- If you stop instead: make no commit, and write a short report to a file that says you stop and why, naming what blocks you.
