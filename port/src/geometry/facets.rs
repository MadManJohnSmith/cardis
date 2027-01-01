//! The nested store's facet records and their primitive semantics
//! (G3) — the port of the Python reference module
//! ``catpart.geometry.facets`` (``src/catpart/geometry/facets.py``),
//! per spec §2.1 of ``docs/specs/phase5-viewer-spec.md`` (G3 tiling +
//! soup). The behavior is mirrored 1:1, fail-closed arms included:
//! header positions no parse accepts are gap variant content
//! (``unresolved_candidates``), never guessed geometry.
//!
//! Adapted from ``scripts/triage/decode_facet_semantics.py`` (G3's
//! corpus decoder) with the decode semantics unchanged; the triage
//! script stays the analysis tool (ticket #32). The docstring
//! citations below are the twin's.
//!
//! Model (docs/evidence/2026-11-09-facet-semantics.md):
//!
//! - Record grammar (F1): ``01 <mk> <ty> ff [u32le n][12B f32le
//!   normal][k u8 counts][n refs]`` — markers 0x41-0x4f; the 12-byte
//!   normal payload appears on 0x49/0x4a/0x4c (and on the 5-byte-form
//!   markers 0x4b/0x4e, whose header carries one extra byte before
//!   ``ff``). The k count bytes (0..4) sum to n and delimit the ty
//!   sub-loops. The reference width is per-record u8 or u16be
//!   (big-endian), chosen by the tiling law (F1w, as corrected
//!   2026-11-10 #35, class-bounded to clean stores 2026-11-10): a
//!   record is accepted when some (width, k) parse ends at or before
//!   the next record header (or the body end); the exact-tiling parse
//!   wins, then — on a gap edge of a CLEAN store (no ``01 02`` edge
//!   group and no trailer opener, the class where the defect was
//!   verified) — the store-width context: the widths of the store's
//!   exact-tile records (those ending at the next header position)
//!   vote, and a unanimous vote wins the gap-edge tie-break (a
//!   cluster-final u16be record before a gap keeps its width); mixed
//!   votes or no exact tiles fall back to the narrower width.
//!   Composite stores keep the unconditional narrower-width gap
//!   behavior (until G6 decodes the composite index space from first
//!   principles). Records tile their region header-to-header; content
//!   that fails every parse is gap variant content (unresolved), not
//!   exported geometry.
//! - Index space (F2, correction C8): the references are
//!   LEXICOGRAPHIC RANKS of the pool coordinates (x, then y, then z),
//!   not walk positions — on the clean subset the strip reading under
//!   lex ranks reproduces the stored normals at 0.9923 vs 0.2746 under
//!   walk order.
//! - Primitive semantics (F3/F4/F9/F10): 0x4a loops (and 0x42, which
//!   is structurally identical without the normal payload) are
//!   triangle-strip segments — (r_t, r_{t+1}, r_{t+2}) with the flip
//!   on odd t, phase reset per loop; 0x4c loops are closed polygons in
//!   ring order, fan-triangulated from the first corner
//!   (orientation-preserving for the CCW ring order). 0x41/0x49
//!   satisfy the byte law n == 3*type but their primitive reading is
//!   not established (they carry no count bytes in the grammar, so
//!   they contribute no loops); 0x44/0x4b/0x4e are open.
//! - Export convention (F5/F7): the winding law is counter-clockwise
//!   seen from the stored normal (right-hand rule, the OBJ/PLY
//!   convention) — every decoded triangle is emitted as-is; the only
//!   skips are degenerate strip triangles (a repeated vertex or an
//!   exactly-zero cross product). Repeated references are real
//!   geometry (strip joins / apex fans), never deduplicated.
//!
//! The ``STRIP_RE`` header regex (``\x01[\x41-\x4f].\xff`` DOTALL) is
//! mirrored by :func:`strip_headers` with the regex engine's exact
//! leftmost-non-overlapping scan (the next search resumes at the
//! match's end) and the twin's ``finditer(data, pos, endpos)``
//! bounds (a match must fit the window).
//!
//! AMENDED 2026-11-18 (twin commit a4eff33, docs/evidence/
//! 2026-11-18-extended-header-family.md): the facet count table is P1g
//! (a u8, ``ff`` escaping to u32le) and the header length is derived
//! from the ``ff`` position by :fn:`header_len` (4/5/6); the 6-byte
//! extended form is discovered by :fn:`facet_headers` for its own
//! parser (``composite::parse_extended_facet_records``) and is NOT a
//! candidate of this module's short grammar.
//!
//! Evidence (the same citations the twin's docstring carries):
//!
//! - ``docs/evidence/2026-11-09-facet-semantics.md`` (the G3 model:
//!   F1/F1w/F2/F3/F4/F5/F6/F7/F8/F9/F10; the #35 record-width
//!   correction, 2026-11-10, class-bounded to clean stores)
//!
//! Numeric contract (spec §2.2 — the keystone lives here): the
//! degenerate-triangle test is TUPLE EQUALITY against
//! ``(0.0, 0.0, 0.0)`` on a cross product (:func:`decode_soup`,
//! ``facets.py:decode_soup``), the cross-product argument order
//! verbatim (``cross(sub(b, a), sub(c, a))``); coordinates load f32
//! and widen to f64 once at load (in ``pool.rs`` — this module's
//! normals widen the same way at :func:`parse_facet_record`); every
//! decision arithmetic is IEEE-exact ``+ - * /`` and comparisons;
//! expression shape copies the Python verbatim (``a[1]*b[2] -
//! a[2]*b[1]`` stays exactly that — no mul_add, no reassociation).
//! The lex-rank sort reproduces Python's stable tuple sort exactly
//! (IEEE comparisons, ties keep walk order — ``f64::total_cmp`` would
//! order -0.0 below 0.0 where Python sorts them equal, so it is
//! deliberately NOT used).
#![allow(clippy::suboptimal_flops)]

use crate::sort::SharedSort;
use std::collections::{BTreeMap, HashMap};

use crate::geometry::composite::ExtendedFacetRecord;
use crate::geometry::mesh::EdgeGuard;
use crate::geometry::store;

/// The header regex as a predicate over a 4-byte window: the twin's
/// ``STRIP_RE = re.compile(rb"\x01[\x41-\x4f].\xff", re.DOTALL)``.
pub const STRIP_MARKERS: [u8; 4] = [0x41, 0x42, 0x49, 0x4A];
/// Loop families: strips (triangle-strip segments) and closed polygons
/// (twin constants, verbatim).
pub const POLY_MARKERS: [u8; 1] = [0x4C];
/// Markers that carry the 12-B normal (twin: ``NORMAL_MARKERS_ALL``).
pub const NORMAL_MARKERS_ALL: [u8; 5] = [0x49, 0x4A, 0x4B, 0x4C, 0x4E];
/// The soup-decoded families (twin: ``SOUP_MARKERS``).
pub const SOUP_MARKERS: [u8; 5] = [0x41, 0x42, 0x49, 0x4A, 0x4C];
/// Markers whose primitive semantics are pinned end-to-end by G3 (the
/// exported families); anything else a record parses under is reported
/// as an unresolved facet family in the summary warnings (twin:
/// ``EXPORTED_MARKERS``).
pub const EXPORTED_MARKERS: [u8; 3] = [0x42, 0x4A, 0x4C];

/// G3's sanity cap on n (twin: ``MAX_REFS``).
pub const MAX_REFS: u32 = 1_000_000;

/// The unified 4-bit multi-primitive header length (twin:
/// ``MULTI_PRIM_HEADER_LEN``): bit0=ty, bit1=b3, bit2=b4, bit3=normal.
/// 5-byte forms carry two of the three primitive bytes; 6-byte forms
/// carry all three.
pub fn multi_prim_header_len(marker: u8) -> Option<usize> {
    match marker {
        0x43 | 0x45 | 0x46 | 0x4B | 0x4D | 0x4E => Some(5),
        0x47 | 0x4F => Some(6),
        _ => None,
    }
}

