"""Per-file version detection via the embedded release markers.

Two corpus-observed laws, in fixed order:

1. The CNEXTINFOS marker line (docs/evidence/2026-11-07-container-triage.md,
   "Per-file version marker"). The marker is plaintext near the
   container-name table (~0xb00-0xde0 in the Phase 1 deep sample), of
   the documented form::

       NOTHING-CNEXTINFOS-UpdateVersion-StreamBlock-SafeEarlyBlock-StrongEarly&V5RxxSPxHFx built ...

   The release token (``V5RxxSPxxHFxx``, e.g. ``V5R19SP0HF0``) is the
   detected version. The evidence note records naive ``V5 Rxx`` patterns
   as a negative result: only this CNEXTINFOS-anchored form is a marker,
   so a release token counts only when ``CNEXTINFOS`` occurs within the
   128 bytes preceding it (the documented line carries it 64 bytes
   back). Corpus check (1818 magic_ok files, Phase 1 evidence): the
   anchored rule returns the same file, window and token as the
   unanchored scan that produced the evidence counts, with 0
   differences.

2. The pre-R15 law (docs/evidence/2026-11-29-phase4-fidelity-and-laws.md
   §5, audit debt #7). The marked-unknown Dev parts carry NO CNEXTINFOS
   occurrence in their 64 KB head (0 of the token-bearing files), yet
   their release token survives in two anchored string forms, both
   length-prefixed property/identifier values:

   - the property-value form ``CATIAV5Rnn`` (the ``MinimalVersionToRead``/
     ``LastSaveVersion`` property values, e.g.
     ``MinimalVersionToRead\\x0e\\x00\\x00\\x00\\x0a\\x00\\x00\\x00CATIAV5R11``);
   - the build-tag form ``V5Rnn-<tag>`` (``V5R10-TYCX``,
     ``  V5R12-HCN:052003`` with the tag's leading spaces,
     ``V5R8-Dassault Systemes 2001-``).

   A bare ``V5Rnn`` token is still NOT a version: identifiers can embed
   one (``MfgBatchV5R11_...``, the committed negative fixture). The
   pre-R15 forms fire only after both CNEXTINFOS windows fail, over the
   same 8 KB -> 64 KB window hierarchy, leftmost anchored token wins —
   so every already-detected file keeps its marker version unchanged
   (measured: 1480/1480 detected manifest rows identical,
   scripts/triage/prer15_version_census.py). The returned token carries
   no SP/HF suffix: the pre-R15 strings never carry one.

What this detector does NOT discriminate: which property a token
belongs to (``MinimalVersionToRead`` vs ``LastSaveVersion`` — in two
corpus files a ``V5R15-`` build tag precedes a ``CATIAV5R14`` value and
the leftmost token decides), and no length prefix is decoded: the anchor
is the string form itself. ``\\d{1,2}`` bounds the release number so an
identifier cannot inflate it.
"""

from __future__ import annotations

import mmap
import re
from typing import Literal

UNKNOWN = "unknown"

PRIMARY_WINDOW = 8192
FALLBACK_WINDOW = 65536

#: Prefix bytes of the documented marker line (CNEXTINFOS start to the
#: release token start): "CNEXTINFOS-UpdateVersion-StreamBlock-"
#: "SafeEarlyBlock-StrongEarly&" is 64 bytes; 128 leaves headroom for
#: line-form variation while still anchoring the token to the line.
_ANCHOR = b"CNEXTINFOS"
_ANCHOR_SPAN = 128

_VERSION_RE = re.compile(rb"V5R(\d{2})SP(\d+)HF(\d+)")

#: Pre-R15 anchored forms (see module docstring): the property-value
#: token is written ``CATIAV5Rnn``, the build tag is ``V5Rnn-<tag>``.
#: The release number is bounded to 1-2 digits (observed R8-R14).
_PRER15_PROPERTY_RE = re.compile(rb"CATIAV5R(\d{1,2})")
_PRER15_BUILDTAG_RE = re.compile(rb"V5R(\d{1,2})-")

Window = Literal["8k", "64k", "unknown"]


def detect_version(data: mmap.mmap | bytes) -> str:
    """Return the release marker in ``data``, or :data:`UNKNOWN`.

    ``data`` is any bytes-like buffer supporting slicing (``bytes`` or a
    read-only :class:`mmap.mmap`): the CNEXTINFOS marker law first over
    the primary 8 KB window, then the 64 KB fallback window; the pre-R15
    law over the same windows only when no marker exists. The first
    anchored token of the winning law wins (the marker line repeats
    across saves; the evidence distribution is the leftmost token,
    header_scan.py rule).
    """
    return detect_version_with_window(data)[0]


def detect_version_with_window(data: mmap.mmap | bytes) -> tuple[str, Window]:
    """:func:`detect_version` plus the window that produced it.

    Returns ``(version, window)`` with ``window`` in ``{"8k", "64k",
    "unknown"}`` — the bucket split behind the evidence counts (1402 in
    8 KB, +78 in the 64 KB fallback, 338 unknown). The manifest-backfill
    script reports this split. A token straddling the 8 KB boundary is
    missed by the truncated primary window and recovered by the
    fallback, matching the scan's counting rule. The marker law is
    checked across both windows before the pre-R15 law starts, so a
    marker anywhere in the 64 KB head always wins over a pre-R15 token.
    """
    for name, window in (("8k", PRIMARY_WINDOW), ("64k", FALLBACK_WINDOW)):
        view = data[:window]
        for match in _VERSION_RE.finditer(view):
            head_start = max(0, match.start() - _ANCHOR_SPAN)
            if _ANCHOR in view[head_start : match.start()]:
                return match.group(0).decode("ascii"), name
    # Pre-R15 forms: no CNEXTINFOS anywhere in the head; the release
    # token survives in the anchored string forms, same window
    # hierarchy, leftmost anchored token wins.
    for name, window in (("8k", PRIMARY_WINDOW), ("64k", FALLBACK_WINDOW)):
        for _, release in prer15_candidates(data[:window]):
            return f"V5R{release}", name
    return UNKNOWN, "unknown"


def prer15_candidates(view: mmap.mmap | bytes) -> list[tuple[int, int]]:
    """Ordered ``(token start, release)`` pre-R15 candidates in ``view``.

    Both anchored forms are collected and sorted by token start (the
    property form's token starts 5 bytes past the ``CATIA`` prefix), so
    the caller applies the same leftmost-token rule as the marker scan.
    A ``CATIAV5R13-`` string yields the same token from both forms at
    the same start — one candidate, same release.
    """
    cands = [
        (m.start() + len(b"CATIA"), int(m.group(1)))
        for m in _PRER15_PROPERTY_RE.finditer(view)
    ]
    cands += [(m.start(), int(m.group(1))) for m in _PRER15_BUILDTAG_RE.finditer(view)]
    cands.sort()
    return cands
