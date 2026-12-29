"""Deterministic stdlib-only AABB spatial index and per-part stage cache.

Used by :mod:`catpart.brep.surface_fit`, :mod:`catpart.brep.stored_surfaces`
and ``scripts/triage/exact_step_emitter.py`` to avoid O(F * S) linear scans
over bounding boxes and redundant recomputation across fallback passes.
"""

from __future__ import annotations

import dataclasses
import math
from collections.abc import Callable, Sequence
from typing import Any

#: Leaf capacity for the binary AABB tree (BVH).
_LEAF_SIZE = 8

_BoxEntry = tuple[int, float, float, float, float, float, float, Any]


def _all_finite(values: Sequence[float]) -> bool:
    return all(math.isfinite(v) for v in values)


class _AABBNode:
    """Internal or leaf node of a deterministic binary AABB tree."""

    __slots__ = (
        "xmin",
        "xmax",
        "ymin",
        "ymax",
        "zmin",
        "zmax",
        "left",
        "right",
        "items",
    )

    def __init__(
        self,
        xmin: float,
        xmax: float,
        ymin: float,
        ymax: float,
        zmin: float,
        zmax: float,
        left: _AABBNode | None = None,
        right: _AABBNode | None = None,
        items: tuple[_BoxEntry, ...] | None = None,
    ) -> None:
        self.xmin = xmin
        self.xmax = xmax
        self.ymin = ymin
        self.ymax = ymax
        self.zmin = zmin
        self.zmax = zmax
        self.left = left
        self.right = right
        self.items = items


def _build_node(entries: list[_BoxEntry]) -> _AABBNode:
    xmin = min(e[1] for e in entries)
    xmax = max(e[2] for e in entries)
    ymin = min(e[3] for e in entries)
    ymax = max(e[4] for e in entries)
    zmin = min(e[5] for e in entries)
    zmax = max(e[6] for e in entries)
    if len(entries) <= _LEAF_SIZE:
        return _AABBNode(xmin, xmax, ymin, ymax, zmin, zmax, items=tuple(entries))

    # Choose the axis with largest spread of box centers for balanced splits.
    cx_min = min((e[1] + e[2]) * 0.5 for e in entries)
    cx_max = max((e[1] + e[2]) * 0.5 for e in entries)
    cy_min = min((e[3] + e[4]) * 0.5 for e in entries)
    cy_max = max((e[3] + e[4]) * 0.5 for e in entries)
    cz_min = min((e[5] + e[6]) * 0.5 for e in entries)
    cz_max = max((e[5] + e[6]) * 0.5 for e in entries)
    spreads = (cx_max - cx_min, cy_max - cy_min, cz_max - cz_min)
    axis = 0
    if spreads[1] > spreads[axis]:
        axis = 1
    if spreads[2] > spreads[axis]:
        axis = 2

    lo_idx = 1 + 2 * axis
    hi_idx = lo_idx + 1
    entries.sort(key=lambda e: ((e[lo_idx] + e[hi_idx]) * 0.5, e[0]))
    mid = len(entries) // 2
    left = _build_node(entries[:mid])
    right = _build_node(entries[mid:])
    return _AABBNode(xmin, xmax, ymin, ymax, zmin, zmax, left=left, right=right)


class AABBIndex:
    """Deterministic binary BVH supporting exact AABB containment queries.

    Each entry is indexed with its original sequence position so queries always
    return matching items in ascending original order, guaranteeing exact
    equivalence with linear bounding-box scanning.
    """

    __slots__ = ("_root", "_nonfinite", "_size")

    def __init__(self, entries: Sequence[_BoxEntry]) -> None:
        finite: list[_BoxEntry] = []
        nonfinite: list[_BoxEntry] = []
        for entry in entries:
            if _all_finite(entry[1:7]):
                finite.append(entry)
            else:
                nonfinite.append(entry)
        self._size = len(entries)
        self._nonfinite = tuple(nonfinite)
        self._root = _build_node(finite) if finite else None

    def __len__(self) -> int:
        return self._size

    def query_containing(
        self,
        qx0: float,
        qx1: float,
        qy0: float,
        qy1: float,
        qz0: float,
        qz1: float,
        *,
        slack: float = 0.0,
    ) -> list[tuple[int, Any]]:
        """Return ``(orig_index, item)`` for all boxes containing the query.

        A box ``(xmin, xmax, ymin, ymax, zmin, zmax)`` matches iff none of:
        ``qx0 < xmin - slack``, ``qx1 > xmax + slack``,
        ``qy0 < ymin - slack``, ``qy1 > ymax + slack``,
        ``qz0 < zmin - slack``, ``qz1 > zmax + slack`` holds.

        This matches both ``_bspline_bbox_hit`` (with ``slack = 5 * tol_mm``
        and ``q = (pmin, pmax)``) and ``match_stored_surface`` (with
        ``slack = 0.0`` and ``q = (pmin + tol_mm, pmax - tol_mm)``).
        """
        hits: list[tuple[int, Any]] = []
        if self._root is not None:
            stack: list[_AABBNode] = [self._root]
            while stack:
                node = stack.pop()
                if (
                    qx0 < node.xmin - slack
                    or qx1 > node.xmax + slack
                    or qy0 < node.ymin - slack
                    or qy1 > node.ymax + slack
                    or qz0 < node.zmin - slack
                    or qz1 > node.zmax + slack
                ):
                    continue
                if node.items is not None:
                    for idx, x0, x1, y0, y1, z0, z1, item in node.items:
                        if not (
                            qx0 < x0 - slack
                            or qx1 > x1 + slack
                            or qy0 < y0 - slack
                            or qy1 > y1 + slack
                            or qz0 < z0 - slack
                            or qz1 > z1 + slack
                        ):
                            hits.append((idx, item))
                else:
                    if node.right is not None:
                        stack.append(node.right)
                    if node.left is not None:
                        stack.append(node.left)
        for idx, x0, x1, y0, y1, z0, z1, item in self._nonfinite:
            if not (
                qx0 < x0 - slack
                or qx1 > x1 + slack
                or qy0 < y0 - slack
                or qy1 > y1 + slack
                or qz0 < z0 - slack
                or qz1 > z1 + slack
            ):
                hits.append((idx, item))
        hits.sort(key=lambda pair: pair[0])
        return hits


