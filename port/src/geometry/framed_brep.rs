//! Length-framed ``CATPrtCont`` B-rep adapter: frame it and hand it to
//! ``e5_planar`` — port of ``src/catpart/geometry/framed_brep.py``.

use std::collections::HashSet;

use crate::geometry::e5_planar::{self, PlanarBodyMesh, Records};
use crate::geometry::grid;

const A_FAMILY_BASE: u8 = 0xA4;
const B_FAMILY_BASE: u8 = 0xB1;
const MAX_WIDTH: u8 = 4;
const MIN_CHAIN: usize = 3;
const MAX_PAYLOAD: usize = 1 << 20;
const MAX_RECORDS: usize = 200_000;
const MAX_ID: u32 = 1 << 24;
const MOST_BEFORE: i64 = 8;

const FRAMED_LINK: u8 = 0x60;
const FRAMED_BODY: u8 = 0x61;
const FRAMED_FACE: u8 = 0x5F;
const FRAMED_LOOP: u8 = 0x62;
const FRAMED_EDGE: u8 = 0x5E;
const FRAMED_PARAMETER: u8 = 0x06;
const FRAMED_LINE: u8 = 0x18;
const FRAMED_ARC: u8 = 0x19;
const FRAMED_ELLIPSE: u8 = 0x1A;
const FRAMED_PLANE: u8 = 0x27;
const FRAMED_CYLINDER: u8 = 0x28;
const FRAMED_FILLET: u8 = 0x37;

fn e5_class(cls: u8) -> Option<u8> {
    Some(match cls {
        FRAMED_LINK => e5_planar::LINK,
        FRAMED_BODY => e5_planar::BODY,
        FRAMED_FACE => e5_planar::FACE,
        FRAMED_LOOP => e5_planar::LOOP,
        FRAMED_EDGE => e5_planar::EDGE_USE,
        FRAMED_PARAMETER => e5_planar::PARAMETER,
        FRAMED_LINE => e5_planar::PCURVE,
        FRAMED_ARC => e5_planar::ARC_PCURVE,
        FRAMED_ELLIPSE => e5_planar::ELLIPSE_PCURVE,
        0x23..=0x25 => e5_planar::CIRCLE_CURVE,
        FRAMED_PLANE => e5_planar::PLANE,
        FRAMED_CYLINDER => e5_planar::CYLINDER,
        0x29 => e5_planar::CONE,
        0x2A => e5_planar::SPHERE,
        0x2B => e5_planar::TORUS,
        0x2C => e5_planar::EXTRUSION,
        FRAMED_FILLET => e5_planar::FILLET,
        _ => return None,
    })
}

fn is_topology_class(cls: u8) -> bool {
    matches!(
        cls,
        FRAMED_LINK | FRAMED_BODY | FRAMED_FACE | FRAMED_LOOP | FRAMED_EDGE
    )
}

fn is_flag(b: u8) -> bool {
    matches!(b, 0x03 | 0x13 | 0x83)
}

fn compact(value: u32) -> Vec<u8> {
    let bytes = value.to_le_bytes();
    match value {
        0..0x80 => vec![0x80 + bytes[0]],
        0x80..0x100 => vec![0x08, bytes[0]],
        0x100..0x10000 => vec![0x18, bytes[0], bytes[1]],
        _ => vec![0x38, bytes[0], bytes[1], bytes[2]],
    }
}

fn read_token(payload: &[u8], offset: usize) -> Option<(u32, usize)> {
    let &tag = payload.get(offset)?;
    let mut pos = offset + 1;
    if tag >= 0x80 {
        return Some((u32::from(tag - 0x80), pos));
    }
    if (tag & !0x38) != 0 || (tag & 0x38) == 0 {
        return None;
    }
    let mut value = 0u32;
    for (bit, shift) in [(0x08u8, 0u32), (0x10, 8), (0x20, 16)] {
        if (tag & bit) != 0 {
            let &b = payload.get(pos)?;
            value |= u32::from(b) << shift;
            pos += 1;
        }
    }
    Some((value, pos))
}

fn read_references(payload: &[u8]) -> Option<(Vec<u32>, usize)> {
    let &first = payload.first()?;
    if first < 0x80 {
        return None;
    }
    let count = usize::from(first - 0x80);
    let mut offset = 1usize;
    let mut refs = Vec::with_capacity(count);
    for _ in 0..count {
        let (value, next) = read_token(payload, offset)?;
        refs.push(value);
        offset = next;
    }
    Some((refs, offset))
}

