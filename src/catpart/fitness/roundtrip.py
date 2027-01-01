"""The reported, NON-GATING round-trip rate (#891, N-522).

#84 asks how much of the corpus ``catpart-rewrite`` (:mod:`catpart.rewrite`)
gives back byte for byte.  The runner measures it here for every manifest
row on disk, parts and products (the L1 population), and reports it next to
the L1 counters of each split; nothing here is read by the scalars,
``accepted`` or the no-regret rule (ADR-0001).

One file is ``identical`` (output sha256 == input sha256), ``differs`` (the
writer wrote other bytes) or ``refused`` (it wrote nothing: a classified
:class:`~catpart.rewrite.RewriteError` or an unexpected exception,
:data:`ERROR_CRASH`).  A failure carries the writer's own structure (header,
container-table, tail-catalog, trailer-registration, geometry-stream) and
error class.

The rewritten bytes are hashed and dropped (:data:`os.devnull`), so a run
writes nothing on disk.  The rate says how many files the documented spans
cover end to end.  It does not say how much of a file is decoded: a carried
span is copied, not understood.
"""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from catpart import rewrite

IDENTICAL = "identical"
DIFFERS = "differs"
REFUSED = "refused"
UNAVAILABLE = "unavailable"

#: error_class of an exception outside the writer's RewriteError contract.
ERROR_CRASH = "rewrite-crash"
#: Histogram key of a failure that names no structure (a crash, an I/O error).
NO_STRUCTURE = "unclassified"


def _record(
    status: str,
    structure: str | None = None,
    error_class: str | None = None,
    error: str | None = None,
) -> dict:
    return {
        "status": status,
        "structure": structure,
        "error_class": error_class,
        "error": error,
    }


def measure_buffer(data) -> dict:
    """The round-trip record of an already-mapped byte buffer; never raises."""
    try:
        rewrite.rewrite_buffer(data, None)
    except rewrite.RewriteError as exc:
        status = DIFFERS if exc.error_class == rewrite.ERROR_MISMATCH else REFUSED
        return _record(status, exc.structure, exc.error_class, exc.detail)
    except Exception as exc:  # per-file boundary, never aborts the run
        return _record(REFUSED, None, ERROR_CRASH, f"{type(exc).__name__}: {exc}")
    return _record(IDENTICAL)


def io_error(detail: str) -> dict:
    """The record of a file that could not be opened or mapped."""
    return _record(REFUSED, None, rewrite.ERROR_IO, detail)


def measure_file(path: Path) -> dict:
    """The round-trip record of one file; never raises on a bad file."""
    try:
        rewrite.rewrite_file(path, Path(os.devnull))
    except rewrite.RewriteError as exc:
        status = DIFFERS if exc.error_class == rewrite.ERROR_MISMATCH else REFUSED
        return _record(status, exc.structure, exc.error_class, exc.detail)
    except Exception as exc:  # per-file boundary, never aborts the run
        return _record(REFUSED, None, ERROR_CRASH, f"{type(exc).__name__}: {exc}")
    return _record(IDENTICAL)


def unavailable(detail: str) -> dict:
    """The record of a manifest row whose file is not on disk."""
    return _record(UNAVAILABLE, error=detail)


def split_block(records: list[dict]) -> dict:
    """The per-split aggregate: counts, the rate and the failures by structure.

    ``rate`` is ``roundtrip_identical / files``: like L1, the denominator is
    the split's manifest rows, so an unavailable file counts against it
    (``unavailable`` is reported to read the rate over the files on disk).
    """
    status = Counter(record["status"] for record in records)
    failures = [record for record in records if record["status"] in (DIFFERS, REFUSED)]
    return {
        "files": len(records),
        "roundtrip_identical": status[IDENTICAL],
        "differs": status[DIFFERS],
        "refused": status[REFUSED],
        "unavailable": status[UNAVAILABLE],
        "rate": status[IDENTICAL] / len(records) if records else None,
        "failures_by_structure": _histogram(r["structure"] or NO_STRUCTURE for r in failures),
        "error_classes": _histogram(r["error_class"] for r in failures),
    }


def _histogram(keys) -> dict[str, int]:
    return dict(sorted(Counter(keys).items()))