def points_aabb(
    points: Sequence[tuple[float, float, float]],
) -> tuple[float, float, float, float, float, float]:
    """Compute ``(xmin, xmax, ymin, ymax, zmin, zmax)`` of a non-empty point list."""
    p0 = points[0]
    x0 = x1 = p0[0]
    y0 = y1 = p0[1]
    z0 = z1 = p0[2]
    for x, y, z in points[1:]:
        if x < x0:
            x0 = x
        elif x > x1:
            x1 = x
        if y < y0:
            y0 = y
        elif y > y1:
            y1 = y
        if z < z0:
            z0 = z
        elif z > z1:
            z1 = z
    return (x0, x1, y0, y1, z0, z1)


class DecodedSurfaceCache:
    """Spatial index, ``_DecodedView`` cache, and projection cache for decoded B-splines."""

    __slots__ = (
        "decoded_surfaces",
        "tol_mm",
        "index",
        "views",
        "coarse_cache",
        "dense_cache",
        "fast_reject_cache",
        "_group_refs",
    )

    def __init__(self, decoded_surfaces: Sequence[Any], tol_mm: float) -> None:
        self.decoded_surfaces = tuple(decoded_surfaces)
        self.tol_mm = tol_mm
        entries: list[_BoxEntry] = []
        for idx, surface in enumerate(self.decoded_surfaces):
            bbox = getattr(surface, "bbox", None)
            if bbox is None:
                continue
            entries.append(
                (
                    idx,
                    float(bbox[0]),
                    float(bbox[1]),
                    float(bbox[2]),
                    float(bbox[3]),
                    float(bbox[4]),
                    float(bbox[5]),
                    surface,
                )
            )
        self.index = AABBIndex(entries)
        self.views: dict[int, Any] = {}
        self.coarse_cache: dict[tuple[object, int], tuple[str, Any]] = {}
        self.dense_cache: dict[tuple[object, int], Any] = {}
        self.fast_reject_cache: dict[tuple[object, int], bool] = {}
        self._group_refs: dict[int, Any] = {}

    def keep_group(self, group: Any) -> None:
        """Retain a reference so ``id(group)`` cannot be recycled while cached."""
        self._group_refs[id(group)] = group

    def get_view(self, decoded: Any, view_factory: Callable[[Any], Any]) -> Any | None:
        """Return cached ``_DecodedView`` for ``decoded``, constructing at most once."""
        surface_id = id(decoded)
        if surface_id in self.views:
            return self.views[surface_id]
        try:
            view = view_factory(decoded)
        except (AttributeError, IndexError):
            view = None
        self.views[surface_id] = view
        return view

    def candidates(
        self, points: Sequence[tuple[float, float, float]], slack: float
    ) -> list[Any]:
        """Return decoded surfaces whose bbox contains ``points`` (in original order)."""
        if not points or len(self.index) == 0:
            return []
        x0, x1, y0, y1, z0, z1 = points_aabb(points)
        if not _all_finite((x0, x1, y0, y1, z0, z1)):
            # Fall back to linear check for non-finite point coordinates.
            return [
                surface
                for surface in self.decoded_surfaces
                if (bbox := getattr(surface, "bbox", None)) is not None
                and all(
                    not (
                        p[0] < bbox[0] - slack
                        or p[0] > bbox[1] + slack
                        or p[1] < bbox[2] - slack
                        or p[1] > bbox[3] + slack
                        or p[2] < bbox[4] - slack
                        or p[2] > bbox[5] + slack
                    )
                    for p in points
                )
            ]
        return [
            surface
            for _idx, surface in self.index.query_containing(
                x0, x1, y0, y1, z0, z1, slack=slack
            )
        ]


