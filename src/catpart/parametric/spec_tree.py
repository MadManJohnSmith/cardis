"""Typed decoder for the CATIA specification tree's parametric records.

The decoder implements exactly the measured laws of
``docs/evidence/2026-12-06-spec-tree-forensics.md`` (dyn-14) and nothing
beyond them:

- **framing (confirmed, F-01)**: a name is a maximal run of
  ``[A-Za-z0-9_.-]`` whose immediately preceding byte is ``len(run) + 1``
  (4..40).  Feature names and parameter names obey the same law;
- **widened framing (candidate, F-03, dyn-42)**: the same length-byte law
  also frames maximal runs of the identifier charset plus space,
  parentheses and UTF-8 bytes, when the run is printable UTF-8, keeps at
  least four identifier bytes, and is adjacent to another framed item (or
  ``fe``-marked).  The old frames are never removed or changed: the widened
  law only adds names the identifier charset cannot see;
- **parameter marker (confirmed, F-02)**: a parameter-name item carries
  ``fe`` two bytes before the name;
- **value (confirmed within the candidate family, V-01)**: the first
  ``e6`` tag after the name, before the next framed name and inside a
  32-byte window, whose 8-byte payload is a finite little-endian float64
  in the model envelope ``1e-9 < |v| < 1e7``;
- **record skeleton (candidate, V-02)**: the bytes between the name and
  the ``e6`` tag are a candidate record layout (the dominant family is
  ``80 <u16> <enum> 00 e8 <u8> 07 01``); it is reported only through the
  ``tag``/``confidence`` labels, never as a decoded field;
- **negatives**: no unit is emitted (V-06) and no parent/child link is
  emitted (L-02) -- the id tokens group attributes into semantic
  families, they are not instance pointers (note 5.5).

The decoder never raises: malformed, truncated or random input simply
yields fewer (or no) items.  Ordering is deterministic (by offset, the
byte order of the framed names).
"""

from __future__ import annotations

import bisect
import dataclasses
import math
import re
import struct

#: The name charset of the framing law (identifiers only: feature types,
#: parameter names, attribute names, class names).  The length bound is
#: 4..40, so a length byte is never itself a name character.
NAME_CHARS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-"
# A yielded name is a run of MIN_LEN - 1 .. MAX_LEN - 1 bytes, so shorter runs
# are left unmatched: binary payload holds millions of them.
NAME_RE = re.compile(b"[" + NAME_CHARS + b"]{3,64}")
MIN_LEN = 4
MAX_LEN = 40
# NAME_RE with its length byte in front. A length byte is never a name byte,
# so this finds the same frames, and the scan skips in C every run that has
# no possible length byte before it.
_FRAMED_RE = re.compile(
    b"[\\x%02x-\\x%02x][" % (MIN_LEN, MAX_LEN) + NAME_CHARS + b"]{3,64}"
)

#: The widened charset (dyn-42, F-03): the identifier charset plus the
#: measured name characters outside it -- space, parentheses and the UTF-8
#: bytes.  It is only ever used in addition to :data:`NAME_RE`: the widened
#: pass admits a run containing at least one of these bytes, never replaces
#: an identifier frame (the union law).  ``-`` moves to the end so the
#: class has no accidental range.
_EXTRA_NAME_CHARS = b" ()" + bytes(range(0x80, 0x100))
NAME_CHARS_EXTENDED = NAME_CHARS.replace(b"-", b"") + _EXTRA_NAME_CHARS + b"-"
NAME_RE_EXTENDED = re.compile(b"[" + NAME_CHARS_EXTENDED + b"]{5,64}")
_NAME_BYTE_SET = frozenset(NAME_CHARS)
_EXTENDED_BYTE_SET = frozenset(NAME_CHARS_EXTENDED)
#: Length bytes in ``MIN_LEN..MAX_LEN`` that also belong to
#: :data:`NAME_CHARS_EXTENDED` (``0x20`` = space / 31-byte name,
#: ``0x28`` = ``(`` / 39-byte name) and can be absorbed into a regex run.
_LENGTH_IN_RUN_RE = re.compile(rb"[ (]")
#: A widened name keeps at least this many identifier bytes: a run made of
#: binary float payload cannot be mistaken for a name by its high bytes.
EXTENDED_MIN_IDENTIFIER = 4

#: The measured feature-type vocabulary (dyn-14 and the w4 feature-tree
#: measurement).  The same list is shipped in
#: :mod:`catpart.geometry.display`; it is duplicated here so the
#: parametric package stays independent of the geometry decoders.
FEATURE_TYPES = (
    "Axis",
    "Boundary",
    "Chamfer",
    "Circle",
    "Curve",
    "EdgeFillet",
    "Hole",
    "Line",
    "Mirror",
    "Offset",
    "Pad",
    "Pattern",
    "Plane",
    "Point",
    "Pocket",
    "Rib",
    "Sketch",
)
_FEATURE_FULL_RE = re.compile(
    r"^(?:" + "|".join(FEATURE_TYPES) + r")(?:\.\d+|\d+)?$"
)

