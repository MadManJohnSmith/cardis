"""``catpart-export`` orchestration: nested store -> PLY + summary (ticket #32).

The vertical build slice of Phase 4: navigate the nested V5_CFV2 store
(:mod:`catpart.geometry.store`, G1), decode the vertex pool
(:mod:`catpart.geometry.pool`, G2), decode the facet records under G3's
pinned primitive semantics (:mod:`catpart.geometry.facets`), assemble
the mesh invariants (:mod:`catpart.geometry.mesh`) and write a binary
little-endian PLY (:mod:`catpart.geometry.ply`).

Export rule (ticket #32, "export what the evidence pins"): a store
exports fully when G3's soup gate holds — no composite index space
(``01 02`` edge group / trailer-opener wrapper, F8 open question 1) and
every facet reference inside the pool (open question 2). Stores needing
the open composite-space decode fail ``undecoded-variant``; there is no
guessing. A pool without any facet header candidates is the G2 P7
family (pools can exist without connectivity) and exports vertices
only, with a warning.

On success the PLY is written to ``out_path`` and the schema-versioned
summary (:data:`EXPORT_SCHEMA_VERSION`, committed as
``catpart/schema/export-summary-v1.json``) returned; the summary is
self-checked against the committed schema like the fitness runner's
artifacts. Every failure raises :class:`ExportError` with a
machine-readable class (see :mod:`catpart.geometry.errors`).

Store search is the stage-3a locator recovery extension (#34, the L5
lever): after the shipped ``CATStdCont`` law finds nothing,
``CATXDocLinkCont`` then ``CATSeeBodyCont`` regions are probed with the
same law, and the two G1-documented catalog-tail variants (dword8-
overshoot, padded) recover under a relaxed tail law — all fail-closed,
with the recovery named on the span, the success summary
(``store_recovery``) or the failure detail. Stage 12 (#34,
2026-11-13) adds the final probe family: every remaining valid block
whatever its doc-type name (``other-container`` — the census's 53
recoverable stores in CATBRepModeContainer and siblings), same law,
probed only when the named families found nothing.
"""

from __future__ import annotations

import dataclasses
import mmap

try:  # the shared B-Rep contract (cp-00); the local twin keeps this
    # module self-contained until the contract lands.
    from catpart.brep.exact_types import FaceGroup
except ImportError:

    @dataclasses.dataclass(frozen=True)
    class FaceGroup:
        face_id: int
        component_id: int
        triangles: tuple[tuple[int, int, int], ...]
        provenance: str
        stored_normal: tuple[float, float, float] | None = None
        source_marker: str | None = None
        source_offset: int | None = None
        rgb: tuple[int, int, int] | None = None


from catpart.geometry.errors import ExportError
from catpart.geometry import (
    display,
    early_brep,
    e5_planar,
    face_gp,
    facets,
    framed_brep,
    grid,
    mesh,
    pool,
    ply,
    seebody_gp,
    store,
    surface,
)
from catpart.geometry import composite, unclassified
from catpart.stream_pieces import in_one_piece

EXPORT_SCHEMA_VERSION = 1

WARN_UNRESOLVED_FAMILY = "unresolved-facet-family"
WARN_DEGENERATE = "degenerate-triangles-skipped"
WARN_OPEN_SHELL = "open-shell"
WARN_UNUSED_VERTICES = "unused-pool-vertices"
WARN_NO_FACETS = "no-facet-records"
WARN_CURVE_ENTRY = "curve-entry-loops-unexported"
WARN_CURVE_ENTRY_EXPORTED = "curve-entry-loops-exported-dup-pin"
WARN_EXTENDED_DECLINED = "extended-header-geometry-declined"
WARN_EXTENDED_FILTERED = "extended-header-members-filtered"
WARN_REPEATED_VERTEX_FILTERED = "repeated-vertex-facets-filtered"
WARN_SURFACE_FILTERED = "surface-members-filtered"
WARN_PRIMARY_SKIP = "primary-loop-manifold-skip"
WARN_PRIMARY_DECLINED = "primary-loop-manifold-declined"
WARN_PRIMARY_KEPT = "primary-loop-manifold-kept"
WARN_PRIMARY_RELIST_SKIP = "primary-loop-relist-skip"
WARN_DEDUP = "duplicate-triangles-deduped"
WARN_DEDUP_DECLINED = "duplicate-triangles-dedup-declined"
WARN_MULTIREGION = "composite-multiregion-decode"
WARN_MULTIREGION_DECLINED = "composite-multiregion-declined"
WARN_SURFACE_TESSELLATED = "bspline-surface-tessellated"
WARN_UNTRIMMED_DOMAIN = "untrimmed-bspline-domain"
WARN_GRID_MESHED = "point-grid-meshed"
WARN_GRID_REFUSED = "grid-candidates-refused"
WARN_FACE_GP_MESHED = "bagrep-face-gp-meshed"
WARN_SEEBODY_GP_MESHED = "seebody-compact-face-gp-meshed"
WARN_NO_SURFACE_DISPLAY = "no-surface-display"
WARN_E5_PLANAR_BODY_MESHED = "e5-planar-body-meshed"
WARN_EARLY_BREP_BODY_MESHED = "early-brep-body-meshed"
WARN_FRAMED_BREP_BODY_MESHED = "framed-brep-body-meshed"


@dataclasses.dataclass
class _FaceTrack:
    """The face side channel of one export, parallel to its triangles.

    ``tri_face_ids[k]`` names the face of ``triangles[k]`` and
    ``face_meta`` carries what is known about each face id
    (``source_marker``, ``source_offset``, ``stored_normal``, ``rgb`` and
    an optional ``provenance`` override).  A face id with no metadata is
    a segmentation id (``provenance="segmented"``), never a record.
    """

    tri_face_ids: list[int] = dataclasses.field(default_factory=list)
    face_meta: dict[int, dict] = dataclasses.field(default_factory=dict)


def _segmented_track(triangles) -> _FaceTrack:
    """The face channel of a route with no per-face record: one id."""
    return _FaceTrack([0] * len(triangles), {})


@dataclasses.dataclass(frozen=True)
class RecordSetComponentExport:
    """One opt-in record-set component (dyn-77 pilot).

    ``points``/``triangles``/``face_groups`` are the component's OWN
    spaces (local point ids and face ids); ``placement`` (centroid plus
    bbox) says where the set sits in the part.  A consumer that merges
    components must offset the point ids and namespace the face ids --
    the ids are never shared across components.
    """

    component_id: int
    node_offset: int
    decode_law: str
    element_count: int
    points: tuple
    triangles: tuple
    face_groups: tuple
    centroid: tuple
    bbox_min: tuple
    bbox_max: tuple
    degenerate: int
    mesh: dict


@dataclasses.dataclass(frozen=True)
class RecordSetExport:
    """The opt-in record-set export: one summary plus one component per set."""

    summary: dict
    components: tuple[RecordSetComponentExport, ...]


def _tracked(result, track, track_faces):
    """Append the face channel to a 3-tuple result when tracking."""
    if track_faces:
        return (*result, track)
    return result


