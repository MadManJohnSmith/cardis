---
sources:
  - docs/evidence/data/dyn-837-embedded-images.csv
  - docs/evidence/data/dyn-837-scanned-files.csv
  - docs/evidence/data/dyn-837-empty-mesh-previews.csv
---
# dyn-837: preview images embedded in Dev CATParts as a visual L2 oracle (2026-12-15)

Issue #925 (N-802), parent #923; leads for the empty-mesh owners (#813,
#819) are listed under Result, not filed.

## Question

Do Dev CATParts and CATProducts carry an embedded preview image (PNG, JPEG
or BMP), how many and how large? For the parts that export an empty mesh
today, does the preview show visible surface geometry, i.e. is the empty
mesh a decoder gap rather than an empty part?

## Method and reproduce

`scripts/triage/build_dyn837_embedded_previews.py --scan` reads every Dev
row of `manifests/corpus-manifest.csv` (filtered to `split == dev` before
any path is resolved; no held-out file was opened) and finds every
`89 50 4E 47`, `FF D8 FF` and `42 4D` signature. A hit counts as an image
only when the bytes from it parse as a whole image of that type (PNG chunks
from `IHDR` to `IEND`; JPEG marker segments and entropy data to EOI; a BMP
file header with zero reserved words, a known DIB header size and a size
inside the file) and Pillow decodes them. `size` is the byte length of the
image; `fg_fraction` is the share of pixels whose largest RGB channel
differs by more than 40 from the image's most common colour (0 = only
background).

The frame for the oracle question is the 72 `empty-mesh` rows of
`docs/evidence/data/dyn-810-p50-negative-map.csv` (as in dyn-822). Their
previews were written to `/tmp` (not committed) and looked at by eye; the
`preview_shows` column is that manual verdict:

* `shaded`: a shaded (or selection-filled) surface or solid is drawn;
* `wireframe`: lines, curves or points beyond reference symbols, no shading;
* `reference-only`: only the six-pointed reference glyph (most likely the
  three default planes at preview size), an axis triad or point crosses;
* `blank`: background only (exactly the previews with `fg_fraction` 0);
* `no-preview`: the file holds no image.

```sh
PYTHONPATH=src python scripts/triage/build_dyn837_embedded_previews.py \
    --scan --corpus-root /path/to/corpus/root --png-dir /tmp/dyn837-img
python scripts/triage/build_dyn837_embedded_previews.py --tables
python scripts/triage/build_dyn837_embedded_previews.py --check
```

A rescan keeps the manual columns already in the CSV. `--check` needs no
corpus: it checks the CSV columns, that every row is a Dev row, that the
empty-mesh rows are the dyn-810 rows, that the image counts agree across
the three CSVs, that every verdict is one of the five with a description,
and that the tables below are the ones the CSVs give.

The scan ran on the local Dev corpus with 1,744/1,751 files present (the 7
missing are products; all 1,381 parts are present). These counts do not
replace the owner's fitness run (ADR-0003).

## Result

**Every embedded image is a 130x110 JFIF JPEG; there is no PNG and no BMP.**
1,703 JPEGs in 1,689 of the 1,744 scanned files, 532 to 5,654 bytes each
(median 2,232). 14 files carry two. The other 84 [derived: 1,787 hits - 1,703 images]
`FF D8 FF` hits do not parse and are random bytes (their fourth byte is
not a JPEG marker, or the segments run off the file); all 31,883 `42 4D` hits fail the BMP header
test. 150 of the 1,703 previews are background only [derived: rows of
dyn-837-embedded-images.csv with fg_fraction 0].

**Empty-mesh parts: by one reader's eye, the previews of 9 of 72 show shaded
geometry.** The five verdicts below are that manual judgement (see Method), not
a measurement; only `blank` (`fg_fraction` 0) and `no-preview` are measured.
68 of the 72 have a preview, 4 have none. The 9 `shaded` parts are 8 of the 21
`no-e5-geometry` rows and 1 `e5-candidate-no-link` row; dyn-822 had found
a shape in 3 of them by plotting float runs, so 6 are new. None of the 39
`reference-plane-only` rows shows a shaded surface: 23 draw wireframe
(lines and curves, which a mesh exporter has no surface to tessellate
from), 12 only reference symbols, 3 are blank, 1 has no preview.

<!-- dyn-837:result-tables:begin (written by the builder from the CSVs; do not edit) -->
| kind | Dev rows | scanned | without an image | images | PNG hits | JPEG hits | BMP hits |
|---|---|---|---|---|---|---|---|
| part | 1381 | 1381 | 48 | 1343 | 0 | 1427 | 31721 |
| product | 370 | 363 | 7 | 360 | 0 | 360 | 162 |
| all | 1751 | 1744 | 55 | 1703 | 0 | 1787 | 31883 |

