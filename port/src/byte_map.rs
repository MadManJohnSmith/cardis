//! Semantic byte map of a CATIA V5 document (dyn-65 / dyn-71).
//!
//! The Rust twin of the Python reference module `catpart.byte_map`
//! (`src/catpart/byte_map.py`). [`map_document_bytes`] partitions
//! `[0, data.len())` of *any* byte string into a gap-free,
//! non-overlapping sequence of [`ByteSpan`] records, each labelled with
//! the semantic layer that owns it, a kind, the
//! `docs/format/dictionary.json` entry it relies on and a confidence
//! label (`confirmed` / `candidate` / `inference` / `negative` /
//! `unknown`).
//!
//! The map only reuses the shipped decoders — it never re-decodes a
//! structure:
//!
//! - [`crate::header`] — the outer header;
//! - [`crate::containers`] — the container-name table;
//! - [`crate::geometry::store`] — storage blocks and nested stores;
//! - [`crate::parametric::spec_tree`] — spec-tree framed names and
//!   value sites;
//! - [`crate::product`] — assembly transform records, `_Position`
//!   matrices and the framed structure pool;
//! - [`crate::trailer`] — the tail region and the trailer.
//!
//! Every structural claim is clamped to the buffer and given a
//! priority; the partition then assigns each elementary byte interval
//! to the highest-priority covering claim (a stable, deterministic
//! sweep). Bytes no decoder claims stay [`LAYER_UNMAPPED`]. Because the
//! partition is built from the buffer length alone, the accounting
//! invariants hold for *any* input — empty, truncated, random or a
//! genuine part/product:
//!
//! ```text
//! spans[0].start == 0
//! spans[-1].end == len(data)
//! spans[i].end == spans[i + 1].start
//! sum(span.end - span.start) == len(data)
//! ```
//!
//! Nested structures (a stream store inside a storage block, a
//! registration block, a container's name area, pool items) travel as
//! `children` of the top-level span that contains them; children never
//! participate in the top-level partition.
//!
//! The Python reference builds its container-record claims from the
//! private `_parse_record` offsets. The shipped Rust table decoder
//! ([`containers::parse_container_table`]) reports the validated
//! records but not their extents, and this module may not widen that
//! decoder's public seam. The extent arithmetic below (the B1 record
//! layout) is therefore limited to *bounds*: the record itself is still
//! accepted only by the shipped decoder, run over the exact candidate
//! slice, and the decoded fields are cross-checked against the raw
//! record before a claim is made.

use crate::sort::SharedSort;
use std::cmp::Ordering;
use std::collections::{BTreeMap, BTreeSet, BinaryHeap, HashSet};

use serde::Serialize;
use serde::ser::SerializeStruct;

use crate::bytes::{outer_dword8, try_u32_le};
use crate::containers;
use crate::geometry::store;
use crate::header;
use crate::parametric::spec_tree;
use crate::product::framing;
use crate::product::pool;
use crate::product::transforms;
use crate::trailer;

// ---------------------------------------------------------------------------
// vocabulary

/// A decoder-confirmed structure (`confirmed`).
pub const CONFIDENCE_CONFIRMED: &str = "confirmed";
/// A measured-but-not-proven structure (`candidate`).
pub const CONFIDENCE_CANDIDATE: &str = "candidate";
/// A structural inference (`inference`).
pub const CONFIDENCE_INFERENCE: &str = "inference";
/// A measured absence (`negative`).
pub const CONFIDENCE_NEGATIVE: &str = "negative";
/// No evidence (`unknown`).
pub const CONFIDENCE_UNKNOWN: &str = "unknown";

/// The owning decoder family of the outer header.
pub const LAYER_HEADER: &str = "header";
/// The owning decoder family of the container-name table.
pub const LAYER_CONTAINER_TABLE: &str = "container_table";
/// The owning decoder family of a storage block.
pub const LAYER_STORAGE: &str = "storage_block";
/// The owning decoder family of a nested stream store.
pub const LAYER_GEOMETRY: &str = "geometry_store";
/// The owning decoder family of the parametric spec tree.
pub const LAYER_SPEC_TREE: &str = "spec_tree";
/// The owning decoder family of assembly records and pools.
pub const LAYER_ASSEMBLY: &str = "assembly";
/// The owning decoder family of the tail catalog region.
pub const LAYER_TAIL: &str = "tail_catalog";
/// The owning decoder family of the trailer and registration block.
pub const LAYER_TRAILER: &str = "trailer";
/// The bytes no decoder claims.
pub const LAYER_UNMAPPED: &str = "unmapped";

/// `docs/format/dictionary.json` id of the outer header.
pub const DICT_HEADER: &str = "header.outer";
/// `docs/format/dictionary.json` id of a container-table record.
pub const DICT_CONTAINER: &str = "container_table";
/// `docs/format/dictionary.json` id of a storage block.
pub const DICT_STORAGE: &str = "storage_block";
/// `docs/format/dictionary.json` id of a nested store.
pub const DICT_NESTED_STORE: &str = "nested_store";
/// `docs/format/dictionary.json` id of a nested catalog tail.
pub const DICT_NESTED_CATALOG: &str = "nested_store.catalog_tail";
/// `docs/format/dictionary.json` id of the tail catalog region.
pub const DICT_TAIL: &str = "tail_catalog";
/// `docs/format/dictionary.json` id of the trailer.
pub const DICT_TRAILER: &str = "trailer";
/// `docs/format/dictionary.json` id of the registration block.
pub const DICT_REGISTRATION: &str = "trailer.registration";
/// `docs/format/dictionary.json` id of string framing.
pub const DICT_STRING: &str = "string_framing";
/// `docs/format/dictionary.json` id of feature-name framing.
pub const DICT_FEATURE: &str = "feature_name_framing";
/// `docs/format/dictionary.json` id of a parameter value site.
pub const DICT_PARAM_VALUE: &str = "parameter_value";
/// `docs/format/dictionary.json` id of a 129-byte transform record.
pub const DICT_TRANSFORM: &str = "transform_record";
/// `docs/format/dictionary.json` id of the `_Position` value layer.
pub const DICT_POSITION: &str = "position_layer";
/// `docs/format/dictionary.json` id of the framed product pool.
pub const DICT_POOL: &str = "product_pool";
/// `docs/format/dictionary.json` id of a framed product-pool item.
pub const DICT_POOL_ITEM: &str = "product_pool.items";