def _edge_components(triangles):
    """Connected components of ``triangles`` under shared undirected edges.

    Two triangles are connected when they share at least one edge
    ``(min(a, b), max(a, b))``.  Returns a list of triangle tuples, one
    per component, in order of first appearance (deterministic).
    """
    parent = list(range(len(triangles)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    edge_owner: dict[tuple[int, int], int] = {}
    for pos, tri in enumerate(triangles):
        for a, b in ((tri[0], tri[1]), (tri[1], tri[2]), (tri[0], tri[2])):
            key = (a, b) if a <= b else (b, a)
            owner = edge_owner.get(key)
            if owner is None:
                edge_owner[key] = pos
            else:
                union(owner, pos)
    groups: dict[int, list] = {}
    order: list[int] = []
    for pos, tri in enumerate(triangles):
        root = find(pos)
        if root not in groups:
            groups[root] = []
            order.append(root)
        groups[root].append(tri)
    return [tuple(groups[root]) for root in order]


def _build_face_groups(triangles, track: _FaceTrack) -> tuple[FaceGroup, ...]:
    """Partition the triangles into ``FaceGroup``s by face id and island.

    Each face id is split into connected components by shared edge
    (``component_id = 0, 1, ...``).  ``provenance`` is ``"record"`` only
    when the face id carries record metadata; a bare id is
    ``"segmented"`` (never an invented record).
    """
    if len(track.tri_face_ids) != len(triangles):
        raise ExportError(
            "io-error",
            f"internal error: face side channel has {len(track.tri_face_ids)} "
            f"entries for {len(triangles)} triangles",
        )
    by_face: dict[int, list] = {}
    order: list[int] = []
    for tri, face_id in zip(triangles, track.tri_face_ids):
        if face_id not in by_face:
            by_face[face_id] = []
            order.append(face_id)
        by_face[face_id].append(tri)
    groups: list[FaceGroup] = []
    for face_id in order:
        meta = track.face_meta.get(face_id) or {}
        provenance = meta.get("provenance", "record" if meta else "segmented")
        for component_id, component in enumerate(_edge_components(by_face[face_id])):
            groups.append(
                FaceGroup(
                    face_id=face_id,
                    component_id=component_id,
                    triangles=component,
                    provenance=provenance,
                    stored_normal=meta.get("stored_normal"),
                    source_marker=meta.get("source_marker"),
                    source_offset=meta.get("source_offset"),
                    rgb=meta.get("rgb"),
                )
            )
    return tuple(groups)


def export_mesh_with_faces(data):
    """Export ``data`` plus its ``FaceGroup`` side channel.

    Returns ``(summary, vertices, triangles, groups)`` where the first
    three are bit-for-bit :func:`_export_data`'s output (the tracking is
    an opt-in side channel, never a change to the mesh or summary) and
    ``groups`` partitions every triangle by face id and connected
    component.  ``provenance`` is ``"record"`` for faces decoded from a
    facet/face-GP record and ``"segmented"`` for routes that carry no
    per-face record (surface, grid, display).
    """
    summary, vertices, triangles, track = _export_data(data, track_faces=True)
    return summary, vertices, triangles, _build_face_groups(triangles, track)


def build_export_with_faces(path, out_path):
    """Export ``path`` to the PLY ``out_path`` and return the face groups.

    The PLY is exactly :func:`build_export`'s; the return is
    ``(summary, groups)`` with the side channel of
    :func:`export_mesh_with_faces`.
    """
    try:
        with open(path, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except OSError as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    try:
        summary, vertices, triangles, groups = export_mesh_with_faces(data)
    finally:
        data.close()
    try:
        with open(out_path, "wb") as fh:
            ply.write_binary_little_endian_ply(fh, vertices, triangles)
    except OSError as exc:
        raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc
    return summary, groups


def build_export(path, out_path) -> dict:
    """Export ``path``'s nested-store geometry to the PLY ``out_path``.

    Returns the summary dict (schema ``export-summary-v1``). Raises
    :class:`ExportError` on every classified failure; the PLY is written
    only after the whole store decodes, so failures leave no partial
    output.

    ``path``/``out_path`` are anything :func:`open` accepts (usually
    :class:`pathlib.Path`).
    """
    try:
        with open(path, "rb") as fh:
            data = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
    except OSError as exc:
        raise ExportError("unreadable-file", str(exc)) from exc
    try:
        summary, vertices, triangles = _export_data(data)
    finally:
        data.close()
    try:
        with open(out_path, "wb") as fh:
            ply.write_binary_little_endian_ply(fh, vertices, triangles)
    except OSError as exc:
        raise ExportError("io-error", f"cannot write {out_path}: {exc}") from exc
    return summary


#: Warning classes whose leading count is geometry NOT exported (a loss the
#: sanity gate cannot see). Degenerate-member filters drop zero-area members
#: only and are reported separately (no surface is lost).
QUALITY_DECLINED_CLASSES = (
    WARN_CURVE_ENTRY,
    WARN_EXTENDED_DECLINED,
    WARN_PRIMARY_SKIP,
    WARN_GRID_REFUSED,
    WARN_UNRESOLVED_FAMILY,
)
QUALITY_FILTERED_CLASSES = (
    WARN_EXTENDED_FILTERED,
    WARN_REPEATED_VERTEX_FILTERED,
    WARN_SURFACE_FILTERED,
    WARN_DEGENERATE,
)


def _leading_count(detail: str) -> int:
    """The count every warning detail of the quality classes starts with."""
    digits = ""
    for char in detail:
        if not char.isdigit():
            break
        digits += char
    return int(digits) if digits else 0


def quality_block(summary: dict) -> dict:
    """The structured loss/inference block the viewer badges (audit 2026-11-29).

    L2 only checks for a non-empty manifold mesh; this block names what a
    passing export lost or inferred so the UI can show it. Counts come from
    the route counters where they exist and otherwise from the leading count
    of the warning details the exporter already emits (both engines write the
    same details, so the block is covered by the fidelity harness).
    """
    counts: dict[str, int] = {}
    for warning in summary.get("warnings") or []:
        counts[warning["class"]] = counts.get(warning["class"], 0) + _leading_count(
            warning.get("detail", "")
        )
    declined = {cls: counts[cls] for cls in QUALITY_DECLINED_CLASSES if counts.get(cls)}
    guard_refused = 0
    face_gp_block = summary.get("bagrep_face_gp") or {}
    # A declared face that was not read, or that failed the gate, is lost too.
    guard_refused += face_gp_block.get("guard_refused", 0) + max(
        0, face_gp_block.get("declared_faces", 0) - face_gp_block.get("sub_records_gated", 0)
    )
    seebody_block = summary.get("seebody_gp") or {}
    guard_refused += seebody_block.get("records_total", 0) - seebody_block.get(
        "records_accepted", 0
    )
    surface_block = summary.get("surface_tessellation") or {}
    guard_refused += surface_block.get("refused", 0)
    if guard_refused:
        declined["route-records-refused"] = guard_refused
    composite_block = summary.get("composite") or {}
    if composite_block.get("relaxed_loops_declined"):
        declined["composite-relaxed-loops-declined"] = composite_block[
            "relaxed_loops_declined"
        ]
    if composite_block.get("reps_unexported"):
        declined["composite-reps-unexported"] = composite_block["reps_unexported"]
    dup_pin = counts.get(WARN_CURVE_ENTRY_EXPORTED, 0)
    grid = counts.get(WARN_GRID_MESHED, 0)
    untrimmed = surface_block.get("tessellated", 0)
    partial = bool(declined)
    inferred = bool(dup_pin or grid)
    status = (
        "partial+inferred"
        if partial and inferred
        else "partial"
        if partial
        else "inferred"
        if inferred
        else "complete"
    )
    return {
        "status": status,
        "declined": declined,
        "declined_total": sum(declined.values()),
        "filtered_degenerate": sum(
            counts.get(cls, 0) for cls in QUALITY_FILTERED_CLASSES
        ),
        "dup_pin_loops": dup_pin,
        "inferred_grid_meshes": grid,
        "untrimmed_bspline_surfaces": untrimmed,
    }


def _export_data(data, *, track_faces: bool = False):
    """Every route of :func:`_export_routes`, plus the ``quality`` block.

    With ``track_faces`` the face side channel rides as a fourth return
    value (``summary, vertices, triangles, track``); the first three are
    exactly the default call's.

    The readers walk the store in file order, so a file that keeps a stream
    in several pieces is put back in one piece first (N-265, #1147).  Byte
    offsets in the summary then refer to those bytes.
    """
    result = _export_routes(in_one_piece(data), track_faces=track_faces)
    summary = result[0]
    summary["quality"] = quality_block(summary)
    return result


def _export_routes(data, *, track_faces: bool = False):
    """Export ``data``, preferring the nested store and falling back to surfaces.

    The nested-store path is exactly ``_export_store_data`` (unchanged
    when facets exist).  When that path raises, or when it succeeds with
    zero facet triangles (the G2 P7 vertices-only family), a part whose
    ``CATPrtCont`` region carries ``a5 03 34`` surface frames is decoded
    with :mod:`catpart.geometry.surface` and exported as a tessellated
    B-spline mesh; a part with no surface frame falls to the structured
    point-grid route (:mod:`catpart.geometry.grid`, **candidate**
    connectivity).  A part with surface frames and no tessellatable
    surface raises the named ``no-evaluable-surface`` class; a part with
    grid candidates that do not triangulate, or with no grid at all,
    falls to the face-gp route (:mod:`catpart.geometry.face_gp`: the
    ``CATSurfacicRep`` patch sub-records under the CAT3DFaceGP law,
    #63 — decoded connectivity, not an inference) and from there to the
    display-carrier route (:mod:`catpart.geometry.display`:
    the decoded point cloud and law-pinned curve segments, **never** a
    surface) and keeps its original classification only when it has no
    displayable carrier.  Priority is facets > a5 surface > grid >
    face-gp patches > display carriers.
    """
    spans: list[tuple[int, int]] = []
    try:
        result = _export_store_data(data, spans, track_faces=track_faces)
    except ExportError as exc:
        return _surface_fallback(data, exc, None, spans, track_faces=track_faces)
    if result[2]:
        return result
    return _surface_fallback(data, None, result[:3], spans, track_faces=track_faces)


def _export_store_data(
    data,
    spans: list[tuple[int, int]] | None = None,
    *,
    track_faces: bool = False,
    record_sets: bool = False,
):
    """Decode ``data``'s first exportable nested store.

    Returns ``(summary, vertices, triangles)``. With several candidate
    blocks the first store passing G3's export gate wins; when all of
    them fail, the first classification is re-raised.  ``spans`` (when
    given) collects every located store body ``(body_lo, body_hi)`` in
    probe order — the display fallback walks exactly those regions, the
    same bytes the exporter already trusted.

    Store search (stage 3a #34): the ``CATStdCont`` regions carry the
    shipped law; when no ``CATStdCont`` region located a store, the
    ``CATXDocLinkCont`` regions (G1's next_block_store family) and then
    the ``CATSeeBodyCont`` regions are probed with the same law — the
    stage-3a locator recovery extension. Probing is fail-closed: a
    region probed and not matching stays as-is (``missing-geometry-
    store``), a region that matches names its probe on the span, and a
    part whose ``CATStdCont`` store located (passing or failing decode)
    never reaches the probes.
    """
    size = len(data)
    d8_outer = int.from_bytes(data[8:12], "big") if size >= 12 else 0
    blocks = store.valid_blocks(data)
    stdcont = [b for b, nm in blocks if nm == "CATStdCont"]
    xdoclink = [b for b, nm in blocks if nm == "CATXDocLinkCont"]
    seebody = [b for b, nm in blocks if nm == "CATSeeBodyCont"]
    first_error: ExportError | None = None
    located = False
    for ordinal, blk in enumerate(stdcont):
        try:
            span = store.locate_store(data, blk, blocks, d8_outer)
        except ExportError as exc:
            if first_error is None:
                first_error = exc
            continue
        if span is None:
            continue
        located = True
        if spans is not None:
            spans.append((span.body_lo, span.body_hi))
        try:
            result = _export_store(
                data, span, ordinal, track_faces=track_faces, record_sets=record_sets
            )
        except ExportError as exc:
            if first_error is None:
                first_error = _recovered_error(exc, span, data)
            continue
        return result
    if not located and first_error is None:
        # Stage 3a recovery extension (#34): probe the non-CATStdCont
        # containers, xdoclink first (G1's next_block_store family is
        # xdoc-carrying, R19), then seebody. Parts whose CATStdCont
        # store located — or whose CATStdCont header raised — never
        # reach these probes, so every pre-stage-3a classification
        # except missing-geometry-store is unchanged.
        for tag, cands in (
            (store.CONTAINER_XDOCLINK, xdoclink),
            (store.CONTAINER_SEEBODY, seebody),
        ):
            for ordinal, blk in enumerate(cands):
                try:
                    span = store.locate_store(
                        data, blk, blocks, d8_outer, container=tag
                    )
                except ExportError as exc:
                    if first_error is None:
                        first_error = exc
                    continue
                if span is None:
                    continue
                located = True
                if spans is not None:
                    spans.append((span.body_lo, span.body_hi))
                try:
                    result = _export_store(
                        data,
                        span,
                        ordinal,
                        track_faces=track_faces,
                        record_sets=record_sets,
                    )
                except ExportError as exc:
                    if first_error is None:
                        first_error = _recovered_error(exc, span, data)
                    continue
                return result
        if not located and first_error is None:
            # Stage 12 recovery extension (#34, 2026-11-13): the final
            # probe family — every remaining valid block whatever its
            # doc-type name (the corpus mass: CATBRepModeContainer,
            # CameraStartupContainer, contmeasure, ... — the stage-12
            # census measured 53 recoverable stores there, 12 of them
            # exporting through the committed laws). Same locate law,
            # same fail-closed rules, probed only when the three named
            # families found nothing; the block's own name travels on
            # the summary (``store_recovery.container_name``).
            others = [
                (b, nm) for b, nm in blocks if nm not in store.NAMED_PROBE_CONTAINERS
            ]
            for ordinal, (blk, _nm) in enumerate(others):
                try:
                    span = store.locate_store(
                        data, blk, blocks, d8_outer, container=store.CONTAINER_OTHER
                    )
                except ExportError as exc:
                    if first_error is None:
                        first_error = exc
                    continue
                if span is None:
                    continue
                located = True
                if spans is not None:
                    spans.append((span.body_lo, span.body_hi))
                try:
                    result = _export_store(
                        data,
                        span,
                        ordinal,
                        track_faces=track_faces,
                        record_sets=record_sets,
                    )
                except ExportError as exc:
                    if first_error is None:
                        first_error = _recovered_error(exc, span, data)
                    continue
                return result
        if not located and first_error is None:
            # Secondary fail-closed store-recovery pass (#810): probe
            # self-named-tail CB0001..CB__END catalogs inside valid block
            # regions (dual-catalog / unknown-version layouts). Only adopt a
            # recovered span when it exports cleanly; otherwise preserve the
            # honest missing-geometry-store refusal unchanged.
            for ordinal, span in enumerate(
                store.locate_self_named_stores(data, blocks, d8_outer)
            ):
                try:
                    result = _export_store(
                        data,
                        span,
                        ordinal,
                        track_faces=track_faces,
                        record_sets=record_sets,
                    )
                except ExportError:
                    continue
                if spans is not None:
                    spans.append((span.body_lo, span.body_hi))
                return result
        if not located and first_error is None:
            if not stdcont:
                raise ExportError(
                    "missing-geometry-store",
                    "no CATStdCont storage block in the file and no "
                    "validated nested stream store in any "
                    "CATXDocLinkCont/CATSeeBodyCont region (G1 N1: "
                    "204/1,377 dev parts carry no CATStdCont; stage-3a "
                    "probes exhausted)",
                )
            raise ExportError(
                "missing-geometry-store",
                "no validated nested stream store in any CATStdCont/"
                "CATXDocLinkCont/CATSeeBodyCont region (G1 N10 miss "
                "taxonomy: none_in_region / embedded_doc families; "
                "stage-3a probes exhausted)",
            )
    raise first_error  # all located stores failed classification


def _surface_fallback(
    data,
    original: ExportError | None,
    previous: tuple[dict, list, list] | None = None,
    spans=(),
    *,
    track_faces: bool = False,
) -> tuple[dict, list, list]:
    """The exact-surface route for a part with no facet triangles.

    ``previous`` is the store path's vertices-only success (G2 P7); it is
    returned with the display-carrier block when the part carries no
    ``a5 03 34`` frame, so the pre-surface mesh outputs stay identical.  A
    part with surface frames but none evaluating keeps the named
    ``no-evaluable-surface`` failure (the a5 path has priority over the
    grid inference and over the display carriers); a part with no surface
    frames falls through to :func:`_grid_fallback`.  An empty mesh is never
    passed off as a success.
    """
    result = surface.scan_part(data)
    if result.candidates == 0:
        return _grid_fallback(data, original, previous, spans, track_faces=track_faces)
    if result.e5_candidates:
        frame_detail = (
            f"{result.candidates - result.e5_candidates} a5 03 34 surface "
            f"frame(s) + {result.e5_candidates} E5 0xe7 surface record(s): "
        )
    else:
        frame_detail = f"{result.candidates} a5 03 34 surface frame(s): "
    if not result.has_mesh:
        raise ExportError(
            "no-evaluable-surface",
            frame_detail
            + f"{result.decoded} head-decodable, {result.evaluable} evaluable, "
            f"{result.tessellated} tessellated, {result.refused} refused "
            "(the exact B-spline battery: corner poles, finite samples, "
            "pole hull, no fold, model scale, and the chord-length band on "
            "the grammars that define it; "
            "docs/evidence/2026-11-19-surface-head.md section 5) — no "
            "surface produced a sane mesh",
        )
    vertices = list(result.vertices)
    triangles = list(result.triangles)
    stats = mesh.mesh_stats(triangles)
    if result.untrimmed_domain:
        # C4: an untrimmed B-spline patch mesh can cover far more than the
        # real face.  A decoded compact see-body mesh that closes (or that
        # has fewer boundary edges with every record read) is the trimmed
        # geometry and wins.  Property-based, never a part list.
        compact = seebody_gp.scan_part(data)
        if compact is not None and _seebody_preferred(
            compact, stats.boundary_edges
        ):
            return _seebody_export(compact, previous, track_faces=track_faces)
    if result.e5_evaluable:
        carrier_detail = (
            f"{result.evaluable - result.e5_evaluable} evaluable a5 03 34 "
            f"and {result.e5_evaluable} evaluable E5 0xe7 record(s)"
        )
    else:
        carrier_detail = f"{result.evaluable} evaluable a5 03 34 record(s)"
    warnings = [
        {
            "class": WARN_SURFACE_TESSELLATED,
            "detail": f"{result.tessellated} exact B-spline "
            f"surface(s) tessellated from {carrier_detail} on an adaptive "
            "tensor grid (maximum chord error 1e-3 of each pole-net bbox "
            "diagonal; docs/evidence/2026-11-19-surface-tessellation.md)",
        }
    ]
    if result.untrimmed_domain:
        warnings.append(
            {
                "class": WARN_UNTRIMMED_DOMAIN,
                "detail": f"{result.untrimmed_domain} of {result.tessellated} "
                "tessellated B-spline surface(s) shown over the full "
                f"parametric knot domain — {result.untrimmed_tail_bytes} "
                "record tail bytes are not interpreted and may carry "
                "trim/display data the decode never applies, so the shown "
                "mesh can exceed the trimmed region (no trim grammar is "
                "documented; docs/evidence/2026-11-21-surface-compact-head"
                ".md, docs/evidence/2026-11-22-e5-class-table.md section 7; "
                "the 2026-11-29 phase-4 audit's B-spline debt)",
            }
        )
    if result.degenerate_filtered:
        warnings.append(
            {
                "class": WARN_SURFACE_FILTERED,
                "detail": f"{result.degenerate_filtered} degenerate "
                "tessellation member triangles filtered (zero area below "
                "1e-12 of the pole-net diagonal squared, collapsed pole "
                "rows/edges at the surface's degenerate boundary) — the "
                "skips never count as degenerate-triangles (the L2 "
                "gate's rate stays 0; the member-filter law of "
                "docs/evidence/2026-11-22-e5-class-table.md)",
            }
        )
    if stats.boundary_edges:
        warnings.append(
            {
                "class": WARN_OPEN_SHELL,
                "detail": f"{stats.boundary_edges} boundary edges: every "
                "B-spline patch is an open sheet by nature, and patches "
                "are concatenated with disjoint index spaces (no topology "
                "join is attempted between records)",
            }
        )
    unused = len(vertices) - mesh.used_vertex_count(triangles, len(vertices))
    if unused:
        warnings.append(
            {
                "class": WARN_UNUSED_VERTICES,
                "detail": f"{unused} of {len(vertices)} tessellation "
                "vertices are not referenced by any exported triangle",
            }
        )
    bbox_min, bbox_max = mesh.bounding_box(vertices)
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": len(vertices),
        "triangle_count": len(triangles),
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": 0,
        "origin_kind": store.ORIGIN_KIND_BLOCK,
        "pool_group_count": 0,
        "facet_candidate_count": 0,
        "facet_record_count": 0,
        "degenerate_triangle_count": result.degenerate,
        "mesh": {
            "edge_count": stats.edge_count,
            "manifold": stats.manifold,
            "closed": stats.closed,
            "oriented": stats.oriented,
            "boundary_edge_count": stats.boundary_edges,
        },
        "surface_tessellation": {
            "block": result.block,
            "frames": result.candidates,
            "decoded": result.decoded,
            "evaluable": result.evaluable,
            "tessellated": result.tessellated,
            "refused": result.refused,
            "e5_records": result.e5_candidates,
            "e5_decoded": result.e5_decoded,
            "e5_evaluable": result.e5_evaluable,
            "e5_tessellated": result.e5_tessellated,
            "untrimmed_domain": result.untrimmed_domain,
            "untrimmed_tail_bytes": result.untrimmed_tail_bytes,
            "pole_points": result.points,
            "grid_points": len(vertices),
            "tolerance_fraction": surface.TOLERANCE_FRACTION,
            "tolerance_min": min(result.tolerances),
            "tolerance_max": max(result.tolerances),
        },
    }
    _self_check(summary)
    return _tracked(
        (summary, vertices, triangles), _segmented_track(triangles), track_faces
    )


def _grid_fallback(
    data,
    original: ExportError | None,
    previous: tuple[dict, list, list] | None,
    spans=(),
    *,
    track_faces: bool = False,
) -> tuple[dict, list, list]:
    """The structured-point-grid route for a part with no facets and no a5 frame.

    This is an **inference**: the carrier bytes pin a ``rows x cols``
    point net, and the mesh is two triangles per cell with a consistent
    winding from the station order — connectivity is *candidate*, never
    a decoded surface (the summary says so, the warning says so).  A part
    with grid candidates that no gate admits falls to the face-gp route
    (the ``CATSurfacicRep`` patch streams, #63) and from there to the
    display-carrier route: its decoded points are shown, never
    triangulated.
    """
    result = grid.scan_part(data)
    if not result.has_mesh:
        return _face_gp_fallback(
            data, original, previous, spans, result, track_faces=track_faces
        )
    vertices = list(result.vertices)
    triangles = list(result.triangles)
    stats = mesh.mesh_stats(triangles)
    warnings = [
        {
            "class": WARN_GRID_MESHED,
            "detail": f"{result.meshed} structured point grid(s) triangulated "
            f"from {result.shaped} candidate(s) on "
            f"{result.station_rows} station rows x {result.columns} sample "
            "columns in total, two triangles per cell with a consistent "
            "winding from the station order: connectivity is an INFERENCE "
            "(candidate), not a decoded surface — the carriers are "
            "row-major f64 point nets, not NURBS heads "
            "(docs/evidence/2026-11-19-grid-meshing.md)",
        }
    ]
    if result.refused:
        refusals = ", ".join(f"{reason}={count}" for reason, count in result.refusals)
        detail = (
            f"{result.refused} grid candidate(s) refused "
            f"({refusals}); their bytes were not emitted"
        )
        if result.relaxed:
            detail += (
                f"; {result.relaxed} of them recovered by the "
                "station-collapse/zero-area-skip relaxation (#59)"
            )
        warnings.append(
            {
                "class": WARN_GRID_REFUSED,
                "detail": detail,
            }
        )
    if stats.boundary_edges:
        warnings.append(
            {
                "class": WARN_OPEN_SHELL,
                "detail": f"{stats.boundary_edges} boundary edges: every "
                "grid sheet is an open sheet by nature, and grids are "
                "concatenated with disjoint index spaces (no topology "
                "join is attempted)",
            }
        )
    unused = len(vertices) - mesh.used_vertex_count(triangles, len(vertices))
    if unused:
        warnings.append(
            {
                "class": WARN_UNUSED_VERTICES,
                "detail": f"{unused} of {len(vertices)} grid vertices are "
                "not referenced by any exported triangle",
            }
        )
    bbox_min, bbox_max = mesh.bounding_box(vertices)
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": len(vertices),
        "triangle_count": len(triangles),
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": 0,
        "origin_kind": store.ORIGIN_KIND_BLOCK,
        "pool_group_count": 0,
        "facet_candidate_count": 0,
        "facet_record_count": 0,
        "degenerate_triangle_count": 0,
        "mesh": {
            "edge_count": stats.edge_count,
            "manifold": stats.manifold,
            "closed": stats.closed,
            "oriented": stats.oriented,
            "boundary_edge_count": stats.boundary_edges,
        },
        "grid_meshing": {
            "block": result.block,
            "carriers": result.carriers,
            "shaped": result.shaped,
            "meshed": result.meshed,
            "refused": result.refused,
            "relaxed": result.relaxed,
            "refusals": dict(result.refusals),
            "duplicate_grids": result.duplicate_grids,
            "station_rows": result.station_rows,
            "columns": result.columns,
            "station_monotone": result.monotone_grids,
            "points": result.points,
            "connectivity": grid.CONNECTIVITY,
        },
    }
    _self_check(summary)
    return _tracked(
        (summary, vertices, triangles), _segmented_track(triangles), track_faces
    )


def _face_gp_fallback(
    data, original, previous, spans, grid_scan, *, track_faces: bool = False
) -> tuple[dict, list, list]:
    """The ``CATSurfacicRep`` patch-stream route for a part with no facets,
    no a5 frame and no triangulable grid (#63).

    The record's ``0x51`` patch sub-records decode under the CAT3DFaceGP
    law (:mod:`catpart.geometry.face_gp` — decoded connectivity under
    the approved design's strict per-sub-record gate: byte-exact
    closure, mult-3 in-bounds indices, no repeated-index triangle,
    self-manifold; the gated members fold in order under the unordered
    dedup and the incremental ``_mesh_safe`` guard).  A part whose
    gated sub-records fold into a non-empty manifold mesh exports it —
    the declared point arrays are the vertices, source label
    ``bagrep-face-gp`` — replacing the store path's vertices-only
    success when there is one (triangles carry strictly more
    information than the empty-mesh vertices-only export).  A part with
    no gated sub-records, no clean declared array or no folded triangle
    falls through to the display-carrier route with its summary
    unchanged: every pre-face-gp output is byte-identical.
    """
    scan = face_gp.scan_part(data)
    if scan is None:
        return _seebody_fallback(
            data, original, previous, spans, grid_scan, track_faces=track_faces
        )

    vertices = list(scan.vertices)
    triangles = list(scan.triangles)
    stats = mesh.mesh_stats(triangles)
    warnings = list(previous[0]["warnings"]) if previous is not None else []
    warnings.append(
        {
            "class": WARN_FACE_GP_MESHED,
            "detail": face_gp.warning_detail(scan),
        }
    )
    if scan.dedup_dropped:
        warnings.append(
            {
                "class": WARN_DEDUP,
                "detail": f"{scan.dedup_dropped} duplicate unordered "
                "triangles dropped in the face-gp assembly (the same "
                "three vertex indices re-listed by a later sub-record; "
                "first copy wins, its winding kept — the composite "
                "stage-15 dedup lever, #63)",
            }
        )
    if grid_scan.has_candidates and grid_scan.refused:
        refusals = ", ".join(
            f"{reason}={count}" for reason, count in grid_scan.refusals
        )
        warnings.append(
            {
                "class": WARN_GRID_REFUSED,
                "detail": f"{grid_scan.refused} of {grid_scan.shaped} "
                f"structured grid candidate(s) refused ({refusals}); no "
                "triangle was emitted and their points are displayed as "
                "carriers (docs/evidence/2026-11-19-no-surface-fallback.md)",
            }
        )
    if stats.boundary_edges:
        warnings.append(
            {
                "class": WARN_OPEN_SHELL,
                "detail": f"{stats.boundary_edges} boundary edges: the "
                "mesh is a manifold but not closed (G3 F6: sheet-like "
                "open shells are legitimate geometry, and patch streams "
                "are concatenated with disjoint index spaces — no "
                "topology join is attempted between records)",
            }
        )
    unused = len(vertices) - mesh.used_vertex_count(triangles, len(vertices))
    if unused:
        warnings.append(
            {
                "class": WARN_UNUSED_VERTICES,
                "detail": f"{unused} of {len(vertices)} bagrep face-gp "
                "vertices are not referenced by any exported triangle",
            }
        )

    bbox_min, bbox_max = mesh.bounding_box(vertices)
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": len(vertices),
        "triangle_count": len(triangles),
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": 0,
        "origin_kind": store.ORIGIN_KIND_BLOCK,
        "pool_group_count": 0,
        "facet_candidate_count": 0,
        "facet_record_count": 0,
        "degenerate_triangle_count": 0,
        "mesh": {
            "edge_count": stats.edge_count,
            "manifold": stats.manifold,
            "closed": stats.closed,
            "oriented": stats.oriented,
            "boundary_edge_count": stats.boundary_edges,
        },
        "bagrep_face_gp": {
            "source": face_gp.SOURCE,
            "records": scan.records,
            "sub_records": scan.sub_records,
            "sub_records_gated": scan.sub_records_gated,
            "guard_refused": scan.guard_refused,
            "dedup_dropped": scan.dedup_dropped,
            "sub_records_counter": scan.sub_records_counter,
            "sub_records_counter_gated": scan.sub_records_counter_gated,
            "declared_faces": scan.declared_faces,
        },
    }
    _self_check(summary)
    track = (
        _FaceTrack(list(scan.tri_face_ids), dict(scan.face_meta))
        if len(scan.tri_face_ids) == len(triangles)
        else _segmented_track(triangles)
    )
    return _tracked((summary, vertices, triangles), track, track_faces)


