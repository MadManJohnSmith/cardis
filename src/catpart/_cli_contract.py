"""Shared CLI contract helpers for CARDIS console scripts and module CLIs.

Centralizes:
- standard :class:`argparse.ArgumentParser` construction with dynamic
  ``cardis-*`` / ``catpart-*`` program names (:func:`catpart._prog.prog_name`)
  and ``--version`` sourced from package metadata;
- CATIA V5 input file validation (readability, 32-byte minimum header size,
  and ``V5_CFV2`` container magic);
- resolved same-path overwrite detection (matching ``output-is-input`` in
  :mod:`catpart.rewrite`);
- mode-aligned stderr error formatting (single JSON line in JSON modes,
  ``{prog}: error: {detail}`` in plain-text modes).
"""

from __future__ import annotations

import argparse
import errno
import functools
import importlib.metadata
import json
import os
import sys
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import TextIO

from catpart._prog import prog_name
from catpart.containers import KIND_PART, SCAN_WINDOW, detect_kind, parse_container_table
from catpart.header import HEADER_SIZE, HeaderInfo, parse_header

CATIA_MAGIC = "V5_CFV2"

ERROR_UNREADABLE = "unreadable-file"
ERROR_TRUNCATED_HEADER = "truncated-header"
ERROR_NOT_CATIA = "not-a-catia-container"
ERROR_SAME_PATH = "output-is-input"
ERROR_UNSUPPORTED_PART = "unsupported-part-file"

_UNSET = object()


class InputValidationError(ValueError):
    """Classified input-file validation failure (unreadable, truncated, non-CATIA)."""

    def __init__(self, error_class: str, detail: str) -> None:
        super().__init__(detail)
        self.error_class = error_class
        self.detail = detail


_WINDOWS = os.name == "nt"


def _is_windows_closed_pipe(exc: OSError) -> bool:
    """Windows reports a write to a closed pipe as EINVAL instead of EPIPE.

    A failed stream write names no file, so an EINVAL from opening a bad path
    stays an ordinary error.
    """
    return _WINDOWS and exc.errno == errno.EINVAL and exc.filename is None


#: errnos that only a write can raise: the disk or quota behind stdout is full.
_OUTPUT_FULL = (errno.ENOSPC, errno.EDQUOT)