/// Priorities of the top-level claim families (higher wins a shared
/// byte). The Python twin's `_PRIO_*` values, verbatim.
const PRIO_HEADER: i32 = 100;
const PRIO_TRAILER: i32 = 95;
const PRIO_REGISTRATION: i32 = 94;
const PRIO_CONTAINER: i32 = 90;
const PRIO_STORAGE: i32 = 80;
/// Validated assembly records are more specific than a storage-block
/// region, so they stay visible inside one (a transform is attributed
/// as a transform).
const PRIO_ASSEMBLY: i32 = 85;
const PRIO_VALUE: i32 = 62;
const PRIO_SPEC_NAME: i32 = 60;
const PRIO_STRING_POOL: i32 = 55;
const PRIO_TAIL: i32 = 20;

/// The Python twin's `CONFIDENCE_RANK` vocabulary: a higher rank is
/// stronger evidence. Labels outside the vocabulary rank `0`.
pub fn confidence_rank(confidence: &str) -> u8 {
    match confidence {
        CONFIDENCE_CONFIRMED => 4,
        CONFIDENCE_CANDIDATE => 3,
        CONFIDENCE_INFERENCE => 2,
        CONFIDENCE_NEGATIVE => 1,
        _ => 0,
    }
}

// ---------------------------------------------------------------------------
// data model

/// One labelled byte interval `[start, end)`.
///
/// `semantic_layer` is the owning decoder family, `kind` the concrete
/// structure, `dictionary_id` the `docs/format/dictionary.json` entry
/// the label relies on (`None` when the bytes are unmapped), `label` a
/// container/block/record name when one exists, and `confidence` the
/// evidence label. `children` are nested spans inside this one; they are
/// informative and never part of the top-level partition.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ByteSpan {
    /// First byte of the interval.
    pub start: usize,
    /// One past the last byte of the interval.
    pub end: usize,
    /// The owning decoder family (`header`, `unmapped`, ...).
    pub semantic_layer: &'static str,
    /// The concrete structure (`outer_header`, `unmapped_gap`, ...).
    pub kind: &'static str,
    /// The `docs/format/dictionary.json` entry the label relies on.
    pub dictionary_id: Option<&'static str>,
    /// The evidence label (`confirmed`, `candidate`, ...).
    pub confidence: &'static str,
    /// A container/block/record name, when one exists.
    pub label: Option<String>,
    /// Nested informative spans inside this one.
    pub children: Vec<ByteSpan>,
}

impl ByteSpan {
    /// The span length in bytes.
    pub fn length(&self) -> usize {
        self.end.saturating_sub(self.start)
    }

    /// The span as the Python twin's `to_dict` document, `children`
    /// included.
    pub fn to_dict(&self) -> serde_json::Value {
        self.to_dict_with_children(true)
    }

    /// The span as the Python twin's `to_dict` document.
    ///
    /// `with_children` mirrors the Python keyword: `false` omits the
    /// `children` key (used where the caller serializes the top level
    /// and the children separately).
    pub fn to_dict_with_children(&self, with_children: bool) -> serde_json::Value {
        let mut document = serde_json::json!({
            "start": self.start,
            "end": self.end,
            "length": self.length(),
            "semantic_layer": self.semantic_layer,
            "kind": self.kind,
            "dictionary_id": self.dictionary_id,
            "confidence": self.confidence,
            "label": self.label,
        });
        if with_children {
            let children: Vec<serde_json::Value> =
                self.children.iter().map(ByteSpan::to_dict).collect();
            if let Some(object) = document.as_object_mut() {
                object.insert("children".to_string(), serde_json::Value::Array(children));
            }
        }
        document
    }
}

impl Serialize for ByteSpan {
    fn serialize<S>(&self, serializer: S) -> Result<S::Ok, S::Error>
    where
        S: serde::Serializer,
    {
        let mut state = serializer.serialize_struct("ByteSpan", 9)?;
        state.serialize_field("start", &self.start)?;
        state.serialize_field("end", &self.end)?;
        state.serialize_field("length", &self.length())?;
        state.serialize_field("semantic_layer", &self.semantic_layer)?;
        state.serialize_field("kind", &self.kind)?;
        state.serialize_field("dictionary_id", &self.dictionary_id)?;
        state.serialize_field("confidence", &self.confidence)?;
        state.serialize_field("label", &self.label)?;
        state.serialize_field("children", &self.children)?;
        state.end()
    }
}

/// The exact top-level partition of one document's bytes.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct DocumentByteMap {
    /// The mapped buffer length.
    pub size: usize,
    /// The top-level spans, in byte order, tiling `[0, size)`.
    pub spans: Vec<ByteSpan>,
}

impl DocumentByteMap {
    /// The number of top-level spans.
    pub fn len(&self) -> usize {
        self.spans.len()
    }

