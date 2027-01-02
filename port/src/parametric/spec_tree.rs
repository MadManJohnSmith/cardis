//! Typed decoder for the CATIA specification tree's parametric records.
//!
//! The decoder implements exactly the measured laws of
//! `docs/evidence/2026-12-06-spec-tree-forensics.md` (dyn-14) and nothing
//! beyond them — the same laws as the Python reference twin
//! (`src/catpart/parametric/spec_tree.py`, dyn-19), restated here:
//!
//! - **framing (confirmed, F-01)**: a name is a maximal run of
//!   `[A-Za-z0-9_.-]` whose immediately preceding byte is `len(run) + 1`
//!   (4..40). Feature names and parameter names obey the same law;
//! - **widened framing (candidate, F-03, dyn-42)**: the same length-byte law
//!   also frames maximal runs of the identifier charset plus space,
//!   parentheses and UTF-8 bytes, when the run is printable UTF-8, keeps at
//!   least four identifier bytes, and is adjacent to another framed item (or
//!   `fe`-marked). The old frames are never removed or changed: the widened
//!   law only adds names the identifier charset cannot see;
//! - **parameter marker (confirmed, F-02)**: a parameter-name item carries
//!   `fe` two bytes before the name;
//! - **value (confirmed within the candidate family, V-01)**: the first
//!   `e6` tag after the name, before the next framed name and inside a
//!   32-byte window, whose 8-byte payload is a finite little-endian float64
//!   in the model envelope `1e-9 < |v| < 1e7`;
//! - **record skeleton (candidate, V-02)**: the bytes between the name and
//!   the `e6` tag are a candidate record layout (the dominant family is
//!   `80 <u16> <enum> 00 e8 <u8> 07 01`); it is reported only through the
//!   `tag`/`confidence` labels, never as a decoded field;
//! - **negatives**: no unit is emitted (V-06) and no parent/child link is
//!   emitted (L-02) -- the id tokens group attributes into semantic
//!   families, they are not instance pointers (note 5.5).
//!
//! The decoder never panics: malformed, truncated or random input simply
//! yields fewer (or no) items. Ordering is deterministic (by offset, the
//! byte order of the framed names).
//!
//! The JSON document [`SpecTree::to_document`] emits is the committed
//! schema `src/catpart/schema/spec-tree-v1.json` (schema v1); the Rust types
//! below are its serde mirror (field declaration order = the Python dict
//! construction order, the port's convention).

use crate::sort::SharedSort;
use serde::{Deserialize, Serialize};

/// The name charset of the framing law (identifiers only: feature types,
/// parameter names, attribute names, class names). The length bound is
/// 4..40, so a length byte is never itself a name character.
pub const NAME_CHARS: &[u8] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-";

/// The widened charset (dyn-42, F-03): the identifier charset plus the
/// measured name characters outside it -- space, parentheses and the UTF-8
/// bytes. It is only ever used in addition to [`NAME_CHARS`]: the widened
/// pass admits a run containing at least one of these bytes, never replaces
/// an identifier frame (the union law). `-` moves to the end so the class
/// has no accidental range.
pub const EXTRA_NAME_CHARS: &[u8] = b" ()\x80\x81\x82\x83\x84\x85\x86\x87\x88\x89\x8a\x8b\x8c\x8d\x8e\x8f\x90\x91\x92\x93\x94\x95\x96\x97\x98\x99\x9a\x9b\x9c\x9d\x9e\x9f\xa0\xa1\xa2\xa3\xa4\xa5\xa6\xa7\xa8\xa9\xaa\xab\xac\xad\xae\xaf\xb0\xb1\xb2\xb3\xb4\xb5\xb6\xb7\xb8\xb9\xba\xbb\xbc\xbd\xbe\xbf\xc0\xc1\xc2\xc3\xc4\xc5\xc6\xc7\xc8\xc9\xca\xcb\xcc\xcd\xce\xcf\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd7\xd8\xd9\xda\xdb\xdc\xdd\xde\xdf\xe0\xe1\xe2\xe3\xe4\xe5\xe6\xe7\xe8\xe9\xea\xeb\xec\xed\xee\xef\xf0\xf1\xf2\xf3\xf4\xf5\xf6\xf7\xf8\xf9\xfa\xfb\xfc\xfd\xfe\xff";

/// A widened name keeps at least this many identifier bytes: a run made of
/// binary float payload cannot be mistaken for a name by its high bytes.
pub const EXTENDED_MIN_IDENTIFIER: usize = 4;

/// Length bytes in `MIN_LEN..=MAX_LEN` that also belong to the widened
/// charset (`0x20` = space / 31-byte name, `0x28` = `(` / 39-byte name)
/// and can be absorbed into an extended run.
const EXTENDED_LENGTH_BYTES: [u8; 2] = [0x20, 0x28];

/// The shortest accepted name (the length byte counts the name plus one).
pub const MIN_LEN: usize = 4;

/// The longest accepted name.
pub const MAX_LEN: usize = 40;

/// The reference regex's per-match run cap (`[chars]{2,64}`): a longer run
/// is matched in chunks, and a resumed chunk never satisfies the
/// preceding-length-byte law (its predecessor is a name byte).
const NAME_RUN_MAX: usize = 64;