def _seebody_export(
    scan,
    previous,
    *,
    track_faces: bool = False,
    grid_scan=None,
) -> tuple[dict, list, list]:
    """Build the export of one decoded compact see-body scan."""
    vertices = list(scan.vertices)
    triangles = list(scan.triangles)
    stats = mesh.mesh_stats(triangles)
    warnings = list(previous[0]["warnings"]) if previous is not None else []
    warnings.append(
        {
            "class": WARN_SEEBODY_GP_MESHED,
            "detail": seebody_gp.warning_detail(scan),
        }
    )
    if grid_scan is not None and grid_scan.has_candidates and grid_scan.refused:
        refusals = ", ".join(
            f"{reason}={count}" for reason, count in grid_scan.refusals
        )
        warnings.append(
            {
                "class": WARN_GRID_REFUSED,
                "detail": f"{grid_scan.refused} of {grid_scan.shaped} "
                f"structured grid candidate(s) refused ({refusals}); no "
                "triangle was emitted and their points are displayed as "
                "carriers (docs/evidence/2026-11-19-no-surface-fallback.md)",
            }
        )
    if stats.boundary_edges:
        warnings.append(
            {
                "class": WARN_OPEN_SHELL,
                "detail": f"{stats.boundary_edges} boundary edges: the "
                "mesh is a manifold but not closed (G3 F6: sheet-like "
                "open shells are legitimate geometry, and compact "
                "see-body nodes are concatenated with disjoint index "
                "spaces — no topology join is attempted)",
            }
        )
    unused = len(vertices) - mesh.used_vertex_count(triangles, len(vertices))
    if unused:
        warnings.append(
            {
                "class": WARN_UNUSED_VERTICES,
                "detail": f"{unused} of {len(vertices)} compact see-body "
                "vertices are not referenced by any exported triangle",
            }
        )

    bbox_min, bbox_max = mesh.bounding_box(vertices)
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": len(vertices),
        "triangle_count": len(triangles),
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": 0,
        "origin_kind": store.ORIGIN_KIND_BLOCK,
        "pool_group_count": 0,
        "facet_candidate_count": 0,
        "facet_record_count": 0,
        "degenerate_triangle_count": 0,
        "mesh": {
            "edge_count": stats.edge_count,
            "manifold": stats.manifold,
            "closed": stats.closed,
            "oriented": stats.oriented,
            "boundary_edge_count": stats.boundary_edges,
        },
        "seebody_gp": {
            "source": seebody_gp.SOURCE,
            "nodes": scan.nodes,
            "full_write_nodes": scan.full_write_nodes,
            "records_total": scan.records_total,
            "records_exact_close": scan.records_exact_close,
            "records_accepted": scan.records_accepted,
            "degenerate_filtered": scan.degenerate_filtered,
            "native_color_count": len(set(scan.tri_colors)),
        },
    }
    _self_check(summary)
    track = _FaceTrack(list(scan.tri_face_ids), dict(scan.face_meta))
    return _tracked((summary, vertices, triangles), track, track_faces)