    /// Whether the map carries no span (only an empty buffer can).
    pub fn is_empty(&self) -> bool {
        self.spans.is_empty()
    }

    /// The top-level spans in byte order (the Python `__iter__`).
    pub fn iter(&self) -> std::slice::Iter<'_, ByteSpan> {
        self.spans.iter()
    }

    /// The number of bytes the top-level spans cover.
    pub fn covered(&self) -> usize {
        self.spans.iter().map(ByteSpan::length).sum()
    }

    /// Whether the partition is gap-free, non-overlapping and total.
    pub fn is_exact(&self) -> bool {
        if self.size == 0 {
            return self.spans.is_empty();
        }
        let mut position = 0usize;
        for span in &self.spans {
            if span.start != position || span.end <= span.start {
                return false;
            }
            position = span.end;
        }
        position == self.size
    }

    /// Per-layer, per-kind and per-confidence byte totals.
    pub fn summary(&self) -> ByteMapSummary {
        let mut by_layer: BTreeMap<String, usize> = BTreeMap::new();
        let mut by_kind: BTreeMap<String, usize> = BTreeMap::new();
        let mut by_confidence: BTreeMap<String, usize> = BTreeMap::new();
        for span in &self.spans {
            let length = span.length();
            *by_layer.entry(span.semantic_layer.to_string()).or_insert(0) += length;
            *by_kind.entry(span.kind.to_string()).or_insert(0) += length;
            *by_confidence
                .entry(span.confidence.to_string())
                .or_insert(0) += length;
        }
        let unmapped_bytes = by_layer.get(LAYER_UNMAPPED).copied().unwrap_or(0);
        let mapped_bytes = self.size.saturating_sub(unmapped_bytes);
        let coverage = if self.size == 0 {
            0.0
        } else {
            mapped_bytes as f64 / self.size as f64
        };
        ByteMapSummary {
            size: self.size,
            spans: self.spans.len(),
            covered_bytes: self.covered(),
            mapped_bytes,
            unmapped_bytes,
            coverage,
            by_layer,
            by_kind,
            by_confidence,
        }
    }

    /// The map as the Python twin's `to_dict` document (`size`, `spans`
    /// and the derived `summary`).
    pub fn to_dict(&self) -> serde_json::Value {
        serde_json::json!({
            "size": self.size,
            "spans": &self.spans,
            "summary": self.summary(),
        })
    }
}

/// Per-layer, per-kind and per-confidence byte totals of one map.
#[derive(Debug, Clone, PartialEq, Serialize)]
pub struct ByteMapSummary {
    /// The mapped buffer length.
    pub size: usize,
    /// The number of top-level spans.
    pub spans: usize,
    /// The bytes the top-level spans cover (`== size` for an exact map).
    pub covered_bytes: usize,
    /// The bytes a decoder claims (`size - unmapped_bytes`).
    pub mapped_bytes: usize,
    /// The bytes no decoder claims.
    pub unmapped_bytes: usize,
    /// `mapped_bytes / size` (`0.0` for an empty buffer).
    pub coverage: f64,
    /// Byte totals by semantic layer (sorted).
    pub by_layer: BTreeMap<String, usize>,
    /// Byte totals by kind (sorted).
    pub by_kind: BTreeMap<String, usize>,
    /// Byte totals by confidence (sorted).
    pub by_confidence: BTreeMap<String, usize>,
}

/// Module-level alias of [`DocumentByteMap::summary`] (the Python twin's
/// free `summary(byte_map)`).
pub fn summary(byte_map: &DocumentByteMap) -> ByteMapSummary {
    byte_map.summary()
}

impl<'a> IntoIterator for &'a DocumentByteMap {
    type Item = &'a ByteSpan;
    type IntoIter = std::slice::Iter<'a, ByteSpan>;

    fn into_iter(self) -> Self::IntoIter {
        self.spans.iter()
    }
}

// ---------------------------------------------------------------------------
// claim construction helpers

#[derive(Debug, Clone)]
struct Claim {
    priority: i32,
    sequence: usize,
    span: ByteSpan,
}

/// A candidate span before clamping. The builder-style setters keep the
/// call sites readable without an eight-argument constructor (the
/// pinned clippy gate rejects `too_many_arguments`).
#[derive(Debug, Clone)]
struct SpanSpec {
    start: usize,
    end: usize,
    semantic_layer: &'static str,
    kind: &'static str,
    dictionary_id: Option<&'static str>,
    confidence: &'static str,
    label: Option<String>,
    children: Vec<ByteSpan>,
}

impl SpanSpec {
    fn new(start: usize, end: usize, semantic_layer: &'static str, kind: &'static str) -> Self {
        Self {
            start,
            end,
            semantic_layer,
            kind,
            dictionary_id: None,
            confidence: CONFIDENCE_UNKNOWN,
            label: None,
            children: Vec::new(),
        }
    }

    fn dictionary(mut self, dictionary_id: &'static str) -> Self {
        self.dictionary_id = Some(dictionary_id);
        self
    }

    fn confidence(mut self, confidence: &'static str) -> Self {
        self.confidence = confidence;
        self
    }

    fn label(mut self, label: impl Into<String>) -> Self {
        self.label = Some(label.into());
        self
    }

    fn children(mut self, children: Vec<ByteSpan>) -> Self {
        self.children = children;
        self
    }

    /// Clamp both bounds to `size`; an empty interval yields `None`
    /// (the Python twin's `_child`/`_ClaimBuilder.add`).
    fn clamp(self, size: usize) -> Option<ByteSpan> {
        let start = self.start.min(size);
        let end = self.end.min(size);
        if end <= start {
            return None;
        }
        Some(ByteSpan {
            start,
            end,
            semantic_layer: self.semantic_layer,
            kind: self.kind,
            dictionary_id: self.dictionary_id,
            confidence: self.confidence,
            label: self.label,
            children: self.children,
        })
    }
}

