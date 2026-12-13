"""Synthetic fuzzing of the ``fixtures_gen.py`` stores (N-612, #904; #79).

Property: no export whose L2 status is ``pass`` is not-manifold.  The L2
gate (:func:`catpart.fitness.runner._score_export`) reads the manifold
flag from the export summary; this test recomputes it from the triangles
the exporter actually returns (the PLY's rows), so an emission path that
assembles triangles behind the summary's back fails here.

Every case takes one geometry fixture variant that carries a canonical
nested store, applies one to three mutations to that store's body,
re-frames the store (``dword8``) and the outer file, and runs the export:

- ``reorder``      permutes the facet records (record order);
- ``relist``       re-lists a facet record verbatim or with every loop
                   reversed (relisted facets, opposite winding);
- ``overlap-rep``  copies a list node with a subset of the records after
                   it as one more rep over the same coordinates
                   (overlapping reps);
- ``escape``       rewrites a count as its ``ff`` + u32le P1g form: a
                   facet count table, an extended header's ty/b3/b4, the
                   list node's declared counts or a pool group's count
                   (escaped headers).

Cases are deterministic: case ``i`` draws from ``random.Random("N-612:i")``,
so a failure names the case index that reproduces it.  The case count is
``CATPART_FUZZ_CASES`` (default 200, the ``check-fast.sh`` budget; the
issue's nightly budget is 10,000).
"""

from __future__ import annotations

import functools
import os
import random
import struct
from collections import Counter

from catpart.fitness.runner import L2_PASS, _score_export
from catpart.geometry import facets
from catpart.geometry.errors import ExportError
from catpart.geometry.export import _export_data
from catpart.geometry.mesh import mesh_stats
from fixtures_gen import (
    COMPOSITE_VARIANTS,
    CORRUPTED_VARIANTS,
    GEOMETRY_VARIANTS,
    LIST_TOKEN_MARKER,
    MAGIC,
    NESTED_CB0001,
    NESTED_FULL_WRAP,
    NESTED_POOL_SUBKIND,
    VALID_VARIANTS,
    _composite_payload,
    _geometry_payload,
    build_catpart,
)

FUZZ_CASES = int(os.environ.get("CATPART_FUZZ_CASES", "200"))
NODE_MARKER = b"\x04\x04\xfd\xff"
OPERATORS = ("reorder", "relist", "overlap-rep", "escape")


def _payload(variant: str) -> bytes:
    if variant in COMPOSITE_VARIANTS:
        return _composite_payload(variant)
    return _geometry_payload(variant)


def _stores(payload: bytes) -> list[tuple[int, int]]:
    """``(origin, dword8)`` of every store whose catalog sits at dword8."""
    found = []
    at = payload.find(MAGIC)
    while at != -1:
        if payload[at + 16 : at + 24] == b"\xff" * 8:
            d8n = struct.unpack(">I", payload[at + 8 : at + 12])[0]
            if payload[at + d8n : at + d8n + len(NESTED_CB0001)] == NESTED_CB0001:
                found.append((at, d8n))
        at = payload.find(MAGIC, at + 1)
    return found


SEED_VARIANTS = tuple(
    v
    for v in VALID_VARIANTS + CORRUPTED_VARIANTS
    if (v in COMPOSITE_VARIANTS or v in GEOMETRY_VARIANTS) and _stores(_payload(v))
)


# --- the body model: raw bytes and facet records ------------------------


def _p1g(value: int) -> bytes:
    return b"\xff" + struct.pack("<I", value)


def _refs_bytes(refs, width: int) -> bytes:
    return b"".join(r.to_bytes(width, "big") for r in refs)


def _loops(counts, refs):
    out, pos = [], 0
    for c in counts:
        out.append(refs[pos : pos + c])
        pos += c
    return out


class Record:
    """One facet record the store's own parsers accept, re-serializable.

    ``head`` is every byte before the count table (header, ``n``, the
    normal); ``counts_raw`` the count table as written, so an untouched
    record re-encodes byte-for-byte.  ``triangles`` is the extended
    form's ``3*ty`` leading refs (independent triangles), 0 otherwise.
    """

    def __init__(self, offset, raw, head, counts_raw, counts, refs, width, triangles=0):
        self.offset = offset
        self.raw = raw
        self.head = head
        self.counts_raw = counts_raw
        self.counts = counts
        self.refs = refs
        self.width = width
        self.triangles = triangles

    @property
    def extended(self) -> bool:
        return facets.header_len(self.head, 0) == 6

    def encode(self, *, reverse: bool = False, escape: str | None = None) -> bytes:
        head, counts_raw, refs = self.head, self.counts_raw, self.refs
        if reverse:
            tris = refs[: self.triangles]
            loops = _loops(self.counts, refs[self.triangles :])
            refs = tuple(
                r
                for chunk in [tris[i : i + 3] for i in range(0, len(tris), 3)] + loops
                for r in reversed(chunk)
            )
        if escape == "counts":
            counts_raw = b"".join(_p1g(c) for c in self.counts)
        elif escape is not None:
            field = 2 + ("ty", "b3", "b4").index(escape)
            head = head[:field] + _p1g(head[field]) + head[field + 1 :]
        return head + counts_raw + _refs_bytes(refs, self.width)


