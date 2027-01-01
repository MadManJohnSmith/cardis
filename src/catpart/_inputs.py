"""Shared single-file input normalization and zero-copy mmap loading.

Centralizes input handling for top-level :mod:`catpart` entry points so every
single-file function accepts ``str``, ``os.PathLike[str]``, and bytes-like
buffers (``bytes``, ``bytearray``, ``memoryview``) uniformly:

- Disk paths are coerced via :class:`pathlib.Path` and memory-mapped read-only
  so large CATIA files (up to 375 MB) never have to be copied into RAM.
- 0-byte disk files are detected via ``fstat`` before calling
  :func:`mmap.mmap`, returning ``b""`` instead of leaking raw
  ``ValueError: cannot mmap an empty file``.
- Bytes-like buffers are used in memory (``bytes`` without copying).
"""

from __future__ import annotations

import dataclasses
import mmap
import os
from collections.abc import Callable
from pathlib import Path

InputSource = str | os.PathLike[str] | bytes | bytearray | memoryview


@dataclasses.dataclass
class LoadedInput:
    """Opened input buffer with deterministic resource cleanup."""

    data: bytes | mmap.mmap
    path: Path | None
    size: int
    _closer: Callable[[], None] | None = None

    def close(self) -> None:
        if self._closer is not None:
            closer = self._closer
            self._closer = None
            closer()

    def __enter__(self) -> LoadedInput:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def open_input(path_or_bytes: InputSource) -> LoadedInput:
    """Open a filesystem path (zero-copy ``mmap``) or wrap a bytes-like buffer.

    Returns a :class:`LoadedInput` context manager. Raises :class:`OSError`
    for unreadable or missing filesystem paths, and :class:`TypeError` for
    unsupported input types.
    """
    if isinstance(path_or_bytes, bytes):
        return LoadedInput(data=path_or_bytes, path=None, size=len(path_or_bytes))
    if isinstance(path_or_bytes, (bytearray, memoryview)):
        raw = bytes(path_or_bytes)
        return LoadedInput(data=raw, path=None, size=len(raw))
    path = Path(path_or_bytes)
    fh = open(path, "rb")
    try:
        size = os.fstat(fh.fileno()).st_size
        if size == 0:
            fh.close()
            return LoadedInput(data=b"", path=path, size=0)
        mm = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except BaseException:
        fh.close()
        raise
    fh.close()
    return LoadedInput(data=mm, path=path, size=size, _closer=mm.close)
