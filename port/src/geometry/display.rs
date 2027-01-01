//! Display carriers for a part with **no surface** — never a reconstruction.
//!
//! The port of the Python reference module ``catpart.geometry.display``
//! (``src/catpart/geometry/display.py``), per spec §2.1 of
//! ``docs/specs/phase5-viewer-spec.md``.  The evidence is
//! ``docs/evidence/2026-11-19-no-surface-fallback.md``.
//!
//! The 120 no-facet parts of the 128-part population open as nothing:
//! the nested-store path raises, there is no ``a5 03 34`` surface frame
//! and no structured grid triangulates.  Their bytes still carry geometry
//! — the 3-divisible f64 point runs (profiles, limit boxes, sub-grid
//! arrays) and, in the store bodies, the ``33 3X`` curve records — so the
//! viewer shows exactly that: a point cloud and the curve segments the
//! record laws pin.
//!
//! - points are the decoded carrier coordinates, rounded once to f32 (the
//!   viewer's array precision);
//! - a segment exists only where a curve record's own law pins two
//!   endpoints: the ``33 32`` line under the committed G2 ``[P][Q][P]+|Q|``
//!   reading, where the first triple is P and the second is the
//!   displacement Q (the trailing float is ``|Q|``), so the segment spans
//!   ``P -> P+Q``.  Measured: on the law-holding records of 120
//!   pool-bearing files ``P+Q`` lands on a decoded pool vertex
//!   3,503/5,531 = 0.6333 at 5e-3 mm, against 11/5,531 for P and 38/5,531
//!   for Q (claim DF-03);
//! - the unwrapped ``01 01`` polyline lists (E3 grammar, the twin's
//!   ``catpart.brep.curves.scan_polyline_lists``) are segments only where
//!   their references resolve under the clean-pool reading: in a store
//!   region whose pool is clean (no ``01 02`` edge group, no ``ff``
//!   opener) the references are read as the pool's lexicographic ranks —
//!   the clean facet path's law (F2, ``facets::lex_rank_map``; E2: the
//!   box's ``01 01 0c`` list indexes the facets' lex space).  For these
//!   lists the reading is a candidate at corpus scale (dyn-829: 0.9643 of
//!   the resolved segments on Dev MESH parts are mesh edges, below the
//!   0.98 bar).  A record
//!   ``02 <n> <n refs>`` appends its ``n`` points in reference order and
//!   the ``n - 1`` consecutive pairs as segments.  A composite store's
//!   references index the merged element space (F8, numbering candidate
//!   M1), so its lists are counted and never drawn;
//! - the circle / mid-ring / conic families expose a center and a radius
//!   but no orientation, so they contribute their center as a point and
//!   never a guessed polyline;
//! - the bag-rep payload's count-framed f32 point arrays (source label
//!   ``bagrep-f32-points``) contribute their declared triples as points
//!   (``docs/evidence/2026-11-19-bagrep.md``: coordinates only, no face
//!   list and no implicit strip, so they are never connected);
//! - no triangle, no weld, no inferred join.  The summary block says
//!   ``surface = false`` and the warning class is ``no-surface-display``.
//!
//! Fail-closed: a malformed record (short payload, non-finite or
//! out-of-envelope field, failed direction/length law) contributes
//! nothing and is counted as skipped; a framed array must pass every
//! gate of the count-first measurement or contributes nothing; a part
//! with no displayable carrier keeps its pre-display classification.
//!
//! Numeric contract (spec §2.2): f64 decode arithmetic in the twin's
//! expression order; the single ``f64 -> f32`` narrowing is the viewer
//! array precision and is applied through ``as f32`` (round to nearest),
//! the same narrowing the twin performs with ``struct.pack("<f")``.
#![allow(clippy::suboptimal_flops)]

use crate::sort::SharedSort;
use std::collections::BTreeMap;

use crate::bytes::{f32_be_widen, f32_le_widen, outer_dword8};

use super::{facets, grid, pool, store};

/// The summary block's honesty labels (the twin's ``KIND``/``SURFACE``).
pub const KIND: &str = "decoded-carriers";
/// The added source label for the bag-rep count-framed f32 arrays.
pub const SOURCE_BAGREP: &str = "bagrep-f32-points";
/// The added source label for the empty-scan f32 point-run fallback.
pub const SOURCE_F32_RUNS: &str = "store-f32-points";
pub const SURFACE: bool = false;

/// The feature/spec-tree block's honesty label: the tree is a display
/// of the part's parametric records, never geometry (no triangle, no
/// point, no segment comes from it and the honest open rate does not
/// credit it) — the twin's ``FEATURE_KIND``.
pub const FEATURE_KIND: &str = "feature-tree-only";
/// The feature-tree block's source label (the framing the names sit in).
pub const SOURCE_FEATURE_TREE: &str = "catprtcont-feature-tokens";
/// The part-container token the kind law names the part marker.
pub const CONTAINER_TOKEN: &[u8] = b"CATPrtCont";
/// The measured feature-type vocabulary (the audit probe's shipped
/// subset): every type carries >= 1 length-framed occurrence in the
/// BLANK population.  The parameter-type family (``Volume``/``Density``
/// /``Area``/``Mass`` — mass-properties headers) is excluded.
pub const FEATURE_TYPES: [&str; 17] = [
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
];

/// The empty-scan fallback's 12-byte f32 point-run law (the missing-store
/// census measurement, the twin's ``F32_RUN_*``): finite triples inside
/// the (1e-2, 1e5) envelope (no near-zero coordinates — the measured
/// law), runs chained at exactly the 12-byte stride, from 3 triples.
/// It applies ONLY when every primary carrier came up empty.
pub const F32_RUN_FLOOR: f64 = 1e-2;
pub const F32_RUN_CEIL: f64 = 1e5;
pub const F32_RUN_MIN_TRIPLES: usize = 3;
pub const F32_SCAN_MAX_REGION: usize = 16 * 1024 * 1024;
/// The parametric blocks the fallback never reads (ticket #69, the twin's
/// ``F32_RUN_SKIP_BLOCKS``).  These blocks are the part tree / feature
/// parameters; the runs law was measured only in body and geometry
/// containers (CATSeeBodyCont 57, CATBRepModeContainer 11, CATStdCont 9,
/// CGMGeom 6 — 0/83 census files in CATPrtCont).  The McLaren Senna's
/// 244,817 points were 244,811 f32 triples of CATPrtCont tessellation
/// cache, read as runs.
const F32_RUN_SKIP_BLOCKS: [&str; 3] = ["CATPrtCont", "CATProdCont", "CATMechProdCont"];

/// The bag-rep payload containers the count-framed arrays live in.
const BAGREP_PAYLOAD_BLOCKS: [&str; 5] = [
    "CATStdCont",
    "CATSeeBodyCont",
    "CATBRepModeContainer",
    "CGMGeom",
    "CATCGRCont",
];
/// Count-first framing bounds (the bag-rep measurement).
const BAGREP_MAX_FLOATS: usize = 3_000_000;
/// Largest payload region the count-first scan walks (the twin's
/// ``BAGREP_MAX_REGION``): larger regions are skipped fail-closed.
const BAGREP_MAX_REGION: usize = 4 * 1024 * 1024;
const BAGREP_MIN_NONZERO: f64 = 0.5;
const BAGREP_MAX_CONST_RUN: usize = 64;
/// The clean-f32 window the framing test uses; the display envelope is
/// applied per point afterwards.
const BAGREP_VALUE_FLOOR: f64 = 1e-6;
const BAGREP_VALUE_CEIL: f64 = 1e6;
/// The vertex-region header signature: `u16, sag, angle` precede it (the
/// twin's `BAGREP_VERTEX_SIGNATURE`).
const BAGREP_VERTEX_SIGNATURE: [u8; 4] = [0xa5, 0xd4, 0x68, 0x53];
/// The sag and the angle of a header are above this (the twin's
/// `BAGREP_HEADER_FLOOR`).
const BAGREP_HEADER_FLOOR: f64 = 1e-4;
/// A 12-byte f32 point run is framed by `52 00 <u8 triples> 01`; a run
/// without it is not a point array.
const F32_RUN_TAG: [u8; 2] = [0x52, 0x00];

pub const FAMILY_LINE: u8 = 0x32;
pub const FAMILY_MIDRING: u8 = 0x33;
pub const FAMILY_CIRCLE: u8 = 0x37;
pub const FAMILY_CONIC: u8 = 0x38;

/// The families the BR3 walker accepts (``33 36`` is walked, not decoded).
const FAMILIES: [u8; 5] = [0x32, 0x33, 0x36, 0x37, 0x38];

const HEADER_BYTES: usize = 7;
const MAX_RECORD_LEN: usize = 256;
/// Pool-scale plausibility cap for the BE-float families (BR3).
const MAX_VALUE: f64 = 1e7;
/// Unit-norm tolerance for the direction pair (BR3).
const DIR_TOL: f64 = 2e-3;
/// Relative tolerance for the ``|Q|`` length law (BR3).
const LEN_TOL: f64 = 1e-6;
/// The canonical ``33 32`` record's 40-B f32le block.
const LINE_BLOCK_BYTES: usize = 40;
/// The unwrapped polyline-list tag (E3; the twin's ``UNWRAPPED_TAG``).
const UNWRAPPED_TAG: &[u8; 2] = b"\x01\x01";
/// The list record-count bound (the twin's ``MAX_LIST_RECORDS``).
const MAX_LIST_RECORDS: usize = 5000;

