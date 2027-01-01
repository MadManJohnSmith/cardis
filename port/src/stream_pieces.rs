//! Read a stream that the file stores in several pieces (N-265, #1147):
//! the twin of ``catpart/stream_pieces.py``.
//!
//! The tail catalog (``CATIA_V5 CB0001\0``) of a ``V5_CFV2\0`` file names
//! every stream with one extent per piece. This module walks the catalog
//! with the measured record law and rebuilds the file with every stream
//! in one piece, keeping the file's length and every non-stream byte
//! except the starts of the pieces, which the catalog names again.
//! The record law, the fail-closed rules and the evidence are in the
//! Python module; reasons and log lines are the same strings.
//!
//! All offsets are `u64`: the catalog holds arbitrary u32 values, and
//! their sums must not wrap on the 32-bit wasm target.

use crate::sort::SharedSort;
use std::borrow::Cow;
use std::collections::HashSet;

use crate::geometry::store::find;

pub const V5_MAGIC: &[u8] = b"V5_CFV2\0";
pub const CB0001: &[u8] = b"CATIA_V5 CB0001\0";
pub const CB_END: &[u8] = b"CB__END\0";

/// The magic, the catalog offset and its length.
const HEADER_FIELDS: u64 = 16;
pub const PREAMBLE_SIZE: u64 = 64;
pub const RECORD_HEAD: u64 = 86;
pub const EXTENT_SIZE: u64 = 20;
pub const NAME_PREFIX: u64 = 78;
pub const ROOT_EXTRA: u64 = 8;
pub const MAX_NAME_LEN: u64 = 1024;
/// The nested files of one input may read and rebuild this many times its
/// size. Every measured Dev file needs less than one time its size.
const MAX_NESTED_WORK: u64 = 4;

pub const STREAM_ROOT: u64 = 1;
pub const TYPE_STORAGE: u64 = 1;
pub const TYPE_STREAM: u64 = 2;

/// The catalog at this origin does not walk to its trailer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct StreamCatalogError {
    pub reason: &'static str,
    pub detail: String,
}

impl StreamCatalogError {
    fn new(reason: &'static str, detail: String) -> Self {
        Self { reason, detail }
    }
}

impl std::fmt::Display for StreamCatalogError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: {}", self.reason, self.detail)
    }
}

impl std::error::Error for StreamCatalogError {}

/// One extent of a stream: where it sits and where it belongs.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Piece {
    pub start: u64,
    pub length: u64,
    pub length_copy: u64,
    pub position: u64,
    pub index: u64,
    /// Offset of the extent itself, in the catalog.
    pub at: u64,
}

impl Piece {
    pub fn end(&self) -> u64 {
        self.start + self.length
    }
}

/// One catalog entry: a named stream and its pieces, by position.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Stream {
    pub seq: u64,
    pub kind: u64,
    pub size: u64,
    pub name: String,
    pub pieces: Vec<Piece>,
}

impl Stream {
    pub fn fragmented(&self) -> bool {
        self.pieces.len() > 1
    }

    /// True when a piece does not already sit where its stream would put it.
    pub fn needs_rebuild(&self) -> bool {
        self.pieces.first().is_some_and(|first| {
            self.pieces
                .iter()
                .any(|piece| piece.start != first.start + piece.position)
        })
    }
}

/// A walked ``CB0001`` catalog; ``entries`` includes the root entry.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Catalog {
    pub origin: u64,
    pub start: u64,
    pub end: u64,
    pub declared_length: u64,
    pub entries: Vec<Stream>,
}

impl Catalog {
    pub fn streams(&self) -> impl Iterator<Item = &Stream> {
        self.entries.iter().filter(|e| e.seq != STREAM_ROOT)
    }

    pub fn needs_rebuild(&self) -> bool {
        self.streams().any(Stream::needs_rebuild)
    }
}

/// The outcome of [`rebuild_streams`]. ``data`` borrows the input when
/// nothing moved or when the rebuild failed closed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Rebuild<'a> {
    pub data: Cow<'a, [u8]>,
    pub moved: bool,
    pub reason: Option<String>,
    pub log: Vec<String>,
}

/// ``data[lo:hi]`` with Python's slice clipping.
fn clip(data: &[u8], lo: u64, hi: u64) -> &[u8] {
    let size = data.len() as u64;
    let hi = hi.min(size);
    let lo = lo.min(hi);
    &data[lo as usize..hi as usize]
}

fn be(data: &[u8], at: u64, width: u64) -> u64 {
    clip(data, at, at + width)
        .iter()
        .fold(0, |acc, &byte| (acc << 8) | u64::from(byte))
}

fn be_u16(data: &[u8], at: u64) -> u64 {
    be(data, at, 2)
}