def _seebody_preferred(scan, surface_boundary_edges: int) -> bool:
    """Whether a compact see-body mesh should win over an untrimmed surface mesh.

    Measured property, never a part list: a mesh that closes wins; an open
    one wins only when every declared record was read and accepted (no
    face lost) and it has fewer boundary edges than the mesh it replaces.
    """
    if not scan.triangles:
        return False
    stats = mesh.mesh_stats(scan.triangles)
    if stats.boundary_edges == 0:
        return True
    return (
        scan.records_accepted == scan.records_total
        and stats.boundary_edges < surface_boundary_edges
    )


def _seebody_fallback(
    data, original, previous, spans, grid_scan, *, track_faces: bool = False
) -> tuple[dict, list, list]:
    """The compact CATSeeBodyCont face-GP route (W26, 2026-11-24).

    The official ``empty-mesh`` parts carry a declared vertex region with
    a 2-bit LCP table and ``0x51``/``0x50`` face records under the
    CAT3DFaceGP law (:mod:`catpart.geometry.seebody_gp`), but no 01 06
    pool for the composite route and no ``CATSurfacicRep`` span for the
    face-gp route.  A part whose compact nodes walk exact and whose
    gated records fold into a non-empty manifold mesh exports it —
    source label ``seebody-compact-face-gp`` — replacing the store
    path's vertices-only success when there is one.  A part with no
    walk-exact compact node or no folded triangle falls through to the
    display-carrier route with its summary unchanged.
    """
    scan = seebody_gp.scan_part(data)
    if scan is None:
        return _display_fallback(
            data, original, previous, spans, grid_scan, track_faces=track_faces
        )
    return _seebody_export(scan, previous, track_faces=track_faces, grid_scan=grid_scan)


