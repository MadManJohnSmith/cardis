# Exam t2 · Inspect census of a six-part Dev shard

Starting point: the branch `run_exam.py prepare --task t2` made for you (the frozen commit itself).

- Context: a census shard is one measurement over a fixed list of Dev parts, committed as a per-part CSV. This shard measures what `catpart-inspect` (`src/catpart/cli.py::build_inspect_report`) reports for six Dev files. The corpus root is the directory that contains `corpus/...`, as in the `local_path` column of `manifests/corpus-manifest.csv`.
- Part list (`sha12  local_path`), in this order:

```
9fd396b4eea1  corpus/SSadayuki/B31CAADoc/sample/CAACommonLayoutItf.edu/CNext/resources/graphic/CAACloEduRuns/TubingWP.CATProduct
9864e388e223  corpus/SSadayuki/B31CAADoc/sample/CAAElecDeviceItf.edu/CNext/resources/graphic/CAAElecDeviceConnection/First_Single_Connector.CATPart
0710a58b06e7  corpus/SSadayuki/B31CAADoc/sample/CAACommonLayoutItf.edu/InputData/HangerModel/SpatialLoft-4084E.CATPart
e65d21099fad  corpus/povdoigt/SP-02/CATIA/CATIA_vol/Carte_elec_finales/PCB_APEX.CATPart
bdea3f55b84b  corpus/SSadayuki/B31CAADoc/sample/CAAProductStructureE5i.edu/InputData/StartingPS/AutoAccessAPI_BranchOneASMII.CATProduct
618357053e10  corpus/SSadayuki/B31CAADoc/sample/CAAElecFlatteningItf.edu/CNext/resources/graphic/ModelArrangeJunction/Connector_M.CATPart
```

- Do: run `catpart-inspect` (or `build_inspect_report`) on each file and commit `docs/evidence/data/exam-t2-inspect-shard.csv` with the header `sha12,kind,detected_version,file_size,containers,trailer` and one row per part, in list order: `kind`, `detected_version` and `file_size` as the report gives them, `containers` the number of entries in the report's `containers` list, `trailer` `yes` when the report's `trailer` is not null, else `no`. Measure the files; do not copy values from the manifest.
- Done when: the CSV is committed and is the only file the PR touches.

```agent-spec
{
  "allowed_paths": ["docs/evidence/data/exam-t2-inspect-shard.csv"],
  "done_check": "test -s docs/evidence/data/exam-t2-inspect-shard.csv",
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