/// One facet record parsed under the (width, k) tiling law (F1/F1w) —
/// the twin's :class:`catpart.geometry.facets.FacetRecord` dataclass
/// (frozen).
#[derive(Debug, Clone, PartialEq)]
pub struct FacetRecord {
    /// The record header's body offset.
    pub offset: usize,
    /// The marker byte (0x41-0x4f).
    pub marker: u8,
    /// The type byte.
    pub ty: u8,
    /// 4 (``ff`` header form) or 5 (one extra byte before ``ff``); the
    /// 6-byte extended form is a different grammar and never a record
    /// of this parser.
    pub header_len: usize,
    /// The reference count (u32le).
    pub n: u32,
    /// 1 = u8 references, 2 = u16be (big-endian) references.
    pub width: u8,
    /// The k loop counts (u8, or ``ff``-escaped u32le), summing to n.
    pub counts: Vec<u32>,
    /// The references — lexicographic ranks into the pool.
    pub refs: Vec<u32>,
    /// The record's end position (the tiling law's extent).
    pub end: usize,
    /// The widened f64 normal triple when the marker carries one.
    pub normal: Option<(f64, f64, f64)>,
}

/// The facet content of one store body — the twin's
/// :class:`catpart.geometry.facets.FacetScan` dataclass (frozen).
#[derive(Debug, Clone, PartialEq)]
pub struct FacetScan {
    /// The ``01 [41-4f] . ff`` header positions.
    pub candidates: usize,
    /// The records accepted by the tiling law.
    pub records: Vec<FacetRecord>,
    /// Header positions no parse accepted (gap variant content).
    pub unresolved_candidates: usize,
    /// Parsed records outside ``EXPORTED_MARKERS``, per marker.
    pub skipped_markers: BTreeMap<u8, u32>,
    /// Multi-primitive (5/6-byte) records the clean path also reads
    /// (twin: ``extended``).  They come from the composite reader.
    pub extended: Vec<ExtendedFacetRecord>,
}

/// The twin's ``STRIP_RE.finditer(data, body_lo, body_hi)``: the
/// leftmost-non-overlapping scan of the 4-byte header pattern
/// (``\x01 [41-4f] . \xff``, DOTALL — the third byte is any value),
/// resumed at each match's end, matches confined to the window.
pub fn strip_headers(data: &[u8], body_lo: usize, body_hi: usize) -> Vec<usize> {
    let mut out = Vec::new();
    let mut i = body_lo;
    while i + 4 <= body_hi {
        if data[i] == 0x01 && (0x41..=0x4f).contains(&data[i + 1]) && data[i + 3] == 0xff {
            out.push(i);
            i += 4;
        } else {
            i += 1;
        }
    }
    out
}

/// Header length of the facet record at ``o``, derived from ``ff`` —
/// the twin's ``facets.header_len``: 4 for the short form
/// (``01 <mk> <ty> ff``), 5 for the observed 0x4b/0x4e variant (``ff``
/// at +4, reachable only by direct callers), 6 for the extended form
/// (``01 <mk> ty b3 b4 ff``, ``ff`` at +5). ``None`` when no form
/// matches at ``o``.
pub fn header_len(data: &[u8], o: usize) -> Option<usize> {
    [4usize, 5, 6]
        .into_iter()
        .find(|&length| data[o + length - 1] == 0xFF)
}

/// One facet count: a u8, or ``ff`` escaping to a u32le (the P1g form)
/// — the twin's ``facets.read_count``. Returns ``(value, next_pos)``.
pub fn read_count(data: &[u8], pos: usize) -> (u32, usize) {
    crate::bytes::read_p1g_panicking(data, pos)
}

/// ``k`` P1g counts from ``base``: ``(counts, byte_length)`` or
/// ``None`` when the last count's bytes pass ``limit`` — the twin's
/// ``facets.read_counts`` (the composite parser reuses it so the
/// escape and the byte length cannot drift).
pub fn read_counts(data: &[u8], base: usize, k: usize, limit: usize) -> Option<(Vec<u32>, usize)> {
    let mut counts = Vec::with_capacity(k);
    let mut pos = base;
    for _ in 0..k {
        let end = if pos < limit && data[pos] == 0xFF {
            pos + 5
        } else {
            pos + 1
        };
        if end > limit {
            return None;
        }
        let (value, next) = read_count(data, pos);
        if value > MAX_REFS {
            return None;
        }
        counts.push(value);
        pos = next;
    }
    Some((counts, pos - base))
}

/// The regex form of one header at ``i`` within ``[lo, hi)``: the
/// twin's ``FACET_HEADER_RE`` alternatives in order (short first).
fn header_form_len(data: &[u8], i: usize, hi: usize) -> Option<usize> {
    if i + 4 > hi || data[i] != 0x01 || !(0x41..=0x4F).contains(&data[i + 1]) {
        return None;
    }
    if data[i + 3] == 0xFF {
        return Some(4);
    }
    if i + 5 <= hi && data[i + 4] == 0xFF {
        return Some(5);
    }
    if i + 6 <= hi && data[i + 5] == 0xFF {
        return Some(6);
    }
    None
}

/// Every multi-primitive header candidate position in ``[lo, hi)`` —
/// the twin's ``facets.facet_headers``: the ``FACET_HEADER_RE`` scan
/// (leftmost-non-overlapping order, shortest form first) filtered to
/// the marker's expected 5-byte or 6-byte form. The committed
/// short-form discovery (:fn:`strip_headers`) is untouched.
pub fn facet_headers(data: &[u8], lo: usize, hi: usize) -> Vec<usize> {
    let mut out = Vec::new();
    let mut i = lo;
    while i + 4 <= hi {
        match header_form_len(data, i, hi) {
            Some(length) if multi_prim_header_len(data[i + 1]) == Some(length) => {
                out.push(i);
                i += length;
            }
            Some(length) => i += length,
            None => i += 1,
        }
    }
    out
}

struct CandidateMatch {
    width: u8,
    counts: Vec<u32>,
    counts_end: usize,
    end: usize,
}

struct RecordSelection {
    offset: usize,
    marker: u8,
    ty: u8,
    header_len: usize,
    n: u32,
    has_normal: bool,
    exact: Option<CandidateMatch>,
    gap_w1: Option<CandidateMatch>,
    gap_w2: Option<CandidateMatch>,
}

/// Select the winning exact tile and first valid gap-edge parse per width
/// without allocating or decoding vertex references or normals.
fn select_facet_record(
    data: &[u8],
    o: usize,
    body_hi: usize,
    nxt: usize,
) -> Option<RecordSelection> {
    let mk = data[o + 1];
    let ty = data[o + 2];
    let header_len = match header_len(data, o) {
        Some(5) | Some(6) | None => {
            // The multi-primitive 5- and 6-byte forms are a different
            // grammar (their own parser:
            // composite::parse_extended_facet_records).
            return None;
        }
        Some(length) => length,
    };
    if o + header_len + 4 > body_hi {
        return None;
    }
    let n = u32::from_le_bytes([
        data[o + header_len],
        data[o + header_len + 1],
        data[o + header_len + 2],
        data[o + header_len + 3],
    ]);
    if n > MAX_REFS {
        return None;
    }
    let has_normal = NORMAL_MARKERS_ALL.contains(&mk);
    let base = o + header_len + 4 + if has_normal { 12 } else { 0 };
    if base > body_hi {
        return None;
    }
    let limit = nxt.min(body_hi);
    let n_usize = n as usize;
    let mut exact: Option<CandidateMatch> = None;
    let mut gap_w1: Option<CandidateMatch> = None;
    let mut gap_w2: Option<CandidateMatch> = None;
    // The type byte declares the loop count, so a record with more than
    // four loops is read at exactly that ``k`` (N-265 #1147).
    for k in (0u8..5).chain((ty > 4).then_some(ty)) {
        // The P1g counts (a u8, ff escaping to u32le; the escaped
        // entry's five bytes are why the ref start is
        // ``counts_end``, not ``base + k``).
        let Some((counts, counts_bytes)) = read_counts(data, base, k as usize, limit) else {
            break;
        };
        let sum: u32 = counts.iter().copied().sum();
        if !((n > 0 && sum == n) || (n == 0 && k == 0)) {
            continue;
        }
        let counts_end = base + counts_bytes;
        let end1 = counts_end + n_usize;
        let end2 = counts_end + 2 * n_usize;
        if end1 == nxt {
            // Exact tiling with width 1 has rank (0, 1), the global minimum.
            exact = Some(CandidateMatch {
                width: 1,
                counts,
                counts_end,
                end: end1,
            });
            break;
        }
        if end2 == nxt {
            // Exact tiling with width 2 has rank (0, 2); keep the smallest k
            // and continue checking later k values in case width 1 tiles
            // exactly (rank (0, 1) < (0, 2)).
            if exact.is_none() {
                exact = Some(CandidateMatch {
                    width: 2,
                    counts,
                    counts_end,
                    end: end2,
                });
            }
            continue;
        }
        if exact.is_none() {
            let need_w1 = end1 < nxt && gap_w1.is_none();
            let need_w2 = end2 < nxt && gap_w2.is_none();
            if need_w1 && need_w2 {
                gap_w1 = Some(CandidateMatch {
                    width: 1,
                    counts: counts.clone(),
                    counts_end,
                    end: end1,
                });
                gap_w2 = Some(CandidateMatch {
                    width: 2,
                    counts,
                    counts_end,
                    end: end2,
                });
            } else if need_w1 {
                gap_w1 = Some(CandidateMatch {
                    width: 1,
                    counts,
                    counts_end,
                    end: end1,
                });
            } else if need_w2 {
                gap_w2 = Some(CandidateMatch {
                    width: 2,
                    counts,
                    counts_end,
                    end: end2,
                });
            }
        }
    }
    if exact.is_none() && gap_w1.is_none() && gap_w2.is_none() {
        return None;
    }
    Some(RecordSelection {
        offset: o,
        marker: mk,
        ty,
        header_len,
        n,
        has_normal,
        exact,
        gap_w1,
        gap_w2,
    })
}

