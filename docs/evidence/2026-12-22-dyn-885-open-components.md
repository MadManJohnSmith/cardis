---
sources:
  - docs/evidence/data/dyn885-open-components.csv
  - docs/evidence/data/n401-dev-parts.csv
---
# dyn-885: what keeps the parts with no closed shell open (2026-12-22)

Issue #845 (N-417).

## Question

The exact-STEP emitter refuses a part with `no-closed-shell` when its mesh does
not close. Is the opening a small hole, a crack that a weld can close, or a
large opening? How many parts can a cap or a weld recover?

## Method and reproduce

`scripts/triage/n417_open_component.py` takes the 252 Dev parts that N-401
refused with `no-closed-shell`; the list of the issue is part of them. It
decodes each part with `main` at `4b950a4f`, runs the closure of the emitter
(`close_shells` with planar caps) and splits the open edges that remain into
connected loops. The limits are the ones in force: 8 edges for a small hole (the
issue), 2e-3 mm for a crack (ADR-0007), and the planarity limit of
`shell_closure.py`. No tolerance changes.

```sh
python scripts/triage/n417_open_component.py --build --corpus-root <corpus>
python scripts/triage/n417_open_component.py --check
python scripts/triage/n417_open_component.py --summary
```

The classes were first tried on synthetic boxes: a missing face, a face moved
by 1.5e-3 mm and by 5e-2 mm, and a sheet. Each one got its class.

## Result

| Class | Parts |
|---|---:|
| `closed-now`: the mesh closes with the code of today | 98 |
| `large-opening` | 73 |
| `no-mesh`: the export holds no triangle | 65 |
| `flat-sheet`: every open component lies in one plane | 16 |
| `small-hole` | 0 |
| `crack` | 0 |

**No part is open only because of small holes or cracks**, so the shadow run of
a cap and a weld has no part to recover: the gain is 0 and nothing can be lost.
The closure that the emitter already has does that work. This is a negative
result (ADR-0008), and no code of the emitter changes.

What the classes say about the rest:

- The 65 parts of `no-mesh` carry the warning `no-surface-display`: the file
  stores no surface to show. The 16 of `flat-sheet` are surfaces with no
  thickness, for example the copper and silkscreen layers of a board. Neither
  group can become a solid from its mesh.
- In the 73 of `large-opening`, whole faces are missing or the part is an open
  curved surface. This classification does not separate the two cases. When a
  face is missing, the fix is to read it, not to cap the hole: a cap adds a
  surface that the file does not hold.

## What this does not show

- `closed-now` says that the mesh closes, not that the part is exact.
- Loop classes of a part with many loops can mix. The class of a part is the
  one of its worst loop.
