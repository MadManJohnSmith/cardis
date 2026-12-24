"""The solid bodies that the E5 store describes: body, lump, cell, shell, face.

The E5 store of a part (``CATPrtCont``, or ``CATTTRSCont`` in early files) has
one record for each level of the solid model.  Its class is the whole u16 of
the record header.  :mod:`catpart.geometry.e5_planar` keys the records by the
low byte, which is enough for the mesh of one shell and hides the levels above.

* ``0x1f4``, a body: the ids of its parts.  Each one is a lump, a shell of a
  sheet, a wire (``0x1f6``) or a single point (``0x20c``).
* ``0x20d``, a lump: the ids of its cells, how many they are, and the number 3.
* ``0x201``, a cell: the ids of the shells that close it.  A second shell is
  the wall of a cavity.
* ``0x208``, a shell: the ids of its faces, how many they are, its side, then
  one sense for each face, and one number that is not used.  The side is 1 or
  -1 when the shell closes a cell, and 3 when it is a sheet, which has both
  sides open.
* ``0x200``, a face: its surface, its loops, and its own sense.
* ``0x209``, a loop: a curve and an edge for each step, and in most files the
  surface.  Then how many edges there are, one number, and three senses for
  each edge.  The third one is the sense of the edge in the loop.

A cell is a region of space with walls all around it.  Two cells of one lump
meet at a face that both of them have, so a lump is one connected solid, and a
body with two lumps is two separate solids.

:func:`read_bodies` fails closed on each lump.  When one of its cells, shells,
faces or loops is missing, does not parse or is named twice by the same record,
or when one of its edges is missing, that lump is not given.  The surfaces and
the curves are only named here: their records are not looked up.

Evidence: docs/evidence/2026-12-22-dyn-914-stored-lumps.md.
"""

from __future__ import annotations

import dataclasses
import functools
import itertools
import struct

from catpart.geometry import grid
from catpart.stream_pieces import in_one_piece

BODY = 0x1F4
WIRE = 0x1F6
EDGE = 0x1FF
FACE = 0x200
CELL = 0x201
SHELL = 0x208
LOOP = 0x209
POINT = 0x20C
LUMP = 0x20D

#: The side of a shell that closes no cell.
BOTH_SIDES = 3

#: How many times the edges of the store can be used, for each of its records.
#: The versions of a model share faces, and a Dev part has 3 at most.  In a
#: damaged file every level can name the same records again, and without a limit
#: a small file is minutes of work.
MAX_USES_PER_RECORD = 30

#: Record id -> class and payload.
Records = dict[int, tuple[int, bytes]]


@dataclasses.dataclass(frozen=True)
class Shell:
    record_id: int
    #: 1 or -1 around a cell, ``BOTH_SIDES`` on a sheet.
    side: int
    #: The id of each face and its sense in this shell.
    faces: tuple[tuple[int, int], ...]
    #: For each edge, its sense in every face of the shell that has it.
    edges: dict[int, tuple[int, ...]] = dataclasses.field(repr=False)

    @functools.cached_property
    def closed(self) -> bool:
        """Whether every edge has as many faces on one hand as on the other."""
        return bool(self.edges) and all(sum(uses) == 0 for uses in self.edges.values())


@dataclasses.dataclass(frozen=True)
class Cell:
    record_id: int
    shells: tuple[Shell, ...]


@dataclasses.dataclass(frozen=True)
class Lump:
    record_id: int
    cells: tuple[Cell, ...]


@dataclasses.dataclass(frozen=True)
class Body:
    record_id: int
    #: The ids of all its lumps, and the lumps that could be read.
    lump_ids: tuple[int, ...]
    lumps: tuple[Lump, ...]