/// The measured feature-type vocabulary (dyn-14 and the w4 feature-tree
/// measurement). The same list ships in `catpart.geometry.display`; it is
/// duplicated here so the parametric package stays independent of the
/// geometry decoders (the Python twin's own comment).
pub const FEATURE_TYPES: &[&str] = &[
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

/// The only measured value tag and its plausibility envelope.
pub const VALUE_TAG: u8 = 0xE6;
/// The value tag as the schema's two-hex-digit text (`tag` field).
pub const VALUE_TAG_HEX: &str = "e6";
/// The value search window, in bytes after the name.
pub const VALUE_WINDOW: usize = 32;
/// The model envelope floor (`1e-9 < |v|`).
pub const VALUE_FLOOR: f64 = 1e-9;
/// The model envelope ceiling (`|v| < 1e7`).
pub const VALUE_CEIL: f64 = 1e7;

/// The `fe` byte that marks a parameter-name item (F-02).
pub const PARAM_MARKER: u8 = 0xFE;

/// Version of the JSON document [`SpecTree::to_document`] emits (the
/// committed schema is `src/catpart/schema/spec-tree-v1.json`).
pub const SCHEMA_VERSION: u32 = 1;

/// The item kinds (schema v1 enum: `feature`, `parameter`, `unknown`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum ItemKind {
    /// A name matching the measured feature vocabulary.
    Feature,
    /// An `fe`-marked name with a decoded `e6` little-endian float64.
    Parameter,
    /// Every other framed name (attribute and class names included).
    Unknown,
}

impl ItemKind {
    /// The schema text of the kind.
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Feature => "feature",
            Self::Parameter => "parameter",
            Self::Unknown => "unknown",
        }
    }
}

/// The dyn-14 confidence vocabulary (schema v1 enum): `confirmed` = a
/// byte-measured law at >= 0.98 or a hard invariant; `candidate` = measured
/// below the bar or a plausible decode.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Confidence {
    /// A byte-measured law at >= 0.98 or a hard invariant.
    Confirmed,
    /// Measured below the bar, or a plausible decode.
    Candidate,
}

impl Confidence {
    /// The schema text of the confidence label.
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Confirmed => "confirmed",
            Self::Candidate => "candidate",
        }
    }
}

/// The dyn-14 name family: what a framed run is, before parameter-ness is
/// decided by the value site that follows it.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum NameFamily {
    /// A measured feature-type name (instance suffix allowed).
    Feature,
    /// An attribute name (leading underscore).
    Attribute,
    /// A class name (capitalized alphanumeric identifier).
    Class,
    /// Any other framed name.
    Other,
}

/// One framed name and what the measured laws say about it.
///
/// `tag` is the value tag that carried `value` (`"e6"`) or `None`; `value`
/// is the decoded little-endian float64 for a parameter item and `None`
/// otherwise (the name is always kept). `confidence` is the dyn-14 label
/// for the item's strongest claim.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SpecTreeItem {
    /// The framed name (ASCII by the charset law).
    pub name: String,
    /// The item kind.
    pub kind: ItemKind,
    /// The value tag that carried `value` (`"e6"`), else `None`.
    pub tag: Option<String>,
    /// The little-endian float64 of a parameter item, else `None`.
    pub value: Option<f64>,
    /// Offset of the first name byte (the length byte is at `offset - 1`).
    pub offset: usize,
    /// The dyn-14 confidence label.
    pub confidence: Confidence,
}

/// The ordered spec-tree items of one part (byte order, by offset).
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct SpecTree {
    /// The framed names, in byte order.
    pub items: Vec<SpecTreeItem>,
}

impl SpecTree {
    /// The number of items.
    pub fn len(&self) -> usize {
        self.items.len()
    }

    /// Whether the scan established no item at all.
    pub fn is_empty(&self) -> bool {
        self.items.is_empty()
    }

    /// The items in byte order (the reference's `__iter__`).
    pub fn iter(&self) -> std::slice::Iter<'_, SpecTreeItem> {
        self.items.iter()
    }

    /// The decoded parameter items (the `(name, value)` sites).
    pub fn parameters(&self) -> impl Iterator<Item = &SpecTreeItem> + '_ {
        self.items
            .iter()
            .filter(|item| item.kind == ItemKind::Parameter)
    }

    /// The schema-v1 document (`{"schema_version": 1, "items": [...]}`).
    pub fn to_document(&self) -> SpecTreeDocument {
        SpecTreeDocument {
            schema_version: SCHEMA_VERSION,
            items: self.items.clone(),
        }
    }
}

impl<'a> IntoIterator for &'a SpecTree {
    type Item = &'a SpecTreeItem;
    type IntoIter = std::slice::Iter<'a, SpecTreeItem>;

    fn into_iter(self) -> Self::IntoIter {
        self.items.iter()
    }
}

/// The schema-v1 JSON document of one scan
/// (`src/catpart/schema/spec-tree-v1.json`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct SpecTreeDocument {
    /// Schema version (always [`SCHEMA_VERSION`]).
    pub schema_version: u32,
    /// The framed names, in byte order.
    pub items: Vec<SpecTreeItem>,
}

/// Whether `byte` belongs to the framing charset `[A-Za-z0-9_.-]`.
#[inline]
pub fn is_name_byte(byte: u8) -> bool {
    NAME_CHARS.contains(&byte)
}

/// Whether `byte` belongs to the widened charset ([`EXTRA_NAME_CHARS`]).
#[inline]
pub fn is_extra_name_byte(byte: u8) -> bool {
    EXTRA_NAME_CHARS.contains(&byte)
}

