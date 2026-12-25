"""Name the faces and wires that OCCT refuses in a STEP file (#1281).

The validator says that a solid is not valid.  This says where, one JSON line
for each file: every bad face with its surface, its box and the first check
that fails, and every solid with its volume.  It changes nothing.

Run it with the Python that has OCP::

    python scripts/triage/diag_stored_solid_faces.py OUT.jsonl A.stp B.stp ...
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def _items(shape, kind):
    from OCP.TopExp import TopExp_Explorer

    walk = TopExp_Explorer(shape, kind)
    while walk.More():
        yield walk.Current()
        walk.Next()


def _name(status) -> str:
    return getattr(status, "name", str(status)).replace("BRepCheck_", "")


def _face(face, number: int) -> dict:
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepCheck import BRepCheck_Edge, BRepCheck_Face, BRepCheck_Wire
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE
    from OCP.TopoDS import TopoDS

    box = Bnd_Box()
    BRepBndLib.Add_s(face, box)
    row = {
        "face": number,
        "surface": _name(BRepAdaptor_Surface(face).GetType()),
        "box": [round(getattr(c, a)(), 4) for c in (box.CornerMin(), box.CornerMax()) for a in "XYZ"],
        "tolerance": BRep_Tool.Tolerance_s(face),
        "wires": [],
    }
    check = BRepCheck_Face(face)
    for label in ("IntersectWires", "ClassifyWires", "OrientationOfWires"):
        try:
            row[label] = _name(getattr(check, label)())
        except Exception as error:  # noqa: BLE001 - a report, not a gate
            row[label] = f"error {error}"
    for shape in _items(face, TopAbs_WIRE):
        wire = TopoDS.Wire(shape)
        check = BRepCheck_Wire(wire)
        found = {"edges": 0}
        for label, call in (
            ("closed", lambda: check.Closed()),
            ("closed_2d", lambda: check.Closed2d(face)),
            ("orientation", lambda: check.Orientation(face)),
        ):
            try:
                found[label] = _name(call())
            except Exception as error:  # noqa: BLE001
                found[label] = f"error {error}"
        try:
            from OCP.TopoDS import TopoDS_Edge

            first, second = TopoDS_Edge(), TopoDS_Edge()
            found["self_intersect"] = _name(check.SelfIntersect(face, first, second))
        except Exception as error:  # noqa: BLE001
            found["self_intersect"] = f"error {error}"
        worst = 0.0
        for shape_edge in _items(wire, TopAbs_EDGE):
            edge = TopoDS.Edge(shape_edge)
            found["edges"] += 1
            worst = max(worst, BRep_Tool.Tolerance_s(edge))
            try:
                BRepCheck_Edge(edge)
            except Exception:  # noqa: BLE001
                found["bad_edge"] = found["edges"]
        found["edge_tolerance"] = worst
        row["wires"].append(found)
    return row


def diagnose(path: Path) -> dict:
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.STEPControl import STEPControl_Reader
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopoDS import TopoDS

    reader = STEPControl_Reader()
    reader.ReadFile(str(path))
    reader.TransferRoots()
    row = {"id": path.stem, "solids": [], "bad_faces": [], "bad_shells": 0}
    number = 0
    for solid in _items(reader.OneShape(), TopAbs_SOLID):
        mass = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, mass)
        bad = 0
        for face in _items(solid, TopAbs_FACE):
            number += 1
            if not BRepCheck_Analyzer(face).IsValid():
                bad += 1
                if len(row["bad_faces"]) < 30:
                    row["bad_faces"].append(_face(TopoDS.Face(face), number))
        for shell in _items(solid, TopAbs_SHELL):
            row["bad_shells"] += not BRepCheck_Analyzer(shell).IsValid()
        row["solids"].append(
            {
                "volume": mass.Mass(),
                "valid": BRepCheck_Analyzer(solid).IsValid(),
                "bad_faces": bad,
            }
        )
    return row


def main(argv: list[str]) -> int:
    with open(argv[0], "w", encoding="utf-8") as out:
        for name in argv[1:]:
            try:
                row = diagnose(Path(name))
            except Exception as error:  # noqa: BLE001 - the next file goes on
                row = {"id": Path(name).stem, "error": f"{type(error).__name__}: {error}"}
            out.write(json.dumps(row) + "\n")
            out.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