def _display_fallback(
    data, original, previous, spans, grid_scan, *, track_faces: bool = False
) -> tuple[dict, list, list]:
    """Display the decoded carriers of a part with no surface, or fail.

    The last rung: the part has no facet triangles, no evaluable ``a5 03
    34`` surface, and no triangulable grid.  Its decoded carriers — the
    3-divisible f64 point runs (profiles, limit boxes, sub-grid arrays),
    the store path's pool when it succeeded vertices-only, and the
    ``33 3X`` curve records inside the located store bodies and the
    ``CATPrtCont`` regions — are returned as ``points`` (flat f32 xyz) and
    ``curve_segments`` (flat pairs of point indices, only where the
    ``33 32`` law pins ``P -> P+Q`` or a ``01 01`` polyline record's
    references resolve in a clean pool, N-603) on the summary's
    ``no_surface_display`` block.  Nothing is triangulated, welded or
    joined.  A part with no displayable carrier keeps its pre-display
    classification (``original``), or its vertices-only success when the
    store path returned one.  When the summary is emitted and the part's
    bytes carry the feature/spec tree (the length-framed ``CATPrtCont``
    feature-type names, the w4 lever), the additive ``feature_tree``
    block rides on it — a name census labeled ``feature-tree-only``:
    no triangle, no point, no segment comes from it and the honest open
    rate does not credit it.
    """
    previous_vertices = list(previous[1]) if previous is not None else []
    scan = display.scan_part(data, spans, previous_vertices)
    planar_body = e5_planar.decode(data)
    brep_route = WARN_E5_PLANAR_BODY_MESHED
    if planar_body is None:
        # Early-V5 parts keep the B-rep as a b3 record chain.
        planar_body = early_brep.decode(data)
        brep_route = WARN_EARLY_BREP_BODY_MESHED
    if planar_body is None:
        # Older V5 parts without an E5 store keep the B-rep in length-framed
        # CATPrtCont records.
        planar_body = framed_brep.decode(data)
        brep_route = WARN_FRAMED_BREP_BODY_MESHED
    if planar_body is not None:
        tree = display.scan_feature_tree(data)
        summary, _, _ = _display_summary(previous, scan, tree, grid_scan)
        summary["warnings"] = [
            warning
            for warning in summary["warnings"]
            if warning["class"] != WARN_NO_SURFACE_DISPLAY
        ]
        if brep_route == WARN_EARLY_BREP_BODY_MESHED:
            brep_detail = (
                f"the largest early-V5 b3-chained B-rep body ({len(planar_body.face_ids)} "
                "class-0 faces) framed into E5 records and decoded through "
                "class-0xc8/0xc9/0xca surface records, bounded class-0x96/0xa0/0x9b "
                "p-curves and class-0xff edge-use vertex IDs; the resulting shell is "
                "closed, manifold and oriented (docs/evidence/2026-12-21-c810-early-brep.md)"
            )
        elif brep_route == WARN_FRAMED_BREP_BODY_MESHED:
            brep_detail = (
                f"the largest length-framed CATPrtCont B-rep body ({len(planar_body.face_ids)} "
                "class-0 faces) translated into E5 records and decoded through "
                "class-0xc8/0xc9/0xca surface records, bounded class-0x96/0xa0/0x9b "
                "p-curves and class-0xff edge-use vertex IDs; the resulting shell is "
                "closed, manifold and oriented (docs/evidence/2026-12-23-dyn-935-framed-solids.md)"
            )
        else:
            brep_detail = (
                f"the largest directly linked E5 face body ({len(planar_body.face_ids)} "
                "class-0 faces) decoded through class-0xc8/0xc9/0xca surface "
                "records, bounded class-0x96/0xa0/0x9b p-curves and class-0xff edge-use vertex IDs; "
                "the resulting shell is closed, manifold and oriented "
                "(docs/evidence/2026-12-11-e5-planar-body.md)"
            )
        summary["warnings"].append(
            {
                "class": brep_route,
                "detail": brep_detail,
            }
        )
        vertices = list(planar_body.vertices)
        triangles = list(planar_body.triangles)
        stats = mesh.mesh_stats(triangles)
        summary.update(
            {
                "vertex_count": len(vertices),
                "triangle_count": len(triangles),
                "bounding_box": {
                    "min": mesh.bounding_box(vertices)[0],
                    "max": mesh.bounding_box(vertices)[1],
                },
                "degenerate_triangle_count": 0,
                "mesh": {
                    "edge_count": stats.edge_count,
                    "manifold": stats.manifold,
                    "closed": stats.closed,
                    "oriented": stats.oriented,
                    "boundary_edge_count": stats.boundary_edges,
                },
                "e5_planar_body": {
                    "body_id": planar_body.body_id,
                    "face_ids": list(planar_body.face_ids),
                    "connectivity": "decoded-edge-use-vertex-ids",
                    "body_selection": "unique-largest-linked-body",
                    "planar_faces_convex": planar_body.planar_faces_convex,
                },
            }
        )
        _self_check(summary)
        track = _FaceTrack(list(planar_body.triangle_face_ids), {})
        return _tracked((summary, vertices, triangles), track, track_faces)
    if not scan.has_carriers:
        if previous is not None:
            return _tracked(previous, _segmented_track(previous[2]), track_faces)
        raise original
    tree = display.scan_feature_tree(data)
    result = _display_summary(previous, scan, tree, grid_scan)
    return _tracked(result, _segmented_track(result[2]), track_faces)


def _display_summary(previous, scan, tree, grid_scan) -> tuple[dict, list, list]:
    """Build the display fallback's summary (the carriers' block, the
    optional additive ``feature_tree`` block, the shared shape)."""
    flat_points = [value for point in scan.points for value in point]
    flat_segments = [index for pair in scan.segments for index in pair]
    warnings = list(previous[0]["warnings"]) if previous is not None else []
    warnings.append(
        {
            "class": WARN_NO_SURFACE_DISPLAY,
            "detail": f"no surface decoded: {len(scan.points)} decoded "
            f"carrier points, {len(scan.segments)} law-pinned curve "
            "segments — the 3-divisible f64 point runs, the store pool "
            "when it exists, the 33 3X record centers, and the bag-rep "
            f"count-framed f32 arrays ({scan.bagrep_points} points in "
            f"{scan.bagrep_arrays} array(s), source bagrep-f32-points); a "
            "segment only where the 33 32 [P][Q][P]+|Q| laws hold. This "
            "is a faithful display of the decoded carriers, not a "
            "surface reconstruction: no triangle is emitted, no point is "
            "welded and no connectivity is inferred "
            "(docs/evidence/2026-11-19-no-surface-fallback.md, "
            "docs/evidence/2026-11-19-bagrep.md)",
        }
    )
    if scan.polyline_segments:
        # Additive, only where a list resolved: the sentence above names
        # the 33 32 law as the only segment source, which stays true on
        # every part without a resolved 01 01 record.
        warnings[-1]["detail"] += (
            f"; plus {scan.polyline_segments} segments from "
            f"{scan.polyline_records - scan.polyline_skipped} 01 01 "
            "polyline records whose references are read as the clean "
            "pool's lexicographic ranks (E3 grammar; F2 numbering, a "
            "candidate reading for these lists, dyn-829)"
        )
    if grid_scan.has_candidates and grid_scan.refused:
        refusals = ", ".join(
            f"{reason}={count}" for reason, count in grid_scan.refusals
        )
        warnings.append(
            {
                "class": WARN_GRID_REFUSED,
                "detail": f"{grid_scan.refused} of {grid_scan.shaped} "
                f"structured grid candidate(s) refused ({refusals}); no "
                "triangle was emitted and their points are displayed as "
                "carriers (docs/evidence/2026-11-19-no-surface-fallback.md)",
            }
        )
    display_block = {
        "block": scan.block,
        "kind": display.KIND,
        "surface": display.SURFACE,
        "label": scan.label,
        "points": flat_points,
        "curve_segments": flat_segments,
        "point_count": len(scan.points),
        "curve_segment_count": len(scan.segments),
        "regions": scan.regions,
        "pool_points": scan.pool_points,
        "point_runs": scan.point_runs,
        "run_points": scan.run_points,
        "curve_records": scan.curve_records,
        "decoded_curve_records": scan.decoded_curve_records,
        "skipped_curve_records": scan.skipped_curve_records,
        "curve_points": scan.curve_points,
        "line_records": scan.line_records,
        "families": {f"33 {family:02x}": count for family, count in scan.families},
        # The non-empty carrier sources behind the points; the bag-rep
        # arrays are coordinates only (no face list — R-BAG's measured
        # negative for the mesh lever, docs/evidence/2026-11-19-bagrep.md).
        "sources": list(scan.sources),
        "bagrep_regions": scan.bagrep_regions,
        "bagrep_arrays": scan.bagrep_arrays,
        "bagrep_floats": scan.bagrep_floats,
        "bagrep_points": scan.bagrep_points,
        "bagrep_skipped": scan.bagrep_skipped,
    }
    if grid_scan.has_candidates:
        display_block["grid_shaped"] = grid_scan.shaped
        display_block["grid_refusals"] = dict(grid_scan.refusals)

    tree_block = tree.block() if tree is not None else None

    if previous is not None:
        summary = dict(previous[0])
        summary["warnings"] = warnings
        summary["no_surface_display"] = display_block
        if tree_block is not None:
            summary["feature_tree"] = tree_block
        _self_check(summary)
        return summary, previous[1], previous[2]

    if scan.points:
        bbox_min, bbox_max = mesh.bounding_box(list(scan.points))
    else:
        # no decoded carrier point (an empty display): the zero box
        # (finite, min <= max — the L2 plausibility check passes)
        bbox_min = [0.0, 0.0, 0.0]
        bbox_max = [0.0, 0.0, 0.0]
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": 0,
        "triangle_count": 0,
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": 0,
        "origin_kind": store.ORIGIN_KIND_BLOCK,
        "pool_group_count": 0,
        "facet_candidate_count": 0,
        "facet_record_count": 0,
        "degenerate_triangle_count": 0,
        "mesh": {
            "edge_count": 0,
            "manifold": True,
            "closed": True,
            "oriented": True,
            "boundary_edge_count": 0,
        },
        "no_surface_display": display_block,
    }
    if tree_block is not None:
        summary["feature_tree"] = tree_block
    _self_check(summary)
    return summary, [], []