struct ClaimBuilder {
    size: usize,
    claims: Vec<Claim>,
    sequence: usize,
}

impl ClaimBuilder {
    fn new(size: usize) -> Self {
        Self {
            size,
            claims: Vec::new(),
            sequence: 0,
        }
    }

    fn add(&mut self, priority: i32, spec: SpanSpec) {
        let Some(span) = spec.clamp(self.size) else {
            return;
        };
        self.claims.push(Claim {
            priority,
            sequence: self.sequence,
            span,
        });
        self.sequence += 1;
    }
}

/// A clamped child span, or `None` for an empty interval.
fn child(size: usize, spec: SpanSpec) -> Option<ByteSpan> {
    spec.clamp(size)
}

fn find_nul(data: &[u8], from: usize, limit: usize) -> Option<usize> {
    let end = limit.min(data.len());
    if from >= end {
        return None;
    }
    data[from..end]
        .iter()
        .position(|&byte| byte == 0)
        .map(|rel| from + rel)
}

// ---------------------------------------------------------------------------
// header

fn claim_header(data: &[u8], builder: &mut ClaimBuilder) {
    let size = data.len();
    if size == 0 {
        return;
    }
    if size < header::HEADER_SIZE {
        builder.add(
            PRIO_HEADER,
            SpanSpec::new(0, size, LAYER_HEADER, "truncated_header")
                .dictionary(DICT_HEADER)
                .confidence(CONFIDENCE_UNKNOWN),
        );
        return;
    }
    // The twin compares the NUL-stripped magic bytes; [`header`]'s
    // decoder performs exactly that decode and is total for a 32-byte
    // head, so reuse it instead of re-reading bytes 0-8.
    let magic_ok = header::parse_header(data)
        .map(|info| info.magic == "V5_CFV2")
        .unwrap_or(false);
    builder.add(
        PRIO_HEADER,
        SpanSpec::new(0, header::HEADER_SIZE, LAYER_HEADER, "outer_header")
            .dictionary(DICT_HEADER)
            .confidence(if magic_ok {
                CONFIDENCE_CONFIRMED
            } else {
                CONFIDENCE_CANDIDATE
            }),
    );
}

// ---------------------------------------------------------------------------
// container table

/// The extent and raw identity fields of a candidate B1 record at
/// `start`, derived from the documented layout only. No validation
/// happens here: [`containers::parse_container_table`] is the authority
/// on whether the record is real, and its decoded fields must match the
/// raw identity below before a claim is emitted.
struct ContainerExtent {
    end: usize,
    names_start: usize,
    names_area: usize,
    name: String,
    parent_name: String,
    guid: String,
}

fn container_extent(buf: &[u8], start: usize) -> Option<ContainerExtent> {
    let names_start = start.checked_add(40)?;
    if names_start > buf.len() {
        return None;
    }
    let f10 = try_u32_le(buf, start.checked_add(36)?)?;
    let names_area = if f10 >= 1 {
        (f10 as usize - 1).checked_mul(8)?
    } else {
        0
    };
    let end_names = names_start.checked_add(names_area)?;
    let end = end_names.checked_add(24)?;
    if end > buf.len() {
        return None;
    }
    let name_end = find_nul(buf, names_start, end)?;
    if name_end == names_start {
        return None;
    }
    let parent_end = find_nul(buf, name_end.checked_add(1)?, end)?;
    if parent_end == name_end + 1 {
        return None;
    }
    let name = std::str::from_utf8(&buf[names_start..name_end])
        .ok()?
        .to_string();
    let parent_name = std::str::from_utf8(&buf[name_end + 1..parent_end])
        .ok()?
        .to_string();
    let guid_bytes = buf.get(end_names + 8..end_names + 24)?;
    let guid: String = guid_bytes
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect();
    Some(ContainerExtent {
        end,
        names_start,
        names_area,
        name,
        parent_name,
        guid,
    })
}

fn claim_containers(data: &[u8], builder: &mut ClaimBuilder) {
    let buf = &data[..data.len().min(containers::SCAN_WINDOW)];
    let anchor = containers::ANCHOR.to_le_bytes();
    let mut seen: HashSet<usize> = HashSet::new();
    let mut pos = store::find(buf, &anchor, 0, buf.len());
    while let Some(at) = pos {
        if at < header::HEADER_SIZE {
            pos = store::find(buf, &anchor, at + 1, buf.len());
            continue;
        }
        let start = at - 32;
        let Some(extent) = container_extent(buf, start) else {
            pos = store::find(buf, &anchor, at + 1, buf.len());
            continue;
        };
        let Some(record) = containers::parse_container_table(&buf[start..extent.end])
            .into_iter()
            .next()
        else {
            pos = store::find(buf, &anchor, at + 1, buf.len());
            continue;
        };
        // The slice scan starts at the candidate anchor, so the first
        // record is the candidate whenever it validates. Cross-check the
        // decoded fields against the raw record so a later anchor that
        // happens to lie inside the derived extent cannot be mistaken
        // for this one.
        if record.name != extent.name
            || record.parent_name != extent.parent_name
            || record.guid != extent.guid
        {
            pos = store::find(buf, &anchor, at + 1, buf.len());
            continue;
        }
        if seen.insert(start) {
            let names = child(
                builder.size,
                SpanSpec::new(
                    extent.names_start,
                    extent.names_start.saturating_add(extent.names_area),
                    LAYER_CONTAINER_TABLE,
                    "container_names",
                )
                .dictionary(DICT_CONTAINER)
                .confidence(CONFIDENCE_CONFIRMED)
                .label(extent.name.clone()),
            );
            builder.add(
                PRIO_CONTAINER,
                SpanSpec::new(start, extent.end, LAYER_CONTAINER_TABLE, "container_record")
                    .dictionary(DICT_CONTAINER)
                    .confidence(CONFIDENCE_CONFIRMED)
                    .label(record.name)
                    .children(names.into_iter().collect()),
            );
        }
        pos = store::find(buf, &anchor, extent.end, buf.len());
    }
}

