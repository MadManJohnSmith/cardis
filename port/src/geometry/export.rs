//! Export orchestration: nested store -> PLY + summary — the port of
//! the Python reference module ``catpart.geometry.export``
//! (``src/catpart/geometry/export.py``), per spec §2.1 of
//! ``docs/specs/phase5-viewer-spec.md`` (orchestration + recovery).
//!
//! The vertical build slice: navigate the nested V5_CFV2 store
//! (``store.rs``, G1), decode the vertex pool (``pool.rs``, G2), decode
//! the facet records under G3's pinned primitive semantics
//! (``facets.rs``), assemble the mesh invariants (``mesh.rs``) and
//! write a binary little-endian PLY (``ply.rs``). The docstring
//! citations below are the twin's.
//!
//! Export rule (ticket #32, "export what the evidence pins"): a store
//! exports fully when G3's soup gate holds — no composite index space
//! (``01 02`` edge group / trailer-opener wrapper, F8 open question 1)
//! and every facet reference inside the pool (open question 2). Stores
//! needing the open composite-space decode fail ``undecoded-variant``;
//! there is no guessing. A pool without any facet header candidates is
//! the G2 P7 family (pools can exist without connectivity) and exports
//! vertices only, with a warning. On success the PLY is written to
//! ``out_path`` and the schema-versioned summary
//! (:const:`EXPORT_SCHEMA_VERSION`, committed as
//! ``src/catpart/schema/export-summary-v1.json``) returned. Every
//! failure raises :struct:`ExportError` with a machine-readable class
//! (see ``errors.rs``).
//!
//! Store search is the stage-3a locator recovery extension (#34, the
//! L5 lever): after the shipped ``CATStdCont`` law finds nothing,
//! ``CATXDocLinkCont`` then ``CATSeeBodyCont`` regions are probed with
//! the same law, and the two G1-documented catalog-tail variants
//! (dword8-overshoot, padded) recover under a relaxed tail law — all
//! fail-closed, with the recovery named on the span, the success
//! summary (``store_recovery``) or the failure detail. Stage 12 (#34,
//! 2026-11-13) adds the final probe family: every remaining valid
//! block whatever its doc-type name (``other-container`` — the
//! census's 53 recoverable stores in CATBRepModeContainer and
//! siblings), same law, probed only when the named families found
//! nothing.
//!
//! # The composite route (V3, ticket #42 — the V2 fail-closed interim is lifted)
//!
//! The twin routes three shapes into the composite decode
//! (``_export_composite_store``): stores whose kinds carry the
//! composite markers (the F8 gate), and the stage-13 second-chance
//! element-space route from the no-pool and refs-beyond raise sites.
//! At V2 the port failed closed with the twin's class for every
//! composite-path refusal (ticket #41's hard stop; the harness
//! excluded composite-path exports as ``excluded-composite-path``).
//! V3 (ticket #42) ports the decode — the route is real, the summary
//! carries the twin's additive ``composite`` block on composite-path
//! exports, and the composite decode's own error vocabulary is the
//! twin's ``undecoded-variant`` at its exact raise sites
//! (``composite.rs``). The stage-13 second-chance route re-raises the
//! ORIGINAL clean-path error when the composite decode declines
//! (fail-closed, row-identical).
//!
//! Evidence: the twin's docstring cites no dedicated evidence note —
//! it composes the sibling modules' models (each cites its own note;
//! see ``store.rs``/``pool.rs``/``facets.rs``/``mesh.rs``/``ply.rs``/
//! ``errors.rs``/``composite.rs`` here) and names the recovery
//! extensions, which trace to
//! ``docs/evidence/2026-11-10-l2-grind-classification.md`` (sections
//! 5-6, stage 3a #34) and the stage-12 ``other-container`` family.
//! The summary schema is the committed
//! ``src/catpart/schema/export-summary-v1.json``. Those are the
//! citations this port carries.
//!
//! The twin's ``_self_check`` (the summary validated against the
//! committed schema at emit time) has no port counterpart: the port's
//! summary is a typed struct whose shape IS the schema-v1 contract
//! (field set, order, types — no JSON-schema validator dependency,
//! spec §2.1's minimal-deps rule). A shape divergence would surface
//! as a Fidelity parsed-document mismatch (§3.2).
//!
//! Numeric contract (spec §2.2): decode module — coordinates are f32
//! widened to f64 once at load (in ``pool.rs``), all arithmetic f64 in
//! verbatim expression shape; the ``clippy::suboptimal_flops`` allow
//! below is the pinned carve-out (mul_add changes rounding and flips
//! exact-equality decisions); see the crate docs in ``../lib.rs`` for
//! the full policy.
#![allow(clippy::suboptimal_flops)]

use serde::Serialize;

use std::collections::BTreeMap;

use super::composite::{CompositeDecode, CompositeInfo, UnorderedDedup};
use super::errors::{
    ExportError, IO_ERROR, MISSING_GEOMETRY_STORE, NO_EVALUABLE_SURFACE, UNDECODED_VARIANT,
    UNREADABLE_FILE,
};
use super::properties::{MassProperties, compute_mass_properties_from_flags};
use super::{
    composite, display, e5_planar, early_brep, face_gp, facets, framed_brep, grid, mesh, ply, pool,
    seebody_gp, store, surface, unclassified,
};

/// The summary's schema version (twin: ``EXPORT_SCHEMA_VERSION``).
pub const EXPORT_SCHEMA_VERSION: u32 = 1;

/// The warning-class vocabulary (twin constants, verbatim).
pub const WARN_UNRESOLVED_FAMILY: &str = "unresolved-facet-family";
pub const WARN_DEGENERATE: &str = "degenerate-triangles-skipped";
pub const WARN_OPEN_SHELL: &str = "open-shell";
pub const WARN_UNUSED_VERTICES: &str = "unused-pool-vertices";
pub const WARN_NO_FACETS: &str = "no-facet-records";
/// The composite-path warning classes (stage-10/12/15 #34; V3, #42).
pub const WARN_CURVE_ENTRY: &str = "curve-entry-loops-unexported";
pub const WARN_CURVE_ENTRY_EXPORTED: &str = "curve-entry-loops-exported-dup-pin";
/// The extended-header manifold-assembly decline (2026-11-18).
pub const WARN_EXTENDED_DECLINED: &str = "extended-header-geometry-declined";
pub const WARN_EXTENDED_FILTERED: &str = "extended-header-members-filtered";
pub const WARN_REPEATED_VERTEX_FILTERED: &str = "repeated-vertex-facets-filtered";
/// The surface route's member-filter law (2026-11-22).
pub const WARN_SURFACE_FILTERED: &str = "surface-members-filtered";
pub const WARN_PRIMARY_SKIP: &str = "primary-loop-manifold-skip";
pub const WARN_PRIMARY_DECLINED: &str = "primary-loop-manifold-declined";
pub const WARN_PRIMARY_KEPT: &str = "primary-loop-manifold-kept";
pub const WARN_PRIMARY_RELIST_SKIP: &str = "primary-loop-relist-skip";
pub const WARN_DEDUP: &str = "duplicate-triangles-deduped";
pub const WARN_DEDUP_DECLINED: &str = "duplicate-triangles-dedup-declined";
/// The W1-B multi-region second chance (2026-11-22).
pub const WARN_MULTIREGION: &str = "composite-multiregion-decode";
pub const WARN_MULTIREGION_DECLINED: &str = "composite-multiregion-declined";
/// The exact B-spline surface fallback (2026-11-19).
pub const WARN_SURFACE_TESSELLATED: &str = "bspline-surface-tessellated";
pub const WARN_UNTRIMMED_DOMAIN: &str = "untrimmed-bspline-domain";
/// The structured point-grid fallback (2026-11-19): candidate connectivity.
pub const WARN_GRID_MESHED: &str = "point-grid-meshed";
/// Grid candidates the gates refused while other grids of the part meshed.
pub const WARN_GRID_REFUSED: &str = "grid-candidates-refused";
/// The ``CATSurfacicRep`` patch-stream fallback (#63): the CAT3DFaceGP law.
pub const WARN_FACE_GP_MESHED: &str = "bagrep-face-gp-meshed";
/// The compact ``CATSeeBodyCont`` face-GP fallback (W26, 2026-11-24).
pub const WARN_SEEBODY_GP_MESHED: &str = "seebody-compact-face-gp-meshed";
/// The display-carrier fallback (2026-11-19): decoded carriers, no surface.
pub const WARN_NO_SURFACE_DISPLAY: &str = "no-surface-display";
/// The directly linked E5 face-body rung of the display fallback
/// (2026-12-11, ``docs/evidence/2026-12-11-e5-planar-body.md``).
pub const WARN_E5_PLANAR_BODY_MESHED: &str = "e5-planar-body-meshed";
/// The early-V5 b3-chained B-rep rung of the display fallback.
pub const WARN_EARLY_BREP_BODY_MESHED: &str = "early-brep-body-meshed";
/// The length-framed CATPrtCont B-rep rung of the display fallback.
pub const WARN_FRAMED_BREP_BODY_MESHED: &str = "framed-brep-body-meshed";

/// One ordered warning of the summary (the twin's ``{"class": ...,
/// "detail": ...}`` dict; field order = the twin's construction).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct Warning {
    /// The kebab-case warning class.
    pub class: String,
    /// The human detail citing the claim behind the warning.
    pub detail: String,
}

/// The pool coordinate extents (the twin's
/// ``{"min": bbox_min, "max": bbox_max}``).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct BoundingBox {
    /// ``[min(x), min(y), min(z)]``.
    pub min: [f64; 3],
    /// ``[max(x), max(y), max(z)]``.
    pub max: [f64; 3],
}

/// The mesh invariants block (the twin's ``mesh`` dict; field order =
/// the twin's construction order).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct MeshBlock {
    /// Distinct undirected edges.
    pub edge_count: usize,
    /// Every edge used at most twice.
    pub manifold: bool,
    /// Every edge used exactly twice.
    pub closed: bool,
    /// Each edge used once per direction.
    pub oriented: bool,
    /// Edges used exactly once.
    pub boundary_edge_count: usize,
}

/// The stage-3a/12 recovery provenance record (the twin's
/// ``_store_recovery_record``; ``container_name`` rides only on the
/// stage-12 ``other-container`` family).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct StoreRecovery {
    /// The probing container family.
    pub container: String,
    /// The validating catalog-tail law.
    pub tail_law: String,
    /// The block's doc-type name (stage-12 family only).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub container_name: Option<String>,
}

/// The exact-surface fallback block (the twin's
/// ``surface_tessellation`` dict; additive, schema
/// ``additionalProperties: true``).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SurfaceTessellation {
    pub block: Option<usize>,
    pub frames: usize,
    pub decoded: usize,
    pub evaluable: usize,
    pub tessellated: usize,
    pub refused: usize,
    pub e5_records: usize,
    pub e5_decoded: usize,
    pub e5_evaluable: usize,
    pub e5_tessellated: usize,
    /// Tessellated surfaces shown over the full parametric knot domain
    /// (the 2026-11-29 phase-4 audit's B-spline debt) and their
    /// uninterpreted tail bytes.
    pub untrimmed_domain: usize,
    pub untrimmed_tail_bytes: usize,
    pub pole_points: usize,
    pub grid_points: usize,
    pub tolerance_fraction: f64,
    pub tolerance_min: f64,
    pub tolerance_max: f64,
}

/// The structured-point-grid fallback block (the twin's ``grid_meshing``
/// dict; additive, schema ``additionalProperties: true``).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct GridMeshing {
    pub block: Option<usize>,
    pub carriers: usize,
    pub shaped: usize,
    pub meshed: usize,
    pub refused: usize,
    pub relaxed: usize,
    pub refusals: std::collections::BTreeMap<String, usize>,
    pub duplicate_grids: usize,
    pub station_rows: usize,
    pub columns: usize,
    pub station_monotone: usize,
    pub points: usize,
    pub connectivity: String,
}

/// The face-gp block (#63) — the twin's ``bagrep_face_gp`` dict; the
/// counters of the patch-sub-record decode (both framings) over the
/// ``CATSurfacicRep`` spans (docs/evidence/2026-11-21-bagrep-face-gp.md,
/// docs/evidence/2026-11-22-face-gp-counter-table.md).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct BagrepFaceGp {
    /// The route's source label (``bagrep-face-gp``).
    pub source: String,
    /// Patch streams that emitted triangles (the records' declared
    /// arrays concatenated with disjoint index spaces).
    pub records: usize,
    /// Every ``0x51``/``0x50`` sub-record in the ``CATSurfacicRep`` spans.
    pub sub_records: usize,
    /// Strict-gate passes (both framings).
    pub sub_records_gated: usize,
    /// Assembly refusals (the incremental guard).
    pub guard_refused: usize,
    /// Unordered duplicate triangles dropped.
    pub dedup_dropped: usize,
    /// The ``0x50`` counter-table sub-records.
    pub sub_records_counter: usize,
    /// Their strict-gate passes.
    pub sub_records_counter_gated: usize,
    /// The face records that the ``CATSurfacicRep`` spans declare.
    pub declared_faces: usize,
}

/// The compact see-body block (W26, 2026-11-24) — the twin's
/// ``seebody_gp`` dict; the counters of the compact
/// ``CATSeeBodyCont`` face-GP decode
/// (docs/evidence/2026-11-24-seebody-compact-face-gp.md).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct SeeBodyGp {
    /// The route's source label (``seebody-compact-face-gp``).
    pub source: String,
    /// Walk-exact compact nodes.
    pub nodes: usize,
    /// Nodes using the two-sample, candidate full-XYZ array framing.
    pub full_write_nodes: usize,
    /// Every candidate record over the nodes' territories.
    pub records_total: usize,
    /// Records closing byte-exact at their extent.
    pub records_exact_close: usize,
    /// Records emitted behind the incremental edge guard.
    pub records_accepted: usize,
    /// Collapsed member triangles skipped by the strip/fan law.
    pub degenerate_filtered: usize,
    /// Distinct per-triangle native CATIA RGB colors.
    pub native_color_count: usize,
}

/// The display-carrier block (the twin's ``no_surface_display`` dict;
/// additive, schema ``additionalProperties: true``).  It is a display of
/// the decoded carriers, never a surface reconstruction.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct NoSurfaceDisplay {
    pub block: Option<usize>,
    pub kind: String,
    pub surface: bool,
    pub label: String,
    pub points: Vec<f64>,
    pub curve_segments: Vec<u32>,
    pub point_count: usize,
    pub curve_segment_count: usize,
    pub regions: usize,
    pub pool_points: usize,
    pub point_runs: usize,
    pub run_points: usize,
    pub curve_records: usize,
    pub decoded_curve_records: usize,
    pub skipped_curve_records: usize,
    pub curve_points: usize,
    pub line_records: usize,
    pub families: BTreeMap<String, usize>,
    pub sources: Vec<String>,
    pub bagrep_regions: usize,
    pub bagrep_arrays: usize,
    pub bagrep_floats: usize,
    pub bagrep_points: usize,
    pub bagrep_skipped: usize,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub grid_shaped: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub grid_refusals: Option<BTreeMap<String, usize>>,
}