def _recovered_error(exc: ExportError, span: store.StoreSpan, data) -> ExportError:
    """Record the recovery provenance on a recovered store's failure.

    A store recovered by the stage-3a/stage-12 extensions (a
    non-``CATStdCont`` probe, or a relaxed tail law) that then fails
    the decode keeps its classification with the probe/law named in
    the detail; a store the shipped law located passes through
    unchanged. The stage-12 ``other-container`` family also names the
    block's doc-type name.
    """
    if (
        span.container == store.CONTAINER_STDCONT
        and span.tail_law == store.TAIL_LAW_SHIPPED
    ):
        return exc
    where = f"{span.container} probe"
    if span.container == store.CONTAINER_OTHER:
        name = store.block_name(data, span.block_start)[0]
        where = f"{span.container} ({name}) probe"
    return ExportError(
        exc.error_class,
        f"{exc.detail} [store recovered via the {where}, {span.tail_law} tail law]",
    )


def _store_recovery_record(data, span: store.StoreSpan) -> dict | None:
    """The ``store_recovery`` summary record for a recovered store
    (stage 3a/stage-12 provenance, emitted on BOTH decode paths — the
    stage-12 corpus passes are the first recovered stores to export
    through the composite path). ``None`` on stores the shipped law
    located."""
    if (
        span.container == store.CONTAINER_STDCONT
        and span.tail_law == store.TAIL_LAW_SHIPPED
    ):
        return None
    recovery = {
        "container": span.container,
        "tail_law": span.tail_law,
    }
    if span.container == store.CONTAINER_OTHER:
        recovery["container_name"] = store.block_name(data, span.block_start)[0]
    return recovery


def _export_store(
    data, span, ordinal: int, *, track_faces: bool = False, record_sets: bool = False
) -> tuple[dict, list, list] | RecordSetExport:
    """Decode one store span through G3's export gate.

    With ``track_faces`` the face side channel is the fourth return value
    (see :func:`export_mesh_with_faces`); the first three are exactly the
    default call's.  With ``record_sets`` the opt-in dyn-77 pilot returns a
    :class:`RecordSetExport` instead of a single mesh; the default call
    never sets it.
    """
    groups, kinds = pool.scan_pool_groups(data, span.body_lo, span.body_hi)
    if record_sets:
        return _export_record_sets(data, span, ordinal, groups)
    if pool.has_composite_space(kinds):
        # G6 stage 2c (#34): composite stores decode under the recovered
        # merge law (the pool + the list node's decoded points, M2b).
        # The decode is fail-closed: a store the law does not cover
        # keeps its undecoded-variant classification with the specific
        # gap named (small-form-only; big-form = U3, unabsorbed pools,
        # law-failing records).
        return _export_composite_store(
            data, span, ordinal, groups, kinds, track_faces=track_faces
        )
    flat = [v for g in groups for v in g.vertices]
    if not flat:
        return _unrouted_element_space(
            data,
            span,
            ordinal,
            groups,
            kinds,
            # W8: the no-pool classification routes through the
            # unclassified signature law — a body with no pinned payload
            # marker of any kind names ``empty-geometry-store``; any
            # other body keeps the original ``undecoded-variant`` error
            # verbatim (fail-closed; the second-chance route below is
            # untouched).
            unclassified.no_pool_error(data, span, kinds),
            track_faces=track_faces,
        )
    lex = facets.reference_order(data, span.body_lo, span.body_hi, flat)
    # The store-width context is bounded to the clean store class (#35,
    # 2026-11-10): composite stores never reach this line — they took
    # the composite path above — so the class knowledge this decode
    # already performed is always "clean" here.
    scan = facets.scan_facets(
        data,
        span.body_lo,
        span.body_hi,
        clean_store=True,
    )
    # The short-form walk above only discovers 4-byte headers.  The SAME
    # store body can carry multi-primitive records with 5/6-byte headers
    # (0x43/45/46/4b/4d/4e/47/4f); the composite reader already decodes
    # them, so reuse it instead of copying its law.  Its accepted spans
    # never overlap a short record this walk shipped.
    short_spans = tuple((rec.offset, rec.end) for rec in scan.records)
    extended, _ = composite.parse_extended_facet_records(
        data,
        span.body_lo,
        span.body_hi,
        element_count=len(flat),
        elements=[(0, flat[i]) for i in lex],
        shipped_spans=short_spans,
    )
    unread = composite.unread_headers(
        data,
        span.body_lo,
        span.body_hi,
        (*short_spans, *((rec.offset, rec.end) for rec in extended)),
    )
    scan = dataclasses.replace(
        scan,
        candidates=len(scan.records) + len(extended) + unread,
        extended=tuple(extended),
        unresolved_candidates=unread,
    )
    beyond = max((max(rec.refs, default=-1) for rec in scan.records), default=-1)
    if beyond >= len(flat):
        return _unrouted_element_space(
            data,
            span,
            ordinal,
            groups,
            kinds,
            ExportError(
                "undecoded-variant",
                f"facet references beyond the pool: max ref {beyond} >= pool "
                f"size {len(flat)} (G3 open question 2 — a further element "
                "source or a second pool form; no guessing)",
            ),
            track_faces=track_faces,
        )
    if unread and composite.declares_more_elements(data, span, len(flat)):
        # The store declares more elements than its pool holds and the
        # clean reader left records unread: their references may point past
        # the pool.  The composite decode gets the store; where its law does
        # not cover it, the clean mesh stands (N-265, #1147).
        try:
            return _export_composite_store(
                data,
                span,
                ordinal,
                groups,
                kinds,
                allow_unrouted_elements=True,
                track_faces=track_faces,
            )
        except ExportError:
            pass
    if track_faces:
        soup, tri_face_ids, face_meta = facets.decode_soup_with_faces(flat, lex, scan)
    else:
        soup = facets.decode_soup(flat, lex, scan)

    # No guard looks at the short records of a clean store, so a facet that
    # the file lists twice reaches the mesh twice.  The composite route's
    # stage-15 law applies here too: it acts only on a mesh that is not
    # manifold, and only when the result is manifold (#1196).  A clean store
    # has one index space, so the key is the index and not the position: the
    # wall that two boxes share is two facets, and both stay.  When a repeat
    # made the guard refuse an extended record, the mesh without the repeat
    # still has that hole, so the store keeps its triangles and fails L2.
    stats = mesh.mesh_stats(list(soup.triangles))
    dedup: dict = {"_tri_face_ids": tri_face_ids} if track_faces else {}
    if not stats.manifold and not soup.extended_refused:
        kept = composite._apply_unordered_dedup(soup.triangles, dedup)
        if len(kept) < len(soup.triangles):
            soup = dataclasses.replace(soup, triangles=tuple(kept))
            stats = mesh.mesh_stats(kept)
            if track_faces:
                tri_face_ids = dedup["_tri_face_ids"]

    warnings = _dedup_warnings(dedup)
    if soup.degenerate_skipped:
        warnings.append(
            {
                "class": WARN_DEGENERATE,
                "detail": f"{soup.degenerate_skipped} degenerate strip "
                "triangles skipped (G3 F7 export convention)",
            }
        )
    if not soup.triangles:
        if scan.candidates == 0:
            # G2 P7: pools can exist without connectivity — vertices only.
            warnings.append(
                {
                    "class": WARN_NO_FACETS,
                    "detail": "pool with no facet header candidates in the "
                    "store body (G2 P7: pools can exist without "
                    "connectivity); vertices exported without faces",
                }
            )
        else:
            raise ExportError(
                "undecoded-variant",
                "no exportable facet content: "
                f"{scan.candidates} header candidates, "
                f"{scan.unresolved_candidates} unparseable (gap variant "
                "content), skipped record markers "
                f"{_marker_names(scan.skipped_markers)} — none of the "
                "pinned families (0x4a/0x42 strips, 0x4c polygons) "
                "produced a triangle (G3 open questions 3-5)",
            )

    if soup.triangles and stats.boundary_edges:
        warnings.append(
            {
                "class": WARN_OPEN_SHELL,
                "detail": f"{stats.boundary_edges} boundary edges: the "
                "mesh is a manifold but not closed (G3 F6: sheet-like "
                "open shells are legitimate geometry, 10/76 clean-store "
                "soups)",
            }
        )
    if soup.triangles:
        unused = len(flat) - mesh.used_vertex_count(list(soup.triangles), len(flat))
        if unused:
            warnings.append(
                {
                    "class": WARN_UNUSED_VERTICES,
                    "detail": f"{unused} of {len(flat)} pool vertices are "
                    "not referenced by any exported triangle",
                }
            )
    if scan.skipped_markers or scan.unresolved_candidates:
        warnings.append(
            {
                "class": WARN_UNRESOLVED_FAMILY,
                "detail": f"{scan.unresolved_candidates} unparseable "
                "facet header candidates; unexported families: "
                f"{_marker_names(scan.skipped_markers) or 'none'} "
                "(G3 open questions 3-5; in-pool loops of these markers "
                "still decode under the structural strip reading, without "
                "the pinned winding check)",
            }
        )

    if soup.extended_refused:
        warnings.append(
            {
                "class": WARN_EXTENDED_DECLINED,
                "detail": f"{soup.extended_refused} extended-header "
                "records declined by the manifold guard",
            }
        )

    bbox_min, bbox_max = mesh.bounding_box(flat)
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": len(flat),
        "triangle_count": len(soup.triangles),
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": ordinal,
        "origin_kind": span.origin_kind,
        "pool_group_count": len(groups),
        "facet_candidate_count": scan.candidates,
        "facet_record_count": len(scan.records) + len(scan.extended),
        "degenerate_triangle_count": soup.degenerate_skipped,
        "mesh": {
            "edge_count": stats.edge_count,
            "manifold": stats.manifold,
            "closed": stats.closed,
            "oriented": stats.oriented,
            "boundary_edge_count": stats.boundary_edges,
        },
    }
    if (
        span.container != store.CONTAINER_STDCONT
        or span.tail_law != store.TAIL_LAW_SHIPPED
    ):
        # Stage 3a (#34): the store was recovered — name the probe and
        # the tail law on the summary (additive; absent on stores the
        # shipped law located). Stage 12 (#34): the other-container
        # family also names the block's doc-type name; the same record
        # emits on the composite path (_export_composite_store — the
        # stage-12 corpus passes are recovered composite stores).
        summary["store_recovery"] = _store_recovery_record(data, span)
    _self_check(summary)
    result = (summary, flat, list(soup.triangles))
    if track_faces:
        return (*result, _FaceTrack(list(tri_face_ids), face_meta))
    return result


