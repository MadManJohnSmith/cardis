# Change-request evaluation set (N-534, #896)

The evaluation set of the CAD agent (#88): 30 change requests in plain
English, each on a Dev source file, with the fields that `catpart-diff`
must show between the source and the agent's output file. The evaluator
runs its own diff and judges it; the agent's own report of what it did is
never read.

| File | What it is |
|---|---|
| `requests.yaml` | The 30 requests and their expected diff fields. |
| `requests.schema.json` | Schema of the YAML document (checked with `catpart.schema.validate`, ADR-0002). |
| `scripts/agents/change_eval.py` | Checker and judge. |
| `tests/test_change_eval.py` | Tests of the set and the judge. |

## The requests

| Kind | Count | Judged diff fields |
|---|---|---|
| `parameter` | 13 | `parameters.changed`: name, old and new value (one request changes two parameters). |
| `feature_remove` | 5 | `features.removed`: the feature name in the source. |
| `feature_add` | 6 | `features.added`: the new feature type. |
| `instance` | 4 | `product_instances.removed`, `.added` (part number) or `.moved` (translation and rotation). |
| `constraint` | 2 | `constraints.removed`: the constraint name in the source. |

Each request names its source by sha12 (`grep ^<sha12>
manifests/corpus-manifest.csv`). Every source is a `dev` row; no held-out
file is used, opened or read (ADR-0005).

Expected fields use the vocabulary that `catpart-diff` reports, not CATIA's
tree labels: a pad's length is `Prism_EndLimit_Length`, a hole's diameter
`Hole_Diameter`, a feature is its framed name (`Pocket`, `EdgeFillet`).
The request text is what a designer would type; the expected fields are
how the evaluator checks it.

## Judging

`change_eval.py --judge ID --candidate OUT --corpus-root ROOT` runs
`catpart.diff.diff_versions(source, OUT, mesh=False)` (the `version-diff-v1`
document of `catpart-diff SOURCE OUT --json`); `--diff-json FILE` judges a
saved `catpart-diff --json` document instead. A request passes when:

1. side A of the diff is the request's source file (its sha256) and the
   output is not identical to it. The agent writes a new file; the
   candidate path may not be the source path.
2. Every expected entry matches its own entry in the diff list, on the
   fields the request gives. Strings must be equal. Numbers may differ by
   at most `1e-6 + 1e-9 * |expected|`, and lists of numbers are compared
   element by element.
3. A section with an expected entry has `status: ok`.
4. Nothing else changed. Any other entry in a judged list (features,
   parameters, constraints, product instances) fails the request, with two
   exceptions: parameters named in `noise_parameters` (`viewAngle`, `focus`,
   `zoom`, the view state CATIA writes on every save), and lists named in
   the request's `allow_extra`. A parameter change outside the noise list
   always fails; `allow_extra` cannot waive `parameters.changed`.

`allow_extra` is used for side effects that the request does not decide:
parameters that leave with a deleted feature, the parameters a new feature
brings, and the constraints deleted with a component.

Exit code 0 means pass, 1 means fail, 2 means unreadable input. `--json`
prints `{"id", "passed", "failures"}`.

## What is not judged

- **Geometry.** Mesh deltas are left out (`mesh=False`). They need a mesh
  export on both sides, and no request is about shape alone.
- **The size of an added feature.** The 6 `feature_add` requests give a
  size ("a 2 mm fillet"), but only the new feature type is judged. A new
  feature's parameters are not always decoded: a parameter item is a
  `candidate` in `docs/format/dictionary.json`, and some files with an
  `EdgeFillet` or `Chamfer` show no decoded parameter for it.
- **The new instance's name.** CATIA chooses it, so only the part number of
  an added instance is judged.

## Checking the set

```sh
python scripts/agents/change_eval.py --check                 # corpus-free; in scripts/triage/checks.toml
python scripts/agents/change_eval.py --check --corpus-root ROOT   # + the source files
python scripts/agents/change_eval.py --list
```

The corpus-free check validates the schema, the ids (`cr-01` to `cr-30` in
order), the manifest row of each source (Dev split, kind) and the canonical
form of the YAML. With `--corpus-root` it also reads each source file, and only
after the Dev split is confirmed:

- **Preconditions.** A changed parameter occurs once in the source with
  the stated old value. A removed feature, instance or constraint is there
  once. An added feature type or parameter is not there yet. A moved
  instance has a decoded placement.
- **Value-patch control** (parameter requests). Rewriting the decoded
  `e6` float64 of each changed parameter to the new value, with nothing
  else changed, must pass the judge. The patched bytes are not a valid
  CATIA save. The control only shows that `catpart-diff` sees the change
  at the value site the request expects.

No reference output files exist yet. The write tools (`edit-parameter`,
`create-from-template`) land in phases 4 to 6 of #88, and the pass rate
and failure classes are published once an agent run is judged.

## The YAML subset

The package core is stdlib-only (ADR-0002), so `change_eval.py` reads a
strict YAML subset: block mappings and sequences with two-space indent,
double-quoted strings, plain numbers, `true`/`false`/`null`, JSON flow
lists of scalars, and `#` comment lines. Anything else is an error, and
`--check` fails unless the file is exactly what `dump_yaml` writes (comment
lines aside). The subset is plain YAML: Ruby's Psych parser reads the
committed file as the same data as `change_eval.py` (checked 2026-12-15).