// ---------------------------------------------------------------------------
// storage blocks / nested stores

fn claim_storage(data: &[u8], builder: &mut ClaimBuilder) {
    let mut unique: Vec<(usize, String)> = Vec::new();
    let mut seen: HashSet<usize> = HashSet::new();
    for (start, name) in store::valid_blocks(data) {
        if seen.insert(start) {
            unique.push((start, name));
        }
    }
    if unique.is_empty() {
        return;
    }
    let d8 = outer_dword8(data);
    for (start, name) in &unique {
        let end = store::probe_region(*start, &unique, d8, data.len());
        let located = store::locate_store(data, *start, &unique, d8, store::CONTAINER_STDCONT)
            .ok()
            .flatten();
        let mut children = Vec::new();
        if let Some(span) = &located {
            if span.origin_kind == store::ORIGIN_KIND_HEADER
                && let Some(head) = child(
                    builder.size,
                    SpanSpec::new(
                        span.origin,
                        span.origin.saturating_add(store::HEADER_LEN),
                        LAYER_GEOMETRY,
                        "store_header",
                    )
                    .dictionary(DICT_NESTED_STORE)
                    .confidence(CONFIDENCE_CANDIDATE),
                )
            {
                children.push(head);
            }
            if let Some(body) = child(
                builder.size,
                SpanSpec::new(span.body_lo, span.body_hi, LAYER_GEOMETRY, "store_body")
                    .dictionary(DICT_NESTED_STORE)
                    .confidence(CONFIDENCE_CANDIDATE),
            ) {
                children.push(body);
            }
            if let Some(catalog) = child(
                builder.size,
                SpanSpec::new(
                    span.body_hi,
                    span.body_hi.saturating_add(span.catalog_len),
                    LAYER_GEOMETRY,
                    "store_catalog_tail",
                )
                .dictionary(DICT_NESTED_CATALOG)
                .confidence(CONFIDENCE_CANDIDATE),
            ) {
                children.push(catalog);
            }
        }
        builder.add(
            PRIO_STORAGE,
            SpanSpec::new(*start, end, LAYER_STORAGE, "storage_block")
                .dictionary(DICT_STORAGE)
                .confidence(CONFIDENCE_CONFIRMED)
                .label(name.clone())
                .children(children),
        );
    }
}

// ---------------------------------------------------------------------------
// spec tree

fn value_span(data: &[u8], item: &spec_tree::SpecTreeItem) -> Option<(usize, usize)> {
    let value = item.value?;
    let start = item.offset.checked_add(item.name.len())?;
    let mut needle = [0u8; 9];
    needle[0] = spec_tree::VALUE_TAG;
    needle[1..].copy_from_slice(&value.to_le_bytes());
    let end = start
        .checked_add(spec_tree::VALUE_WINDOW)?
        .checked_add(needle.len())?;
    let pos = store::find(data, &needle, start, end.min(data.len()))?;
    Some((pos, pos.checked_add(needle.len())?))
}

fn claim_spec_tree(data: &[u8], builder: &mut ClaimBuilder) {
    let tree = spec_tree::scan_spec_tree(data);
    let mut name_spans: Vec<(usize, usize)> = Vec::new();
    for item in &tree.items {
        let start = item.offset.saturating_sub(1);
        let end = item.offset.saturating_add(item.name.len());
        let dictionary = if item.kind == spec_tree::ItemKind::Feature {
            DICT_FEATURE
        } else {
            DICT_STRING
        };
        builder.add(
            PRIO_SPEC_NAME,
            SpanSpec::new(start, end, LAYER_SPEC_TREE, "spec_name")
                .dictionary(dictionary)
                .confidence(item.confidence.as_str()),
        );
        name_spans.push((start.min(builder.size), end.min(builder.size)));
        if item.kind == spec_tree::ItemKind::Parameter
            && let Some((value_start, value_end)) = value_span(data, item)
        {
            builder.add(
                PRIO_VALUE,
                SpanSpec::new(value_start, value_end, LAYER_SPEC_TREE, "parameter_value")
                    .dictionary(DICT_PARAM_VALUE)
                    .confidence(CONFIDENCE_CANDIDATE),
            );
        }
    }
    // String pools: contiguous runs of framed names (small gaps between
    // them).
    name_spans.shared_sort();
    let mut cluster: Option<(usize, usize)> = None;
    for (start, end) in name_spans {
        cluster = match cluster {
            None => Some((start, end)),
            Some((cluster_start, cluster_end)) => {
                if start.saturating_sub(cluster_end) <= 16 {
                    Some((cluster_start, cluster_end.max(end)))
                } else {
                    add_string_pool(builder, cluster_start, cluster_end);
                    Some((start, end))
                }
            }
        };
    }
    if let Some((start, end)) = cluster {
        add_string_pool(builder, start, end);
    }
}

fn add_string_pool(builder: &mut ClaimBuilder, start: usize, end: usize) {
    if end <= start {
        return;
    }
    builder.add(
        PRIO_STRING_POOL,
        SpanSpec::new(start, end, LAYER_SPEC_TREE, "string_pool")
            .dictionary(DICT_STRING)
            .confidence(CONFIDENCE_CANDIDATE),
    );
}