#: The only measured value tag and its plausibility envelope.
VALUE_TAG = 0xE6
VALUE_TAG_HEX = "e6"
VALUE_WINDOW = 32
VALUE_FLOOR = 1e-9
VALUE_CEIL = 1e7

#: The item kinds.
KIND_FEATURE = "feature"
KIND_PARAMETER = "parameter"
KIND_UNKNOWN = "unknown"

#: The dyn-14 confidence vocabulary: ``confirmed`` = a byte-measured law at
#: >= 0.98 or a hard invariant; ``candidate`` = measured below the bar or a
#: plausible decode.
CONFIDENCE_CONFIRMED = "confirmed"
CONFIDENCE_CANDIDATE = "candidate"

#: Version of the JSON document :meth:`SpecTree.to_dict` emits (the
#: committed schema is ``src/catpart/schema/spec-tree-v1.json``).
SCHEMA_VERSION = 1


@dataclasses.dataclass(frozen=True)
class SpecTreeItem:
    """One framed name and what the measured laws say about it.

    ``tag`` is the value tag that carried ``value`` (``"e6"``) or ``None``;
    ``value`` is the decoded little-endian float64 for a parameter item and
    ``None`` otherwise (the name is always kept).  ``confidence`` is the
    dyn-14 label for the item's strongest claim.
    """

    name: str
    kind: str
    tag: str | None
    value: float | None
    offset: int
    confidence: str

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "kind": self.kind,
            "tag": self.tag,
            "value": self.value,
            "offset": self.offset,
            "confidence": self.confidence,
        }