/// The schema-versioned export summary (``export-summary-v1``) — the
/// twin's summary dict; field declaration order = the twin's dict
/// construction order (spec §2.1: even byte JSON equality stays
/// reachable, though Fidelity compares parsed documents, §3.2). The
/// twin's additive ``composite`` block never appears here: the clean
/// path does not emit it (V3 adds it with the composite decode).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ExportSummary {
    /// The schema version (1).
    pub schema_version: u32,
    /// The flattened pool size (vertices in walk order).
    pub vertex_count: usize,
    /// The exported triangles.
    pub triangle_count: usize,
    /// The pool coordinate extents.
    pub bounding_box: BoundingBox,
    /// The ordered warnings (schema order-fixed).
    pub warnings: Vec<Warning>,
    /// The winning store's ordinal in its probe family.
    pub store_ordinal: usize,
    /// ``v5header`` or ``block`` (the store origin kind).
    pub origin_kind: String,
    /// The decoded ``01 06`` pool groups.
    pub pool_group_count: usize,
    /// The facet header candidates in the store body.
    pub facet_candidate_count: usize,
    /// The records accepted by the tiling law.
    pub facet_record_count: usize,
    /// The degenerate strip triangles skipped (F7).
    pub degenerate_triangle_count: usize,
    /// The mesh invariants block.
    pub mesh: MeshBlock,
    /// The twin's additive composite-only block (stage-2c/3d #34;
    /// present only on composite-path exports — V3, ticket #42;
    /// consumers ignore unknown properties, schema
    /// ``additionalProperties: true``).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub composite: Option<CompositeInfo>,
    /// The exact-surface fallback block (2026-11-19); absent on every
    /// nested-store export and every refusal.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub surface_tessellation: Option<SurfaceTessellation>,
    /// The structured point-grid block (2026-11-19); present only on the
    /// grid fallback (candidate connectivity, no surface decode).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub grid_meshing: Option<GridMeshing>,
    /// The face-gp block (#63, 2026-11-21); present only when the part
    /// took the ``CATSurfacicRep`` patch-stream fallback (the
    /// CAT3DFaceGP law's folded mesh, source ``bagrep-face-gp``).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub bagrep_face_gp: Option<BagrepFaceGp>,
    /// The compact see-body block (W26, 2026-11-24); present only when
    /// the part took the compact ``CATSeeBodyCont`` face-GP fallback
    /// (source ``seebody-compact-face-gp``).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub seebody_gp: Option<SeeBodyGp>,
    /// The stage-3a/12 recovery provenance; absent on stores the
    /// shipped law located.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub store_recovery: Option<StoreRecovery>,
    /// The display-carrier block (2026-11-19); present only when the part
    /// produced no surface and no surface-class mesh but carries decoded
    /// carriers (points / law-pinned curve segments — never a surface).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub no_surface_display: Option<NoSurfaceDisplay>,
    /// The feature/spec-tree block (w4, 2026-11-22); present on a
    /// display-fallback summary when the part's bytes carry the
    /// length-framed feature-type names (a name census labeled
    /// ``feature-tree-only`` — never geometry).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub feature_tree: Option<FeatureTreeBlock>,
    /// The E5 face-body block (2026-12-11); present only when the display
    /// fallback meshed the largest directly linked E5 body.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub e5_planar_body: Option<E5PlanarBody>,
    /// The loss/inference block the viewer badges (audit 2026-11-29); set
    /// on every summary by [`export_data`] (the twin's ``quality_block``).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub quality: Option<Quality>,
    /// Exact ``f64`` geometric mass properties (surface area, volume,
    /// centroid, and topological validity); set on every summary by
    /// [`export_data`].
    #[serde(skip_serializing_if = "Option::is_none")]
    pub mass_properties: Option<MassProperties>,
}

/// The twin's ``e5_planar_body`` dict: which linked E5 body the display
/// fallback meshed (``docs/evidence/2026-12-11-e5-planar-body.md``).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct E5PlanarBody {
    /// The selected class-8 body record id.
    pub body_id: u32,
    /// Its class-0 face record ids, in list order.
    pub face_ids: Vec<u32>,
    /// ``decoded-edge-use-vertex-ids``.
    pub connectivity: String,
    /// ``unique-largest-linked-body``.
    pub body_selection: String,
    /// ``false`` when a plane loop needed the simple-polygon path.
    pub planar_faces_convex: bool,
}

/// The twin's ``quality_block`` dict: what a passing export lost or
/// inferred, which the L2 sanity gate cannot see.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct Quality {
    /// ``complete`` | ``partial`` | ``inferred`` | ``partial+inferred``.
    pub status: String,
    /// Not-exported geometry per class (leading detail counts) plus
    /// ``route-records-refused`` from the route counters.
    pub declined: BTreeMap<String, usize>,
    /// The sum of ``declined``.
    pub declined_total: usize,
    /// Zero-area members filtered (no surface lost).
    pub filtered_degenerate: usize,
    /// Loops exported under the ``dup-pin`` inference.
    pub dup_pin_loops: usize,
    /// Point grids meshed with candidate (inferred) connectivity.
    pub inferred_grid_meshes: usize,
    /// Exact B-spline surfaces tessellated untrimmed.
    pub untrimmed_bspline_surfaces: usize,
}

/// Warning classes whose leading count is geometry NOT exported.
pub const QUALITY_DECLINED_CLASSES: [&str; 5] = [
    WARN_CURVE_ENTRY,
    WARN_EXTENDED_DECLINED,
    WARN_PRIMARY_SKIP,
    WARN_GRID_REFUSED,
    WARN_UNRESOLVED_FAMILY,
];
/// Zero-area member filters (reported apart: no surface is lost).
pub const QUALITY_FILTERED_CLASSES: [&str; 4] = [
    WARN_EXTENDED_FILTERED,
    WARN_REPEATED_VERTEX_FILTERED,
    WARN_SURFACE_FILTERED,
    WARN_DEGENERATE,
];

fn leading_count(detail: &str) -> usize {
    let digits: String = detail.chars().take_while(char::is_ascii_digit).collect();
    digits.parse().unwrap_or(0)
}

/// The twin's ``quality_block``: route counters where they exist, else the
/// leading count of the warning details both engines emit identically.
#[must_use]
pub fn quality_block(summary: &ExportSummary) -> Quality {
    let mut counts: BTreeMap<&str, usize> = BTreeMap::new();
    for warning in &summary.warnings {
        *counts.entry(warning.class.as_str()).or_default() += leading_count(&warning.detail);
    }
    let get = |cls: &str| counts.get(cls).copied().unwrap_or(0);
    let mut declined: BTreeMap<String, usize> = QUALITY_DECLINED_CLASSES
        .iter()
        .filter(|cls| get(cls) > 0)
        .map(|cls| ((*cls).to_string(), get(cls)))
        .collect();
    let mut guard_refused = 0;
    if let Some(block) = &summary.bagrep_face_gp {
        // A declared face that was not read, or that failed the gate, is lost too.
        guard_refused +=
            block.guard_refused + block.declared_faces.saturating_sub(block.sub_records_gated);
    }
    if let Some(block) = &summary.seebody_gp {
        guard_refused += block.records_total.saturating_sub(block.records_accepted);
    }
    if let Some(block) = &summary.surface_tessellation {
        guard_refused += block.refused;
    }
    if guard_refused > 0 {
        declined.insert("route-records-refused".to_string(), guard_refused);
    }
    if let Some(block) = &summary.composite {
        if let Some(n) = block.relaxed_loops_declined.filter(|n| *n > 0) {
            declined.insert("composite-relaxed-loops-declined".to_string(), n as usize);
        }
        if let Some(n) = block.reps_unexported.filter(|n| *n > 0) {
            declined.insert("composite-reps-unexported".to_string(), n);
        }
    }
    let dup_pin = get(WARN_CURVE_ENTRY_EXPORTED);
    let grid = get(WARN_GRID_MESHED);
    let untrimmed = summary
        .surface_tessellation
        .as_ref()
        .map_or(0, |block| block.tessellated);
    let partial = !declined.is_empty();
    let inferred = dup_pin > 0 || grid > 0;
    let status = match (partial, inferred) {
        (true, true) => "partial+inferred",
        (true, false) => "partial",
        (false, true) => "inferred",
        (false, false) => "complete",
    };
    Quality {
        status: status.to_string(),
        declined_total: declined.values().sum(),
        declined,
        filtered_degenerate: QUALITY_FILTERED_CLASSES.iter().map(|cls| get(cls)).sum(),
        dup_pin_loops: dup_pin,
        inferred_grid_meshes: grid,
        untrimmed_bspline_surfaces: untrimmed,
    }
}

/// The additive ``feature_tree`` block — the twin's
/// ``display.FeatureTreeScan.block()`` dict (integer and string fields
/// only; parsed-document parity).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct FeatureTreeBlock {
    /// The framing's source label (``catprtcont-feature-tokens``).
    pub source: String,
    /// The honesty label (``feature-tree-only``).
    pub kind: String,
    /// ``false`` — this is not a surface render, by construction.
    pub surface: bool,
    /// The part-container token counts.
    pub containers: FeatureTreeContainers,
    /// The framed feature types in first-occurrence order.
    pub features: Vec<FeatureTreeFeature>,
    /// The total framed occurrences.
    pub feature_names: usize,
}

/// The container row (the twin's ``{"catprtcont": N}``).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct FeatureTreeContainers {
    /// The ``CATPrtCont`` token count (the kind law's part marker).
    pub catprtcont: usize,
}

/// One feature type's census row (the twin's
/// ``{"type", "count", "first_offset"}``).
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct FeatureTreeFeature {
    /// The pinned feature type (e.g. ``Sketch``, ``Pad``, ``EdgeFillet``).
    pub r#type: String,
    /// The type's framed occurrences.
    pub count: usize,
    /// The first occurrence's name offset (the length byte's position
    /// + 1).
    pub first_offset: usize,
}

/// The decoded export of one store: the summary plus the PLY payload
/// (the flattened pool and the triangle soup), plus the §2.3 curve
/// exposure for the WASM boundary — additive and NOT part of the
/// Fidelity definition (§2.3; the summary and the PLY never carry it,
/// so the harness must not see it). Empty on the non-composite path:
/// the clean path has no curve-entry loops, the composite decode is
/// the only curve source.
#[derive(Debug, Clone, PartialEq)]
pub struct ExportOutcome {
    /// The schema-versioned summary.
    pub summary: ExportSummary,
    /// The pool in walk order (the PLY vertices).
    pub vertices: Vec<(f64, f64, f64)>,
    /// The triangle soup (the PLY faces).
    pub triangles: Vec<(u32, u32, u32)>,
    /// The dropped curve-entry loops' pre-weld point sequences (the
    /// composite decode's ``curves``, passed through for the §2.3
    /// boundary; every loop's coordinates in dropped-loop encounter
    /// order).
    pub curves: Vec<Vec<(f64, f64, f64)>>,
    /// The native per-triangle CATIA RGB colors of the compact see-body
    /// route (empty on every other path; the §2.3 viewer exposure).
    pub tri_colors: Vec<[u8; 3]>,
}

/// Export ``path``'s nested-store geometry to the PLY ``out_path`` —
/// the twin's :func:`catpart.geometry.export.build_export`.
///
/// Returns the summary (schema ``export-summary-v1``). Raises
/// :struct:`ExportError` on every classified failure; the PLY is
/// written only after the whole store decodes, so failures leave no
/// partial output.
///
/// The twin mmaps the file read-only; the port reads the bytes (the
/// decode is a pure function of the file's content). The twin's
/// ``mmap`` refuses an EMPTY file with an unclassified ``ValueError``
/// (a traceback exit, no error-class JSON); the port mirrors the
/// crash — a panic exits outside the 0/1 seam contract and is recorded
/// as a harness-level failure, never a match (§3.2). No corpus part
/// reaches it (the accepted run carries no crash rows).
pub fn build_export(path: &str, out_path: &str) -> Result<ExportSummary, ExportError> {
    let data = std::fs::read(path)
        .map_err(|err| ExportError::new(UNREADABLE_FILE, format!("{path}: {err}")))?;
    if data.is_empty() {
        // The twin's mmap empty-file ValueError — unclassified there,
        // a crash here (never a Fidelity match, §3.2).
        panic!("catpart-export: the twin's mmap refuses an empty file (unclassified ValueError)");
    }
    let outcome = export_data(&data)?;
    let mut fh = std::fs::File::create(out_path)
        .map_err(|err| ExportError::new(IO_ERROR, format!("cannot write {out_path}: {err}")))?;
    ply::write_binary_little_endian_ply(&mut fh, &outcome.vertices, &outcome.triangles)
        .map_err(|err| ExportError::new(IO_ERROR, format!("cannot write {out_path}: {err}")))?;
    Ok(outcome.summary)
}

/// Export ``data``, preferring the nested store, falling back to exact
/// B-spline surfaces and finally to the display carriers — the twin's
/// :func:`catpart.geometry.export._export_data`.
///
/// The nested-store path is exactly :func:`export_store_data` (unchanged
/// when facets exist).  When that path raises, or when it succeeds with
/// zero facet triangles (the G2 P7 vertices-only family), a part whose
/// ``CATPrtCont`` region carries ``a5 03 34`` surface frames is decoded
/// with :mod:`super::surface` and exported as a tessellated B-spline
/// mesh; a part with no surface frame falls to the structured point-grid
/// route (:mod:`super::grid`, **candidate** connectivity).  A part with
/// surface frames and no tessellatable surface raises the named
/// ``no-evaluable-surface`` class; a part with no triangulable grid (or
/// no grid at all) falls to the display-carrier route
/// (:mod:`super::display`: the decoded point cloud and law-pinned curve
/// segments, **never** a surface), which keeps the original
/// classification only when the part has no displayable carrier.
/// Priority is facets > a5 surface > grid > display carriers.
///
/// The readers walk the store in file order, so a file that keeps a
/// stream in several pieces is put back in one piece first (N-265,
/// #1147). Byte offsets in the summary then refer to those bytes.
pub fn export_data(data: &[u8]) -> Result<ExportOutcome, ExportError> {
    let mut outcome = export_routes(&crate::stream_pieces::in_one_piece(data))?;
    outcome.summary.quality = Some(quality_block(&outcome.summary));
    outcome.summary.mass_properties = Some(compute_mass_properties_from_flags(
        &outcome.vertices,
        &outcome.triangles,
        outcome.summary.mesh.manifold,
        outcome.summary.mesh.closed,
        outcome.summary.mesh.oriented,
    ));
    Ok(outcome)
}

/// Every export route of [`export_data`] (without the ``quality`` block).
fn export_routes(data: &[u8]) -> Result<ExportOutcome, ExportError> {
    let mut spans: Vec<(usize, usize)> = Vec::new();
    match export_store_data_collect(data, &mut spans) {
        Ok(outcome) => {
            if !outcome.triangles.is_empty() {
                return Ok(outcome);
            }
            surface_fallback(data, None, Some(outcome), &spans)
        }
        Err(exc) => surface_fallback(data, Some(exc), None, &spans),
    }
}