def compact(payload: bytes, offset: int) -> tuple[int, int] | None:
    """A compact unsigned number and the offset after it.

    One byte from 0x80 on is the number itself.  Below, bits 3 to 6 say which
    of its four bytes follow, the low one first; the others are zero.
    """
    if offset >= len(payload):
        return None
    tag = payload[offset]
    offset += 1
    if tag >= 0x80:
        return tag - 0x80, offset
    if tag & 0x07 or not tag:
        return None
    value = 0
    for index in range(4):
        if tag >> (3 + index) & 1:
            if offset >= len(payload):
                return None
            value |= payload[offset] << (8 * index)
            offset += 1
    return value, offset


def references(payload: bytes) -> tuple[tuple[int, ...], int] | None:
    """The list of ids that opens a record, and the offset after it."""
    head = compact(payload, 0)
    if head is None:
        return None
    count, offset = head
    ids = []
    for _ in range(count):
        item = compact(payload, offset)
        if item is None:
            return None
        value, offset = item
        ids.append(value)
    return tuple(ids), offset


def read_records(data) -> Records | None:
    """The E5 records of a part by id, or None when an id repeats.

    A file can keep the stream in several pieces, and a record can go on in the
    next one, so the pieces are joined first.
    """
    data = in_one_piece(data)
    for container in ("CATPrtCont", "CATTTRSCont"):
        records: Records = {}
        for start, end in grid.regions(data, container):
            for _run, payload, stop, record_class in grid._records(data, start, end):
                record_id = struct.unpack_from(
                    "<I", data, payload - grid.E5_HEADER_BYTES + 9
                )[0]
                if record_id in records:
                    return None
                records[record_id] = (record_class, bytes(data[payload:stop]))
        if records:
            return records
    return {}


def _senses(tail: bytes, count: int, extra: int) -> tuple[int, ...] | None:
    """A compact number equal to ``count``, ``count + extra`` i16 numbers and no more."""
    head = compact(tail, 0)
    if head is None or head[0] != count or len(tail) != head[1] + 2 * (count + extra):
        return None
    return struct.unpack_from(f"<{count + extra}h", tail, head[1])


