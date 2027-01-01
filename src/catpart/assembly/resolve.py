"""Fail-closed resolution of CATIA assembly references to files.

A CATProduct stores the *internal* name of its children, not the file name:
``Part001``, ``512.000_NOTE``, ``Battery 6Volts``, ``Adaptive.1``.  The corpus
stores the files as CATIA saved them, so the stem on disk differs by case,
whitespace, an instance ordinal, a copy suffix or a separator.  dyn-36
resolved stem-exactly (case-insensitive) and reported every mismatch as
``missing-file`` (5,653 records on the 370 dev products).

This module adds an explicit, ordered normalisation ladder and resolves only
when a stage has **exactly one** candidate.  It never guesses, and a stage
that finds several candidates stops the ladder as ``ambiguous`` (a weaker
stage is never consulted afterwards).

Ladder (cumulative; the first stage with any candidate decides):

0. ``exact`` -- ``.CATPart``/``.CATProduct`` extension stripped from the
   reference, case-folded (the pre-dyn-46 stem-exact rule);
1. ``whitespace`` -- plus surrounding whitespace stripped on both sides
   (``Bague centrale`` vs ``Bague centrale .CATPart``);
2. ``instance-ordinal`` -- plus a trailing ``.<digits>`` (the CATIA instance
   ordinal: ``Adaptive.1`` -> ``Adaptive``);
3. ``copy-suffix`` -- plus a trailing ``[ _-]<digits>``, ``(<digits>)`` or
   ``[ _-]v<digits>`` (saved copies: ``main_1``, ``Foo(1)``, ``Bar_v2``);
4. ``separator`` -- plus every non-alphanumeric character removed
   (``Battery 6Volts`` -> ``battery6volts``,
   ``Geometrical Bundle1`` -> ``geometricalbundle1``).

An optional ``identity`` tier runs after the ladder found nothing (dyn-56):
the CATIA identity block's save-time document name and the root
PartNumber/document name decoded from the specification tree are indexed
per sibling document, and a reference resolves only when exactly one
document claims that identity.  The tier is opt-in (``identity_loader``);
``max_stage`` alone keeps the naming ladder of dyn-46 bit-identical.

A reference containing a path separator is matched as a relative path only
(stages 0-1), never by its basename or its identity: parameter paths such as
``Manikin1.1/Anthropometry.1/Longueur`` are not file references.

The normalisation is a naming convention, not an identity proof: a resolved
reference is labelled ``normalised`` with the rule that matched, and the
caller keeps it distinguishable from an ``exact`` hit.  An identity-tier hit
carries the rule ``identity``.
"""

from __future__ import annotations

import collections
import dataclasses
import re
from collections.abc import Callable, Iterable, Mapping

from catpart.identity import parse_document_name
from catpart.parametric.spec_tree import scan_spec_tree

#: The four labels of a resolution (also the eval CSV vocabulary).
EXACT = "exact"
NORMALISED = "normalised"
AMBIGUOUS = "ambiguous"
ABSENT = "absent"

#: The identity-tier rule label (never a ladder stage).
IDENTITY = "identity"
#: The bounded prefix read for an identity probe: the identity block and the
#: root property records (``ASMPRODUCT``/``_PartNumber``) sit in the first
#: kilobytes of every measured file (max 11 KiB on the dev sample).
IDENTITY_SCAN_BYTES = 262_144

#: Identity-name sources (also the eval CSV vocabulary).
SOURCE_IDENTITY_BLOCK = "identity-block"
SOURCE_ROOT_PRODUCT = "root-product"
SOURCE_ROOT_PART_NUMBER = "root-part-number"

_EXTENSION = re.compile(r"\.(?:catpart|catproduct)$", re.IGNORECASE)
_INSTANCE_ORDINAL = re.compile(r"\.\d+$")
_COPY_SUFFIX = re.compile(r"(?:\(\d+\)|[ _-]v\d+|[ _-]\d+)$", re.IGNORECASE)
_NON_ALNUM = re.compile(r"[\W_]+")

#: Stage labels, in ladder order (index == stage number).
STAGE_RULES = ("", "whitespace", "instance-ordinal", "copy-suffix", "separator")