/// Iterator over the framed names of a buffer: `(offset, length_byte,
/// name_bytes)`, `offset` being the first name byte.
///
/// The law is the dyn-14 one: a length byte `L` (4..40) followed by exactly
/// `L - 1` name-charset bytes, the run being maximal in the charset. The
/// reference regex caps a match at 64 bytes and resumes after it; the
/// iterator mirrors that chunking exactly (a resumed chunk's predecessor is
/// a name byte, so it never satisfies the law).
#[derive(Debug, Clone)]
pub struct FramedNames<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> FramedNames<'a> {
    /// A scan of the whole buffer (the reference's default `lo`/`hi`).
    pub fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0 }
    }
}

impl<'a> Iterator for FramedNames<'a> {
    type Item = (usize, usize, &'a [u8]);

    fn next(&mut self) -> Option<Self::Item> {
        while self.pos < self.data.len() {
            if !is_name_byte(self.data[self.pos]) {
                self.pos += 1;
                continue;
            }
            let start = self.pos;
            let mut run_end = start;
            // stop at one chunk: measuring the whole run each time is quadratic
            while run_end < self.data.len()
                && run_end - start < NAME_RUN_MAX
                && is_name_byte(self.data[run_end])
            {
                run_end += 1;
            }
            let chunk = run_end - start;
            self.pos = start + chunk;
            if chunk < 2 {
                continue;
            }
            let length = chunk + 1;
            if !(MIN_LEN..=MAX_LEN).contains(&length) {
                continue;
            }
            if start < 1 || usize::from(self.data[start - 1]) != length {
                continue;
            }
            return Some((start, length, &self.data[start..start + chunk]));
        }
        None
    }
}

/// The framed names of `data` (see [`FramedNames`]).
pub fn framed_names(data: &[u8]) -> FramedNames<'_> {
    FramedNames::new(data)
}

/// Iterator over the maximal runs of the widened charset, chunked exactly
/// like the reference regex (`{2,64}`).
#[derive(Debug, Clone)]
pub struct ExtendedRuns<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> ExtendedRuns<'a> {
    /// A scan of the whole buffer.
    pub fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0 }
    }
}

impl<'a> Iterator for ExtendedRuns<'a> {
    type Item = (usize, usize);

    fn next(&mut self) -> Option<Self::Item> {
        while self.pos < self.data.len() {
            if !is_extended_name_byte(self.data[self.pos]) {
                self.pos += 1;
                continue;
            }
            let start = self.pos;
            let mut run_end = start;
            // stop at one chunk: measuring the whole run each time is quadratic
            while run_end < self.data.len()
                && run_end - start < NAME_RUN_MAX
                && is_extended_name_byte(self.data[run_end])
            {
                run_end += 1;
            }
            let chunk = run_end - start;
            self.pos = start + chunk;
            if chunk < 2 {
                continue;
            }
            return Some((start, chunk));
        }
        None
    }
}

/// Whether `byte` belongs to the widened run charset (identifier or extra).
#[inline]
fn is_extended_name_byte(byte: u8) -> bool {
    is_name_byte(byte) || is_extra_name_byte(byte)
}

/// The text of a widened name, or `None` when it is not a name.
///
/// A widened name is printable UTF-8 with no leading or trailing space:
/// ASCII characters may be any graphic character, non-ASCII ones must be
/// alphanumeric (the measured name characters: letters such as `é`, `ñ`,
/// `ï` and CJK words; symbol bytes are binary noise). Parentheses, when
/// present, must balance: a bracketed name is well formed, a binary
/// pattern that happens to repeat `X(` is not.
pub fn name_text(run: &[u8]) -> Option<String> {
    let text = std::str::from_utf8(run).ok()?;
    if text.is_empty() || text.starts_with(' ') || text.ends_with(' ') {
        return None;
    }
    let mut depth: i32 = 0;
    for char in text.chars() {
        if char == ' ' {
            continue;
        }
        if char.is_ascii() {
            if !char.is_ascii_graphic() {
                return None;
            }
            if char == '(' {
                depth += 1;
            } else if char == ')' {
                depth -= 1;
                if depth < 0 {
                    return None;
                }
            }
        } else if !char.is_alphanumeric() {
            return None;
        }
    }
    if depth != 0 {
        return None;
    }
    Some(text.to_string())
}

/// Whether a length-framed name-ish item starts at `start` before `end`.
///
/// The neighbour test is looser than the framing law itself (two identifier
/// bytes suffice): it only establishes that `start` looks like another item
/// of the same name table, not that the neighbour would be admitted.
pub fn plausible_item_at(data: &[u8], start: usize, end: usize) -> bool {
    if start < 1 || start >= end || start > data.len() {
        return false;
    }
    let length = usize::from(data[start]);
    if !(MIN_LEN..=MAX_LEN).contains(&length) || start + length > end {
        return false;
    }
    let run = &data[start + 1..start + length];
    if name_text(run).is_none() {
        return false;
    }
    run.iter().filter(|&&byte| is_name_byte(byte)).count() >= 2
}

