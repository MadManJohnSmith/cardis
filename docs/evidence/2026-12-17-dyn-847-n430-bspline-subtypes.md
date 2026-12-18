---
sources:
  - docs/evidence/data/dyn-847-n430-bspline-subtypes.csv
  - docs/evidence/data/dyn-847-n430-bspline-subtypes-examples.csv
  - docs/evidence/data/dyn-847-n430-bspline-subtypes-summary.csv
---
# dyn-847: B-spline head subtypes the decoder rejects across Dev (2026-12-17)

Issue #856 (N-430, parent #846).

## Question

`src/catpart/geometry/surface.py::parse_surface_head` tries the compact
grammar first, then accepts subtype `0x00` (two-lane) and `0x04`
(patch), and rejects every other byte at payload `+8`.  Over the Dev
parts, how many `a5 03 34` candidate frames reach that subtype check and
are rejected, per subtype value and part?  A subtype on 10 or more parts
opens a decoder issue.

## Method and reproduce

The frame is the 1,381 Dev `kind=part` rows of
`manifests/corpus-manifest.csv`; held-out v2 is never opened (ADR-0005).
For each part the scan calls the shipped
`surface.candidate_frames(data)` (the first `CATPrtCont` region's
`a5 03 34` marker frames) and classifies every frame in the exact order
of `surface.parse_surface_head`:

1. `surface.parse_compact_head` non-None: compact head accepted before
   the subtype check;
2. `payload + 9 > end`: too short to read the subtype byte (`short`);
3. subtype `0x00` or `0x04`: dispatched to its parser (reported as
   supported-subtype heads, split by whether the parse returns a head);
4. any other subtype byte: rejected subtype head, counted per byte and
   per distinct part, with up to 3 examples (sha256, path, absolute
   frame/payload offsets and the 16-byte payload prefix).

The builder sha256-verifies each Dev file against the manifest.  The
committed CSVs were produced on the Build VM over the full Dev corpus
and copied back with `cloud-build --pull`; `--check` revalidates them
from the committed files without corpus access.

```sh
cloud-build run --pull docs/evidence/data -- \
  'PYTHONPATH=src .venv/bin/python scripts/triage/build_dyn847_n430_bspline_subtypes.py \
   --scan --corpus-root /home/alan/dev/catpart-corpus --workers 16'
.venv/bin/python scripts/triage/build_dyn847_n430_bspline_subtypes.py --check
```

## Result

<!-- dyn-847:result-table:begin (written by the builder from the CSV; do not edit) -->
| subtype | subtype_hex | heads | parts | examples |
|---|---|---|---|---|
| 5 | 0x05 | 2 | 1 | 26504a08b641@757606;26504a08b641@1370379 |
| 58 | 0x3a | 2 | 1 | 26504a08b641@715926;26504a08b641@1486565 |
| 45 | 0x2d | 1 | 1 | 6a92634b42b9@68814156 |
| 71 | 0x47 | 1 | 1 | 26504a08b641@3180354 |
| 88 | 0x58 | 1 | 1 | 6a92634b42b9@68761123 |
| 98 | 0x62 | 1 | 1 | 26504a08b641@3236942 |
| 101 | 0x65 | 1 | 1 | 26504a08b641@1418329 |
| 170 | 0xaa | 1 | 1 | 6a92634b42b9@68746045 |
| 180 | 0xb4 | 1 | 1 | 26504a08b641@3128094 |
| 200 | 0xc8 | 1 | 1 | 6a92634b42b9@68776246 |
| 226 | 0xe2 | 1 | 1 | 26504a08b641@731346 |
<!-- dyn-847:result-table:end -->

Across the 1,381 Dev parts the scan saw 36,962 candidate frames: 36,410
subtype `0x00`/`0x04` heads parsed, 184 compact heads were accepted before
the subtype check, 355 subtype `0x00`/`0x04` heads reached their parser
and failed, 0 were too short, and 13 heads were rejected at the subtype
check.  The 13 rejected heads have 11 distinct subtype values and occur
on 2 parts (`26504a08b641` `model/Guntle.ver5.CATPart` and
`6a92634b42b9` `model/HandUp.Final.CATPart`).

The most frequent rejected value is `0x05` (2 heads, 1 part), followed
by `0x3a` (2 heads, 1 part); the other 9 values each have one head on
one part.  The top example offsets are in the examples CSV (for
`0x05`: payloads 757606 and 1370379 on Guntle.ver5; for `0x3a`:
payloads 715926 and 1486565 on Guntle.ver5).  The payload
prefixes of these frames (`15 .. 08 ..`) do not start with the B-spline
head tag/lane grammar, consistent with chance `a5 03 34` marker hits
inside larger records rather than a new surface head.

**No decoder issue is opened:** no rejected subtype reaches 10 parts
(the bar in the issue), and the maximum per subtype is 2 heads on 1 part.

## What this does NOT show

* The scan covers `surface.candidate_frames` only: the first
  `CATPrtCont` region's `a5 03 34` frames.  E5 `0x00e7` surface records
  and frames in other blocks are outside the `parse_surface_head`
  dispatch census.
* A rejected subtype byte does not prove the frame is a real B-spline
  head; the payload prefixes are reported but no new grammar is decoded.
  The 355 supported-subtype parse failures are counted separately, not
  classified here.
* No geometry, L3 surface count or exact-STEP result changes; this is a
  census only (ADR-0008).  Dev only; held-out v2 was not opened
  (ADR-0005).

## Reopen criterion (ADR-0008)

Reopen when a full Dev rerun finds a rejected subtype on 10 or more
parts, or when a decoder note pins one of these subtype values as a
real B-spline head grammar.  Rerun the builder against the updated
manifest/corpus and compare the committed CSVs with `--check`.

## Sources

- `docs/evidence/data/dyn-847-n430-bspline-subtypes.csv` (11 rows, generated)
- `docs/evidence/data/dyn-847-n430-bspline-subtypes-examples.csv` (13 rows, generated)
- `docs/evidence/data/dyn-847-n430-bspline-subtypes-summary.csv` (9 rows, generated)
- `scripts/triage/build_dyn847_n430_bspline_subtypes.py`
- `manifests/corpus-manifest.csv`
- `src/catpart/geometry/surface.py` (`parse_surface_head`, `candidate_frames`)
- `docs/adr/0005-split-hygiene-and-held-out-policy.md`,
  `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #856
