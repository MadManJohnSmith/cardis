//! The ``CATSurfacicRep`` face mesh (#1119) — port of
//! ``src/catpart/geometry/face_gp.py``, which states the layout.
#![allow(clippy::suboptimal_flops)]
#![allow(clippy::type_complexity)]

use std::collections::HashSet;

use super::grid::COORD_CEIL;
use super::{mesh, store};

pub const SOURCE: &str = "bagrep-face-gp";

pub const FLAG_FACE_GP: u8 = 0x51;
pub const FLAG_COUNTER_TABLE: u8 = 0x50;

pub const KIND_FACE_GP: u32 = 3;
pub const KIND_COUNTER_TABLE: u32 = 0;

const MAX_FLOATS: u32 = 3_000_000;
const MAX_FACES: u32 = 1_000_000;
/// Strips and fans of one record, and their values.
const MAX_STREAM: u64 = 100_000;

const HEAD_WORDS: usize = 96;
const HEAD_ABS_MAX: f64 = 1e9;
const HEAD_MIN_NONZERO: f64 = 0.5;
const HEAD_MAX_CONST_RUN: usize = 64;

const DENORMAL_MAX: f64 = 1e-30;

const CLASS_RECORDS: [(&[u8], u32); 2] = [(b"CAT3DBagRep", 11), (b"CATSurfacicRep", 14)];

const POINTS_COUNT_AT: usize = 63;
const HEADER_AT: usize = 49;
const NORMAL_AT: usize = 66;
const STREAM_AT_FACEGP: usize = 72;
const STREAM_AT_COUNTER: usize = 66;
/// The zero byte and the graphic attribute that end a face record.
const TAIL_BYTES: usize = 9;

/// One face record; ``length`` is what its own counts give, 0 if they do
/// not fit.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct SubRecord {
    pub flag: u8,
    pub kind: u32,
    pub n_tris: u32,
    pub n_strips: u32,
    pub n_fans: u32,
    pub length: usize,
    pub closed_exact: bool,
    pub indices: Vec<u32>,
    pub triangles: Vec<(u32, u32, u32)>,
    pub normal: Option<[i16; 3]>,
}

#[derive(Debug, Clone, PartialEq)]
pub struct FaceGpScan {
    pub vertices: Vec<(f64, f64, f64)>,
    pub triangles: Vec<(u32, u32, u32)>,
    pub records: usize,
    pub sub_records: usize,
    pub sub_records_gated: usize,
    pub guard_refused: usize,
    pub dedup_dropped: usize,
    pub sub_records_counter: usize,
    pub sub_records_counter_gated: usize,
    pub tri_face_ids: Vec<u32>,
    pub face_meta: std::collections::BTreeMap<u32, FaceMeta>,
    pub declared_faces: usize,
}

#[derive(Debug, Clone, PartialEq)]
pub struct FaceMeta {
    pub source_marker: String,
    pub source_offset: usize,
    pub rgb: (u8, u8, u8),
}

fn u32_le(data: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]])
}

fn f32_wide(data: &[u8], at: usize) -> f64 {
    f32::from_le_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]]) as f64
}

fn normal_at(data: &[u8], at: usize) -> [i16; 3] {
    [0, 2, 4].map(|k| i16::from_le_bytes([data[at + k], data[at + k + 1]]))
}

/// ``n`` u16be values from ``at``.
fn u16s_be(data: &[u8], at: usize, n: usize) -> Vec<u32> {
    (0..n)
        .map(|i| u32::from(u16::from_be_bytes([data[at + 2 * i], data[at + 2 * i + 1]])))
        .collect()
}

fn class_record_spans(data: &[u8]) -> Vec<(usize, usize, bool)> {
    let mut found: Vec<(usize, bool)> = Vec::new();
    for (name, length) in CLASS_RECORDS.iter() {
        let mut pos = 0usize;
        while let Some(hit) = store::find(data, name, pos, data.len()) {
            if hit >= 4 && u32_le(data, hit - 4) == *length {
                found.push((hit - 4, *length == 14));
            }
            pos = hit + 1;
        }
    }
    found.sort_by_key(|&(s, _)| s);
    let mut out = Vec::new();
    for i in 0..found.len() {
        let (start, surfacic) = found[i];
        let end = if i + 1 < found.len() {
            found[i + 1].0
        } else {
            data.len()
        };
        out.push((start, end, surfacic));
    }
    out
}

