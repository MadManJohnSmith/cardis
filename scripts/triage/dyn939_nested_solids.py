#!/usr/bin/env python3
"""Exact parts of dyn-939 with a solid inside another solid (#1309, #1204).

The scan and the check are the ones of ``dyn890_nested_solids.py``, on the
parts of dyn-939.
"""

from __future__ import annotations

import dyn890_nested_solids as base

base.PARTS = base.DATA / "dyn939-dev-parts.csv"
base.OUT = base.DATA / "dyn939-nested-solids.csv"

if __name__ == "__main__":
    raise SystemExit(base.main())