@dataclasses.dataclass(frozen=True)
class SpecTree:
    """The ordered spec-tree items of one part (byte order, by offset)."""

    items: tuple[SpecTreeItem, ...]

    def __iter__(self):
        return iter(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def parameters(self) -> tuple[SpecTreeItem, ...]:
        """The decoded parameter items (the ``(name, value)`` sites)."""
        return tuple(item for item in self.items if item.kind == KIND_PARAMETER)

    def to_dict(self) -> dict:
        """The schema-v1 document (``{"schema_version": 1, "items": [...]}``)."""
        return {
            "schema_version": SCHEMA_VERSION,
            "items": [item.to_dict() for item in self.items],
        }


def _as_bytes(data) -> bytes:
    """Materialize the input as ``bytes`` (a memoryview is copied once)."""
    if isinstance(data, bytes):
        return data
    if isinstance(data, bytearray):
        return bytes(data)
    return bytes(memoryview(data))


def framed_names(data, lo: int = 0, hi: int | None = None):
    """Yield ``(offset, length_byte, name_bytes)`` for every framed name.

    ``offset`` is the first name byte (the length byte is at
    ``offset - 1``).  The law is the dyn-14 one: a length byte ``L``
    (4..40) followed by exactly ``L - 1`` name-charset bytes, the run
    being maximal in the charset.
    """
    if hi is None:
        hi = len(data)
    for match in _FRAMED_RE.finditer(data, max(lo - 1, 0), hi):
        anchor, end = match.span()
        length = end - anchor
        # The length byte first: it rejects almost every run without a copy.
        if data[anchor] != length or length > MAX_LEN:
            continue
        yield anchor + 1, length, match.group()[1:]


def _name_text(run: bytes) -> str | None:
    """The text of a widened name, or ``None`` when it is not a name.

    A widened name is printable UTF-8 with no leading or trailing space:
    ASCII characters may be any graphic character, non-ASCII ones must be
    alphanumeric (the measured name characters: letters such as ``é``,
    ``ñ``, ``ï`` and CJK words; symbol bytes are binary noise).  Parentheses,
    when present, must balance: a bracketed name is well formed, a binary
    pattern that happens to repeat ``X(`` is not.
    """
    try:
        text = run.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if not text or text[0] == " " or text[-1] == " ":
        return None
    depth = 0
    for char in text:
        if char == " ":
            continue
        if ord(char) < 0x80:
            if not char.isprintable():
                return None
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth < 0:
                    return None
        elif not char.isalnum():
            return None
    if depth:
        return None
    return text


def _plausible_item_at(data, start: int, end: int) -> bool:
    """Whether a length-framed name-ish item starts at ``start`` before ``end``.

    The neighbour test is looser than the framing law itself (two identifier
    bytes suffice): it only establishes that ``start`` looks like another
    item of the same name table, not that the neighbour would be admitted.
    """
    if start < 1 or start >= end:
        return False
    length = data[start]
    if not MIN_LEN <= length <= MAX_LEN or start + length > end:
        return False
    run = data[start + 1 : start + length]
    if _name_text(run) is None:
        return False
    return sum(1 for byte in run if byte in _NAME_BYTE_SET) >= 2


def _chain_neighbour(data, start: int, length: int, lo: int, hi: int) -> str | None:
    """Why a widened name belongs to a name table: ``next``, ``prev`` or ``fe``.

    Names are stored in chains of adjacent length-framed items (the name
    table), or interleaved with their record; a widened name is admitted
    only when one of those contexts holds: the next item starts right after
    it, the previous item ends right before its length byte, or it is the
    ``fe``-marked parameter name (F-02).
    """
    if _plausible_item_at(data, start + length - 1, hi):
        return "next"
    if start >= 2 and data[start - 2] == 0xFE:
        return "fe"
    anchor = start - 1
    for total in range(MIN_LEN, MAX_LEN + 1):
        previous = anchor - total
        if previous < lo:
            break
        if data[previous] == total and _plausible_item_at(data, previous, anchor):
            return "prev"
    return None


def extended_names(data, old_names, lo: int = 0, hi: int | None = None):
    """Yield ``(offset, length_byte, name_bytes, text)`` for widened names.

    ``old_names`` is the :func:`framed_names` list of the same buffer: the
    widened law only adds names, so a candidate overlapping an identifier
    frame is skipped (that name is already decoded, bit-identically).  A
    candidate must contain a byte outside the identifier charset, satisfy
    the same length-byte law, be a printable UTF-8 name with at least
    :data:`EXTENDED_MIN_IDENTIFIER` identifier bytes, end at a non-identifier
    byte (never a prefix of a longer identifier run) and have a name-table
    neighbour (:func:`_chain_neighbour`).
    """
    if hi is None:
        hi = len(data)
    spans = [(offset, offset + length - 1) for offset, length, _ in old_names]
    starts = [span[0] for span in spans]
    last_end = lo
    for match in NAME_RE_EXTENDED.finditer(data, lo, hi):
        chunk = match.group()
        # Most runs are binary noise. A frame lies inside its run unless the
        # regex cut the run at 64 bytes, so a short run without enough
        # identifier bytes, or with nothing else, holds no widened name.
        if len(chunk) < 64:
            rest = len(chunk.translate(None, NAME_CHARS))
            if not rest or len(chunk) - rest < EXTENDED_MIN_IDENTIFIER:
                continue
        m_start, m_end = match.span()
        anchors = [m_start - 1]
        # Search the run only when it holds one.
        if 32 in chunk or 40 in chunk:
            anchors += [
                found.start()
                for found in _LENGTH_IN_RUN_RE.finditer(data, m_start, m_end)
            ]
        for anchor in anchors:
            if anchor < lo or anchor < last_end:
                continue
            length = data[anchor]
            if not MIN_LEN <= length <= MAX_LEN:
                continue
            run_end = anchor + length
            if run_end > hi:
                continue
            if run_end > m_end and (
                m_end >= len(data) or data[m_end] not in _EXTENDED_BYTE_SET
            ):
                continue  # the run is maximal: the frame cannot fit
            if run_end > m_end and not all(
                byte in _EXTENDED_BYTE_SET for byte in data[m_end:run_end]
            ):
                continue
            start = anchor + 1
            run = data[start:run_end]
            stripped = run.translate(None, NAME_CHARS)
            if not stripped:
                continue  # the identifier law already covers this run
            index = bisect.bisect_right(starts, start) - 1
            if index >= 0 and spans[index][1] > start:
                continue  # inside an identifier frame
            if index + 1 < len(spans) and spans[index + 1][0] < run_end:
                continue  # an identifier frame starts inside this run
            if len(run) - len(stripped) < EXTENDED_MIN_IDENTIFIER:
                continue
            if run_end < hi and data[run_end] in _NAME_BYTE_SET:
                continue  # the identifier run continues: not a whole name
            text = _name_text(run)
            if text is None:
                continue
            if _chain_neighbour(data, start, length, lo, hi) is None:
                continue
            last_end = run_end
            yield start, length, run, text


def _feature_type(run: bytes) -> str | None:
    """The measured feature type of ``run`` or ``None`` (instance suffix allowed)."""
    text = run.decode("ascii", "replace")
    if _FEATURE_FULL_RE.match(text) is None:
        return None
    return text.split(".")[0].rstrip("0123456789")


def _name_family(run: bytes) -> str:
    """The dyn-14 name family: ``feature``, ``attribute``, ``class`` or ``other``.

    Parameter-ness is not a property of the text alone (it is the value
    site that follows), so it is decided in :func:`scan_spec_tree`.
    """
    if _feature_type(run) is not None:
        return "feature"
    if run[:1] == b"_":
        return "attribute"
    text = run.decode("ascii", "replace")
    if text[:1].isupper() and re.match(r"^[A-Za-z][A-Za-z0-9]*$", text):
        return "class"
    return "other"


def _plausible(value: float) -> bool:
    return math.isfinite(value) and VALUE_FLOOR < abs(value) < VALUE_CEIL


def find_value(data, start: int, limit: int | None = None):
    """The first plausible ``e6 <f64le>`` value in ``[start, limit)``.

    The search is bounded by the 32-byte window and never crosses
    ``limit`` (the next framed name): a value belongs to the nearest
    preceding name only when no other name intervenes.  Returns
    ``(tag_offset, value)`` or ``None``.  The float64 is little-endian
    only: the big-endian control is the measured plausibility separator.
    """
    end = min(len(data), start + VALUE_WINDOW)
    if limit is not None:
        end = min(end, limit)
    tag = bytes((VALUE_TAG,))
    pos = data.find(tag, start, end)
    while pos >= 0:
        chunk = data[pos + 1 : pos + 9]
        if len(chunk) == 8:
            value = struct.unpack("<d", chunk)[0]
            if _plausible(value):
                return pos, value
        pos = data.find(tag, pos + 1, end)
    return None


def _item(raw, offset: int, run: bytes, name: str, next_offset: int) -> SpecTreeItem:
    """One typed item for a framed name (the measured laws, verbatim)."""
    family = _name_family(run)
    if family == "feature":
        return SpecTreeItem(
            name=name,
            kind=KIND_FEATURE,
            tag=None,
            value=None,
            offset=offset,
            confidence=CONFIDENCE_CONFIRMED,
        )
    if family == "attribute":
        return SpecTreeItem(
            name=name,
            kind=KIND_UNKNOWN,
            tag=None,
            value=None,
            offset=offset,
            confidence=CONFIDENCE_CANDIDATE,
        )
    # A parameter-name item: the fe-tagged identifier the writer frames
    # before a value record (the dyn-14 condition, verbatim).
    site = None
    if (
        offset >= 2
        and raw[offset - 2] == 0xFE
        and len(run) >= 4
        and run[:1].isalpha()
    ):
        site = find_value(raw, offset + len(run), limit=next_offset)
    if site is not None:
        return SpecTreeItem(
            name=name,
            kind=KIND_PARAMETER,
            tag=VALUE_TAG_HEX,
            value=site[1],
            offset=offset,
            confidence=CONFIDENCE_CANDIDATE,
        )
    return SpecTreeItem(
        name=name,
        kind=KIND_UNKNOWN,
        tag=None,
        value=None,
        offset=offset,
        confidence=CONFIDENCE_CANDIDATE,
    )


def scan_spec_tree(data: bytes | bytearray | memoryview) -> SpecTree:
    """Decode one part's specification tree into ordered typed items.

    Every framed name yields one item:

    - ``feature`` (``confirmed``): a name matching the measured feature
      vocabulary (``Sketch``, ``Pad1``, ``Sketch.1`` ...);
    - ``parameter`` (``candidate``): an ``fe``-marked name followed by a
      plausible ``e6`` little-endian float64 before the next name; the
      value and tag are carried on the item;
    - ``unknown`` (``candidate``): every other framed name, kept with a
      ``None`` value -- attribute and class names included.

    The identifier frames are decoded exactly as before the widened law
    existed (their items keep their offsets, names, kinds and values); the
    widened law only appends names the identifier charset cannot see.

    Never raises: on malformed input the scan returns the items it could
    establish (possibly none).
    """
    try:
        raw = _as_bytes(data)
    except Exception:  # not bytes-like: an empty tree, never a raise
        return SpecTree(())
    names = list(framed_names(raw))
    items = [
        _item(
            raw,
            offset,
            run,
            run.decode("ascii", "replace"),
            names[index + 1][0] if index + 1 < len(names) else len(raw),
        )
        for index, (offset, _length, run) in enumerate(names)
    ]
    extended = list(extended_names(raw, names))
    if extended:
        starts = [span[0] for span in names] + [frame[0] for frame in extended]
        starts.sort()
        for offset, _length, run, text in extended:
            position = bisect.bisect_right(starts, offset)
            next_offset = starts[position] if position < len(starts) else len(raw)
            items.append(_item(raw, offset, run, text, next_offset))
        items.sort(key=lambda item: item.offset)
    return SpecTree(tuple(items))