fn head_gate(head: &[f64]) -> bool {
    let mut nonzero = 0usize;
    let mut previous: Option<f64> = None;
    let mut run = 1usize;
    let mut longest = 1usize;
    for &value in head {
        if !value.is_finite() || value.abs() >= HEAD_ABS_MAX {
            return false;
        }
        if value != 0.0 {
            nonzero += 1;
        }
        match previous {
            Some(prev) if value == prev => {
                run += 1;
                if run > longest {
                    longest = run;
                }
            }
            _ => run = 1,
        }
        previous = Some(value);
    }
    nonzero as f64 >= HEAD_MIN_NONZERO * head.len() as f64 && longest <= HEAD_MAX_CONST_RUN
}

fn word_ok(value: f64) -> bool {
    value.is_finite() && value.abs() <= COORD_CEIL && (value == 0.0 || value.abs() >= DENORMAL_MAX)
}

/// The face record that takes exactly ``[start, end)``.
#[must_use]
pub fn decode_sub_record(data: &[u8], start: usize, end: usize) -> SubRecord {
    let mut sub = read_record(data, start, end);
    sub.closed_exact &= sub.length == end - start;
    sub
}

/// The face record at ``start``, bounded by ``end``. The counts are u32
/// values from the file: the sums are u64 so that they cannot wrap, and
/// every position is compared with ``end`` before it is used.
fn read_record(data: &[u8], start: usize, end: usize) -> SubRecord {
    let end = end.min(data.len());
    if start + HEADER_AT + 16 > end {
        return SubRecord::default();
    }
    let flag = data[start];
    let stream = match flag {
        FLAG_FACE_GP => start + STREAM_AT_FACEGP,
        FLAG_COUNTER_TABLE => start + STREAM_AT_COUNTER,
        _ => {
            return SubRecord {
                flag,
                ..SubRecord::default()
            };
        }
    };
    let header = |k: usize| u32_le(data, start + HEADER_AT + 4 * k);
    let mut sub = SubRecord {
        flag,
        kind: header(0),
        n_tris: header(1),
        n_strips: header(2),
        n_fans: header(3),
        ..SubRecord::default()
    };
    let n_counts = u64::from(sub.n_strips) + u64::from(sub.n_fans);
    let counts_at = stream as u64 + 6 * u64::from(sub.n_tris);
    let values_at = counts_at + 2 * n_counts;
    if n_counts > MAX_STREAM || values_at > end as u64 {
        return sub;
    }
    let counts = u16s_be(data, counts_at as usize, n_counts as usize);
    let n_values: u64 = counts.iter().map(|&count| u64::from(count)).sum();
    let tail = values_at + 2 * n_values;
    if n_values > MAX_STREAM || tail + TAIL_BYTES as u64 > end as u64 {
        return sub;
    }
    let tail = tail as usize;
    sub.indices = u16s_be(data, stream, 3 * sub.n_tris as usize);
    sub.triangles = sub
        .indices
        .as_chunks::<3>()
        .0
        .iter()
        .map(|&[a, b, c]| (a / 3, b / 3, c / 3))
        .collect();
    let values = u16s_be(data, values_at as usize, n_values as usize);
    let mut cursor = 0;
    for (k, &count) in counts.iter().enumerate() {
        let run: Vec<u32> = values[cursor..cursor + count as usize]
            .iter()
            .map(|value| value / 3)
            .collect();
        cursor += count as usize;
        for (w, window) in run.windows(3).enumerate() {
            sub.triangles.push(if k >= sub.n_strips as usize {
                (run[0], window[1], window[2])
            } else if w % 2 == 0 {
                (window[0], window[1], window[2])
            } else {
                (window[1], window[0], window[2])
            });
        }
    }
    sub.indices.extend(values);
    sub.length = tail + TAIL_BYTES - start;
    sub.closed_exact = data[tail] == 0
        && matches!(data[tail + 1], 0x20 | 0x30)
        && data[tail + 4..tail + 6] == [0xff, 0xff];
    sub.normal = (flag == FLAG_FACE_GP).then(|| normal_at(data, start + NORMAL_AT));
    sub
}