/// The exact-surface route for a part with no facet triangles.
fn surface_fallback(
    data: &[u8],
    original: Option<ExportError>,
    previous: Option<ExportOutcome>,
    spans: &[(usize, usize)],
) -> Result<ExportOutcome, ExportError> {
    let scan = surface::scan_part(data, surface::TOLERANCE_FRACTION);
    if scan.candidates == 0 {
        return grid_fallback(data, original, previous, spans);
    }
    let frame_detail = if scan.e5_candidates > 0 {
        format!(
            "{} a5 03 34 surface frame(s) + {} E5 0xe7 surface record(s): ",
            scan.candidates - scan.e5_candidates,
            scan.e5_candidates,
        )
    } else {
        format!("{} a5 03 34 surface frame(s): ", scan.candidates)
    };
    if !scan.has_mesh() {
        return Err(ExportError::new(
            NO_EVALUABLE_SURFACE,
            format!(
                "{}{} head-decodable, {} evaluable, \
                 {} tessellated, {} refused (the exact B-spline battery: corner \
                 poles, finite samples, pole hull, no fold, model scale, and the \
                 chord-length band on the grammars that define it; \
                 docs/evidence/2026-11-19-surface-head.md section 5) — no surface \
                 produced a sane mesh",
                frame_detail, scan.decoded, scan.evaluable, scan.tessellated, scan.refused,
            ),
        ));
    }
    let vertices = scan.vertices.clone();
    let triangles = scan.triangles.clone();
    let stats = mesh::mesh_stats(&triangles);
    if scan.untrimmed_domain > 0 {
        // C4: an untrimmed B-spline patch mesh can cover far more than the
        // real face. A decoded compact see-body mesh that closes (or that
        // has fewer boundary edges with every record read) is the trimmed
        // geometry and wins. Property-based, never a part list.
        if let Some(compact) = seebody_gp::scan_part(data)
            && seebody_preferred(&compact, stats.boundary_edges)
        {
            return Ok(seebody_export(compact, previous, None));
        }
    }
    let mut warnings = vec![Warning {
        class: WARN_SURFACE_TESSELLATED.to_string(),
        detail: if scan.e5_evaluable > 0 {
            format!(
                "{} exact B-spline surface(s) tessellated from {} evaluable \
                 a5 03 34 and {} evaluable E5 0xe7 record(s) on an adaptive tensor \
                 grid (maximum chord error 1e-3 of each pole-net bbox diagonal; \
                 docs/evidence/2026-11-19-surface-tessellation.md)",
                scan.tessellated,
                scan.evaluable - scan.e5_evaluable,
                scan.e5_evaluable,
            )
        } else {
            format!(
                "{} exact B-spline surface(s) tessellated from {} \
                 evaluable a5 03 34 record(s) on an adaptive tensor grid (maximum \
                 chord error 1e-3 of each pole-net bbox diagonal; \
                 docs/evidence/2026-11-19-surface-tessellation.md)",
                scan.tessellated, scan.evaluable,
            )
        },
    }];
    if scan.untrimmed_domain > 0 {
        warnings.push(Warning {
            class: WARN_UNTRIMMED_DOMAIN.to_string(),
            detail: format!(
                "{} of {} tessellated B-spline surface(s) shown over the \
                 full parametric knot domain — {} record tail bytes are not \
                 interpreted and may carry trim/display data the decode never \
                 applies, so the shown mesh can exceed the trimmed region (no \
                 trim grammar is documented; \
                 docs/evidence/2026-11-21-surface-compact-head.md, \
                 docs/evidence/2026-11-22-e5-class-table.md section 7; the \
                 2026-11-29 phase-4 audit's B-spline debt)",
                scan.untrimmed_domain, scan.tessellated, scan.untrimmed_tail_bytes,
            ),
        });
    }
    if scan.degenerate_filtered > 0 {
        warnings.push(Warning {
            class: WARN_SURFACE_FILTERED.to_string(),
            detail: format!(
                "{} degenerate tessellation member triangles filtered (zero area below \
                 1e-12 of the pole-net diagonal squared, collapsed pole \
                 rows/edges at the surface's degenerate boundary) — the \
                 skips never count as degenerate-triangles (the L2 \
                 gate's rate stays 0; the member-filter law of \
                 docs/evidence/2026-11-22-e5-class-table.md)",
                scan.degenerate_filtered,
            ),
        });
    }
    if stats.boundary_edges > 0 {
        warnings.push(Warning {
            class: WARN_OPEN_SHELL.to_string(),
            detail: format!(
                "{} boundary edges: every B-spline patch is an open sheet by \
                 nature, and patches are concatenated with disjoint index \
                 spaces (no topology join is attempted between records)",
                stats.boundary_edges,
            ),
        });
    }
    let unused = vertices.len() - mesh::used_vertex_count(&triangles, vertices.len());
    if unused > 0 {
        warnings.push(Warning {
            class: WARN_UNUSED_VERTICES.to_string(),
            detail: format!(
                "{} of {} tessellation vertices are not referenced by any \
                 exported triangle",
                unused,
                vertices.len(),
            ),
        });
    }
    let (bbox_min, bbox_max) = mesh::bounding_box(&vertices)
        .expect("the surface fallback always carries at least one triangle's vertices");
    let summary = ExportSummary {
        schema_version: EXPORT_SCHEMA_VERSION,
        vertex_count: vertices.len(),
        triangle_count: triangles.len(),
        bounding_box: BoundingBox {
            min: bbox_min,
            max: bbox_max,
        },
        warnings,
        store_ordinal: 0,
        origin_kind: store::ORIGIN_KIND_BLOCK.to_string(),
        pool_group_count: 0,
        facet_candidate_count: 0,
        facet_record_count: 0,
        degenerate_triangle_count: scan.degenerate,
        mesh: MeshBlock {
            edge_count: stats.edge_count,
            manifold: stats.manifold,
            closed: stats.closed,
            oriented: stats.oriented,
            boundary_edge_count: stats.boundary_edges,
        },
        composite: None,
        surface_tessellation: Some(SurfaceTessellation {
            block: scan.block,
            frames: scan.candidates,
            decoded: scan.decoded,
            evaluable: scan.evaluable,
            tessellated: scan.tessellated,
            refused: scan.refused,
            e5_records: scan.e5_candidates,
            e5_decoded: scan.e5_decoded,
            e5_evaluable: scan.e5_evaluable,
            e5_tessellated: scan.e5_tessellated,
            untrimmed_domain: scan.untrimmed_domain,
            untrimmed_tail_bytes: scan.untrimmed_tail_bytes,
            pole_points: scan.points,
            grid_points: vertices.len(),
            tolerance_fraction: surface::TOLERANCE_FRACTION,
            tolerance_min: scan
                .tolerances
                .iter()
                .copied()
                .fold(f64::INFINITY, f64::min),
            tolerance_max: scan
                .tolerances
                .iter()
                .copied()
                .fold(f64::NEG_INFINITY, f64::max),
        }),
        grid_meshing: None,
        store_recovery: None,
        bagrep_face_gp: None,
        seebody_gp: None,
        no_surface_display: None,
        feature_tree: None,
        e5_planar_body: None,
        quality: None,
        mass_properties: None,
    };
    Ok(ExportOutcome {
        summary,
        vertices,
        triangles,
        curves: Vec::new(),
        tri_colors: Vec::new(),
    })
}

/// The structured-point-grid route for a part with no facets and no a5 frame.
///
/// This is an **inference**: the carrier bytes pin a ``rows x cols`` point
/// net, and the mesh is two triangles per cell with a consistent winding
/// from the station order — connectivity is *candidate*, never a decoded
/// surface.  A part whose grid does not triangulate falls to the
/// display-carrier route: its decoded points are shown, never
/// triangulated.
fn grid_fallback(
    data: &[u8],
    original: Option<ExportError>,
    previous: Option<ExportOutcome>,
    spans: &[(usize, usize)],
) -> Result<ExportOutcome, ExportError> {
    let scan = grid::scan_part(data);
    if !scan.has_mesh() {
        return face_gp_fallback(data, original, previous, spans, &scan);
    }
    let vertices = scan.vertices.clone();
    let triangles = scan.triangles.clone();
    let stats = mesh::mesh_stats(&triangles);
    let mut warnings = vec![Warning {
        class: WARN_GRID_MESHED.to_string(),
        detail: format!(
            "{} structured point grid(s) triangulated from {} candidate(s) on \
             {} station rows x {} sample columns in total, two triangles per cell \
             with a consistent winding from the station order: connectivity is an \
             INFERENCE (candidate), not a decoded surface — the carriers are \
             row-major f64 point nets, not NURBS heads \
             (docs/evidence/2026-11-19-grid-meshing.md)",
            scan.meshed, scan.shaped, scan.station_rows, scan.columns,
        ),
    }];
    if scan.refused > 0 {
        let refusals = scan
            .refusals
            .iter()
            .map(|(reason, count)| format!("{reason}={count}"))
            .collect::<Vec<_>>()
            .join(", ");
        let mut detail = format!(
            "{} grid candidate(s) refused ({}); their bytes were not emitted",
            scan.refused, refusals,
        );
        if scan.relaxed > 0 {
            detail.push_str(&format!(
                "; {} of them recovered by the station-collapse/zero-area-skip relaxation (#59)",
                scan.relaxed,
            ));
        }
        warnings.push(Warning {
            class: WARN_GRID_REFUSED.to_string(),
            detail,
        });
    }
    if stats.boundary_edges > 0 {
        warnings.push(Warning {
            class: WARN_OPEN_SHELL.to_string(),
            detail: format!(
                "{} boundary edges: every grid sheet is an open sheet by nature, \
                 and grids are concatenated with disjoint index spaces (no \
                 topology join is attempted)",
                stats.boundary_edges,
            ),
        });
    }
    let unused = vertices.len() - mesh::used_vertex_count(&triangles, vertices.len());
    if unused > 0 {
        warnings.push(Warning {
            class: WARN_UNUSED_VERTICES.to_string(),
            detail: format!(
                "{} of {} grid vertices are not referenced by any exported \
                 triangle",
                unused,
                vertices.len(),
            ),
        });
    }
    let (bbox_min, bbox_max) = mesh::bounding_box(&vertices)
        .expect("the grid fallback always carries at least one triangle's vertices");
    let summary = ExportSummary {
        schema_version: EXPORT_SCHEMA_VERSION,
        vertex_count: vertices.len(),
        triangle_count: triangles.len(),
        bounding_box: BoundingBox {
            min: bbox_min,
            max: bbox_max,
        },
        warnings,
        store_ordinal: 0,
        origin_kind: store::ORIGIN_KIND_BLOCK.to_string(),
        pool_group_count: 0,
        facet_candidate_count: 0,
        facet_record_count: 0,
        degenerate_triangle_count: 0,
        mesh: MeshBlock {
            edge_count: stats.edge_count,
            manifold: stats.manifold,
            closed: stats.closed,
            oriented: stats.oriented,
            boundary_edge_count: stats.boundary_edges,
        },
        composite: None,
        surface_tessellation: None,
        grid_meshing: Some(GridMeshing {
            block: scan.block,
            carriers: scan.carriers,
            shaped: scan.shaped,
            meshed: scan.meshed,
            refused: scan.refused,
            relaxed: scan.relaxed,
            refusals: scan.refusals.clone(),
            duplicate_grids: scan.duplicate_grids,
            station_rows: scan.station_rows,
            columns: scan.columns,
            station_monotone: scan.monotone_grids,
            points: scan.points,
            connectivity: grid::CONNECTIVITY.to_string(),
        }),
        store_recovery: None,
        bagrep_face_gp: None,
        seebody_gp: None,
        no_surface_display: None,
        feature_tree: None,
        e5_planar_body: None,
        quality: None,
        mass_properties: None,
    };
    Ok(ExportOutcome {
        summary,
        vertices,
        triangles,
        curves: Vec::new(),
        tri_colors: Vec::new(),
    })
}

/// The ``CATSurfacicRep`` patch-stream route for a part with no facets,
/// no a5 frame and no triangulable grid (#63) — the twin's
/// :func:`catpart.geometry.export._face_gp_fallback`.
///
/// The record's ``0x51`` patch sub-records decode under the CAT3DFaceGP
/// law (:mod:`catpart.geometry.face_gp` — decoded connectivity under
/// the approved design's strict per-sub-record gate: byte-exact
/// closure, mult-3 in-bounds indices, no repeated-index triangle,
/// self-manifold; the gated members fold in order under the unordered
/// dedup and the incremental ``mesh_safe`` guard).  A part whose gated
/// sub-records fold into a non-empty manifold mesh exports it — the
/// declared point arrays are the vertices, source label
/// ``bagrep-face-gp`` — replacing the store path's vertices-only
/// success when there is one (triangles carry strictly more
/// information than the empty-mesh vertices-only export).  A part with
/// no gated sub-records, no clean declared array or no folded triangle
/// falls through to the display-carrier route with its summary
/// unchanged: every pre-face-gp output is byte-identical.
fn face_gp_fallback(
    data: &[u8],
    original: Option<ExportError>,
    previous: Option<ExportOutcome>,
    spans: &[(usize, usize)],
    grid_scan: &grid::GridScan,
) -> Result<ExportOutcome, ExportError> {
    let scan = match face_gp::scan_part(data) {
        Some(scan) => scan,
        None => return seebody_fallback(data, original, previous, spans, grid_scan),
    };

    let vertices = scan.vertices.clone();
    let triangles = scan.triangles.clone();
    let stats = mesh::mesh_stats(&triangles);
    let mut warnings: Vec<Warning> = previous
        .as_ref()
        .map(|outcome| outcome.summary.warnings.clone())
        .unwrap_or_default();
    warnings.push(Warning {
        class: WARN_FACE_GP_MESHED.to_string(),
        detail: face_gp::warning_detail(&scan),
    });
    if scan.dedup_dropped > 0 {
        warnings.push(Warning {
            class: WARN_DEDUP.to_string(),
            detail: format!(
                "{} duplicate unordered triangles dropped in the face-gp \
                 assembly (the same three vertex indices re-listed by a \
                 later sub-record; first copy wins, its winding kept — the \
                 composite stage-15 dedup lever, #63)",
                scan.dedup_dropped,
            ),
        });
    }
    if grid_scan.has_candidates() && grid_scan.refused > 0 {
        let refusals = grid_scan
            .refusals
            .iter()
            .map(|(reason, count)| format!("{reason}={count}"))
            .collect::<Vec<_>>()
            .join(", ");
        warnings.push(Warning {
            class: WARN_GRID_REFUSED.to_string(),
            detail: format!(
                "{} of {} structured grid candidate(s) refused ({}); no \
                 triangle was emitted and their points are displayed as \
                 carriers (docs/evidence/2026-11-19-no-surface-fallback.md)",
                grid_scan.refused, grid_scan.shaped, refusals,
            ),
        });
    }
    if stats.boundary_edges > 0 {
        warnings.push(Warning {
            class: WARN_OPEN_SHELL.to_string(),
            detail: format!(
                "{} boundary edges: the mesh is a manifold but not closed \
                 (G3 F6: sheet-like open shells are legitimate geometry, \
                 and patch streams are concatenated with disjoint index \
                 spaces — no topology join is attempted between records)",
                stats.boundary_edges,
            ),
        });
    }
    let unused = vertices.len() - mesh::used_vertex_count(&triangles, vertices.len());
    if unused > 0 {
        warnings.push(Warning {
            class: WARN_UNUSED_VERTICES.to_string(),
            detail: format!(
                "{} of {} bagrep face-gp vertices are not referenced by any \
                 exported triangle",
                unused,
                vertices.len(),
            ),
        });
    }

    let (bbox_min, bbox_max) = mesh::bounding_box(&vertices)
        .expect("the face-gp fallback always carries at least one triangle's vertices");
    let summary = ExportSummary {
        schema_version: EXPORT_SCHEMA_VERSION,
        vertex_count: vertices.len(),
        triangle_count: triangles.len(),
        bounding_box: BoundingBox {
            min: bbox_min,
            max: bbox_max,
        },
        warnings,
        store_ordinal: 0,
        origin_kind: store::ORIGIN_KIND_BLOCK.to_string(),
        pool_group_count: 0,
        facet_candidate_count: 0,
        facet_record_count: 0,
        degenerate_triangle_count: 0,
        mesh: MeshBlock {
            edge_count: stats.edge_count,
            manifold: stats.manifold,
            closed: stats.closed,
            oriented: stats.oriented,
            boundary_edge_count: stats.boundary_edges,
        },
        composite: None,
        surface_tessellation: None,
        grid_meshing: None,
        bagrep_face_gp: Some(BagrepFaceGp {
            source: face_gp::SOURCE.to_string(),
            records: scan.records,
            sub_records: scan.sub_records,
            sub_records_gated: scan.sub_records_gated,
            guard_refused: scan.guard_refused,
            dedup_dropped: scan.dedup_dropped,
            sub_records_counter: scan.sub_records_counter,
            sub_records_counter_gated: scan.sub_records_counter_gated,
            declared_faces: scan.declared_faces,
        }),
        seebody_gp: None,
        store_recovery: None,
        no_surface_display: None,
        feature_tree: None,
        e5_planar_body: None,
        quality: None,
        mass_properties: None,
    };
    Ok(ExportOutcome {
        summary,
        vertices,
        triangles,
        curves: Vec::new(),
        tri_colors: Vec::new(),
    })
}

