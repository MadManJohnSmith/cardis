"""The bodies, lumps and shells of the E5 store (dyn-914, #1232).

The store is made byte by byte from the law of the note: a row of cubes, where
neighbours have one wall in common.
"""

from __future__ import annotations

import importlib.util
import struct
from pathlib import Path

import pytest

from catpart.brep import stored_topology as st
from tests.test_e5_surface import e5_part, e5_record

ROOT = Path(__file__).resolve().parents[1]


def _census():
    path = ROOT / "scripts/triage/build_dyn914_lumps.py"
    spec = importlib.util.spec_from_file_location("build_dyn914_lumps", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.census


def number(value: int) -> bytes:
    if value < 0x80:
        return bytes((0x80 + value,))
    raw = value.to_bytes(4, "little")
    mask = sum(1 << k for k in range(4) if raw[k])
    return bytes((mask << 3,)) + bytes(byte for byte in raw if byte)


def refs(*ids: int) -> bytes:
    return number(len(ids)) + b"".join(number(i) for i in ids)


def shorts(*values: int) -> bytes:
    return struct.pack(f"<{len(values)}h", *values)


class Store:
    """Records of a model whose faces are cycles of points."""

    def __init__(self) -> None:
        self.records: dict[int, tuple[int, bytes]] = {}
        self.edges: dict[tuple, int] = {}
        self.faces: dict[frozenset, tuple[int, tuple]] = {}
        # From here on an id takes two bytes, and some have a zero byte.
        self.next_id = 0x1F0

    def add(self, record_class: int, payload: bytes) -> int:
        self.next_id += 1
        self.records[self.next_id] = (record_class, payload)
        return self.next_id

    def edge(self, a, b) -> tuple[int, int]:
        key = (min(a, b), max(a, b))
        if key not in self.edges:
            self.edges[key] = self.add(st.EDGE, refs())
        return self.edges[key], 1 if a < b else -1

    def face(self, cycle) -> tuple[int, int]:
        """The id of a face, and its sense for someone who sees this cycle."""
        key = frozenset(cycle)
        if key in self.faces:
            face_id, seen = self.faces[key]
            step = (seen.index(cycle[1]) - seen.index(cycle[0])) % len(cycle)
            return face_id, 1 if step == 1 else -1
        own = -1 if len(self.faces) % 2 else 1
        ids, senses = [], []
        for a, b in zip(cycle, (*cycle[1:], cycle[0]), strict=True):
            edge_id, sense = self.edge(a, b)
            ids += [1, edge_id]
            senses += [1, -1, sense * own]
        tail = number(len(cycle)) + shorts(1, *senses, 1, -1, 0)
        loop = self.add(st.LOOP, refs(*ids, 2) + tail)
        face_id = self.add(st.FACE, refs(2, loop) + shorts(own))
        self.faces[key] = face_id, tuple(cycle)
        return face_id, 1

    def shell(self, cycles, side: int = 1) -> int:
        faces = [self.face(tuple(cycle)) for cycle in cycles]
        senses = [sense for _face, sense in faces]
        tail = number(len(faces)) + shorts(side, *senses, -1)
        return self.add(st.SHELL, refs(*(face for face, _sense in faces)) + tail)

    def cell(self, *shells: int) -> int:
        return self.add(st.CELL, refs(*shells))

    def lump(self, *cells: int) -> int:
        return self.add(st.LUMP, refs(*cells) + struct.pack("<Ih", len(cells), 3))

    def body(self, *parts: int) -> int:
        return self.add(st.BODY, refs(*parts))

    def part(self) -> bytes:
        return e5_part(
            b"".join(
                e5_record(payload, record_class, record_id)
                for record_id, (record_class, payload) in self.records.items()
            )
        )


def cube(x: float, low: float = 0.0, high: float = 1.0):
    """Six cycles that all turn the same way seen from outside."""
    a, b = low, high
    p = {
        (i, j, k): (x + (a, b)[i], (a, b)[j], (a, b)[k])
        for i in (0, 1)
        for j in (0, 1)
        for k in (0, 1)
    }
    faces = (
        ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)),
        ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1)),
        ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)),
        ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)),
        ((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)),
        ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)),
    )
    return [[p[corner] for corner in face] for face in faces]


def test_a_cube_is_one_body_with_one_lump_and_a_sheet_is_none() -> None:
    store = Store()
    sheet = store.shell(cube(5.0)[:1], side=st.BOTH_SIDES)
    lump = store.lump(store.cell(store.shell(cube(0.0))))
    store.body(sheet)
    body = store.body(lump)

    (found,) = st.read_bodies(store.part())

    assert (found.record_id, found.lump_ids) == (body, (lump,))
    (shell,) = found.lumps[0].cells[0].shells
    assert (shell.side, len(shell.faces), len(shell.edges)) == (1, 6, 12)
    assert all(sorted(uses) == [-1, 1] for uses in shell.edges.values())
    flat = st.read_shell(st.read_records(store.part()), sheet)
    assert flat.side == st.BOTH_SIDES and not flat.closed