fn unit(normal: [i16; 3]) -> bool {
    let squares: f64 = normal.iter().map(|&value| f64::from(value).powi(2)).sum();
    (squares.sqrt() - 32767.0).abs() <= 40.0
}

pub fn gate_sub_record(sub: &SubRecord, n_declared: u32) -> bool {
    let expected = if sub.flag == FLAG_COUNTER_TABLE {
        KIND_COUNTER_TABLE
    } else {
        KIND_FACE_GP
    };
    if !sub.closed_exact || sub.kind != expected {
        return false;
    }
    if sub.triangles.is_empty() {
        return false;
    }
    if sub.indices.iter().any(|&i| i % 3 != 0) {
        return false;
    }
    if sub
        .triangles
        .iter()
        .any(|&(a, b, c)| a >= n_declared || b >= n_declared || c >= n_declared)
    {
        return false;
    }
    if sub
        .triangles
        .iter()
        .any(|&(a, b, c)| a == b || b == c || a == c)
    {
        return false;
    }
    if sub.normal.is_some_and(|normal| !unit(normal)) {
        return false;
    }
    mesh::EdgeGuard::default().admit(&sub.triangles)
}

fn assemble(
    members: &[(Vec<(u32, u32, u32)>, u32, u8, usize, (u8, u8, u8))],
) -> (
    Vec<(u32, u32, u32)>,
    usize,
    usize,
    Vec<u32>,
    std::collections::BTreeMap<u32, FaceMeta>,
) {
    let mut folded: Vec<(u32, u32, u32)> = Vec::new();
    let mut seen: HashSet<(u32, u32, u32)> = HashSet::new();
    let mut guard = mesh::EdgeGuard::default();
    let mut dedup = 0usize;
    let mut refused = 0usize;
    let mut tri_face_ids: Vec<u32> = Vec::new();
    let mut face_meta: std::collections::BTreeMap<u32, FaceMeta> =
        std::collections::BTreeMap::new();
    for (tris, sub_id, flag, sub_start, rgb) in members {
        let mut fresh: Vec<(u32, u32, u32)> = Vec::new();
        for &tri in tris {
            let mut arr = [tri.0, tri.1, tri.2];
            arr.sort();
            let skey = (arr[0], arr[1], arr[2]);
            if seen.contains(&skey) {
                dedup += 1;
                continue;
            }
            fresh.push(tri);
        }
        if !guard.admit(&fresh) {
            refused += 1;
            continue;
        }
        for tri in &fresh {
            let mut arr = [tri.0, tri.1, tri.2];
            arr.sort();
            seen.insert((arr[0], arr[1], arr[2]));
        }
        folded.extend_from_slice(&fresh);
        if !fresh.is_empty() {
            tri_face_ids.extend(std::iter::repeat_n(*sub_id, fresh.len()));
            face_meta.insert(
                *sub_id,
                FaceMeta {
                    source_marker: format!("0x{:02x}", flag),
                    source_offset: *sub_start,
                    rgb: *rgb,
                },
            );
        }
    }
    (folded, dedup, refused, tri_face_ids, face_meta)
}

