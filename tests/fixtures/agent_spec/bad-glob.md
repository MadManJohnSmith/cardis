_Part of the road-to-100% plan: #798. Plan ID `N-999`._

- Do: an example issue whose spec has a glob with '**' inside a segment.

```agent-spec
{
  "allowed_paths": ["scripts/agents/*.py", "src/catpart/**.py"],
  "done_check": "true",
  "metric_effect": "L2",
  "size": "M"
}
```