fn read_signed(data: &[u8], at: usize) -> Option<(i64, usize)> {
    let &first = data.get(at)?;
    let mut pos = at + 1;
    let size: i64 = if (first & 1) != 0 {
        i64::from(first >> 2)
    } else {
        let width = usize::from(first >> 2);
        if !(1..=usize::from(MAX_WIDTH)).contains(&width) || pos + width > data.len() {
            return None;
        }
        let mut buf = [0u8; 8];
        buf[..width].copy_from_slice(&data[pos..pos + width]);
        pos += width;
        i64::from_le_bytes(buf)
    };
    let val = if (first & 2) != 0 { -size - 1 } else { size };
    Some((val, pos))
}

fn read_le_token(bytes: &[u8]) -> u32 {
    let mut buf = [0u8; 4];
    buf[..bytes.len()].copy_from_slice(bytes);
    u32::from_le_bytes(buf)
}

struct RawFrame {
    id: u32,
    cls: u8,
    payload: usize,
    end: usize,
}

fn parse_frame(data: &[u8], pos: usize, hi: usize) -> Option<RawFrame> {
    if pos + 4 > hi {
        return None;
    }
    let byte0 = data[pos];
    if byte0 > A_FAMILY_BASE && byte0 <= A_FAMILY_BASE + MAX_WIDTH {
        let width = usize::from(byte0 - A_FAMILY_BASE);
        if pos + 7 + width > hi || !is_flag(data[pos + 1]) {
            return None;
        }
        let payload_len =
            u32::from_le_bytes([data[pos + 3], data[pos + 4], data[pos + 5], data[pos + 6]])
                as usize;
        if payload_len > MAX_PAYLOAD {
            return None;
        }
        let payload = pos + 7 + width;
        let end = payload.checked_add(payload_len)?;
        if end > hi {
            return None;
        }
        let id = read_le_token(&data[pos + 7..payload]);
        return Some(RawFrame {
            id,
            cls: data[pos + 2],
            payload,
            end,
        });
    }
    if byte0 > B_FAMILY_BASE && byte0 <= B_FAMILY_BASE + MAX_WIDTH {
        let width = usize::from(byte0 - B_FAMILY_BASE);
        if pos + 4 + width > hi || !is_flag(data[pos + 1]) {
            return None;
        }
        let payload_len = usize::from(data[pos + 3]);
        let payload = pos + 4 + width;
        let end = payload + payload_len;
        if end > hi {
            return None;
        }
        let id = read_le_token(&data[pos + 4..payload]);
        return Some(RawFrame {
            id,
            cls: data[pos + 2],
            payload,
            end,
        });
    }
    None
}

fn walk_frames(data: &[u8], lo: usize, hi: usize) -> Option<Vec<RawFrame>> {
    let mut frames: Vec<RawFrame> = Vec::new();
    let mut pos = lo;
    while pos + 8 <= hi {
        let Some(first) = parse_frame(data, pos, hi) else {
            pos += 1;
            continue;
        };
        let mut cur = first.end;
        let mut run = vec![first];
        while cur < hi {
            let Some(nxt) = parse_frame(data, cur, hi) else {
                break;
            };
            cur = nxt.end;
            run.push(nxt);
            if frames.len() + run.len() > MAX_RECORDS {
                return None;
            }
        }
        if run.len() >= MIN_CHAIN {
            frames.extend(run);
            pos = cur;
        } else {
            pos += 1;
        }
    }
    Some(frames)
}

fn translate_body_tail(count: usize, tail: &[u8]) -> Option<Vec<u8>> {
    let (head, at) = read_token(tail, 0)?;
    if head as usize != count || count >= 0x80 {
        return None;
    }
    let rest = &tail[at..];
    if rest.len() == 2 * (count + 2) {
        let mut out = compact(count as u32);
        out.extend_from_slice(rest);
        return Some(out);
    }
    let (side, side_end) = read_signed(rest, 0)?;
    if rest.len() != side_end + 2 * count + 1 {
        return None;
    }
    let side_i16 = i16::try_from(side).ok()?;
    let mut out = compact(count as u32);
    out.extend_from_slice(&side_i16.to_le_bytes());
    out.extend_from_slice(&rest[side_end..side_end + 2 * count]);
    out.extend_from_slice(&[0, 0]);
    Some(out)
}