fn be_u32(data: &[u8], at: u64) -> u64 {
    be(data, at, 4)
}

fn read_name(data: &[u8], at: u64, limit: u64) -> Result<(String, u64), StreamCatalogError> {
    if at + 2 > limit {
        return Err(StreamCatalogError::new(
            "name-truncated",
            format!("at {at}"),
        ));
    }
    let length = be_u16(data, at);
    if !length.is_multiple_of(2) || !(2..=MAX_NAME_LEN).contains(&length) || at + 2 + length > limit
    {
        return Err(StreamCatalogError::new(
            "name-length",
            format!("{length} bytes at {at} (limit {limit})"),
        ));
    }
    let units = clip(data, at + 2, at + 2 + length)
        .as_chunks::<2>()
        .0
        .iter()
        .map(|pair| u16::from_be_bytes(*pair));
    let text: String = char::decode_utf16(units)
        .map(|unit| unit.unwrap_or(char::REPLACEMENT_CHARACTER))
        .collect();
    let text = text.strip_suffix('\0').unwrap_or(&text);
    let text = text.strip_prefix(['\u{3}', '\u{5}']).unwrap_or(text);
    Ok((text.to_string(), at + 2 + length))
}

/// Walk the tail catalog of the V5 file at ``origin``.
///
/// `Ok(None)` when there is no ``V5_CFV2\0`` magic there; an error when
/// the magic is there but the catalog does not walk to its trailer or a
/// stream's pieces do not add up.
pub fn read_catalog(data: &[u8], origin: u64) -> Result<Option<Catalog>, StreamCatalogError> {
    let size = data.len() as u64;
    if origin.saturating_add(HEADER_FIELDS) > size || clip(data, origin, origin + 8) != V5_MAGIC {
        return Ok(None);
    }
    let start = origin + be_u32(data, origin + 8);
    if start + 16 > size || clip(data, start, start + 16) != CB0001 {
        return Err(StreamCatalogError::new(
            "catalog-magic-missing",
            format!("at {start}"),
        ));
    }
    let mut p = start + PREAMBLE_SIZE;
    // A piece sits after the header of its file.
    let limits = (origin + HEADER_FIELDS, size);
    let mut entries = Vec::new();
    let mut seen = HashSet::new();
    let (end, declared_length) = loop {
        if p + RECORD_HEAD > size {
            return Err(StreamCatalogError::new(
                "catalog-truncated",
                format!("record at {p}"),
            ));
        }
        let m = be_u32(data, p);
        let seq = be_u32(data, p + 4);
        let kind = be_u16(data, p + 8);
        let stream_size = be_u32(data, p + 14);
        let k = be_u32(data, p + 82);
        if m != RECORD_HEAD + EXTENT_SIZE * k {
            return Err(StreamCatalogError::new(
                "record-length",
                format!("M {m} with k {k} at {p} (law M = 86 + 20k)"),
            ));
        }
        if p + m > size {
            return Err(StreamCatalogError::new(
                "record-truncated",
                format!("record at {p} ends at {}", p + m),
            ));
        }
        if !seen.insert(seq) {
            return Err(StreamCatalogError::new(
                "duplicate-sequence",
                format!("seq {seq} at {p}"),
            ));
        }
        let pieces: Vec<Piece> = (0..k)
            .map(|i| {
                let at = p + RECORD_HEAD + EXTENT_SIZE * i;
                Piece {
                    start: origin + be_u32(data, at),
                    length: be_u32(data, at + 4),
                    length_copy: be_u32(data, at + 8),
                    position: be_u32(data, at + 12),
                    index: be_u32(data, at + 16),
                    at,
                }
            })
            .collect();
        let mut q = p + m;
        if clip(data, q + 4, q + 12) == CB_END {
            // The last record carries no name: its fixed part is followed
            // directly by [u32 catalog length][CB__END].
            entries.push(stream(
                seq,
                kind,
                stream_size,
                String::new(),
                pieces,
                limits,
            )?);
            break (q + 12, be_u32(data, q));
        }
        if seq == STREAM_ROOT {
            q += ROOT_EXTRA;
        }
        let (name, next) = read_name(data, q + NAME_PREFIX, size)?;
        p = next;
        entries.push(stream(seq, kind, stream_size, name, pieces, limits)?);
    };
    let catalog = Catalog {
        origin,
        start,
        end,
        declared_length,
        entries,
    };
    check_pieces(&catalog)?;
    Ok(Some(catalog))
}