class Topology:
    """Reads the solid model in the records of one store.

    Each record is read once, however many others name it, and the uses of its
    edges are counted: over the limit, no more shells are read.  Every method gives None for a record that
    is missing or does not keep its law.
    """

    def __init__(self, records: Records) -> None:
        self.records = records
        self._uses_left = MAX_USES_PER_RECORD * len(records)
        self._parts: dict[tuple[int, int], tuple[tuple[int, ...], bytes] | None] = {}
        self._loops: dict[int, list[tuple[int, int]] | None] = {}
        self._shells: dict[int, Shell | None] = {}
        self._cells: dict[int, Cell | None] = {}

    def parts(
        self, record_id: int, record_class: int
    ) -> tuple[tuple[int, ...], bytes] | None:
        """The ids that a record of this class opens with, and the rest of it.

        A solid has each of its parts once.  Only a loop can name an id again:
        it has one surface and can go twice along an edge.
        """
        key = record_id, record_class
        if key not in self._parts:
            found = None
            kind, payload = self.records.get(record_id, (None, b""))
            if kind == record_class and (parsed := references(payload)) is not None:
                ids, end = parsed
                if record_class == LOOP or len(set(ids)) == len(ids):
                    found = ids, payload[end:]
            self._parts[key] = found
        return self._parts[key]

    def loop(self, record_id: int) -> list[tuple[int, int]] | None:
        """The edges of a loop, each with its sense in it."""
        if record_id not in self._loops:
            self._loops[record_id] = self._read_loop(record_id)
        return self._loops[record_id]

    def _read_loop(self, record_id: int) -> list[tuple[int, int]] | None:
        loop = self.parts(record_id, LOOP)
        if loop is None:
            return None
        ids, tail = loop
        count = len(ids) // 2
        head = compact(tail, 0)
        if not count or head is None or head[0] != count:
            return None
        if len(tail) < head[1] + 2 + 6 * count:
            return None
        numbers = struct.unpack_from(f"<{3 * count}h", tail, head[1] + 2)
        edges = []
        for edge_id, sense in zip(ids[1 : 2 * count : 2], numbers[2::3], strict=True):
            if sense not in (1, -1) or self.records.get(edge_id, (None,))[0] != EDGE:
                return None
            edges.append((edge_id, sense))
        return edges

    def shell(self, record_id: int) -> Shell | None:
        """A shell with its faces and edges."""
        if record_id not in self._shells:
            self._shells[record_id] = self._read_shell(record_id)
        return self._shells[record_id]

    def _read_shell(self, record_id: int) -> Shell | None:
        shell = self.parts(record_id, SHELL)
        if shell is None or not shell[0]:
            return None
        ids, tail = shell
        numbers = _senses(tail, len(ids), 2)
        if numbers is None:
            return None
        side, *senses, _end = numbers
        if side not in (1, -1, BOTH_SIDES) or any(sense not in (1, -1) for sense in senses):
            return None
        uses: dict[int, list[int]] = {}
        for face_id, sense in zip(ids, senses, strict=True):
            face = self.parts(face_id, FACE)
            if face is None or len(face[1]) < 2 or len(face[0]) < 2:
                return None
            own = struct.unpack_from("<h", face[1])[0]
            if own not in (1, -1):
                return None
            # A copy of a long list for each shell is work that nobody counts.
            for loop_id in itertools.islice(face[0], 1, None):
                edges = self.loop(loop_id)
                if edges is None or self._uses_left < len(edges):
                    return None
                self._uses_left -= len(edges)
                for edge_id, edge_sense in edges:
                    uses.setdefault(edge_id, []).append(edge_sense * own * sense)
        return Shell(
            record_id,
            side,
            tuple(zip(ids, senses, strict=True)),
            {edge: tuple(found) for edge, found in uses.items()},
        )

    def cell(self, record_id: int) -> Cell | None:
        """A cell whose shells are all closed."""
        if record_id not in self._cells:
            self._cells[record_id] = self._read_cell(record_id)
        return self._cells[record_id]

    def _read_cell(self, record_id: int) -> Cell | None:
        cell = self.parts(record_id, CELL)
        if cell is None or not cell[0] or cell[1]:
            return None
        shells = []
        for shell_id in cell[0]:
            shell = self.shell(shell_id)
            if shell is None or shell.side == BOTH_SIDES or not shell.closed:
                return None
            shells.append(shell)
        return Cell(record_id, tuple(shells))

    def lump(self, record_id: int) -> Lump | None:
        """A lump whose cells are all closed."""
        lump = self.parts(record_id, LUMP)
        if lump is None or not lump[0]:
            return None
        ids, tail = lump
        if tail != struct.pack("<Ih", len(ids), 3):
            return None
        cells = []
        for cell_id in ids:
            cell = self.cell(cell_id)
            if cell is None:
                return None
            cells.append(cell)
        return Lump(record_id, tuple(cells))

    def bodies(self) -> tuple[Body, ...]:
        """Every body that has a lump, in the order of the ids."""
        lumps: dict[int, Lump | None] = {}
        bodies = []
        for record_id in sorted(self.records):
            body = self.parts(record_id, BODY)
            if body is None:
                continue
            ids = tuple(i for i in body[0] if self.records.get(i, (None,))[0] == LUMP)
            for lump_id in ids:
                if lump_id not in lumps:
                    lumps[lump_id] = self.lump(lump_id)
            if ids:
                read = tuple(lumps[i] for i in ids if lumps[i] is not None)
                bodies.append(Body(record_id, ids, read))
        return tuple(bodies)


def read_shell(records: Records, record_id: int) -> Shell | None:
    """One shell of a store, or None."""
    return Topology(records).shell(record_id)


def read_lump(records: Records, record_id: int) -> Lump | None:
    """One lump of a store, or None."""
    return Topology(records).lump(record_id)


def read_bodies(data) -> tuple[Body, ...]:
    """Every body of a part that has a lump, in the order of the ids."""
    return Topology(read_records(data) or {}).bodies()
