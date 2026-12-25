#!/usr/bin/env python3
"""Exact parts of dyn-938 with a solid inside another solid (#1295, #1204).

The scan and the check are the ones of ``dyn890_nested_solids.py``, on the
parts of dyn-938.
"""

from __future__ import annotations

import dyn890_nested_solids as base

base.PARTS = base.DATA / "dyn938-dev-parts.csv"
base.OUT = base.DATA / "dyn938-nested-solids.csv"

if __name__ == "__main__":
    raise SystemExit(base.main())