// ---------------------------------------------------------------------------
// assembly records

/// The winning framed structure pool, with its offsets and item chain.
struct PoolMatch<'a> {
    tokens: usize,
    start: usize,
    end: usize,
    items: Vec<pool::PoolItem<'a>>,
}

fn pool_token(payload: &[u8]) -> bool {
    std::str::from_utf8(payload)
        .map(|text| framing::POOL_TOKENS.contains(&text))
        .unwrap_or(false)
}

/// The framed structure pool the Python twin's `_best_pool_candidate`
/// would pick, with offsets.
///
/// The chain decode is [`pool::walk_chain`] (the shipped G2 law); this
/// scanner only keeps the record offsets the map needs, exactly like
/// the Python twin's map-side walker.
fn best_pool_candidate(data: &[u8]) -> Option<PoolMatch<'_>> {
    let size = data.len();
    let mut best: Option<PoolMatch<'_>> = None;
    let mut budget = size.saturating_mul(framing::MAX_WALKED_ITEMS_FACTOR);
    let mut i = 0usize;
    while i < size.saturating_sub(7) && budget > 0 {
        if data[i] == framing::FRAME_MARK[0]
            && data[i + 1] == framing::FRAME_MARK[1]
            && data[i + 2] == framing::FRAME_TAG_POOL
            && let Some(length_bytes) = data.get(i + 3..i + 7)
        {
            let length = u32::from_le_bytes([
                length_bytes[0],
                length_bytes[1],
                length_bytes[2],
                length_bytes[3],
            ]) as usize;
            for tail_bytes in 0..=2usize {
                if budget == 0 {
                    break;
                }
                let payload_start = i.saturating_add(7).saturating_add(tail_bytes);
                let Some(payload_end) = i.checked_add(1).and_then(|v| v.checked_add(length)) else {
                    continue;
                };
                if payload_end > size || payload_end < payload_start {
                    continue;
                }
                let (items, tiled) =
                    pool::walk_chain_bounded(data, payload_start, payload_end, &mut budget);
                if !tiled || items.is_empty() {
                    continue;
                }
                let tokens = items.iter().filter(|item| pool_token(item.payload)).count();
                if tokens >= 2 {
                    let better = best.as_ref().is_none_or(|current| {
                        (tokens, items.len()) > (current.tokens, current.items.len())
                    });
                    if better {
                        best = Some(PoolMatch {
                            tokens,
                            start: i,
                            end: payload_end,
                            items,
                        });
                    }
                }
            }
            i = i.saturating_add(6);
        }
        i += 1;
    }
    best
}

fn claim_assembly(data: &[u8], builder: &mut ClaimBuilder) {
    claim_transform_records(data, builder);
    claim_position_records(data, builder);
    claim_structure_pool(data, builder);
}

fn claim_transform_records(data: &[u8], builder: &mut ClaimBuilder) {
    let mut offset = 0usize;
    while let Some(slice) = data.get(offset..offset.saturating_add(transforms::RECORD_129B_LEN)) {
        if transforms::is_legacy_129b_claim_record(slice) {
            builder.add(
                PRIO_ASSEMBLY,
                SpanSpec::new(
                    offset,
                    offset.saturating_add(transforms::RECORD_129B_LEN),
                    LAYER_ASSEMBLY,
                    "transform_129b",
                )
                .dictionary(DICT_TRANSFORM)
                .confidence(CONFIDENCE_CONFIRMED),
            );
            offset = offset.saturating_add(transforms::RECORD_129B_LEN);
        } else {
            offset += 1;
        }
    }
}

fn claim_position_records(data: &[u8], builder: &mut ClaimBuilder) {
    for record in transforms::scan_position_matrix_streams(data) {
        let end = record
            .offset
            .checked_add(2)
            .and_then(|value| value.checked_add(record.matrix_body.len()))
            .unwrap_or(data.len());
        builder.add(
            PRIO_ASSEMBLY,
            SpanSpec::new(record.offset, end, LAYER_ASSEMBLY, "position_8d81")
                .dictionary(DICT_POSITION)
                .confidence(CONFIDENCE_CANDIDATE),
        );
    }
}

fn claim_structure_pool(data: &[u8], builder: &mut ClaimBuilder) {
    let Some(pool) = best_pool_candidate(data) else {
        return;
    };
    let children: Vec<ByteSpan> = pool
        .items
        .iter()
        .filter_map(|item| {
            child(
                builder.size,
                SpanSpec::new(
                    item.offset,
                    item.offset.saturating_add(item.total_len),
                    LAYER_ASSEMBLY,
                    "pool_item",
                )
                .dictionary(DICT_POOL_ITEM)
                .confidence(CONFIDENCE_CANDIDATE),
            )
        })
        .collect();
    builder.add(
        PRIO_ASSEMBLY - 1,
        SpanSpec::new(pool.start, pool.end, LAYER_ASSEMBLY, "structure_pool")
            .dictionary(DICT_POOL)
            .confidence(CONFIDENCE_CANDIDATE)
            .children(children),
    );
}

// ---------------------------------------------------------------------------
// tail region and trailer