/// One walked ``33 3X`` curve record (BR3 C1 layout).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct CurveRecord {
    offset: usize,
    family: u8,
    length: usize,
    payload: usize,
    end: usize,
}

/// The run, if the `52 00 <n> 01` record frame is right before it (the
/// twin's `_framed_run`); `None` when it is not a point array.
fn framed_run(data: &[u8], start: usize, triples: usize) -> Option<(usize, usize)> {
    if start < 4 || data[start - 4..start - 2] != F32_RUN_TAG || data[start - 1] != 0x01 {
        return None;
    }
    if (data[start - 2] as usize) < triples {
        return None;
    }
    Some((start, triples))
}

/// Whether the values are one geometric table (the twin's
/// `_exponent_table_like`).
fn exponent_table_like(data: &[u8], start: usize, triples: usize) -> bool {
    let mut smallest = f64::INFINITY;
    let mut largest = 0.0f64;
    let mut seen = 0usize;
    for index in 0..3 * triples {
        let value = f32_le_widen(data, start + 4 * index);
        if value == 0.0 {
            continue;
        }
        let magnitude = value.abs();
        let exponent = magnitude.log2().round();
        let mantissa = magnitude / 2f64.powf(exponent);
        smallest = smallest.min(mantissa);
        largest = largest.max(mantissa);
        seen += 1;
    }
    seen >= 4 && largest / smallest <= 1.0 + 1e-3
}

/// Whether the 12-byte f32le triple at `off` sits in the run envelope (the
/// twin's `_f32_run_triple_ok`).
fn f32_run_triple_ok(data: &[u8], off: usize) -> bool {
    let x = f32_le_widen(data, off);
    let y = f32_le_widen(data, off + 4);
    let z = f32_le_widen(data, off + 8);
    x.is_finite()
        && y.is_finite()
        && z.is_finite()
        && F32_RUN_FLOOR < x.abs()
        && x.abs() < F32_RUN_CEIL
        && F32_RUN_FLOOR < y.abs()
        && y.abs() < F32_RUN_CEIL
        && F32_RUN_FLOOR < z.abs()
        && z.abs() < F32_RUN_CEIL
}

/// Find the next occurrence of `F32_RUN_TAG` inside `data[start..end]`.
fn find_f32_run_tag(data: &[u8], start: usize, end: usize) -> Option<usize> {
    if start + 2 > end {
        return None;
    }
    data[start..end]
        .windows(2)
        .position(|pair| pair == F32_RUN_TAG)
        .map(|rel| start + rel)
}

/// Maximal 12-byte-stride f32 point runs in `[lo, hi)` as
/// `(start, triples)` (the twin's `_f32_point_runs`).
fn f32_point_runs(data: &[u8], lo: usize, hi: usize) -> Vec<(usize, usize)> {
    let hi = hi.min(data.len());
    let min_start = lo.max(4);
    if hi < min_start + 12 * F32_RUN_MIN_TRIPLES {
        return Vec::new();
    }
    let mut runs = Vec::new();
    let mut search_pos = min_start - 4;
    let search_end = hi - 12 * F32_RUN_MIN_TRIPLES - 2;
    let last_triple_start = hi - 12;
    while search_pos < search_end {
        let Some(tag_pos) = find_f32_run_tag(data, search_pos, search_end) else {
            break;
        };
        let start = tag_pos + 4;
        if data[start - 1] == 0x01
            && (data[start - 2] as usize) >= F32_RUN_MIN_TRIPLES
            && (start - lo < 12 || !f32_run_triple_ok(data, start - 12))
        {
            let mut length = 0usize;
            let mut cursor = start;
            while cursor <= last_triple_start && f32_run_triple_ok(data, cursor) {
                length += 1;
                cursor += 12;
            }
            if length >= F32_RUN_MIN_TRIPLES
                && let Some(framed) = framed_run(data, start, length)
                && !exponent_table_like(data, framed.0, framed.1)
            {
                runs.push(framed);
                search_pos = cursor - 4;
                continue;
            }
        }
        search_pos = tag_pos + 1;
    }
    runs
}

/// Every body/geometry block's payload region, bounded per region (the
/// twin's `_raw_block_regions`) — the empty-scan fallback's scope.  The
/// parametric blocks (`F32_RUN_SKIP_BLOCKS`) are dropped from the scan
/// set, but every valid block still bounds its neighbours' regions.
#[cfg(test)]
fn raw_block_regions(data: &[u8]) -> Vec<(usize, usize)> {
    let blocks = store::valid_blocks(data);
    raw_block_regions_with_blocks(data, &blocks)
}

pub(crate) fn raw_block_regions_with_blocks(
    data: &[u8],
    blocks: &[(usize, String)],
) -> Vec<(usize, usize)> {
    let size = data.len();
    let outer = outer_dword8(data);
    let mut regions: Vec<(usize, usize)> = blocks
        .iter()
        .filter(|(_, name)| !F32_RUN_SKIP_BLOCKS.contains(&name.as_str()))
        .map(|(blk, _)| (*blk, store::probe_region(*blk, blocks, outer, size)))
        .collect();
    regions.shared_sort();
    regions.dedup();
    regions
        .into_iter()
        .filter(|(lo, hi)| hi.saturating_sub(*lo) <= F32_SCAN_MAX_REGION)
        .collect()
}

/// One part's display carriers: the point cloud and the pinned segments.
#[derive(Debug, Clone, PartialEq)]
pub struct DisplayScan {
    pub block: Option<usize>,
    pub regions: usize,
    pub point_runs: usize,
    pub run_points: usize,
    pub pool_points: usize,
    pub curve_records: usize,
    pub decoded_curve_records: usize,
    pub skipped_curve_records: usize,
    pub curve_points: usize,
    pub line_records: usize,
    pub families: BTreeMap<String, usize>,
    pub bagrep_regions: usize,
    pub bagrep_arrays: usize,
    pub bagrep_floats: usize,
    pub bagrep_points: usize,
    pub bagrep_skipped: usize,
    pub points: Vec<(f64, f64, f64)>,
    pub segments: Vec<(u32, u32)>,
    pub f32_runs: usize,
    pub f32_points: usize,
    /// ``01 01`` lists found in the display regions (de-duplicated).
    pub polyline_lists: usize,
    /// Their ``02 <n> <n refs>`` records.
    pub polyline_records: usize,
    /// Segments the resolvable records contributed.
    pub polyline_segments: usize,
    /// Records that contributed nothing (unresolved or fail-closed).
    pub polyline_skipped: usize,
}

impl DisplayScan {
    pub fn has_carriers(&self) -> bool {
        !self.points.is_empty()
    }

    /// The non-empty source labels behind the displayed points (the
    /// twin's ``sources``).
    pub fn sources(&self) -> Vec<String> {
        let mut names = Vec::new();
        if self.pool_points > 0 || self.run_points > 0 || self.curve_points > 0 {
            names.push(KIND.to_string());
        }
        if self.bagrep_points > 0 {
            names.push(SOURCE_BAGREP.to_string());
        }
        if self.f32_points > 0 {
            names.push(SOURCE_F32_RUNS.to_string());
        }
        names
    }

    /// The visible, never-a-surface label (the twin's ``label_for``).
    pub fn label(&self) -> String {
        label_for(self.points.len(), self.segments.len())
    }
}

/// The twin's ``label_for``: grammatical, and always says "no surface".
pub fn label_for(points: usize, segments: usize) -> String {
    let point_word = if points == 1 { "point" } else { "points" };
    let segment_word = if segments == 1 { "segment" } else { "segments" };
    format!("no surface — showing {points} {point_word}, {segments} curve {segment_word}")
}

/// One part's feature/spec tree: the framed feature-type names — the
/// twin's :class:`catpart.geometry.display.FeatureTreeScan`.  Nothing
/// here is geometry: the scan names records, it does not decode
/// coordinates.
#[derive(Debug, Clone, PartialEq)]
pub struct FeatureTreeScan {
    /// The ``CATPrtCont`` token count (the kind law's part marker).
    pub containers: usize,
    /// ``(type, count, first_offset)`` in first-occurrence (byte) order
    /// — the writer emits the feature records in creation order, so the
    /// byte order approximates the spec tree's order.
    pub features: Vec<(String, usize, usize)>,
    /// The total framed occurrences.
    pub feature_names: usize,
}

impl FeatureTreeScan {
    pub fn has_tree(&self) -> bool {
        self.containers > 0 || !self.features.is_empty()
    }
}

/// Count ``token``'s occurrences (the twin's ``_count_token``).
fn count_token(data: &[u8], token: &[u8]) -> usize {
    let mut count = 0usize;
    let mut pos = 0usize;
    while let Some(at) = super::store::find(data, token, pos, data.len()) {
        count += 1;
        pos = at + 1;
    }
    count
}