/// The compact ``CATSeeBodyCont`` face-GP route (W26, 2026-11-24) —
/// the twin's :func:`catpart.geometry.export._seebody_fallback`.
///
/// The official ``empty-mesh`` parts carry a declared vertex region
/// with a 2-bit LCP table and ``0x51``/``0x50`` face records under the
/// CAT3DFaceGP law (:mod:`super::seebody_gp`), but no 01 06 pool for
/// the composite route and no ``CATSurfacicRep`` span for the face-gp
/// route.  A part whose compact nodes walk exact and whose gated
/// records fold into a non-empty manifold mesh exports it — source
/// label ``seebody-compact-face-gp`` — replacing the store path's
/// vertices-only success when there is one.  A part with no walk-exact
/// compact node or no folded triangle falls through to the
/// display-carrier route with its summary unchanged.
fn seebody_fallback(
    data: &[u8],
    original: Option<ExportError>,
    previous: Option<ExportOutcome>,
    spans: &[(usize, usize)],
    grid_scan: &grid::GridScan,
) -> Result<ExportOutcome, ExportError> {
    let scan = match seebody_gp::scan_part(data) {
        Some(scan) => scan,
        None => return display_fallback(data, original, previous, spans, grid_scan),
    };
    Ok(seebody_export(scan, previous, Some(grid_scan)))
}

/// Whether a compact see-body mesh should win over an untrimmed surface mesh.
///
/// Measured property, never a part list: a mesh that closes wins; an open
/// one wins only when every declared record was read and accepted (no face
/// lost) and it has fewer boundary edges than the mesh it replaces.
fn seebody_preferred(scan: &seebody_gp::SeeBodyScan, surface_boundary_edges: usize) -> bool {
    if scan.triangles.is_empty() {
        return false;
    }
    let stats = mesh::mesh_stats(&scan.triangles);
    if stats.boundary_edges == 0 {
        return true;
    }
    scan.records_accepted == scan.records_total && stats.boundary_edges < surface_boundary_edges
}

/// Build the export of one decoded compact see-body scan.
fn seebody_export(
    scan: seebody_gp::SeeBodyScan,
    previous: Option<ExportOutcome>,
    grid_scan: Option<&grid::GridScan>,
) -> ExportOutcome {
    let vertices = scan.vertices.clone();
    let triangles = scan.triangles.clone();
    let stats = mesh::mesh_stats(&triangles);
    let mut warnings: Vec<Warning> = previous
        .as_ref()
        .map(|outcome| outcome.summary.warnings.clone())
        .unwrap_or_default();
    warnings.push(Warning {
        class: WARN_SEEBODY_GP_MESHED.to_string(),
        detail: seebody_gp::warning_detail(&scan),
    });
    if let Some(grid_scan) = grid_scan
        && grid_scan.has_candidates()
        && grid_scan.refused > 0
    {
        let refusals = grid_scan
            .refusals
            .iter()
            .map(|(reason, count)| format!("{reason}={count}"))
            .collect::<Vec<_>>()
            .join(", ");
        warnings.push(Warning {
            class: WARN_GRID_REFUSED.to_string(),
            detail: format!(
                "{} of {} structured grid candidate(s) refused ({}); no \
                 triangle was emitted and their points are displayed as \
                 carriers (docs/evidence/2026-11-19-no-surface-fallback.md)",
                grid_scan.refused, grid_scan.shaped, refusals,
            ),
        });
    }
    if stats.boundary_edges > 0 {
        warnings.push(Warning {
            class: WARN_OPEN_SHELL.to_string(),
            detail: format!(
                "{} boundary edges: the mesh is a manifold but not closed \
                 (G3 F6: sheet-like open shells are legitimate geometry, \
                 and compact see-body nodes are concatenated with disjoint \
                 index spaces — no topology join is attempted)",
                stats.boundary_edges,
            ),
        });
    }
    let unused = vertices.len() - mesh::used_vertex_count(&triangles, vertices.len());
    if unused > 0 {
        warnings.push(Warning {
            class: WARN_UNUSED_VERTICES.to_string(),
            detail: format!(
                "{} of {} compact see-body vertices are not referenced by \
                 any exported triangle",
                unused,
                vertices.len(),
            ),
        });
    }

    let mut distinct_colors = scan.tri_colors.clone();
    distinct_colors.sort_unstable();
    distinct_colors.dedup();
    let (bbox_min, bbox_max) = mesh::bounding_box(&vertices)
        .expect("the see-body fallback always carries at least one triangle's vertices");
    let summary = ExportSummary {
        schema_version: EXPORT_SCHEMA_VERSION,
        vertex_count: vertices.len(),
        triangle_count: triangles.len(),
        bounding_box: BoundingBox {
            min: bbox_min,
            max: bbox_max,
        },
        warnings,
        store_ordinal: 0,
        origin_kind: store::ORIGIN_KIND_BLOCK.to_string(),
        pool_group_count: 0,
        facet_candidate_count: 0,
        facet_record_count: 0,
        degenerate_triangle_count: 0,
        mesh: MeshBlock {
            edge_count: stats.edge_count,
            manifold: stats.manifold,
            closed: stats.closed,
            oriented: stats.oriented,
            boundary_edge_count: stats.boundary_edges,
        },
        composite: None,
        surface_tessellation: None,
        grid_meshing: None,
        bagrep_face_gp: None,
        seebody_gp: Some(SeeBodyGp {
            source: seebody_gp::SOURCE.to_string(),
            nodes: scan.nodes,
            full_write_nodes: scan.full_write_nodes,
            records_total: scan.records_total,
            records_exact_close: scan.records_exact_close,
            records_accepted: scan.records_accepted,
            degenerate_filtered: scan.degenerate_filtered,
            native_color_count: distinct_colors.len(),
        }),
        store_recovery: None,
        no_surface_display: None,
        feature_tree: None,
        e5_planar_body: None,
        quality: None,
        mass_properties: None,
    };
    ExportOutcome {
        summary,
        vertices,
        triangles,
        curves: Vec::new(),
        tri_colors: scan.tri_colors,
    }
}

/// Display the decoded carriers of a part with no surface, or fail — the
/// twin's :func:`catpart.geometry.export._display_fallback`.
///
/// The last rung: the part has no facet triangles, no evaluable
/// ``a5 03 34`` surface and no triangulable grid.  Its decoded carriers
/// — the 3-divisible f64 point runs, the store path's pool when it
/// succeeded vertices-only, and the ``33 3X`` curve records inside the
/// located store bodies and the ``CATPrtCont`` regions — are returned as
/// ``points`` (flat f32 xyz) and ``curve_segments`` (flat pairs of point
/// indices, only where the ``33 32`` law pins ``P -> P+Q``) on the
/// summary's ``no_surface_display`` block.  Nothing is triangulated,
/// welded or joined.  A part with no displayable carrier keeps its
/// pre-display classification (``original``), or its vertices-only
/// success when the store path returned one.
fn display_fallback(
    data: &[u8],
    original: Option<ExportError>,
    previous: Option<ExportOutcome>,
    spans: &[(usize, usize)],
    grid_scan: &grid::GridScan,
) -> Result<ExportOutcome, ExportError> {
    let pool_vertices: Vec<(f64, f64, f64)> = previous
        .as_ref()
        .map(|outcome| outcome.vertices.clone())
        .unwrap_or_default();
    let scan = display::scan_part(data, spans, &pool_vertices);
    if let Some((body, route)) = e5_planar::decode(data)
        .map(|b| (b, WARN_E5_PLANAR_BODY_MESHED))
        .or_else(|| early_brep::decode(data).map(|b| (b, WARN_EARLY_BREP_BODY_MESHED)))
        .or_else(|| framed_brep::decode(data).map(|b| (b, WARN_FRAMED_BREP_BODY_MESHED)))
    {
        return Ok(e5_planar_outcome(
            data, previous, scan, grid_scan, body, route,
        ));
    }
    if !scan.has_carriers() {
        if let Some(previous) = previous {
            return Ok(previous);
        }
        return Err(original.expect("the store path raised before the fallback"));
    }
    Ok(display_summary(data, previous, scan, grid_scan))
}

/// The display fallback's summary (the carriers' block, the optional
/// additive ``feature_tree`` block, the shared shape) — the twin's
/// ``_display_summary``.
fn display_summary(
    data: &[u8],
    previous: Option<ExportOutcome>,
    scan: display::DisplayScan,
    grid_scan: &grid::GridScan,
) -> ExportOutcome {
    let flat_points: Vec<f64> = scan
        .points
        .iter()
        .flat_map(|(x, y, z)| [*x, *y, *z])
        .collect();
    let flat_segments: Vec<u32> = scan
        .segments
        .iter()
        .flat_map(|(first, second)| [*first, *second])
        .collect();
    let mut warnings: Vec<Warning> = previous
        .as_ref()
        .map(|outcome| outcome.summary.warnings.clone())
        .unwrap_or_default();
    warnings.push(Warning {
        class: WARN_NO_SURFACE_DISPLAY.to_string(),
        detail: format!(
            "no surface decoded: {} decoded carrier points, {} law-pinned \
             curve segments — the 3-divisible f64 point runs, the store pool \
             when it exists, the 33 3X record centers, and the bag-rep \
             count-framed f32 arrays ({} points in {} array(s), source \
             bagrep-f32-points); a segment only where the 33 32 [P][Q][P]+|Q| \
             laws hold. This is a faithful display of the decoded carriers, \
             not a surface reconstruction: no triangle is emitted, no point \
             is welded and no connectivity is inferred \
             (docs/evidence/2026-11-19-no-surface-fallback.md, \
             docs/evidence/2026-11-19-bagrep.md)",
            scan.points.len(),
            scan.segments.len(),
            scan.bagrep_points,
            scan.bagrep_arrays,
        ),
    });
    if scan.polyline_segments > 0 {
        // Additive, only where a list resolved (the twin's suffix): the
        // sentence above names the 33 32 law as the only segment source,
        // which stays true on every part without a resolved 01 01 record.
        let last = warnings.len() - 1;
        warnings[last].detail.push_str(&format!(
            "; plus {} segments from {} 01 01 polyline records whose \
             references are read as the clean pool's lexicographic ranks \
             (E3 grammar; F2 numbering, a candidate reading for these \
             lists, dyn-829)",
            scan.polyline_segments,
            scan.polyline_records - scan.polyline_skipped,
        ));
    }
    if grid_scan.has_candidates() && grid_scan.refused > 0 {
        let refusals = grid_scan
            .refusals
            .iter()
            .map(|(reason, count)| format!("{reason}={count}"))
            .collect::<Vec<_>>()
            .join(", ");
        warnings.push(Warning {
            class: WARN_GRID_REFUSED.to_string(),
            detail: format!(
                "{} of {} structured grid candidate(s) refused ({}); no \
                 triangle was emitted and their points are displayed as \
                 carriers (docs/evidence/2026-11-19-no-surface-fallback.md)",
                grid_scan.refused, grid_scan.shaped, refusals,
            ),
        });
    }
    let block = NoSurfaceDisplay {
        block: scan.block,
        kind: display::KIND.to_string(),
        surface: display::SURFACE,
        label: scan.label(),
        points: flat_points,
        curve_segments: flat_segments,
        point_count: scan.points.len(),
        curve_segment_count: scan.segments.len(),
        regions: scan.regions,
        pool_points: scan.pool_points,
        point_runs: scan.point_runs,
        run_points: scan.run_points,
        curve_records: scan.curve_records,
        decoded_curve_records: scan.decoded_curve_records,
        skipped_curve_records: scan.skipped_curve_records,
        curve_points: scan.curve_points,
        line_records: scan.line_records,
        families: scan.families.clone(),
        sources: scan.sources(),
        bagrep_regions: scan.bagrep_regions,
        bagrep_arrays: scan.bagrep_arrays,
        bagrep_floats: scan.bagrep_floats,
        bagrep_points: scan.bagrep_points,
        bagrep_skipped: scan.bagrep_skipped,
        grid_shaped: grid_scan.has_candidates().then_some(grid_scan.shaped),
        grid_refusals: grid_scan
            .has_candidates()
            .then(|| grid_scan.refusals.clone()),
    };

    if let Some(previous) = previous {
        let mut summary = previous.summary.clone();
        summary.warnings = warnings;
        summary.no_surface_display = Some(block);
        let tree = display::scan_feature_tree(data);
        if tree.has_tree() {
            summary.feature_tree = Some(FeatureTreeBlock {
                source: display::SOURCE_FEATURE_TREE.to_string(),
                kind: display::FEATURE_KIND.to_string(),
                surface: display::SURFACE,
                containers: FeatureTreeContainers {
                    catprtcont: tree.containers,
                },
                features: tree
                    .features
                    .iter()
                    .map(|(typ, count, offset)| FeatureTreeFeature {
                        r#type: typ.clone(),
                        count: *count,
                        first_offset: *offset,
                    })
                    .collect(),
                feature_names: tree.feature_names,
            });
        }
        return ExportOutcome {
            summary,
            vertices: previous.vertices,
            triangles: previous.triangles,
            curves: previous.curves,
            tri_colors: previous.tri_colors,
        };
    }

    // No decoded carrier point (only reachable on the E5 body rung): the
    // twin's zero box (finite, min <= max).
    let (bbox_min, bbox_max) =
        mesh::bounding_box(&scan.points).unwrap_or(([0.0, 0.0, 0.0], [0.0, 0.0, 0.0]));
    let summary = ExportSummary {
        schema_version: EXPORT_SCHEMA_VERSION,
        vertex_count: 0,
        triangle_count: 0,
        bounding_box: BoundingBox {
            min: bbox_min,
            max: bbox_max,
        },
        warnings,
        store_ordinal: 0,
        origin_kind: store::ORIGIN_KIND_BLOCK.to_string(),
        pool_group_count: 0,
        facet_candidate_count: 0,
        facet_record_count: 0,
        degenerate_triangle_count: 0,
        mesh: MeshBlock {
            edge_count: 0,
            manifold: true,
            closed: true,
            oriented: true,
            boundary_edge_count: 0,
        },
        composite: None,
        surface_tessellation: None,
        grid_meshing: None,
        store_recovery: None,
        bagrep_face_gp: None,
        seebody_gp: None,
        no_surface_display: Some(block),
        feature_tree: None,
        e5_planar_body: None,
        quality: None,
        mass_properties: None,
    };
    let mut outcome = ExportOutcome {
        summary,
        vertices: Vec::new(),
        triangles: Vec::new(),
        curves: Vec::new(),
        tri_colors: Vec::new(),
    };
    let tree = display::scan_feature_tree(data);
    if tree.has_tree() {
        outcome.summary.feature_tree = Some(FeatureTreeBlock {
            source: display::SOURCE_FEATURE_TREE.to_string(),
            kind: display::FEATURE_KIND.to_string(),
            surface: display::SURFACE,
            containers: FeatureTreeContainers {
                catprtcont: tree.containers,
            },
            features: tree
                .features
                .iter()
                .map(|(typ, count, offset)| FeatureTreeFeature {
                    r#type: typ.clone(),
                    count: *count,
                    first_offset: *offset,
                })
                .collect(),
            feature_names: tree.feature_names,
        });
    }
    outcome
}