/// Why a widened name belongs to a name table: `next`, `prev` or `fe`.
///
/// Names are stored in chains of adjacent length-framed items (the name
/// table), or interleaved with their record; a widened name is admitted
/// only when one of those contexts holds: the next item starts right after
/// it, the previous item ends right before its length byte, or it is the
/// `fe`-marked parameter name (F-02).
pub fn chain_neighbour(
    data: &[u8],
    start: usize,
    length: usize,
    lo: usize,
    hi: usize,
) -> Option<&'static str> {
    if plausible_item_at(data, start + length - 1, hi) {
        return Some("next");
    }
    if start >= 2 && data[start - 2] == PARAM_MARKER {
        return Some("fe");
    }
    let anchor = start - 1;
    for total in MIN_LEN..=MAX_LEN {
        let Some(previous) = anchor.checked_sub(total) else {
            break;
        };
        if previous < lo {
            break;
        }
        if usize::from(data[previous]) == total && plausible_item_at(data, previous, anchor) {
            return Some("prev");
        }
    }
    None
}

/// The widened names of `data`: `(offset, length_byte, name_bytes, text)`.
///
/// `old` is the [`framed_names`] list of the same buffer: the widened law
/// only adds names, so a candidate overlapping an identifier frame is
/// skipped (that name is already decoded, bit-identically). A candidate
/// must contain a byte outside the identifier charset, satisfy the same
/// length-byte law, be a printable UTF-8 name with at least
/// [`EXTENDED_MIN_IDENTIFIER`] identifier bytes, end at a non-identifier
/// byte (never a prefix of a longer identifier run) and have a name-table
/// neighbour ([`chain_neighbour`]).
pub fn extended_names<'a>(
    data: &'a [u8],
    old: &[(usize, usize, &'a [u8])],
    lo: usize,
    hi: usize,
) -> Vec<(usize, usize, &'a [u8], String)> {
    let hi = hi.min(data.len());
    if lo >= hi {
        return Vec::new();
    }
    let spans: Vec<(usize, usize)> = old
        .iter()
        .map(|&(offset, length, _)| (offset, offset + length - 1))
        .collect();
    let starts: Vec<usize> = spans.iter().map(|span| span.0).collect();
    let mut out = Vec::new();
    let mut last_end = lo;
    for (rel_start, chunk) in ExtendedRuns::new(&data[lo..hi]) {
        if chunk < EXTENDED_MIN_IDENTIFIER + 1 {
            continue;
        }
        let m_start = lo + rel_start;
        let m_end = m_start + chunk;
        let mut anchors = Vec::new();
        if let Some(prev) = m_start.checked_sub(1) {
            anchors.push(prev);
        }
        for (offset, &byte) in data[m_start..m_end].iter().enumerate() {
            if EXTENDED_LENGTH_BYTES.contains(&byte) {
                anchors.push(m_start + offset);
            }
        }
        for anchor in anchors {
            if anchor < lo || anchor < last_end {
                continue;
            }
            let length = usize::from(data[anchor]);
            if !(MIN_LEN..=MAX_LEN).contains(&length) {
                continue;
            }
            let run_end = anchor + length;
            if run_end > hi {
                continue;
            }
            if run_end > m_end
                && !data[m_end..run_end]
                    .iter()
                    .all(|&byte| is_extended_name_byte(byte))
            {
                continue;
            }
            let start = anchor + 1;
            let run = &data[start..run_end];
            if !run.iter().any(|&byte| is_extra_name_byte(byte)) {
                continue;
            }
            let index = starts.partition_point(|&value| value <= start);
            if index >= 1 && spans[index - 1].1 > start {
                continue;
            }
            if index < spans.len() && spans[index].0 < run_end {
                continue;
            }
            if run.iter().filter(|&&byte| is_name_byte(byte)).count() < EXTENDED_MIN_IDENTIFIER {
                continue;
            }
            if run_end < hi && is_name_byte(data[run_end]) {
                continue;
            }
            let Some(text) = name_text(run) else {
                continue;
            };
            if chain_neighbour(data, start, length, lo, hi).is_none() {
                continue;
            }
            last_end = run_end;
            out.push((start, length, run, text));
        }
    }
    out
}

/// The measured feature type of `run`, or `None` (an instance suffix is
/// allowed: `Sketch`, `Sketch.1`, `Pad12`).
pub fn feature_type(run: &[u8]) -> Option<&'static str> {
    let text = std::str::from_utf8(run).ok()?;
    for &feature in FEATURE_TYPES {
        let Some(rest) = text.strip_prefix(feature) else {
            continue;
        };
        if rest.is_empty() {
            return Some(feature);
        }
        let digits = rest.strip_prefix('.').unwrap_or(rest);
        if !digits.is_empty() && digits.bytes().all(|byte| byte.is_ascii_digit()) {
            return Some(feature);
        }
    }
    None
}

/// The dyn-14 name family of `run` (see [`NameFamily`]).
///
/// Parameter-ness is not a property of the text alone (it is the value site
/// that follows), so it is decided by [`scan_spec_tree`].
pub fn name_family(run: &[u8]) -> NameFamily {
    if feature_type(run).is_some() {
        return NameFamily::Feature;
    }
    if run.first() == Some(&b'_') {
        return NameFamily::Attribute;
    }
    let text = std::str::from_utf8(run).unwrap_or("");
    let mut bytes = text.bytes();
    if let Some(first) = bytes.next()
        && first.is_ascii_uppercase()
        && bytes.all(|byte| byte.is_ascii_alphanumeric())
    {
        return NameFamily::Class;
    }
    NameFamily::Other
}

/// Whether `value` is inside the measured model envelope
/// (`1e-9 < |v| < 1e7`, finite).
pub fn plausible(value: f64) -> bool {
    value.is_finite() && VALUE_FLOOR < value.abs() && value.abs() < VALUE_CEIL
}