/// The candidate-name charset (the twin's ``[A-Za-z0-9_.]``).
fn name_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_' || b == b'.'
}

/// The type of one framed name, ``Some(type)`` when the full text
/// matches a pinned :data:`FEATURE_TYPES` entry with an optional
/// instance suffix (``.N`` / ``N``) — the twin's
/// ``_FEATURE_INSTANCE_RE`` full-name match.
fn feature_type_of(name: &str) -> Option<&'static str> {
    for typ in FEATURE_TYPES {
        if let Some(rest) = name.strip_prefix(typ) {
            // the instance suffix is optional: bare types match too
            let ok = match rest.strip_prefix('.') {
                Some(digits) => !digits.is_empty() && digits.bytes().all(|b| b.is_ascii_digit()),
                None => rest.is_empty() || rest.bytes().all(|b| b.is_ascii_digit()),
            };
            if ok {
                return Some(typ);
            }
        }
    }
    None
}

/// The name bytes one candidate regex reads at ``i`` (the twin's
/// ``FEATURE_CANDIDATE_RE`` greedy ``[A-Z][A-Za-z0-9_.]{2,38}``): the
/// maximal charset run from ``i + 1``, capped at 39 characters, or
/// ``None`` when the run is shorter than the regex's minimum (an
/// uppercase letter + 2 more).
fn candidate_name(data: &[u8], i: usize) -> Option<&[u8]> {
    let mut run = 0usize;
    let cap = (data.len() - (i + 1)).min(39);
    while run < cap && name_byte(data[i + 1 + run]) {
        run += 1;
    }
    if run < 3 {
        return None;
    }
    Some(&data[i + 1..i + 1 + run])
}

/// Decode one part's feature/spec-tree names — the twin's
/// :func:`catpart.geometry.display.scan_feature_tree`.
///
/// The whole file is scanned for the writer's length-framed ASCII names:
/// a length byte ``L`` (4..40) followed by exactly ``L - 1`` ASCII name
/// bytes whose FULL text matches one of the pinned ``FEATURE_TYPES``
/// (instance suffixes ``.N`` / ``N`` allowed) — the framing measured on
/// the anchors (``00 07 Sketch``, ``05 Pad1``, ``09 Sketch.1``,
/// ``0b EdgeFillet``).  The name is the candidate regex's maximal
/// charset run, so a run that continues past the length byte's promise
/// rejects (the same validation the twin's regex + ``len(name) + 1``
/// check performs).  A name census only: no coordinate is decoded, no
/// geometry is claimed.
pub fn scan_feature_tree(data: &[u8]) -> FeatureTreeScan {
    let containers = count_token(data, CONTAINER_TOKEN);
    // first-occurrence offset per type, in scan order (byte order)
    let mut order: Vec<&'static str> = Vec::new();
    let mut counts: BTreeMap<&'static str, usize> = BTreeMap::new();
    let mut total = 0usize;
    let mut i = 0usize;
    while i + 4 <= data.len() {
        let length = data[i] as usize;
        if (4..=40).contains(&length)
            && i + length <= data.len()
            && let Some(name) = candidate_name(data, i)
            && name.len() == length - 1
            && let Ok(text) = std::str::from_utf8(name)
            && let Some(typ) = feature_type_of(text)
        {
            total += 1;
            *counts.entry(typ).or_insert(0) += 1;
            if !order.contains(&typ) {
                order.push(typ);
            }
        }
        i += 1;
    }
    let features = order
        .into_iter()
        .map(|typ| (typ.to_string(), counts[&typ], find_first_offset(data, typ)))
        .collect();
    FeatureTreeScan {
        containers,
        features,
        feature_names: total,
    }
}

/// The first framed occurrence's name offset for ``typ`` (the twin's
/// ``match.start() + 1``: the length byte's position + 1).
fn find_first_offset(data: &[u8], typ: &str) -> usize {
    let mut i = 0usize;
    while i + 4 <= data.len() {
        let length = data[i] as usize;
        if (4..=40).contains(&length)
            && i + length <= data.len()
            && let Some(name) = candidate_name(data, i)
            && name.len() == length - 1
            && let Ok(text) = std::str::from_utf8(name)
            && let Some(found) = feature_type_of(text)
            && found == typ
        {
            return i + 1;
        }
        i += 1;
    }
    0
}

/// Round one coordinate to f32 (the viewer's precision), kept as f64.
fn f32_round(value: f64) -> f64 {
    f64::from(value as f32)
}

/// The part's carrier regions: the located store bodies + ``CATPrtCont``.
pub(crate) fn region_list_with_blocks(
    data: &[u8],
    spans: &[(usize, usize)],
    blocks: &[(usize, String)],
) -> Vec<(usize, usize)> {
    let mut regions: Vec<(usize, usize)> = spans.to_vec();
    regions.extend(grid::regions_with_blocks(data, blocks));
    regions.extend(located_store_regions_with_blocks(data, blocks));
    regions.shared_sort();
    regions.dedup();
    regions
}

/// The container-probing law's store bodies (the census/brep-probe law;
/// the twin's `_located_store_regions`): CATStdCont, CATXDocLinkCont,
/// CATSeeBodyCont, then any other block.  Failures contribute nothing.
pub(crate) fn located_store_regions_with_blocks(
    data: &[u8],
    blocks: &[(usize, String)],
) -> Vec<(usize, usize)> {
    let d8 = outer_dword8(data);
    let mut out: Vec<(usize, usize)> = Vec::new();
    for container in [
        store::CONTAINER_STDCONT,
        store::CONTAINER_XDOCLINK,
        store::CONTAINER_SEEBODY,
        store::CONTAINER_OTHER,
    ] {
        let want = match container {
            store::CONTAINER_STDCONT => Some("CATStdCont"),
            store::CONTAINER_XDOCLINK => Some("CATXDocLinkCont"),
            store::CONTAINER_SEEBODY => Some("CATSeeBodyCont"),
            _ => None,
        };
        for (blk, name) in blocks {
            let matches = match want {
                Some(want) => name == want,
                None => !store::NAMED_PROBE_CONTAINERS.contains(&name.as_str()),
            };
            if !matches {
                continue;
            }
            if let Ok(Some(span)) = store::locate_store(data, *blk, blocks, d8, container) {
                out.push((span.body_lo, span.body_hi));
            }
        }
    }
    out
}

/// The bag-rep payload containers' ``(start, end)``, in byte order (the
/// twin's ``_bagrep_regions``).
pub(crate) fn bagrep_regions_with_blocks(
    data: &[u8],
    blocks: &[(usize, String)],
) -> Vec<(usize, usize)> {
    let size = data.len();
    let outer = outer_dword8(data);
    let mut regions: Vec<(usize, usize)> = blocks
        .iter()
        .filter(|(_, name)| BAGREP_PAYLOAD_BLOCKS.contains(&name.as_str()))
        .map(|(blk, _)| (*blk, store::probe_region(*blk, blocks, outer, size)))
        .filter(|(lo, hi)| hi - lo <= BAGREP_MAX_REGION)
        .collect();
    regions.shared_sort();
    regions.dedup();
    regions
}

/// The count-first measurement's clean-f32 test (pool scale).
fn bagrep_clean(value: f64) -> bool {
    value.is_finite()
        && (value == 0.0 || (BAGREP_VALUE_FLOOR <= value.abs() && value.abs() <= BAGREP_VALUE_CEIL))
}

/// Clean-f32 prefix sums per 4-byte frame (the twin's ``_BagrepClean``).
///
/// A candidate count is tested against a multi-hundred-KB region, so the
/// all-clean window and the clean-run-end test are prefix differences
/// instead of O(count) scans.
struct BagrepClean {
    lo: usize,
    sums: [Vec<u32>; 4],
}

impl BagrepClean {
    fn new(data: &[u8], lo: usize, hi: usize) -> Self {
        let mut sums: [Vec<u32>; 4] = [Vec::new(), Vec::new(), Vec::new(), Vec::new()];
        for (shift, prefix) in sums.iter_mut().enumerate() {
            let count = (hi - lo).saturating_sub(shift).div_euclid(4);
            prefix.reserve(count + 1);
            prefix.push(0);
            let mut total = 0u32;
            for index in 0..count {
                if bagrep_clean(f32_le_widen(data, lo + shift + 4 * index)) {
                    total += 1;
                }
                prefix.push(total);
            }
        }
        Self { lo, sums }
    }

    fn all_clean(&self, start: usize, count: usize) -> bool {
        let relative = start - self.lo;
        let shift = relative % 4;
        let index = (relative - shift) / 4;
        let prefix = &self.sums[shift];
        index + count < prefix.len() && prefix[index + count] - prefix[index] == count as u32
    }

    fn clean_at(&self, start: usize) -> bool {
        let relative = start - self.lo;
        let shift = relative % 4;
        let index = (relative - shift) / 4;
        let prefix = &self.sums[shift];
        index + 1 < prefix.len() && prefix[index + 1] - prefix[index] == 1
    }
}