def _extended_record(body: bytes, o: int, nxt: int) -> Record | None:
    """A 6-byte-header record (``01 mk ty b3 b4 ff``) tiling ``[o, nxt)``."""
    if o + 10 > nxt:
        return None
    ty, b3, b4 = body[o + 2], body[o + 3], body[o + 4]
    n = struct.unpack("<I", body[o + 6 : o + 10])[0]
    read = facets.read_counts(body, o + 10, b3 + b4, nxt)
    if read is None:
        return None
    counts, length = read
    if n != 3 * ty + sum(counts):
        return None
    start = o + 10 + length
    for width in (1, 2, 3):
        if start + width * n == nxt:
            refs = tuple(
                int.from_bytes(body[start + width * j : start + width * (j + 1)], "big")
                for j in range(n)
            )
            return Record(
                o, body[o:nxt], body[o : o + 10], body[o + 10 : start],
                tuple(counts), refs, width, 3 * ty,
            )
    return None


def _segments(body: bytes) -> list:
    """The body as raw ``bytes`` runs and :class:`Record` items, in order."""
    records = []
    for rec in facets.scan_facets(body, 0, len(body)).records:
        start = rec.offset + rec.header_len + 4 + (12 if rec.normal is not None else 0)
        counts_end = rec.end - rec.width * rec.n
        records.append(
            Record(
                rec.offset, body[rec.offset : rec.end], body[rec.offset : start],
                body[start:counts_end], rec.counts, rec.refs, rec.width,
            )
        )
    headers = sorted(
        {m.start() for m in facets.FACET_HEADER_RE.finditer(body)} | {len(body)}
    )
    for i, o in enumerate(headers[:-1]):
        if facets.header_len(body, o) == 6:
            rec = _extended_record(body, o, headers[i + 1])
            if rec is not None:
                records.append(rec)
    records.sort(key=lambda r: r.offset)
    out, pos = [], 0
    for rec in records:
        if rec.offset < pos:
            continue
        if rec.offset > pos:
            out.append(body[pos : rec.offset])
        out.append(rec)
        pos = rec.offset + len(rec.raw)
    if pos < len(body):
        out.append(body[pos:])
    return out


def _join(segments) -> bytes:
    return b"".join(s if isinstance(s, bytes) else s.raw for s in segments)


# --- the mutation operators ------------------------------------------------


def _reorder(body: bytes, rng: random.Random) -> bytes | None:
    segs = _segments(body)
    slots = [i for i, s in enumerate(segs) if isinstance(s, Record)]
    if len(slots) < 2:
        return None
    if rng.random() < 0.5:
        a, b = rng.sample(slots, 2)
        segs[a], segs[b] = segs[b], segs[a]
    else:
        moved = [segs[i] for i in slots]
        rng.shuffle(moved)
        for i, rec in zip(slots, moved):
            segs[i] = rec
    return _join(segs)


def _relist(body: bytes, rng: random.Random) -> bytes | None:
    segs = _segments(body)
    slots = [i for i, s in enumerate(segs) if isinstance(s, Record)]
    if not slots:
        return None
    rec = segs[rng.choice(slots)]
    copy = rec.encode(reverse=rng.random() < 0.5)
    at = rng.choice(slots + [slots[-1] + 1])
    return _join(segs[:at]) + copy + _join(segs[at:])


def _overlap_rep(body: bytes, rng: random.Random) -> bytes | None:
    """One more rep over a node's coordinates: the node, then a subset of
    the records (and raw bytes) up to the next node, inserted after it."""
    nodes = []
    at = body.find(NODE_MARKER)
    while at != -1:
        nodes.append(at)
        at = body.find(NODE_MARKER, at + 1)
    if not nodes:
        return None
    k = rng.randrange(len(nodes))
    lo = nodes[k]
    hi = nodes[k + 1] if k + 1 < len(nodes) else len(body)
    region = _segments(body[lo:hi])
    keep = rng.random()
    copy = b"".join(
        s if isinstance(s, bytes) else (s.raw if rng.random() < keep else b"")
        for s in region
    )
    return body[:hi] + copy + body[hi:]


