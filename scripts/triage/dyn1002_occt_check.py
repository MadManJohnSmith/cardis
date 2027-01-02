#!/usr/bin/env python3
"""OCCT BRepAlgoAPI_Check findings of each STEP file in a folder (dyn-1002).

Usage: dyn1002_occt_check.py FOLDER   (files named <sha12>.stp; needs OCP).
Prints one line per file: the name and {(finding, shape types): count}.
"""

from __future__ import annotations

import collections
import sys
from pathlib import Path


def findings(path: Path) -> dict[tuple[str, str], int]:
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Check
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    reader = STEPControl_Reader()
    reader.ReadFile(str(path))
    reader.TransferRoots()
    solids = TopExp_Explorer(reader.OneShape(), TopAbs_SOLID)
    count: collections.Counter[tuple[str, str]] = collections.Counter()
    while solids.More():
        check = BRepAlgoAPI_Check(solids.Current(), True, True)
        if not check.IsValid():
            for result in check.Result():
                shapes = list(result.GetFaultyShapes1()) + list(
                    result.GetFaultyShapes2()
                )
                status = (
                    str(result.GetCheckStatus()).split(".")[-1].replace("BOPAlgo_", "")
                )
                kinds = "+".join(
                    sorted(str(s.ShapeType()).split("_")[-1] for s in shapes)
                )
                count[(status, kinds)] += 1
        solids.Next()
    return dict(count)


if __name__ == "__main__":
    for step in sorted(Path(sys.argv[1]).glob("*.stp")):
        print(step.stem[:12], findings(step), flush=True)
