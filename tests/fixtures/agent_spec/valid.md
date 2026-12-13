_Part of the road-to-100% plan: #798. Plan ID `N-999`._

- Parent: #932 · Size: S
- Do: an example issue used by `tests/test_agent_issue_spec.py`.
- Done when: the example spec below validates.

```python
print("an unrelated code block is skipped")
```

```agent-spec
{
  "allowed_paths": ["scripts/agents/*.py", "tests/test_agent_issue_spec.py", "docs/agents/**"],
  "forbidden_paths": ["src/catpart/geometry/**"],
  "commands": ["python3 -m pytest -q tests/test_agent_issue_spec.py"],
  "done_check": "python3 -m pytest -q tests/test_agent_issue_spec.py",
  "parts_list": ["18bb4ca6a3e1", "92b9ef170a57"],
  "metric_effect": "none",
  "blocked_by": [935],
  "size": "S"
}
```

### Rules for this issue
- **Size**: S ≤ 1 agent-session, M ≤ 3, L = needs splitting before work starts.