/// Validate one entry's pieces and keep the non-empty ones by position.
fn stream(
    seq: u64,
    kind: u64,
    size: u64,
    name: String,
    mut pieces: Vec<Piece>,
    (lo, hi): (u64, u64),
) -> Result<Stream, StreamCatalogError> {
    pieces.shared_sort_by_key(|piece| (piece.position, piece.index));
    if seq != STREAM_ROOT {
        if kind != TYPE_STORAGE && kind != TYPE_STREAM {
            return Err(StreamCatalogError::new(
                "stream-type",
                format!("seq {seq}: type {kind}"),
            ));
        }
        let mut pos = 0;
        for piece in &pieces {
            if piece.length != piece.length_copy {
                return Err(StreamCatalogError::new(
                    "piece-length",
                    format!(
                        "seq {seq}: {} != {} at {}",
                        piece.length, piece.length_copy, piece.start
                    ),
                ));
            }
            if piece.position != pos {
                return Err(StreamCatalogError::new(
                    "piece-position",
                    format!(
                        "seq {seq}: position {} != {pos} at {}",
                        piece.position, piece.start
                    ),
                ));
            }
            pos += piece.length;
        }
        if pos != size {
            return Err(StreamCatalogError::new(
                "stream-short",
                format!("seq {seq}: pieces add to {pos}, declared {size}"),
            ));
        }
    }
    pieces.retain(|piece| piece.length != 0);
    for piece in &pieces {
        if piece.start < lo || piece.end() > hi {
            return Err(StreamCatalogError::new(
                "piece-out-of-range",
                format!("seq {seq}: [{}, {})", piece.start, piece.end()),
            ));
        }
    }
    Ok(Stream {
        seq,
        kind,
        size,
        name,
        pieces,
    })
}

/// No two pieces may overlap (the root entry's extent included).
fn check_pieces(catalog: &Catalog) -> Result<(), StreamCatalogError> {
    let mut spans: Vec<(u64, u64, u64)> = catalog
        .entries
        .iter()
        .flat_map(|e| e.pieces.iter().map(|p| (p.start, p.end(), e.seq)))
        .collect();
    spans.shared_sort();
    for pair in spans.windows(2) {
        let (start, end, seq) = pair[0];
        let (next_start, _, next_seq) = pair[1];
        if next_start < end {
            return Err(StreamCatalogError::new(
                "piece-overlap",
                format!("seq {seq} [{start}, {end}) and seq {next_seq} at {next_start}"),
            ));
        }
    }
    Ok(())
}

/// One V5 file with its pieces permuted.
struct Region {
    bytes: Vec<u8>,
    /// The catalog's new offset, when the catalog is part of the region.
    catalog_at: Option<u64>,
    /// ``(extent offset, new start)`` for every piece.
    starts: Vec<(u64, u64)>,
}

/// Write each piece's new start into the catalog (moved from ``from`` to
/// ``to``).
fn patch_extents(data: &mut [u8], starts: &[(u64, u64)], from: u64, to: u64) {
    for &(at, start) in starts {
        let at = (at - from + to) as usize;
        data[at..at + 4].copy_from_slice(&(start as u32).to_be_bytes());
    }
}

/// Permute one V5 file's pieces; ``whole`` also moves the catalog.
/// Otherwise the region ends at the catalog.
fn rebuild_region(
    data: &[u8],
    catalog: &Catalog,
    whole: bool,
) -> Result<Region, StreamCatalogError> {
    let origin = catalog.origin;
    let region_end = if whole {
        data.len() as u64
    } else {
        catalog.start
    };
    // `None` marks the catalog's own segment.
    let mut segments: Vec<(u64, u64, Option<&Stream>)> = catalog
        .entries
        .iter()
        .flat_map(|e| e.pieces.iter().map(move |p| (p.start, p.end(), Some(e))))
        .collect();
    if whole {
        segments.push((catalog.start, catalog.end, None));
    }
    segments.shared_sort_by_key(|&(start, end, _)| (start, end));
    let mut out = Vec::with_capacity(region_end.saturating_sub(origin) as usize);
    let mut cur = origin;
    let mut catalog_at = None;
    let mut starts = Vec::new();
    for (start, end, entry) in segments {
        let kind = if entry.is_some() { "piece" } else { "catalog" };
        if start < cur {
            return Err(StreamCatalogError::new(
                "segment-overlap",
                format!("{kind} at {start} < {cur} (region end {region_end})"),
            ));
        }
        if end > region_end {
            return Err(StreamCatalogError::new(
                "segment-beyond-region",
                format!("{kind} [{start}, {end}) > {region_end}"),
            ));
        }
        out.extend_from_slice(clip(data, cur, start));
        cur = end;
        match entry {
            None => {
                catalog_at = Some(origin + out.len() as u64);
                out.extend_from_slice(clip(data, start, end));
            }
            // The root entry's extent is not a stream we reorder.
            Some(entry) if entry.seq == STREAM_ROOT => {
                let here = out.len() as u64;
                let pieces = entry.pieces.iter().filter(|piece| piece.start == start);
                starts.extend(pieces.map(|piece| (piece.at, here)));
                out.extend_from_slice(clip(data, start, end));
            }
            Some(entry) => {
                // The stream goes where its opening bytes are; its other
                // pieces travel with them.
                if start == entry.pieces[0].start {
                    for piece in &entry.pieces {
                        starts.push((piece.at, out.len() as u64));
                        out.extend_from_slice(clip(data, piece.start, piece.end()));
                    }
                }
            }
        }
    }
    out.extend_from_slice(clip(data, cur, region_end));
    if out.len() as u64 != region_end.saturating_sub(origin) {
        return Err(StreamCatalogError::new(
            "rebuild-length",
            format!("{} bytes for [{origin}, {region_end})", out.len()),
        ));
    }
    Ok(Region {
        bytes: out,
        catalog_at,
        starts,
    })
}