fn bagrep_nonzero(data: &[u8], start: usize, count: usize) -> f64 {
    let mut nonzero = 0usize;
    for index in 0..count {
        if f32_le_widen(data, start + 4 * index) != 0.0 {
            nonzero += 1;
        }
    }
    nonzero as f64 / count as f64
}

fn bagrep_max_const_run(data: &[u8], start: usize, count: usize) -> usize {
    let mut longest = 1usize;
    let mut run = 1usize;
    let mut previous = f32_le_widen(data, start);
    for index in 1..count {
        let value = f32_le_widen(data, start + 4 * index);
        if value == previous {
            run += 1;
            if run > longest {
                longest = run;
            }
        } else {
            run = 1;
            previous = value;
        }
    }
    longest
}

/// The data start of one count-first bag-rep array (the twin's
/// `_bagrep_header`): the measured header forms are `faces, 0, sag`,
/// `u16, sag, angle, signature`, or nothing. The flag says if there is one.
fn bagrep_header(data: &[u8], offset: usize, hi: usize) -> (usize, bool) {
    if offset + 16 <= hi {
        let faces = u32::from_le_bytes([
            data[offset + 4],
            data[offset + 5],
            data[offset + 6],
            data[offset + 7],
        ]);
        let zero = u32::from_le_bytes([
            data[offset + 8],
            data[offset + 9],
            data[offset + 10],
            data[offset + 11],
        ]);
        let sag = f32_le_widen(data, offset + 12);
        if (1..=10_000_000).contains(&faces) && zero == 0 && sag > BAGREP_HEADER_FLOOR && sag <= 1.0
        {
            return (offset + 16, true);
        }
    }
    if offset + 18 <= hi {
        let sag = f32_le_widen(data, offset + 6);
        let angle = f32_le_widen(data, offset + 10);
        if data[offset + 14..offset + 18] == BAGREP_VERTEX_SIGNATURE
            && sag > BAGREP_HEADER_FLOOR
            && sag <= 1.0
            && angle > BAGREP_HEADER_FLOOR
            && angle <= std::f64::consts::PI
        {
            return (offset + 18, true);
        }
    }
    (offset + 4, false)
}

/// Whether the triples are a color/parameter table, not points (the
/// twin's `_bagrep_color_like`).
fn bagrep_color_like(data: &[u8], start: usize, count: usize) -> bool {
    let mut equal = true;
    let mut values: Vec<f64> = Vec::with_capacity(3 * (count / 3));
    for index in 0..count / 3 {
        let x = f32_le_widen(data, start + 12 * index);
        let y = f32_le_widen(data, start + 12 * index + 4);
        let z = f32_le_widen(data, start + 12 * index + 8);
        let tolerance = 1e-5 * x.abs().max(y.abs()).max(z.abs()).max(1.0);
        if (x - y).abs() > tolerance || (y - z).abs() > tolerance {
            equal = false;
        }
        values.extend([x, y, z]);
    }
    let smallest = values.iter().copied().fold(f64::INFINITY, f64::min);
    let largest = values.iter().copied().fold(f64::NEG_INFINITY, f64::max);
    if largest - smallest < 1e-3 || equal {
        return true;
    }
    if smallest >= 0.0 && largest < 1.0 {
        let monotone_up = values.windows(2).all(|pair| pair[1] >= pair[0]);
        let monotone_down = values.windows(2).all(|pair| pair[1] <= pair[0]);
        if monotone_up || monotone_down {
            return true;
        }
    }
    false
}

/// The count-framed f32 arrays in ``[lo, hi)`` as ``(start, floats)``
/// (the twin's ``_bagrep_arrays``).
fn bagrep_arrays(data: &[u8], lo: usize, hi: usize) -> Vec<(usize, usize)> {
    let clean = BagrepClean::new(data, lo, hi);
    let mut found: Vec<(usize, usize)> = Vec::new();
    let mut offset = lo;
    while offset + 4 < hi {
        if data[offset + 3] == 0 {
            let count = u32::from_le_bytes([
                data[offset],
                data[offset + 1],
                data[offset + 2],
                data[offset + 3],
            ]) as usize;
            #[allow(clippy::manual_range_contains, clippy::manual_is_multiple_of)]
            if count >= 9 && count <= BAGREP_MAX_FLOATS && count % 3 == 0 {
                let (start, framed) = bagrep_header(data, offset, hi);
                if start + 4 * count <= hi
                    && clean.all_clean(start, count)
                    && (framed || !clean.clean_at(start + 4 * count))
                    && bagrep_nonzero(data, start, count) >= BAGREP_MIN_NONZERO
                    && bagrep_max_const_run(data, start, count) <= BAGREP_MAX_CONST_RUN
                    && !bagrep_color_like(data, start, count)
                {
                    found.push((start, count));
                }
            }
        }
        offset += 1;
    }
    found.shared_sort_by(|a, b| a.0.cmp(&b.0).then(b.1.cmp(&a.1)));
    // Sorted by start: the one with the largest end holds any repeat.
    let mut kept_end = lo;
    found.retain(|&(start, count)| {
        let end = start + 4 * count;
        let keep = end > kept_end;
        kept_end = kept_end.max(end);
        keep
    });
    found
}

fn append_point(points: &mut Vec<(f64, f64, f64)>, point: (f64, f64, f64)) -> Option<u32> {
    let rounded = (f32_round(point.0), f32_round(point.1), f32_round(point.2));
    if !(grid::plausible(rounded.0) && grid::plausible(rounded.1) && grid::plausible(rounded.2)) {
        return None;
    }
    points.push(rounded);
    Some((points.len() - 1) as u32)
}

/// Decode one part's display carriers (the twin's ``scan_part``).
///
/// ``spans`` are the located store bodies the export path already
/// validated; ``pool_points`` are the store path's decoded vertices (the
/// vertices-only success), displayed first.  Nothing here raises: a
/// record or run that does not decode is skipped and counted.
pub fn scan_part(
    data: &[u8],
    spans: &[(usize, usize)],
    pool_points: &[(f64, f64, f64)],
) -> DisplayScan {
    let blocks = store::valid_blocks(data);
    scan_part_with_blocks(data, spans, pool_points, &blocks)
}

pub(crate) fn scan_part_with_blocks(
    data: &[u8],
    spans: &[(usize, usize)],
    pool_points: &[(f64, f64, f64)],
    blocks: &[(usize, String)],
) -> DisplayScan {
    let regions = region_list_with_blocks(data, spans, blocks);
    let mut points: Vec<(f64, f64, f64)> = Vec::new();
    let mut segments: Vec<(u32, u32)> = Vec::new();

    let mut pool_count = 0usize;
    for point in pool_points {
        if append_point(&mut points, *point).is_some() {
            pool_count += 1;
        }
    }

    let mut point_runs = 0usize;
    let mut run_points = 0usize;
    for run in grid::iter_runs_with_blocks(data, blocks) {
        point_runs += 1;
        for point in &run.points {
            if append_point(&mut points, *point).is_some() {
                run_points += 1;
            }
        }
    }

    let bagrep_spans = bagrep_regions_with_blocks(data, blocks);
    let mut bagrep_array_count = 0usize;
    let mut bagrep_floats = 0usize;
    let mut bagrep_points = 0usize;
    let mut bagrep_skipped = 0usize;
    for (lo, hi) in &bagrep_spans {
        for (start, count) in bagrep_arrays(data, *lo, *hi) {
            bagrep_array_count += 1;
            bagrep_floats += count;
            for index in 0..(count / 3) {
                let off = start + 12 * index;
                let point = (
                    f32_le_widen(data, off),
                    f32_le_widen(data, off + 4),
                    f32_le_widen(data, off + 8),
                );
                if append_point(&mut points, point).is_some() {
                    bagrep_points += 1;
                } else {
                    bagrep_skipped += 1;
                }
            }
        }
    }

    let mut records: BTreeMap<usize, CurveRecord> = BTreeMap::new();
    for (lo, hi) in &regions {
        for record in iter_curve_records(data, *lo, *hi) {
            records.entry(record.offset).or_insert(record);
        }
    }

    let mut families: BTreeMap<String, usize> = BTreeMap::new();
    let mut decoded = 0usize;
    let mut skipped = 0usize;
    let mut curve_points = 0usize;
    let mut line_records = 0usize;
    for record in records.values() {
        *families
            .entry(format!("33 {:02x}", record.family))
            .or_insert(0) += 1;
        if record.family == FAMILY_LINE {
            match line_segment(data, record, &mut points) {
                Some((first, second)) => {
                    curve_points += 2;
                    line_records += 1;
                    decoded += 1;
                    segments.push((first, second));
                }
                None => skipped += 1,
            }
            continue;
        }
        if matches!(record.family, FAMILY_MIDRING | FAMILY_CIRCLE | FAMILY_CONIC) {
            match centre(data, record) {
                Some(center) if append_point(&mut points, center).is_some() => {
                    curve_points += 1;
                    decoded += 1;
                }
                _ => skipped += 1,
            }
            continue;
        }
        // 33 36 is out of decode scope (no established payload form).
        skipped += 1;
    }

    let polylines = polyline_carriers(data, &regions, &mut points, &mut segments);

    // The empty-scan fallback (#60): a container-less `V5_CFV2` binary
    // (no container-name table, so no located spans and no carriers
    // above) still carries 12-byte f32 point runs in its blocks — the
    // missing-store census measured them (CAAMaiUdfForMfgHoleInstance:
    // 93 points at 75029 in CATSeeBodyCont).  Only when every primary
    // source came up empty, over the valid blocks' payload regions,
    // under the measured run law — never instead of a decoded carrier.
    let mut f32_runs = 0usize;
    let mut f32_points = 0usize;
    if points.is_empty() {
        for (lo, hi) in raw_block_regions_with_blocks(data, blocks) {
            for (start, length) in f32_point_runs(data, lo, hi) {
                f32_runs += 1;
                for index in 0..length {
                    let off = start + 12 * index;
                    let point = (
                        f32_le_widen(data, off),
                        f32_le_widen(data, off + 4),
                        f32_le_widen(data, off + 8),
                    );
                    if append_point(&mut points, point).is_some() {
                        f32_points += 1;
                    }
                }
            }
        }
    }

    DisplayScan {
        block: regions.first().map(|(blk, _)| *blk),
        regions: regions.len(),
        point_runs,
        run_points,
        pool_points: pool_count,
        curve_records: records.len(),
        decoded_curve_records: decoded,
        skipped_curve_records: skipped,
        curve_points,
        line_records,
        families,
        bagrep_regions: bagrep_spans.len(),
        bagrep_arrays: bagrep_array_count,
        bagrep_floats,
        bagrep_points,
        bagrep_skipped,
        points,
        segments,
        f32_runs,
        f32_points,
        polyline_lists: polylines.0,
        polyline_records: polylines.1,
        polyline_segments: polylines.2,
        polyline_skipped: polylines.3,
    }
}