fn translate_face_tail(tail: &[u8]) -> Option<Vec<u8>> {
    if matches!(
        tail,
        b"\x01\x00" | b"\xff\xff" | b"\x01\x00\x00" | b"\xff\xff\x00"
    ) {
        return Some(tail.to_vec());
    }
    if tail.len() == 1 {
        let (val, end) = read_signed(tail, 0)?;
        if end == 1 {
            return match val {
                1 => Some(b"\x01\x00".to_vec()),
                -1 => Some(b"\xff\xff".to_vec()),
                _ => None,
            };
        }
    }
    None
}

fn translate_loop_tail(count: usize, tail: &[u8]) -> Option<Vec<u8>> {
    let (edges_u32, at) = read_token(tail, 0)?;
    let edges = edges_u32 as usize;
    if 2 * edges != count && 2 * edges + 1 != count {
        return None;
    }
    if edges >= 0x80 {
        return None;
    }
    let rest = &tail[at..];
    let has_surface = count == 2 * edges + 1;
    let pad: &[u8] = if has_surface { &[0; 6] } else { &[0; 4] };
    if rest.len() >= 2 + 6 * edges && matches!(&rest[..2], b"\x01\x00" | b"\xff\xff") {
        let expected = if has_surface { 8 } else { 6 } + 6 * edges;
        if rest.len() == expected {
            let mut out = compact(edges as u32);
            out.extend_from_slice(rest);
            return Some(out);
        }
        let whole = i16::from_le_bytes([rest[0], rest[1]]);
        let mut out = compact(edges as u32);
        out.extend_from_slice(&1i16.to_le_bytes());
        for i in 0..edges {
            let off = 2 + 6 * i + 4;
            let s = i16::from_le_bytes([rest[off], rest[off + 1]]);
            let u = whole.checked_mul(s)?;
            out.extend_from_slice(&1i16.to_le_bytes());
            out.extend_from_slice(&1i16.to_le_bytes());
            out.extend_from_slice(&u.to_le_bytes());
        }
        out.extend_from_slice(pad);
        return Some(out);
    }
    let mut pos = 0usize;
    let mut whole = 1i64;
    for idx in 0..3 {
        let (number, next) = read_signed(rest, pos)?;
        if idx == 0 {
            whole = number;
        }
        pos = next;
    }
    if !matches!(whole, 1 | -1) || rest.len() < pos + 6 * edges {
        return None;
    }
    let whole_i16 = whole as i16;
    let mut out = compact(edges as u32);
    out.extend_from_slice(&1i16.to_le_bytes());
    for i in 0..edges {
        let off = pos + 6 * i;
        let a = i16::from_le_bytes([rest[off + 2], rest[off + 3]]);
        let b = i16::from_le_bytes([rest[off + 4], rest[off + 5]]);
        let u = whole_i16.checked_mul(a)?.checked_mul(b)?;
        out.extend_from_slice(&1i16.to_le_bytes());
        out.extend_from_slice(&1i16.to_le_bytes());
        out.extend_from_slice(&u.to_le_bytes());
    }
    out.extend_from_slice(pad);
    Some(out)
}

fn translate_parameter_tail(count: usize, tail: &[u8]) -> Option<Vec<u8>> {
    let (head, mut at) = read_token(tail, 0)?;
    if head as usize != count {
        return None;
    }
    let count_u32 = u32::try_from(count).ok()?;
    if tail.len() - at == 12 * count {
        let mut out = Vec::with_capacity(4 + 12 * count);
        out.extend_from_slice(&count_u32.to_le_bytes());
        out.extend_from_slice(&tail[at..]);
        return Some(out);
    }
    let mut out = Vec::with_capacity(4 + 12 * count);
    out.extend_from_slice(&count_u32.to_le_bytes());
    for _ in 0..count {
        if at + 8 >= tail.len() {
            return None;
        }
        let (mark, next) = read_signed(tail, at + 8)?;
        if mark < -MOST_BEFORE {
            return None;
        }
        let mark_i32 = i32::try_from(mark).ok()?;
        out.extend_from_slice(&tail[at..at + 8]);
        out.extend_from_slice(&mark_i32.to_le_bytes());
        at = next;
    }
    if at != tail.len() {
        return None;
    }
    Some(out)
}

