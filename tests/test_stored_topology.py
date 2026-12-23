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
from tests import fixtures_gen
from tests.test_e5_surface import e5_part, e5_record
from tests.test_stream_pieces import build_file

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

    def loop(self, cycle, own: int) -> int:
        ids, senses = [], []
        for a, b in zip(cycle, (*cycle[1:], cycle[0]), strict=True):
            edge_id, sense = self.edge(a, b)
            ids += [1, edge_id]
            senses += [1, -1, sense * own]
        tail = number(len(cycle)) + shorts(1, *senses, 1, -1, 0)
        return self.add(st.LOOP, refs(*ids, 2) + tail)

    def face(self, cycle, *holes) -> tuple[int, int]:
        """The id of a face, and its sense for someone who sees this cycle."""
        key = frozenset(cycle)
        if key in self.faces:
            face_id, seen = self.faces[key]
            step = (seen.index(cycle[1]) - seen.index(cycle[0])) % len(cycle)
            return face_id, 1 if step == 1 else -1
        own = -1 if len(self.faces) % 2 else 1
        loops = [self.loop(one, own) for one in (cycle, *holes)]
        face_id = self.add(st.FACE, refs(2, *loops) + shorts(own))
        self.faces[key] = face_id, tuple(cycle)
        return face_id, 1

    def shell(self, cycles, side: int = 1) -> int:
        return self.shell_of([self.face(tuple(cycle)) for cycle in cycles], side)

    def shell_of(self, faces, side: int = 1) -> int:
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


def test_the_loops_of_a_hole_close_the_shell() -> None:
    """A cube with a square hole from top to bottom: two faces have two loops."""
    store = Store()
    outside, inside = cube(0.0), [face[::-1] for face in cube(0.0, 0.25, 0.75)]
    # The walls of the hole go up to the top of the cube.
    inside = [[(x, y, round(z)) for x, y, z in face] for face in inside]
    faces = [store.face(tuple(face)) for face in (*outside[:4], *inside[:4])]
    faces += [store.face(tuple(outside[k]), tuple(inside[k])) for k in (4, 5)]
    lump = st.read_lump(store.records, store.lump(store.cell(store.shell_of(faces))))
    (shell,) = lump.cells[0].shells
    assert (len(shell.faces), len(shell.edges), shell.closed) == (10, 24, True)


def test_a_store_in_pieces_and_in_the_second_container_is_read() -> None:
    store = Store()
    store.body(store.lump(store.cell(store.shell(cube(0.0)))))
    whole = store.part()
    want = st.read_bodies(whole)
    assert want

    cut = len(whole) - 100  # in the middle of a record
    split = build_file(
        [("Part", whole, [cut]), ("Other", b"o" * 90, [])],
        layout=[(0, 1), (1, 0), (0, 0)],
    )
    assert st.read_bodies(split) == want

    first = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    second = fixtures_gen.storage_property_block(b"CATTTRSCont", b"CATContainer")
    run = whole[len(first) :]
    assert st.read_bodies(first + bytes(64) + second + run) == want


def _with(store: Store, record_id: int, record_class: int = 0, change=lambda p: p) -> None:
    old_class, payload = store.records[record_id]
    store.records[record_id] = record_class or old_class, change(payload)


def _last(store: Store, record_class: int) -> int:
    return max(i for i, (kind, _payload) in store.records.items() if kind == record_class)


def _short(at: int, value: int):
    """Write one i16 at this place of a payload, counted from its end."""

    def change(payload: bytes) -> bytes:
        end = len(payload) + at + 2
        return payload[:at] + shorts(value) + payload[end:]

    return change