def _escape(body: bytes, rng: random.Random) -> bytes | None:
    segs = _segments(body)
    sites = []
    for i, s in enumerate(segs):
        if isinstance(s, Record):
            if s.extended:
                sites.extend(("record", i, name) for name in ("ty", "b3", "b4"))
            elif s.counts:
                sites.append(("record", i, "counts"))
    at = body.find(LIST_TOKEN_MARKER)
    while at != -1:
        sites.append(("node", at + len(LIST_TOKEN_MARKER), None))
        at = body.find(LIST_TOKEN_MARKER, at + 1)
    pool = NESTED_FULL_WRAP + NESTED_POOL_SUBKIND
    at = body.find(pool)
    while at != -1:
        sites.append(("pool", at + len(pool), None))
        at = body.find(pool, at + 1)
    if not sites:
        return None
    kind, where, name = rng.choice(sites)
    if kind == "record":
        segs[where] = segs[where].encode(escape=name)
        return _join(segs)
    if kind == "pool":
        if body[where] == 0xFF:
            return None
        return body[:where] + _p1g(body[where]) + body[where + 1 :]
    # the list node's two declared counts (elem_decl twice, P1g)
    out, pos = bytearray(body[:where]), where
    for _ in range(2):
        if body[pos] == 0xFF:
            out += body[pos : pos + 5]
            pos += 5
        else:
            out += _p1g(body[pos])
            pos += 1
    return bytes(out) + body[pos:]


MUTATORS = {
    "reorder": _reorder,
    "relist": _relist,
    "overlap-rep": _overlap_rep,
    "escape": _escape,
}


def fuzz_case(index: int) -> tuple[str, list[str], bytes]:
    """Case ``index``: ``(variant, applied operators, file bytes)``."""
    rng = random.Random(f"N-612:{index}")
    variant = rng.choice(SEED_VARIANTS)
    payload = _payload(variant)
    origin, d8n = rng.choice(_stores(payload))
    body = payload[origin + 32 : origin + d8n]
    applied = []
    for _ in range(rng.randint(1, 3)):
        op = rng.choice(OPERATORS)
        mutated = MUTATORS[op](body, rng)
        if mutated is not None and mutated != body:
            body = mutated
            applied.append(op)
    header = payload[origin : origin + 8] + struct.pack(">I", 32 + len(body))
    payload = (
        payload[:origin] + header + payload[origin + 12 : origin + 32] + body
        + payload[origin + d8n :]
    )
    data = build_catpart(
        header_dword=0x0000_0100,
        payload=payload,
        pad_before_table=0x600 + (index % 8) * 8,
    )
    return variant, applied, data


def l2_outcome(data: bytes):
    """``(status or error class, summary manifold, triangles manifold)``."""
    try:
        summary, _vertices, triangles = _export_data(data)
    except ExportError as exc:
        return exc.error_class, None, None
    record = _score_export(summary)
    return record["status"], summary["mesh"]["manifold"], mesh_stats(triangles).manifold


@functools.cache
def _run(cases: int) -> tuple:
    """``(index, variant, applied, outcome)`` of the first ``cases`` cases."""
    rows = []
    for index in range(cases):
        variant, applied, data = fuzz_case(index)
        rows.append((index, variant, applied, l2_outcome(data)))
    return tuple(rows)


def test_fuzzed_fixtures_never_pass_not_manifold():
    violations = [
        (index, variant, applied)
        for index, variant, applied, (status, _summary, manifold) in _run(FUZZ_CASES)
        if status == L2_PASS and not manifold
    ]
    assert not violations, f"status pass with a not-manifold mesh: {violations[:10]}"


def test_fuzz_cases_mutate_and_still_reach_the_gate():
    """The fuzz is not vacuous: every operator fires, and a share of the
    mutated cases still exports and passes the gate (so the property is
    tested on emitted meshes, not only on refusals)."""
    rows = [row for row in _run(FUZZ_CASES) if row[2]]
    fired = {op for row in rows for op in row[2]}
    statuses = Counter(row[3][0] for row in rows)
    assert fired == set(OPERATORS)
    assert statuses[L2_PASS] >= len(rows) // 4


def test_fuzz_cases_are_deterministic():
    assert fuzz_case(7) == fuzz_case(7)
    assert fuzz_case(7)[2] != fuzz_case(8)[2]