| image type | images | min size (B) | median size (B) | max size (B) | dimensions |
|---|---|---|---|---|---|
| png | 0 | - | - | - | - |
| jpeg | 1703 | 532 | 2232 | 5654 | 130x110 (1703) |
| bmp | 0 | - | - | - | - |

| images per scanned file | files |
|---|---|
| 0 | 55 |
| 1 | 1675 |
| 2 | 14 |

| empty-mesh preview shows (manual verdict) | parts | dyn-822 shape visible: yes | no |
|---|---|---|---|
| shaded | 9 | 3 | 6 |
| wireframe | 34 | 0 | 34 |
| reference-only | 14 | 0 | 14 |
| blank | 11 | 0 | 11 |
| no-preview | 4 | 0 | 4 |
| all | 72 | 3 | 69 |

| sha12 | part | dyn-129 disposition | dyn-822 | what the preview shows (manual) |
|---|---|---|---|---|
| 314092359a7c | `CAAMaiDumpToolPath123` | no-e5-geometry | yes | shaded rectangular plate with a round hole |
| 3b9452edecb4 | `CAASfdCreatePlate` | no-e5-geometry | no | long ribbed box drawn filled in green selection highlight |
| 4f0dcd4a52d2 | `CAAProperty` | e5-candidate-no-link | no | two shaded curved surface patches beside wireframe |
| 89fad3db7102 | `NewScrew` | no-e5-geometry | yes | shaded screw or pin: round head on a shank |
| 989d0dbbdf54 | `Part1` | no-e5-geometry | no | shaded short cylinder (disc) |
| b00e31c89c8b | `Cube` | no-e5-geometry | no | shaded rectangular plate |
| bad44bdf52f5 | `PalmDown5motors2` | no-e5-geometry | yes | solid black silhouette of a hand |
| cab3b6f2e49a | `CAAMaiUdfForMfgHoleInstance` | no-e5-geometry | no | shaded block with a counterbored hole (both previews) |
| e2e24efd2331 | `CAAMaiUdfForMfgHoleTemplate` | no-e5-geometry | no | shaded block with a counterbored hole |
<!-- dyn-837:result-tables:end -->


Text of the leads (for the owner; not filed):

1. The 6 parts new against dyn-822 were saved with a visible shaded body
   or surface: `3b9452edecb4`, `989d0dbbdf54`, `b00e31c89c8b`,
   `cab3b6f2e49a`, `e2e24efd2331` (`no-e5-geometry`, owner #813) and
   `4f0dcd4a52d2` (`e5-candidate-no-link`, owner #819). The geometry existed when
   CATIA wrote the preview; an empty mesh for them is a decoder gap unless
   the body was hidden or deleted after the preview was taken.
2. `cab3b6f2e49a` and `e2e24efd2331` (the `CAAMaiUdfForMfgHole*` pair)
   show the same counterbored block: a small, matched pair to start from.
3. The 11 `blank` and 14 `reference-only` previews give no visual support
   for geometry; they do not prove the part is empty either.

## What this does NOT show

* A preview is a snapshot of the window when the file was last saved: it
  can show a body that was later hidden, or omit one outside the view. It
  is evidence that geometry was visible once, not a mesh to compare with.
* 130x110 pixels hide small features; one reader judged the 69 previews
  of the 68 parts, and `wireframe` vs `reference-only` is a judgement call
  on tiny glyphs (e.g. `d3f026591b43`).
* Only PNG, JPEG and BMP signatures were searched; compressed, other-format
  or split image streams are not seen.
* No geometry decode, no `src/` change, no metric moves; the local corpus misses 7
  Dev products and does not replace the owner's fitness run (ADR-0003).

## Reopen criterion (ADR-0008)

A decoder change that exports a non-empty mesh for any of the 9 `shaded`
parts reopens the per-part rows (their verdict then becomes a check of the
mesh against the preview). An image format other than JFIF found in a Dev
file reopens the format count.

## Sources

- `docs/evidence/data/dyn-837-embedded-images.csv` (generated): one row
  per image: sha256, image type, offset, size, dimensions, `fg_fraction`
- `docs/evidence/data/dyn-837-scanned-files.csv` (generated): one row per
  Dev manifest row with signature hits and image count
- `docs/evidence/data/dyn-837-empty-mesh-previews.csv` (generated, plus the
  manual `preview_shows`/`description`)
- `docs/evidence/data/dyn-810-p50-negative-map.csv`,
  `docs/evidence/data/dyn-822-render-check.csv` (inputs)
- `docs/evidence/2026-11-07-container-payload-layout.md` (first sighting of
  JPEG previews in product regions)
- `scripts/triage/build_dyn837_embedded_previews.py`
- `docs/adr/0008-honest-negative-evidence-policy.md`
- Issue #925