/// One unwrapped ``01 01`` polyline list (the twin's ``PolylineList``).
#[derive(Debug, Clone, PartialEq, Eq)]
struct PolylineList {
    offset: usize,
    width: usize,
    records: Vec<Vec<usize>>,
}

/// Walk ``count`` records ``02 <n> <n refs>`` with exact end-alignment
/// (the twin's ``_walk_records``): every record opens with ``0x02`` and
/// the walk lands exactly on ``end``.
fn walk_list_records(
    data: &[u8],
    mut pos: usize,
    count: usize,
    end: usize,
    width: usize,
) -> Option<Vec<Vec<usize>>> {
    let size = data.len();
    let mut records = Vec::with_capacity(count);
    for _ in 0..count {
        if pos + 2 > end || pos + 2 > size || data[pos] != 0x02 {
            return None;
        }
        let n = data[pos + 1] as usize;
        pos += 2;
        if pos + width * n > size {
            return None;
        }
        let mut refs = Vec::with_capacity(n);
        for _ in 0..n {
            let value = data[pos..pos + width]
                .iter()
                .fold(0usize, |acc, &byte| (acc << 8) | byte as usize);
            refs.push(value);
            pos += width;
        }
        records.push(refs);
    }
    (pos == end).then_some(records)
}

/// Every unwrapped ``01 01 <count>`` list in ``data[lo..hi)`` whose
/// records end-align on a wrapper or ``hi`` under u8 or u16be refs — the
/// twin's ``catpart.brep.curves.scan_polyline_lists`` (E3).
fn scan_polyline_lists(data: &[u8], lo: usize, hi: usize) -> Vec<PolylineList> {
    let mut ends = store::find_all(data, pool::FULL_WRAP, lo, hi);
    ends.push(hi);
    ends.shared_sort();
    ends.dedup();
    let limit = hi.saturating_sub(3);
    let mut out = Vec::new();
    let mut at = lo;
    while let Some(pos) = store::find(data, UNWRAPPED_TAG, at, limit) {
        let count = data[pos + 2] as usize;
        if (1..=MAX_LIST_RECORDS).contains(&count) {
            'ends: for &end in &ends {
                if end <= pos {
                    continue;
                }
                for width in [1usize, 2] {
                    if let Some(records) = walk_list_records(data, pos + 3, count, end, width) {
                        out.push(PolylineList {
                            offset: pos,
                            width,
                            records,
                        });
                        break 'ends;
                    }
                }
            }
        }
        at = pos + 2;
    }
    out
}

/// A clean pool in walk order and its lex map (``lex[rank]`` = walk
/// position).
type CleanPool = (Vec<(f64, f64, f64)>, Vec<usize>);

/// A region's clean pool and its reference order (the twin's ``_clean_pool``):
/// ``None`` when the pool walk fails, the pool is empty or the region
/// marks the composite index space (F8).
fn clean_pool(data: &[u8], lo: usize, hi: usize) -> Option<CleanPool> {
    let (groups, kinds) = pool::scan_pool_groups(data, lo, hi).ok()?;
    if pool::has_composite_space(&kinds) {
        return None;
    }
    let flat: Vec<(f64, f64, f64)> = groups
        .iter()
        .flat_map(|group| group.vertices.iter().copied())
        .collect();
    if flat.is_empty() {
        return None;
    }
    let lex = facets::reference_order(data, lo, hi, &flat);
    Some((flat, lex))
}

/// Append the resolvable ``01 01`` polyline records as segments (the
/// twin's ``_polylines``): lists de-duplicated by offset (the first
/// region in sorted order owns a list), walked in byte order.  Returns
/// ``(lists, records, segments, skipped)``.
fn polyline_carriers(
    data: &[u8],
    regions: &[(usize, usize)],
    points: &mut Vec<(f64, f64, f64)>,
    segments: &mut Vec<(u32, u32)>,
) -> (usize, usize, usize, usize) {
    let mut owner: BTreeMap<usize, (PolylineList, (usize, usize))> = BTreeMap::new();
    for &(lo, hi) in regions {
        for found in scan_polyline_lists(data, lo, hi) {
            owner.entry(found.offset).or_insert((found, (lo, hi)));
        }
    }
    let mut pools: BTreeMap<(usize, usize), Option<CleanPool>> = BTreeMap::new();
    let mut records = 0usize;
    let mut emitted = 0usize;
    let mut skipped = 0usize;
    for (found, region) in owner.values() {
        let resolved = pools
            .entry(*region)
            .or_insert_with(|| clean_pool(data, region.0, region.1));
        for refs in &found.records {
            records += 1;
            let Some((flat, lex)) = resolved.as_ref() else {
                skipped += 1;
                continue;
            };
            match polyline_points(refs, flat, lex, points) {
                Some((first, count)) => {
                    for index in first..first + count - 1 {
                        segments.push((index, index + 1));
                    }
                    emitted += count as usize - 1;
                }
                None => skipped += 1,
            }
        }
    }
    (owner.len(), records, emitted, skipped)
}

/// Append one record's points; ``(first index, count)`` or ``None``
/// (the twin's ``_polyline``).  Fail-closed: fewer than two references,
/// a reference outside the pool, a point outside the model envelope or a
/// coincident consecutive pair leaves ``points`` unchanged.
fn polyline_points(
    refs: &[usize],
    flat: &[(f64, f64, f64)],
    lex: &[usize],
    points: &mut Vec<(f64, f64, f64)>,
) -> Option<(u32, u32)> {
    if refs.len() < 2 || refs.iter().any(|&r| r >= flat.len()) {
        return None;
    }
    let first = points.len();
    let mut previous: Option<(f64, f64, f64)> = None;
    for &r in refs {
        let index = append_point(points, flat[lex[r]]);
        let fresh = index.map(|i| points[i as usize]);
        if fresh.is_none() || fresh == previous {
            points.truncate(first);
            return None;
        }
        previous = fresh;
    }
    Some((first as u32, refs.len() as u32))
}

/// Walk every ``33 3X`` curve record behind its 7-B header (BR3 C1).
fn iter_curve_records(data: &[u8], lo: usize, hi: usize) -> Vec<CurveRecord> {
    let mut out: Vec<CurveRecord> = Vec::new();
    let mut p = lo;
    while p + HEADER_BYTES + 2 < hi && p + 1 < data.len() {
        if data[p] == 0x33 && FAMILIES.contains(&data[p + 1]) {
            let length = u16::from_le_bytes([data[p - 2], data[p - 1]]) as usize;
            let family = data[p + 1];
            if length > 0 && length <= MAX_RECORD_LEN && p >= lo + 6 {
                let payload = p + 2;
                let end = (p + 2 + length).min(data.len());
                let mut ok = end - payload == length;
                if ok && matches!(family, FAMILY_MIDRING | FAMILY_CIRCLE | FAMILY_CONIC) {
                    let nbe = if length >= 2 {
                        ((length - 2) / 4).min(7)
                    } else {
                        0
                    };
                    for index in 0..nbe {
                        let off = payload + 4 * index;
                        if off + 4 > end {
                            ok = false;
                            break;
                        }
                        let value = f32::from_be_bytes([
                            data[off],
                            data[off + 1],
                            data[off + 2],
                            data[off + 3],
                        ]) as f64;
                        if !(value.is_finite() && value.abs() < MAX_VALUE) {
                            ok = false;
                            break;
                        }
                    }
                }
                if ok {
                    out.push(CurveRecord {
                        offset: p,
                        family,
                        length,
                        payload,
                        end,
                    });
                    p += if family == FAMILY_LINE && length == 2 {
                        LINE_BLOCK_BYTES + 2
                    } else {
                        2 + length
                    };
                    continue;
                }
            }
        }
        p += 1;
    }
    out
}