class StoredSurfaceCache:
    """Spatial index over bounded stored surfaces and per-group match cache."""

    __slots__ = (
        "stored",
        "tol_mm",
        "first_bspline_index",
        "unbounded_before",
        "unbounded_after",
        "bspline_index",
        "match_cache",
        "_group_refs",
    )

    def __init__(self, stored: Sequence[Any], tol_mm: float) -> None:
        self.stored = tuple(stored)
        self.tol_mm = tol_mm
        first_bspline = len(self.stored)
        unbounded_before: list[Any] = []
        unbounded_after: list[tuple[int, Any]] = []
        bounded_entries: list[_BoxEntry] = []
        for idx, surface in enumerate(self.stored):
            if getattr(surface, "entity", None) == "B_SPLINE_SURFACE_WITH_KNOTS":
                if first_bspline == len(self.stored):
                    first_bspline = idx
                start, end = surface.box
                bounded_entries.append(
                    (
                        idx,
                        float(start[0]),
                        float(end[0]),
                        float(start[1]),
                        float(end[1]),
                        float(start[2]),
                        float(end[2]),
                        surface,
                    )
                )
            elif first_bspline == len(self.stored):
                unbounded_before.append(surface)
            else:
                unbounded_after.append((idx, surface))
        self.first_bspline_index = first_bspline
        self.unbounded_before = tuple(unbounded_before)
        self.unbounded_after = tuple(unbounded_after)
        self.bspline_index = AABBIndex(bounded_entries)
        self.match_cache: dict[object, Any] = {}
        self._group_refs: dict[int, Any] = {}

    def keep_group(self, group: Any) -> None:
        self._group_refs[id(group)] = group

    def bounded_candidates(
        self, points: Sequence[tuple[float, float, float]]
    ) -> list[tuple[int, Any]]:
        """Return ``(orig_index, surface)`` for bounded B-splines whose box fits ``points``."""
        if not points or len(self.bspline_index) == 0:
            return []
        tol = self.tol_mm
        x0, x1, y0, y1, z0, z1 = points_aabb(points)
        return self.bspline_index.query_containing(
            x0 + tol,
            x1 - tol,
            y0 + tol,
            y1 - tol,
            z0 + tol,
            z1 - tol,
            slack=0.0,
        )


class FitStageCache:
    """Per-(vertices, tol_mm) cache of plane, cylinder and curved-ladder fits."""

    __slots__ = ("planes", "cylinders", "curved_ladder", "_group_refs")

    def __init__(self) -> None:
        self.planes: dict[int, Any] = {}
        self.cylinders: dict[tuple[int, tuple[Any, ...], int], Any] = {}
        self.curved_ladder: dict[tuple[int, tuple[Any, ...]], Any] = {}
        self._group_refs: dict[int, Any] = {}

    def keep_group(self, group: Any) -> None:
        self._group_refs[id(group)] = group


@dataclasses.dataclass
class PartStageCache:
    """Shared per-part stage cache across baseline, stored_surfaces and patches_first."""

    closures: dict[tuple[Any, ...], tuple[Any, Any, Any, dict[str, Any]]] = (
        dataclasses.field(default_factory=dict)
    )
    fit_caches: dict[tuple[int, float], FitStageCache] = dataclasses.field(
        default_factory=dict
    )
    decoded_caches: dict[tuple[int, float], DecodedSurfaceCache] = dataclasses.field(
        default_factory=dict
    )
    stored_caches: dict[tuple[int, float], StoredSurfaceCache] = dataclasses.field(
        default_factory=dict
    )
    refined_caches: dict[tuple[Any, ...], Any] = dataclasses.field(
        default_factory=dict
    )
    _refs: list[Any] = dataclasses.field(default_factory=list)

    def get_fit_cache(self, vertices: Any, tol_mm: float) -> FitStageCache:
        key = (id(vertices), tol_mm)
        cache = self.fit_caches.get(key)
        if cache is None:
            cache = FitStageCache()
            self.fit_caches[key] = cache
            self._refs.append(vertices)
        return cache

    def get_decoded_cache(
        self, decoded_surfaces: Sequence[Any], tol_mm: float
    ) -> DecodedSurfaceCache:
        key = (id(decoded_surfaces), tol_mm)
        cache = self.decoded_caches.get(key)
        if cache is None:
            cache = DecodedSurfaceCache(decoded_surfaces, tol_mm)
            self.decoded_caches[key] = cache
            self._refs.append(decoded_surfaces)
        return cache

    def get_stored_cache(
        self, stored: Sequence[Any], tol_mm: float
    ) -> StoredSurfaceCache:
        key = (id(stored), tol_mm)
        cache = self.stored_caches.get(key)
        if cache is None:
            cache = StoredSurfaceCache(stored, tol_mm)
            self.stored_caches[key] = cache
            self._refs.append(stored)
        return cache