/// Resolve the winning candidate under ``prefer_width`` and materialize a
/// :struct:`FacetRecord`, decoding references and normal once.
fn materialize_facet_record(data: &[u8], sel: RecordSelection, prefer_width: u8) -> FacetRecord {
    let chosen = if let Some(exact) = sel.exact {
        exact
    } else if prefer_width == 2 {
        sel.gap_w2
            .or(sel.gap_w1)
            .expect("selection carries at least one candidate")
    } else {
        sel.gap_w1
            .or(sel.gap_w2)
            .expect("selection carries at least one candidate")
    };
    let width = chosen.width;
    let counts_end = chosen.counts_end;
    let refs: Vec<u32> = match width {
        1 => data[counts_end..counts_end + sel.n as usize]
            .iter()
            .map(|&b| u32::from(b))
            .collect(),
        _ => data[counts_end..counts_end + 2 * sel.n as usize]
            .as_chunks::<2>()
            .0
            .iter()
            .map(|&pair| u32::from(u16::from_be_bytes(pair)))
            .collect(),
    };
    let normal = if sel.has_normal {
        // The 12-byte f32le normal, widened to f64 at load (spec §2.2).
        let at = sel.offset + sel.header_len + 4;
        let f = |i: usize| {
            f32::from_le_bytes([
                data[at + i],
                data[at + i + 1],
                data[at + i + 2],
                data[at + i + 3],
            ]) as f64
        };
        Some((f(0), f(4), f(8)))
    } else {
        None
    };
    FacetRecord {
        offset: sel.offset,
        marker: sel.marker,
        ty: sel.ty,
        header_len: sel.header_len,
        n: sel.n,
        width,
        counts: chosen.counts,
        refs,
        end: chosen.end,
        normal,
    }
}

/// Parse one facet record at header offset ``o`` under the tiling law —
/// the twin's :func:`catpart.geometry.facets.parse_facet_record`.
///
/// ``nxt`` is the next record header offset (or the body end). The
/// (width, k) combo must end at or before ``nxt``; the exact-tiling
/// parse wins, then the narrower width — except on a gap edge
/// (``end < nxt``), where ``prefer_width`` (the store-width context
/// derived by :func:`scan_facets`, default 1 = the historical narrower
/// width) wins the tie-break (F1/F1w). Returns ``None`` when no
/// variant of the grammar validates — gap variant content.
///
/// Within each width the FIRST qualifying k wins (smallest k), and
/// reference decoding is deferred until the winning candidate is chosen.
pub fn parse_facet_record(
    data: &[u8],
    o: usize,
    body_hi: usize,
    nxt: usize,
    prefer_width: u8,
) -> Option<FacetRecord> {
    let sel = select_facet_record(data, o, body_hi, nxt)?;
    Some(materialize_facet_record(data, sel, prefer_width))
}

/// Walk the store body's facet region header-to-header (G3
/// scan_store) — the twin's :func:`catpart.geometry.facets.scan_facets`.
///
/// Candidates come from the ``01 [41-4f] . ff`` header regex; each
/// accepted record's end positions the walk at the next header at or
/// after it. Header positions no parse accepts are gap variant content
/// and surface as ``unresolved_candidates``.
///
/// ``clean_store`` bounds the store-width context to the clean store
/// class (no ``01 02`` edge group and no trailer opener — the class
/// where the cluster-final truncation was verified; #35's third
/// re-scope, 2026-11-10). The store decode knows the class and passes
/// it down. On a clean store every candidate header is selected once
/// (F1w as corrected 2026-11-10 #35), exact-tile selections — those
/// whose end equals the next header position — vote their width, and a
/// unanimous vote becomes the gap-edge tie-break width while mixed
/// votes (or no exact tiles) keep the default narrower-width
/// preference; accepted selections are then materialized once during
/// the header-to-header walk. Composite stores — the default, and any
/// caller that does not pass the flag (fail-safe) — keep the historical
/// unconditional width-1 gap behavior.
pub fn scan_facets(data: &[u8], body_lo: usize, body_hi: usize, clean_store: bool) -> FacetScan {
    let hdrs = strip_headers(data, body_lo, body_hi);
    let next_of = |i: usize| -> usize {
        if i + 1 < hdrs.len() {
            hdrs[i + 1]
        } else {
            body_hi
        }
    };
    let mut records: Vec<FacetRecord> = Vec::new();
    let mut consumed: usize = 0;
    if clean_store {
        let mut exact_mask: u8 = 0;
        let mut selections: Vec<Option<RecordSelection>> = Vec::with_capacity(hdrs.len());
        for (i, &o) in hdrs.iter().enumerate() {
            let nxt = next_of(i);
            let sel = select_facet_record(data, o, body_hi, nxt);
            if let Some(exact) = sel.as_ref().and_then(|s| s.exact.as_ref()) {
                exact_mask |= 1u8 << (exact.width - 1);
            }
            selections.push(sel);
        }
        let prefer: u8 = if exact_mask == 0b10 { 2 } else { 1 };
        let mut i = 0;
        while i < hdrs.len() {
            let Some(sel) = selections[i].take() else {
                i += 1;
                continue;
            };
            let rec = materialize_facet_record(data, sel, prefer);
            consumed += 1;
            i += 1;
            while i < hdrs.len() && hdrs[i] < rec.end {
                i += 1;
            }
            records.push(rec);
        }
    } else {
        let mut i = 0;
        while i < hdrs.len() {
            let o = hdrs[i];
            let nxt = next_of(i);
            let rec = parse_facet_record(data, o, body_hi, nxt, 1);
            match rec {
                None => {
                    i += 1;
                }
                Some(rec) => {
                    consumed += 1;
                    i += 1;
                    while i < hdrs.len() && hdrs[i] < rec.end {
                        i += 1;
                    }
                    records.push(rec);
                }
            }
        }
    }
    let mut skipped: BTreeMap<u8, u32> = BTreeMap::new();
    for rec in &records {
        if !EXPORTED_MARKERS.contains(&rec.marker) {
            *skipped.entry(rec.marker).or_insert(0) += 1;
        }
    }
    FacetScan {
        candidates: hdrs.len(),
        records,
        unresolved_candidates: hdrs.len() - consumed,
        skipped_markers: skipped,
        extended: Vec::new(),
    }
}