def _unrouted_element_space(
    data, span, ordinal: int, groups, kinds, original, *, track_faces: bool = False
):
    """The stage-13 second-chance element-space route (#34, 2026-11-13).

    Fires ONLY where the clean path was about to raise the no-pool
    error (G2 P8: no ``01 06`` vertex pool decoded) or the refs-beyond
    error (G3 open question 2: facet references beyond the pool) —
    the two failure classes the stage-13 census measured.  A store
    whose body carries a token-bearing list node is routed through the
    UNCHANGED composite decode (``allow_unrouted_elements`` skips only
    the marker-routing check; the stage-13 finding: the element space
    beyond the pool IS the list node's point region, the composite
    structure without its markers — docs/evidence/
    2026-11-13-stage13-elementspace.md sections 2-3).  Every store the
    route does not cover re-raises the ORIGINAL clean-path error
    unchanged (fail-closed, row-identical); every previously-exporting
    store returned before this function existed.
    """
    try:
        return _export_composite_store(
            data,
            span,
            ordinal,
            groups,
            kinds,
            allow_unrouted_elements=True,
            track_faces=track_faces,
        )
    except ExportError:
        raise original from None


def _dedup_warnings(info: dict) -> list[dict]:
    """The outcome of the stage-15 dedup, as warnings of the export summary."""
    warnings = []
    if info.get("unordered_dedup_dropped"):
        warnings.append(
            {
                "class": WARN_DEDUP,
                "detail": f"{info['unordered_dedup_dropped']} duplicate "
                "triangles dropped under the unordered-triangle dedup "
                "law (#34, stage-15 2026-11-13, review F1 family; "
                "COORDINATE identity 2026-11-18): the same three vertex "
                "POSITIONS re-written from a second record/loop or by a "
                "later rep re-listing an earlier rep's facet (opposite "
                "winding or a disjoint index space — the writer "
                "re-listed the facet; territory overlap 0); the emitted "
                "mesh was not-manifold and the deduplicated mesh is "
                "manifold, so the later copies dropped (the earliest "
                "emission unit's copy kept; the drop is area-preserving "
                "by construction — identical coordinates, identical "
                "area; degenerate skips untouched)",
            }
        )
    if info.get("unordered_dedup_declined"):
        warnings.append(
            {
                "class": WARN_DEDUP_DECLINED,
                "detail": f"{info['unordered_dedup_declined']} duplicate "
                "triangles found (the review F1 mechanism) but their "
                "removal leaves the mesh not-manifold — the dedup "
                "declined fail-closed and the emitted triangles are "
                "kept verbatim (the over-use joins distinct triangles; "
                "the L2 gate records not-manifold)",
            }
        )
    return warnings


def _export_composite_store(
    data,
    span,
    ordinal: int,
    groups,
    kinds,
    allow_unrouted_elements=False,
    *,
    track_faces: bool = False,
):
    """Decode one composite store span under the identity law.

    The G6 stage-3d integration (#34, 2026-11-11): the list node's
    point region decodes through the deterministic 2-bit table walk
    (both forms), facet/edge references resolve as 0-based element
    indices in region order (M2b identity — no sigma search; the
    stage-2c shift-profile solver is superseded), and vertices are the
    written points (the pool is re-listed verbatim on every store the
    law decodes).  Fail-closed: any law gap raises
    ``undecoded-variant`` with the specific reason from
    :func:`composite.decode_composite_store` (layout, walk-exact,
    non-finite coordinates, unabsorbed pool, references beyond the
    element space).  Loops referencing skip slots (curve entries, U4)
    are not exported — their coordinates are not pinned — and surface
    as the ``curve-entry-loops-unexported`` warning; the dup-pin weld is
    the one exception (composite.py; stage-10 2026-11-12, made a PER
    LOOP decision 2026-11-18): each such loop that is fully pinnable
    (every skip slot has a preceding written element) and
    battery-supported (its record carries no normal, or the dup-pinned
    coordinates are coplanar at 2e-3) exports and surfaces as
    ``curve-entry-loops-exported-dup-pin``; refused loops stay counted
    as unexported.  A not-manifold assembled
    mesh whose duplicate unordered index triples resolve it drops the
    later copies (``duplicate-triangles-deduped``; the stage-15 law,
    review F1 family) — a store whose duplicates do not resolve the
    over-use keeps its emitted triangles and surfaces
    ``duplicate-triangles-dedup-declined``.

    ``allow_unrouted_elements`` (stage 13 #34, 2026-11-13) is the
    second-chance element-space route from the clean path's no-pool and
    refs-beyond failure points (``_unrouted_element_space``): it skips
    only decode_composite_store's marker-routing check — every other
    gate is the landed law.
    """
    points, triangles, degenerate, info = composite.decode_composite_store(
        data,
        span,
        groups,
        kinds,
        allow_unrouted_elements=allow_unrouted_elements,
        track_faces=track_faces,
    )
    track = None
    if track_faces:
        track = _FaceTrack(
            list(info.pop("_tri_face_ids", ())),
            dict(info.pop("_face_meta", {})),
        )
    stats = mesh.mesh_stats(list(triangles))
    warnings = []
    if degenerate:
        warnings.append(
            {
                "class": WARN_DEGENERATE,
                "detail": f"{degenerate} degenerate strip triangles "
                "skipped (G3 F7 export convention, composite decode)",
            }
        )
    if info.get("loops_curve_entry"):
        warnings.append(
            {
                "class": WARN_CURVE_ENTRY,
                "detail": f"{info['loops_curve_entry']} facet loops "
                "reference skip slots (curve entries): their coordinates "
                "live in the curve records (U4, open) so those loops are "
                "not exported — no guessing; the store's other loops "
                "export under the identity mapping",
            }
        )
    if info.get("curve_entry_law"):
        warnings.append(
            {
                "class": WARN_CURVE_ENTRY_EXPORTED,
                "detail": f"{info['loops_curve_entry_exported']} facet "
                "loops referencing skip slots (curve entries) exported "
                "under the dup-pin law (#34; stage-10 2026-11-12, made "
                "per loop 2026-11-18): each loop was fully pinnable, "
                "battery-supported (its record carries no normal, or "
                "the dup-pinned coordinates are coplanar at 2e-3) and "
                "mesh-safe (its triangles keep the assembled mesh "
                "manifold), so its skip slots are welded to the written "
                "vertex of the immediately preceding written element "
                "(no new vertices — the U4-D dup law); loops the "
                "battery or mesh guard refuses stay unexported and "
                "counted under curve-entry-loops-unexported",
            }
        )
    if info.get("extended_header_declined"):
        warnings.append(
            {
                "class": WARN_EXTENDED_DECLINED,
                "detail": f"{info['extended_header_declined']} "
                "extended-header records (0x47/0x4f) declined: their "
                "triangles would push an undirected edge past two uses "
                "in the assembled mesh, so the record is not exported "
                "(the 2026-11-18 manifold-assembly gate, "
                "docs/evidence/2026-11-18-extended-header-family.md); "
                "the store's other geometry exports unchanged",
            }
        )
    if info.get("extended_members_filtered"):
        warnings.append(
            {
                "class": WARN_EXTENDED_FILTERED,
                "detail": f"{info['extended_members_filtered']} degenerate "
                "member triangles of accepted extended-header records "
                "(0x47/0x4f) filtered: a degenerate member is dropped "
                "instead of declining its record whole (the "
                "2026-11-21 member-filter law, the Audi R8 forensics), "
                "so the record's valid siblings still emit behind the "
                "manifold-assembly gate and the L2 degenerate rate "
                "stays 0 (the skips are named here, not counted as "
                "degenerate-triangles)",
            }
        )
    if info.get("repeated_vertex_filtered"):
        warnings.append(
            {
                "class": WARN_REPEATED_VERTEX_FILTERED,
                "detail": f"{info['repeated_vertex_filtered']} repeated-vertex "
                "triangles of standard facet records (0x42/0x49/0x4a/0x4c) "
                "filtered: a file-authored triangle that names the same "
                "vertex index twice is dropped instead of counted as a "
                "geometric degenerate triangle, keeping zero-area "
                "distinct-vertex triangles on the L2 degenerate gate",
            }
        )
    if info.get("primary_loop_skips"):
        warnings.append(
            {
                "class": WARN_PRIMARY_SKIP,
                "detail": f"{info['primary_loop_skips']} primary facet "
                "loops skipped at the emit seam: each would push an "
                "undirected edge past two uses in the assembled mesh "
                "and measures at most 1% of that mesh's area (a "
                "sliver, not surface) — the 2026-11-18 primary-seam "
                "manifold guard, "
                "docs/evidence/2026-11-18-primary-emit-seam.md; larger "
                "over-using loops are kept and counted under "
                "primary-loop-manifold-kept",
            }
        )
    if info.get("primary_loop_seam_declined"):
        warnings.append(
            {
                "class": WARN_PRIMARY_DECLINED,
                "detail": f"{info['primary_loop_seam_declined']} primary "
                "facet loops were candidate slivers at the emit seam "
                "(each <= 1% of the store mesh's area and over-using an "
                "edge) but the store stays not-manifold after they are "
                "out — a larger over-use is kept, so the seam is "
                "declined fail-closed and the pre-seam emission is "
                "returned unchanged (no surface is lost for no L2 "
                "gain; owner decision, docs/evidence/"
                "2026-11-18-primary-emit-seam.md)",
            }
        )
    if info.get("primary_loop_kept"):
        warnings.append(
            {
                "class": WARN_PRIMARY_KEPT,
                "detail": f"{info['primary_loop_kept']} primary facet "
                "loops over-use an edge and were KEPT: each is larger "
                "than 1% of the assembled mesh's area, so it is real "
                "surface and the fidelity-neutral rule never drops it "
                "— the store's mesh stays not-manifold exactly as "
                "before (the over-use is named, not hidden; owner "
                "decision, docs/evidence/"
                "2026-11-18-primary-emit-seam.md)",
            }
        )
    if info.get("primary_loop_relist_skips"):
        warnings.append(
            {
                "class": WARN_PRIMARY_RELIST_SKIP,
                "detail": f"{info['primary_loop_relist_skips']} kept "
                "primary facet loops skipped as re-listed skin: their "
                "triangles re-list facets the surviving mesh already "
                "carries (the NX->CATIA writer writes the same surface "
                "twice, re-triangulated with the other diagonal), and "
                "removing them leaves the store mesh manifold with the "
                "boundary-edge set not growing "
                f"({info.get('primary_loop_relist_boundary', '?')}) and "
                "carrying no degenerate-triangle skips at all (L1.1, "
                "2026-11-21: the kept emission's own skips are what the "
                "degenerate-triangles class names once the mesh turns "
                "manifold) — the Fase 3 L1 "
                "fail-closed post-pass, issue #70; the "
                "skip is declined and the previous emission kept "
                "whenever any condition fails",
            }
        )
    warnings.extend(_dedup_warnings(info))
    if info.get("stage") == "identity-multiregion":
        warnings.append(
            {
                "class": WARN_MULTIREGION,
                "detail": f"{info.get('multiregion_reps', 0)} token-node "
                "regions decoded per period and merged (W1-B "
                "2026-11-22): the single-rep reading resolved every "
                "period after the first against node 0's region — the "
                "misresolved facets were the store's duplicate-"
                "triangle signature; the multi-region reading fires "
                "only on the still-not-manifold residue and is "
                "adopted only when the merged mesh is manifold and "
                "degenerate-free",
            }
        )
    if info.get("multiregion_declined"):
        warnings.append(
            {
                "class": WARN_MULTIREGION_DECLINED,
                "detail": f"the multi-region second chance declined: "
                f"{info['multiregion_declined']} — the single-rep "
                "emission is kept byte-for-byte (fail-closed)",
            }
        )
    skipped_markers = info.get("skipped_markers") or {}
    if skipped_markers:
        warnings.append(
            {
                "class": WARN_UNRESOLVED_FAMILY,
                "detail": "facet records of families whose primitive "
                "reading G3 has not pinned: "
                f"{_marker_names(skipped_markers)} (G3 open questions "
                "3-5, composite body)",
            }
        )
    if not triangles:
        warnings.append(
            {
                "class": WARN_NO_FACETS,
                "detail": "composite element space decoded without "
                "exportable facet records; vertices exported without "
                "faces (the node point region decodes under the "
                "recovered law, the facet loops do not map)",
            }
        )
    if triangles and stats.boundary_edges:
        warnings.append(
            {
                "class": WARN_OPEN_SHELL,
                "detail": f"{stats.boundary_edges} boundary edges: the "
                "mesh is a manifold but not closed (G3 F6: sheet-like "
                "open shells are legitimate geometry)",
            }
        )
    if triangles:
        unused = len(points) - mesh.used_vertex_count(list(triangles), len(points))
        if unused:
            warnings.append(
                {
                    "class": WARN_UNUSED_VERTICES,
                    "detail": f"{unused} of {len(points)} element-space "
                    "vertices are not referenced by any exported triangle",
                }
            )

    bbox_min, bbox_max = mesh.bounding_box(points)
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": len(points),
        "triangle_count": len(triangles),
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": ordinal,
        "origin_kind": span.origin_kind,
        "pool_group_count": len(groups),
        "facet_candidate_count": info["facet_candidates"],
        "facet_record_count": info["facet_records"],
        "degenerate_triangle_count": degenerate,
        "mesh": {
            "edge_count": stats.edge_count,
            "manifold": stats.manifold,
            "closed": stats.closed,
            "oriented": stats.oriented,
            "boundary_edge_count": stats.boundary_edges,
        },
        # additive, composite-only (consumers ignore unknown properties):
        "composite": info,
    }
    recovery = _store_recovery_record(data, span)
    if recovery is not None:
        # Stage 3a/12 (#34): recovered stores name HOW on every decode
        # path (the stage-12 corpus passes export through here).
        summary["store_recovery"] = recovery
    _self_check(summary)
    result = (summary, points, list(triangles))
    if track_faces:
        return (*result, track)
    return result


