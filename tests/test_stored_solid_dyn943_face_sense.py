"""The sense of a stored face comes from its shell, not from its own sign (dyn-943).

The store reads the loops of a face the same way whatever the face's own sign,
so that sign turns the edges only.  When it also turned the sense, loop and
sense contradicted each other.  A reader repairs that on a plane or a cylinder,
and writes the rest of the tube on a torus.
"""

from __future__ import annotations

import struct

from catpart.brep import stored_topology as st
from tests.test_stored_solid import HalfBar, faces_of, mesh, refs, write


class BothOwnSigns(HalfBar):
    """The same bar, where every other face has own sense -1.

    ``HalfBar.face`` takes the sign from the number of records, and each face
    adds two, so one record more turns the sign of the faces that follow.
    """

    def face(self, surface: int, steps, outward: int) -> tuple[int, int]:
        self.made = getattr(self, "made", 0) + 1
        if self.made in (2, 4):
            self.add(0xFE, refs())
        return super().face(surface, steps, outward)


def test_one_shell_sign_writes_one_sense_for_both_own_signs() -> None:
    bar = BothOwnSigns()
    topology = st.Topology(bar.records)
    flat = bar.faces[:3]
    own = {
        struct.unpack_from("<h", topology.parts(face, st.FACE)[1])[0]
        for face, _sense in flat
    }
    assert own == {-1, 1}
    bar.faces = [(face, 1) for face, _sense in bar.faces]
    bar.close()

    export = write(bar, mesh())

    assert export.refusal is None, export.refusal
    planes = [sense for name, sense, _l in faces_of(export.step_text) if name == "PLANE"]
    assert len(planes) == 3 and len(set(planes)) == 1