/// The display fallback's E5 face-body rung — the twin's
/// ``planar_body`` branch of ``_display_fallback``: the display summary
/// with its ``no-surface-display`` warning replaced by
/// ``e5-planar-body-meshed`` and the decoded closed shell as the mesh.
fn e5_planar_outcome(
    data: &[u8],
    previous: Option<ExportOutcome>,
    scan: display::DisplayScan,
    grid_scan: &grid::GridScan,
    body: e5_planar::PlanarBodyMesh,
    route: &str,
) -> ExportOutcome {
    let base = display_summary(data, previous, scan, grid_scan);
    let mut summary = base.summary;
    summary
        .warnings
        .retain(|warning| warning.class != WARN_NO_SURFACE_DISPLAY);
    let detail = if route == WARN_EARLY_BREP_BODY_MESHED {
        format!(
            "the largest early-V5 b3-chained B-rep body ({} class-0 faces) \
             framed into E5 records and decoded through class-0xc8/0xc9/0xca \
             surface records, bounded class-0x96/0xa0/0x9b p-curves and \
             class-0xff edge-use vertex IDs; the resulting shell is closed, \
             manifold and oriented (docs/evidence/2026-12-21-c810-early-brep.md)",
            body.face_ids.len(),
        )
    } else if route == WARN_FRAMED_BREP_BODY_MESHED {
        format!(
            "the largest length-framed CATPrtCont B-rep body ({} class-0 faces) \
             translated into E5 records and decoded through class-0xc8/0xc9/0xca \
             surface records, bounded class-0x96/0xa0/0x9b p-curves and \
             class-0xff edge-use vertex IDs; the resulting shell is closed, \
             manifold and oriented (docs/evidence/2026-12-23-dyn-935-framed-solids.md)",
            body.face_ids.len(),
        )
    } else {
        format!(
            "the largest directly linked E5 face body ({} class-0 faces) decoded \
             through class-0xc8/0xc9/0xca surface records, bounded \
             class-0x96/0xa0/0x9b p-curves and class-0xff edge-use vertex IDs; \
             the resulting shell is closed, manifold and oriented \
             (docs/evidence/2026-12-11-e5-planar-body.md)",
            body.face_ids.len(),
        )
    };
    summary.warnings.push(Warning {
        class: route.to_string(),
        detail,
    });
    let stats = mesh::mesh_stats(&body.triangles);
    let (bbox_min, bbox_max) = mesh::bounding_box(&body.vertices)
        .expect("a decoded E5 body carries at least four vertices");
    summary.vertex_count = body.vertices.len();
    summary.triangle_count = body.triangles.len();
    summary.bounding_box = BoundingBox {
        min: bbox_min,
        max: bbox_max,
    };
    summary.degenerate_triangle_count = 0;
    summary.mesh = MeshBlock {
        edge_count: stats.edge_count,
        manifold: stats.manifold,
        closed: stats.closed,
        oriented: stats.oriented,
        boundary_edge_count: stats.boundary_edges,
    };
    summary.e5_planar_body = Some(E5PlanarBody {
        body_id: body.body_id,
        face_ids: body.face_ids,
        connectivity: "decoded-edge-use-vertex-ids".to_string(),
        body_selection: "unique-largest-linked-body".to_string(),
        planar_faces_convex: body.planar_faces_convex,
    });
    ExportOutcome {
        summary,
        vertices: body.vertices,
        triangles: body.triangles,
        curves: base.curves,
        tri_colors: Vec::new(),
    }
}

/// Decode ``data``'s first exportable nested store — the twin's
/// :func:`catpart.geometry.export._export_store_data`.
///
/// ``spans`` collects every located store body ``(body_lo, body_hi)`` in
/// probe order — the display fallback walks exactly those regions, the
/// same bytes the exporter already trusted.
pub fn export_store_data(data: &[u8]) -> Result<ExportOutcome, ExportError> {
    let mut spans: Vec<(usize, usize)> = Vec::new();
    export_store_data_collect(data, &mut spans)
}

fn export_store_data_collect(
    data: &[u8],
    spans: &mut Vec<(usize, usize)>,
) -> Result<ExportOutcome, ExportError> {
    let size = data.len();
    let d8_outer = if size >= 12 {
        u32::from_be_bytes([data[8], data[9], data[10], data[11]]) as usize
    } else {
        0
    };
    let blocks = store::valid_blocks(data);
    let stdcont: Vec<usize> = blocks
        .iter()
        .filter(|(_, nm)| nm == "CATStdCont")
        .map(|(b, _)| *b)
        .collect();
    let xdoclink: Vec<usize> = blocks
        .iter()
        .filter(|(_, nm)| nm == "CATXDocLinkCont")
        .map(|(b, _)| *b)
        .collect();
    let seebody: Vec<usize> = blocks
        .iter()
        .filter(|(_, nm)| nm == "CATSeeBodyCont")
        .map(|(b, _)| *b)
        .collect();
    let mut first_error: Option<ExportError> = None;
    let mut located = false;
    if let Some(outcome) = walk_candidates(
        data,
        &blocks,
        &stdcont,
        store::CONTAINER_STDCONT,
        d8_outer,
        &mut first_error,
        &mut located,
        spans,
    ) {
        return Ok(outcome);
    }
    if !located && first_error.is_none() {
        // Stage 3a recovery extension (#34): probe the non-CATStdCont
        // containers, xdoclink first (G1's next_block_store family is
        // xdoc-carrying, R19), then seebody. Parts whose CATStdCont
        // store located — or whose CATStdCont header raised — never
        // reach these probes, so every pre-stage-3a classification
        // except missing-geometry-store is unchanged.
        for (tag, cands) in [
            (store::CONTAINER_XDOCLINK, &xdoclink),
            (store::CONTAINER_SEEBODY, &seebody),
        ] {
            if let Some(outcome) = walk_candidates(
                data,
                &blocks,
                cands,
                tag,
                d8_outer,
                &mut first_error,
                &mut located,
                spans,
            ) {
                return Ok(outcome);
            }
        }
        if !located && first_error.is_none() {
            // Stage 12 recovery extension (#34, 2026-11-13): the final
            // probe family — every remaining valid block whatever its
            // doc-type name (the corpus mass: CATBRepModeContainer,
            // CameraStartupContainer, contmeasure, ... — the stage-12
            // census measured 53 recoverable stores there, 12 of them
            // exporting through the committed laws). Same locate law,
            // same fail-closed rules, probed only when the three named
            // families found nothing; the block's own name travels on
            // the summary (``store_recovery.container_name``).
            let others: Vec<usize> = blocks
                .iter()
                .filter(|(_, nm)| !store::NAMED_PROBE_CONTAINERS.contains(&nm.as_str()))
                .map(|(b, _)| *b)
                .collect();
            if let Some(outcome) = walk_candidates(
                data,
                &blocks,
                &others,
                store::CONTAINER_OTHER,
                d8_outer,
                &mut first_error,
                &mut located,
                spans,
            ) {
                return Ok(outcome);
            }
            if !located && first_error.is_none() {
                if stdcont.is_empty() {
                    return Err(ExportError::new(
                        MISSING_GEOMETRY_STORE,
                        "no CATStdCont storage block in the file and no \
                         validated nested stream store in any \
                         CATXDocLinkCont/CATSeeBodyCont region (G1 N1: \
                         204/1,377 dev parts carry no CATStdCont; stage-3a \
                         probes exhausted)",
                    ));
                }
                return Err(ExportError::new(
                    MISSING_GEOMETRY_STORE,
                    "no validated nested stream store in any CATStdCont/\
                     CATXDocLinkCont/CATSeeBodyCont region (G1 N10 miss \
                     taxonomy: none_in_region / embedded_doc families; \
                     stage-3a probes exhausted)",
                ));
            }
        }
    }
    Err(first_error.expect("the twin's `raise first_error`: a store located and failed decode"))
}

/// One probe family's candidate walk (the twin's per-family
/// ``for ordinal, blk in enumerate(cands)`` loop). ``first_error``
/// keeps the FIRST classification across the whole search; a decoded
/// store ends the search with the outcome.
#[allow(clippy::too_many_arguments)]
fn walk_candidates(
    data: &[u8],
    blocks: &[(usize, String)],
    cands: &[usize],
    container: &'static str,
    d8_outer: usize,
    first_error: &mut Option<ExportError>,
    located: &mut bool,
    spans: &mut Vec<(usize, usize)>,
) -> Option<ExportOutcome> {
    for (ordinal, blk) in cands.iter().enumerate() {
        let span = match store::locate_store(data, *blk, blocks, d8_outer, container) {
            Ok(None) => continue,
            Ok(Some(span)) => span,
            Err(exc) => {
                if first_error.is_none() {
                    *first_error = Some(exc);
                }
                continue;
            }
        };
        *located = true;
        spans.push((span.body_lo, span.body_hi));
        match export_store(data, &span, ordinal) {
            Ok(outcome) => return Some(outcome),
            Err(exc) => {
                if first_error.is_none() {
                    *first_error = Some(recovered_error(exc, &span, data));
                }
            }
        }
    }
    None
}

/// Record the recovery provenance on a recovered store's failure — the
/// twin's :func:`catpart.geometry.export._recovered_error`.
///
/// A store recovered by the stage-3a/stage-12 extensions (a
/// non-``CATStdCont`` probe, or a relaxed tail law) that then fails
/// the decode keeps its classification with the probe/law named in
/// the detail; a store the shipped law located passes through
/// unchanged. The stage-12 ``other-container`` family also names the
/// block's doc-type name.
fn recovered_error(exc: ExportError, span: &store::StoreSpan, data: &[u8]) -> ExportError {
    if span.container == store::CONTAINER_STDCONT && span.tail_law == store::TAIL_LAW_SHIPPED {
        return exc;
    }
    let mut where_probe = format!("{} probe", span.container);
    if span.container == store::CONTAINER_OTHER {
        let name = store::block_name(data, span.block_start).0;
        where_probe = format!("{} ({name}) probe", span.container);
    }
    ExportError::new(
        exc.error_class,
        format!(
            "{} [store recovered via the {where_probe}, {} tail law]",
            exc.detail, span.tail_law
        ),
    )
}

/// The ``store_recovery`` summary record for a recovered store (stage
/// 3a/stage-12 provenance, emitted on BOTH decode paths) — the twin's
/// :func:`catpart.geometry.export._store_recovery_record`. ``None`` on
/// stores the shipped law located.
fn store_recovery_record(data: &[u8], span: &store::StoreSpan) -> Option<StoreRecovery> {
    if span.container == store::CONTAINER_STDCONT && span.tail_law == store::TAIL_LAW_SHIPPED {
        return None;
    }
    let container_name = if span.container == store::CONTAINER_OTHER {
        Some(store::block_name(data, span.block_start).0)
    } else {
        None
    };
    Some(StoreRecovery {
        container: span.container.to_string(),
        tail_law: span.tail_law.to_string(),
        container_name,
    })
}

