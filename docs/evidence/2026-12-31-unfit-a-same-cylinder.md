---
sources:
  - docs/evidence/data/unfit-a-unfitted-parts.csv
---

# unfit-a: one face for the faces of one stored cylinder (#846)

## Question

Why do Dev parts end in `unfitted-faces` at `912a8c7c`, and can the largest sub-cause be fixed with no tolerance change?

## Method and reproduce

The parts are the 39 refused `unfitted-faces` in that run. `scripts/triage/n886_unfitted_census.py` measured their faces. The refusal of each retry was then read, because the export keeps the refusal of the first try. The parts were run with the exact-STEP runner (Rules 1-3, 300 s, 3 processes):

```sh
python scripts/triage/exact_step_corpus_run.py --manifest <list> --corpus-root <root> --split dev --emitter exact_step_emitter:emit_exact_step --part-timeout-s 300 --out-jsonl out.jsonl
```

## Result

A share of the parts get a surface for every face on the retry with stored surfaces and are refused later, at an edge, a surface check or a corner. One cause among them: two faces on one stored cylinder with two origins stay two faces, and the edge between them has no surface pair to cross. A last try now joins them.

Of the 39 parts, 1 is `exact_ok` on the branch and 1 is `validation_failed` in the shared run. 33 are still refused and 4 reached the time limit. `07d3c70bcaa6`, run alone, ends in `validation_failed` (Rule 2, bad wires).

The counts above are from `e99377d9`, where the last try ran before the stored-solid roads. The review then moved it after them, so that it cannot replace or delay a part that those roads write. A re-run of the parts `bdd7ec876d08`, `07d3c70bcaa6` and `d665cd12f7be` after the move, one at a time on a loaded machine with a longer time limit, gave `exact_ok`, a time-out and `validation_failed`. The time of `bdd7ec876d08` was above the official limit of that runner, so its gain depends on the load of the machine.

On the sample `dyn126-regression-200`, level exact, `main` at `16a6f265` against `e99377d9`: no part lost and none gained.

## What this does NOT show

This is not the official exact-STEP figure. It does not show why the joined faces of the Rule 2 parts give bad wires. Parts near the time limit depend on the load of the machine.

## Reopen criterion (ADR-0008)

Reopen if the writer makes valid wires for a joined full cylinder, or if a part that was exact is lost to the added try.

## Sources

- `docs/evidence/data/unfit-a-unfitted-parts.csv`