fn translate_line_tail(tail: &[u8]) -> Option<Vec<u8>> {
    if tail.len() == 48 || tail.len() == 64 {
        return Some(tail.to_vec());
    }
    let (kind, body): (u16, &[u8]) = if matches!(tail.len(), 25 | 49) && (tail[0] & 3) == 1 {
        (u16::from(tail[0] >> 2), &tail[1..])
    } else if matches!(tail.len(), 26 | 50) {
        (u16::from_le_bytes([tail[0], tail[1]]), &tail[2..])
    } else {
        return None;
    };
    if kind == 0 && body.len() == 48 {
        return Some(body.to_vec());
    }
    if !matches!(kind, 1 | 2) || body.len() != 24 {
        return None;
    }
    let fixed = f64::from_le_bytes(body[0..8].try_into().ok()?);
    let low = f64::from_le_bytes(body[8..16].try_into().ok()?);
    let high = f64::from_le_bytes(body[16..24].try_into().ok()?);
    let vals = if kind == 1 {
        [fixed, 0.0, 0.0, 1.0, low, high]
    } else {
        [0.0, fixed, 1.0, 0.0, low, high]
    };
    let mut out = Vec::with_capacity(48);
    for v in vals {
        out.extend_from_slice(&v.to_le_bytes());
    }
    Some(out)
}

fn translate_short_conic(tail: &[u8], count: usize) -> Option<Vec<u8>> {
    let ones_variants: [&[u8]; 3] = [&[1, 0, 0, 0, 1, 0, 0, 0], &[0x05, 0x05], &[]];
    for ones in ones_variants {
        let at = 16 + ones.len();
        let end = at + 8 * count;
        if tail.len() < end + 9 || &tail[16..at] != ones {
            continue;
        }
        let mut head = Vec::with_capacity(end + 16);
        head.extend_from_slice(&tail[..16]);
        head.extend_from_slice(&1u32.to_le_bytes());
        head.extend_from_slice(&1u32.to_le_bytes());
        head.extend_from_slice(&tail[at..end]);
        let one = tail[end];
        let rest = tail.len() - end;
        if one == 1 && rest == 9 {
            head.extend_from_slice(&1.0f64.to_le_bytes());
            head.extend_from_slice(&tail[tail.len() - 8..]);
            return Some(head);
        }
        if one == 0 && rest == 17 {
            head.extend_from_slice(&tail[end + 1..]);
            return Some(head);
        }
        if rest == 16 {
            let val = f64::from_le_bytes(tail[end..end + 8].try_into().ok()?);
            if (val - 1.0).abs() <= 1e-9 {
                head.extend_from_slice(&tail[end..]);
                return Some(head);
            }
        }
    }
    None
}

fn translate_cylinder_tail(tail: &[u8]) -> Option<Vec<u8>> {
    if matches!(tail.len(), 128 | 136) {
        return Some(tail.to_vec());
    }
    if tail.len() < 25 || tail[24] > 0x3F {
        return None;
    }
    let absent = tail[24];
    let count = 6 - (absent.count_ones() as usize) + 5;
    let end = 25 + 8 * count;
    if tail.len() <= end || tail[end] > 7 {
        return None;
    }
    let extra_count = 3 - (tail[end].count_ones() as usize);
    if tail.len() != end + 1 + 8 * extra_count {
        return None;
    }
    let mut vals_pos = 25usize;
    let next_f64 = |pos: &mut usize| -> Option<f64> {
        let v = f64::from_le_bytes(tail[*pos..*pos + 8].try_into().ok()?);
        *pos += 8;
        Some(v)
    };
    let mut axes = [0.0f64; 6];
    for (bit, slot) in axes.iter_mut().enumerate() {
        if ((absent >> bit) & 1) == 0 {
            *slot = next_f64(&mut vals_pos)?;
        }
    }
    let radius = next_f64(&mut vals_pos)?;
    let mut limits = [0.0f64; 4];
    for slot in &mut limits {
        *slot = next_f64(&mut vals_pos)?;
    }
    let mut extra_pos = end + 1;
    let flag = tail[end];
    let turn = if (flag & 1) != 0 {
        1.0
    } else {
        next_f64(&mut extra_pos)?
    };
    let second = if (flag & 2) != 0 {
        1.0
    } else {
        next_f64(&mut extra_pos)?
    };
    let mut out = Vec::with_capacity(128);
    out.extend_from_slice(&tail[..24]);
    for v in axes {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&radius.to_le_bytes());
    for v in limits {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&turn.to_le_bytes());
    out.extend_from_slice(&second.to_le_bytes());
    Some(out)
}