/// Decode one store span through G3's export gate — the twin's
/// :func:`catpart.geometry.export._export_store` (the clean path; the
/// composite route is the V2 fail-closed arm documented in the module
/// header).
fn export_store(
    data: &[u8],
    span: &store::StoreSpan,
    ordinal: usize,
) -> Result<ExportOutcome, ExportError> {
    let (groups, kinds) = pool::scan_pool_groups(data, span.body_lo, span.body_hi)?;
    if pool::has_composite_space(&kinds) {
        // G6 stage 2c (#34): composite stores decode under the recovered
        // identity law — V3 (ticket #42) ports the decode (the
        // module-header note above documented the V2 fail-closed
        // interim; the route is real from V3 stage 1).
        return export_composite_store(data, span, ordinal, &groups, &kinds, false);
    }
    let flat: Vec<(f64, f64, f64)> = groups
        .iter()
        .flat_map(|group| group.vertices.iter().copied())
        .collect();
    if flat.is_empty() {
        // The twin routes the no-pool raise through the stage-13
        // second-chance element-space route (#34): the composite decode
        // either exports (a composite-path export) or declines and
        // THIS original error re-raises unchanged (fail-closed,
        // row-identical). W8: the original error routes through the
        // unclassified signature law — a body with no pinned payload
        // marker of any kind names ``empty-geometry-store``; any other
        // body keeps the original ``undecoded-variant`` error verbatim.
        return unrouted_element_space(
            data,
            span,
            ordinal,
            &groups,
            &kinds,
            unclassified::no_pool_error(data, span, &kinds),
        );
    }
    let lex = facets::reference_order(data, span.body_lo, span.body_hi, &flat);
    // The store-width context is bounded to the clean store class (#35,
    // 2026-11-10): composite stores never reach this line — they took
    // the composite path above — so the class knowledge this decode
    // already performed is always "clean" here.
    let mut scan = facets::scan_facets(data, span.body_lo, span.body_hi, true);
    // The short-form walk only discovers 4-byte headers.  The same body can
    // carry multi-primitive records with 5/6-byte headers; reuse the
    // composite reader's law instead of copying it.  Its accepted spans
    // never overlap a short record this walk shipped.
    let extended_elements: Vec<composite::Element> =
        lex.iter().map(|&i| (0u8, Some(flat[i]))).collect();
    let mut spans: Vec<(usize, usize)> = scan
        .records
        .iter()
        .map(|rec| (rec.offset, rec.end))
        .collect();
    let (extended, _) = composite::parse_extended_facet_records(
        data,
        span.body_lo,
        span.body_hi,
        flat.len() as u32,
        Some(&extended_elements),
        &spans,
    );
    spans.extend(extended.iter().map(|rec| (rec.offset, rec.end)));
    let unread = composite::unread_headers(data, span.body_lo, span.body_hi, spans.into_iter());
    scan.candidates = scan.records.len() + extended.len() + unread;
    scan.unresolved_candidates = unread;
    scan.extended = extended;
    let beyond = scan
        .records
        .iter()
        .map(|rec| rec.refs.iter().max().map(|&r| r as i64).unwrap_or(-1))
        .max()
        .unwrap_or(-1);
    if beyond >= flat.len() as i64 {
        // The twin routes the refs-beyond raise through the same
        // stage-13 second-chance route (see the no-pool arm above).
        return unrouted_element_space(
            data,
            span,
            ordinal,
            &groups,
            &kinds,
            ExportError::new(
                UNDECODED_VARIANT,
                format!(
                    "facet references beyond the pool: max ref {beyond} >= pool \
                     size {} (G3 open question 2 — a further element source or \
                     a second pool form; no guessing)",
                    flat.len()
                ),
            ),
        );
    }
    if unread > 0 && composite::declares_more_elements(data, span, flat.len()) {
        // The store declares more elements than its pool holds and the
        // clean reader left records unread: their references may point past
        // the pool. The composite decode gets the store; where its law does
        // not cover it, the clean mesh stands (N-265, #1147).
        if let Ok(outcome) = export_composite_store(data, span, ordinal, &groups, &kinds, true) {
            return Ok(outcome);
        }
    }
    let mut soup = facets::decode_soup(&flat, &lex, &scan);

    // No guard looks at the short records of a clean store, so a facet that
    // the file lists twice reaches the mesh twice.  The composite route's
    // stage-15 law applies here too: it acts only on a mesh that is not
    // manifold, and only when the result is manifold (#1196).  A clean store
    // has one index space, so the key is the index and not the position: the
    // wall that two boxes share is two facets, and both stay.  When a repeat
    // made the guard refuse an extended record, the mesh without the repeat
    // still has that hole, so the store keeps its triangles and fails L2.
    let mut stats = mesh::mesh_stats(&soup.triangles);
    let mut dedup = UnorderedDedup::Untouched;
    if !stats.manifold && soup.extended_refused == 0 {
        (soup.triangles, dedup) = composite::dedup_unordered(soup.triangles, None, &[]);
        if let UnorderedDedup::Dropped(_) = dedup {
            stats = mesh::mesh_stats(&soup.triangles);
        }
    }
    let mut warnings = match dedup {
        UnorderedDedup::Untouched => Vec::new(),
        UnorderedDedup::Dropped(dropped) => dedup_warnings(Some(dropped), None),
        UnorderedDedup::Declined(found) => dedup_warnings(None, Some(found)),
    };
    if soup.degenerate_skipped > 0 {
        warnings.push(Warning {
            class: WARN_DEGENERATE.to_string(),
            detail: format!(
                "{} degenerate strip triangles skipped (G3 F7 export convention)",
                soup.degenerate_skipped
            ),
        });
    }
    if soup.triangles.is_empty() {
        if scan.candidates == 0 {
            // G2 P7: pools can exist without connectivity — vertices only.
            warnings.push(Warning {
                class: WARN_NO_FACETS.to_string(),
                detail: "pool with no facet header candidates in the \
                         store body (G2 P7: pools can exist without \
                         connectivity); vertices exported without faces"
                    .to_string(),
            });
        } else {
            return Err(ExportError::new(
                UNDECODED_VARIANT,
                format!(
                    "no exportable facet content: {} header candidates, \
                     {} unparseable (gap variant content), skipped record \
                     markers {} — none of the pinned families (0x4a/0x42 \
                     strips, 0x4c polygons) produced a triangle (G3 open \
                     questions 3-5)",
                    scan.candidates,
                    scan.unresolved_candidates,
                    marker_names(&scan.skipped_markers)
                ),
            ));
        }
    }

    if !soup.triangles.is_empty() && stats.boundary_edges > 0 {
        warnings.push(Warning {
            class: WARN_OPEN_SHELL.to_string(),
            detail: format!(
                "{} boundary edges: the mesh is a manifold but not closed \
                 (G3 F6: sheet-like open shells are legitimate geometry, \
                 10/76 clean-store soups)",
                stats.boundary_edges
            ),
        });
    }
    if !soup.triangles.is_empty() {
        let unused = flat.len() - mesh::used_vertex_count(&soup.triangles, flat.len());
        if unused > 0 {
            warnings.push(Warning {
                class: WARN_UNUSED_VERTICES.to_string(),
                detail: format!(
                    "{unused} of {} pool vertices are not referenced by any \
                     exported triangle",
                    flat.len()
                ),
            });
        }
    }
    if !scan.skipped_markers.is_empty() || scan.unresolved_candidates > 0 {
        warnings.push(Warning {
            class: WARN_UNRESOLVED_FAMILY.to_string(),
            detail: format!(
                "{} unparseable facet header candidates; unexported \
                 families: {} (G3 open questions 3-5; in-pool loops of \
                 these markers still decode under the structural strip \
                 reading, without the pinned winding check)",
                scan.unresolved_candidates,
                if scan.skipped_markers.is_empty() {
                    "none".to_string()
                } else {
                    marker_names(&scan.skipped_markers)
                }
            ),
        });
    }

    if soup.extended_refused > 0 {
        warnings.push(Warning {
            class: WARN_EXTENDED_DECLINED.to_string(),
            detail: format!(
                "{} extended-header records declined by the manifold guard",
                soup.extended_refused
            ),
        });
    }

    let (bbox_min, bbox_max) = mesh::bounding_box(&flat).expect(
        "the twin's zip(*pool) ValueError arm: unreachable on the clean \
         path (the no-pool store raises undecoded-variant above)",
    );
    let mut summary = ExportSummary {
        schema_version: EXPORT_SCHEMA_VERSION,
        vertex_count: flat.len(),
        triangle_count: soup.triangles.len(),
        bounding_box: BoundingBox {
            min: bbox_min,
            max: bbox_max,
        },
        warnings,
        store_ordinal: ordinal,
        origin_kind: span.origin_kind.to_string(),
        pool_group_count: groups.len(),
        facet_candidate_count: scan.candidates,
        facet_record_count: scan.records.len() + scan.extended.len(),
        degenerate_triangle_count: soup.degenerate_skipped,
        mesh: MeshBlock {
            edge_count: stats.edge_count,
            manifold: stats.manifold,
            closed: stats.closed,
            oriented: stats.oriented,
            boundary_edge_count: stats.boundary_edges,
        },
        composite: None,
        surface_tessellation: None,
        grid_meshing: None,
        store_recovery: None,
        bagrep_face_gp: None,
        seebody_gp: None,
        no_surface_display: None,
        feature_tree: None,
        e5_planar_body: None,
        quality: None,
        mass_properties: None,
    };
    if span.container != store::CONTAINER_STDCONT || span.tail_law != store::TAIL_LAW_SHIPPED {
        // Stage 3a (#34): the store was recovered — name the probe and
        // the tail law on the summary (additive; absent on stores the
        // shipped law located). Stage 12 (#34): the other-container
        // family also names the block's doc-type name; the same record
        // emits on the composite path (V3).
        summary.store_recovery = Some(
            store_recovery_record(data, span).expect("a recovered span always yields a record"),
        );
    }
    // The twin's _self_check: the typed struct IS the schema shape (no
    // validator dependency; see the module header). The clean path has
    // no curve source — the §2.3 curves ride empty.
    Ok(ExportOutcome {
        summary,
        vertices: flat,
        triangles: soup.triangles,
        curves: Vec::new(),
        tri_colors: Vec::new(),
    })
}

/// The twin's :func:`catpart.geometry.export._marker_names`:
/// ``", ".join(f"0x{mk:02x}={n}" ...)`` over the sorted markers.
fn marker_names(skipped: &std::collections::BTreeMap<u8, u32>) -> String {
    skipped
        .iter()
        .map(|(mk, n)| format!("0x{mk:02x}={n}"))
        .collect::<Vec<_>>()
        .join(", ")
}

/// The twin's :func:`catpart.geometry.export._unrouted_element_space`
/// (the stage-13 second-chance element-space route, #34, 2026-11-13).
///
/// Fires ONLY where the clean path was about to raise the no-pool
/// error (G2 P8: no ``01 06`` vertex pool decoded) or the refs-beyond
/// error (G3 open question 2: facet references beyond the pool) — the
/// two failure classes the stage-13 census measured. A store whose
/// body carries a token-bearing list node is routed through the
/// UNCHANGED composite decode (``allow_unrouted_elements`` skips only
/// the marker-routing check; the stage-13 finding: the element space
/// beyond the pool IS the list node's point region, the composite
/// structure without its markers — docs/evidence/
/// 2026-11-13-stage13-elementspace.md sections 2-3). Every store the
/// route does not cover re-raises the ORIGINAL clean-path error
/// unchanged (fail-closed, row-identical); every previously-exporting
/// store returned before this function existed.
fn unrouted_element_space(
    data: &[u8],
    span: &store::StoreSpan,
    ordinal: usize,
    groups: &[pool::PoolGroup],
    kinds: &[Vec<u8>],
    original: ExportError,
) -> Result<ExportOutcome, ExportError> {
    match export_composite_store(data, span, ordinal, groups, kinds, true) {
        Ok(outcome) => Ok(outcome),
        Err(_) => Err(original),
    }
}

/// The outcome of the stage-15 dedup, as warnings of the export summary.
fn dedup_warnings(dropped: Option<u32>, declined: Option<u32>) -> Vec<Warning> {
    let mut warnings = Vec::new();
    if let Some(dropped) = dropped {
        warnings.push(Warning {
            class: WARN_DEDUP.to_string(),
            detail: format!(
                "{dropped} duplicate \
                 triangles dropped under the unordered-triangle dedup \
                 law (#34, stage-15 2026-11-13, review F1 family; \
                 COORDINATE identity 2026-11-18): the same three vertex \
                 POSITIONS re-written from a second record/loop or by a \
                 later rep re-listing an earlier rep's facet (opposite \
                 winding or a disjoint index space — the writer \
                 re-listed the facet; territory overlap 0); the emitted \
                 mesh was not-manifold and the deduplicated mesh is \
                 manifold, so the later copies dropped (the earliest \
                 emission unit's copy kept; the drop is area-preserving \
                 by construction — identical coordinates, identical \
                 area; degenerate skips untouched)"
            ),
        });
    }
    if let Some(declined) = declined {
        warnings.push(Warning {
            class: WARN_DEDUP_DECLINED.to_string(),
            detail: format!(
                "{declined} duplicate \
                 triangles found (the review F1 mechanism) but their \
                 removal leaves the mesh not-manifold — the dedup \
                 declined fail-closed and the emitted triangles are \
                 kept verbatim (the over-use joins distinct triangles; \
                 the L2 gate records not-manifold)"
            ),
        });
    }
    warnings
}