/// The ``P -> P+Q`` segment of a law-holding ``33 32`` record, or None.
fn line_segment(
    data: &[u8],
    record: &CurveRecord,
    points: &mut Vec<(f64, f64, f64)>,
) -> Option<(u32, u32)> {
    let start = record.offset + 2;
    if start + LINE_BLOCK_BYTES > data.len() {
        return None;
    }
    let mut floats = [0.0f64; 10];
    for (index, value) in floats.iter_mut().enumerate() {
        let off = start + 4 * index;
        *value =
            f32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]]) as f64;
        if !(value.is_finite() && value.abs() < MAX_VALUE) {
            return None;
        }
    }
    let p_rep_ok = floats[6] == floats[0] && floats[7] == floats[1] && floats[8] == floats[2];
    let norm = (floats[3] * floats[3] + floats[4] * floats[4] + floats[5] * floats[5]).sqrt();
    let length_ok = (floats[9] - norm).abs() <= LEN_TOL * floats[9].abs().max(norm.abs());
    if !(p_rep_ok && length_ok) {
        return None;
    }
    let p = (floats[0], floats[1], floats[2]);
    let end = (p.0 + floats[3], p.1 + floats[4], p.2 + floats[5]);
    if !(grid::plausible(p.0) && grid::plausible(p.1) && grid::plausible(p.2)) {
        return None;
    }
    if !(grid::plausible(end.0) && grid::plausible(end.1) && grid::plausible(end.2)) {
        return None;
    }
    if floats[9] <= 0.0 || p == end {
        return None;
    }
    let first = append_point(points, p)?;
    let second = match append_point(points, end) {
        Some(second) => second,
        None => {
            points.pop();
            return None;
        }
    };
    Some((first, second))
}

