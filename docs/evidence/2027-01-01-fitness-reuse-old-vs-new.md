---
sources:
  - docs/evidence/data/fitness-reuse-old-vs-new.csv
---
# Fitness reuse (one mmap and one mesh decode per part): old vs new on Dev (2027-01-01)

Question: does `wave/fitness-reuse` change what the fitness run measures?

Old = `main` at `89016589`. New = `wave/fitness-reuse` with that commit merged (`a9ef5c47`).
Data: `docs/evidence/data/fitness-reuse-old-vs-new.csv`, one row per part and run.

## Result

No difference in any compared field. No fitness history or baseline row was written to the repository.

| run | Dev parts | differing per-file records | differing report blocks |
|---|---|---|---|
| `all-dev-stub` | 1381 | 0 | none |
| `slice-real` (every 40th part) | 35 | 0 | none |

Compared: every per-file record (L1 class, L2 status, error class and error text, coverage, round-trip) and every
report block (splits, totals, scalars including L3, adjusted, no-regret, `exact_step`). Ignored: `run_id`,
`timestamp`, `manifest_path`.

## Exact-STEP block

The surface fitter is the same code on both sides and takes hours over all Dev parts. In `all-dev-stub` it was
replaced by a stub that hashes what it is given (`vertices`, `groups`), and the validator by a recorder of its
batch. Both lists were identical on the 1298 L2-pass parts. In `slice-real` the real fitter and OCCT validator
ran; the `exact_step` block was identical (33 eligible, 6 exact, same refusals).

## Run time and peak memory

| run | old seconds | new seconds | old peak RSS (KiB) | new peak RSS (KiB) |
|---|---|---|---|---|
| `all-dev-stub` | 592 | 333 | 2939332 | 1292548 |
| `slice-real` | 71 | 67 | 77588 | 69824 |

The machine was shared and the two full runs did not run under the same load, so the full-run times are not a
controlled speed measurement. The stubbed times and memory exclude surface fitting.

## Method

One process per side, `run_fitness` of that checkout over a manifest holding the 1381 Dev part rows plus one
synthetic absent `held-out` part row (the runner requires both splits). No held-out file was opened. The fitness
directory was outside the repository. `python driver.py <checkout> <manifest> <out> hash|real`:

```python
"""Run run_fitness of the checkout on PYTHONPATH; write no history in the repo."""
import hashlib, json, resource, shutil, sys, time
from pathlib import Path
import catpart.fitness.runner as runner

checkout, manifest, out, mode = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4]
assert checkout in Path(runner.__file__).parents
out.mkdir(parents=True, exist_ok=True)
# The manifest must sit inside the checkout: L3 and the validator are found from it.
local = checkout / ".runtime" / "corpus-cmp" / Path(manifest).name
local.parent.mkdir(parents=True, exist_ok=True)
shutil.copy(manifest, local)
original = runner._run_exact_batch
batch = []

def sha(data):
    return hashlib.sha256(data).hexdigest()

def record(items, scratch, occ, script, refuse, *, batch_path=None, item_count=None):
    if batch_path is not None:
        with open(batch_path) as handle:
            source = (json.loads(line) for line in handle)
            rows = list(map(digest, source))
    else:
        rows = [digest(item) for item in items]
    batch.extend(rows)
    return []

def digest(item):
    return [item["id"], sha(Path(item["step"]).read_bytes()),
            sha(json.dumps(item["vertices"]).encode()), sha(json.dumps(item["triangles"]).encode())]

emitted = []

class Stub:
    refusal = None
    def __init__(self, text):
        self.step_text = text

def stub_emit(vertices, groups):
    key = sha(repr((vertices, groups)).encode())
    emitted.append(key)
    return Stub(key)

if mode == "hash":
    # The fitter is the same code on both sides: compare what it receives.
    runner._run_exact_batch = record
    if hasattr(runner, "_emit_exact_step_from_mesh"):
        runner._emit_exact_step_from_mesh = stub_emit
    else:
        # main fits inline in _exact_step_export: same decode, stubbed fitter.
        def old_export(file_path):
            _summary, vertices, triangles, groups = runner.export_mesh_with_faces(file_path.read_bytes())
            return stub_emit(vertices, groups), vertices, triangles
        runner._exact_step_export = old_export
start = time.monotonic()
row = runner.run_fitness(local, corpus_root=Path("/home/alan/dev/catpart-corpus"), fitness_dir=out / "fitness",
                         occ_python=Path.home() / ".local/share/catpart-occ/bin/python")
stats = {"seconds": time.monotonic() - start,
         "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
(out / "report.json").write_text((out / "fitness" / row["report"]).read_text())
(out / "batch.json").write_text(json.dumps({"emitter_inputs": emitted, "validator_inputs": batch}))
(out / "stats.json").write_text(json.dumps(stats))
print(stats)
```