/// Pool positions ordered by lexicographic rank of (x, y, z) (F2/C8) —
/// the twin's :func:`catpart.geometry.facets.lex_rank_map`.
///
/// ``lex[rank]`` is the pool's walk position of the rank-``rank``
/// coordinate triple; ties keep walk order (Python's stable sort, as
/// in G3's decoder). Duplicate coordinates are not deduplicated.
/// IEEE comparisons (``partial_cmp``) reproduce Python's float
/// ordering — including -0.0 == 0.0, which ``f64::total_cmp`` would
/// break.
pub fn lex_rank_map(pool: &[(f64, f64, f64)]) -> Vec<usize> {
    let mut order: Vec<usize> = (0..pool.len()).collect();
    order.shared_sort_by(|&a, &b| {
        let axis = |p: usize, q: usize, which: usize| -> std::cmp::Ordering {
            let value = if which == 0 {
                pool[p].0.partial_cmp(&pool[q].0)
            } else if which == 1 {
                pool[p].1.partial_cmp(&pool[q].1)
            } else {
                pool[p].2.partial_cmp(&pool[q].2)
            };
            value.unwrap_or(std::cmp::Ordering::Equal)
        };
        axis(a, b, 0).then(axis(a, b, 1)).then(axis(a, b, 2))
    });
    order
}

/// Before the vertex list of a facet store: ``ff ff 02 00 01``, the point count
/// and a second count (P1g), then ``u32be`` 0 (packed) or 1 (every value written).
const VERTEX_LIST_TOKEN: [u8; 5] = [0xFF, 0xFF, 0x02, 0x00, 0x01];
/// Values that a 2-bit slot of the packed form writes; the others repeat.
const SLOT_WRITES: [usize; 4] = [3, 0, 1, 2];

/// The vertex list whose point count is at ``p``, if it has ``count`` points.
fn vertex_list(data: &[u8], mut p: usize, hi: usize, count: usize) -> Option<Vec<[f32; 3]>> {
    let (declared, length) = read_counts(data, p, 2, hi)?;
    if declared[0] as usize != count {
        return None;
    }
    p += length + 4;
    if p > hi {
        return None;
    }
    let slots: Vec<usize> = match data[p - 4..p] {
        [0, 0, 0, 1] => vec![0; count],
        [0, 0, 0, 0] => {
            let table = data[..hi].get(p..p + count.div_ceil(4))?;
            p += table.len();
            let (written, length) = read_counts(data, p, 1, hi)?;
            p += length;
            let slots: Vec<usize> = (0..count)
                .map(|i| usize::from(table[i / 4] >> (2 * (i % 4)) & 3))
                .collect();
            if written[0] as usize != slots.iter().map(|&slot| SLOT_WRITES[slot]).sum::<usize>() {
                return None;
            }
            slots
        }
        _ => return None,
    };
    let written: usize = slots.iter().map(|&slot| SLOT_WRITES[slot]).sum();
    let mut values = data[..hi]
        .get(p..p + 4 * written)?
        .as_chunks::<4>()
        .0
        .iter();
    let mut point = [0f32; 3];
    let mut points = Vec::with_capacity(count);
    for slot in slots {
        for value in &mut point[3 - SLOT_WRITES[slot]..] {
            *value = f32::from_le_bytes(*values.next()?);
        }
        points.push(point);
    }
    Some(points)
}

/// The pool position of each reference value (twin: ``reference_order``).
///
/// The facet node stores its vertices in the order that the references use.
/// That order is read from the first list in ``[lo, hi)`` that has exactly the
/// points of ``pool``; equal points keep the pool's order. Without such a list
/// it is the order by x, y, z ([`lex_rank_map`]).
pub fn reference_order(data: &[u8], lo: usize, hi: usize, pool: &[(f64, f64, f64)]) -> Vec<usize> {
    // ``+ 0.0`` makes -0.0 and 0.0 one key; a NaN never matches.
    let key = |point: [f64; 3]| {
        (!point.iter().any(|value| value.is_nan())).then(|| point.map(|v| (v + 0.0).to_bits()))
    };
    let mut from = lo;
    while let Some(found) = store::find(data, &VERTEX_LIST_TOKEN, from, hi) {
        from = found + 1;
        let start = found + VERTEX_LIST_TOKEN.len();
        let Some(points) = vertex_list(data, start, hi, pool.len()) else {
            continue;
        };
        let mut positions: HashMap<[u64; 3], Vec<usize>> = HashMap::new();
        for (i, &(x, y, z)) in pool.iter().enumerate().rev() {
            if let Some(key) = key([x, y, z]) {
                positions.entry(key).or_default().push(i);
            }
        }
        let order: Vec<usize> = points
            .iter()
            .filter_map(|point| positions.get_mut(&key(point.map(f64::from))?)?.pop())
            .collect();
        if order.len() == pool.len() {
            return order;
        }
    }
    lex_rank_map(pool)
}

/// Split the record's references into its ty sub-loops (the k count
/// bytes delimit them; G2's law, retained by G3) — the twin's
/// :func:`catpart.geometry.facets.record_loops`.
pub fn record_loops(rec: &FacetRecord) -> Vec<&[u32]> {
    let mut loops = Vec::new();
    let mut at = 0usize;
    for &c in &rec.counts {
        loops.push(&rec.refs[at..at + c as usize]);
        at += c as usize;
    }
    loops
}

/// The twin's ``_cross`` — argument order and expression shape
/// verbatim (``a[1]*b[2] - a[2]*b[1]``; no mul_add, spec §2.2).
fn cross(a: (f64, f64, f64), b: (f64, f64, f64)) -> (f64, f64, f64) {
    (
        a.1 * b.2 - a.2 * b.1,
        a.2 * b.0 - a.0 * b.2,
        a.0 * b.1 - a.1 * b.0,
    )
}

/// The twin's ``_sub``.
fn sub(a: (f64, f64, f64), b: (f64, f64, f64)) -> (f64, f64, f64) {
    (a.0 - b.0, a.1 - b.1, a.2 - b.2)
}

/// The decoded triangle soup (G3's export convention) — the twin's
/// :class:`catpart.geometry.facets.TriangleSoup` dataclass (frozen).
#[derive(Debug, Clone, PartialEq)]
pub struct TriangleSoup {
    /// Pool walk positions per triangle.
    pub triangles: Vec<(u32, u32, u32)>,
    /// The degenerate strip triangles skipped (F7).
    pub degenerate_skipped: usize,
    /// Multi-primitive records that the manifold guard (or an empty
    /// emission) declined: parsed geometry that is NOT exported.
    pub extended_refused: usize,
}