@dataclasses.dataclass(frozen=True)
class Resolution:
    """One reference resolved against the file index.

    ``status`` is :data:`EXACT`, :data:`NORMALISED`, :data:`AMBIGUOUS` or
    :data:`ABSENT`; ``candidate`` is the matched relative path (POSIX) only
    when the status resolves, ``rule`` the normalisation stage that decided
    (``""`` for exact/absent) and ``detail`` a human-readable reason.
    """

    status: str
    candidate: str | None = None
    rule: str = ""
    detail: str = ""

    @property
    def resolved(self) -> bool:
        return self.status in (EXACT, NORMALISED)


def reference_name(reference: str) -> str:
    """The reference with the CATIA extension and surrounding space stripped."""
    return _EXTENSION.sub("", (reference or "").replace("\\", "/").strip()).strip()


def stage_keys(name: str) -> list[str]:
    """The five cumulative normalisation keys of ``name``, ladder order."""
    base = _EXTENSION.sub("", name)
    keys = [base.casefold()]
    trimmed = base.strip()
    keys.append(trimmed.casefold())
    ordinal = _INSTANCE_ORDINAL.sub("", trimmed)
    keys.append(ordinal.casefold())
    copy = _COPY_SUFFIX.sub("", ordinal)
    keys.append(copy.casefold())
    keys.append(_NON_ALNUM.sub("", copy.casefold()))
    return keys


def identity_key(name: str) -> str:
    """The exact (case-folded, extension-less) key of an identity name."""
    return reference_name(name).casefold()


def identity_sources(data: bytes) -> list[tuple[str, str]]:
    """The attested identity names of one CATIA document, with their source.

    Two documented sources are read from a bounded prefix
    (:data:`IDENTITY_SCAN_BYTES`):

    - ``identity-block``: the save-time document name carried by the CATIA
      identity property block (:func:`catpart.identity.parse_document_name`);
    - ``root-product``: the framed name right after the single
      ``ASMPRODUCT`` record of the specification tree;
    - ``root-part-number``: the value right after the single
      ``_PartNumber`` record (through ``_Definition`` when the writer emits
      that attribute between the name and its value).

    A source contributes only when it is uniquely present: several
    ``ASMPRODUCT``/``_PartNumber`` records mean the root is not identified,
    so nothing is claimed.  Names are returned extension-less, de-duplicated,
    and never as a token/attribute (a leading ``_``).  Malformed input simply
    yields fewer names -- the probe never raises.
    """
    names: list[tuple[str, str]] = []
    document_name = parse_document_name(data)
    if document_name:
        names.append((document_name, SOURCE_IDENTITY_BLOCK))
    items = [item.name for item in scan_spec_tree(data)]
    products = [index for index, name in enumerate(items) if name == "ASMPRODUCT"]
    if len(products) == 1 and products[0] + 1 < len(items):
        names.append((items[products[0] + 1], SOURCE_ROOT_PRODUCT))
    part_numbers = [index for index, name in enumerate(items) if name == "_PartNumber"]
    if len(part_numbers) == 1:
        index = part_numbers[0]
        if index + 1 < len(items):
            value = items[index + 1]
            if value == "_Definition" and index + 2 < len(items):
                value = items[index + 2]
            names.append((value, SOURCE_ROOT_PART_NUMBER))
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for name, source in names:
        key = identity_key(name)
        if not key or key.startswith("_") or key in seen:
            continue
        seen.add(key)
        out.append((reference_name(name), source))
    return out


def identity_names(data: bytes) -> list[str]:
    """The attested identity names of one document (see :func:`identity_sources`)."""
    return [name for name, _source in identity_sources(data)]