fn translate_tail(cls: u8, count: usize, tail: &[u8]) -> Option<Vec<u8>> {
    match cls {
        FRAMED_LINK => tail.is_empty().then(Vec::new),
        FRAMED_BODY => translate_body_tail(count, tail),
        FRAMED_FACE => translate_face_tail(tail),
        FRAMED_LOOP => translate_loop_tail(count, tail),
        FRAMED_PARAMETER => translate_parameter_tail(count, tail),
        FRAMED_LINE => translate_line_tail(tail),
        FRAMED_ARC => {
            if matches!(tail.len(), 56 | 64) {
                Some(tail.to_vec())
            } else {
                translate_short_conic(tail, 3)
            }
        }
        FRAMED_ELLIPSE => {
            if matches!(tail.len(), 72 | 80) {
                Some(tail.to_vec())
            } else {
                translate_short_conic(tail, 5)
            }
        }
        FRAMED_CYLINDER => translate_cylinder_tail(tail),
        FRAMED_FILLET => {
            if tail.len() >= 2 {
                Some(tail.to_vec())
            } else {
                Some(b"\x01\x00".to_vec())
            }
        }
        _ => Some(tail.to_vec()),
    }
}

/// ``(id, e5_class, e5_payload)`` of framed ``CATPrtCont`` B-rep records in
/// file order, or ``None``.
pub(crate) fn frame_records(data: &[u8]) -> Option<Vec<(u32, u8, Vec<u8>)>> {
    let mut raw: Vec<(u32, u8, &[u8])> = Vec::new();
    let mut raw_ids: HashSet<u32> = HashSet::new();
    for (lo, hi) in grid::regions(data) {
        let frames = walk_frames(data, lo, hi)?;
        for frame in frames {
            if frame.id >= MAX_ID || !raw_ids.insert(frame.id) {
                return None;
            }
            raw.push((frame.id, frame.cls, &data[frame.payload..frame.end]));
        }
    }
    if !raw.iter().any(|(_, cls, _)| *cls == FRAMED_BODY) {
        return None;
    }

    let mut records: Vec<(u32, u8, Vec<u8>)> = Vec::new();
    for (rid, cls, payload) in raw {
        let Some(e5_cls) = e5_class(cls) else {
            continue;
        };
        let Some((refs, tail_off)) = read_references(payload) else {
            if is_topology_class(cls) {
                return None;
            }
            continue;
        };
        if refs.iter().any(|r| !raw_ids.contains(r)) {
            if is_topology_class(cls) {
                return None;
            }
            continue;
        }
        let Some(tail) = translate_tail(cls, refs.len(), &payload[tail_off..]) else {
            if is_topology_class(cls) {
                return None;
            }
            continue;
        };
        let mut reencoded = compact(u32::try_from(refs.len()).ok()?);
        for r in refs {
            reencoded.extend(compact(r));
        }
        reencoded.extend(tail);
        records.push((rid, e5_cls, reencoded));
    }

    (!records.is_empty()).then_some(records)
}

/// Decode the largest linked framed B-rep body in ``CATPrtCont``, or ``None``.
pub(crate) fn decode(data: &[u8]) -> Option<PlanarBodyMesh> {
    let framed = frame_records(data)?;
    e5_planar::decode_records(&Records {
        order: framed.iter().map(|record| record.0).collect(),
        map: framed
            .iter()
            .map(|(id, class, payload)| (*id, (*class, payload.as_slice())))
            .collect(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn seven_reference_token_forms_decode() {
        // 0x80+v, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38
        let payload = [
            0x88, // 8 refs
            0x85, // 5
            0x08, 0x90, // 0x90
            0x10, 0x02, // 0x0200
            0x18, 0x34, 0x12, // 0x1234
            0x20, 0x03, // 0x030000
            0x28, 0x07, 0x04, // 0x040007
            0x30, 0x05, 0x06, // 0x060500
            0x38, 0x01, 0x02, 0x03, // 0x030201
        ];
        let (refs, end) = read_references(&payload).unwrap();
        assert_eq!(end, payload.len());
        assert_eq!(
            refs,
            vec![
                5, 0x90, 0x0200, 0x1234, 0x030000, 0x040007, 0x060500, 0x030201
            ]
        );
    }

    #[test]
    fn malformed_reference_token_fails_closed() {
        assert!(read_references(&[]).is_none());
        assert!(read_references(&[0x01]).is_none());
        assert!(read_references(&[0x81, 0x00]).is_none());
        assert!(read_references(&[0x81, 0x40]).is_none());
        assert!(read_references(&[0x81, 0x28, 0x01]).is_none());
    }
}