def test_two_cells_of_a_lump_share_a_wall_and_two_lumps_do_not() -> None:
    store = Store()
    pair = [store.cell(store.shell(cube(x))) for x in (0.0, 1.0)]
    store.body(store.lump(*pair), store.lump(store.cell(store.shell(cube(9.0)))))

    (body,) = st.read_bodies(store.part())
    first, second = (dict(cell.shells[0].faces) for cell in body.lumps[0].cells)
    (wall,) = set(first) & set(second)
    assert first[wall] == -second[wall]

    counts = _census()(st.read_records(store.part()))
    assert (counts["walls"], counts["walls_opposite"]) == (1, 1)
    assert (counts["lumps_of_more_cells"], counts["lumps_connected"]) == (1, 1)
    assert (counts["bodies_of_more_lumps"], counts["bodies_connected"]) == (1, 0)
    assert counts["edges"] == counts["edges_opposite"] == 36
    assert counts["edges_control"] < 36


def test_the_census_sees_cells_that_do_not_hang_together() -> None:
    store = Store()
    apart = [store.cell(store.shell(cube(x))) for x in (0.0, 5.0)]
    store.lump(*apart)
    counts = _census()(store.records)
    assert (counts["lumps_of_more_cells"], counts["lumps_connected"]) == (1, 0)


def test_a_cavity_is_a_second_shell_of_the_cell() -> None:
    store = Store()
    inside = [face[::-1] for face in cube(0.0, 0.25, 0.75)]
    shells = store.shell(cube(0.0)), store.shell(inside, side=-1)
    lump = store.lump(store.cell(*shells))
    found = st.read_lump(store.records, lump)
    assert [shell.record_id for shell in found.cells[0].shells] == list(shells)


def _broken(kind: str) -> tuple[Store, int]:
    store = Store()
    cycles = cube(0.0)
    if kind == "a face is missing":
        cycles = cycles[:5]
    shell = store.shell(cycles, side=st.BOTH_SIDES if kind == "the shell is a sheet" else 1)
    lump = store.lump(store.cell(shell))
    record_class, payload = store.records[shell]
    if kind == "a face looks the other way":
        at = len(payload) - 4
        flipped = -struct.unpack_from("<h", payload, at)[0]
        payload = payload[:at] + shorts(flipped) + payload[at + 2 :]
        store.records[shell] = record_class, payload
    elif kind == "an edge record is missing":
        del store.records[next(iter(store.edges.values()))]
    elif kind == "the count of the lump is wrong":
        lump_class, body = store.records[lump]
        store.records[lump] = lump_class, body[:-6] + struct.pack("<Ih", 2, 3)
    elif kind == "the shell is cut":
        store.records[shell] = record_class, payload[:-3]
    return store, lump


@pytest.mark.parametrize(
    "kind",
    [
        "a face is missing",
        "a face looks the other way",
        "an edge record is missing",
        "the count of the lump is wrong",
        "the shell is cut",
        "the shell is a sheet",
    ],
)
def test_a_lump_that_breaks_a_law_is_not_read(kind: str) -> None:
    store, lump = _broken(kind)
    assert st.read_lump(store.records, lump) is None
    whole, lump = _broken("nothing")
    assert st.read_lump(whole.records, lump) is not None


@pytest.mark.parametrize("value", [0, 0x7F, 0x80, 0x100, 0x1FF, 0x10000, 0x10001, 0xFFFFFF])
def test_a_compact_number_comes_back(value: int) -> None:
    raw = number(value)
    assert st.compact(raw, 0) == (value, len(raw))
    if len(raw) > 1:
        assert st.compact(raw[:-1], 0) is None


def test_a_class_is_the_whole_number_and_not_its_low_byte() -> None:
    store = Store()
    store.body(store.lump(store.cell(store.shell(cube(0.0)))))
    store.records = {
        record_id: (record_class & 0xFF, payload)
        for record_id, (record_class, payload) in store.records.items()
    }
    assert st.read_bodies(store.part()) == ()


def test_a_repeated_id_gives_no_body() -> None:
    store = Store()
    store.body(store.lump(store.cell(store.shell(cube(0.0)))))
    run = b"".join(e5_record(p, c, i) for i, (c, p) in store.records.items())
    assert len(st.read_bodies(e5_part(run))) == 1
    assert st.read_records(e5_part(run + run)) is None
    assert st.read_bodies(e5_part(run + run)) == ()


def test_the_committed_claims_match_the_parts() -> None:
    path = ROOT / "scripts/triage/build_dyn914_lumps.py"
    spec = importlib.util.spec_from_file_location("build_dyn914_lumps", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0
