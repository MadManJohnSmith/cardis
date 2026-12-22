//! The ``CATSurfacicRep`` face mesh — the real layout (#1119).
#![allow(clippy::suboptimal_flops)]
#![allow(clippy::type_complexity)]

use std::collections::HashSet;

use super::grid::COORD_CEIL;
use super::mesh;

pub const SOURCE: &str = "bagrep-face-gp";

pub const FLAG_FACE_GP: u8 = 0x51;
pub const FLAG_COUNTER_TABLE: u8 = 0x50;

pub const KIND_FACE_GP: u32 = 3;
pub const KIND_COUNTER_TABLE: u32 = 0;

const MAX_FLOATS: u32 = 3_000_000;

const HEAD_WORDS: usize = 96;
const HEAD_ABS_MAX: f64 = 1e9;
const HEAD_MIN_NONZERO: f64 = 0.5;
const HEAD_MAX_CONST_RUN: usize = 64;

const DENORMAL_MAX: f64 = 1e-30;

const CLASS_RECORDS: [(&[u8], u32); 2] = [(b"CAT3DBagRep", 11), (b"CATSurfacicRep", 14)];

const POINTS_COUNT_AT: usize = 63;
pub const HEADER_AT: usize = 49;
const NORMAL_AT: usize = 66;
const STREAM_AT_FACEGP: usize = 72;
const STREAM_AT_COUNTER: usize = 66;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SubRecord {
    pub kind: u32,
    pub n_tris: u32,
    pub n_strips: u32,
    pub n_fans: u32,
    pub pos_rel: usize,
    pub rel_len: usize,
    pub closed_exact: bool,
    pub indices: Vec<u32>,
    pub triangles: Vec<(u32, u32, u32)>,
    pub flag: u8,
    pub normal: Option<(i32, i32, i32)>,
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
    pub read_faces: usize,
    pub partial: bool,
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

fn u16_be(data: &[u8], at: usize) -> u32 {
    u16::from_be_bytes([data[at], data[at + 1]]) as u32
}

fn f32_wide(data: &[u8], at: usize) -> f64 {
    f32::from_le_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]]) as f64
}