/// The first plausible `e6 <f64le>` value in `[start, limit)`.
///
/// The search is bounded by the 32-byte window and never crosses `limit`
/// (the next framed name): a value belongs to the nearest preceding name
/// only when no other name intervenes. Returns `(tag_offset, value)` or
/// `None`. The float64 is little-endian only: the big-endian control is the
/// measured plausibility separator.
///
/// Like the reference's slice, the 8-byte payload may extend past `limit`
/// (it is bounded by the buffer, not by the window): only the tag's offset
/// is inside the window.
pub fn find_value(data: &[u8], start: usize, limit: Option<usize>) -> Option<(usize, f64)> {
    let mut end = data.len().min(start.saturating_add(VALUE_WINDOW));
    if let Some(limit) = limit {
        end = end.min(limit);
    }
    if start >= end {
        return None;
    }
    let mut pos = start;
    while pos < end {
        let rel = data[pos..end].iter().position(|&byte| byte == VALUE_TAG)?;
        let tag_offset = pos + rel;
        if tag_offset + 9 <= data.len() {
            let mut payload = [0u8; 8];
            payload.copy_from_slice(&data[tag_offset + 1..tag_offset + 9]);
            let value = f64::from_le_bytes(payload);
            if plausible(value) {
                return Some((tag_offset, value));
            }
        }
        pos = tag_offset + 1;
    }
    None
}

/// One typed item for a framed name (the measured laws, verbatim).
fn item(data: &[u8], offset: usize, run: &[u8], name: String, next_offset: usize) -> SpecTreeItem {
    match name_family(run) {
        NameFamily::Feature => SpecTreeItem {
            name,
            kind: ItemKind::Feature,
            tag: None,
            value: None,
            offset,
            confidence: Confidence::Confirmed,
        },
        NameFamily::Attribute => SpecTreeItem {
            name,
            kind: ItemKind::Unknown,
            tag: None,
            value: None,
            offset,
            confidence: Confidence::Candidate,
        },
        NameFamily::Class | NameFamily::Other => {
            // A parameter-name item: the fe-tagged identifier the writer
            // frames before a value record (the dyn-14 condition, verbatim).
            let site = if offset >= 2
                && data[offset - 2] == PARAM_MARKER
                && run.len() >= 4
                && run[0].is_ascii_alphabetic()
            {
                find_value(data, offset + run.len(), Some(next_offset))
            } else {
                None
            };
            match site {
                Some((_tag_offset, value)) => SpecTreeItem {
                    name,
                    kind: ItemKind::Parameter,
                    tag: Some(VALUE_TAG_HEX.to_string()),
                    value: Some(value),
                    offset,
                    confidence: Confidence::Candidate,
                },
                None => SpecTreeItem {
                    name,
                    kind: ItemKind::Unknown,
                    tag: None,
                    value: None,
                    offset,
                    confidence: Confidence::Candidate,
                },
            }
        }
    }
}