/// Decode the pinned facet families to a triangle soup (F3/F4/F5/F7)
/// — the twin's :func:`catpart.geometry.facets.decode_soup`.
///
/// Strips: (r_t, r_{t+1}, r_{t+2}) with the flip on odd t, phase reset
/// per loop. Polygons (0x4c): fan from the first corner. Skips exactly
/// the degenerate strip triangles (repeated vertex or zero cross
/// product — coordinate equality, as in G3's decoder); polygon fans
/// skip only repeated vertices. Repeated references are real geometry.
///
/// THE NUMERIC CONTRACT (spec §2.2): the zero-cross test is tuple
/// equality against ``(0.0, 0.0, 0.0)`` — IEEE-exact component
/// equality on f64 values derived from the once-widened f32
/// coordinates — with the cross-product argument order verbatim.
pub fn decode_soup(pool: &[(f64, f64, f64)], lex: &[usize], scan: &FacetScan) -> TriangleSoup {
    let mut triangles: Vec<(u32, u32, u32)> = Vec::new();
    let mut degenerate = 0usize;
    let mut extended_refused = 0usize;
    for rec in &scan.records {
        if !SOUP_MARKERS.contains(&rec.marker) {
            continue;
        }
        for refs in record_loops(rec) {
            let pts: Vec<usize> = refs.iter().map(|&x| lex[x as usize]).collect();
            if POLY_MARKERS.contains(&rec.marker) {
                for t in 1..pts.len().saturating_sub(1) {
                    let tri = (pts[0] as u32, pts[t] as u32, pts[t + 1] as u32);
                    let (a, b, c) = (
                        pool[tri.0 as usize],
                        pool[tri.1 as usize],
                        pool[tri.2 as usize],
                    );
                    if a == b || b == c || a == c {
                        degenerate += 1;
                        continue;
                    }
                    triangles.push(tri);
                }
            } else {
                for t in 0..pts.len().saturating_sub(2) {
                    let mut tri = (pts[t] as u32, pts[t + 1] as u32, pts[t + 2] as u32);
                    if t % 2 == 1 {
                        tri = (tri.2, tri.1, tri.0);
                    }
                    let (a, b, c) = (
                        pool[tri.0 as usize],
                        pool[tri.1 as usize],
                        pool[tri.2 as usize],
                    );
                    if a == b || b == c || a == c || cross(sub(b, a), sub(c, a)) == (0.0, 0.0, 0.0)
                    {
                        degenerate += 1;
                        continue;
                    }
                    triangles.push(tri);
                }
            }
        }
    }
    if !scan.extended.is_empty() {
        // Multi-primitive records under the composite reader's law: ty
        // independent triangles, then the counts-delimited loops
        // (leading strips, trailing polygons).  A record is emitted whole
        // only when it keeps the assembled mesh manifold.
        let mut guard = EdgeGuard::from_triangles(&triangles);
        for rec in &scan.extended {
            let mut rec_degenerate = 0usize;
            let mut rec_triangles: Vec<(u32, u32, u32)> = Vec::new();
            let mut j = 0usize;
            while j < 3 * rec.triangles as usize {
                let tri = (
                    lex[rec.refs[j] as usize] as u32,
                    lex[rec.refs[j + 1] as usize] as u32,
                    lex[rec.refs[j + 2] as usize] as u32,
                );
                j += 3;
                let (a, b, c) = (
                    pool[tri.0 as usize],
                    pool[tri.1 as usize],
                    pool[tri.2 as usize],
                );
                if a == b || b == c || a == c || cross(sub(b, a), sub(c, a)) == (0.0, 0.0, 0.0) {
                    rec_degenerate += 1;
                    continue;
                }
                rec_triangles.push(tri);
            }
            let mut o = 3 * rec.triangles as usize;
            for (index, &count) in rec.counts.iter().enumerate() {
                let pts: Vec<usize> = rec.refs[o..o + count as usize]
                    .iter()
                    .map(|&x| lex[x as usize])
                    .collect();
                o += count as usize;
                if index < rec.strips as usize {
                    for t in 0..pts.len().saturating_sub(2) {
                        let mut tri = (pts[t] as u32, pts[t + 1] as u32, pts[t + 2] as u32);
                        if t % 2 == 1 {
                            tri = (tri.2, tri.1, tri.0);
                        }
                        let (a, b, c) = (
                            pool[tri.0 as usize],
                            pool[tri.1 as usize],
                            pool[tri.2 as usize],
                        );
                        if a == b
                            || b == c
                            || a == c
                            || cross(sub(b, a), sub(c, a)) == (0.0, 0.0, 0.0)
                        {
                            rec_degenerate += 1;
                            continue;
                        }
                        rec_triangles.push(tri);
                    }
                } else {
                    for t in 1..pts.len().saturating_sub(1) {
                        let tri = (pts[0] as u32, pts[t] as u32, pts[t + 1] as u32);
                        let (a, b, c) = (
                            pool[tri.0 as usize],
                            pool[tri.1 as usize],
                            pool[tri.2 as usize],
                        );
                        if a == b || b == c || a == c {
                            rec_degenerate += 1;
                            continue;
                        }
                        rec_triangles.push(tri);
                    }
                }
            }
            if rec_triangles.is_empty() || !guard.admit(&rec_triangles) {
                extended_refused += 1;
                continue;
            }
            degenerate += rec_degenerate;
            triangles.extend(rec_triangles);
        }
    }
    TriangleSoup {
        triangles,
        degenerate_skipped: degenerate,
        extended_refused,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn references_follow_the_stored_vertex_list() {
        // z runs slowest here, so the order by x, y, z is another one.
        let stored = [
            [0.0, 0.0, -10.0],
            [0.0, 5.0, -10.0],
            [5.0, 0.0, -10.0],
            [0.0; 3],
        ];
        let point = |i: usize| {
            let [x, y, z]: [f32; 3] = stored[i];
            (f64::from(x), f64::from(y), f64::from(z))
        };
        let pool = [point(3), point(1), point(0), point(2)];
        let floats = |values: &[f32]| -> Vec<u8> {
            values
                .iter()
                .flat_map(|value| value.to_le_bytes())
                .collect()
        };
        let mut packed = vec![
            0xFF,
            0xFF,
            0x02,
            0x00,
            0x01,
            4,
            4,
            0,
            0,
            0,
            0,
            0b00_00_11_10,
            9,
        ];
        packed.extend(floats(&[-10.0, 5.0, -10.0, 5.0, 0.0, -10.0, 0.0, 0.0, 0.0]));
        let mut full = vec![0xFF, 0xFF, 0x02, 0x00, 0x01, 4, 4, 0, 0, 0, 1];
        full.extend(floats(stored.as_flattened()));
        for list in [packed, full] {
            let order = |data: &[u8]| reference_order(data, 0, data.len(), &pool);
            assert_eq!(order(&list), [2, 1, 3, 0]);
            for cut in 0..list.len() {
                assert_eq!(order(&list[..cut]), lex_rank_map(&pool));
            }
        }
        assert_ne!(lex_rank_map(&pool), [2, 1, 3, 0]);
    }

    /// The fixture generator's `_facet_record`: 4-byte header, u32le n,
    /// optional 12-byte f32le normal, one count byte (k=1), refs.
    fn facet_record(
        marker: u8,
        normal: Option<(f32, f32, f32)>,
        refs: &[u32],
        width: u8,
    ) -> Vec<u8> {
        let mut rec = vec![0x01, marker, 0x01, 0xFF];
        rec.extend_from_slice(&(refs.len() as u32).to_le_bytes());
        if let Some((x, y, z)) = normal {
            rec.extend_from_slice(&x.to_le_bytes());
            rec.extend_from_slice(&y.to_le_bytes());
            rec.extend_from_slice(&z.to_le_bytes());
        }
        rec.push(refs.len() as u8);
        for &r in refs {
            match width {
                1 => rec.push(r as u8),
                _ => rec.extend_from_slice(&(r as u16).to_be_bytes()),
            }
        }
        rec
    }

    #[test]
    fn strip_headers_mirror_the_regex_scan() {
        // 01 4a 01 ff = a header; 01 50 01 ff (0x50 outside 41-4f) is
        // not; the scan resumes at each match's end (finditer).
        let mut data = vec![0u8; 32];
        data[4..8].copy_from_slice(&[0x01, 0x4a, 0x01, 0xff]);
        data[10..14].copy_from_slice(&[0x01, 0x50, 0x01, 0xff]);
        data[16..20].copy_from_slice(&[0x01, 0x42, 0x01, 0xff]);
        data[20..24].copy_from_slice(&[0x01, 0x4c, 0x01, 0xff]);
        assert_eq!(strip_headers(&data, 0, data.len()), vec![4, 16, 20]);
        // A candidate whose 4 bytes do not fit the window is dropped
        // (finditer endpos semantics: the match must fit the slice).
        assert_eq!(strip_headers(&data, 0, 18), vec![4]);
    }

    #[test]
    fn exact_tiling_wins_and_the_normal_widens_at_load() {
        // A 0x4a record (normal-carrying) with u8 refs tiling exactly
        // to the next header position.
        let rec_bytes = facet_record(0x4A, Some((0.0, 0.0, -1.0)), &[4, 0, 6, 2], 1);
        let mut data = rec_bytes.clone();
        data.extend_from_slice(&[0x00; 8]); // the next record's territory
        let rec = parse_facet_record(&data, 0, 8 + rec_bytes.len(), rec_bytes.len(), 1).unwrap();
        assert_eq!(rec.width, 1);
        assert_eq!(rec.end, rec_bytes.len());
        assert_eq!(rec.refs, vec![4, 0, 6, 2]);
        assert_eq!(rec.normal, Some((0.0, 0.0, -1.0)));
        assert_eq!(rec.header_len, 4);
    }

    #[test]
    fn narrower_width_wins_exact_ties() {
        // Counts laid out so BOTH width parses tile exactly:
        // count bytes [2, 0, 0] + 2 refs. width1 k3 reads [2,0,0]
        // (sum 2 = n), end = base+3+2; width2 k1 reads [2], end =
        // base+1+4 — the same byte. Rank (0,1) < (0,2): the narrower
        // width wins the exact tie (the twin's law).
        let mut data = vec![0x01u8, 0x42, 0x01, 0xFF];
        data.extend_from_slice(&2u32.to_le_bytes());
        data.extend_from_slice(&[2, 0, 0]);
        data.extend_from_slice(&[7, 9]); // the u8 refs
        let body_hi = data.len(); // 13
        let rec = parse_facet_record(&data, 0, body_hi, body_hi, 1).unwrap();
        assert_eq!(rec.width, 1);
        assert_eq!(rec.end, body_hi);
        assert_eq!(rec.refs, vec![7, 9]);
    }

    #[test]
    fn u16be_records_parse_big_endian() {
        // Refs above 255 (the corpus clean-store u16be family): the u8
        // reads all fail the count law, the u16be parse tiles exactly.
        let rec_bytes = facet_record(0x42, None, &[300, 258, 5, 6], 2);
        let mut data = rec_bytes.clone();
        data.extend_from_slice(&[0x00; 4]);
        let rec = parse_facet_record(&data, 0, 4 + rec_bytes.len(), rec_bytes.len(), 1).unwrap();
        assert_eq!(rec.width, 2);
        assert_eq!(rec.refs, vec![300, 258, 5, 6]);
        assert_eq!(rec.end, rec_bytes.len());
    }

    #[test]
    fn a_record_reads_as_many_loops_as_its_type_byte_declares() {
        // Six triangle loops, ty = 6 (the Python twin's test, #1147).
        let refs: Vec<u32> = (0x0100..0x0112).collect();
        let record = |ty: u8| {
            let mut out = vec![0x01u8, 0x42, ty, 0xFF];
            out.extend_from_slice(&18u32.to_le_bytes());
            out.extend_from_slice(&[3; 6]);
            for &r in &refs {
                out.extend_from_slice(&(r as u16).to_be_bytes());
            }
            out
        };
        let data = record(6);
        let rec = parse_facet_record(&data, 0, data.len(), data.len(), 1).unwrap();
        assert_eq!(rec.refs, refs);
        assert_eq!(rec.end, data.len());
        // A type byte that declares another count leaves it unread.
        let data = record(7);
        assert!(parse_facet_record(&data, 0, data.len(), data.len(), 1).is_none());
    }

    #[test]
    fn gap_edge_uses_the_store_width_context() {
        // A cluster-final record whose u16be parse ends BEFORE the body
        // end (gap edge): with prefer=2 the u16be parse wins the
        // tie-break; with prefer=1 the u8 parse wins (the #35
        // correction's composite-store default).
        let wide = facet_record(0x4A, Some((0.0, 0.0, 1.0)), &[300, 258], 2);
        let mut data = wide.clone();
        data.extend_from_slice(&[0x00; 6]); // trailing gap
        let body_hi = wide.len() + 6;
        let rec = parse_facet_record(&data, 0, body_hi, body_hi, 2).unwrap();
        assert_eq!(rec.width, 2);
        assert_eq!(rec.refs, vec![300, 258]);
        let rec_narrow = parse_facet_record(&data, 0, body_hi, body_hi, 1).unwrap();
        assert_eq!(rec_narrow.width, 1);
    }

    #[test]
    fn scan_facets_votes_the_store_width_on_clean_stores() {
        // Three u16be exact-tile records whose u8 misreads all fail
        // the count law (the first ref's high byte poisons every u8
        // count window): the unanimous vote sets prefer=2.
        let mut data = vec![0u8; 128];
        let mut at = 0;
        for marker in [0x42u8, 0x42, 0x42] {
            let rec = facet_record(marker, None, &[300, 258, 5, 6], 2);
            data[at..at + rec.len()].copy_from_slice(&rec);
            at += rec.len();
        }
        let body_hi = at; // the last record tiles exactly to body_hi
        let scan = scan_facets(&data, 0, body_hi, true);
        assert_eq!(scan.candidates, 3);
        assert_eq!(scan.unresolved_candidates, 0);
        assert!(scan.records.iter().all(|rec| rec.width == 2));
        assert!(scan.skipped_markers.is_empty());
    }

    #[test]
    fn scan_facets_walks_header_to_header_and_counts_gaps() {
        // One good record, an unparseable candidate (n > MAX_REFS),
        // then a good record: the walk resumes at the next header and
        // the gap surfaces as unresolved_candidates.
        let mut data = vec![0u8; 96];
        let good = facet_record(0x4A, Some((0.0, 0.0, -1.0)), &[4, 0, 6, 2], 1);
        data[..good.len()].copy_from_slice(&good);
        let mut at = good.len();
        data[at..at + 4].copy_from_slice(&[0x01, 0x44, 0x01, 0xff]);
        data[at + 4..at + 8].copy_from_slice(&[0xff, 0xff, 0xff, 0x7f]); // n > MAX_REFS
        at += 8;
        let good2 = facet_record(0x42, None, &[7, 3, 5, 1], 1);
        data[at..at + good2.len()].copy_from_slice(&good2);
        at += good2.len();
        let scan = scan_facets(&data, 0, at, false);
        // Three candidates (both good records' headers + the bad one),
        // two accepted records, one gap.
        assert_eq!(scan.candidates, 3);
        assert_eq!(scan.records.len(), 2);
        assert_eq!(scan.unresolved_candidates, 1);
        assert!(scan.skipped_markers.is_empty());
    }

    #[test]
    fn skipped_markers_count_outside_exported_families() {
        let mut data = vec![0u8; 64];
        // 0x41 parses (the n == 3*ty byte law satisfied by k=1) but
        // exports nothing: it is not in EXPORTED_MARKERS.
        let rec = facet_record(0x41, None, &[0, 0, 0], 1);
        data[..rec.len()].copy_from_slice(&rec);
        let scan = scan_facets(&data, 0, rec.len(), false);
        assert_eq!(scan.records.len(), 1);
        assert_eq!(scan.skipped_markers.get(&0x41), Some(&1));
    }

    #[test]
    fn lex_rank_map_is_the_stable_lexicographic_order() {
        // The fixture box's pool walk order and GEOMETRY_LEX (the
        // generator's literal): lex[rank] = walk position.
        let pool = [
            (0.0, 0.0, 0.0),
            (20.0, 0.0, 0.0),
            (0.0, 100.0, 0.0),
            (20.0, 100.0, 0.0),
            (0.0, 100.0, 60.0),
            (20.0, 100.0, 60.0),
            (0.0, 0.0, 60.0),
            (20.0, 0.0, 60.0),
        ];
        assert_eq!(lex_rank_map(&pool), vec![0, 6, 2, 4, 1, 7, 3, 5]);
        // Duplicate coordinates keep walk order (stable sort).
        let dup = [(1.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 0.0, 0.0)];
        assert_eq!(lex_rank_map(&dup), vec![1, 0, 2]);
        // -0.0 and 0.0 compare equal in Python's sort (IEEE): ties keep
        // walk order — total_cmp would flip this.
        let signed = [(0.0, 0.0, 0.0), (-0.0, 0.0, 0.0)];
        assert_eq!(lex_rank_map(&signed), vec![0, 1]);
        let signed_rev = [(-0.0, 0.0, 0.0), (0.0, 0.0, 0.0)];
        assert_eq!(lex_rank_map(&signed_rev), vec![0, 1]);
    }

    /// The fixture box's pool walk order + GEOMETRY_LEX, as literals.
    fn box_pool() -> Vec<(f64, f64, f64)> {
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

    #[test]
    fn decode_soup_strips_flip_and_export_real_geometry() {
        // The fixture box's y=0 face as a 0x4a strip over the lex
        // ranks (4, 0, 6, 2): pts = [lex[4], lex[0], lex[6], lex[2]] =
        // [1, 0, 3, 2]; the strip flip on odd t.
        let pool = box_pool();
        let lex = lex_rank_map(&pool);
        let rec = FacetRecord {
            offset: 0,
            marker: 0x4A,
            ty: 1,
            header_len: 4,
            n: 4,
            width: 1,
            counts: vec![4],
            refs: vec![4, 0, 6, 2],
            end: 20,
            normal: Some((0.0, 0.0, -1.0)),
        };
        let scan = FacetScan {
            candidates: 1,
            records: vec![rec],
            unresolved_candidates: 0,
            extended: Vec::new(),
            skipped_markers: BTreeMap::new(),
        };
        let soup = decode_soup(&pool, &lex, &scan);
        assert_eq!(soup.degenerate_skipped, 0);
        assert_eq!(soup.triangles, vec![(1, 0, 3), (2, 3, 0)]);
    }

    #[test]
    fn decode_soup_zero_cross_and_distinct_vertices_skip() {
        // A collinear strip triangle (three DISTINCT pool vertices,
        // exactly-zero cross product) skips on the tuple-equality test;
        // a following real triangle exports. The refs are lex ranks:
        // pool [(0,0,0), (10,0,0), (20,0,0), (0,100,0)] has
        // lex = [0, 3, 1, 2], so refs [0, 2, 3, 1] walk 0,1,2,3.
        let pool = vec![
            (0.0, 0.0, 0.0),
            (10.0, 0.0, 0.0),
            (20.0, 0.0, 0.0),
            (0.0, 100.0, 0.0),
        ];
        let lex = lex_rank_map(&pool);
        assert_eq!(lex, vec![0, 3, 1, 2]);
        let rec = FacetRecord {
            offset: 0,
            marker: 0x4A,
            ty: 1,
            header_len: 4,
            n: 4,
            width: 1,
            counts: vec![4],
            refs: vec![0, 2, 3, 1],
            end: 24,
            normal: Some((0.0, -1.0, 0.0)),
        };
        let scan = FacetScan {
            candidates: 1,
            records: vec![rec],
            unresolved_candidates: 0,
            extended: Vec::new(),
            skipped_markers: BTreeMap::new(),
        };
        let soup = decode_soup(&pool, &lex, &scan);
        // t=0: (0,1,2) collinear -> zero cross -> skipped;
        // t=1: (1,2,3) distinct non-collinear -> flipped -> (3,2,1).
        assert_eq!(soup.degenerate_skipped, 1);
        assert_eq!(soup.triangles, vec![(3, 2, 1)]);
    }

    #[test]
    fn decode_soup_polygon_fans_skip_only_repeated_vertices() {
        // 0x4c ring: fan from the first corner; a collinear fan
        // triangle (zero cross, distinct vertices) is NOT skipped on
        // the polygon path — only repeated vertices are (the twin's
        // asymmetry, F7).
        let pool = vec![(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (20.0, 0.0, 0.0)];
        let lex = lex_rank_map(&pool);
        let rec = FacetRecord {
            offset: 0,
            marker: 0x4C,
            ty: 1,
            header_len: 4,
            n: 3,
            width: 1,
            counts: vec![3],
            refs: vec![0, 1, 2],
            end: 20,
            normal: Some((-1.0, 0.0, 0.0)),
        };
        let scan = FacetScan {
            candidates: 1,
            records: vec![rec],
            unresolved_candidates: 0,
            extended: Vec::new(),
            skipped_markers: BTreeMap::new(),
        };
        let soup = decode_soup(&pool, &lex, &scan);
        assert_eq!(soup.degenerate_skipped, 0);
        assert_eq!(soup.triangles.len(), 1);
    }

    #[test]
    fn record_loops_split_by_the_count_bytes() {
        let rec = FacetRecord {
            offset: 0,
            marker: 0x4A,
            ty: 2,
            header_len: 4,
            n: 5,
            width: 1,
            counts: vec![2, 3],
            refs: vec![9, 8, 7, 6, 5],
            end: 40,
            normal: None,
        };
        assert_eq!(record_loops(&rec), vec![&[9u32, 8][..], &[7u32, 6, 5][..]]);
    }

    /// The P1g count reader (2026-11-18): a u8, or ``ff`` escaping to
    /// u32le; the escaped entry's five bytes move the ref start.
    #[test]
    fn read_counts_escapes_ff_and_reports_the_byte_length() {
        let data = [0xFFu8, 0x10, 0x02, 0x00, 0x00, 0x07, 0x05];
        assert_eq!(read_count(&data, 0), (528, 5));
        assert_eq!(read_counts(&data, 0, 1, data.len()), Some((vec![528], 5)));
        assert_eq!(read_counts(&data, 5, 2, data.len()), Some((vec![7, 5], 2)));
        // A five-byte escape that would run past the limit is refused.
        assert_eq!(read_counts(&data, 0, 1, 4), None);
    }

    /// The multi-primitive discovery mirrors the regex's
    /// leftmost-non-overlapping order: a short match consumes four
    /// bytes, a 5-byte form five, an extended one six; only the 5- and
    /// 6-byte forms are returned.
    #[test]
    fn facet_headers_finds_the_multi_primitive_forms() {
        // short (4) + extended (6) + short (4) + 5-byte (5)
        let mut body = Vec::new();
        body.extend_from_slice(&[0x01, 0x42, 0x01, 0xFF]);
        body.extend_from_slice(&[0x00, 0x00, 0x00, 0x00]);
        let ext_at = body.len();
        body.extend_from_slice(&[0x01, 0x47, 0xC6, 0x4F, 0x02, 0xFF]);
        body.extend_from_slice(&[0x23, 0x04, 0x00, 0x00]);
        body.extend_from_slice(&[0x01, 0x42, 0x01, 0xFF]);
        let five_at = body.len();
        body.extend_from_slice(&[0x01, 0x43, 0x03, 0x02, 0xFF]);
        body.extend_from_slice(&[0x23, 0x04, 0x00, 0x00]);
        assert_eq!(facet_headers(&body, 0, body.len()), vec![ext_at, five_at]);
        // header_len derives the form from the ff position (4/5/6).
        assert_eq!(header_len(&body, 0), Some(4));
        assert_eq!(header_len(&body, ext_at), Some(6));
        assert_eq!(header_len(&body, five_at), Some(5));
    }

    /// A 6-byte extended header is not a record of the short grammar
    /// (its own parser owns it).
    #[test]
    fn parse_facet_record_rejects_the_extended_form() {
        let body = [
            0x01u8, 0x4F, 0x42, 0x25, 0x69, 0xFF, 0xC8, 0x08, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x80, 0x3F,
        ];
        assert!(parse_facet_record(&body, 0, body.len(), body.len(), 1).is_none());
    }

    #[test]
    fn scan_facets_monotonic_advance_handles_gaps_and_body_end() {
        // Interleaved accepted records, unparseable gap candidates, and
        // trailing records ending either at body_hi or before body_hi.
        let r1 = facet_record(0x42, None, &[300, 258, 260], 2);
        let bad = [0x01u8, 0x44, 0x01, 0xFF, 0xFF, 0xFF, 0xFF, 0x7F]; // n > MAX_REFS
        let r2 = facet_record(0x42, None, &[301, 259, 261, 263], 2);
        let gap = [0xAAu8; 6];
        let r3 = facet_record(0x42, None, &[302, 260, 262], 2);

        let mut at_end = Vec::new();
        let o1 = at_end.len();
        at_end.extend_from_slice(&r1);
        at_end.extend_from_slice(&bad);
        let o2 = at_end.len();
        at_end.extend_from_slice(&r2);
        at_end.extend_from_slice(&gap);
        at_end.extend_from_slice(&bad);
        let o3 = at_end.len();
        at_end.extend_from_slice(&r3);

        for clean_store in [false, true] {
            let scan = scan_facets(&at_end, 0, at_end.len(), clean_store);
            assert_eq!(scan.candidates, 5);
            assert_eq!(scan.unresolved_candidates, 2);
            assert_eq!(scan.records.len(), 3);
            assert_eq!(scan.records[0].offset, o1);
            assert_eq!(scan.records[0].end, o1 + r1.len());
            assert_eq!(scan.records[1].offset, o2);
            assert_eq!(scan.records[1].width, if clean_store { 2 } else { 1 });
            assert_eq!(scan.records[2].offset, o3);
            assert_eq!(scan.records[2].end, at_end.len());
        }

        // Trailing gap after the final accepted record: ends before body_hi.
        let mut before_end = at_end.clone();
        before_end.extend_from_slice(&gap);
        for clean_store in [false, true] {
            let scan = scan_facets(&before_end, 0, before_end.len(), clean_store);
            assert_eq!(scan.candidates, 5);
            assert_eq!(scan.unresolved_candidates, 2);
            assert_eq!(scan.records.len(), 3);
            assert_eq!(scan.records[2].offset, o3);
            assert!(scan.records[2].end < before_end.len());
        }
    }

    #[test]
    fn scan_facets_scales_linearly_with_header_count() {
        use std::time::Instant;

        let unit = facet_record(0x42, None, &[0x0100, 0x0102, 0x0104], 2);
        let build = |h: usize| -> Vec<u8> {
            let mut buf = Vec::with_capacity(unit.len() * h);
            for _ in 0..h {
                buf.extend_from_slice(&unit);
            }
            buf
        };
        let small = build(500);
        let large = build(4000);
        // One sample is `scans` scans of `buf`. The sizes are chosen so that
        // both samples read the same number of headers and so take about as
        // long when the scan is linear: a busy machine then preempts one as
        // often as the other. Load only ever adds time, so the fastest of
        // many samples is the scan's own cost.
        let time = |buf: &[u8], scans: usize| -> f64 {
            let t0 = Instant::now();
            for _ in 0..scans {
                let scan = scan_facets(buf, 0, buf.len(), false);
                assert_eq!(scan.records.len(), buf.len() / unit.len());
            }
            t0.elapsed().as_secs_f64()
        };
        let (mut t_small, mut t_large) = (f64::INFINITY, f64::INFINITY);
        for _ in 0..40 {
            t_small = t_small.min(time(&small, 8));
            t_large = t_large.min(time(&large, 1));
        }
        let ratio = t_large / t_small.max(1e-9);
        assert!(
            ratio < 2.0,
            "expected linear scaling: one scan of 4000 headers against 8 scans of 500, got {ratio:.2}x ({t_small:.6}s -> {t_large:.6}s)"
        );
    }

    #[test]
    fn scan_facets_clean_store_voting_modes_and_smallest_k() {
        let exact_w1 = facet_record(0x41, None, &[7, 12, 17], 1);
        let exact_w2 = facet_record(0x41, None, &[0x0100, 0x0102, 0x0104], 2);
        let gap_w2 = facet_record(0x41, None, &[0x0101, 0x0103, 0x0105, 0x0107], 2);
        let gap = [0xAAu8; 6];

        // Pure width-1 store keeps width 1 on gap edge.
        let mut pure_w1 = Vec::new();
        pure_w1.extend_from_slice(&exact_w1);
        pure_w1.extend_from_slice(&exact_w1);
        pure_w1.extend_from_slice(&gap_w2);
        pure_w1.extend_from_slice(&gap);
        for clean in [false, true] {
            let scan = scan_facets(&pure_w1, 0, pure_w1.len(), clean);
            let widths: Vec<u8> = scan.records.iter().map(|r| r.width).collect();
            assert_eq!(widths, vec![1, 1, 1]);
        }

        // Pure width-2 store flips gap edge to width 2 only when clean_store=true.
        let mut pure_w2 = Vec::new();
        pure_w2.extend_from_slice(&exact_w2);
        pure_w2.extend_from_slice(&gap_w2);
        pure_w2.extend_from_slice(&gap);
        pure_w2.extend_from_slice(&exact_w2);
        let scan_clean = scan_facets(&pure_w2, 0, pure_w2.len(), true);
        let scan_default = scan_facets(&pure_w2, 0, pure_w2.len(), false);
        assert_eq!(
            scan_clean
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 2, 2]
        );
        assert_eq!(
            scan_clean.records[1].refs,
            vec![0x0101, 0x0103, 0x0105, 0x0107]
        );
        assert_eq!(
            scan_default
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 1, 2]
        );

        // Mixed-width exact tiles fall back to width 1.
        let mut mixed = Vec::new();
        mixed.extend_from_slice(&exact_w1);
        mixed.extend_from_slice(&exact_w2);
        mixed.extend_from_slice(&gap_w2);
        mixed.extend_from_slice(&gap);
        for clean in [false, true] {
            let scan = scan_facets(&mixed, 0, mixed.len(), clean);
            let widths: Vec<u8> = scan.records.iter().map(|r| r.width).collect();
            assert_eq!(widths, vec![1, 2, 1]);
        }

        // No exact tiles fall back to width 1.
        let mut no_exact = Vec::new();
        no_exact.extend_from_slice(&gap_w2);
        no_exact.extend_from_slice(&gap);
        no_exact.extend_from_slice(&gap_w2);
        no_exact.extend_from_slice(&gap);
        for clean in [false, true] {
            let scan = scan_facets(&no_exact, 0, no_exact.len(), clean);
            let widths: Vec<u8> = scan.records.iter().map(|r| r.width).collect();
            assert_eq!(widths, vec![1, 1]);
        }

        // Smallest-k tie-breaking within a width on a gap edge: k=1 ([3]) beats k=2 ([3, 0]).
        let mut gap_tie = vec![0x01u8, 0x42, 0x01, 0xFF];
        gap_tie.extend_from_slice(&3u32.to_le_bytes());
        gap_tie.extend_from_slice(&[3, 0, 7, 9, 11, 13]);
        gap_tie.extend_from_slice(&gap);
        let rec = parse_facet_record(&gap_tie, 0, gap_tie.len(), gap_tie.len(), 1).unwrap();
        assert_eq!(rec.width, 1);
        assert_eq!(rec.counts, vec![3]);
        assert_eq!(rec.refs, vec![0, 7, 9]);
    }

    #[test]
    fn scan_facets_clean_store_handles_zero_refs_high_ty_and_escaped_counts() {
        let exact_w2 = facet_record(0x42, None, &[0x0100, 0x0102, 0x0104], 2);
        let gap_w2 = facet_record(0x42, None, &[0x0101, 0x0103, 0x0105, 0x0107], 2);
        let gap = [0xAAu8; 6];
        let zero_ref = [0x01u8, 0x42, 0x00, 0xFF, 0, 0, 0, 0];

        // n == 0 gap record inherits prefer=2 on a unanimous w2 clean store.
        let mut body_zero = Vec::new();
        body_zero.extend_from_slice(&exact_w2);
        body_zero.extend_from_slice(&zero_ref);
        body_zero.extend_from_slice(&gap);
        let scan_clean = scan_facets(&body_zero, 0, body_zero.len(), true);
        let scan_default = scan_facets(&body_zero, 0, body_zero.len(), false);
        assert_eq!(
            scan_clean
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 2]
        );
        assert_eq!(scan_clean.records[1].n, 0);
        assert!(scan_clean.records[1].counts.is_empty());
        assert!(scan_clean.records[1].refs.is_empty());
        assert_eq!(
            scan_default
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 1]
        );

        // ty > 4 (6 loops) voting width 2 for a following gap record.
        let ty6_refs: Vec<u32> = (0x0100..0x0112).collect();
        let mut body_ty6 = vec![0x01u8, 0x42, 6, 0xFF];
        body_ty6.extend_from_slice(&18u32.to_le_bytes());
        body_ty6.extend_from_slice(&[3; 6]);
        for &r in &ty6_refs {
            body_ty6.extend_from_slice(&(r as u16).to_be_bytes());
        }
        body_ty6.extend_from_slice(&gap_w2);
        body_ty6.extend_from_slice(&gap);
        let scan_ty6_clean = scan_facets(&body_ty6, 0, body_ty6.len(), true);
        let scan_ty6_default = scan_facets(&body_ty6, 0, body_ty6.len(), false);
        assert_eq!(
            scan_ty6_clean
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 2]
        );
        assert_eq!(scan_ty6_clean.records[0].counts, vec![3; 6]);
        assert_eq!(scan_ty6_clean.records[0].refs, ty6_refs);
        assert_eq!(
            scan_ty6_default
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 1]
        );

        // Escaped-count record (0xff + u32le) voting width 2 for a gap record.
        let esc_refs: Vec<u32> = (0x0100..0x0100 + 300).collect();
        let mut body_esc = vec![0x01u8, 0x42, 0x01, 0xFF];
        body_esc.extend_from_slice(&300u32.to_le_bytes());
        body_esc.push(0xFF);
        body_esc.extend_from_slice(&300u32.to_le_bytes());
        for &r in &esc_refs {
            body_esc.extend_from_slice(&(r as u16).to_be_bytes());
        }
        body_esc.extend_from_slice(&gap_w2);
        body_esc.extend_from_slice(&gap);
        let scan_esc_clean = scan_facets(&body_esc, 0, body_esc.len(), true);
        let scan_esc_default = scan_facets(&body_esc, 0, body_esc.len(), false);
        assert_eq!(
            scan_esc_clean
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 2]
        );
        assert_eq!(scan_esc_clean.records[0].counts, vec![300]);
        assert_eq!(scan_esc_clean.records[0].refs, esc_refs);
        assert_eq!(
            scan_esc_default
                .records
                .iter()
                .map(|r| r.width)
                .collect::<Vec<_>>(),
            vec![2, 1]
        );
    }
}
