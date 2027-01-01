"""Public base exception class for CARDIS domain errors."""

from __future__ import annotations


class CatpartError(Exception):
    """Base class for all public domain exceptions raised by :mod:`catpart`.

    Subclasses include :class:`catpart.ExportError`,
    :class:`catpart.DescribeError`, :class:`catpart.AssemblyGraphError`, and
    :class:`catpart.NotACatiaContainerError` (which also inherits from
    :class:`ValueError` for backward compatibility).
    """