/// The twin's
/// :func:`catpart.geometry.export._export_composite_store`: decode one
/// composite store span under the identity law and build the
/// composite-path summary (V3, ticket #42).
///
/// The G6 stage-3d integration (#34, 2026-11-11): the list node's
/// point region decodes through the deterministic 2-bit table walk
/// (both forms), facet/edge references resolve as 0-based element
/// indices in region order (M2b identity — no sigma search; the
/// stage-2c shift-profile solver is superseded), and vertices are the
/// written points (the pool is re-listed verbatim on every store the
/// law decodes). Fail-closed: any law gap raises
/// ``undecoded-variant`` with the specific reason from
/// :fn:`composite::decode_composite_store` (layout, walk-exact,
/// non-finite coordinates, unabsorbed pool, references beyond the
/// element space). Loops referencing skip slots (curve entries, U4)
/// are not exported — their coordinates are not pinned — and surface
/// as the ``curve-entry-loops-unexported`` warning; the dup-pin weld
/// is the one exception (composite.py; stage-10 2026-11-12, made a PER
/// LOOP decision 2026-11-18): each such loop that is fully pinnable
/// (every skip slot has a preceding written element), battery-supported
/// (its record carries no normal, or the dup-pinned coordinates are
/// coplanar at 2e-3) and mesh-safe (the per-loop guard keeps the
/// assembled mesh manifold) exports and surfaces as
/// ``curve-entry-loops-exported-dup-pin``; refused loops stay counted
/// as unexported. A not-manifold
/// assembled mesh whose duplicate unordered triples — the same three
/// vertex POSITIONS, whether a same-rep re-listing or a later rep
/// re-listing an earlier rep's facet across the disjoint element
/// spaces (2026-11-18) — resolve it drops the later copies
/// (``duplicate-triangles-deduped``; the stage-15 law, review F1
/// family) — a store whose duplicates do not resolve the over-use
/// keeps its emitted triangles and surfaces
/// ``duplicate-triangles-dedup-declined`` (stage 3).
fn export_composite_store(
    data: &[u8],
    span: &store::StoreSpan,
    ordinal: usize,
    groups: &[pool::PoolGroup],
    kinds: &[Vec<u8>],
    allow_unrouted_elements: bool,
) -> Result<ExportOutcome, ExportError> {
    let CompositeDecode {
        points,
        triangles,
        degenerate,
        info,
        // The §2.3 curve exposure rides on the decode for the V4 WASM
        // boundary; the export surface (summary + PLY) never emits it
        // (additive, NOT part of the Fidelity definition — §3.2). It
        // travels on ExportOutcome for the boundary only.
        curves,
        // The dedup's internal keeper rank, already consumed by the
        // decode entry: never part of the export surface.
        space_offsets: _,
        // Fase 3 L1 internals, consumed by the decode entry.
        kept_loop_tris: _,
        kept_loop_count: _,
        relist_forced: _,
    } = composite::decode_composite_store(data, span, groups, kinds, allow_unrouted_elements)?;
    let stats = mesh::mesh_stats(&triangles);
    let mut warnings: Vec<Warning> = Vec::new();
    if degenerate > 0 {
        warnings.push(Warning {
            class: WARN_DEGENERATE.to_string(),
            detail: format!(
                "{degenerate} degenerate strip triangles \
                 skipped (G3 F7 export convention, composite decode)"
            ),
        });
    }
    if info.loops_curve_entry > 0 {
        warnings.push(Warning {
            class: WARN_CURVE_ENTRY.to_string(),
            detail: format!(
                "{} facet loops \
                 reference skip slots (curve entries): their coordinates \
                 live in the curve records (U4, open) so those loops are \
                 not exported — no guessing; the store's other loops \
                 export under the identity mapping",
                info.loops_curve_entry
            ),
        });
    }
    if info.curve_entry_law.is_some() {
        warnings.push(Warning {
            class: WARN_CURVE_ENTRY_EXPORTED.to_string(),
            detail: format!(
                "{} facet loops \
                 referencing skip slots (curve entries) exported under \
                 the dup-pin law (#34; stage-10 2026-11-12, made per \
                 loop 2026-11-18): each loop was fully pinnable, \
                 battery-supported (its record carries no normal, or \
                 the dup-pinned coordinates are coplanar at 2e-3) and \
                 mesh-safe (its triangles keep the assembled mesh \
                 manifold), so its skip slots are welded to the written \
                 vertex of the immediately preceding written element \
                 (no new vertices — the U4-D dup law); loops the \
                 battery or mesh guard refuses stay unexported and \
                 counted under curve-entry-loops-unexported",
                info.loops_curve_entry_exported.unwrap_or(0)
            ),
        });
    }
    if let Some(declined) = info.extended_header_declined {
        warnings.push(Warning {
            class: WARN_EXTENDED_DECLINED.to_string(),
            detail: format!(
                "{declined} \
                 extended-header records (0x47/0x4f) declined: their \
                 triangles would push an undirected edge past two uses \
                 in the assembled mesh, so the record is not exported \
                 (the 2026-11-18 manifold-assembly gate, \
                 docs/evidence/2026-11-18-extended-header-family.md); \
                 the store's other geometry exports unchanged"
            ),
        });
    }
    if let Some(filtered) = info.extended_members_filtered {
        warnings.push(Warning {
            class: WARN_EXTENDED_FILTERED.to_string(),
            detail: format!(
                "{filtered} degenerate \
                 member triangles of accepted extended-header records \
                 (0x47/0x4f) filtered: a degenerate member is dropped \
                 instead of declining its record whole (the \
                 2026-11-21 member-filter law, the Audi R8 forensics), \
                 so the record's valid siblings still emit behind the \
                 manifold-assembly gate and the L2 degenerate rate \
                 stays 0 (the skips are named here, not counted as \
                 degenerate-triangles)"
            ),
        });
    }
    if let Some(filtered) = info.repeated_vertex_filtered {
        warnings.push(Warning {
            class: WARN_REPEATED_VERTEX_FILTERED.to_string(),
            detail: format!(
                "{filtered} repeated-vertex \
                 triangles of standard facet records (0x42/0x49/0x4a/0x4c) \
                 filtered: a file-authored triangle that names the same \
                 vertex index twice is dropped instead of counted as a \
                 geometric degenerate triangle, keeping zero-area \
                 distinct-vertex triangles on the L2 degenerate gate"
            ),
        });
    }
    if let Some(skipped) = info.primary_loop_skips {
        warnings.push(Warning {
            class: WARN_PRIMARY_SKIP.to_string(),
            detail: format!(
                "{skipped} primary facet \
                 loops skipped at the emit seam: each would push an \
                 undirected edge past two uses in the assembled mesh \
                 and measures at most 1% of that mesh's area (a \
                 sliver, not surface) — the 2026-11-18 primary-seam \
                 manifold guard, \
                 docs/evidence/2026-11-18-primary-emit-seam.md; larger \
                 over-using loops are kept and counted under \
                 primary-loop-manifold-kept"
            ),
        });
    }
    if let Some(declined) = info.primary_loop_seam_declined {
        warnings.push(Warning {
            class: WARN_PRIMARY_DECLINED.to_string(),
            detail: format!(
                "{declined} primary \
                 facet loops were candidate slivers at the emit seam \
                 (each <= 1% of the store mesh's area and over-using an \
                 edge) but the store stays not-manifold after they are \
                 out — a larger over-use is kept, so the seam is \
                 declined fail-closed and the pre-seam emission is \
                 returned unchanged (no surface is lost for no L2 \
                 gain; owner decision, docs/evidence/\
                 2026-11-18-primary-emit-seam.md)"
            ),
        });
    }
    if let Some(kept) = info.primary_loop_kept {
        warnings.push(Warning {
            class: WARN_PRIMARY_KEPT.to_string(),
            detail: format!(
                "{kept} primary facet \
                 loops over-use an edge and were KEPT: each is larger \
                 than 1% of the assembled mesh's area, so it is real \
                 surface and the fidelity-neutral rule never drops it \
                 — the store's mesh stays not-manifold exactly as \
                 before (the over-use is named, not hidden; owner \
                 decision, docs/evidence/\
                 2026-11-18-primary-emit-seam.md)"
            ),
        });
    }
    if let Some(skips) = info.primary_loop_relist_skips {
        let boundary = info
            .primary_loop_relist_boundary
            .clone()
            .unwrap_or_else(|| "?".to_string());
        warnings.push(Warning {
            class: WARN_PRIMARY_RELIST_SKIP.to_string(),
            detail: format!(
                "{skips} kept \
                 primary facet loops skipped as re-listed skin: their \
                 triangles re-list facets the surviving mesh already \
                 carries (the NX->CATIA writer writes the same surface \
                 twice, re-triangulated with the other diagonal), and \
                 removing them leaves the store mesh manifold with the \
                 boundary-edge set not growing ({boundary}) and \
                 carrying no degenerate-triangle skips at all \
                 (L1.1, 2026-11-21: the kept emission's own skips are \
                 what the degenerate-triangles class names once the mesh \
                 turns manifold) — the \
                 Fase 3 L1 fail-closed post-pass, issue #70; the skip \
                 is declined and the previous emission kept whenever \
                 any condition fails"
            ),
        });
    }
    warnings.extend(dedup_warnings(
        info.unordered_dedup_dropped,
        info.unordered_dedup_declined,
    ));
    if info.stage == "identity-multiregion" {
        warnings.push(Warning {
            class: WARN_MULTIREGION.to_string(),
            detail: format!(
                "{} token-node regions decoded per period and merged \
                 (W1-B 2026-11-22): the single-rep reading resolved every \
                 period after the first against node 0's region — the \
                 misresolved facets were the store's duplicate-triangle \
                 signature; the multi-region reading fires only on the \
                 still-not-manifold residue and is adopted only when the \
                 merged mesh is manifold and degenerate-free",
                info.multiregion_reps.unwrap_or(0)
            ),
        });
    }
    if let Some(declined) = &info.multiregion_declined {
        warnings.push(Warning {
            class: WARN_MULTIREGION_DECLINED.to_string(),
            detail: format!(
                "the multi-region second chance declined: {declined} — \
                 the single-rep emission is kept byte-for-byte \
                 (fail-closed)"
            ),
        });
    }
    if !info.skipped_markers.is_empty() {
        warnings.push(Warning {
            class: WARN_UNRESOLVED_FAMILY.to_string(),
            detail: format!(
                "facet records of families whose primitive \
                 reading G3 has not pinned: {} (G3 open questions \
                 3-5, composite body)",
                marker_names(&info.skipped_markers)
            ),
        });
    }
    if triangles.is_empty() {
        warnings.push(Warning {
            class: WARN_NO_FACETS.to_string(),
            detail: "composite element space decoded without \
                     exportable facet records; vertices exported without \
                     faces (the node point region decodes under the \
                     recovered law, the facet loops do not map)"
                .to_string(),
        });
    }
    if !triangles.is_empty() && stats.boundary_edges > 0 {
        warnings.push(Warning {
            class: WARN_OPEN_SHELL.to_string(),
            detail: format!(
                "{} boundary edges: the \
                 mesh is a manifold but not closed (G3 F6: sheet-like \
                 open shells are legitimate geometry)",
                stats.boundary_edges
            ),
        });
    }
    if !triangles.is_empty() {
        let unused = points.len() - mesh::used_vertex_count(&triangles, points.len());
        if unused > 0 {
            warnings.push(Warning {
                class: WARN_UNUSED_VERTICES.to_string(),
                detail: format!(
                    "{unused} of {} element-space \
                     vertices are not referenced by any exported triangle",
                    points.len()
                ),
            });
        }
    }

    let (bbox_min, bbox_max) = mesh::bounding_box(&points).expect(
        "the twin's zip(*points) ValueError arm: unreachable on the \
         compared population (every composite export path carries points)",
    );
    let mut summary = ExportSummary {
        schema_version: EXPORT_SCHEMA_VERSION,
        vertex_count: points.len(),
        triangle_count: triangles.len(),
        bounding_box: BoundingBox {
            min: bbox_min,
            max: bbox_max,
        },
        warnings,
        store_ordinal: ordinal,
        origin_kind: span.origin_kind.to_string(),
        pool_group_count: groups.len(),
        facet_candidate_count: info.facet_candidates,
        facet_record_count: info.facet_records,
        degenerate_triangle_count: degenerate as usize,
        mesh: MeshBlock {
            edge_count: stats.edge_count,
            manifold: stats.manifold,
            closed: stats.closed,
            oriented: stats.oriented,
            boundary_edge_count: stats.boundary_edges,
        },
        composite: Some(info),
        surface_tessellation: None,
        grid_meshing: None,
        store_recovery: None,
        bagrep_face_gp: None,
        seebody_gp: None,
        no_surface_display: None,
        feature_tree: None,
        e5_planar_body: None,
        quality: None,
        mass_properties: None,
    };
    if span.container != store::CONTAINER_STDCONT || span.tail_law != store::TAIL_LAW_SHIPPED {
        // Stage 3a/12 (#34): recovered stores name HOW on every decode
        // path (the stage-12 corpus passes export through here).
        summary.store_recovery = Some(
            store_recovery_record(data, span).expect("a recovered span always yields a record"),
        );
    }
    // The twin's _self_check: the typed struct IS the schema shape (no
    // validator dependency; see the module header). The §2.3 curves
    // ride for the boundary only (never into the summary or the PLY).
    Ok(ExportOutcome {
        summary,
        vertices: points,
        triangles,
        curves,
        tri_colors: Vec::new(),
    })
}

#[cfg(test)]
mod tests {

    #[test]
    fn quality_block_counts_losses_and_inferences() {
        let warn = |class: &str, detail: &str| Warning {
            class: class.to_string(),
            detail: detail.to_string(),
        };
        let mut summary = ExportSummary {
            schema_version: 1,
            vertex_count: 3,
            triangle_count: 1,
            bounding_box: BoundingBox {
                min: [0.0, 0.0, 0.0],
                max: [1.0, 1.0, 0.0],
            },
            warnings: vec![
                warn(WARN_PRIMARY_SKIP, "71 primary facet loops skipped"),
                warn(
                    WARN_CURVE_ENTRY_EXPORTED,
                    "58205 facet loops referencing skip slots",
                ),
                warn(WARN_EXTENDED_FILTERED, "9 degenerate members"),
            ],
            store_ordinal: 0,
            origin_kind: "block".to_string(),
            pool_group_count: 0,
            facet_candidate_count: 0,
            facet_record_count: 0,
            degenerate_triangle_count: 0,
            mesh: MeshBlock {
                edge_count: 3,
                manifold: true,
                closed: false,
                oriented: true,
                boundary_edge_count: 3,
            },
            composite: None,
            surface_tessellation: None,
            grid_meshing: None,
            bagrep_face_gp: None,
            seebody_gp: None,
            store_recovery: None,
            no_surface_display: None,
            feature_tree: None,
            e5_planar_body: None,
            quality: None,
            mass_properties: None,
        };
        let q = quality_block(&summary);
        assert_eq!(q.status, "partial+inferred");
        assert_eq!(q.declined.get(WARN_PRIMARY_SKIP), Some(&71));
        assert_eq!(q.declined_total, 71);
        assert_eq!(q.dup_pin_loops, 58205);
        assert_eq!(q.filtered_degenerate, 9);
        summary.warnings.clear();
        assert_eq!(quality_block(&summary).status, "complete");
    }

    use super::*;
    use crate::geometry::errors::EMPTY_GEOMETRY_STORE;

    /// The fixture generator's shapes, minimized: a canonical store
    /// (8-vertex pool, 4 strips + 2 polygons over the GEOMETRY_LEX
    /// ranks) inside a CATStdCont storage block.
    fn geometry_pool() -> Vec<(f32, f32, f32)> {
        vec![
            (0.0, 0.0, 0.0),
            (20.0, 0.0, 0.0),
            (0.0, 100.0, 0.0),
            (20.0, 100.0, 0.0),
            (0.0, 100.0, 60.0),
            (20.0, 100.0, 60.0),
            (0.0, 0.0, 60.0),
            (20.0, 0.0, 60.0),
        ]
    }

    fn facet_record(marker: u8, normal: Option<(f32, f32, f32)>, refs: &[u32]) -> Vec<u8> {
        let mut rec = vec![0x01, marker, 0x01, 0xFF];
        rec.extend_from_slice(&(refs.len() as u32).to_le_bytes());
        if let Some((x, y, z)) = normal {
            rec.extend_from_slice(&x.to_le_bytes());
            rec.extend_from_slice(&y.to_le_bytes());
            rec.extend_from_slice(&z.to_le_bytes());
        }
        rec.push(refs.len() as u8);
        for &r in refs {
            rec.push(r as u8);
        }
        rec
    }

    type TestFaceSpec = (u8, (f32, f32, f32), Vec<u32>);

    /// The box's faces over the GEOMETRY_LEX ranks (the generator's
    /// GEOMETRY_FACES), minus the x=20 face for the open-shell shape.
    fn faces() -> Vec<TestFaceSpec> {
        vec![
            (0x4A, (0.0, 0.0, -1.0), vec![4, 0, 6, 2]),
            (0x4A, (0.0, 1.0, 0.0), vec![6, 2, 7, 3]),
            (0x4A, (0.0, 0.0, 1.0), vec![7, 3, 5, 1]),
            (0x4A, (0.0, -1.0, 0.0), vec![5, 1, 4, 0]),
            (0x4C, (-1.0, 0.0, 0.0), vec![0, 1, 3, 2]),
            (0x4C, (1.0, 0.0, 0.0), vec![4, 6, 7, 5]),
        ]
    }

    fn store_body(pool: &[(f32, f32, f32)], faces: &[TestFaceSpec]) -> Vec<u8> {
        let mut body = Vec::new();
        body.extend_from_slice(pool::FULL_WRAP);
        body.extend_from_slice(pool::POOL_SUBKIND);
        body.push(pool.len() as u8);
        for &(x, y, z) in pool {
            body.extend_from_slice(pool::VREC);
            body.extend_from_slice(&x.to_le_bytes());
            body.extend_from_slice(&y.to_le_bytes());
            body.extend_from_slice(&z.to_le_bytes());
        }
        for (marker, normal, refs) in faces {
            body.extend_from_slice(&facet_record(*marker, Some(*normal), refs));
        }
        body
    }

