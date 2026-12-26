"""Shared CLI error reporting, exit codes, and CATIA V5 header validation.

All CARDIS console scripts (``cardis-*`` and their ``catpart-*`` aliases, plus
``python -m catpart.assembly``) route stderr error reporting through this module
so exit codes, error classes, invoked program names, and ``--debug``
diagnostics stay uniform across commands.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TextIO

from catpart.header import HEADER_SIZE, HeaderInfo, NotACatiaContainerError, parse_header

# Canonical process exit codes shared across all CLI commands.
EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2

# Canonical kebab-case error classes.
ERROR_UNREADABLE_FILE = "unreadable-file"
ERROR_NOT_CATIA = "not-a-catia-container"
ERROR_IO = "io-error"
ERROR_MISSING_GEOMETRY_STORE = "missing-geometry-store"
ERROR_EMPTY_GEOMETRY_STORE = "empty-geometry-store"
ERROR_UNDECODED_VARIANT = "undecoded-variant"
ERROR_MALFORMED_HEADER = "malformed-header"
ERROR_TRUNCATED_HEADER = "truncated-header"
ERROR_MALFORMED_STORE_HEADER = "malformed-store-header"
ERROR_MALFORMED_POOL_GROUP = "malformed-pool-group"
ERROR_MALFORMED_POOL_VERTEX = "malformed-pool-vertex"
ERROR_NO_EVALUABLE_SURFACE = "no-evaluable-surface"
ERROR_UNTRIANGULABLE_GRID = "untriangulable-grid"
ERROR_UNCOVERED = "uncovered-bytes"
ERROR_MISMATCH = "round-trip-mismatch"
ERROR_SAME_PATH = "output-is-input"
ERROR_HEADER_RANGE = "header-out-of-range"
ERROR_OVERLAP = "overlapping-structures"
ERROR_TABLE_DRIFT = "table-scan-drift"
ERROR_FITNESS = "fitness-error"
ERROR_ASSEMBLY = "assembly-error"
ERROR_INTERNAL = "internal-error"

#: Expected outer container magic of CATIA V5 .CATPart/.CATProduct files.
CATIA_V5_MAGIC = "V5_CFV2"

#: Plain-language default detail for ``missing-geometry-store`` CLI errors.
MISSING_GEOMETRY_STORE_DETAIL = (
    "no supported geometry store was found in this file; "
    "check the file with cardis-inspect or cardis-describe"
)


class CatiaHeaderValidationError(NotACatiaContainerError):
    """Raised by shared ``V5_CFV2`` header validation on non-CATIA inputs.

    Subclasses :class:`~catpart.header.NotACatiaContainerError` (a
    :class:`ValueError`) and optionally carries ``debug_detail`` for
    ``--debug`` CLI diagnostics.
    """

    def __init__(self, detail: str, *, debug_detail: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.debug_detail = debug_detail


def validate_catia_bytes(
    data: bytes | bytearray | memoryview,
    *,
    path: Path | str | None = None,
) -> HeaderInfo:
    """Validate that ``data`` begins with a 32-byte ``V5_CFV2`` header.

    Returns the parsed :class:`~catpart.header.HeaderInfo` on success.
    Raises :class:`CatiaHeaderValidationError` when fewer than
    :data:`~catpart.header.HEADER_SIZE` bytes are present or the outer
    magic is not ``V5_CFV2``.
    """
    del path  # reserved for callers; messages stay path-free for determinism
    if len(data) < HEADER_SIZE:
        raise CatiaHeaderValidationError(
            f"not a CATIA V5 container: header needs {HEADER_SIZE} bytes, got {len(data)}",
            debug_detail=f"file length {len(data)} < {HEADER_SIZE} required for V5_CFV2 header",
        )
    info = parse_header(bytes(data[:HEADER_SIZE]))
    if info.magic != CATIA_V5_MAGIC:
        raise CatiaHeaderValidationError(
            "not a CATIA V5 container: file does not start with a valid CATIA V5 header",
            debug_detail=f"expected outer magic {CATIA_V5_MAGIC!r}, got {info.magic!r}",
        )
    return info


def validate_catia_file(path: Path) -> HeaderInfo:
    """Open ``path`` and validate its 32-byte ``V5_CFV2`` outer header.

    Lets :class:`OSError` propagate for missing or unreadable paths and
    raises :class:`CatiaHeaderValidationError` for non-CATIA files.
    """
    with open(path, "rb") as fh:
        head = fh.read(HEADER_SIZE)
    return validate_catia_bytes(head, path=path)


def emit_error(
    prog: str,
    error_class: str,
    detail: str,
    *,
    json_output: bool = False,
    structure: str | None = None,
    debug: bool = False,
    debug_detail: str | None = None,
    stream: TextIO | None = None,
) -> int:
    """Write a formatted CLI error to ``stream`` (default ``sys.stderr``).

    Supports two consistent formats:

    - Plain text (``json_output=False``):
      ``<prog>: error: <message>``
    - Normalized JSON (``json_output=True``):
      ``{"error_class", "detail", "prog"}`` plus optional ``"structure"``
      when relevant and optional ``"debug"`` when ``debug=True``.

    Always returns :data:`EXIT_FAILURE` (``1``).
    """
    out = sys.stderr if stream is None else stream
    message = detail
    if debug and debug_detail:
        message = f"{detail} [debug: {debug_detail}]"

    if json_output:
        payload: dict[str, object] = {
            "error_class": error_class,
            "detail": message,
            "prog": prog,
        }
        if structure is not None:
            payload["structure"] = structure
        if debug and debug_detail:
            payload["debug"] = debug_detail
        json.dump(payload, out)
        out.write("\n")
    else:
        if error_class == ERROR_NOT_CATIA and error_class not in message:
            out.write(f"{prog}: error: {error_class}: {message}\n")
        else:
            out.write(f"{prog}: error: {message}\n")
    return EXIT_FAILURE