#[must_use]
pub fn scan_part(data: &[u8]) -> Option<FaceGpScan> {
    let mut scan = FaceGpScan {
        vertices: Vec::new(),
        triangles: Vec::new(),
        records: 0,
        sub_records: 0,
        sub_records_gated: 0,
        guard_refused: 0,
        dedup_dropped: 0,
        sub_records_counter: 0,
        sub_records_counter_gated: 0,
        tri_face_ids: Vec::new(),
        face_meta: std::collections::BTreeMap::new(),
        declared_faces: 0,
    };
    for (start, end, surfacic) in class_record_spans(data) {
        let head = start + POINTS_COUNT_AT;
        if !surfacic || head + 16 > end {
            continue;
        }
        let count = u32_le(data, head);
        let faces = u32_le(data, head + 4);
        let sag = f32_wide(data, head + 12);
        if !count.is_multiple_of(3) || !(9..=MAX_FLOATS).contains(&count) {
            continue;
        }
        if !(1..=MAX_FACES).contains(&faces)
            || u32_le(data, head + 8) != 0
            || !(1e-4 < sag && sag < 10.0)
        {
            continue;
        }
        let normals_at = head + 16 + 4 * count as usize + 5;
        if normals_at > end {
            continue;
        }
        let words: Vec<f64> = (0..count as usize)
            .map(|i| f32_wide(data, head + 16 + 4 * i))
            .collect();
        if !head_gate(&words[..HEAD_WORDS.min(words.len())]) || !words.iter().all(|&w| word_ok(w)) {
            continue;
        }
        if data[normals_at - 5] != 0 {
            continue;
        }
        let n_normals = u32_le(data, normals_at - 4);
        let first = normals_at as u64 + 2 * u64::from(n_normals);
        if !n_normals.is_multiple_of(3) || first >= end as u64 {
            continue;
        }
        let mut cur = first as usize;
        if !(normals_at..cur)
            .step_by(6)
            .all(|at| unit(normal_at(data, at)))
        {
            continue;
        }
        let points: Vec<(f64, f64, f64)> = words
            .as_chunks::<3>()
            .0
            .iter()
            .map(|&[x, y, z]| (x, y, z))
            .collect();
        scan.declared_faces += faces as usize;
        let mut members = Vec::new();
        for _ in 0..faces {
            let sub = read_record(data, cur, end);
            if !sub.closed_exact {
                break;
            }
            let stop = cur + sub.length;
            let counter = usize::from(sub.flag == FLAG_COUNTER_TABLE);
            scan.sub_records += 1;
            scan.sub_records_counter += counter;
            if gate_sub_record(&sub, points.len() as u32) {
                let rgb = (data[stop - 1], data[stop - 2], data[stop - 3]);
                let id = scan.sub_records_gated as u32;
                members.push((sub.triangles, id, sub.flag, cur, rgb));
                scan.sub_records_gated += 1;
                scan.sub_records_counter_gated += counter;
            }
            cur = stop;
        }
        let (folded, dropped, refused, ids, meta) = assemble(&members);
        scan.dedup_dropped += dropped;
        scan.guard_refused += refused;
        if folded.is_empty() {
            continue;
        }
        scan.records += 1;
        let offset = scan.vertices.len() as u32;
        scan.vertices.extend(points);
        scan.triangles.extend(
            folded
                .iter()
                .map(|&(a, b, c)| (a + offset, b + offset, c + offset)),
        );
        scan.tri_face_ids.extend(ids);
        scan.face_meta.extend(meta);
    }
    (!scan.triangles.is_empty()).then_some(scan)
}