    /// A whole file: the CATStdCont storage block + a nested store
    /// (32-byte header, body, 52-byte catalog).
    fn file_with(body: &[u8]) -> Vec<u8> {
        let catalog_len = 52usize;
        let mut file = Vec::new();
        file.extend_from_slice(store::BLOCK_TAG);
        file.extend_from_slice(store::STORAGE_WORD);
        file.extend_from_slice(b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00");
        file.extend_from_slice(b"\x34\x01\x01\x00\x34\x10CATUnicodeString");
        file.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATStdCont\x9f");
        file.extend_from_slice(&[0x00; 8]); // preamble to the origin
        let origin = file.len();
        file.extend_from_slice(store::V5_CFV2);
        file.extend_from_slice(&((store::HEADER_LEN + body.len()) as u32).to_be_bytes());
        file.extend_from_slice(&(catalog_len as u32).to_be_bytes());
        file.extend_from_slice(&[0xff; 8]);
        file.extend_from_slice(&[0x00; 8]);
        file.extend_from_slice(body);
        file.extend_from_slice(store::CB0001);
        for dword in [1u32, 0, 0xE7, 0xE7, 0, 0, catalog_len as u32] {
            file.extend_from_slice(&dword.to_be_bytes());
        }
        file.extend_from_slice(store::CB_END);
        let _ = origin;
        file
    }

    #[test]
    fn exports_the_canonical_box_with_the_full_summary() {
        let body = store_body(&geometry_pool(), &faces());
        let file = file_with(&body);
        let outcome = export_data(&file).unwrap();
        let summary = &outcome.summary;
        assert_eq!(summary.schema_version, 1);
        assert_eq!(summary.vertex_count, 8);
        assert_eq!(summary.triangle_count, 12);
        assert!(summary.warnings.is_empty());
        assert_eq!(summary.store_ordinal, 0);
        assert_eq!(summary.origin_kind, store::ORIGIN_KIND_HEADER);
        assert_eq!(summary.pool_group_count, 1);
        assert_eq!(summary.facet_candidate_count, 6);
        assert_eq!(summary.facet_record_count, 6);
        assert_eq!(summary.degenerate_triangle_count, 0);
        assert!(summary.mesh.closed);
        assert!(summary.mesh.manifold);
        assert!(summary.mesh.oriented);
        assert_eq!(summary.mesh.edge_count, 18);
        assert!(summary.store_recovery.is_none());
        // The bounding box is the pool's extents (the widened f32s).
        assert_eq!(summary.bounding_box.min, [0.0, 0.0, 0.0]);
        assert_eq!(summary.bounding_box.max, [20.0, 100.0, 60.0]);
    }

    #[test]
    fn open_shell_and_degenerate_warnings_fire_in_schema_order() {
        // The fixture's geometry-open-shell shape: the x=20 face
        // dropped (a sheet-like open shell, F6) plus a well-formed 0x41
        // record whose single loop repeats one rank (the strip reading
        // skips it, F7; the marker surfaces as an unresolved family).
        let mut face_list = faces();
        face_list.remove(5);
        let mut body = store_body(&geometry_pool(), &face_list);
        body.extend_from_slice(&facet_record(0x41, None, &[0, 0, 0]));
        let file = file_with(&body);
        let outcome = export_data(&file).unwrap();
        let classes: Vec<&str> = outcome
            .summary
            .warnings
            .iter()
            .map(|w| w.class.as_str())
            .collect();
        // Schema order: degenerate (skips first), open-shell (the F6
        // sheet), unresolved (0x41 outside EXPORTED_MARKERS) — the
        // fixture's exact class set for this shape.
        assert_eq!(
            classes,
            vec![WARN_DEGENERATE, WARN_OPEN_SHELL, WARN_UNRESOLVED_FAMILY]
        );
        assert_eq!(outcome.summary.triangle_count, 10);
        assert!(outcome.summary.mesh.manifold);
        assert!(!outcome.summary.mesh.closed);
        assert!(outcome.summary.degenerate_triangle_count > 0);
    }

    #[test]
    fn out_of_range_ref_refuses_undecoded_variant() {
        let mut face_list = faces();
        face_list[0].2 = vec![4, 0, 6, 200]; // 200 >= pool size 8
        let file = file_with(&store_body(&geometry_pool(), &face_list));
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, UNDECODED_VARIANT);
        assert!(err.detail.contains("facet references beyond the pool"));
        assert!(err.detail.contains("max ref 200 >= pool size 8"));
    }

    #[test]
    fn composite_store_without_a_list_node_refuses_undecoded_variant() {
        let mut body = store_body(&geometry_pool(), &faces());
        // An `01 02` edge-group wrapper (G3 F8's composite marker):
        // the composite route runs, finds no token-bearing list node
        // before the first facet header and refuses (the N1 law —
        // 939/939 composite stores carry one).
        body.extend_from_slice(pool::FULL_WRAP);
        body.extend_from_slice(pool::EDGE_SUBKIND);
        body.extend_from_slice(&[0x02, 0x02, 0x00, 0x01, 0x00, 0x02]);
        let file = file_with(&body);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, UNDECODED_VARIANT);
        assert!(err.detail.contains("without a token-bearing list node"));
        assert!(err.detail.contains("N1"));
    }

    #[test]
    fn unrouted_second_chance_rejects_and_re_raises_the_original_error() {
        // The stage-13 route's fail-closed arm: a store whose pool
        // wrapper is established-but-insane (the count window exceeds
        // the body — kinds recorded, no group) reaches the no-pool
        // raise site, the second-chance route finds no token-bearing
        // list node and the ORIGINAL clean-path error re-raises
        // (row-identical, the twin's ``raise original from None``).
        let mut body = Vec::new();
        body.extend_from_slice(pool::FULL_WRAP);
        body.extend_from_slice(pool::POOL_SUBKIND);
        body.push(0xFF);
        body.extend_from_slice(&1_000_001u32.to_le_bytes()); // > MAX_COUNT
        let file = file_with(&body);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, UNDECODED_VARIANT);
        assert!(
            err.detail
                .contains("no 01 06 vertex pool decoded from the store body")
        );
    }

    #[test]
    fn empty_store_body_names_the_w8_signature_class() {
        // The W8 signature law: a located, validated store whose body
        // carries no geometry payload of any pinned kind (0 pool
        // groups, 0 wrapper markers, 0 facet candidates) names
        // ``empty-geometry-store`` — the honest class for the CAA
        // fixture cluster (10/10 official corpus files, W8 evidence).
        let file = file_with(&[]);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, EMPTY_GEOMETRY_STORE);
        assert!(
            err.detail
                .contains("no geometry payload of any pinned kind")
        );
    }

    #[test]
    fn wrapper_marker_body_keeps_undecoded_variant() {
        // The fail-closed rule: a body with ANY pinned marker (here an
        // established-but-insane pool wrapper) keeps the original
        // ``undecoded-variant`` class — only a marker-free body names
        // the W8 class.
        let mut body = Vec::new();
        body.extend_from_slice(pool::FULL_WRAP);
        body.extend_from_slice(b"\x01\x03"); // non-pool, non-composite sub-kind
        body.extend_from_slice(&[0x00; 8]);
        let file = file_with(&body);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, UNDECODED_VARIANT);
    }

    #[test]
    fn missing_facet_payload_refuses_undecoded_variant() {
        // Every facet record cut after its count byte: no parse
        // survives the tiling law (the fixture's
        // geometry-missing-facet-payload shape).
        let mut body = Vec::new();
        body.extend_from_slice(pool::FULL_WRAP);
        body.extend_from_slice(pool::POOL_SUBKIND);
        body.push(8);
        for &(x, y, z) in &geometry_pool() {
            body.extend_from_slice(pool::VREC);
            body.extend_from_slice(&x.to_le_bytes());
            body.extend_from_slice(&y.to_le_bytes());
            body.extend_from_slice(&z.to_le_bytes());
        }
        for (marker, normal, refs) in faces() {
            body.extend_from_slice(&[0x01, marker, 0x01, 0xFF]);
            body.extend_from_slice(&(refs.len() as u32).to_le_bytes());
            body.extend_from_slice(&normal.0.to_le_bytes());
            body.extend_from_slice(&normal.1.to_le_bytes());
            body.extend_from_slice(&normal.2.to_le_bytes());
            body.extend_from_slice(&[refs.len() as u8, 0, 0]);
        }
        let file = file_with(&body);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, UNDECODED_VARIANT);
        assert!(err.detail.contains("no exportable facet content"));
        assert!(err.detail.contains("gap variant content"));
    }

    #[test]
    fn pool_without_facets_exports_vertices_only_with_warning() {
        // The G2 P7 family: a pool with no facet candidates exports
        // vertices only, warning no-facet-records, empty mesh stats.
        let body = store_body(&geometry_pool(), &[]);
        let file = file_with(&body);
        let outcome = export_data(&file).unwrap();
        assert_eq!(outcome.summary.vertex_count, 8);
        assert_eq!(outcome.summary.triangle_count, 0);
        assert_eq!(outcome.summary.warnings.len(), 2);
        assert_eq!(outcome.summary.warnings[0].class, WARN_NO_FACETS);
        assert_eq!(outcome.summary.warnings[1].class, WARN_NO_SURFACE_DISPLAY);
        // The pool points are the display carriers: 8 points, no segment —
        // never a surface (2026-11-19 no-surface fallback).
        let block = outcome
            .summary
            .no_surface_display
            .expect("the vertices-only success carries the display block");
        assert!(!block.surface);
        assert_eq!(block.point_count, 8);
        assert_eq!(block.curve_segment_count, 0);
        assert_eq!(block.points.len(), 24);
        assert!(outcome.summary.mesh.closed); // vacuous (all over empty)
    }

    #[test]
    fn truncated_pool_refuses_malformed_pool_group() {
        let mut pool = geometry_pool();
        pool.truncate(6); // count field still says 8
        let mut body = Vec::new();
        body.extend_from_slice(pool::FULL_WRAP);
        body.extend_from_slice(pool::POOL_SUBKIND);
        body.push(8);
        for &(x, y, z) in &pool {
            body.extend_from_slice(pool::VREC);
            body.extend_from_slice(&x.to_le_bytes());
            body.extend_from_slice(&y.to_le_bytes());
            body.extend_from_slice(&z.to_le_bytes());
        }
        for (marker, normal, refs) in faces() {
            body.extend_from_slice(&facet_record(marker, Some(normal), &refs));
        }
        let file = file_with(&body);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, "malformed-pool-group");
        assert!(err.detail.contains("count field 8 but walked 6"));
    }

    #[test]
    fn nan_coordinate_refuses_malformed_pool_vertex() {
        let mut pool = geometry_pool();
        pool[3] = (f32::NAN, 100.0, 0.0);
        let file = file_with(&store_body(&pool, &faces()));
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, "malformed-pool-vertex");
    }

    #[test]
    fn no_stdcont_block_means_missing_geometry_store() {
        // A file whose only storage block is a CATSeeBodyCont carrying
        // no store: the probes exhaust -> the no-CATStdCont detail.
        let mut file = Vec::new();
        file.extend_from_slice(store::BLOCK_TAG);
        file.extend_from_slice(store::STORAGE_WORD);
        file.extend_from_slice(b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00");
        file.extend_from_slice(b"\x34\x01\x01\x00\x34\x10CATUnicodeString");
        file.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0eCATSeeBodyCont\x9f");
        file.extend_from_slice(&[0x00; 96]);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, MISSING_GEOMETRY_STORE);
        assert!(
            err.detail
                .contains("no CATStdCont storage block in the file")
        );
    }

    #[test]
    fn storeless_stdcont_means_missing_geometry_store() {
        // A CATStdCont block whose region carries no store: the miss
        // taxonomy detail (G1 N10).
        let mut file = Vec::new();
        file.extend_from_slice(store::BLOCK_TAG);
        file.extend_from_slice(store::STORAGE_WORD);
        file.extend_from_slice(b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00");
        file.extend_from_slice(b"\x34\x01\x01\x00\x34\x10CATUnicodeString");
        file.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATStdCont\x9f");
        file.extend_from_slice(&[0x00; 96]);
        let err = export_data(&file).unwrap_err();
        assert_eq!(err.error_class, MISSING_GEOMETRY_STORE);
        assert!(err.detail.contains("G1 N10 miss taxonomy"));
    }

    #[test]
    fn seebody_probe_recovers_and_names_the_store_recovery() {
        // The store inside a CATSeeBodyCont block with no CATStdCont
        // at all (the fixture's geometry-seebody-store shape): the
        // stage-3a probe recovers it and the summary carries
        // store_recovery = seebody/shipped.
        let body = store_body(&geometry_pool(), &faces());
        let mut store_bytes = Vec::new();
        store_bytes.extend_from_slice(store::V5_CFV2);
        store_bytes.extend_from_slice(&((store::HEADER_LEN + body.len()) as u32).to_be_bytes());
        store_bytes.extend_from_slice(&(52u32).to_be_bytes());
        store_bytes.extend_from_slice(&[0xff; 8]);
        store_bytes.extend_from_slice(&[0x00; 8]);
        store_bytes.extend_from_slice(&body);
        store_bytes.extend_from_slice(store::CB0001);
        for dword in [1u32, 0, 0xE7, 0xE7, 0, 0, 52u32] {
            store_bytes.extend_from_slice(&dword.to_be_bytes());
        }
        store_bytes.extend_from_slice(store::CB_END);

        let mut file = Vec::new();
        file.extend_from_slice(store::BLOCK_TAG);
        file.extend_from_slice(store::STORAGE_WORD);
        file.extend_from_slice(b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00");
        file.extend_from_slice(b"\x34\x01\x01\x00\x34\x10CATUnicodeString");
        file.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0eCATSeeBodyCont\x9f");
        file.extend_from_slice(&[0x00; 96]); // the preamble to the origin
        file.extend_from_slice(&store_bytes);
        let outcome = export_data(&file).unwrap();
        assert_eq!(outcome.summary.triangle_count, 12);
        let recovery = outcome.summary.store_recovery.as_ref().unwrap();
        assert_eq!(recovery.container, "seebody");
        assert_eq!(recovery.tail_law, "shipped");
        assert!(recovery.container_name.is_none());
    }

    #[test]
    fn othercontainer_probe_names_the_block_on_the_recovery() {
        // The stage-12 family: the store in a CATBRepModeContainer
        // block; the recovery record names the block's doc-type name.
        let body = store_body(&geometry_pool(), &faces());
        let mut store_bytes = Vec::new();
        store_bytes.extend_from_slice(store::V5_CFV2);
        store_bytes.extend_from_slice(&((store::HEADER_LEN + body.len()) as u32).to_be_bytes());
        store_bytes.extend_from_slice(&(52u32).to_be_bytes());
        store_bytes.extend_from_slice(&[0xff; 8]);
        store_bytes.extend_from_slice(&[0x00; 8]);
        store_bytes.extend_from_slice(&body);
        store_bytes.extend_from_slice(store::CB0001);
        for dword in [1u32, 0, 0xE7, 0xE7, 0, 0, 52u32] {
            store_bytes.extend_from_slice(&dword.to_be_bytes());
        }
        store_bytes.extend_from_slice(store::CB_END);

        let mut file = Vec::new();
        file.extend_from_slice(store::BLOCK_TAG);
        file.extend_from_slice(store::STORAGE_WORD);
        file.extend_from_slice(b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00");
        file.extend_from_slice(b"\x34\x01\x01\x00\x34\x10CATUnicodeString");
        file.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x14CATBRepModeContainer\x9f");
        file.extend_from_slice(&[0x00; 96]);
        file.extend_from_slice(&store_bytes);
        let outcome = export_data(&file).unwrap();
        assert_eq!(outcome.summary.triangle_count, 12);
        let recovery = outcome.summary.store_recovery.as_ref().unwrap();
        assert_eq!(recovery.container, "other-container");
        assert_eq!(recovery.tail_law, "shipped");
        assert_eq!(
            recovery.container_name.as_deref(),
            Some("CATBRepModeContainer")
        );
    }

    #[test]
    fn marker_names_format_is_the_twin_string() {
        let mut skipped = std::collections::BTreeMap::new();
        skipped.insert(0x41u8, 2);
        skipped.insert(0x4Eu8, 1);
        assert_eq!(marker_names(&skipped), "0x41=2, 0x4e=1");
    }

    #[test]
    fn empty_file_panics_like_the_twin_mmap() {
        let result = std::panic::catch_unwind(|| build_export("/dev/null", "/dev/null"));
        assert!(result.is_err(), "the twin's empty-file ValueError arm");
    }
}