class Resolver:
    """An immutable file index resolved by the normalisation ladder.

    ``paths`` are the files under the search root as relative POSIX paths
    (with extension).  The index is sorted, so every candidate list -- and
    every ambiguity verdict -- is deterministic.

    ``identity_loader`` (dyn-56, opt-in) is a zero-argument callable returning
    ``{path: [identity name, ...]}``.  It is called at most once, only when a
    non-path reference exhausted the ladder, so the identity index is lazy and
    the dyn-46 ladder is unchanged when it is omitted.
    """

    def __init__(
        self,
        paths: Iterable[str],
        *,
        max_stage: int = 4,
        identity_loader: Callable[[], Mapping[str, Iterable[str]]] | None = None,
    ) -> None:
        if not 0 <= max_stage < len(STAGE_RULES):
            raise ValueError(f"max_stage must be in [0, {len(STAGE_RULES) - 1}]")
        self.max_stage = max_stage
        self.paths: list[str] = sorted(
            {str(path).replace("\\", "/") for path in paths}
        )
        self._identity_loader = identity_loader
        self._identity: dict[str, list[str]] | None = None
        # basename keys (name references) and full-path keys (path references)
        self._names: list[dict[str, list[str]]] = [
            collections.defaultdict(list) for _ in STAGE_RULES
        ]
        self._full: list[dict[str, list[str]]] = [
            collections.defaultdict(list) for _ in STAGE_RULES
        ]
        for path in self.paths:
            name = _EXTENSION.sub("", path)
            basename = name.rsplit("/", 1)[-1]
            by_name = stage_keys(basename)
            by_path = stage_keys(name)
            for stage in range(len(STAGE_RULES)):
                if by_name[stage]:
                    self._names[stage][by_name[stage]].append(path)
                if by_path[stage]:
                    self._full[stage][by_path[stage]].append(path)
        for index in self._names + self._full:
            for key in index:
                index[key] = sorted(set(index[key]))

    def _identity_index(self) -> dict[str, list[str]]:
        """The lazy unique identity index: key -> sorted candidate paths."""
        if self._identity is None:
            index: dict[str, list[str]] = collections.defaultdict(list)
            if self._identity_loader is not None:
                known = set(self.paths)
                mapping = self._identity_loader()
                for path in sorted(mapping):
                    if path not in known:
                        continue
                    for name in mapping[path]:
                        key = identity_key(name)
                        if key:
                            index[key].append(path)
            self._identity = {
                key: sorted(set(paths)) for key, paths in index.items()
            }
        return self._identity

    def resolve(self, reference: str) -> Resolution:
        """Resolve one reference, or label why it cannot be resolved."""
        raw = (reference or "").replace("\\", "/").strip()
        if not raw:
            return Resolution(ABSENT, detail="empty reference")
        name = reference_name(raw)
        is_path = "/" in name
        if is_path:
            stages = stage_keys(name)[: min(2, self.max_stage + 1)]
            index = self._full
        else:
            name = name.rsplit("/", 1)[-1]
            stages = stage_keys(name)[: self.max_stage + 1]
            index = self._names
        for stage, key in enumerate(stages):
            if not key:
                continue
            candidates = index[stage].get(key) or []
            if not candidates:
                continue
            rule = STAGE_RULES[stage]
            if len(candidates) == 1:
                status = EXACT if stage == 0 else NORMALISED
                return Resolution(status, candidates[0], rule)
            names = ", ".join(candidates)
            where = f" under {rule}" if rule else ""
            return Resolution(
                AMBIGUOUS, None, rule,
                f"{len(candidates)} candidates{where}: {names}",
            )
        if is_path:
            return Resolution(
                ABSENT, detail=f"no file at relative path {raw!r}"
            )
        identity = self._identity_index()
        candidates = identity.get(identity_key(name)) or []
        if len(candidates) == 1:
            return Resolution(NORMALISED, candidates[0], IDENTITY)
        if len(candidates) > 1:
            return Resolution(
                AMBIGUOUS, None, IDENTITY,
                f"{len(candidates)} identity candidates: {', '.join(candidates)}",
            )
        return Resolution(ABSENT, detail=f"no file named {name!r}")


__all__ = [
    "ABSENT",
    "AMBIGUOUS",
    "EXACT",
    "IDENTITY",
    "IDENTITY_SCAN_BYTES",
    "NORMALISED",
    "Resolution",
    "Resolver",
    "SOURCE_IDENTITY_BLOCK",
    "SOURCE_ROOT_PART_NUMBER",
    "SOURCE_ROOT_PRODUCT",
    "STAGE_RULES",
    "identity_key",
    "identity_names",
    "identity_sources",
    "reference_name",
    "stage_keys",
]