#: What breaks, the class of the record, and how.  Every shell here has six
#: faces and every loop has four edges.
WRONG = {
    "the mark of a lump": (st.LUMP, _short(-2, 4)),
    "a cell with more after its shells": (st.CELL, lambda p: p + b"\0"),
    "the count of a shell": (st.SHELL, lambda p: p[:-17] + b"\x87" + p[-16:]),
    "the side of a shell": (st.SHELL, _short(-16, 2)),
    "a sense in a shell": (st.SHELL, _short(-14, 2)),
    "a shell with more after its senses": (st.SHELL, lambda p: p + b"\0\0"),
    "the own sense of a face": (st.FACE, _short(-2, 3)),
    "a face that is cut": (st.FACE, lambda p: p[:-1]),
    "a face with no loop": (st.FACE, lambda p: refs(2) + p[-2:]),
    "a loop that is cut": (st.LOOP, lambda p: p[:-8]),
    "a loop with no edge": (st.LOOP, lambda p: refs(2) + number(0) + bytes(8)),
    "a shell with no face": (st.SHELL, lambda p: refs() + number(0) + shorts(1, -1)),
    "a cell with no shell": (st.CELL, lambda p: refs()),
    "a lump with no cell": (st.LUMP, lambda p: refs() + struct.pack("<Ih", 0, 3)),
    "the count of a loop": (st.LOOP, lambda p: p[:-33] + b"\x85" + p[-32:]),
    "a sense in a loop": (st.LOOP, _short(-8, 3)),
    "a list of ids longer than its record": (st.CELL, lambda p: number(0xFFFFFF) + p[1:]),
}


@pytest.mark.parametrize("kind", WRONG)
def test_a_record_with_one_wrong_number_is_refused(kind: str) -> None:
    store = Store()
    lump = store.lump(store.cell(store.shell(cube(0.0))))
    assert st.read_lump(store.records, lump) is not None
    record_class, change = WRONG[kind]
    _with(store, _last(store, record_class), change=change)
    if record_class in (st.SHELL, st.FACE, st.LOOP):
        assert st.read_shell(store.records, _last(store, st.SHELL)) is None
    assert st.read_lump(store.records, lump) is None


def test_an_edge_of_another_class_is_refused() -> None:
    store = Store()
    lump = store.lump(store.cell(store.shell(cube(0.0))))
    _with(store, _last(store, st.EDGE), st.POINT)
    assert st.read_lump(store.records, lump) is None


def test_a_record_that_names_a_part_twice_is_refused() -> None:
    """One face with both senses would look closed."""
    store = Store()
    face = store.face(tuple(cube(0.0)[0]))[0]
    twice = store.shell_of([(face, 1), (face, -1)])
    assert st.read_shell(store.records, twice) is None

    shell = store.shell(cube(3.0))
    cell = store.cell(shell)
    assert st.read_lump(store.records, store.lump(cell)) is not None
    assert st.read_lump(store.records, store.lump(cell, cell)) is None
    assert st.read_lump(store.records, store.lump(store.cell(shell, shell))) is None
    lump = store.lump(cell)
    store.body(lump, lump)
    assert st.read_bodies(store.part()) == ()


def test_the_work_on_a_store_has_a_limit(monkeypatch) -> None:
    """Many shells that name one large face: a legal list each, and no end of uses."""
    store = Store()
    ring = tuple((float(k), 0.0, 0.0) for k in range(200))
    face = store.face(ring)[0]
    shells = [store.shell_of([(face, 1)]) for _ in range(30)]
    model = st.Topology(store.records)
    assert all(model.shell(shell) for shell in shells)

    monkeypatch.setattr(st, "MAX_USES_PER_RECORD", 10)
    model = st.Topology(store.records)
    read = [shell for shell in shells if model.shell(shell)]
    assert len(read) == 10 * len(store.records) // len(ring)


def test_shared_records_are_read_once(monkeypatch) -> None:
    store = Store()
    cell = store.cell(store.shell(cube(0.0)))
    lumps = [store.lump(cell) for _ in range(5)]
    bodies = [store.body(*lumps) for _ in range(5)]
    seen = []
    whole = st.references
    monkeypatch.setattr(st, "references", lambda payload: seen.append(1) or whole(payload))
    found = st.Topology(store.records).bodies()
    assert [body.record_id for body in found] == bodies
    assert all(len(body.lumps) == 5 for body in found)
    assert found[0].lumps[2] is found[4].lumps[2]
    assert len({id(lump.cells[0]) for lump in found[0].lumps}) == 1
    assert "closed" in vars(found[0].lumps[0].cells[0].shells[0])  # it is kept
    # Bodies, lumps, one cell, one shell, and six faces with a loop each.
    assert len(seen) == 5 + 5 + 1 + 1 + 6 + 6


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
    for tag in (0x00, 0x09, 0x0C):  # no byte of the number, and marks of something else
        assert st.compact(bytes((tag, 1, 1, 1, 1)), 0) is None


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