def _discard_stdout() -> None:
    """Point stdout at the null device so the shutdown flush stays silent."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError):
        pass  # a replaced stdout has no file descriptor


def quiet_broken_pipe(
    main: Callable[..., int], *, json_errors: bool = False
) -> Callable[..., int]:
    """Exit 1 without a traceback when stdout cannot be written.

    ``cardis inspect part.CATPart | head`` closes the pipe early.  Stdout is
    then pointed at the null device so the flush at interpreter shutdown
    stays silent too.  A full disk behind stdout (``> out.json``) also exits 1,
    with one error line: JSON when ``json_errors`` is set.
    """

    @functools.wraps(main)
    def wrapper(*args, **kwargs) -> int:
        try:
            try:
                code = main(*args, **kwargs)
            except SystemExit:
                sys.stdout.flush()  # --help and usage errors leave through here
                raise
            sys.stdout.flush()  # a short output fails here, not in main
            return code
        except OSError as exc:
            # A long output fails inside main, a short one at the flush.
            if not (isinstance(exc, BrokenPipeError) or _is_windows_closed_pipe(exc)):
                if exc.errno not in _OUTPUT_FULL or exc.filename is not None:
                    raise
                emit_error(
                    "cardis",
                    f"cannot write standard output: {exc}",
                    error_class="io-error",
                    json_mode=json_errors,
                )
            _discard_stdout()
            return 1

    return wrapper


quiet_broken_pipe_json = functools.partial(quiet_broken_pipe, json_errors=True)


def package_version() -> str:
    """Return the installed ``cardis`` version, falling back to ``pyproject.toml``."""
    try:
        return importlib.metadata.version("cardis")
    except importlib.metadata.PackageNotFoundError:
        pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
            return str(data["project"]["version"])
        except (OSError, KeyError, ValueError):
            return "0.0.0+unknown"


def build_parser(
    default_prog: str, *, description: str, prog: str | None = None
) -> argparse.ArgumentParser:
    """Build a standard CARDIS CLI parser with dynamic ``prog`` and ``--version``."""
    resolved_prog = (
        prog
        if prog is not None
        else (prog_name(default_prog) if default_prog.startswith("catpart-") else default_prog)
    )
    parser = argparse.ArgumentParser(prog=resolved_prog, description=description)
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {package_version()}",
    )
    return parser


def validate_catia_file(path: Path | os.PathLike[str] | str) -> HeaderInfo:
    """Validate that ``path`` is readable and starts with a 32-byte ``V5_CFV2`` header.

    Raises :class:`InputValidationError` with ``error_class`` in
    ``{"unreadable-file", "truncated-header", "not-a-catia-container"}``.
    """
    target = Path(path)
    try:
        with open(target, "rb") as fh:
            head = fh.read(HEADER_SIZE)
    except OSError as exc:
        raise InputValidationError(ERROR_UNREADABLE, f"{target}: {exc}") from exc
    if len(head) < HEADER_SIZE:
        raise InputValidationError(
            ERROR_TRUNCATED_HEADER,
            f"not a CATIA V5 container: header needs {HEADER_SIZE} bytes, got {len(head)}",
        )
    info = parse_header(head)
    if info.magic != CATIA_MAGIC:
        raise InputValidationError(
            ERROR_NOT_CATIA,
            f"magic {info.magic!r} != {CATIA_MAGIC!r} (the CATIA V5 outer header)",
        )
    return info


def is_catpart_file(path: Path | os.PathLike[str] | str) -> bool:
    """Return True if ``path`` is a CATIA V5 ``.CATPart`` file.

    Checks both the ``.catpart`` suffix (case-insensitive) and the container
    table within :data:`catpart.containers.SCAN_WINDOW` bytes. Files whose
    container table is empty (``KIND_UNKNOWN``) and whose suffix is not
    ``.catpart`` return ``False`` so minimal synthetic ``.CATProduct`` fixtures
    continue to be accepted.
    """
    target = Path(path)
    if target.suffix.lower() == ".catpart":
        return True
    try:
        with open(target, "rb") as fh:
            head = fh.read(SCAN_WINDOW)
    except OSError:
        return False
    records = parse_container_table(head)
    return detect_kind(records) == KIND_PART


def is_same_path(
    source: Path | os.PathLike[str] | str,
    output: Path | os.PathLike[str] | str,
) -> bool:
    """Return True if ``output`` resolves to the existing ``source`` file."""
    src = Path(source)
    out = Path(output)
    if not src.exists():
        return False
    try:
        if out.exists() and os.path.samefile(src, out):
            return True
    except OSError:
        pass
    try:
        return src.resolve() == out.resolve()
    except OSError:
        return False


def emit_error(
    prog: str,
    detail: str,
    *,
    error_class: str | None = None,
    json_mode: bool = False,
    structure: str | None | object = _UNSET,
    stream: TextIO | None = None,
) -> None:
    """Write a standardized error line to stderr (or ``stream``).

    In ``json_mode``, emits one JSON line containing ``error_class`` and
    ``detail`` (plus ``structure`` when provided, e.g. for ``cardis-rewrite``).
    In plain-text mode, emits ``{prog}: error: {detail}``.
    """
    target = sys.stderr if stream is None else stream
    if json_mode:
        payload: dict[str, object] = {
            "error_class": error_class or "error",
        }
        if structure is not _UNSET:
            payload["structure"] = structure
        payload["detail"] = detail
        json.dump(payload, target)
        target.write("\n")
    else:
        target.write(f"{prog}: error: {detail}\n")