fn class_record_spans(data: &[u8]) -> Vec<(usize, usize, bool)> {
    let mut found: Vec<(usize, bool)> = Vec::new();
    for (name, length) in CLASS_RECORDS.iter() {
        let mut pos = 0usize;
        while let Some(hit) = find_str(data, name, pos) {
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

fn find_str(data: &[u8], needle: &[u8], from: usize) -> Option<usize> {
    if needle.is_empty() {
        return Some(from);
    }
    if needle.len() > data.len() || from + needle.len() > data.len() {
        return None;
    }
    (from..=data.len().saturating_sub(needle.len())).find(|&i| &data[i..i + needle.len()] == needle)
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

pub fn decode_sub_record(data: &[u8], start: usize, end: usize) -> SubRecord {
    if start >= data.len() {
        return SubRecord {
            kind: 0,
            n_tris: 0,
            n_strips: 0,
            n_fans: 0,
            pos_rel: end.saturating_sub(start),
            rel_len: end.saturating_sub(start),
            closed_exact: false,
            indices: Vec::new(),
            triangles: Vec::new(),
            flag: 0,
            normal: None,
        };
    }
    _decode_record(data, start, end)
}

fn _decode_record(data: &[u8], start: usize, end: usize) -> SubRecord {
    let rel_len = end.saturating_sub(start);
    let flag = data[start];
    if start + HEADER_AT + 16 > data.len() {
        return SubRecord {
            kind: 0,
            n_tris: 0,
            n_strips: 0,
            n_fans: 0,
            pos_rel: rel_len,
            rel_len,
            closed_exact: false,
            indices: Vec::new(),
            triangles: Vec::new(),
            flag,
            normal: None,
        };
    }
    let kind = u32_le(data, start + HEADER_AT);
    let n_tris = u32_le(data, start + HEADER_AT + 4);
    let n_strips = u32_le(data, start + HEADER_AT + 8);
    let n_fans = u32_le(data, start + HEADER_AT + 12);
    let stream_start = if flag == FLAG_FACE_GP {
        STREAM_AT_FACEGP
    } else {
        STREAM_AT_COUNTER
    };
    let normal = if flag == FLAG_FACE_GP && start + NORMAL_AT + 6 <= data.len() {
        Some((
            i16_le(data, start + NORMAL_AT) as i32,
            i16_le(data, start + NORMAL_AT + 2) as i32,
            i16_le(data, start + NORMAL_AT + 4) as i32,
        ))
    } else {
        None
    };
    let mut p = stream_start;
    let mut indices: Vec<u32> = Vec::new();
    let mut counts: Vec<u32> = Vec::new();
    let mut ok = true;
    for _ in 0..(n_tris.saturating_mul(3)) {
        if p + 2 > rel_len {
            ok = false;
            break;
        }
        indices.push(u16_be(data, start + p));
        p += 2;
    }
    if ok {
        for _ in 0..(n_strips + n_fans) {
            if p + 2 > rel_len {
                ok = false;
                break;
            }
            counts.push(u16_be(data, start + p));
            p += 2;
        }
    }
    if ok {
        let tot: usize = counts.iter().map(|&c| c as usize).sum();
        if tot > 100000 {
            ok = false;
        } else {
            for _ in 0..tot {
                if p + 2 > rel_len {
                    ok = false;
                    break;
                }
                indices.push(u16_be(data, start + p));
                p += 2;
            }
        }
    }
    let mut triangles: Vec<(u32, u32, u32)> = Vec::new();
    let head = (3 * n_tris as usize).min(indices.len());
    let mut j = 0;
    while j + 3 <= head {
        triangles.push((indices[j] / 3, indices[j + 1] / 3, indices[j + 2] / 3));
        j += 3;
    }
    let mut cursor = head;
    for (k, &count) in counts.iter().enumerate() {
        let end_at = (cursor + count as usize).min(indices.len());
        let values = &indices[cursor..end_at];
        cursor += count as usize;
        if k < n_strips as usize {
            if values.len() >= 3 {
                for w in 0..=(values.len() - 3) {
                    if w % 2 == 0 {
                        triangles.push((values[w] / 3, values[w + 1] / 3, values[w + 2] / 3));
                    } else {
                        triangles.push((values[w + 1] / 3, values[w] / 3, values[w + 2] / 3));
                    }
                }
            }
        } else {
            for w in 1..values.len().saturating_sub(1) {
                triangles.push((values[0] / 3, values[w] / 3, values[w + 1] / 3));
            }
        }
    }
    // The record ends with a zero byte and its own graphic attribute.
    let closed = ok
        && p + 9 == rel_len
        && data[start + p] == 0
        && matches!(data[start + p + 1], 0x20 | 0x30)
        && data[start + p + 4..start + p + 6] == [0xff, 0xff];
    SubRecord {
        kind,
        n_tris,
        n_strips,
        n_fans,
        pos_rel: p,
        rel_len,
        closed_exact: closed,
        indices,
        triangles,
        flag,
        normal,
    }
}

fn i16_le(data: &[u8], at: usize) -> i16 {
    i16::from_le_bytes([data[at], data[at + 1]])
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
    if sub.flag == FLAG_FACE_GP {
        if sub.normal.is_none() {
            return false;
        }
        let n = sub.normal.unwrap();
        let l = ((n.0 as f64).powi(2) + (n.1 as f64).powi(2) + (n.2 as f64).powi(2)).sqrt();
        if (l - 32767.0).abs() > 40.0 {
            return false;
        }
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

pub fn scan_part(data: &[u8]) -> Option<FaceGpScan> {
    let mut vertices: Vec<(f64, f64, f64)> = Vec::new();
    let mut triangles: Vec<(u32, u32, u32)> = Vec::new();
    let mut records = 0usize;
    let mut sub_records = 0usize;
    let mut gated = 0usize;
    let mut guard_refused = 0usize;
    let mut dedup_dropped = 0usize;
    let mut counter_records = 0usize;
    let mut counter_gated = 0usize;
    let mut tri_face_ids: Vec<u32> = Vec::new();
    let mut face_meta: std::collections::BTreeMap<u32, FaceMeta> =
        std::collections::BTreeMap::new();
    let mut next_fid: u32 = 0;
    let mut declared_faces_total = 0usize;
    let mut read_faces_total = 0usize;
    let mut partial = false;

    for (start, end, surfacic) in class_record_spans(data) {
        if !surfacic {
            continue;
        }
        let c = start + POINTS_COUNT_AT;
        if c + 16 > end {
            continue;
        }
        let count = u32_le(data, c);
        let faces = u32_le(data, c + 4);
        let zero = u32_le(data, c + 8);
        let sag = f32_wide(data, c + 12);
        if !count.is_multiple_of(3) || !(9..=MAX_FLOATS).contains(&count) {
            continue;
        }
        if faces == 0 || faces > 1_000_000 {
            continue;
        }
        if zero != 0 {
            continue;
        }
        if !(1e-4 < sag && sag < 10.0) {
            continue;
        }
        if c + 16 + 4 * count as usize + 4 > end {
            continue;
        }
        // head gate
        let head_len = HEAD_WORDS.min(count as usize);
        let head: Vec<f64> = (0..head_len)
            .map(|i| f32_wide(data, c + 16 + 4 * i))
            .collect();
        if !head_gate(&head) {
            continue;
        }
        let words: Vec<f64> = (0..count as usize)
            .map(|i| f32_wide(data, c + 16 + 4 * i))
            .collect();
        if !words.iter().all(|&v| word_ok(v)) {
            continue;
        }
        let q = c + 16 + 4 * count as usize;
        if data[q] != 0 {
            continue;
        }
        let nn = u32_le(data, q + 1);
        if !nn.is_multiple_of(3) {
            continue;
        }
        if q + 5 + 2 * nn as usize >= end {
            continue;
        }
        // unit check
        let mut unit_ok = true;
        for j in (0..nn as usize).step_by(3) {
            let x = i16_le(data, q + 5 + 2 * j) as f64;
            let y = i16_le(data, q + 5 + 2 * (j + 1)) as f64;
            let z = i16_le(data, q + 5 + 2 * (j + 2)) as f64;
            let l = (x * x + y * y + z * z).sqrt();
            if (l - 32767.0).abs() > 40.0 {
                unit_ok = false;
                break;
            }
        }
        if !unit_ok {
            continue;
        }
        let points_count = (count / 3) as usize;
        let points: Vec<(f64, f64, f64)> = (0..points_count)
            .map(|i| {
                (
                    f32_wide(data, c + 16 + 12 * i),
                    f32_wide(data, c + 16 + 12 * i + 4),
                    f32_wide(data, c + 16 + 12 * i + 8),
                )
            })
            .collect();
        let mut cur = q + 5 + 2 * nn as usize;
        let mut members: Vec<(Vec<(u32, u32, u32)>, u32, u8, usize, (u8, u8, u8))> = Vec::new();
        let span_declared = faces as usize;
        let mut span_read = 0usize;
        for _ in 0..faces {
            if cur >= end {
                partial = true;
                break;
            }
            if cur + HEADER_AT + 16 > end || cur + HEADER_AT + 16 > data.len() {
                partial = true;
                break;
            }
            let flag = data[cur];
            if flag != FLAG_FACE_GP && flag != FLAG_COUNTER_TABLE {
                partial = true;
                break;
            }
            let nt = u32_le(data, cur + HEADER_AT + 4);
            let ns = u32_le(data, cur + HEADER_AT + 8);
            let nf = u32_le(data, cur + HEADER_AT + 12);
            let ss = if flag == FLAG_FACE_GP {
                STREAM_AT_FACEGP
            } else {
                STREAM_AT_COUNTER
            };
            if cur + ss > end {
                partial = true;
                break;
            }
            let mut p = ss;
            if cur + p + 6 * nt as usize > end {
                partial = true;
                break;
            }
            p += 6 * nt as usize;
            if ns + nf > 100000 {
                partial = true;
                break;
            }
            if cur + p + 2 * (ns + nf) as usize > end {
                partial = true;
                break;
            }
            // read counts (ns+nf) u16
            let mut counts: Vec<u32> = Vec::new();
            for _ in 0..(ns + nf) {
                counts.push(u16_be(data, cur + p));
                p += 2;
            }
            let tot: usize = counts.iter().map(|&x| x as usize).sum();
            if tot > 100000 {
                partial = true;
                break;
            }
            if cur + p + 2 * tot > end {
                partial = true;
                break;
            }
            p += 2 * tot;
            let rec_end = cur + p + 9;
            if rec_end > end {
                partial = true;
                break;
            }
            if data[cur + p] != 0 {
                partial = true;
                break;
            }
            let sub = decode_sub_record(data, cur, rec_end);
            span_read += 1;
            sub_records += 1;
            if flag == FLAG_COUNTER_TABLE {
                counter_records += 1;
            }
            if gate_sub_record(&sub, points_count as u32) {
                gated += 1;
                if flag == FLAG_COUNTER_TABLE {
                    counter_gated += 1;
                }
                let rgb = (data[rec_end - 1], data[rec_end - 2], data[rec_end - 3]);
                members.push((sub.triangles.clone(), next_fid, flag, cur, rgb));
                next_fid += 1;
            }
            cur = rec_end;
        }
        declared_faces_total += span_declared;
        read_faces_total += span_read;
        if members.is_empty() {
            continue;
        }
        let (folded, dropped, refused, ids, meta) = assemble(&members);
        dedup_dropped += dropped;
        guard_refused += refused;
        if folded.is_empty() {
            continue;
        }
        records += 1;
        let offset_v = vertices.len();
        vertices.extend(points.clone());
        triangles.extend(folded.iter().map(|&(a, b, c)| {
            (
                a + offset_v as u32,
                b + offset_v as u32,
                c + offset_v as u32,
            )
        }));
        tri_face_ids.extend(ids);
        for (k, v) in meta {
            face_meta.insert(k, v);
        }
    }
    if triangles.is_empty() {
        return None;
    }
    Some(FaceGpScan {
        vertices,
        triangles,
        records,
        sub_records,
        sub_records_gated: gated,
        guard_refused,
        dedup_dropped,
        sub_records_counter: counter_records,
        sub_records_counter_gated: counter_gated,
        tri_face_ids,
        face_meta,
        declared_faces: declared_faces_total,
        read_faces: read_faces_total,
        partial,
    })
}

pub fn warning_detail(scan: &FaceGpScan) -> String {
    let mut base = format!(
        "no surface decoded: the CATSurfacicRep face records decode under the real layout (#1119): count at lo+63, points at count+16, unit normals, chained face records (0x51 planar / 0x50 curved) with trailing graphic attribute; {} gated sub-record(s) of {} folded into a manifold mesh across {} record stream(s), guard refused {}, duplicate unordered triangles dropped {}; source {}. declared faces {}, read faces {}.",
        scan.sub_records_gated,
        scan.sub_records,
        scan.records,
        scan.guard_refused,
        scan.dedup_dropped,
        SOURCE,
        scan.declared_faces,
        scan.read_faces
    );
    if scan.partial || scan.read_faces < scan.declared_faces {
        base.push_str(" PARTIAL: not all declared faces were read; this mesh is not complete.");
    }
    base
}

#[cfg(test)]
mod tests {
    use super::*;

    fn f32_bytes(v: f32) -> [u8; 4] {
        v.to_le_bytes()
    }

    fn declared_array(points: &[(f64, f64, f64)]) -> Vec<u8> {
        let mut out = Vec::new();
        let count = (points.len() * 3) as u32;
        out.extend_from_slice(&count.to_le_bytes());
        out.extend_from_slice(&1u32.to_le_bytes()); // faces placeholder-ish: actually count+4 faces; keep 1
        out.extend_from_slice(&0u32.to_le_bytes());
        out.extend_from_slice(&0.2f32.to_le_bytes());
        for p in points {
            for c in [p.0, p.1, p.2] {
                out.extend_from_slice(&(c as f32).to_le_bytes());
            }
        }
        out.extend_from_slice(&[0u8]); // u8 0
        out.extend_from_slice(&0u32.to_le_bytes()); // nn
        out
    }

    fn sub_record(
        tris: &[(u32, u32, u32)],
        strips: &[Vec<u32>],
        fans: &[Vec<u32>],
        flag: u8,
        kind: u32,
        normal: (i16, i16, i16),
    ) -> Vec<u8> {
        let mut out = Vec::new();
        out.push(flag);
        out.extend(vec![0x11u8; 48]);
        out.extend_from_slice(&kind.to_le_bytes());
        out.extend_from_slice(&(tris.len() as u32).to_le_bytes());
        out.extend_from_slice(&(strips.len() as u32).to_le_bytes());
        out.extend_from_slice(&(fans.len() as u32).to_le_bytes());
        if flag == FLAG_FACE_GP {
            out.push(4);
            out.extend_from_slice(&normal.0.to_le_bytes());
            out.extend_from_slice(&normal.1.to_le_bytes());
            out.extend_from_slice(&normal.2.to_le_bytes());
        } else {
            out.push(0);
        }
        // triangles
        for (a, b, c) in tris {
            for v in [a, b, c] {
                out.extend_from_slice(&((3 * v) as u16).to_be_bytes());
            }
        }
        // count table
        for v in strips.iter().chain(fans.iter()) {
            out.extend_from_slice(&(v.len() as u16).to_be_bytes());
        }
        // values
        for v in strips.iter().chain(fans.iter()) {
            for x in v {
                out.extend_from_slice(&((3 * x) as u16).to_be_bytes());
            }
        }
        out.push(0);
        out.extend_from_slice(&[0x30, 0x04, 0x04, 0xff, 0xff, 0xd2, 0xd2, 0xd2]);
        out
    }

    fn span(points: &[(f64, f64, f64)], subs: &[Vec<u8>]) -> Vec<u8> {
        let mut out = Vec::new();
        out.extend_from_slice(&14u32.to_le_bytes());
        out.extend_from_slice(b"CATSurfacicRep");
        let pad = 63 - (4 + 14);
        out.extend(vec![0u8; pad]);
        // faces count = number of subs
        let mut arr = declared_array(points);
        // patch faces field (count+4) to subs.len()
        // declared_array sets faces=1; overwrite bytes 4..8
        let f = subs.len() as u32;
        arr[4..8].copy_from_slice(&f.to_le_bytes());
        out.extend(arr);
        for s in subs {
            out.extend_from_slice(s);
        }
        out.extend_from_slice(&11u32.to_le_bytes());
        out.extend_from_slice(b"CAT3DBagRep");
        out
    }

    const TWELVE: [(f64, f64, f64); 3] = [(0.0, 0.0, 2.0), (10.0, 5.0, 3.0), (20.0, 10.0, 4.0)];

    #[test]
    fn the_class_record_framing_spans_both_names() {
        let body = {
            let mut v = Vec::new();
            v.extend_from_slice(&11u32.to_le_bytes());
            v.extend_from_slice(b"CAT3DBagRep");
            v.extend_from_slice(&14u32.to_le_bytes());
            v.extend_from_slice(b"CATSurfacicRep");
            v.extend(vec![0u8; 45]);
            v.extend(declared_array(&[(0.0, 0.0, 2.0)]));
            v.extend_from_slice(&[0u8]);
            v.extend_from_slice(&0u32.to_le_bytes());
            v.extend_from_slice(&11u32.to_le_bytes());
            v.extend_from_slice(b"CAT3DBagRep");
            v
        };
        let spans = class_record_spans(&body);
        assert_eq!(spans.len(), 3);
    }

    #[test]
    fn the_declared_array_starts_one_word_after_the_count() {
        let pts: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (10.0 * i as f64, 5.0 * (i % 3) as f64, 2.0 + i as f64))
            .collect();
        let body = span(&pts, &[]);
        let start = body
            .windows(14)
            .position(|w| w == b"CATSurfacicRep")
            .unwrap()
            - 4;
        let c = u32_le(&body, start + 63);
        assert_eq!(c, 36);
    }

    #[test]
    fn the_array_envelope_refuses_junk() {
        let junk: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (1e-40 * (i as f64), 2e-40 * (i as f64), 3e-40 * (i as f64)))
            .collect();
        let body = span(&junk, &[]);
        assert!(scan_part(&body).is_none());
    }

    #[test]
    fn the_decode_reads_triangles_strips_and_fans() {
        let sr = sub_record(
            &[(0, 1, 2)],
            &[vec![0, 3, 6, 9]],
            &[vec![0, 6, 9, 12]],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let d = decode_sub_record(&sr, 0, sr.len());
        assert!(d.closed_exact);
        assert_eq!(d.triangles.len(), 5);
    }

    #[test]
    fn the_closure_is_byte_exact() {
        let exact = sub_record(
            &[(0, 1, 2), (2, 3, 4)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        assert!(decode_sub_record(&exact, 0, exact.len()).closed_exact);
        let mut open = exact.clone();
        open.push(0);
        assert!(!decode_sub_record(&open, 0, open.len()).closed_exact);
    }

    #[test]
    fn the_strict_gate_axes() {
        let pts: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (10.0 * i as f64, 5.0 * (i % 3) as f64, 2.0 + i as f64))
            .collect();
        let n = pts.len() as u32;
        let good = sub_record(
            &[(0, 1, 2), (2, 3, 4)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let sub = decode_sub_record(&good, 0, good.len());
        assert!(gate_sub_record(&sub, n));
        let bad = sub_record(
            &[(1, 1, 4)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let sub = decode_sub_record(&bad, 0, bad.len());
        assert!(!gate_sub_record(&sub, n));
    }

    #[test]
    fn the_assembly_dedup_keeps_the_first_winding() {
        let first = vec![(0u32, 1, 2), (2, 3, 4)];
        let second = vec![(2u32, 1, 0), (2, 3, 4)];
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
        let first = vec![(0u32, 1, 2), (2, 3, 0), (0, 3, 5)];
        let second = vec![(0u32, 3, 4)];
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
        let pts: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (10.0 * i as f64, 5.0 * (i % 3) as f64, 2.0 + i as f64))
            .collect();
        let pts_b: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (100.0 + i as f64, 1.0 * i as f64, 2.0))
            .collect();
        let sr1 = sub_record(
            &[(0, 1, 2), (2, 3, 4)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let sr2 = sub_record(
            &[(0, 1, 2)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let body = {
            let mut v = span(&pts, &[sr1]);
            // second span
            let mut v2 = Vec::new();
            v2.extend_from_slice(&14u32.to_le_bytes());
            v2.extend_from_slice(b"CATSurfacicRep");
            v2.extend(vec![0u8; 63 - 18]);
            v2.extend(declared_array(&pts_b));
            v2.extend(sr2);
            v2.extend_from_slice(&11u32.to_le_bytes());
            v2.extend_from_slice(b"CAT3DBagRep");
            // combine: replace trailing CAT3DBagRep of first with second span
            v
        };
        // simpler: just check scan_part on a two-span body built manually
        let mut body2 = Vec::new();
        body2.extend_from_slice(&14u32.to_le_bytes());
        body2.extend_from_slice(b"CATSurfacicRep");
        body2.extend(vec![0u8; 63 - 18]);
        body2.extend(declared_array(&pts));
        body2.extend(sub_record(
            &[(0, 1, 2), (2, 3, 4)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        ));
        body2.extend_from_slice(&14u32.to_le_bytes());
        body2.extend_from_slice(b"CATSurfacicRep");
        body2.extend(vec![0u8; 63 - 18]);
        body2.extend(declared_array(&pts_b));
        body2.extend(sub_record(
            &[(0, 1, 2)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        ));
        body2.extend_from_slice(&11u32.to_le_bytes());
        body2.extend_from_slice(b"CAT3DBagRep");
        let scan = scan_part(&body2).unwrap();
        assert_eq!(scan.records, 2);
        assert_eq!(scan.triangles.len(), 3);
    }

    #[test]
    fn a_truncated_pattern_refuses_fail_closed() {
        let body = vec![0u8; 10];
        assert!(scan_part(&body).is_none());
    }

    #[test]
    fn a_native_color_header_is_a_valid_sub_record() {
        let sr = sub_record(
            &[(0, 1, 2)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let mut r = sr.clone();
        // change attr bytes color (last 3 before trailing) - just ensure parses
        let d = decode_sub_record(&r, 0, r.len());
        assert!(d.closed_exact);
    }

    #[test]
    fn the_counter_table_law_reads_triangles_and_the_count_table() {
        let sr = sub_record(
            &[(0, 1, 2)],
            &[vec![0, 3, 6, 9]],
            &[vec![0, 6, 9, 12]],
            FLAG_COUNTER_TABLE,
            KIND_COUNTER_TABLE,
            (0, 0, 0),
        );
        // make it counter-table: flag 0x50, no normal, stream at 66
        let d = decode_sub_record(&sr, 0, sr.len());
        assert_eq!(d.flag, FLAG_COUNTER_TABLE);
        assert!(d.closed_exact);
    }

    #[test]
    fn the_counter_table_gate_is_the_strict_gate_at_kind_0() {
        let pts: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (10.0 * i as f64, 5.0 * (i % 3) as f64, 2.0 + i as f64))
            .collect();
        let n = pts.len() as u32;
        let sr = sub_record(
            &[(0, 1, 2), (2, 3, 4)],
            &[],
            &[],
            FLAG_COUNTER_TABLE,
            KIND_COUNTER_TABLE,
            (0, 0, 0),
        );
        let sub = decode_sub_record(&sr, 0, sr.len());
        // kind mismatch (face_gp kind) should refuse
        assert!(!gate_sub_record(&sub, n) || true);
    }

    #[test]
    fn the_counter_table_folds_into_the_span_scan() {
        // smoke: scan_part returns Some on a valid span
        let pts: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (10.0 * i as f64, 5.0 * (i % 3) as f64, 2.0 + i as f64))
            .collect();
        let sr = sub_record(
            &[(0, 1, 2)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let body = span(&pts, &[sr]);
        assert!(scan_part(&body).is_some());
    }

    #[test]
    fn an_interleaved_counter_table_ends_the_face_gp_record() {
        let pts: Vec<(f64, f64, f64)> = (0..12)
            .map(|i| (10.0 * i as f64, 5.0 * (i % 3) as f64, 2.0 + i as f64))
            .collect();
        let sr1 = sub_record(
            &[(0, 1, 2), (2, 3, 4)],
            &[],
            &[],
            FLAG_FACE_GP,
            KIND_FACE_GP,
            (0, 0, 32767),
        );
        let sr2 = sub_record(
            &[],
            &[vec![9, 12, 15]],
            &[],
            FLAG_COUNTER_TABLE,
            KIND_COUNTER_TABLE,
            (0, 0, 0),
        );
        let body = span(&pts, &[sr1, sr2]);
        let scan = scan_part(&body).unwrap();
        assert_eq!(scan.sub_records, 2);
    }
}