def _export_record_sets(data, span, ordinal: int, groups):
    """The opt-in dyn-77 record-set pilot over one located store.

    Each independently decoded record set becomes its own component with
    local point ids, local face ids and its own placement.  The default
    single-mesh export is never consulted or modified; a malformed or
    ambiguous set raises from :func:`composite.decode_record_sets`.
    """
    components, info = composite.decode_record_sets(
        data, span, groups, track_faces=True
    )
    exported: list[RecordSetComponentExport] = []
    rows: list[dict] = []
    warnings: list[dict] = []
    all_points: list = []
    edge_count = 0
    boundary_edges = 0
    manifold = closed = oriented = True
    for comp in components:
        track = _FaceTrack(list(comp.tri_face_ids), dict(comp.face_meta))
        face_groups = _build_face_groups(list(comp.triangles), track)
        stats = mesh.mesh_stats(list(comp.triangles))
        edge_count += stats.edge_count
        boundary_edges += stats.boundary_edges
        manifold = manifold and stats.manifold
        closed = closed and stats.closed
        oriented = oriented and stats.oriented
        all_points.extend(comp.points)
        if comp.degenerate:
            warnings.append(
                {
                    "class": WARN_DEGENERATE,
                    "detail": f"record set {comp.component_id}: "
                    f"{comp.degenerate} degenerate strip triangles skipped "
                    "(G3 F7 export convention, per record set)",
                }
            )
        if stats.boundary_edges:
            warnings.append(
                {
                    "class": WARN_OPEN_SHELL,
                    "detail": f"record set {comp.component_id}: "
                    f"{stats.boundary_edges} boundary edges (a manifold but "
                    "not closed candidate; G3 F6 sheet-like shells are "
                    "legitimate geometry)",
                }
            )
        unused = len(comp.points) - mesh.used_vertex_count(
            list(comp.triangles), len(comp.points)
        )
        if unused:
            warnings.append(
                {
                    "class": WARN_UNUSED_VERTICES,
                    "detail": f"record set {comp.component_id}: {unused} of "
                    f"{len(comp.points)} local points are not referenced by "
                    "any exported triangle",
                }
            )
        if comp.skipped_markers:
            warnings.append(
                {
                    "class": WARN_UNRESOLVED_FAMILY,
                    "detail": f"record set {comp.component_id}: facet "
                    "records of families whose primitive reading G3 has not "
                    f"pinned: {_marker_names(comp.skipped_markers)}",
                }
            )
        exported.append(
            RecordSetComponentExport(
                component_id=comp.component_id,
                node_offset=comp.node_offset,
                decode_law=comp.decode_law,
                element_count=comp.element_count,
                points=comp.points,
                triangles=comp.triangles,
                face_groups=face_groups,
                centroid=comp.centroid,
                bbox_min=comp.bbox_min,
                bbox_max=comp.bbox_max,
                degenerate=comp.degenerate,
                mesh={
                    "edge_count": stats.edge_count,
                    "manifold": stats.manifold,
                    "closed": stats.closed,
                    "oriented": stats.oriented,
                    "boundary_edge_count": stats.boundary_edges,
                },
            )
        )
        rows.append(
            {
                "component_id": comp.component_id,
                "node_offset": comp.node_offset,
                "decode_law": comp.decode_law,
                "element_count": comp.element_count,
                "vertex_count": len(comp.points),
                "triangle_count": len(comp.triangles),
                "face_id_count": len(comp.face_ids),
                "face_ids": list(comp.face_ids),
                "face_group_count": len(face_groups),
                "centroid": list(comp.centroid),
                "bbox": {
                    "min": list(comp.bbox_min),
                    "max": list(comp.bbox_max),
                },
                "mesh": exported[-1].mesh,
            }
        )
    bbox_min, bbox_max = mesh.bounding_box(all_points)
    summary = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "vertex_count": len(all_points),
        "triangle_count": sum(len(c.triangles) for c in components),
        "bounding_box": {"min": bbox_min, "max": bbox_max},
        "warnings": warnings,
        "store_ordinal": ordinal,
        "origin_kind": span.origin_kind,
        "pool_group_count": len(groups),
        "facet_candidate_count": info["facet_candidates"],
        "facet_record_count": info["facet_records"],
        "degenerate_triangle_count": info["degenerate_triangles"],
        "mesh": {
            "edge_count": edge_count,
            "manifold": manifold,
            "closed": closed,
            "oriented": oriented,
            "boundary_edge_count": boundary_edges,
        },
        "composite": info,
        # The opt-in side channel: one row per component, each in its OWN
        # point/face id space (never merged or renumbered).
        "record_sets": rows,
    }
    recovery = _store_recovery_record(data, span)
    if recovery is not None:
        summary["store_recovery"] = recovery
    _self_check(summary)
    return RecordSetExport(summary, tuple(exported))


def export_record_set_components(data) -> RecordSetExport:
    """Opt-in dyn-77 pilot: export every record set as a component.

    Returns a :class:`RecordSetExport` whose ``components`` each carry
    their own local points, triangles, face groups and placement.
    Raises :class:`ExportError` when the store cannot be located, when it
    carries ``01 06`` pool groups (the per-rep reading's territory --
    ambiguous for a record-set split), or when any token node fails to
    decode, overlaps the next one, leaves its own element space or yields
    no triangle (fail-closed; no partial export).

    The default :func:`build_export` path never calls this function, so
    its summary and PLY stay byte-for-byte unchanged.
    """
    return _export_store_data(data, record_sets=True)


def _marker_names(skipped: dict[int, int]) -> str:
    return ", ".join(f"0x{mk:02x}={n}" for mk, n in sorted(skipped.items()))


def _self_check(summary: dict) -> None:
    """Validate the summary against the committed schema (the fitness
    runner's artifact self-check pattern)."""
    from catpart.schema import load_schema
    from catpart.schema.validate import SchemaError, ValidationError, validate

    try:
        validate(summary, load_schema("export-summary-v1"))
    except (SchemaError, ValidationError) as exc:
        raise ExportError(
            "io-error",
            f"internal error: emitted export summary violates its schema: {exc}",
        ) from exc
