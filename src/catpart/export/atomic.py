"""Atomic file output that keeps ordinary file permissions."""

from __future__ import annotations

import os
import secrets
import stat
from collections.abc import Callable
from pathlib import Path
from typing import BinaryIO


def write_atomically(out_path: Path | str, write: Callable[[BinaryIO], object]) -> None:
    """Call ``write`` on a same-directory temp file, then rename it to ``out_path``.

    A new file gets the mode a plain ``open`` would give it (``0o666`` minus
    the umask); an existing file keeps its mode. A target that is not a
    regular file (a pipe, ``/dev/null``) is written to directly.
    """
    target = Path(out_path)
    try:
        previous = target.stat()
    except OSError:
        previous = None
    if previous is not None and not stat.S_ISREG(previous.st_mode):
        with open(target, "wb") as fh:
            write(fh)
        return
    # Not ``tempfile``: it creates 0600 files, and reading the umask to undo
    # that is not thread safe. ``open`` applies the umask itself.
    tmp = target.parent / f".{target.name}.{secrets.token_hex(8)}.tmp"
    created = False
    try:
        with open(tmp, "xb") as fh:
            created = True
            write(fh)
        if previous is not None:
            os.chmod(tmp, stat.S_IMODE(previous.st_mode))
        os.replace(tmp, target)
        created = False
    finally:
        if created:
            try:
                os.unlink(tmp)
            except OSError:
                pass