fn claim_trailer(data: &[u8], builder: &mut ClaimBuilder) {
    let size = data.len();
    let info = trailer::parse_trailer(data);
    let mut trailer_start = size;
    if let Some(info) = &info {
        let start = size - trailer::TRAILER_SIZE;
        trailer_start = start;
        builder.add(
            PRIO_TRAILER,
            SpanSpec::new(start, size, LAYER_TRAILER, "trailer")
                .dictionary(DICT_TRAILER)
                .confidence(CONFIDENCE_CONFIRMED),
        );
        if let Some(registration) = &info.registration {
            let offset = info.registration_offset as usize;
            builder.add(
                PRIO_REGISTRATION,
                SpanSpec::new(
                    offset,
                    offset.saturating_add(41),
                    LAYER_TRAILER,
                    "registration_block",
                )
                .dictionary(DICT_REGISTRATION)
                .confidence(CONFIDENCE_CONFIRMED)
                .label(registration.company.clone()),
            );
        }
    }
    let d8 = outer_dword8(data);
    if header::HEADER_SIZE <= d8 && d8 < trailer_start {
        builder.add(
            PRIO_TAIL,
            SpanSpec::new(d8, trailer_start, LAYER_TAIL, "tail_region")
                .dictionary(DICT_TAIL)
                .confidence(CONFIDENCE_CANDIDATE),
        );
    }
}

// ---------------------------------------------------------------------------
// partition

fn same_identity(left: &ByteSpan, right: &ByteSpan) -> bool {
    left.semantic_layer == right.semantic_layer
        && left.kind == right.kind
        && left.dictionary_id == right.dictionary_id
        && left.confidence == right.confidence
        && left.label == right.label
        && left.children == right.children
}

fn merge(spans: Vec<ByteSpan>) -> Vec<ByteSpan> {
    let mut merged: Vec<ByteSpan> = Vec::with_capacity(spans.len());
    for span in spans {
        if let Some(previous) = merged.last_mut()
            && previous.end == span.start
            && same_identity(previous, &span)
        {
            previous.end = span.end;
        } else {
            merged.push(span);
        }
    }
    merged
}