/// Decode one part's specification tree into ordered typed items.
///
/// Every framed name yields one item:
///
/// - `feature` (`confirmed`): a name matching the measured feature
///   vocabulary (`Sketch`, `Pad1`, `Sketch.1` ...);
/// - `parameter` (`candidate`): an `fe`-marked name followed by a plausible
///   `e6` little-endian float64 before the next name; the value and tag are
///   carried on the item;
/// - `unknown` (`candidate`): every other framed name, kept with a `None`
///   value -- attribute and class names included.
///
/// The identifier frames are decoded exactly as before the widened law
/// existed (their items keep their offsets, names, kinds and values); the
/// widened law only appends names the identifier charset cannot see.
///
/// Never panics: on malformed input the scan returns the items it could
/// establish (possibly none).
pub fn scan_spec_tree(data: &[u8]) -> SpecTree {
    let names: Vec<(usize, usize, &[u8])> = framed_names(data).collect();
    let mut items: Vec<SpecTreeItem> = names
        .iter()
        .enumerate()
        .map(|(index, &(offset, _length, run))| {
            let next_offset = names.get(index + 1).map_or(data.len(), |next| next.0);
            item(
                data,
                offset,
                run,
                String::from_utf8_lossy(run).into_owned(),
                next_offset,
            )
        })
        .collect();
    let extended = extended_names(data, &names, 0, data.len());
    if !extended.is_empty() {
        let mut starts: Vec<usize> = names.iter().map(|frame| frame.0).collect();
        starts.extend(extended.iter().map(|frame| frame.0));
        starts.shared_sort();
        for (offset, _length, run, text) in extended {
            let position = starts.partition_point(|&value| value <= offset);
            let next_offset = starts.get(position).copied().unwrap_or(data.len());
            items.push(item(data, offset, run, text, next_offset));
        }
        items.shared_sort_by_key(|entry| entry.offset);
    }
    SpecTree { items }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The dominant measured prefix (dyn-14 V-02):
    /// `80 <u16> <enum> 00 e8 <u8> 07 01` (`80000000e8c00701`).
    const SKELETON: [u8; 8] = [0x80, 0x00, 0x00, 0x00, 0xe8, 0xc0, 0x07, 0x01];

    #[test]
    fn a_long_run_of_name_bytes_is_scanned_in_linear_time() {
        let data = vec![b'a'; 2 << 20];
        let started = std::time::Instant::now();
        assert!(scan_spec_tree(&data).items.is_empty());
        // quadratic scanning needs minutes here, linear milliseconds
        assert!(started.elapsed().as_secs() < 20);
    }

    fn framed(name: &str) -> Vec<u8> {
        let raw = name.as_bytes();
        let mut out = vec![raw.len() as u8 + 1];
        out.extend_from_slice(raw);
        out
    }

    fn value_record(value: f64, prefix: &[u8]) -> Vec<u8> {
        let mut out = prefix.to_vec();
        out.push(VALUE_TAG);
        out.extend_from_slice(&value.to_le_bytes());
        out
    }

    fn parameter(name: &str, value: f64, prefix: &[u8]) -> Vec<u8> {
        let mut out = vec![PARAM_MARKER];
        out.extend_from_slice(&framed(name));
        out.extend_from_slice(&value_record(value, prefix));
        out
    }

    #[test]
    fn feature_item_is_confirmed() {
        let tree = scan_spec_tree(b"\x00\x07Sketch");
        assert_eq!(tree.len(), 1);
        let item = &tree.items[0];
        assert_eq!(item.name, "Sketch");
        assert_eq!(item.kind, ItemKind::Feature);
        assert!(item.value.is_none() && item.tag.is_none());
        assert_eq!(item.offset, 2);
        assert_eq!(item.confidence, Confidence::Confirmed);
    }

    #[test]
    fn feature_instance_suffix() {
        let tree = scan_spec_tree(b"\x09Sketch.1");
        let seen: Vec<_> = tree
            .iter()
            .map(|item| (item.name.as_str(), item.kind))
            .collect();
        assert_eq!(seen, vec![("Sketch.1", ItemKind::Feature)]);
    }

    #[test]
    fn unknown_name_keeps_name_with_null_value() {
        let tree = scan_spec_tree(b"\x09Geometry");
        let item = &tree.items[0];
        assert_eq!(item.name, "Geometry");
        assert_eq!(item.kind, ItemKind::Unknown);
        assert!(item.value.is_none());
        assert_eq!(item.confidence, Confidence::Candidate);
    }

    #[test]
    fn attribute_name_is_unknown() {
        let tree = scan_spec_tree(&framed("_RepresentedBy"));
        let item = &tree.items[0];
        assert_eq!(item.kind, ItemKind::Unknown);
        assert_eq!(item.name, "_RepresentedBy");
    }

    #[test]
    fn parameter_value_decoded_little_endian() {
        let tree = scan_spec_tree(&parameter("EdgeFillet_Radius", 2.5, &SKELETON));
        let item = &tree.items[0];
        assert_eq!(item.name, "EdgeFillet_Radius");
        assert_eq!(item.kind, ItemKind::Parameter);
        assert_eq!(item.tag.as_deref(), Some("e6"));
        assert_eq!(item.value, Some(2.5));
        assert_eq!(item.offset, 2);
        assert_eq!(item.confidence, Confidence::Candidate);
    }

    #[test]
    fn parameter_kept_for_each_skeleton_family() {
        for prefix in [
            SKELETON.to_vec(),
            vec![0x81, 0xe9, 0x01, 0x00, 0x02, 0x00, 0x04, 0x01],
        ] {
            let tree = scan_spec_tree(&parameter("Hole_Depth", 7.0, &prefix));
            assert_eq!(tree.items[0].kind, ItemKind::Parameter);
            assert_eq!(tree.items[0].value, Some(7.0));
        }
    }

    #[test]
    fn implausible_value_keeps_name() {
        for value in [0.0, 1e30, -1e-12] {
            let tree = scan_spec_tree(&parameter("Hole_Depth", value, &SKELETON));
            let item = &tree.items[0];
            assert_eq!(item.kind, ItemKind::Unknown);
            assert_eq!(item.name, "Hole_Depth");
            assert!(item.value.is_none());
        }
    }

    #[test]
    fn big_endian_reading_is_rejected() {
        // 2.5 big-endian reads as a denormal little-endian: outside the envelope.
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.extend_from_slice(&SKELETON);
        data.push(VALUE_TAG);
        data.extend_from_slice(&2.5f64.to_be_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn value_must_precede_next_name() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.extend_from_slice(&framed("Geometry"));
        data.push(VALUE_TAG);
        data.extend_from_slice(&3.0f64.to_le_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].name, "Hole_Depth");
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn value_window_is_bounded() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.extend_from_slice(&[0u8; VALUE_WINDOW]);
        data.push(VALUE_TAG);
        data.extend_from_slice(&3.0f64.to_le_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn only_fe_marked_names_are_parameters() {
        let mut data = framed("Hole_Depth");
        data.extend_from_slice(&value_record(3.0, &SKELETON));
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn second_e6_tag_wins_when_the_first_is_implausible() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.push(VALUE_TAG);
        data.extend_from_slice(&0.0f64.to_le_bytes());
        data.push(VALUE_TAG);
        data.extend_from_slice(&3.0f64.to_le_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Parameter);
        assert_eq!(tree.items[0].value, Some(3.0));
    }

    #[test]
    fn truncated_value_payload_keeps_name() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(&framed("Hole_Depth"));
        data.push(VALUE_TAG);
        data.extend_from_slice(&[0x01, 0x02, 0x03]);
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn id_tokens_and_dictionary_references_do_not_frame() {
        // `80 <u16> <u16>`, `e8 <u16> 01`, `e9 <u16> 04 01` and `32 <u32>`
        // tokens interspersed with names: only the names are items.
        let mut data = Vec::new();
        data.extend_from_slice(&framed("Sketch"));
        data.extend_from_slice(&[0x80, 0x34, 0x30, 0x00, 0x00, 0xe8, 0xe0, 0x07, 0x01]);
        data.extend_from_slice(&[0x32, 0x05, 0x00, 0x00, 0x00]);
        data.extend_from_slice(&framed("Pad.1"));
        data.extend_from_slice(&[0x81, 0xe9, 0x01, 0x00, 0x02, 0x00, 0x04, 0x01]);
        data.extend_from_slice(&[0x32, 0x63, 0x00, 0x00, 0x00]);
        let names: Vec<_> = framed_names(&data)
            .map(|(_offset, _length, run)| run)
            .collect();
        assert_eq!(names, vec![&b"Sketch"[..], b"Pad.1"]);
    }

    #[test]
    fn dictionary_and_interleaved_layouts_frame_the_same() {
        let dictionary = b"\x07Sketch\x06Pad.1\x09Sketch.1";
        let names: Vec<_> = framed_names(dictionary).map(|n| n.2).collect();
        assert_eq!(names, vec![&b"Sketch"[..], b"Pad.1", b"Sketch.1"]);

        let mut interleaved = b"\x07Sketch".to_vec();
        interleaved.extend_from_slice(&[0u8; 40]);
        interleaved.extend_from_slice(b"\x06Pad.1");
        let names: Vec<_> = framed_names(&interleaved).map(|n| n.2).collect();
        assert_eq!(names, vec![&b"Sketch"[..], b"Pad.1"]);
    }

    #[test]
    fn long_run_is_matched_in_chunks_and_never_framed() {
        // 70 name bytes with a promise of 71: the chunked regex behavior
        // yields no framed name (the cap rejects the first chunk, the
        // resumed chunk has a name byte before it).
        let mut data = vec![71u8];
        data.extend_from_slice(&[b'A'; 70]);
        assert_eq!(framed_names(&data).count(), 0);
    }

    #[test]
    fn run_at_buffer_start_is_rejected() {
        // No room for the length byte before the run.
        assert_eq!(framed_names(b"Sketch").count(), 0);
    }

    #[test]
    fn empty_and_garbage_inputs_yield_no_items() {
        assert!(scan_spec_tree(b"").is_empty());
        let garbage: Vec<u8> = (0..=255u8).collect();
        let tree = scan_spec_tree(&garbage);
        // Whatever gets framed must be well-ordered and in bounds.
        let mut last = None;
        for item in &tree {
            assert!(item.offset < garbage.len());
            if let Some(previous) = last {
                assert!(previous < item.offset);
            }
            last = Some(item.offset);
        }
    }

    #[test]
    fn truncated_input_never_panics() {
        let mut fixture = b"\x00\x07Sketch".to_vec();
        fixture.extend_from_slice(&parameter("EdgeFillet_Radius", 2.5, &SKELETON));
        fixture.extend_from_slice(b"\x09Geometry");
        fixture.extend_from_slice(&parameter("Hole_Diameter", 5.0, &SKELETON));
        for cut in 0..=fixture.len() {
            let tree = scan_spec_tree(&fixture[..cut]);
            for item in &tree {
                assert!(item.offset < cut.max(1));
            }
        }
    }

    #[test]
    fn seeded_random_buffers_never_panic() {
        // The Python twin's `random.Random(20261206)` sweep, mirrored with
        // a fixed linear congruential generator (200 buffers, 0..512 bytes).
        let mut state = 20261206u64;
        let mut next = |bound: u64| {
            state = state
                .wrapping_mul(6364136223846793005)
                .wrapping_add(1442695040888963407);
            (state >> 33) % bound
        };
        for _ in 0..200 {
            let size = next(512) as usize;
            let data: Vec<u8> = (0..size).map(|_| next(256) as u8).collect();
            let tree = scan_spec_tree(&data);
            let offsets: Vec<usize> = tree.items.iter().map(|item| item.offset).collect();
            let mut sorted = offsets.clone();
            sorted.sort_unstable();
            assert_eq!(offsets, sorted);
            for offset in offsets {
                assert!(offset < size);
            }
        }
    }

    #[test]
    fn document_matches_schema_v1_shape() {
        let mut fixture = b"\x00\x07Sketch".to_vec();
        fixture.extend_from_slice(&parameter("EdgeFillet_Radius", 2.5, &SKELETON));
        fixture.extend_from_slice(b"\x09Geometry");
        fixture.extend_from_slice(&parameter("Hole_Diameter", 5.0, &SKELETON));
        let document = scan_spec_tree(&fixture).to_document();
        assert_eq!(document.schema_version, SCHEMA_VERSION);
        let kinds: std::collections::BTreeSet<_> =
            document.items.iter().map(|item| item.kind).collect();
        assert_eq!(
            kinds,
            [ItemKind::Feature, ItemKind::Parameter, ItemKind::Unknown]
                .into_iter()
                .collect()
        );
        let json = serde_json::to_value(&document).unwrap();
        let first = &json["items"][0];
        for field in ["name", "kind", "tag", "value", "offset", "confidence"] {
            assert!(first.get(field).is_some(), "missing schema field {field}");
        }
        assert_eq!(json["schema_version"], 1);
        // The schema's kind enum, verbatim.
        for item in json["items"].as_array().unwrap() {
            let kind = item["kind"].as_str().unwrap();
            assert!(["feature", "parameter", "unknown"].contains(&kind));
        }
    }

    // ------------------------------------------------------------------
    // widened framing (F-03, dyn-42)

    #[test]
    fn widened_law_frames_a_space_name_in_a_table() {
        let tree = scan_spec_tree(b"\x08Shape 1\x06_Name");
        let names: Vec<_> = tree
            .iter()
            .map(|item| (item.name.as_str(), item.kind))
            .collect();
        assert_eq!(
            names,
            vec![("Shape 1", ItemKind::Unknown), ("_Name", ItemKind::Unknown)]
        );
    }

    #[test]
    fn widened_law_frames_a_non_ascii_name() {
        let tree = scan_spec_tree(b"\x08Pi\xc3\xa8ce1\x0b_ViewsList");
        assert_eq!(tree.items[0].name, "Pièce1");
        assert_eq!(tree.items[0].kind, ItemKind::Unknown);
    }

    #[test]
    fn widened_law_frames_a_parenthesised_name() {
        let tree = scan_spec_tree(b"\x15Face_generated(BCP1)\x08_Shapes");
        assert_eq!(tree.items[0].name, "Face_generated(BCP1)");
    }

    #[test]
    fn widened_law_needs_a_table_neighbour() {
        // The length law holds but nothing frames the run around it.
        assert!(scan_spec_tree(b"\x08Shape 1").is_empty());
    }

    #[test]
    fn widened_law_rejects_invalid_utf8_and_short_cores() {
        assert!(
            scan_spec_tree(b"\x08A\xff\xffB1\x06_Name")
                .iter()
                .all(|item| item.name != "A\u{fffd}\u{fffd}B1")
        );
        // Only two identifier bytes: binary float payload, not a name.
        let data = b"\x07A\xc3\xa9\xc3\xa9B\x06_Name";
        let names: Vec<_> = scan_spec_tree(data)
            .iter()
            .map(|item| item.name.clone())
            .collect();
        assert_eq!(names, vec!["_Name".to_string()]);
    }

    #[test]
    fn widened_law_keeps_identifier_frames_bit_identical() {
        // The union law: the old run keeps its exact frame even when the
        // widened run around it would not satisfy the length byte.
        let data = b"\x07Sketch Surface\x06Pad.1";
        let tree = scan_spec_tree(data);
        let names: Vec<_> = tree
            .iter()
            .map(|item| (item.name.as_str(), item.offset))
            .collect();
        assert_eq!(names, vec![("Sketch", 1), ("Pad.1", 16)]);
    }

    #[test]
    fn widened_law_rejects_unbalanced_parentheses() {
        let tree = scan_spec_tree(b"\x14Face_generated(BCP1\x08_Shapes");
        let names: Vec<_> = tree.iter().map(|item| item.name.as_str()).collect();
        assert_eq!(names, vec!["_Shapes"]);
    }

    #[test]
    fn widened_parameter_name_with_space_decodes_its_value() {
        let mut data = vec![PARAM_MARKER];
        data.extend_from_slice(b"\x0cHole Depth1");
        data.extend_from_slice(&SKELETON);
        data.push(VALUE_TAG);
        data.extend_from_slice(&2.5f64.to_le_bytes());
        let tree = scan_spec_tree(&data);
        assert_eq!(tree.items[0].name, "Hole Depth1");
        assert_eq!(tree.items[0].kind, ItemKind::Parameter);
        assert_eq!(tree.items[0].value, Some(2.5));
    }

    #[test]
    fn widened_31_byte_and_39_byte_names_frame_and_decode() {
        // #1301.4: length bytes 0x20 (32 -> 31-byte name) and 0x28 (40 -> 39-byte
        // name) belong to the widened charset and must not be lost inside a run.
        let name31 = "Surface contact assembly item 1";
        assert_eq!(name31.len(), 31);
        let name39 = "Contact surfacique assembly item (0001)";
        assert_eq!(name39.len(), 39);
        let utf8_31 = "Pièce principale assemblage 01";
        assert_eq!(utf8_31.len(), 31);
        let utf8_39 = "Parallélisme assemblage pièce (00001)";
        assert_eq!(utf8_39.len(), 39);

        // Standalone in a name table (length byte at buffer start).
        for name in [name31, name39, utf8_31, utf8_39] {
            let mut buf = framed(name);
            buf.extend_from_slice(b"\x06_Name");
            let tree = scan_spec_tree(&buf);
            let names: Vec<_> = tree.iter().map(|item| item.name.as_str()).collect();
            assert_eq!(names, vec![name, "_Name"]);
            assert_eq!(tree.items[0].offset, 1);
        }

        // Preceded by another extended name in the same run (tests in-run anchors).
        let mut chained = b"\x08Shape 1".to_vec();
        chained.extend_from_slice(&framed(utf8_31));
        chained.extend_from_slice(&framed(utf8_39));
        chained.extend_from_slice(b"\x06_Name");
        let tree = scan_spec_tree(&chained);
        let names: Vec<_> = tree.iter().map(|item| item.name.as_str()).collect();
        assert_eq!(names, vec!["Shape 1", utf8_31, utf8_39, "_Name"]);

        // fe-marked 31-byte widened parameter decodes its e6 value.
        let param_buf = parameter(name31, 7.5, &SKELETON);
        let param_tree = scan_spec_tree(&param_buf);
        assert_eq!(param_tree.items.len(), 1);
        assert_eq!(param_tree.items[0].name, name31);
        assert_eq!(param_tree.items[0].kind, ItemKind::Parameter);
        assert_eq!(param_tree.items[0].value, Some(7.5));
    }
}