#[must_use]
pub fn warning_detail(scan: &FaceGpScan) -> String {
    format!(
        "no surface decoded: the CATSurfacicRep face records decode as one \
         chain (#1119: 0x51 planar and 0x50 curved records, each closed by \
         its graphic attribute); {} gated of {} read of {} declared face \
         record(s) folded into a manifold mesh across {} record stream(s), \
         guard refused {}, duplicate unordered triangles dropped {}; source {SOURCE}",
        scan.sub_records_gated,
        scan.sub_records,
        scan.declared_faces,
        scan.records,
        scan.guard_refused,
        scan.dedup_dropped,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    type Tri = (u16, u16, u16);

    /// One face record; the triangle corners are vertices, the strip and
    /// fan values are raw (``3 * vertex``).
    fn record(flag: u8, tris: &[Tri], strips: &[&[u16]], fans: &[&[u16]]) -> Vec<u8> {
        let planar = flag == FLAG_FACE_GP;
        let mut out = vec![flag];
        out.extend([0x11; 48]);
        let kind = if planar {
            KIND_FACE_GP
        } else {
            KIND_COUNTER_TABLE
        };
        for value in [kind as usize, tris.len(), strips.len(), fans.len()] {
            out.extend((value as u32).to_le_bytes());
        }
        if planar {
            out.extend([4, 0, 0, 0, 0, 0xff, 0x7f]);
        } else {
            out.push(0);
        }
        let runs = || strips.iter().chain(fans);
        let corners = tris.iter().flat_map(|&(a, b, c)| [3 * a, 3 * b, 3 * c]);
        let counts = runs().map(|run| run.len() as u16);
        let values = runs().flat_map(|run| run.iter().copied());
        out.extend(
            corners
                .chain(counts)
                .chain(values)
                .flat_map(u16::to_be_bytes),
        );
        out.extend([0, 0x30, 4, 4, 0xff, 0xff, 0x10, 0x20, 0x30]);
        out
    }

    fn planar(tris: &[Tri]) -> Vec<u8> {
        record(FLAG_FACE_GP, tris, &[], &[])
    }

    fn curved(tris: &[Tri]) -> Vec<u8> {
        record(FLAG_COUNTER_TABLE, tris, &[], &[])
    }

    fn array(points: &[[f32; 3]], faces: usize) -> Vec<u8> {
        let mut out = (3 * points.len() as u32).to_le_bytes().to_vec();
        out.extend((faces as u32).to_le_bytes());
        out.extend([0; 4]);
        out.extend(0.2_f32.to_le_bytes());
        out.extend(points.iter().flatten().flat_map(|word| word.to_le_bytes()));
        out.extend([0; 5]);
        out
    }

    fn span(points: &[[f32; 3]], records: &[Vec<u8>]) -> Vec<u8> {
        let mut out = 14_u32.to_le_bytes().to_vec();
        out.extend(b"CATSurfacicRep");
        out.resize(POINTS_COUNT_AT, 0);
        out.extend(array(points, records.len()));
        out.extend(records.concat());
        out
    }

    fn twelve() -> Vec<[f32; 3]> {
        (0..12)
            .map(|i| [10.0 * i as f32, 5.0 * (i % 3) as f32, 2.0 + i as f32])
            .collect()
    }

    fn whole(raw: &[u8]) -> SubRecord {
        decode_sub_record(raw, 0, raw.len())
    }

    #[test]
    fn the_class_record_framing_spans_both_names() {
        let mut body = 11_u32.to_le_bytes().to_vec();
        body.extend(b"CAT3DBagRep");
        let first = body.len();
        body.extend(span(&twelve(), &[]));
        let second = body.len();
        body.extend(11_u32.to_le_bytes());
        body.extend(b"CAT3DBagRep");
        assert_eq!(
            class_record_spans(&body),
            [
                (0, first, false),
                (first, second, true),
                (second, body.len(), false)
            ]
        );
    }

    #[test]
    fn the_declared_array_starts_one_word_after_the_count() {
        let scan = scan_part(&span(&twelve(), &[planar(&[(0, 1, 2)])])).unwrap();
        assert_eq!(scan.vertices.len(), 12);
        assert_eq!(scan.vertices[0], (0.0, 0.0, 2.0));
        assert_eq!(scan.vertices[11], (110.0, 10.0, 13.0));
    }

    #[test]
    fn the_array_envelope_refuses_junk() {
        let face = || vec![planar(&[(0, 1, 2), (2, 3, 4)])];
        let denormal: Vec<[f32; 3]> = (0..12)
            .map(|i| [1e-40, 2e-40, 3e-40].map(|v| v * i as f32))
            .collect();
        let far: Vec<[f32; 3]> = (0..12).map(|i| [1e6 + i as f32, 0.0, 0.0]).collect();
        assert!(scan_part(&span(&twelve(), &face())).is_some());
        assert!(scan_part(&span(&denormal, &face())).is_none());
        assert!(scan_part(&span(&far, &face())).is_none());
    }

    const FIVE: [(u32, u32, u32); 5] = [(0, 1, 2), (0, 1, 2), (2, 1, 3), (0, 2, 3), (0, 3, 4)];

    #[test]
    fn the_decode_reads_triangles_strips_and_fans() {
        let sub = whole(&record(
            FLAG_FACE_GP,
            &[(0, 1, 2)],
            &[&[0, 3, 6, 9]],
            &[&[0, 6, 9, 12]],
        ));
        assert!(sub.closed_exact);
        assert_eq!(
            (sub.kind, sub.n_tris, sub.n_strips, sub.n_fans),
            (3, 1, 1, 1)
        );
        assert_eq!(sub.triangles, FIVE);
    }

    #[test]
    fn the_closure_is_byte_exact() {
        let mut raw = planar(&[(0, 1, 2), (2, 3, 4)]);
        assert!(whole(&raw).closed_exact);
        let attribute = raw.len() - 8;
        raw[attribute] = 0x31;
        assert!(!whole(&raw).closed_exact);
        raw[attribute] = 0x20;
        assert!(whole(&raw).closed_exact);
        raw.push(0);
        assert!(!whole(&raw).closed_exact);
    }

    #[test]
    fn the_strict_gate_axes() {
        assert!(gate_sub_record(
            &whole(&planar(&[(0, 1, 2), (2, 3, 4)])),
            12
        ));
        // A repeated vertex, a vertex out of range, an edge used three times.
        assert!(!gate_sub_record(&whole(&planar(&[(1, 1, 4)])), 12));
        assert!(!gate_sub_record(&whole(&planar(&[(0, 1, 12)])), 12));
        assert!(!gate_sub_record(
            &whole(&planar(&[(0, 1, 2), (2, 0, 3), (0, 2, 4)])),
            12
        ));
        // A value that is not 3 * vertex.
        let mut raw = planar(&[(0, 1, 2)]);
        raw[STREAM_AT_FACEGP + 5] = 7;
        assert!(whole(&raw).closed_exact);
        assert!(!gate_sub_record(&whole(&raw), 12));
        // A normal that is not of unit length.
        let mut raw = planar(&[(0, 1, 2)]);
        raw[NORMAL_AT + 5] = 0x28;
        assert!(!gate_sub_record(&whole(&raw), 12));
    }

    #[test]
    fn the_assembly_dedup_keeps_the_first_winding() {
        let first = vec![(0, 1, 2), (2, 3, 4)];
        let second = vec![(2, 1, 0), (2, 3, 4)];
        let (folded, dropped, refused, _, _) = assemble(&[
            (first.clone(), 0, FLAG_FACE_GP, 0, (0, 0, 0)),
            (second, 1, FLAG_FACE_GP, 0, (0, 0, 0)),
        ]);
        assert_eq!(dropped, 2);
        assert_eq!(refused, 0);
        assert_eq!(folded, first);
    }

    #[test]
    fn the_assembly_guard_refuses_whole_members() {
        let first = vec![(0, 1, 2), (2, 3, 0), (0, 3, 5)];
        let second = vec![(0, 3, 4)];
        let (folded, dropped, refused, _, _) = assemble(&[
            (first.clone(), 0, FLAG_FACE_GP, 0, (0, 0, 0)),
            (second, 1, FLAG_FACE_GP, 0, (0, 0, 0)),
        ]);
        assert_eq!(folded, first);
        assert_eq!(dropped, 0);
        assert_eq!(refused, 1);
    }

    #[test]
    fn the_scan_folds_the_span_and_offsets_the_second() {
        let other: Vec<[f32; 3]> = (0..12).map(|i| [100.0 + i as f32, i as f32, 2.0]).collect();
        let body = [
            span(&twelve(), &[planar(&[(0, 1, 2), (2, 3, 4)])]),
            span(&other, &[planar(&[(0, 1, 2)])]),
        ]
        .concat();
        let scan = scan_part(&body).unwrap();
        assert_eq!((scan.records, scan.vertices.len()), (2, 24));
        assert_eq!(scan.triangles, [(0, 1, 2), (2, 3, 4), (12, 13, 14)]);
        assert_eq!(scan.tri_face_ids, [0, 0, 1]);
    }

    /// Counts from the file must not wrap, index or allocate past the span.
    #[test]
    fn a_truncated_pattern_refuses_fail_closed() {
        let good = planar(&[(0, 1, 2)]);
        let body = span(&twelve(), std::slice::from_ref(&good));
        assert!(scan_part(&body).is_some());
        for cut in 0..body.len() {
            assert!(scan_part(&body[..cut]).is_none(), "cut at {cut}");
        }
        for counts in [
            [0, 0x8000_0000, 0x8000_0000],
            [0xffff_ffff, 0, 0],
            [0, 0xffff_ffff, 0],
        ] {
            let mut raw = good.clone();
            for (k, count) in counts.iter().enumerate() {
                let at = HEADER_AT + 4 + 4 * k;
                raw[at..at + 4].copy_from_slice(&u32::to_le_bytes(*count));
            }
            assert!(!whole(&raw).closed_exact);
            assert!(scan_part(&span(&twelve(), &[raw])).is_none());
        }
        // Two strips whose counts run past the record.
        let mut raw = record(FLAG_FACE_GP, &[], &[&[0, 3, 6], &[6, 3, 9]], &[]);
        raw[STREAM_AT_FACEGP] = 0xff;
        raw[STREAM_AT_FACEGP + 2] = 0xff;
        assert!(!whole(&raw).closed_exact);
        // More normals than a 32-bit size can hold.
        let mut body = body;
        let normals = POINTS_COUNT_AT + 16 + 4 * 36 + 1;
        body[normals..normals + 4].copy_from_slice(&0xffff_ffff_u32.to_le_bytes());
        assert!(scan_part(&body).is_none());
    }

    #[test]
    fn a_native_color_header_is_a_valid_sub_record() {
        let scan = scan_part(&span(&twelve(), &[planar(&[(0, 1, 2)])])).unwrap();
        assert_eq!(scan.face_meta[&0].rgb, (0x30, 0x20, 0x10));
        assert_eq!(scan.face_meta[&0].source_marker, "0x51");
    }

    #[test]
    fn the_counter_table_law_reads_triangles_and_the_count_table() {
        let raw = record(
            FLAG_COUNTER_TABLE,
            &[(0, 1, 2)],
            &[&[0, 3, 6, 9]],
            &[&[0, 6, 9, 12]],
        );
        let sub = whole(&raw);
        assert!(sub.closed_exact);
        assert_eq!(
            (sub.flag, sub.kind, sub.normal),
            (FLAG_COUNTER_TABLE, 0, None)
        );
        assert_eq!(sub.triangles, FIVE);
    }

    #[test]
    fn the_counter_table_gate_is_the_strict_gate_at_kind_0() {
        let mut raw = curved(&[(0, 1, 2), (2, 3, 4)]);
        assert!(gate_sub_record(&whole(&raw), 12));
        raw[HEADER_AT] = 3;
        assert!(whole(&raw).closed_exact);
        assert!(!gate_sub_record(&whole(&raw), 12));
        assert!(!gate_sub_record(&whole(&curved(&[(0, 1, 12)])), 12));
    }

    #[test]
    fn the_counter_table_folds_into_the_span_scan() {
        let strip = record(FLAG_COUNTER_TABLE, &[(0, 1, 2)], &[&[6, 9, 12, 15]], &[]);
        let body = span(&twelve(), &[strip, planar(&[(0, 1, 2), (2, 3, 4)])]);
        let scan = scan_part(&body).unwrap();
        assert_eq!(
            (
                scan.declared_faces,
                scan.sub_records,
                scan.sub_records_gated
            ),
            (2, 2, 2)
        );
        assert_eq!(
            (scan.sub_records_counter, scan.sub_records_counter_gated),
            (1, 1)
        );
        assert_eq!(scan.triangles, [(0, 1, 2), (2, 3, 4), (4, 3, 5)]);
        assert_eq!(scan.dedup_dropped, 2);
    }

    #[test]
    fn an_interleaved_counter_table_ends_the_face_gp_record() {
        let records = [
            planar(&[(0, 1, 2), (2, 3, 4)]),
            record(FLAG_COUNTER_TABLE, &[], &[&[9, 12, 15]], &[]),
        ];
        let scan = scan_part(&span(&twelve(), &records)).unwrap();
        assert_eq!((scan.sub_records, scan.sub_records_gated), (2, 2));
        assert_eq!(scan.triangles, [(0, 1, 2), (2, 3, 4), (3, 4, 5)]);
    }

    #[test]
    fn a_record_that_does_not_close_ends_the_chain() {
        let mut broken = planar(&[(2, 3, 4)]);
        let attribute = broken.len() - 8;
        broken[attribute] = 0;
        let records = [planar(&[(0, 1, 2)]), broken, planar(&[(4, 5, 6)])];
        let scan = scan_part(&span(&twelve(), &records)).unwrap();
        assert_eq!((scan.declared_faces, scan.sub_records), (3, 1));
        assert_eq!(scan.triangles, [(0, 1, 2)]);
    }
}
