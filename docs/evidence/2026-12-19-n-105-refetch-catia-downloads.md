---
sources:
  - docs/evidence/data/n-105-refetch-catia-downloads.csv
---
# N-105: Re-fetch the 3 HTML/text CATIA downloads

Issue #804. Plan ID N-105. Fetch date 2026-12-19; re-checked 2026-12-21.

## Scope

Six Dev rows of the manifest do not start with the `V5_CFV2\0` container magic
(`magic_ok = no`, dyn-142). Three are stubs of 11 to 40 bytes. These are the
other three, whose stored content is text or HTML and could have been a failed
download:

1. `521f08e35ad8…` — `fpb_assy_v3.CATPart` (AmedeoPelliccia/Robbbo-T_OLD)
2. `8046a0591520…` — `fpb_assy_v3.CATProduct` (AmedeoPelliccia/Robbbo-T_OLD)
3. `bafb33e5c3b0…` — `CATIA/CATIA_vol/test_tolerence.CATPart` (povdoigt/SP-02)

## Method

`scripts/triage/check_n105_catia_downloads.py` reads the three rows of
`docs/evidence/data/n-105-refetch-catia-downloads.csv`:

- `--scan --corpus-root DIR` re-hashes the local corpus copies (size,
  sha256, first 8 bytes) and checks them against
  `manifests/corpus-manifest.csv`;
- `--fetch` downloads each `source_url` again (the bytes are never written
  to disk), records size and sha256, and classifies the new bytes: CATIA
  binary, Git LFS pointer, changed, or the same non-CATIA document;
- `--check` validates the committed CSV against the manifest without
  corpus or network access.

```sh
.venv/bin/python scripts/triage/check_n105_catia_downloads.py \
    --scan --corpus-root /home/alan/dev/catpart-corpus --fetch
.venv/bin/python scripts/triage/check_n105_catia_downloads.py --check
```

## Result

| sha256 (prefix) | size | first 8 bytes | LFS pointer? | sha256 matches manifest? | conclusion |
|---|---|---|---|---|---|
| 521f08e35ad8 | 528 | `# CATIA ` | no | yes | upstream is not a CATIA file (text comment header) |
| 8046a0591520 | 464 | `# CATIA ` | no | yes | upstream is not a CATIA file (text comment header) |
| bafb33e5c3b0 | 224643 | `\n\n\n\n\n\n<!` | no | yes | upstream is not a CATIA file (HTML page) |

The 2026-12-21 re-download returned the same bytes as the 2026-12-19 fetch:
all three sha256 values still equal their manifest rows and none starts with
the `V5_CFV2` magic. No real `V5_CFV2` binary was found at any of the three
source URLs; the upstream bytes are text comments and an HTML document
respectively. No manifest row is added and no new sha256 is introduced
(ADR-0005): the three files remain honest non-CATIA exceptions
(`magic_ok = no`).

## What this does NOT show

- It does not search the upstream repositories for a differently named real
  binary; it checks the exact `source_url` of each manifest row.
- It does not decode or repair the three files; they stay outside the Dev
  denominator as non-CATIA documents.
- Held-out v2 was not touched (ADR-0005).

## Reopen criterion (ADR-0008)

Reopen if any of the three source URLs starts serving bytes with the
`V5_CFV2` magic (a real binary appears upstream): then open a separate
owner issue to add it as a new manifest row with its new sha256. A changed
manifest row or a changed upstream sha256 also sends this back for a fresh
fetch.

## Artifacts

- `docs/evidence/data/n-105-refetch-catia-downloads.csv`
- `scripts/triage/check_n105_catia_downloads.py` (`--scan` / `--fetch` / `--check`)