fn unmapped(start: usize, end: usize) -> ByteSpan {
    ByteSpan {
        start,
        end,
        semantic_layer: LAYER_UNMAPPED,
        kind: "unmapped_gap",
        dictionary_id: None,
        confidence: CONFIDENCE_UNKNOWN,
        label: None,
        children: Vec::new(),
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct HeapKey {
    priority: i32,
    sequence: usize,
}

impl Ord for HeapKey {
    fn cmp(&self, other: &Self) -> Ordering {
        // The highest priority wins; the earliest claim wins a tie.
        // `BinaryHeap` is a max-heap, so this mirrors the Python
        // `heapq` key `(-priority, sequence)` with the sign restored.
        self.priority
            .cmp(&other.priority)
            .then_with(|| other.sequence.cmp(&self.sequence))
    }
}

impl PartialOrd for HeapKey {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

#[derive(Clone)]
struct HeapEntry {
    key: HeapKey,
    end: usize,
    span: ByteSpan,
}

impl PartialEq for HeapEntry {
    fn eq(&self, other: &Self) -> bool {
        self.key == other.key
    }
}

impl Eq for HeapEntry {}

impl Ord for HeapEntry {
    fn cmp(&self, other: &Self) -> Ordering {
        self.key.cmp(&other.key)
    }
}

impl PartialOrd for HeapEntry {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

/// Assign every byte interval to the highest-priority covering claim.
fn partition(size: usize, mut claims: Vec<Claim>) -> Vec<ByteSpan> {
    if size == 0 {
        return Vec::new();
    }
    let mut points: BTreeSet<usize> = BTreeSet::new();
    points.insert(0);
    points.insert(size);
    for claim in &claims {
        points.insert(claim.span.start);
        points.insert(claim.span.end);
    }
    let ordered_points: Vec<usize> = points.into_iter().collect();
    claims.shared_sort_by(|left, right| {
        left.span
            .start
            .cmp(&right.span.start)
            .then_with(|| right.priority.cmp(&left.priority))
            .then_with(|| left.sequence.cmp(&right.sequence))
    });
    let mut heap: BinaryHeap<HeapEntry> = BinaryHeap::new();
    let mut index = 0usize;
    let mut spans: Vec<ByteSpan> = Vec::with_capacity(ordered_points.len());
    for window in ordered_points.windows(2) {
        let lo = window[0];
        let hi = window[1];
        while index < claims.len() && claims[index].span.start <= lo {
            let claim = &claims[index];
            heap.push(HeapEntry {
                key: HeapKey {
                    priority: claim.priority,
                    sequence: claim.sequence,
                },
                end: claim.span.end,
                span: claim.span.clone(),
            });
            index += 1;
        }
        while heap.peek().is_some_and(|entry| entry.end <= lo) {
            heap.pop();
        }
        if hi <= lo {
            continue;
        }
        match heap.peek() {
            Some(winner) => spans.push(ByteSpan {
                start: lo,
                end: hi,
                semantic_layer: winner.span.semantic_layer,
                kind: winner.span.kind,
                dictionary_id: winner.span.dictionary_id,
                confidence: winner.span.confidence,
                label: winner.span.label.clone(),
                children: winner.span.children.clone(),
            }),
            None => spans.push(unmapped(lo, hi)),
        }
    }
    merge(spans)
}

// ---------------------------------------------------------------------------
// public entry point

/// Partition `data` into an exact, labelled semantic byte map.
///
/// Total on any bytes: a decoder that cannot validate a structure simply
/// contributes no claim, and the uncovered bytes stay [`LAYER_UNMAPPED`].
/// Never mutates the input and never panics.
pub fn map_document_bytes(data: &[u8]) -> DocumentByteMap {
    let size = data.len();
    let mut builder = ClaimBuilder::new(size);
    claim_header(data, &mut builder);
    claim_containers(data, &mut builder);
    claim_storage(data, &mut builder);
    claim_assembly(data, &mut builder);
    claim_spec_tree(data, &mut builder);
    claim_trailer(data, &mut builder);
    DocumentByteMap {
        size,
        spans: partition(size, builder.claims),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn assert_exact(map: &DocumentByteMap) {
        assert!(map.is_exact(), "the partition is not exact");
        assert_eq!(map.covered(), map.size);
        if map.size > 0 {
            assert_eq!(map.spans.first().map(|span| span.start), Some(0));
            assert_eq!(map.spans.last().map(|span| span.end), Some(map.size));
        }
    }

    #[test]
    fn empty_buffer_maps_to_an_empty_partition() {
        let map = map_document_bytes(b"");
        assert_exact(&map);
        assert!(map.is_empty());
        assert!(map.summary().by_layer.is_empty());
        assert_eq!(map.summary().coverage, 0.0);
    }

    #[test]
    fn short_buffer_is_an_unknown_truncated_header() {
        let map = map_document_bytes(&[0u8; 31]);
        assert_exact(&map);
        assert_eq!(map.len(), 1);
        assert_eq!(map.spans[0].semantic_layer, LAYER_HEADER);
        assert_eq!(map.spans[0].kind, "truncated_header");
        assert_eq!(map.spans[0].confidence, CONFIDENCE_UNKNOWN);
        assert_eq!(map.spans[0].dictionary_id, Some(DICT_HEADER));
    }

    #[test]
    fn garbage_is_explicitly_unmapped() {
        let map = map_document_bytes(&[0u8; 500]);
        assert_exact(&map);
        assert_eq!(map.spans[0].semantic_layer, LAYER_HEADER);
        assert!(map.spans.len() > 1);
        assert!(map.spans.iter().all(
            |span| span.semantic_layer == LAYER_UNMAPPED || span.semantic_layer == LAYER_HEADER
        ));
        assert_eq!(map.summary().unmapped_bytes, 500 - 32);
    }

    #[test]
    fn sealed_trailer_closes_the_partition() {
        let mut data = vec![0u8; 100];
        data.extend_from_slice(&[0u8; 28]);
        data.extend_from_slice(b"CB__END\x00");
        let map = map_document_bytes(&data);
        assert_exact(&map);
        let last = map.spans.last().expect("a trailer span");
        assert_eq!(last.semantic_layer, LAYER_TRAILER);
        assert_eq!(last.kind, "trailer");
        assert_eq!(last.end, data.len());
    }

    #[test]
    fn partition_is_deterministic() {
        let data: Vec<u8> = (0..=255u8).cycle().take(4096).collect();
        assert_eq!(map_document_bytes(&data), map_document_bytes(&data));
    }

    #[test]
    fn seeded_random_buffers_never_panic_and_stay_exact() {
        let mut state = 20261207u64;
        let mut next = |bound: u64| {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (state >> 33) % bound
        };
        for _ in 0..200 {
            let size = next(512) as usize;
            let data: Vec<u8> = (0..size).map(|_| next(256) as u8).collect();
            let map = map_document_bytes(&data);
            assert_exact(&map);
        }
    }

    #[test]
    fn confidence_rank_matches_the_vocabulary() {
        assert_eq!(confidence_rank(CONFIDENCE_CONFIRMED), 4);
        assert_eq!(confidence_rank(CONFIDENCE_CANDIDATE), 3);
        assert_eq!(confidence_rank(CONFIDENCE_INFERENCE), 2);
        assert_eq!(confidence_rank(CONFIDENCE_NEGATIVE), 1);
        assert_eq!(confidence_rank(CONFIDENCE_UNKNOWN), 0);
        assert_eq!(confidence_rank("other"), 0);
    }

    #[test]
    fn byte_span_document_has_the_python_shape() {
        let span = ByteSpan {
            start: 1,
            end: 4,
            semantic_layer: LAYER_HEADER,
            kind: "outer_header",
            dictionary_id: Some(DICT_HEADER),
            confidence: CONFIDENCE_CONFIRMED,
            label: None,
            children: vec![ByteSpan {
                start: 2,
                end: 3,
                semantic_layer: LAYER_GEOMETRY,
                kind: "store_body",
                dictionary_id: Some(DICT_NESTED_STORE),
                confidence: CONFIDENCE_CANDIDATE,
                label: None,
                children: Vec::new(),
            }],
        };
        let document = span.to_dict();
        assert_eq!(document["length"], 3);
        assert_eq!(document["children"][0]["length"], 1);
        assert!(span.to_dict_with_children(false).get("children").is_none());
        let summary = map_document_bytes(&[0u8; 64]).summary();
        assert_eq!(summary.spans, map_document_bytes(&[0u8; 64]).len());
    }

    #[test]
    fn best_pool_candidate_handles_repeated_overlapping_headers() {
        let k = 80usize;
        let m = 16_000usize;
        let tail = b"\x0bASMPRODUCT\x07PRDREP";
        let total_len = k * 254 + m + tail.len();
        let mut data = Vec::with_capacity(total_len);
        for j in 0..k {
            let h = 254 * j;
            let ln = (total_len - h - 1) as u32;
            data.extend_from_slice(&framing::FRAME_MARK);
            data.push(framing::FRAME_TAG_POOL);
            data.extend_from_slice(&ln.to_le_bytes());
            data.resize(h + 254, 0x01);
        }
        data.resize(k * 254 + m, 0x01);
        data.extend_from_slice(tail);

        let pool = best_pool_candidate(&data).expect("winning pool");
        assert_eq!(pool.start, 0);
        assert_eq!(pool.end, total_len);
        assert_eq!(pool.tokens, 2);
    }
}