/// The decoded center of a ``33 33`` / ``33 37`` / ``33 38`` record.
fn centre(data: &[u8], record: &CurveRecord) -> Option<(f64, f64, f64)> {
    let payload = record.payload;
    let available = record.end - payload;
    match record.family {
        FAMILY_CIRCLE => {
            // 4 BE f32 (cx, cy, cz, r) + 2-B trailer.
            if record.length < 18 || available < 18 {
                return None;
            }
            let v = [
                f32_be_widen(data, payload),
                f32_be_widen(data, payload + 4),
                f32_be_widen(data, payload + 8),
                f32_be_widen(data, payload + 12),
            ];
            if !v.iter().all(|value| value.is_finite()) || v[3] == 0.0 {
                return None;
            }
            Some((v[0], v[1], v[2]))
        }
        FAMILY_MIDRING => {
            // 6 BE f32 (cx, cy, cz, cos t, sin t, r) + 2-B trailer.
            if record.length < 26 || available < 26 {
                return None;
            }
            let v: Vec<f64> = (0..6)
                .map(|index| f32_be_widen(data, payload + 4 * index))
                .collect();
            if !v
                .iter()
                .all(|value| value.is_finite() && value.abs() < MAX_VALUE)
            {
                return None;
            }
            let (cos_t, sin_t) = (v[3], v[4]);
            let norm = (cos_t * cos_t + sin_t * sin_t).sqrt();
            let mid = DIR_TOL < cos_t.abs()
                && cos_t.abs() < 1.0 - DIR_TOL
                && DIR_TOL < sin_t.abs()
                && sin_t.abs() < 1.0 - DIR_TOL;
            if mid && (norm - 1.0).abs() > DIR_TOL {
                return None;
            }
            Some((v[0], v[1], v[2]))
        }
        FAMILY_CONIC => {
            // 7 BE f32 (cx, cy, cz, cos t, sin t, a, b) + 2-B trailer.
            if record.length < 30 || available < 30 {
                return None;
            }
            let v: Vec<f64> = (0..7)
                .map(|index| f32_be_widen(data, payload + 4 * index))
                .collect();
            if !v
                .iter()
                .all(|value| value.is_finite() && value.abs() < MAX_VALUE)
            {
                return None;
            }
            let (cos_t, sin_t) = (v[3], v[4]);
            let norm = (cos_t * cos_t + sin_t * sin_t).sqrt();
            let mid = DIR_TOL < cos_t.abs()
                && cos_t.abs() < 1.0 - DIR_TOL
                && DIR_TOL < sin_t.abs()
                && sin_t.abs() < 1.0 - DIR_TOL;
            if mid && (norm - 1.0).abs() > DIR_TOL {
                return None;
            }
            if v[6] <= 0.0 {
                return None;
            }
            Some((v[0], v[1], v[2]))
        }
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One ``33 32`` record: the 7-B header, the family, the 40-B block.
    fn line_record(floats: [f32; 10]) -> Vec<u8> {
        let mut data = Vec::new();
        data.extend_from_slice(&[0x02, 0x00, 0x07, 0x00, 0x00, 0x02, 0x00]);
        data.extend_from_slice(&[0x33, FAMILY_LINE]);
        for value in floats {
            data.extend_from_slice(&value.to_le_bytes());
        }
        data
    }

    fn law_holding() -> [f32; 10] {
        // P = (10, 0, 0), Q = (0, 10, 0), the repeated P, |Q| = 10.
        [10.0, 0.0, 0.0, 0.0, 10.0, 0.0, 10.0, 0.0, 0.0, 10.0]
    }

    /// One ``01 06`` pool group in walk order (the clean-store pool).
    fn pool_bytes(vertices: &[(f32, f32, f32)]) -> Vec<u8> {
        let mut data = pool::FULL_WRAP.to_vec();
        data.extend_from_slice(&[0x01, 0x06, vertices.len() as u8]);
        for (x, y, z) in vertices {
            data.extend_from_slice(&[0x05, 0x08, 0x01]);
            data.extend_from_slice(&x.to_le_bytes());
            data.extend_from_slice(&y.to_le_bytes());
            data.extend_from_slice(&z.to_le_bytes());
        }
        data
    }

    /// One unwrapped u8 ``01 01`` list of ``02 <n> <n refs>`` records.
    fn polyline_list(records: &[&[u8]]) -> Vec<u8> {
        let mut data = vec![0x01, 0x01, records.len() as u8];
        for refs in records {
            data.extend_from_slice(&[0x02, refs.len() as u8]);
            data.extend_from_slice(refs);
        }
        data
    }

    /// The twin tests' square: lex ranks 0..3 are walk positions 1, 3, 0, 2.
    const SQUARE: [(f32, f32, f32); 4] = [
        (10.0, 0.0, 0.0),
        (0.0, 0.0, 0.0),
        (10.0, 10.0, 0.0),
        (0.0, 10.0, 0.0),
    ];

    fn list_end() -> Vec<u8> {
        let mut data = pool::FULL_WRAP.to_vec();
        data.extend_from_slice(&[0x01, 0x06, 0x00]);
        data
    }

    #[test]
    fn a_clean_pool_polyline_list_draws_its_lex_ranked_segments() {
        let mut data = pool_bytes(&SQUARE);
        data.extend(polyline_list(&[&[0, 2, 3], &[1, 3], &[1, 1], &[1, 9]]));
        data.extend(list_end());
        let mut points = Vec::new();
        let mut segments = Vec::new();
        let census = polyline_carriers(&data, &[(0, data.len())], &mut points, &mut segments);
        assert_eq!(census, (1, 4, 3, 2), "lists, records, segments, skipped");
        assert_eq!(
            points,
            vec![
                (0.0, 0.0, 0.0),
                (10.0, 0.0, 0.0),
                (10.0, 10.0, 0.0),
                (0.0, 10.0, 0.0),
                (10.0, 10.0, 0.0),
            ]
        );
        assert_eq!(segments, vec![(0, 1), (1, 2), (3, 4)]);
    }

    #[test]
    fn a_composite_store_polyline_list_is_counted_never_drawn() {
        let mut data = pool_bytes(&SQUARE);
        data.extend_from_slice(pool::FULL_WRAP);
        data.extend_from_slice(&[0x01, 0x02, 0x01, 0x02, 0x02, 0x00, 0x02]);
        data.extend(polyline_list(&[&[0, 2, 3], &[1, 3]]));
        data.extend(list_end());
        let mut points = Vec::new();
        let mut segments = Vec::new();
        let census = polyline_carriers(&data, &[(0, data.len())], &mut points, &mut segments);
        assert_eq!(census, (1, 2, 0, 2));
        assert!(points.is_empty() && segments.is_empty());
    }

    #[test]
    fn a_polyline_list_without_a_pool_contributes_nothing() {
        let mut data = polyline_list(&[&[0, 1], &[1, 2]]);
        data.extend(list_end());
        let mut points = Vec::new();
        let mut segments = Vec::new();
        let census = polyline_carriers(&data, &[(0, data.len())], &mut points, &mut segments);
        assert_eq!(census, (1, 2, 0, 2));
        assert!(points.is_empty() && segments.is_empty());
    }

    #[test]
    fn the_list_walk_resolves_u16be_and_rejects_misalignment() {
        // u16be refs: the u8 walk cannot land on the wrapper, u16be does.
        let mut data = vec![0x01, 0x01, 0x01, 0x02, 0x02, 0x00, 0x09, 0x01, 0x0c];
        data.extend(list_end());
        let lists = scan_polyline_lists(&data, 0, data.len());
        assert_eq!(lists.len(), 1);
        assert_eq!(lists[0].width, 2);
        assert_eq!(lists[0].records, vec![vec![9, 268]]);
        // One stray byte before the wrapper: no width end-aligns.
        let mut bad = vec![0x01, 0x01, 0x01, 0x02, 0x02, 0x00, 0x09, 0x01, 0x0c, 0x00];
        bad.extend(list_end());
        assert!(scan_polyline_lists(&bad, 0, bad.len()).is_empty());
    }

    #[test]
    fn label_names_the_carriers_plural_and_singular() {
        assert_eq!(
            label_for(6, 0),
            "no surface — showing 6 points, 0 curve segments"
        );
        assert_eq!(
            label_for(3, 1),
            "no surface — showing 3 points, 1 curve segment"
        );
        assert_eq!(
            label_for(1, 0),
            "no surface — showing 1 point, 0 curve segments"
        );
    }

    #[test]
    fn a_law_holding_line_pins_the_p_plus_q_segment() {
        let data = line_record(law_holding());
        let records = iter_curve_records(&data, 0, data.len());
        assert_eq!(records.len(), 1);
        let mut points = Vec::new();
        let segment =
            line_segment(&data, &records[0], &mut points).expect("the G2 laws hold on this block");
        assert_eq!(segment, (0, 1));
        assert_eq!(points, vec![(10.0, 0.0, 0.0), (10.0, 10.0, 0.0)]);
    }

    #[test]
    fn a_law_failing_line_pins_nothing() {
        let mut floats = law_holding();
        floats[9] = 7.0; // the trailing length no longer equals |Q|
        let data = line_record(floats);
        let records = iter_curve_records(&data, 0, data.len());
        assert_eq!(records.len(), 1, "the record is still walked");
        let mut points = Vec::new();
        assert_eq!(line_segment(&data, &records[0], &mut points), None);
        assert!(points.is_empty(), "no point is emitted for a refused law");
    }

    /// One count-framed f32 array: ``u32le count`` + the floats.
    fn bagrep_array(floats: &[f32]) -> Vec<u8> {
        let mut data = Vec::new();
        data.extend_from_slice(&(floats.len() as u32).to_le_bytes());
        for value in floats {
            data.extend_from_slice(&value.to_le_bytes());
        }
        data
    }

    #[test]
    fn a_count_framed_f32_array_frames_as_points() {
        let data = bagrep_array(&[1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]);
        let arrays = bagrep_arrays(&data, 0, data.len());
        assert_eq!(arrays, vec![(4, 9)]);
        // The triples are the points; the array carries no connectivity.
        let points: Vec<(f64, f64, f64)> = (0..3)
            .map(|index| {
                let off = 4 + 12 * index;
                (
                    f32_le_widen(&data, off),
                    f32_le_widen(&data, off + 4),
                    f32_le_widen(&data, off + 8),
                )
            })
            .collect();
        assert_eq!(
            points,
            vec![(1.0, 2.0, 3.0), (4.0, 5.0, 6.0), (7.0, 8.0, 9.0)]
        );
    }

    #[test]
    fn a_count_framed_block_that_does_not_end_frames_nothing() {
        // The declared 9-float block is followed by more clean f32: the
        // count-first framing rejects it (a byte pattern, not an array).
        let mut data = bagrep_array(&(1..=9).map(|value| value as f32).collect::<Vec<f32>>());
        for value in 10..=21 {
            data.extend_from_slice(&(value as f32).to_le_bytes());
        }
        assert!(bagrep_arrays(&data, 0, data.len()).is_empty());
    }

    #[test]
    fn a_refused_run_does_not_hide_the_framed_one_inside_it() {
        // Equal coordinates also read as clean floats one byte earlier.
        for first in [5.0f32, 12.0] {
            let mut data = vec![0u8; 40];
            data.extend_from_slice(&[0x52, 0x00, 0x04, 0x01]);
            for value in [
                first, first, first, 20.0, 10.0, 2.0, 30.0, 15.0, 3.0, 40.0, 20.0, 4.0,
            ] {
                data.extend_from_slice(&value.to_le_bytes());
            }
            assert_eq!(f32_point_runs(&data, 0, data.len()), vec![(44, 4)]);
        }
    }

    #[test]
    fn a_small_integer_is_no_sag() {
        let mut data = 9u32.to_le_bytes().to_vec();
        for word in [6u32, 0, 2] {
            data.extend_from_slice(&word.to_le_bytes());
        }
        assert_eq!(bagrep_header(&data, 0, data.len()), (4, false));
    }

    #[test]
    fn negative_coordinates_in_order_are_no_color_table() {
        let mut data = Vec::new();
        for value in -9..0 {
            data.extend_from_slice(&(value as f32).to_le_bytes());
        }
        assert!(!bagrep_color_like(&data, 0, 9));
    }

    #[test]
    fn a_header_frames_the_array_even_before_a_clean_word() {
        // faces, zero and sag come before the points, as in Cube.CATPart.
        let mut data = 9u32.to_le_bytes().to_vec();
        data.extend_from_slice(&6u32.to_le_bytes());
        data.extend_from_slice(&0u32.to_le_bytes());
        data.extend_from_slice(&0.2f32.to_le_bytes());
        for value in 1..=9 {
            data.extend_from_slice(&(value as f32).to_le_bytes());
        }
        data.extend_from_slice(&0f32.to_le_bytes());
        assert_eq!(bagrep_arrays(&data, 0, data.len()), vec![(16, 9)]);
    }

    #[test]
    fn a_count_that_is_not_a_multiple_of_three_frames_nothing() {
        let data = bagrep_array(&[1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0]);
        assert!(bagrep_arrays(&data, 0, data.len()).is_empty());
    }

    #[test]
    fn an_out_of_envelope_line_pins_nothing() {
        let mut floats = law_holding();
        floats[0] = 1.0e6; // P outside the 100 m model envelope
        floats[6] = 1.0e6; // keep the P-repeat law exact
        let data = line_record(floats);
        let records = iter_curve_records(&data, 0, data.len());
        let mut points = Vec::new();
        assert_eq!(line_segment(&data, &records[0], &mut points), None);
        assert!(points.is_empty());
    }

    #[test]
    fn f32_point_runs_require_their_record_frame() {
        // C6: 7 consecutive 12-byte-stride triples under the
        // `52 00 <n> 01` record frame are one run of 7.
        let mut body = Vec::new();
        for i in 1..8u32 {
            body.extend_from_slice(&(10.0f32 * i as f32).to_le_bytes());
            body.extend_from_slice(&(5.0f32 * i as f32).to_le_bytes());
            body.extend_from_slice(&(1.0f32 * i as f32).to_le_bytes());
        }
        let mut data = vec![0x52, 0x00, 7, 0x01];
        data.extend_from_slice(&body);
        assert_eq!(f32_point_runs(&data, 0, data.len()), vec![(4, 7)]);
        // The same triples without the frame are not a point array.
        assert!(f32_point_runs(&body, 0, body.len()).is_empty());
        // An exponent lookup table keeps a constant mantissa even under
        // a valid frame.
        let mut table = vec![0x52, 0x00, 3, 0x01];
        for value in [0.03125f32, 0.125, 0.5, 2.0, 8.0, 32.0, 128.0, 512.0, 2048.0] {
            table.extend_from_slice(&value.to_le_bytes());
        }
        assert!(f32_point_runs(&table, 0, table.len()).is_empty());
        // 0.2 is also the usual sag value, but under the frame it is a
        // coordinate and the run keeps it.
        let mut sag = vec![0x52, 0x00, 4, 0x01];
        for value in [
            0.2f32, 5.0, 1.0, 20.0, 10.0, 2.0, 30.0, 15.0, 3.0, 40.0, 20.0, 4.0,
        ] {
            sag.extend_from_slice(&value.to_le_bytes());
        }
        assert_eq!(f32_point_runs(&sag, 0, sag.len()), vec![(4, 4)]);
        // near-zero coordinates sit outside the measured envelope
        let mut flat = vec![0x52, 0x00, 5, 0x01];
        for _ in 0..5 {
            flat.extend_from_slice(&0.0f32.to_le_bytes());
            flat.extend_from_slice(&0.0f32.to_le_bytes());
            flat.extend_from_slice(&0.0f32.to_le_bytes());
        }
        assert!(f32_point_runs(&flat, 0, flat.len()).is_empty());
    }

    #[test]
    fn f32_point_runs_edge_cases_and_back_to_back() {
        let make_run = |base: f32, count: usize| -> Vec<u8> {
            let mut buf = vec![0x52, 0x00, count as u8, 0x01];
            for i in 1..=count {
                buf.extend_from_slice(&(base + i as f32).to_le_bytes());
                buf.extend_from_slice(&(base + 2.0 * i as f32).to_le_bytes());
                buf.extend_from_slice(&(base + 3.0 * i as f32).to_le_bytes());
            }
            buf
        };

        // Empty and short buffers (< 12 bytes, < 40 bytes from lo=0)
        assert!(f32_point_runs(&[], 0, 0).is_empty());
        let short11 = [0x52, 0x00, 3, 0x01, 0, 0, 0, 0, 0, 0, 0];
        assert!(f32_point_runs(&short11, 0, short11.len()).is_empty());
        assert!(f32_point_runs(&[0u8; 39], 0, 39).is_empty());

        // Frame preceding lo (tag_pos = lo - 4 when lo >= 4)
        let mut pre_lo = vec![0u8; 12];
        pre_lo.extend_from_slice(&make_run(10.0, 4));
        assert_eq!(f32_point_runs(&pre_lo, 16, pre_lo.len()), vec![(16, 4)]);

        // Refused framed candidate (too few triples) followed by a valid run
        let valid = make_run(20.0, 3);
        let mut too_short = vec![0x52, 0x00, 5, 0x01];
        for v in [1.0f32, 2.0, 3.0] {
            too_short.extend_from_slice(&v.to_le_bytes());
        }
        let mut seq = too_short.clone();
        seq.extend_from_slice(&valid);
        assert_eq!(
            f32_point_runs(&seq, 0, seq.len()),
            vec![(too_short.len() + 4, 3)]
        );

        // Nested 52 00 tag immediately inside a refused header
        let mut nested = vec![0x52, 0x00, 0x52, 0x00, 3, 0x01];
        nested.extend_from_slice(&valid[4..]);
        assert_eq!(f32_point_runs(&nested, 0, nested.len()), vec![(6, 3)]);

        // Declared count smaller than actual maximal run length, followed by valid run
        let mut under_declared = vec![0x52, 0x00, 3, 0x01];
        under_declared.extend_from_slice(&make_run(5.0, 4)[4..]);
        let mut seq2 = under_declared.clone();
        seq2.extend_from_slice(&[0u8; 4]);
        seq2.extend_from_slice(&valid);
        assert_eq!(
            f32_point_runs(&seq2, 0, seq2.len()),
            vec![(under_declared.len() + 8, 3)]
        );

        // Back-to-back framed runs
        let run1 = make_run(10.0, 3);
        let run2 = make_run(50.0, 4);
        let mut b2b = run1.clone();
        b2b.extend_from_slice(&run2);
        assert_eq!(
            f32_point_runs(&b2b, 0, b2b.len()),
            vec![(4, 3), (run1.len() + 4, 4)]
        );
    }

    /// One CATStorageProperty storage block named `name` (the
    /// `tests/fixtures_gen.py::storage_property_block` layout).
    fn storage_block(name: &str) -> Vec<u8> {
        let mut block = Vec::new();
        block.extend_from_slice(b"\x34\x12CATStorageProperty");
        block.extend_from_slice(b"\x80\x01\x00\x00\x00\x00\x22\x0c\x00\x00\x00");
        block.extend_from_slice(b"\x34\x01\x01\x00\x34\x10CATUnicodeString");
        block.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34");
        block.push(name.len() as u8);
        block.extend_from_slice(name.as_bytes());
        block.push(0x9f);
        block.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x00\x9f");
        block.extend_from_slice(b"\x3b\x10");
        block.extend_from_slice(&[0u8; 16]);
        block.push(0x9f);
        block
    }

    #[test]
    fn raw_block_regions_drop_the_parametric_blocks_without_resizing_neighbours() {
        // #69: the parametric blocks are not part of the fallback's
        // scan set, but they still bound their neighbours — the region
        // before a CATPrtCont block ends at its start.
        let mut data = storage_block("CGMGeom");
        data.extend_from_slice(&[0u8; 16]);
        let part_tree = data.len();
        data.extend_from_slice(&storage_block("CATPrtCont"));
        data.extend_from_slice(&[0u8; 16]);
        let body = data.len();
        data.extend_from_slice(&storage_block("CATSeeBodyCont"));
        data.extend_from_slice(&[0u8; 16]);
        assert_eq!(
            raw_block_regions(&data),
            vec![(0, part_tree), (body, data.len())]
        );
    }

    /// The writer's length-framed name: ``len = strlen + 1`` then the
    /// ASCII bytes (the twin's ``tests.test_no_surface_fallback.framed``).
    fn framed(name: &str) -> Vec<u8> {
        let mut out = vec![name.len() as u8 + 1];
        out.extend_from_slice(name.as_bytes());
        out
    }

    #[test]
    fn the_feature_tree_scans_the_length_framed_names() {
        let mut data = Vec::new();
        data.push(0x00);
        data.extend_from_slice(&framed("Sketch"));
        data.extend_from_slice(&[0x80, 0x40]);
        data.extend_from_slice(&framed("Pad1"));
        data.extend_from_slice(&framed("Sketch.1"));
        data.extend_from_slice(&framed("EdgeFillet"));
        data.extend_from_slice(&[0x00, 0x00]);
        let tree = scan_feature_tree(&data);
        assert_eq!(tree.containers, 0);
        assert_eq!(tree.feature_names, 4);
        assert_eq!(
            tree.features
                .iter()
                .map(|(typ, count, _off)| (typ.as_str(), *count))
                .collect::<Vec<_>>(),
            vec![("Sketch", 2), ("Pad", 1), ("EdgeFillet", 1)]
        );
        assert_eq!(tree.features[0].2, 2); // the name offset after its length byte
        assert!(tree.has_tree());
    }

    #[test]
    fn the_feature_tree_rejects_wrong_framing_and_unknown_types() {
        // the length byte must equal strlen + 1; a full name outside
        // the vocabulary is rejected; the parameter-type family is not
        // in the shipped vocabulary
        let mut data = Vec::new();
        data.extend_from_slice(b"\x05Sketch");
        data.extend_from_slice(b"\x0ePointVisuAttr");
        data.extend_from_slice(b"\x07Volume");
        data.push(0x00);
        let tree = scan_feature_tree(&data);
        assert_eq!(tree.feature_names, 0);
        assert!(tree.features.is_empty());
        assert!(!tree.has_tree());
    }

    #[test]
    fn the_feature_tree_counts_the_container_token() {
        let mut data = b"CATPrtCont\x80".to_vec();
        data.push(0x00);
        data.extend_from_slice(&framed("Pad"));
        data.extend_from_slice(b"\x9fCATPrtCont");
        let tree = scan_feature_tree(&data);
        assert_eq!(tree.containers, 2);
        assert_eq!(tree.feature_names, 1);
        assert!(tree.has_tree());
    }

    #[test]
    fn located_store_regions_skips_named_containers_in_other_pass() {
        fn build_nested_store(body_len: usize) -> Vec<u8> {
            let mut tail = Vec::new();
            tail.extend_from_slice(store::CB0001);
            tail.extend_from_slice(&[0x55u8; 40]);
            let tail_len = tail.len() + 36;
            for dword in [1u32, 0, 0xE7, 0xE7, 0, 0, tail_len as u32] {
                tail.extend_from_slice(&dword.to_be_bytes());
            }
            tail.extend_from_slice(store::CB_END);

            let d8 = store::HEADER_LEN + body_len;
            let mut nested = Vec::new();
            nested.extend_from_slice(store::V5_CFV2);
            nested.extend_from_slice(&(d8 as u32).to_be_bytes());
            nested.extend_from_slice(&(tail.len() as u32).to_be_bytes());
            nested.extend_from_slice(&[0xff; 8]);
            nested.extend_from_slice(&[0x00; 8]);
            nested.extend_from_slice(&vec![0x11u8; body_len]);
            nested.extend_from_slice(&tail);
            nested
        }

        let mut data = vec![0u8; 64];
        data[0..8].copy_from_slice(store::V5_CFV2);

        let std_blk = data.len();
        data.extend_from_slice(&storage_block("CATStdCont"));
        let std_nested_at = data.len();
        data.extend_from_slice(&build_nested_store(32));

        let custom_blk = data.len();
        data.extend_from_slice(&storage_block("CustomCont"));
        let custom_nested_at = data.len();
        data.extend_from_slice(&build_nested_store(48));

        let total = data.len();
        data[8..12].copy_from_slice(&(total as u32).to_be_bytes());

        let blocks = store::valid_blocks(&data);
        assert_eq!(blocks.len(), 2);
        assert_eq!(blocks[0], (std_blk, "CATStdCont".to_string()));
        assert_eq!(blocks[1], (custom_blk, "CustomCont".to_string()));

        let located = located_store_regions_with_blocks(&data, &blocks);
        assert_eq!(
            located,
            vec![
                (
                    std_nested_at + store::HEADER_LEN,
                    std_nested_at + store::HEADER_LEN + 32
                ),
                (
                    custom_nested_at + store::HEADER_LEN,
                    custom_nested_at + store::HEADER_LEN + 48
                ),
            ]
        );
    }
}
