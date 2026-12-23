---
sources:
  - docs/evidence/data/n805-step-requests.csv
---

# N-805: nine STEP files asked of the authors of public parts (2026-12-23)

Issue #928, child of #923. It records where the answers arrive, so that a later
session finds them.

## Result

The owner approved three messages, and they were published on 2026-12-22 as
issues in the repositories of the authors. Each one asks for the STEP export of
three parts that the exact STEP writer refused that day.

| Repository | Request | Parts |
|---|---|---|
| Apoloo13/ASE_III | https://github.com/Apoloo13/ASE_III/issues/1 | `4184a863298c` `49d43a336870` `53d96aad3d19` |
| hssnadr/HTBX_01Ressources | https://github.com/hssnadr/HTBX_01Ressources/issues/1 | `f9afcdf70d58` `38e7359df7a8` `aa84a202df09` |
| povdoigt/SP-02 | https://github.com/povdoigt/SP-02/issues/9 | `0ece01cfa77e` `3fc4306983ff` `2f1a6c001d9e` |

[`n805-step-requests.csv`](data/n805-step-requests.csv) has the path of each part.
The exact text of the messages is in #928.

## What this does NOT show

- Any answer. None had arrived when this note was written.
- A licence. HTBX_01Ressources and SP-02 have not said that a STEP file of theirs may be
  published here. The messages promise that it is used only to compare.

## If a file arrives

Only the owner answers the authors. The file stays out of this repository, like the
rest of the corpus. The comparison is a new issue: face by face, with the oracle
tools of #83.
