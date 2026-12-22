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
loops. The limits are the ones in force: 8 edges for a small hole (the issue),
2e-3 mm for a crack (ADR-0007), and the planarity limit of `shell_closure.py`.
No tolerance changes. The class of a part is the one of its worst loop, and the
loops of flat components do not count.

Positive control: `tests/test_n417_open_component.py` plants a crack, a planar
hole and a warped hole in a box, and the script finds each one.

Correction (#1225): until that issue, the control passed without running the
closure, and `_is_crack` could take a wide opening with very short edges for a
crack. The script is fixed and the CSV comes from the fixed one, with the code of
`4b950a4f` for the rest. One row changed, `cf7394eee6d4`, and no class did.

As the shadow run, the script closes each part a second time with the boundary
snap of `shell_closure.py` at its limit of 1e-3 mm, which the emitter leaves
off.

```sh
python scripts/triage/n417_open_component.py --build --corpus-root <corpus>
python scripts/triage/n417_open_component.py --check
python scripts/triage/n417_open_component.py --summary
```

## Result

| Class | Parts |
|---|---:|
| `closed-now`: the mesh closes with the code of today | 98 |
| `no-mesh`: the export holds no triangle | 65 |
| `large-opening` | 64 |
| `flat-sheet`: every open component lies in one plane | 16 |
| `small-warped`: at most 8 edges, not planar | 6 |
| `small-hole`: at most 8 edges, planar | 2 |
| `crack` | 1 |

**The cap and the weld that exist recover none of the open parts.** With the
snap at its limit, no part has fewer open edges. This is a negative result
(ADR-0008), and no code of the emitter changes, so there is no A/B on the
200-part sample.

The three parts of the two classes that the issue wanted to close:

- `c7697f19d643` is the crack. Its sides are within 2e-3 mm, and the snap stops
  at 1e-3 mm. This note does not move that limit.
- `5abff0b101e4` has four components: two flat sheets, and two others with four
  planar holes. The caps ask that every component of the part closes.
- `dbde88d5770d` has 20 planar holes in four components. The CSV does not say
  why the caps leave them open.

In the 65 parts of `no-mesh` the exporter gives the warning
`no-surface-display`: it found no surface to show. No part of `flat-sheet` holds a
closed shell beside its sheets (`closed_shells` is 0 in the 16), and a sheet has
no thickness, so these meshes cannot become a solid.

Three parts of `small-warped` have only openings under 1% of the part:
`70d6aabc39b6`, `803c9860f69c` and `bad44bdf52f5`. They are
not planar, so a planar cap does not fit them. The class counts edges, not size:
the opening of `95a9d8ce05b0` and of `f52eca6b4856` is 41% of the part.

## What this does not show

- `closed-now` says that the mesh closes, not that the part is exact.
- `large-opening` is every loop that no other class takes. It can be a missing
  face or an open surface, and this classification does not separate them. When
  a face is missing, the fix is to read it: a cap adds a surface that the file
  does not hold.
- It does not measure a cap with other gates for `5abff0b101e4` and
  `dbde88d5770d`.

Reopen this if a reader change moves parts from `large-opening` to
`small-hole` or `crack`.