fn failed<'a>(data: &'a [u8], at: &str, error: &StreamCatalogError) -> Rebuild<'a> {
    Rebuild {
        data: Cow::Borrowed(data),
        moved: false,
        reason: Some(format!("{at}: {}", error.reason)),
        log: vec![error.to_string()],
    }
}

/// Rebuild ``data`` with every stream in one piece.
///
/// The outer file first, then every nested ``V5_CFV2`` file found in the
/// rebuilt bytes. Any inconsistency returns the input and a reason.
pub fn rebuild_streams(data: &[u8]) -> Rebuild<'_> {
    let mut log = Vec::new();
    let outer = match read_catalog(data, 0) {
        Err(error) => return failed(data, "outer", &error),
        Ok(None) => {
            return Rebuild {
                data: Cow::Borrowed(data),
                moved: false,
                reason: Some("not-a-catia-container".to_string()),
                log,
            };
        }
        Ok(Some(catalog)) => catalog,
    };
    let mut current = Cow::Borrowed(data);
    if outer.needs_rebuild() {
        let region = match rebuild_region(data, &outer, true) {
            Err(error) => return failed(data, "outer", &error),
            Ok(region) => region,
        };
        let mut rebuilt = region.bytes;
        let at = region.catalog_at.unwrap_or(outer.start);
        patch_extents(&mut rebuilt, &region.starts, outer.start, at);
        if at == outer.start {
            log.push("outer: moved".to_string());
        } else {
            rebuilt[8..12].copy_from_slice(&(at as u32).to_be_bytes());
            log.push(format!("outer: catalog {} -> {at}", outer.start));
        }
        current = Cow::Owned(rebuilt);
    } else {
        log.push("outer: whole".to_string());
    }

    // Nested V5 files: each is rebuilt inside its own [origin, catalog)
    // region; the outer bytes after it are not touched.
    let mut work = 0;
    let mut search = 8;
    while let Some(at) = find(&current, V5_MAGIC, search, current.len()) {
        search = at + 8;
        let label = format!("nested@{at}");
        let at = at as u64;
        let nested = match read_catalog(&current, at) {
            Err(error) => {
                // A magic without a catalog behind it is not a nested
                // file; a real one that does not walk fails closed.
                let start = at + be_u32(&current, at + 8);
                if clip(&current, start, start + 16) == CB0001 {
                    return failed(data, &label, &error);
                }
                continue;
            }
            Ok(None) => continue,
            Ok(Some(catalog)) => catalog,
        };
        let from = if nested.needs_rebuild() {
            at
        } else {
            nested.start
        };
        work += nested.end - from;
        if work > MAX_NESTED_WORK * data.len() as u64 {
            // Crafted headers can share one catalog; a CATIA file never does.
            return Rebuild {
                data: Cow::Borrowed(data),
                moved: false,
                reason: Some("nested-work-limit".to_string()),
                log: vec![format!("at {at}")],
            };
        }
        if !nested.needs_rebuild() {
            log.push(format!("{label}: whole"));
            continue;
        }
        match rebuild_region(&current, &nested, false) {
            Err(error) => return failed(data, &label, &error),
            Ok(region) => {
                let lo = at as usize;
                let out = current.to_mut();
                out[lo..lo + region.bytes.len()].copy_from_slice(&region.bytes);
                patch_extents(out, &region.starts, 0, 0);
            }
        }
        log.push(format!("{label}: moved"));
    }
    let moved = matches!(current, Cow::Owned(_));
    Rebuild {
        data: current,
        moved,
        reason: None,
        log,
    }
}

/// ``data`` with every stream in one piece; borrows the input when
/// nothing moves or when the rebuild fails closed.
pub fn in_one_piece(data: &[u8]) -> Cow<'_, [u8]> {
    rebuild_streams(data).data
}
