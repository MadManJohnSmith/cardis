Rule `path`: the good path `src/pkg/mod.py`, the directory `port/src/`
and the bare name `mod.py` exist; `src/l3.py` does not.

Not paths, so not checked: `origin/main`, `src/pkg/*.py`, `<file>.py`,
`origin/main:src/x.py`, `data.csv`, `.runtime/out.csv`.

```
`src/in_a_fence.py` is skipped
```
<!-- `src/in_a_comment.py` is skipped -->
