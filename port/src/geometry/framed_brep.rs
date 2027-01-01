//! Length-framed ``CATPrtCont`` B-rep solid decoder and ``e5_planar`` adapter —
//! port of ``src/catpart/brep/framed_solid.py`` +
//! ``src/catpart/geometry/framed_brep.py``.
//!
//! Older CATIA V5 parts without an E5 store keep their exact B-rep topology and
//! geometry in length-framed ``CATPrtCont`` records (``0xB2..=0xB5`` short
//! headers and ``0xA5..=0xA8`` long headers), in either the ``by_id`` or
//! ``by_position`` dialect.  This module reads those records into E5-compatible
//! payloads, adapts them for :mod:`crate::geometry::e5_planar`, and hands them
//! to :func:`e5_planar::decode_records`.
//!
//! Evidence: ``docs/evidence/2026-12-23-dyn-935-framed-solids.md``.
#![allow(clippy::suboptimal_flops)]
// The loops and the negated comparisons are the twin's (NaN fails a law as it
// does there).
#![allow(
    clippy::neg_cmp_op_on_partial_ord,
    clippy::needless_range_loop,
    clippy::type_complexity
)]

use crate::sort::SharedSort;
use std::collections::{HashMap, HashSet};

use crate::bytes::{f64_le, i16_le, i32_le, u32_le};
use crate::geometry::e5_planar::{self, PlanarBodyMesh, Records};
use crate::geometry::e5_tokens::{self, TagMode};
use crate::geometry::grid;
use crate::geometry::stored_mesh;
use crate::geometry::stored_solid;

const BODY: u16 = 0x1F4;
const EDGE: u16 = 0x1FF;
const FACE: u16 = 0x200;
const CELL: u16 = 0x201;
const SHELL: u16 = 0x208;
const LOOP: u16 = 0x209;
const LUMP: u16 = 0x20D;
const CURVE: u16 = 0x1BF;
const PARAMETER: u16 = 0x0E;

const FRAMED_EDGE: u8 = 0x5E;
const FRAMED_LINE: u8 = 0x18;
const FRAMED_PARAMETER: u8 = 0x06;

const MIN_RUN: usize = 4;
const WIDEST: usize = 4;
const MAX_DEGREE: usize = 15;
const FAR: f64 = 1e7;
const MOST_BEFORE: i64 = 8;
const BEFORE_MARK: i32 = i32::MIN;
const AFTER_MARK: i32 = i32::MAX;
const MAX_WRAPPER_HOPS: usize = 4;
const MAX_CURVE_LIMIT_HOPS: usize = 16;

fn e5_class(framed_class: u8) -> Option<u16> {
    Some(match framed_class {
        0x5B => BODY,
        0x65 => LUMP,
        0x60 => CELL,
        0x61 => SHELL,
        0x5F => FACE,
        0x62 => LOOP,
        0x5E => EDGE,
        0x23..=0x25 => CURVE,
        0x06 => PARAMETER,
        0x18 => 0x96,
        0x19 => 0x97,
        0x1A => 0x98,
        0x20 => 0xA0,
        0x21 => 0xAA,
        0x0E => 0x82,
        0x15 => 0x78,
        0x16 => 0x82,
        0x27 => 0xC8,
        0x28 => 0xC9,
        0x29 => 0xCA,
        0x2A => 0xCB,
        0x2B => 0xCC,
        0x2C => 0xD2,
        0x2D => 0xD3,
        0x2E => 0xD4,
        0x30 => 0xD6,
        0x31 => 0xD7,
        0x32 => 0xD8,
        0x34 => 0xE7,
        0x37 => 0xF1,
        0x38 => 0xF2,
        0x39 => 0xF3,
        0x3B => 0xD4,
        0x3D => 0x3D,
        0x40 => 0xF4,
        _ => return None,
    })
}

fn fixed_ref_count(record_class: u8) -> Option<usize> {
    Some(match record_class {
        0x18 | 0x19 | 0x1A | 0x20 | 0x21 | 0x2C | 0x2D | 0x2E | 0x31 => 1,
        0x30 => 2,
        _ => return None,
    })
}

fn has_no_refs(record_class: u8) -> bool {
    matches!(
        record_class,
        0x0E | 0x15 | 0x16 | 0x27 | 0x28 | 0x29 | 0x2A | 0x2B | 0x32 | 0x34 | 0x39
    )
}

fn is_first_only(record_class: u8) -> bool {
    matches!(record_class, 0x30 | 0x38 | 0x3B | 0x40)
}

fn is_wrapper_surface(cls_low: u8) -> bool {
    matches!(cls_low, 0xD4 | 0xD6 | 0xF2 | 0xF4)
}

fn is_pcurve_class(cls_low: u8) -> bool {
    matches!(cls_low, 0x96 | 0x97 | 0x98 | 0x9B | 0xA0 | 0xAA)
}

fn read_uint_le(bytes: &[u8]) -> u32 {
    let mut val = 0u32;
    for (i, &b) in bytes.iter().enumerate() {
        val |= u32::from(b) << (8 * i);
    }
    val
}

fn signed(data: &[u8], mut at: usize) -> Option<(i64, usize)> {
    if at >= data.len() {
        return None;
    }
    let first = data[at];
    at += 1;
    let size: i64 = if first & 1 != 0 {
        i64::from(first >> 2)
    } else {
        let width = usize::from(first >> 2);
        if !(1..=WIDEST).contains(&width) || at + width > data.len() {
            return None;
        }
        let mut raw = 0u64;
        for i in 0..width {
            raw |= u64::from(data[at + i]) << (8 * i);
        }
        at += width;
        raw as i64
    };
    let val = if first & 2 != 0 { -size - 1 } else { size };
    Some((val, at))
}

fn named_count(count: usize) -> Vec<u8> {
    if count < 0x80 {
        vec![0x80 + count as u8]
    } else {
        let mut out = Vec::with_capacity(5);
        out.push(0x78);
        out.extend_from_slice(&(count as u32).to_le_bytes());
        out
    }
}

fn named(ids: &[u32]) -> Vec<u8> {
    let mut out = named_count(ids.len());
    out.reserve(5 * ids.len());
    for &id in ids {
        out.push(0x78);
        out.extend_from_slice(&id.to_le_bytes());
    }
    out
}

/// Token, class, start, end of one length-framed record.
type Frame = (u32, u8, usize, usize);

fn frame_at(data: &[u8], at: usize, limit: usize) -> Option<Frame> {
    if at + 5 > limit || !matches!(data[at + 1], 0x03 | 0x13 | 0x83) {
        return None;
    }
    let family = data[at];
    let (size, width) = if (0xA5..=0xA8).contains(&family) {
        (4usize, usize::from(family - 0xA4))
    } else if (0xB2..=0xB5).contains(&family) {
        (1usize, usize::from(family - 0xB1))
    } else {
        return None;
    };
    let start = at + 3 + size + width;
    if start > limit {
        return None;
    }
    let body_len = read_uint_le(&data[at + 3..at + 3 + size]) as usize;
    let end = start.checked_add(body_len)?;
    if end > limit {
        return None;
    }
    let token = read_uint_le(&data[at + 3 + size..start]);
    Some((token, data[at + 2], start, end))
}

fn runs_with_blocks(data: &[u8], blocks: &[(usize, String)]) -> Vec<Vec<Frame>> {
    let mut out = Vec::new();
    for (low, high) in grid::regions_with_blocks(data, blocks) {
        let mut at = low;
        while at < high {
            let mut run = Vec::new();
            let mut step = at;
            while let Some(f) = frame_at(data, step, high) {
                step = f.3;
                run.push(f);
            }
            if run.len() >= MIN_RUN {
                out.push(run);
                at = step;
            } else {
                at += 1;
            }
        }
    }
    out
}

fn places_for_run(data: &[u8], run: &[Frame]) -> Option<Vec<i64>> {
    let mut place = 0i64;
    let mut places = Vec::with_capacity(run.len());
    let mut unique = HashSet::with_capacity(run.len());
    for &(_token, record_class, start, _end) in run {
        let mut found_step: Option<i64> = None;
        for width in 1..=4usize {
            let Some(head) = start.checked_sub(width) else {
                continue;
            };
            let short =
                head >= 4 && data[head - 4] == 0xB1 + width as u8 && data[head - 2] == record_class;
            let long =
                head >= 7 && data[head - 7] == 0xA4 + width as u8 && data[head - 5] == record_class;
            if (short || long)
                && let Some((step, consumed)) = signed(&data[head..start], 0)
                && consumed == width
            {
                found_step = Some(step);
                break;
            }
        }
        let step = found_step?;
        place += step;
        if !unique.insert(place) {
            return None;
        }
        places.push(place);
    }
    Some(places)
}

fn pos_references(record_class: u8, payload: &[u8], place: i64) -> Option<(Vec<i64>, usize)> {
    if has_no_refs(record_class) {
        return Some((Vec::new(), 0));
    }
    let mut at = 0usize;
    if record_class == FRAMED_EDGE {
        let mut ids = Vec::new();
        while at + 1 < payload.len() {
            let (step, next) = signed(payload, at)?;
            ids.push(place - step);
            at = next;
        }
        return if ids.len() == 4 || ids.len() == 5 {
            Some((ids, at))
        } else {
            None
        };
    }
    let count = match fixed_ref_count(record_class) {
        Some(c) => c,
        None => {
            let (head, next) = e5_tokens::compact(payload, 0, TagMode::All)?;
            let c = head as usize;
            if c > payload.len() {
                return None;
            }
            at = next;
            c
        }
    };
    let mut ids = Vec::with_capacity(count);
    for _ in 0..count {
        let (step, next) = signed(payload, at)?;
        ids.push(place - step);
        at = next;
    }
    Some((ids, at))
}

// --- tail translators -------------------------------------------------------

fn bits_senses(rest: &[u8], count: usize, first: usize) -> Option<Vec<i16>> {
    let size = (first + count).div_ceil(8);
    if rest.len() < size + 1 {
        return None;
    }
    let mut out = Vec::with_capacity(count);
    for index in 0..count {
        let bit_pos = first + index;
        let byte = rest[bit_pos / 8];
        let bit = (byte >> (bit_pos % 8)) & 1;
        out.push(if bit != 0 { 1 } else { -1 });
    }
    Some(out)
}

fn tail_shell(count: usize, tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    let (number, senses): (i16, Vec<i16>) = if by_id {
        let (head, next) = e5_tokens::compact(tail, 0, TagMode::All)?;
        if head as usize != count {
            return None;
        }
        let rest = &tail[next..];
        if rest.len() == 2 * (count + 2) {
            return Some(tail.to_vec());
        }
        let (side, side_end) = signed(rest, 0)?;
        if rest.len() != side_end + 2 * count + 1 {
            return None;
        }
        let mut s = Vec::with_capacity(count);
        for i in 0..count {
            s.push(i16_le(rest, side_end + 2 * i));
        }
        (i16::try_from(side).ok()?, s)
    } else {
        if tail.is_empty() {
            return None;
        }
        let s = bits_senses(tail, count, 4)?;
        let num = match tail[0] & 15 {
            1 => 1i16,
            3 => 3i16,
            15 => -1i16,
            _ => return None,
        };
        (num, s)
    };
    let mut out = named_count(count);
    out.extend_from_slice(&number.to_le_bytes());
    for s in senses {
        out.extend_from_slice(&s.to_le_bytes());
    }
    out.extend_from_slice(&0i16.to_le_bytes());
    Some(out)
}

fn loop_uses(edges: usize, uses: &[i16]) -> Vec<u8> {
    let mut out = named_count(edges);
    out.extend_from_slice(&1i16.to_le_bytes());
    for &u in uses {
        out.extend_from_slice(&1i16.to_le_bytes());
        out.extend_from_slice(&1i16.to_le_bytes());
        out.extend_from_slice(&u.to_le_bytes());
    }
    out
}

fn tail_loop(count: usize, tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    let (head, next) = e5_tokens::compact(tail, 0, TagMode::All)?;
    let edges = head as usize;
    if 2 * edges != count && 2 * edges + 1 != count {
        return None;
    }
    let rest = &tail[next..];
    let mut whole: i64 = 1;
    let senses: Vec<i16>;
    if by_id {
        if rest.len() >= 2 + 6 * edges && (rest[..2] == [0x01, 0x00] || rest[..2] == [0xFF, 0xFF]) {
            let w = i16_le(rest, 0);
            let mut uses = Vec::with_capacity(edges);
            for i in 0..edges {
                let s2 = i16_le(rest, 2 + 2 * (3 * i + 2));
                uses.push(w.checked_mul(s2)?);
            }
            return Some(loop_uses(edges, &uses));
        }
        let mut at = 0usize;
        for step_idx in 0..3 {
            let (val, next_at) = signed(rest, at)?;
            if step_idx == 0 {
                whole = val;
            }
            at = next_at;
        }
        if rest.len() < at + 6 * edges {
            return None;
        }
        let mut s = Vec::with_capacity(3 * edges);
        for i in 0..(3 * edges) {
            s.push(i16_le(rest, at + 2 * i));
        }
        senses = s;
    } else {
        if rest.is_empty() {
            return None;
        }
        senses = bits_senses(rest, 3 * edges, 8)?;
        whole = if rest[0] & 0x80 != 0 { -1 } else { 1 };
    }
    if whole != 1 && whole != -1 {
        return None;
    }
    let w = whole as i16;
    let mut uses = Vec::with_capacity(edges);
    for i in 0..edges {
        let a = senses[3 * i + 1];
        let b = senses[3 * i + 2];
        uses.push(w.checked_mul(a)?.checked_mul(b)?);
    }
    Some(loop_uses(edges, &uses))
}

fn tail_lump(count: usize, tail: &[u8]) -> Vec<u8> {
    if let Some((first, next)) = signed(tail, 0)
        && first == count as i64
        && let Some((second, end)) = signed(tail, next)
        && second == 3
        && end == tail.len()
    {
        let mut out = Vec::with_capacity(6);
        out.extend_from_slice(&(count as u32).to_le_bytes());
        out.extend_from_slice(&3i16.to_le_bytes());
        return out;
    }
    tail.to_vec()
}

fn tail_parameter(count: usize, tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    let mut at = 0usize;
    if by_id {
        let (head, next) = e5_tokens::compact(tail, 0, TagMode::All)?;
        if head as usize != count {
            return None;
        }
        at = next;
    }
    let mut out = Vec::with_capacity(4 + 12 * count);
    out.extend_from_slice(&(count as u32).to_le_bytes());
    if tail.len() - at == 12 * count {
        out.extend_from_slice(&tail[at..]);
        return Some(out);
    }
    for _ in 0..count {
        if at + 8 > tail.len() {
            return None;
        }
        let (mark, next) = signed(tail, at + 8)?;
        if mark < -MOST_BEFORE {
            return None;
        }
        out.extend_from_slice(&tail[at..at + 8]);
        out.extend_from_slice(&i32::try_from(mark).ok()?.to_le_bytes());
        at = next;
    }
    if at != tail.len() {
        return None;
    }
    Some(out)
}

fn pack_line(kind: u16, fixed: f64, low: f64, high: f64) -> Vec<u8> {
    let vals = if kind == 1 {
        [fixed, 0.0, 0.0, 1.0, low, high]
    } else {
        [0.0, fixed, 1.0, 0.0, low, high]
    };
    let mut out = Vec::with_capacity(48);
    for v in vals {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out
}

fn tail_line_form(tail: &[u8]) -> Option<Vec<u8>> {
    if tail.is_empty() {
        return None;
    }
    let (kind, body) = if tail.len() % 8 == 1 && (tail[0] & 3) == 1 && matches!(tail.len(), 25 | 49)
    {
        (u16::from(tail[0] >> 2), &tail[1..])
    } else if tail.len() % 8 == 2 && tail.len() >= 2 {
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
    Some(pack_line(
        kind,
        f64_le(body, 0),
        f64_le(body, 8),
        f64_le(body, 16),
    ))
}

fn short_conic(tail: &[u8], count: usize) -> Option<Vec<u8>> {
    const ONES_PATTERNS: [&[u8]; 3] = [&[1, 0, 0, 0, 1, 0, 0, 0], &[0x05, 0x05], &[]];
    for ones in ONES_PATTERNS {
        let at = 16 + ones.len();
        let end = at + 8 * count;
        if tail.len() < end + 9 || &tail[16..at] != ones {
            continue;
        }
        let mut head = Vec::with_capacity(16 + 8 + 8 * count + 16);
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
        if rest == 16 && (f64_le(tail, end) - 1.0).abs() <= 1e-9 {
            head.extend_from_slice(&tail[end..]);
            return Some(head);
        }
    }
    None
}

fn tail_arc_form(tail: &[u8]) -> Option<Vec<u8>> {
    if matches!(tail.len(), 56 | 64) {
        return Some(tail.to_vec());
    }
    short_conic(tail, 3)
}

fn tail_ellipse_form(tail: &[u8]) -> Option<Vec<u8>> {
    if matches!(tail.len(), 72 | 80) {
        return Some(tail.to_vec());
    }
    short_conic(tail, 5)
}

fn usual_mults(degree: usize, count: usize) -> Vec<u32> {
    let mut out = Vec::with_capacity(count);
    out.push((degree + 1) as u32);
    let inner = degree.saturating_sub(2).max(1) as u32;
    for _ in 0..count.saturating_sub(2) {
        out.push(inner);
    }
    out.push((degree + 1) as u32);
    out
}

type CountedLane = (usize, Vec<f64>, Option<Vec<u32>>, usize);
type Lane = (usize, Vec<f64>, Vec<u32>, i32, usize);

fn counted_lane(body: &[u8], at: usize) -> Option<CountedLane> {
    if at + 9 > body.len() {
        return None;
    }
    let degree = u32_le(body, at) as usize;
    let count = u32_le(body, at + 4) as usize;
    let begin = match body[at + 8] {
        4 => at + 9,
        0 => at + 13,
        _ => return None,
    };
    let after = begin.checked_add(8usize.checked_mul(count)?)?;
    if !(1..=MAX_DEGREE).contains(&degree) || count < 2 || after >= body.len() {
        return None;
    }
    let mut knots = Vec::with_capacity(count);
    for i in 0..count {
        let k = f64_le(body, begin + 8 * i);
        if !k.is_finite() {
            return None;
        }
        knots.push(k);
    }
    if knots.windows(2).any(|w| w[1] <= w[0]) {
        return None;
    }
    let mut end = after + 1;
    let counts = match body[after] {
        0 => {
            if end.checked_add(4usize.checked_mul(count)?)? > body.len() {
                return None;
            }
            let mut c = Vec::with_capacity(count);
            for i in 0..count {
                c.push(u32_le(body, end + 4 * i));
            }
            end += 4 * count;
            Some(c)
        }
        1 => None,
        _ => return None,
    };
    Some((degree, knots, counts, end))
}

/// A lane of a curve, whose first segment is one of its knots. A surface lane
/// does not use that number, so [`lane`] does not check it.
fn curve_lane(tail: &[u8], at: usize, by_id: bool) -> Option<Lane> {
    lane(tail, at, by_id)
        .filter(|found| usize::try_from(found.3).is_ok_and(|base| base < found.1.len()))
}

fn lane(tail: &[u8], mut at: usize, by_id: bool) -> Option<Lane> {
    if !by_id && let Some((degree, knots, counts, end)) = counted_lane(tail, at) {
        let base = if tail[at + 8] != 0 {
            0
        } else {
            i32_le(tail, at + 9)
        };
        let mults = counts.unwrap_or_else(|| usual_mults(degree, knots.len()));
        return Some((degree, knots, mults, base, end));
    }
    let field_count = if by_id { 5 } else { 2 };
    let mut fields = Vec::with_capacity(field_count);
    for _ in 0..field_count {
        let (val, next) = signed(tail, at)?;
        fields.push(val);
        at = next;
    }
    let (degree_i, count_i, mut base_i) = if by_id {
        (fields[0], fields[3], fields[4])
    } else {
        (fields[0], fields[1], 0)
    };
    let mut how = 0u8;
    if !by_id {
        if at >= tail.len() {
            return None;
        }
        how = tail[at];
        at += 1;
        if how == 0 {
            let (val, next) = signed(tail, at)?;
            base_i = val;
            at = next;
        } else if !matches!(how, 0x04 | 0x0C) {
            return None;
        }
    }
    let degree = usize::try_from(degree_i).ok()?;
    let count = usize::try_from(count_i).ok()?;
    let base = i32::try_from(base_i).ok()?;
    if !(1..=MAX_DEGREE).contains(&degree)
        || count < 2
        || at.checked_add(8usize.checked_mul(count)?)? > tail.len()
    {
        return None;
    }
    let mut knots = Vec::with_capacity(count);
    for i in 0..count {
        knots.push(f64_le(tail, at + 8 * i));
    }
    at += 8 * count;
    if knots
        .windows(2)
        .any(|w| w[0].partial_cmp(&w[1]) != Some(std::cmp::Ordering::Less))
    {
        return None;
    }
    if !by_id {
        if how != 0x0C {
            if at >= tail.len() || tail[at] != 0x01 {
                return None;
            }
            at += 1;
        }
        return Some((degree, knots, usual_mults(degree, count), base, at));
    }
    let mut counts = Vec::with_capacity(count);
    for _ in 0..count {
        let (val, next) = signed(tail, at)?;
        if val < 1 {
            return None;
        }
        counts.push(u32::try_from(val).ok()?);
        at = next;
    }
    Some((degree, knots, counts, base, at))
}

fn tail_spline_form(tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    if by_id
        && tail.len() >= 12
        && tail[..12] == [5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0]
        && matches!(tail.len() % 60, 42 | 44)
    {
        return Some(tail[..(tail.len() / 60) * 60 + 42].to_vec());
    }
    let (degree, knots, counts, base, end) = curve_lane(tail, 0, by_id)?;
    let n = knots.len();
    if degree != 5 || counts != usual_mults(5, n) {
        return None;
    }
    let size = 48 * n;
    let attempts = [
        (signed(tail, end), 1usize, 17usize),
        (Some((n as i64, end + 3)), 2usize, 18usize),
    ];
    for (head_opt, gap, last) in attempts {
        let Some((h_val, h_end)) = head_opt else {
            continue;
        };
        if h_val != n as i64 {
            continue;
        }
        let begin = h_end + 1;
        let bends = begin + 32 * n + gap;
        if tail.len() == begin + size + gap + last {
            let mut out = Vec::new();
            out.extend_from_slice(&5u32.to_le_bytes());
            out.extend_from_slice(&0u32.to_le_bytes());
            out.extend_from_slice(&0u32.to_le_bytes());
            out.extend_from_slice(&(n as u32).to_le_bytes());
            out.extend_from_slice(&base.to_le_bytes());
            for k in &knots {
                out.extend_from_slice(&k.to_le_bytes());
            }
            for c in &counts {
                out.extend_from_slice(&c.to_le_bytes());
            }
            out.extend_from_slice(&(n as u16).to_le_bytes());
            out.extend_from_slice(&(base as i16).to_le_bytes());
            out.extend_from_slice(&tail[begin..begin + 32 * n]);
            out.extend_from_slice(&[0x01, 0x00]);
            out.extend_from_slice(&tail[bends..bends + 16 * n + 16]);
            return Some(out);
        }
    }
    None
}

fn tail_pole_form(tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    let head_len = if tail.starts_with(&[0x01]) {
        Some(1usize)
    } else if tail.starts_with(&[0x00, 0x00]) {
        Some(2usize)
    } else {
        None
    };
    let parsed = head_len
        .and_then(|hl| curve_lane(tail, hl, hl == 1).or_else(|| curve_lane(tail, hl, false)));
    let Some((degree, knots, counts, base, end)) = parsed else {
        return if by_id { Some(tail.to_vec()) } else { None };
    };
    let n = knots.len();
    let mult_sum: u128 = counts.iter().map(|&c| c as u128).sum();
    let mult_sum = usize::try_from(mult_sum).ok()?;
    let pole_count = mult_sum.checked_sub(degree.checked_add(1)?)?;
    let poles = 16usize.checked_mul(pole_count)?;
    if tail.len() < end.checked_add(poles)? {
        return None;
    }
    let mut out = Vec::new();
    out.extend_from_slice(&0u16.to_le_bytes());
    out.extend_from_slice(&(degree as u32).to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&0u32.to_le_bytes());
    out.extend_from_slice(&(n as u32).to_le_bytes());
    out.extend_from_slice(&base.to_le_bytes());
    for k in &knots {
        out.extend_from_slice(&k.to_le_bytes());
    }
    for c in &counts {
        out.extend_from_slice(&c.to_le_bytes());
    }
    out.extend_from_slice(&tail[end..end + poles]);
    out.resize(out.len() + 37, 0);
    Some(out)
}

/// A trailer after packed poles with one or two of its optional numbers
/// (twin of `_long_trailer` in `framed_solid.py`): `05 n 05 m`, eight f64,
/// `01 01 01` or `05 05 01`, eight f64, then for each of two directions a
/// number and an option (`00`, or `01` and a number), and `07 07`.
fn long_trailer(trailer: &[u8]) -> bool {
    if trailer.len() < 135
        || trailer[0] != 5
        || trailer[2] != 5
        || (trailer[68..71] != [1, 1, 1] && trailer[68..71] != [5, 5, 1])
    {
        return false;
    }
    let mut at = 135;
    for _ in 0..2 {
        let Some((_, next)) = signed(trailer, at) else {
            return false;
        };
        at = next;
        match trailer.get(at) {
            Some(0) => at += 1,
            Some(1) => {
                let Some((_, next)) = signed(trailer, at + 1) else {
                    return false;
                };
                at = next;
            }
            _ => return false,
        }
    }
    trailer.get(at..) == Some(&[7u8, 7][..])
}

fn tail_spline_surface(tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    let mut out = Vec::new();
    let mut at = 0usize;
    let mut size = 1usize;
    for _ in 0..2 {
        let Some((degree, knots, counts, _base, next_at)) = lane(tail, at, by_id) else {
            return if by_id { Some(tail.to_vec()) } else { None };
        };
        at = next_at;
        let n = knots.len();
        let mult_sum: u128 = counts.iter().map(|&c| c as u128).sum();
        let mult_sum = usize::try_from(mult_sum).ok()?;
        size = size.checked_mul(mult_sum.checked_sub(degree.checked_add(1)?)?)?;
        out.extend_from_slice(&(degree as u32).to_le_bytes());
        out.extend_from_slice(&0u32.to_le_bytes());
        out.extend_from_slice(&0u32.to_le_bytes());
        out.extend_from_slice(&(n as u32).to_le_bytes());
        out.extend_from_slice(&0u32.to_le_bytes());
        for k in &knots {
            out.extend_from_slice(&k.to_le_bytes());
        }
        for c in &counts {
            out.extend_from_slice(&c.to_le_bytes());
        }
    }
    let patterns: [(&[u8], u16, &[usize]); 4] = [
        (&[0, 0], 0, &[152, 154]),
        (&[1, 0], 1, &[152, 154]),
        (&[1], 0, &[141]),
        (&[5], 1, &[141]),
    ];
    for (marker, rational, ends) in patterns {
        if tail.len() >= at + marker.len() && &tail[at..at + marker.len()] == marker {
            let begin = at + marker.len();
            let stride = if rational != 0 { 32usize } else { 24usize };
            if let Some(pole_bytes) = stride.checked_mul(size)
                && let Some(pole_end) = begin.checked_add(pole_bytes)
                && let Some(rem) = tail.len().checked_sub(pole_end)
                && (ends.contains(&rem)
                    || (marker.len() == 1
                        && matches!(rem, 142 | 143)
                        && long_trailer(&tail[pole_end..])))
            {
                out.extend_from_slice(&rational.to_le_bytes());
                out.extend_from_slice(&tail[begin..]);
                return Some(out);
            }
        }
    }
    None
}

fn framed_plane(payload: &[u8]) -> Option<[f64; 9]> {
    let values: [f64; 9] = if payload.len() == 121 && payload[0] == 0x80 {
        let mut v = [0.0; 9];
        for (i, slot) in v.iter_mut().enumerate() {
            *slot = f64_le(payload, 1 + 8 * i);
        }
        v
    } else if payload.len() >= 25 && (payload[24] & 0x40) != 0 {
        let absent = payload[24];
        let count = 6 - (absent & 0x3F).count_ones() as usize;
        let extra = if absent & 0x80 != 0 { 0 } else { 4 };
        if payload.len() != 25 + 8 * (count + extra) {
            return None;
        }
        let mut v = [0.0; 9];
        v[0] = f64_le(payload, 0);
        v[1] = f64_le(payload, 8);
        v[2] = f64_le(payload, 16);
        let mut cursor = 25;
        for bit in 0..6 {
            if (absent >> bit) & 1 != 0 {
                v[3 + bit] = 0.0;
            } else {
                v[3 + bit] = f64_le(payload, cursor);
                cursor += 8;
            }
        }
        v
    } else {
        return None;
    };
    if values.iter().any(|x| !x.is_finite()) {
        return None;
    }
    let u = [values[3], values[4], values[5]];
    let v = [values[6], values[7], values[8]];
    let u_norm = (u[0] * u[0] + u[1] * u[1] + u[2] * u[2]).sqrt();
    let v_norm = (v[0] * v[0] + v[1] * v[1] + v[2] * v[2]).sqrt();
    let dot = u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
    if (u_norm - 1.0).abs() > 1e-9 || (v_norm - 1.0).abs() > 1e-9 || dot.abs() > 1e-9 {
        return None;
    }
    Some(values)
}

fn masked_plane(tail: &[u8]) -> Option<Vec<u8>> {
    if tail.len() < 3 {
        return None;
    }
    let (mask, at) = if (tail[0] & 15) == 4 {
        (u16::from(tail[1]) | (u16::from(tail[0] >> 4) << 8), 2usize)
    } else if tail[0] == 8 {
        (u16::from(tail[1]) | (u16::from(tail[2]) << 8), 3usize)
    } else {
        return None;
    };
    if (mask & 0x800) == 0 || (mask >> 13) != 0 || !(tail.len() - at).is_multiple_of(8) {
        return None;
    }
    let n_doubles = (tail.len() - at) / 8;
    let mut left: Vec<f64> = (0..n_doubles)
        .rev()
        .map(|i| f64_le(tail, at + 8 * i))
        .collect();
    let mut numbers = Vec::with_capacity(9);
    let specs = [
        (mask, false),
        (mask >> 4, ((mask >> 3) & 1) != 0),
        (mask >> 8, ((mask >> 7) & 1) != 0),
    ];
    for (zeros, ones) in specs {
        for bit in 0..3 {
            let val = if ((zeros >> bit) & 1) != 0 {
                0.0
            } else if ones {
                1.0
            } else {
                left.pop()?
            };
            numbers.push(val);
        }
    }
    let limits = if (mask & 0x1000) != 0 {
        [-FAR, FAR, -FAR, FAR]
    } else {
        [left.pop()?, left.pop()?, left.pop()?, left.pop()?]
    };
    if !left.is_empty() {
        return None;
    }
    let mut out = Vec::with_capacity(120);
    for v in numbers {
        out.extend_from_slice(&v.to_le_bytes());
    }
    for v in limits {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&1.0f64.to_le_bytes());
    out.extend_from_slice(&1.0f64.to_le_bytes());
    Some(out)
}

fn tail_plane(tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    let probe: Vec<u8> = if by_id {
        let mut p = Vec::with_capacity(1 + tail.len());
        p.push(0x80);
        p.extend_from_slice(tail);
        p
    } else {
        tail.to_vec()
    };
    if let Some(frame) = framed_plane(&probe) {
        let limits: [f64; 4] = if !by_id && (tail[24] & 0x80) != 0 {
            [-FAR, FAR, -FAR, FAR]
        } else {
            let rest = if by_id {
                if tail.len() < 48 {
                    return None;
                }
                &tail[tail.len() - 48..tail.len() - 16]
            } else {
                if tail.len() < 32 {
                    return None;
                }
                &tail[tail.len() - 32..]
            };
            [
                f64_le(rest, 0),
                f64_le(rest, 8),
                f64_le(rest, 16),
                f64_le(rest, 24),
            ]
        };
        let mut out = Vec::with_capacity(120);
        for v in frame {
            out.extend_from_slice(&v.to_le_bytes());
        }
        for v in limits {
            out.extend_from_slice(&v.to_le_bytes());
        }
        out.extend_from_slice(&1.0f64.to_le_bytes());
        out.extend_from_slice(&1.0f64.to_le_bytes());
        return Some(out);
    }
    if by_id { None } else { masked_plane(tail) }
}

fn tail_cylinder(tail: &[u8]) -> Option<Vec<u8>> {
    if tail.len() == 136 {
        return Some(tail.to_vec());
    }
    if tail.len() < 25 || tail[24] > 0x3F {
        return None;
    }
    let absent = tail[24];
    let count = 6 - absent.count_ones() as usize + 5;
    let end = 25 + 8 * count;
    if tail.len() <= end
        || tail[end] > 7
        || tail.len() != end + 1 + 8 * (3 - tail[end].count_ones() as usize)
    {
        return None;
    }
    let mut cursor = 25;
    let mut axes = [0.0f64; 6];
    for (bit, slot) in axes.iter_mut().enumerate() {
        if (absent >> bit) & 1 != 0 {
            *slot = 0.0;
        } else {
            *slot = f64_le(tail, cursor);
            cursor += 8;
        }
    }
    let radius = f64_le(tail, cursor);
    cursor += 8;
    let mut limits = [0.0f64; 4];
    for slot in &mut limits {
        *slot = f64_le(tail, cursor);
        cursor += 8;
    }
    let flags = tail[end];
    let mut m_cursor = end + 1;
    let defaults = [1.0f64, 1.0f64, 0.0f64];
    let mut extras = [0.0f64; 3];
    for bit in 0..3 {
        if (flags >> bit) & 1 != 0 {
            extras[bit] = defaults[bit];
        } else {
            extras[bit] = f64_le(tail, m_cursor);
            m_cursor += 8;
        }
    }
    let mut out = Vec::with_capacity(24 + 13 * 8);
    out.extend_from_slice(&tail[..24]);
    for v in axes {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&radius.to_le_bytes());
    for v in limits {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&extras[0].to_le_bytes());
    out.extend_from_slice(&extras[1].to_le_bytes());
    Some(out)
}

/// A line in space (``0x0e``) as the E5 B-spline of degree 1 that it is.
fn tail_space_line(count: usize, tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    if !by_id || count != 0 || tail.len() != 72 {
        return None;
    }
    let n: [f64; 9] = std::array::from_fn(|i| f64_le(tail, 8 * i));
    let (one, low, high) = (n[6], n[7], n[8]);
    let length = crate::geometry::stored_sweeps::norm(&[n[3], n[4], n[5]]);
    if !n.iter().all(|x| x.is_finite())
        || one != 1.0
        || !(low < high)
        || (length - 1.0).abs() > 1e-9
    {
        return None;
    }
    let mut out = Vec::new();
    for v in [1u32, 0, 0, 2, 0] {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&low.to_le_bytes());
    out.extend_from_slice(&high.to_le_bytes());
    for v in [2u32, 2] {
        out.extend_from_slice(&v.to_le_bytes());
    }
    out.extend_from_slice(&[0, 0]);
    for t in [low, high] {
        for k in 0..3 {
            out.extend_from_slice(&(n[k] + t * n[3 + k]).to_le_bytes());
        }
    }
    for v in [1u16, 1] {
        out.extend_from_slice(&v.to_le_bytes());
    }
    for v in [0.0, high - low, 1.0, 0.0] {
        out.extend_from_slice(&f64::to_le_bytes(v));
    }
    out.push(0);
    Some(out)
}

/// An offset surface (``0x31``): one base surface and a finite distance.
fn tail_offset_surface(count: usize, tail: &[u8]) -> Option<Vec<u8>> {
    if count != 1 {
        return None;
    }
    let mut body = tail;
    if (body.len() == 9 || body.len() == 41) && body[0] <= 1 {
        body = &body[1..];
    }
    if !(body.len() == 8 || body.len() == 40)
        || !(0..body.len() / 8).all(|i| f64_le(body, 8 * i).is_finite())
    {
        return None;
    }
    Some(body.to_vec())
}

/// A surface moved to another place (``0x3d``): the move is kept as it is.
fn tail_moved_surface(count: usize, tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    if !by_id || count != 1 || tail.len() != 132 || tail[32..36] != [5, 5, 5, 5] {
        return None;
    }
    Some(tail[36..].to_vec())
}

fn translate_tail(record_class: u8, count: usize, tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    match record_class {
        0x5B | 0x5E | 0x23 | 0x24 | 0x25 | 0x15 | 0x16 | 0x29 | 0x2A | 0x2B | 0x2C | 0x2D
        | 0x30 | 0x32 | 0x38 | 0x39 | 0x3B | 0x40 => Some(tail.to_vec()),
        0x65 => Some(tail_lump(count, tail)),
        0x60 | 0x2E => {
            if tail.is_empty() {
                Some(Vec::new())
            } else {
                None
            }
        }
        0x61 => tail_shell(count, tail, by_id),
        0x5F => Some(vec![0x01, 0x00]),
        0x62 => tail_loop(count, tail, by_id),
        0x06 => tail_parameter(count, tail, by_id),
        0x18 => tail_line_form(tail),
        0x19 => tail_arc_form(tail),
        0x1A => tail_ellipse_form(tail),
        0x20 => tail_spline_form(tail, by_id),
        0x21 => tail_pole_form(tail, by_id),
        0x27 => tail_plane(tail, by_id),
        0x28 => tail_cylinder(tail),
        0x34 => tail_spline_surface(tail, by_id),
        0x37 => Some(vec![0x01, 0x00]),
        0x0E => tail_space_line(count, tail, by_id),
        0x31 => tail_offset_surface(count, tail),
        0x3D => tail_moved_surface(count, tail, by_id),
        _ => None,
    }
}

fn translated(record_class: u8, ids: &[u32], tail: &[u8], by_id: bool) -> Option<Vec<u8>> {
    let rest = translate_tail(record_class, ids.len(), tail, by_id)?;
    if is_first_only(record_class) {
        return Some(named(&ids[..ids.len().min(1)]));
    }
    let mut out = named(ids);
    out.extend_from_slice(&rest);
    Some(out)
}

// --- ordered record table & deferred short forms ----------------------------

struct OrderedRecords {
    order: Vec<u32>,
    map: HashMap<u32, (u16, Vec<u8>)>,
}

impl OrderedRecords {
    fn new() -> Self {
        Self {
            order: Vec::new(),
            map: HashMap::new(),
        }
    }

    fn insert(&mut self, id: u32, cls: u16, payload: Vec<u8>) {
        if !self.map.contains_key(&id) {
            self.order.push(id);
        }
        self.map.insert(id, (cls, payload));
    }

    /// Remove a record from `map` without scanning `order`.
    /// Callers must call `compact_order` once after batch removals so `order`
    /// and `map` stay synchronized.
    fn remove_from_map(&mut self, id: u32) -> bool {
        self.map.remove(&id).is_some()
    }

    /// Prune `order` in a single O(N) pass to drop any keys removed from `map`.
    fn compact_order(&mut self) {
        self.order.retain(|id| self.map.contains_key(id));
    }

    fn get(&self, id: u32) -> Option<(u16, &[u8])> {
        self.map.get(&id).map(|(c, p)| (*c, p.as_slice()))
    }
}

fn surface_extent(records: &OrderedRecords, mut place: u32) -> Option<[f64; 4]> {
    let mut rec = records.get(place)?;
    for _ in 0..4 {
        if !matches!(rec.0, 0xD4 | 0xD6 | 0xD7 | 0xF1 | 0xF2 | 0xF4) {
            break;
        }
        let (refs, _) = e5_tokens::references(rec.1, TagMode::All)?;
        place = *refs.first()?;
        rec = records.get(place)?;
    }
    let (cls, payload) = rec;
    if cls == 0xC8 && payload.len() >= 105 {
        return Some([
            f64_le(payload, 73),
            f64_le(payload, 81),
            f64_le(payload, 89),
            f64_le(payload, 97),
        ]);
    }
    if cls == 0xC9 && payload.len() >= 113 {
        return Some([
            f64_le(payload, 81),
            f64_le(payload, 89),
            f64_le(payload, 97),
            f64_le(payload, 105),
        ]);
    }
    let round_spec: Option<(usize, [usize; 4], [Option<usize>; 4])> = match cls {
        0xCA => Some((185, [14, 15, 16, 17], [Some(18), Some(18), None, None])),
        0xCB => Some((
            153,
            [13, 14, 15, 16],
            [Some(17), Some(17), Some(17), Some(17)],
        )),
        0xCC => Some((
            201,
            [14, 15, 18, 19],
            [Some(22), Some(22), Some(23), Some(23)],
        )),
        _ => None,
    };
    if let Some((length, angles, scales)) = round_spec {
        if payload.len() != length {
            return None;
        }
        let mut out = [0.0f64; 4];
        for i in 0..4 {
            let val = f64_le(payload, 1 + 8 * angles[i]);
            let scale = match scales[i] {
                Some(si) => f64_le(payload, 1 + 8 * si),
                None => 1.0,
            };
            out[i] = val * scale;
        }
        return Some(out);
    }
    if cls == 0xD8 || cls == 0xF3 {
        return stored_solid::swept_limits(i32::from(cls), payload);
    }
    if cls == 0xE7 {
        let mut found = [0.0f64; 4];
        let mut at = 1usize;
        for lane_idx in 0..2 {
            let count_off = at.checked_add(12)?;
            let first_off = at.checked_add(20)?;
            let first_end = at.checked_add(28)?;
            if first_end > payload.len() {
                return None;
            }
            let count = u32_le(payload, count_off) as usize;
            if count < 2 {
                return None;
            }
            let last_off = count_off.checked_add(count.checked_mul(8)?)?;
            let last_end = last_off.checked_add(8)?;
            if last_end > payload.len() {
                return None;
            }
            found[2 * lane_idx] = f64_le(payload, first_off);
            found[2 * lane_idx + 1] = f64_le(payload, last_off);
            at = first_off.checked_add(count.checked_mul(12)?)?;
        }
        return Some(found);
    }
    None
}

fn short_line(tail: &[u8], extent: Option<[f64; 4]>) -> Option<Vec<u8>> {
    if tail.is_empty() || !(tail.len() - 1).is_multiple_of(8) {
        return None;
    }
    let flags = tail[0];
    let kind = flags & 3;
    let n_doubles = (tail.len() - 1) / 8;
    let mut left: Vec<f64> = (0..n_doubles)
        .rev()
        .map(|i| f64_le(tail, 1 + 8 * i))
        .collect();
    if kind == 3 || ((flags & if kind == 0 { 4 } else { 0x1C }) != 0 && extent.is_none()) {
        return None;
    }
    let ends = extent.unwrap_or([0.0; 4]);
    if kind != 0 {
        if (flags >> 5) != 0 {
            return None;
        }
        let (across, along) = if kind == 1 {
            ([ends[0], ends[1]], [ends[2], ends[3]])
        } else {
            ([ends[2], ends[3]], [ends[0], ends[1]])
        };
        let fixed = if flags & 16 != 0 {
            across[0]
        } else {
            left.pop()?
        };
        let low = if flags & 4 != 0 {
            along[0]
        } else {
            left.pop()?
        };
        let high = if flags & 8 != 0 {
            along[1]
        } else {
            left.pop()?
        };
        return if left.is_empty() {
            Some(pack_line(u16::from(kind), fixed, low, high))
        } else {
            None
        };
    }
    let mut way: Option<(f64, f64)> = match flags >> 6 {
        0 => None,
        1 => Some((0.0, -1.0)),
        2 => Some((-1.0, 0.0)),
        _ => return None,
    };
    let (start, low, high): ([f64; 2], f64, f64) = if (flags & 4) != 0 {
        let w = way?;
        if !matches!(flags & 0x30, 0x10 | 0x20) {
            return None;
        }
        let (along, across) = if w.0 != 0.0 {
            ([ends[0], ends[1]], [ends[2], ends[3]])
        } else {
            ([ends[2], ends[3]], [ends[0], ends[1]])
        };
        let h = (along[1] - along[0]) / 2.0;
        let l = -h;
        let mut s = [
            (along[0] + along[1]) / 2.0,
            across[if flags & 32 != 0 { 1 } else { 0 }],
        ];
        if w.1 != 0.0 {
            s.swap(0, 1);
        }
        (s, l, h)
    } else {
        if (flags & 0x30) != 0 {
            return None;
        }
        let l = left.pop()?;
        let h = if flags & 8 != 0 { -l } else { left.pop()? };
        let s0 = left.pop()?;
        let s1 = left.pop()?;
        ([s0, s1], l, h)
    };
    let w = match way.take() {
        Some(w) => w,
        None => (left.pop()?, left.pop()?),
    };
    if !left.is_empty() {
        return None;
    }
    let mut out = Vec::with_capacity(48);
    for v in [start[0], start[1], w.0, w.1, low, high] {
        out.extend_from_slice(&v.to_le_bytes());
    }
    Some(out)
}

fn curve_limit(records: &OrderedRecords, place: u32, high: bool) -> Option<f64> {
    let mut current = place;
    let mut seen = HashSet::new();
    let (cls, payload) = {
        let mut resolved = None;
        for _ in 0..=MAX_CURVE_LIMIT_HOPS {
            let (cls, payload) = records.get(current)?;
            if cls == CURVE {
                let (forms, end) = e5_tokens::references(payload, TagMode::All)?;
                if forms.len() == 1 {
                    if !seen.insert(current) {
                        return None;
                    }
                    current = forms[0];
                    continue;
                }
                if payload.len() < end.checked_add(19)? {
                    return None;
                }
                return Some(f64_le(payload, end + 3 + if high { 8 } else { 0 }));
            }
            resolved = Some((cls, payload));
            break;
        }
        resolved?
    };
    if !matches!(cls, 0xA0 | 0x96 | 0x97 | 0x98) {
        return None;
    }
    let (_, named_end) = e5_tokens::references(payload, TagMode::All)?;
    let begin = match cls {
        0xA0 | 0x96 => payload.len().checked_sub(16)?,
        0x97 => named_end.checked_add(32)?,
        0x98 => named_end.checked_add(48)?,
        _ => return None,
    };
    if begin.checked_add(16)? > payload.len() {
        return None;
    }
    let mut value = f64_le(payload, begin + if high { 8 } else { 0 });
    if cls == 0xA0 {
        let knots_start = named_end.checked_add(20)?;
        if knots_start > payload.len() {
            return None;
        }
        let base = usize::try_from(i32_le(payload, named_end + 16)).ok()?;
        let knot_off = base.checked_mul(8)?.checked_add(knots_start)?;
        let knot_end = knot_off.checked_add(8)?;
        if knot_end > payload.len() {
            return None;
        }
        value -= f64_le(payload, knot_off);
    }
    Some(value)
}

fn short_parameter(records: &OrderedRecords, ids: &[u32], tail: &[u8]) -> Option<Vec<u8>> {
    if !(2..=3).contains(&ids.len()) || tail.is_empty() {
        return None;
    }
    let flags = tail[0];
    let same = (flags >> 7) != 0;
    let mut hows = Vec::with_capacity(ids.len());
    hows.push((flags >> 4) & 7);
    for i in 0..(ids.len() - 1) {
        hows.push((flags >> (2 * (1 - i))) & 3);
    }
    if hows.iter().any(|&h| h > 2) || (same && hows[0] != 0) || (ids.len() == 2 && (flags & 3) != 0)
    {
        return None;
    }
    let given: Vec<usize> = hows
        .iter()
        .enumerate()
        .filter(|&(i, &h)| h == 0 && !(i == 0 && same))
        .map(|(i, _)| i)
        .collect();
    let expected_base = 1 + 8 * given.len();
    if tail.len() < expected_base {
        return None;
    }
    let marks = tail.len() - expected_base;
    if marks > given.len() {
        return None;
    }
    let marked: HashSet<usize> = if marks > 0 && marks < given.len() {
        let mut order = given.clone();
        order.shared_sort_by_key(|&i| {
            let cls = records.get(ids[i]).map(|(c, _)| c).unwrap_or(0);
            usize::from(matches!(cls, 0x96..=0x98))
        });
        order.into_iter().take(marks).collect()
    } else if marks > 0 {
        given.iter().copied().collect()
    } else {
        HashSet::new()
    };
    let mut at = 1usize;
    let mut values: Vec<(f64, i32)> = Vec::with_capacity(ids.len());
    for (index, &how) in hows.iter().enumerate() {
        if index == 0 && same {
            values.push((0.0, BEFORE_MARK));
        } else if how == 0 {
            if at + 8 > tail.len() {
                return None;
            }
            let value = f64_le(tail, at);
            at += 8;
            let mut mark = 1i32;
            if marked.contains(&index) {
                if at >= tail.len() || (tail[at] & 3) != 1 {
                    return None;
                }
                mark = i32::from(tail[at] >> 2);
                at += 1;
            }
            values.push((value, mark));
        } else if index == 0 {
            values.push(if how == 1 {
                (0.0, AFTER_MARK)
            } else {
                (0.0, BEFORE_MARK)
            });
        } else {
            let limit = curve_limit(records, ids[index], how == 1)?;
            values.push((limit, 1));
        }
    }
    if same {
        values[0] = values[1];
    }
    let mut out = Vec::with_capacity(4 + 12 * ids.len());
    out.extend_from_slice(&(ids.len() as u32).to_le_bytes());
    for (v, m) in values {
        out.extend_from_slice(&v.to_le_bytes());
        out.extend_from_slice(&m.to_le_bytes());
    }
    Some(out)
}

fn place_on_curve(records: &OrderedRecords, record_id: u32) -> Option<(u32, (i32, f64))> {
    let (cls, payload) = records.get(record_id)?;
    if cls != PARAMETER {
        return None;
    }
    let (refs, end) = e5_tokens::references(payload, TagMode::All)?;
    if refs.is_empty() || end + 16 > payload.len() {
        return None;
    }
    let offset = f64_le(payload, end + 4);
    let segment = i32_le(payload, end + 12);
    Some((refs[0], (segment, offset)))
}

fn fix_edges(records: &mut OrderedRecords) {
    let snapshot: Vec<u32> = records.order.clone();
    let mut removed_any = false;
    for place in snapshot {
        let Some((cls, payload)) = records.get(place) else {
            continue;
        };
        if cls != EDGE {
            continue;
        }
        let Some((refs, _)) = e5_tokens::references(payload, TagMode::All) else {
            continue;
        };
        if refs.len() != 4 && refs.len() != 5 {
            continue;
        }
        let (curve_opt, mut start, mut stop, mut low, mut high) = if refs.len() == 5 {
            (Some(refs[0]), refs[1], refs[2], refs[3], refs[4])
        } else {
            (None, refs[0], refs[1], refs[2], refs[3])
        };
        let end0 = place_on_curve(records, low);
        let end1 = place_on_curve(records, high);
        let (Some((c0, pos0)), Some((c1, pos1))) = (end0, end1) else {
            if curve_opt.is_none() {
                removed_any |= records.remove_from_map(place);
            }
            continue;
        };
        if c0 != c1 {
            if curve_opt.is_none() {
                removed_any |= records.remove_from_map(place);
            }
            continue;
        }
        let curve = curve_opt.unwrap_or(c0);
        if pos0.0 > pos1.0 || (pos0.0 == pos1.0 && pos0.1 > pos1.1) {
            std::mem::swap(&mut start, &mut stop);
            std::mem::swap(&mut low, &mut high);
        }
        records.insert(place, EDGE, named(&[curve, start, stop, low, high]));
    }
    if removed_any {
        records.compact_order();
    }
}

fn close_parameter(records: &mut OrderedRecords, place: u32, ids: &[u32]) {
    let Some((cls, payload)) = records.get(place) else {
        return;
    };
    if cls != PARAMETER || ids.is_empty() {
        return;
    }
    let Some((_, named_end)) = e5_tokens::references(payload, TagMode::All) else {
        return;
    };
    let at = named_end + 4;
    if at + 12 > payload.len() {
        return;
    }
    let mark = i32_le(payload, at + 8);
    if (mark == BEFORE_MARK || mark == AFTER_MARK)
        && let Some(limit) = curve_limit(records, ids[0], mark == AFTER_MARK)
    {
        let mut updated = payload.to_vec();
        updated[at..at + 8].copy_from_slice(&limit.to_le_bytes());
        updated[at + 8..at + 12].copy_from_slice(&1i32.to_le_bytes());
        records.insert(place, PARAMETER, updated);
    }
}

#[cfg(test)]
fn read_framed_records(data: &[u8]) -> OrderedRecords {
    let blocks = super::store::valid_blocks(data);
    read_framed_records_with_blocks(data, &blocks)
}

fn read_framed_records_with_blocks(data: &[u8], blocks: &[(usize, String)]) -> OrderedRecords {
    let mut records = OrderedRecords::new();
    let mut short: HashMap<u32, (Vec<u32>, Vec<u8>)> = HashMap::new();
    let mut short_order: Vec<u32> = Vec::new();
    let mut lines: Vec<u32> = Vec::new();
    let mut base: i64 = 1;

    for run in runs_with_blocks(data, blocks) {
        let tokens: Vec<u32> = run.iter().map(|f| f.0).collect();
        let unique_tokens: HashSet<u32> = tokens.iter().copied().collect();
        let by_id = unique_tokens.len() == tokens.len();
        let places: Vec<i64> = if by_id {
            tokens.iter().map(|&t| i64::from(t)).collect()
        } else {
            let Some(p) = places_for_run(data, &run) else {
                continue;
            };
            p
        };
        let min_place = *places.iter().min().unwrap_or(&0);
        let max_place = *places.iter().max().unwrap_or(&0);
        let shift = if by_id { 0 } else { base - min_place };
        if !by_id {
            base += max_place - min_place + 1;
        }
        for (&place, &(_token, record_class, start, end)) in places.iter().zip(run.iter()) {
            let Some(e5_cls) = e5_class(record_class) else {
                continue;
            };
            let payload = &data[start..end];
            let (raw_ids, tail_at): (Vec<i64>, usize) = if by_id {
                let Some((ids, at)) = e5_tokens::references(payload, TagMode::All) else {
                    continue;
                };
                (ids.into_iter().map(i64::from).collect(), at)
            } else {
                let Some((ids, at)) = pos_references(record_class, payload, place) else {
                    continue;
                };
                (ids, at)
            };
            let mut ids = Vec::with_capacity(raw_ids.len());
            let mut valid_ids = true;
            for raw in raw_ids {
                let shifted = raw + shift;
                if shifted < 0 || shifted > i64::from(u32::MAX) {
                    valid_ids = false;
                    break;
                }
                ids.push(shifted as u32);
            }
            if !valid_ids {
                continue;
            }
            let Ok(record_id) = u32::try_from(place + shift) else {
                continue;
            };
            let tail = &payload[tail_at..];
            if let Some(found) = translated(record_class, &ids, tail, by_id) {
                records.insert(record_id, e5_cls, found);
            } else if matches!(record_class, FRAMED_LINE | FRAMED_PARAMETER)
                && tail_at < payload.len()
            {
                if !short.contains_key(&record_id) {
                    short_order.push(record_id);
                }
                short.insert(record_id, (ids, tail.to_vec()));
                if record_class == FRAMED_LINE {
                    lines.push(record_id);
                }
            }
        }
    }

    for place in lines {
        if let Some((ids, tail)) = short.remove(&place)
            && let Some(&surface) = ids.first()
            && let Some(line) = short_line(&tail, surface_extent(&records, surface))
        {
            let mut payload = named(&[surface]);
            payload.extend_from_slice(&line);
            records.insert(place, 0x96, payload);
        }
    }
    let mut remaining_params: Vec<(u32, Vec<u32>)> = Vec::new();
    for place in short_order {
        if let Some((ids, tail)) = short.get(&place) {
            if let Some(param) = short_parameter(&records, ids, tail) {
                let mut payload = named(ids);
                payload.extend_from_slice(&param);
                records.insert(place, PARAMETER, payload);
            }
            remaining_params.push((place, ids.clone()));
        }
    }
    fix_edges(&mut records);
    for (place, ids) in remaining_params {
        close_parameter(&mut records, place, &ids);
    }
    records
}

// --- e5_planar adapter ------------------------------------------------------

fn resolve_surface(records: &OrderedRecords, surface_id: u32) -> Option<u32> {
    let mut current = surface_id;
    let mut seen = HashSet::new();
    for _ in 0..MAX_WRAPPER_HOPS {
        let Some((cls_u16, payload)) = records.get(current) else {
            return Some(current);
        };
        if !is_wrapper_surface((cls_u16 & 0xFF) as u8) {
            return Some(current);
        }
        if !seen.insert(current) {
            return None;
        }
        let (refs, _) = e5_tokens::references(payload, TagMode::All)?;
        current = *refs.first()?;
    }
    if let Some((cls_u16, _)) = records.get(current)
        && is_wrapper_surface((cls_u16 & 0xFF) as u8)
    {
        return None;
    }
    Some(current)
}

fn adapt_records(records: &OrderedRecords) -> Vec<(u32, u8, Vec<u8>)> {
    let mut adapted = Vec::with_capacity(records.order.len());
    for &rid in &records.order {
        let Some((cls_u16, payload_slice)) = records.get(rid) else {
            continue;
        };
        let cls = (cls_u16 & 0xFF) as u8;
        let mut payload = payload_slice.to_vec();
        if cls == e5_planar::FACE || is_pcurve_class(cls) {
            let Some((mut ids, tail_at)) = e5_tokens::references(payload_slice, TagMode::All)
            else {
                continue;
            };
            if ids.is_empty() {
                continue;
            }
            let Some(resolved) = resolve_surface(records, ids[0]) else {
                continue;
            };
            if resolved != ids[0] {
                ids[0] = resolved;
                let mut rebuilt = named(&ids);
                rebuilt.extend_from_slice(&payload_slice[tail_at..]);
                payload = rebuilt;
            }
        } else if cls == e5_planar::LOOP {
            let Some((mut ids, tail_at)) = e5_tokens::references(payload_slice, TagMode::All)
            else {
                continue;
            };
            let mut tail = payload_slice[tail_at..].to_vec();
            let expected_tail = if ids.len() % 2 == 1 {
                let last = *ids.last().unwrap();
                let Some(resolved) = resolve_surface(records, last) else {
                    continue;
                };
                if resolved != last {
                    *ids.last_mut().unwrap() = resolved;
                }
                let edges = (ids.len() - 1) / 2;
                9 + 6 * edges
            } else {
                let edges = ids.len() / 2;
                7 + 6 * edges
            };
            if tail.len() < expected_tail {
                tail.resize(expected_tail, 0);
            }
            let mut rebuilt = named(&ids);
            rebuilt.extend_from_slice(&tail);
            payload = rebuilt;
        } else if cls == e5_planar::EDGE_USE {
            let Some((_, tail_at)) = e5_tokens::references(payload_slice, TagMode::All) else {
                continue;
            };
            if tail_at == payload_slice.len() {
                payload.push(0x21);
            }
        }
        adapted.push((rid, cls, payload));
    }
    adapted
}

/// Return a mesh for one fully resolved length-framed ``CATPrtCont`` solid.
#[cfg(test)]
pub(crate) fn decode(data: &[u8]) -> Option<PlanarBodyMesh> {
    let blocks = super::store::valid_blocks(data);
    decode_with_blocks(data, &blocks)
}

/// Return a mesh for one fully resolved length-framed ``CATPrtCont`` solid
/// using a precomputed [`super::store::valid_blocks`] slice.
pub(crate) fn decode_with_blocks(
    data: &[u8],
    blocks: &[(usize, String)],
) -> Option<PlanarBodyMesh> {
    let records = read_framed_records_with_blocks(data, blocks);
    if records.order.is_empty() {
        return None;
    }
    let adapted = adapt_records(&records);
    // A face or a surface that ``e5_planar`` cannot cut stops the whole body
    // there.  The reader of the exact solid knows more of them.
    e5_planar::decode_records(&Records {
        order: adapted.iter().map(|r| r.0).collect(),
        map: adapted
            .iter()
            .map(|(id, cls, payload)| (*id, (*cls, payload.as_slice())))
            .collect(),
    })
    .or_else(|| {
        let mut list = Vec::with_capacity(records.order.len());
        for &id in &records.order {
            if let Some((class, payload)) = records.get(id) {
                list.push((id, class, payload));
            }
        }
        stored_mesh::decode(stored_solid::Records::new(list))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn compact(value: u32) -> Vec<u8> {
        if value < 0x80 {
            vec![(0x80 + value) as u8]
        } else if value < 0x100 {
            vec![0x08, value as u8]
        } else if value < 0x10000 {
            let mut out = vec![0x18];
            out.extend_from_slice(&(value as u16).to_le_bytes());
            out
        } else {
            let mut out = vec![0x78];
            out.extend_from_slice(&value.to_le_bytes());
            out
        }
    }

    fn in_prt_cont(stream: &[u8]) -> Vec<u8> {
        let mut data = b"V5_CFV2\x00".to_vec();
        data.extend_from_slice(&[0u8; 24]);
        data.extend_from_slice(b"\x34\x12CATStorageProperty");
        data.extend_from_slice(&[0u8; 10]);
        data.extend_from_slice(b"CATUnicodeString");
        data.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont");
        data.extend_from_slice(&[0u8; 64]);
        data.extend_from_slice(stream);
        data
    }

    fn frame_record(token: u8, cls: u8, refs: &[u32], tail: &[u8]) -> Vec<u8> {
        let mut payload = compact(refs.len() as u32);
        for &r in refs {
            payload.extend_from_slice(&compact(r));
        }
        payload.extend_from_slice(tail);
        let mut out = vec![0xB2, 0x03, cls, payload.len() as u8, token];
        out.extend_from_slice(&payload);
        out
    }

    fn terminal_curve_payload(low: f64, high: f64) -> Vec<u8> {
        let mut payload = named(&[100, 101]);
        payload.extend_from_slice(&[0u8; 3]);
        payload.extend_from_slice(&low.to_le_bytes());
        payload.extend_from_slice(&high.to_le_bytes());
        payload
    }

    fn e7_lane(count: u32, first: f64, last: f64) -> Vec<u8> {
        let mut lane = vec![0u8; 20];
        lane[12..16].copy_from_slice(&count.to_le_bytes());
        let n = count as usize;
        for i in 0..n {
            let v = if i == 0 {
                first
            } else if i + 1 == n {
                last
            } else {
                0.5 * (first + last)
            };
            lane.extend_from_slice(&v.to_le_bytes());
        }
        lane.extend_from_slice(&vec![0u8; 4 * n]);
        lane
    }

    #[test]
    fn surface_extent_e7_valid_returns_limits() {
        let mut payload = vec![0x80u8];
        payload.extend_from_slice(&e7_lane(3, 1.0, 5.0));
        payload.extend_from_slice(&e7_lane(2, -2.0, 4.0));
        let mut records = OrderedRecords::new();
        records.insert(1, 0xE7, payload);
        assert_eq!(surface_extent(&records, 1), Some([1.0, 5.0, -2.0, 4.0]));
    }

    #[test]
    fn surface_extent_e7_rejects_overflow_and_bad_counts() {
        for bad_count in [0u32, 1, 0x1FFF_FFFE, u32::MAX] {
            let mut payload = vec![0x80u8];
            payload.extend_from_slice(&[0xFF; 12]);
            payload.extend_from_slice(&bad_count.to_le_bytes());
            payload.extend_from_slice(&[0u8; 12]);
            let mut records = OrderedRecords::new();
            records.insert(1, 0xE7, payload);
            assert_eq!(
                surface_extent(&records, 1),
                None,
                "count={bad_count:#x} must return None"
            );
        }
    }

    #[test]
    fn surface_extent_rejects_truncated_c8_and_e7() {
        let mut records = OrderedRecords::new();
        // Truncated 0xC8 (needs >= 105 bytes; includes 80-byte reproducer size).
        records.insert(1, 0xC8, vec![0x80u8; 80]);
        assert_eq!(surface_extent(&records, 1), None);
        records.insert(2, 0xC8, vec![0x80u8; 104]);
        assert_eq!(surface_extent(&records, 2), None);

        // Truncated 0xE7 before first double (at + 28 > len).
        records.insert(3, 0xE7, vec![0x80u8; 28]);
        assert_eq!(surface_extent(&records, 3), None);

        // Truncated 0xE7 in second lane.
        let mut second_lane_short = vec![0x80u8];
        second_lane_short.extend_from_slice(&e7_lane(2, 0.0, 1.0));
        second_lane_short.extend_from_slice(&[0u8; 20]);
        records.insert(4, 0xE7, second_lane_short);
        assert_eq!(surface_extent(&records, 4), None);
    }

    #[test]
    fn decode_overflowing_e7_stream_returns_none() {
        let mut tail_e7 = vec![0xFFu8; 12];
        tail_e7.extend_from_slice(&0x1FFF_FFFEu32.to_le_bytes());
        tail_e7.extend_from_slice(&[0u8; 12]);
        let mut rec1 = vec![0xB2, 0x03, 0x34, (1 + tail_e7.len()) as u8, 1, 0x80];
        rec1.extend_from_slice(&tail_e7);

        let mut rec2 = vec![0xB2, 0x03, 0x18, 11, 2, 0x81, 0x81, 0x04];
        rec2.extend_from_slice(&[0u8; 8]);
        let rec3 = vec![0xB2, 0x03, 0x37, 1, 3, 0x80];
        let rec4 = vec![0xB2, 0x03, 0x37, 1, 4, 0x80];

        let mut data = Vec::new();
        data.extend_from_slice(&rec1);
        data.extend_from_slice(&rec2);
        data.extend_from_slice(&rec3);
        data.extend_from_slice(&rec4);
        let data = in_prt_cont(&data);

        assert!(read_framed_records(&data).get(1).is_some());
        assert!(decode(&data).is_none());
    }

    #[test]
    fn curve_limit_rejects_self_cycle_and_multi_hop_cycle() {
        let mut self_cycle = OrderedRecords::new();
        self_cycle.insert(1, CURVE, named(&[1]));
        assert_eq!(curve_limit(&self_cycle, 1, false), None);
        assert_eq!(curve_limit(&self_cycle, 1, true), None);

        let mut two_cycle = OrderedRecords::new();
        two_cycle.insert(1, CURVE, named(&[2]));
        two_cycle.insert(2, CURVE, named(&[1]));
        assert_eq!(curve_limit(&two_cycle, 1, false), None);
        assert_eq!(curve_limit(&two_cycle, 1, true), None);
    }

    #[test]
    fn curve_limit_enforces_hop_bound() {
        let mut at_limit = OrderedRecords::new();
        let hops = MAX_CURVE_LIMIT_HOPS as u32;
        for id in 1..=hops {
            at_limit.insert(id, CURVE, named(&[id + 1]));
        }
        at_limit.insert(hops + 1, CURVE, terminal_curve_payload(-2.5, 7.25));
        assert_eq!(curve_limit(&at_limit, 1, false), Some(-2.5));
        assert_eq!(curve_limit(&at_limit, 1, true), Some(7.25));

        let mut over_limit = OrderedRecords::new();
        for id in 1..=(hops + 1) {
            over_limit.insert(id, CURVE, named(&[id + 1]));
        }
        over_limit.insert(hops + 2, CURVE, terminal_curve_payload(-2.5, 7.25));
        assert_eq!(curve_limit(&over_limit, 1, false), None);
        assert_eq!(curve_limit(&over_limit, 1, true), None);
    }

    #[test]
    fn framed_self_referencing_curve_fails_closed_without_stack_overflow() {
        let mut stream = Vec::new();
        stream.extend_from_slice(&frame_record(1, 0x23, &[1], &[]));
        stream.extend_from_slice(&frame_record(2, 0x06, &[1, 1], &[0x14]));
        stream.extend_from_slice(&frame_record(3, 0x60, &[], &[]));
        stream.extend_from_slice(&frame_record(4, 0x60, &[], &[]));

        let stream = in_prt_cont(&stream);
        let records = read_framed_records(&stream);
        assert!(records.get(1).is_some());
        assert!(records.get(2).is_none());
        assert!(decode(&stream).is_none());
    }

    #[test]
    fn curve_lane_rejects_out_of_range_base() {
        let build_counted = |base: i32| {
            let mut tail = Vec::new();
            tail.extend_from_slice(&5u32.to_le_bytes());
            tail.extend_from_slice(&2u32.to_le_bytes());
            tail.push(0u8);
            tail.extend_from_slice(&base.to_le_bytes());
            tail.extend_from_slice(&0.0f64.to_le_bytes());
            tail.extend_from_slice(&1.0f64.to_le_bytes());
            tail.push(1u8);
            tail
        };
        assert!(curve_lane(&build_counted(0), 0, false).is_some());
        assert!(curve_lane(&build_counted(1), 0, false).is_some());
        assert!(curve_lane(&build_counted(-1), 0, false).is_none());
        assert!(curve_lane(&build_counted(2), 0, false).is_none());
        // A surface lane does not use the number, so it does not gate the decode.
        assert!(lane(&build_counted(2), 0, false).is_some());

        let encode_signed = |v: i64| -> Vec<u8> {
            let (mag, sign) = if v >= 0 {
                (v as u64, 0u8)
            } else {
                ((-v - 1) as u64, 2u8)
            };
            assert!(mag < 64);
            vec![((mag as u8) << 2) | 1 | sign]
        };
        let build_by_id = |base: i64| {
            let mut tail = Vec::new();
            for v in [5, 0, 0, 2, base] {
                tail.extend_from_slice(&encode_signed(v));
            }
            tail.extend_from_slice(&0.0f64.to_le_bytes());
            tail.extend_from_slice(&1.0f64.to_le_bytes());
            tail.extend_from_slice(&encode_signed(6));
            tail.extend_from_slice(&encode_signed(6));
            tail
        };
        assert!(curve_lane(&build_by_id(0), 0, true).is_some());
        assert!(curve_lane(&build_by_id(-4), 0, true).is_none());
        assert!(curve_lane(&build_by_id(2), 0, true).is_none());
        assert!(lane(&build_by_id(2), 0, true).is_some());
    }

    fn make_a0_payload(refs: &[u32], base: i32, knots: &[f64], low: f64, high: f64) -> Vec<u8> {
        let mut payload = named(refs);
        payload.extend_from_slice(&[0u8; 16]);
        payload.extend_from_slice(&base.to_le_bytes());
        for &k in knots {
            payload.extend_from_slice(&k.to_le_bytes());
        }
        payload.extend_from_slice(&low.to_le_bytes());
        payload.extend_from_slice(&high.to_le_bytes());
        payload
    }

    #[test]
    fn curve_limit_a0_valid_in_bounds() {
        let mut records = OrderedRecords::new();
        let payload = make_a0_payload(&[1], 1, &[2.5, 4.0], 10.0, 20.0);
        records.insert(1, 0xA0, payload);
        assert_eq!(curve_limit(&records, 1, false), Some(6.0));
        assert_eq!(curve_limit(&records, 1, true), Some(16.0));
    }

    #[test]
    fn curve_limit_a0_rejects_negative_and_overflowing_base() {
        // named(&[9]) has length 6 (1 count byte + 5-byte 0x78 ref) -> 6 + 20 + 8*(-4) = -6.
        for base in [-4, -5, i32::MIN, i32::MAX, i32::MAX - 1] {
            let mut records = OrderedRecords::new();
            let payload = make_a0_payload(&[9], base, &[1.0], 10.0, 20.0);
            records.insert(1, 0xA0, payload);
            assert_eq!(curve_limit(&records, 1, false), None);
            assert_eq!(curve_limit(&records, 1, true), None);
        }
        // Compact 1-byte ref header (named_end = 2) -> 2 + 20 + 8*(-3) = -2 (in [-8, -1]).
        let mut payload = vec![0x81, 0x89];
        payload.extend_from_slice(&[0u8; 16]);
        payload.extend_from_slice(&(-3i32).to_le_bytes());
        payload.extend_from_slice(&1.0f64.to_le_bytes());
        payload.extend_from_slice(&10.0f64.to_le_bytes());
        payload.extend_from_slice(&20.0f64.to_le_bytes());
        let mut records = OrderedRecords::new();
        records.insert(1, 0xA0, payload);
        assert_eq!(curve_limit(&records, 1, true), None);
    }

    #[test]
    fn curve_limit_a0_rejects_short_payloads() {
        // Shorter than 16 bytes -> payload.len().checked_sub(16) returns None.
        let mut records = OrderedRecords::new();
        records.insert(1, 0xA0, vec![0x81, 0x89, 0x00]);
        assert_eq!(curve_limit(&records, 1, true), None);

        // Long enough for trailing 16-byte limits, but shorter than named_end + 20.
        let mut payload = named(&[1, 2, 3, 4, 5]);
        payload.resize(payload.len() + 16, 0);
        records.insert(2, 0xA0, payload);
        assert_eq!(curve_limit(&records, 2, true), None);

        // base points past payload end (knot_off + 8 > payload.len()).
        let mut payload = named(&[1]);
        payload.extend_from_slice(&[0u8; 16]);
        payload.extend_from_slice(&5i32.to_le_bytes());
        payload.extend_from_slice(&0.0f64.to_le_bytes());
        payload.extend_from_slice(&1.0f64.to_le_bytes());
        records.insert(3, 0xA0, payload);
        assert_eq!(curve_limit(&records, 3, true), None);
    }

    #[test]
    fn decode_fails_closed_on_negative_base_four_frame_stream() {
        fn frame(token: u8, cls: u8, payload: &[u8]) -> Vec<u8> {
            let mut out = vec![0xB2, 0x03, cls, payload.len() as u8, token];
            out.extend_from_slice(payload);
            out
        }

        let mut tail_a0 = vec![0u8; 42];
        tail_a0[0] = 5;
        tail_a0[16..20].copy_from_slice(&(-4i32).to_le_bytes());
        let mut f1_payload = vec![0x81, 0x89];
        f1_payload.extend_from_slice(&tail_a0);

        let mut stream = Vec::new();
        stream.extend_from_slice(&frame(1, 0x20, &f1_payload));
        stream.extend_from_slice(&frame(2, 0x06, &[0x82, 0x83, 0x81, 0x84]));
        stream.extend_from_slice(&frame(3, 0x5B, &[0x80]));
        stream.extend_from_slice(&frame(4, 0x5B, &[0x80]));

        assert!(decode(&stream).is_none());
    }

    fn minimal_framed_line_part(payload: &[u8]) -> Vec<u8> {
        let mut data = Vec::new();
        data.extend_from_slice(b"V5_CFV2\x00");
        data.extend_from_slice(&[0u8; 24]);
        data.extend_from_slice(b"\x34\x12CATStorageProperty");
        data.extend_from_slice(&[0u8; 10]);
        data.extend_from_slice(b"CATUnicodeString");
        data.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont");
        data.extend_from_slice(&[0u8; 64]);
        for token in [1u8, 2, 3, 4] {
            data.extend_from_slice(&[0xB2, 0x03, FRAMED_LINE, payload.len() as u8, token]);
            data.extend_from_slice(payload);
        }
        data
    }

    #[test]
    fn short_line_rejects_malformed_tail_lengths() {
        let extent = Some([1.0, 3.0, 5.0, 9.0]);
        // 0-byte tail
        assert!(short_line(&[], extent).is_none());
        // 8-byte and 16-byte tails (multiples of 8, previously panicked OOB)
        assert!(short_line(&[0u8; 8], extent).is_none());
        assert!(short_line(&[0x1d, 0, 0, 0, 0, 0, 0, 0], extent).is_none());
        assert!(short_line(&[0u8; 16], extent).is_none());
        // Unaligned tails (2..7 and 10..15 bytes)
        for len in [2usize, 3, 4, 5, 6, 7, 10, 11, 15] {
            let mut tail = vec![0u8; len];
            tail[0] = 0x1d;
            assert!(
                short_line(&tail, extent).is_none(),
                "tail of len {len} should be rejected"
            );
        }
        // Valid 1-byte flag-only tail and 9-byte (1 + 8) tail still succeed
        assert!(short_line(&[0x1d], extent).is_some());
        let mut valid_9 = vec![0x0d];
        valid_9.extend_from_slice(&2.5f64.to_le_bytes());
        assert!(short_line(&valid_9, extent).is_some());
    }

    #[test]
    fn decode_rejects_malformed_framed_line_tails_and_empty_refs() {
        // 8-byte tail (minimal reproducer)
        let mut payload_8 = vec![0x81, 0x81];
        payload_8.extend_from_slice(&[0u8; 8]);
        assert!(decode(&minimal_framed_line_part(&payload_8)).is_none());

        // 16-byte tail
        let mut payload_16 = vec![0x81, 0x81];
        payload_16.extend_from_slice(&[0u8; 16]);
        assert!(decode(&minimal_framed_line_part(&payload_16)).is_none());

        // Unaligned 5-byte tail
        let mut payload_5 = vec![0x81, 0x81];
        payload_5.extend_from_slice(&[0x1d, 0, 0, 0, 0]);
        assert!(decode(&minimal_framed_line_part(&payload_5)).is_none());

        // Empty reference list (0x80 = 0 refs) with 1-byte and 8-byte tails
        assert!(decode(&minimal_framed_line_part(&[0x80, 0x1d])).is_none());
        let mut empty_refs_8 = vec![0x80];
        empty_refs_8.extend_from_slice(&[0u8; 8]);
        assert!(decode(&minimal_framed_line_part(&empty_refs_8)).is_none());
    }

    #[test]
    fn surface_extent_e7_rejects_overflow_and_short_payloads() {
        let mut records = OrderedRecords::new();

        // 21-byte 0xE7 payload with count = 0x20000000 (wraps 8 * count on 32-bit wasm32).
        let mut wrap_e7 = vec![0x80];
        wrap_e7.extend_from_slice(&[0u8; 12]);
        wrap_e7.extend_from_slice(&0x2000_0000u32.to_le_bytes());
        wrap_e7.extend_from_slice(&[0u8; 4]);
        assert_eq!(wrap_e7.len(), 21);
        records.insert(1, 0xE7, wrap_e7);
        assert_eq!(surface_extent(&records, 1), None);

        // Short payload with enough room for count (at + 20) but not first double (at + 28).
        let mut short_first = vec![0x80];
        short_first.extend_from_slice(&[0u8; 12]);
        short_first.extend_from_slice(&2u32.to_le_bytes());
        short_first.extend_from_slice(&[0u8; 8]);
        assert_eq!(short_first.len(), 25);
        records.insert(2, 0xE7, short_first);
        assert_eq!(surface_extent(&records, 2), None);

        // count < 2 is rejected even when payload has plenty of room.
        let mut count_one = vec![0x80];
        count_one.extend_from_slice(&[0u8; 12]);
        count_one.extend_from_slice(&1u32.to_le_bytes());
        count_one.extend_from_slice(&[0u8; 64]);
        records.insert(3, 0xE7, count_one);
        assert_eq!(surface_extent(&records, 3), None);

        // Valid two-lane 0xE7 payload still succeeds.
        let mut valid_e7 = vec![0x80];
        for (low, high) in [(1.5f64, 4.5f64), (-2.0f64, 8.0f64)] {
            valid_e7.extend_from_slice(&[0u8; 12]);
            valid_e7.extend_from_slice(&2u32.to_le_bytes());
            valid_e7.extend_from_slice(&[0u8; 4]);
            valid_e7.extend_from_slice(&low.to_le_bytes());
            valid_e7.extend_from_slice(&high.to_le_bytes());
            valid_e7.extend_from_slice(&[0u8; 8]); // two u32 multiplicities
        }
        records.insert(4, 0xE7, valid_e7);
        assert_eq!(surface_extent(&records, 4), Some([1.5, 4.5, -2.0, 8.0]));
    }

    #[test]
    fn decode_fails_closed_on_e7_count_overflow_stream() {
        let mut tail_e7 = vec![0u8; 12];
        tail_e7.extend_from_slice(&0x2000_0000u32.to_le_bytes());
        tail_e7.extend_from_slice(&[0u8; 4]);

        let mut data = Vec::new();
        data.extend_from_slice(b"V5_CFV2\x00");
        data.extend_from_slice(&[0u8; 24]);
        data.extend_from_slice(b"\x34\x12CATStorageProperty");
        data.extend_from_slice(&[0u8; 10]);
        data.extend_from_slice(b"CATUnicodeString");
        data.extend_from_slice(b"\xa0\x02\x00\x00\x00\x00\x34\x0aCATPrtCont");
        data.extend_from_slice(&[0u8; 64]);
        data.extend_from_slice(&[0xB2, 0x03, 0x34, (1 + tail_e7.len()) as u8, 1, 0x80]);
        data.extend_from_slice(&tail_e7);
        data.extend_from_slice(&[0xB2, 0x03, 0x18, 3, 2, 0x81, 0x81, 0x04]);
        data.extend_from_slice(&[0xB2, 0x03, 0x5F, 1, 3, 0x80]);
        data.extend_from_slice(&[0xB2, 0x03, 0x5F, 1, 4, 0x80]);

        assert!(decode(&data).is_none());
    }

    #[test]
    fn a_packed_patch_reads_only_a_well_formed_longer_trailer() {
        fn trailer(first: &[u8], second: &[u8], flags: [u8; 3]) -> Vec<u8> {
            let mut t = vec![0x05, 0x11, 0x05, 0x11];
            t.extend_from_slice(&[0u8; 64]);
            t.extend_from_slice(&flags);
            t.extend_from_slice(&[0u8; 64]);
            t.push(0x09);
            t.extend_from_slice(first);
            t.push(0x0d);
            t.extend_from_slice(second);
            t.extend_from_slice(&[7, 7]);
            t
        }
        let some: &[u8] = &[1, 0x0d];
        for flags in [[1, 1, 1], [5, 5, 1]] {
            assert!(long_trailer(&trailer(some, &[0], flags)));
            assert!(long_trailer(&trailer(some, some, flags)));
        }
        assert!(!long_trailer(&[0u8; 143]));
        assert!(!long_trailer(&trailer(&[2, 0x0d], some, [1, 1, 1])));
        assert!(!long_trailer(&trailer(some, some, [5, 1, 1])));
        let mut bad_end = trailer(some, some, [1, 1, 1]);
        *bad_end.last_mut().unwrap() = 0;
        assert!(!long_trailer(&bad_end));
    }

    fn param_payload(curve: u32, segment: i32, offset: f64) -> Vec<u8> {
        let mut payload = named(&[curve]);
        payload.extend_from_slice(&1u32.to_le_bytes());
        payload.extend_from_slice(&offset.to_le_bytes());
        payload.extend_from_slice(&segment.to_le_bytes());
        payload
    }

    #[test]
    fn fix_edges_handles_invalid_4ref_5ref_and_endpoint_reversal() {
        let mut records = OrderedRecords::new();

        // Curve 100 parameters
        records.insert(1, PARAMETER, param_payload(100, 0, 1.0));
        records.insert(2, PARAMETER, param_payload(100, 0, 5.0));
        records.insert(3, PARAMETER, param_payload(100, 2, 0.5));
        // Curve 200 parameter (for mismatched-curve tests)
        records.insert(4, PARAMETER, param_payload(200, 0, 2.0));
        // Non-edge record to verify non-edges stay untouched in order
        records.insert(5, CURVE, named(&[99]));

        // 10: 4-ref edge with missing `low` parameter -> removed
        records.insert(10, EDGE, named(&[500, 501, 999, 2]));
        // 11: 4-ref edge with missing `high` parameter -> removed
        records.insert(11, EDGE, named(&[500, 501, 1, 999]));
        // 12: 4-ref edge with mismatched curves (100 vs 200) -> removed
        records.insert(12, EDGE, named(&[500, 501, 1, 4]));
        // 13: 4-ref edge with ascending endpoints -> upgraded to 5-ref [100, 500, 501, 1, 2]
        records.insert(13, EDGE, named(&[500, 501, 1, 2]));
        // 14: 4-ref edge reversed by offset (same segment 0: 5.0 > 1.0) -> swapped
        records.insert(14, EDGE, named(&[500, 501, 2, 1]));
        // 15: 4-ref edge reversed by segment (2 > 0) -> swapped
        records.insert(15, EDGE, named(&[500, 501, 3, 2]));
        // 16: 5-ref edge with missing parameter -> kept unchanged
        records.insert(16, EDGE, named(&[777, 500, 501, 999, 2]));
        // 17: 5-ref edge with mismatched curves -> kept unchanged
        records.insert(17, EDGE, named(&[777, 500, 501, 1, 4]));
        // 18: 5-ref edge with valid same-curve reversed endpoints -> keeps curve 777 & swaps
        records.insert(18, EDGE, named(&[777, 500, 501, 3, 1]));
        // 19: 3-ref edge -> ignored and kept unchanged
        records.insert(19, EDGE, named(&[500, 501, 1]));

        fix_edges(&mut records);

        assert_eq!(
            records.order,
            vec![1, 2, 3, 4, 5, 13, 14, 15, 16, 17, 18, 19]
        );
        assert_eq!(records.map.len(), records.order.len());
        assert!(records.get(10).is_none());
        assert!(records.get(11).is_none());
        assert!(records.get(12).is_none());

        let refs_of = |id: u32| -> Vec<u32> {
            let (cls, payload) = records.get(id).expect("expected surviving edge");
            assert_eq!(cls, EDGE);
            e5_tokens::references(payload, TagMode::All)
                .expect("valid refs")
                .0
        };
        assert_eq!(refs_of(13), vec![100, 500, 501, 1, 2]);
        assert_eq!(refs_of(14), vec![100, 501, 500, 1, 2]);
        assert_eq!(refs_of(15), vec![100, 501, 500, 2, 3]);
        assert_eq!(refs_of(16), vec![777, 500, 501, 999, 2]);
        assert_eq!(refs_of(17), vec![777, 500, 501, 1, 4]);
        assert_eq!(refs_of(18), vec![777, 501, 500, 1, 3]);
        assert_eq!(refs_of(19), vec![500, 501, 1]);
    }

    #[test]
    fn fix_edges_zero_removals_preserves_order_and_payloads() {
        let mut records = OrderedRecords::new();
        records.insert(1, PARAMETER, param_payload(100, 0, 0.0));
        records.insert(2, PARAMETER, param_payload(100, 0, 1.0));
        records.insert(10, EDGE, named(&[500, 501, 1, 2]));
        records.insert(11, EDGE, named(&[100, 500, 501, 2, 1]));

        fix_edges(&mut records);

        assert_eq!(records.order, vec![1, 2, 10, 11]);
        assert_eq!(records.map.len(), 4);
        assert_eq!(
            e5_tokens::references(records.get(10).unwrap().1, TagMode::All)
                .unwrap()
                .0,
            vec![100, 500, 501, 1, 2]
        );
        assert_eq!(
            e5_tokens::references(records.get(11).unwrap().1, TagMode::All)
                .unwrap()
                .0,
            vec![100, 501, 500, 1, 2]
        );
    }

    #[test]
    fn fix_edges_all_records_removed_empties_order_and_map() {
        let mut records = OrderedRecords::new();
        records.insert(10, EDGE, named(&[500, 501, 998, 999]));
        records.insert(11, EDGE, named(&[500, 501, 997, 996]));

        fix_edges(&mut records);

        assert!(records.order.is_empty());
        assert!(records.map.is_empty());
    }

    #[test]
    fn fix_edges_batch_compaction_preserves_order_on_large_table() {
        let mut records = OrderedRecords::new();
        records.insert(1, PARAMETER, param_payload(100, 0, 0.0));
        records.insert(2, PARAMETER, param_payload(100, 0, 1.0));
        records.insert(3, PARAMETER, param_payload(200, 0, 0.5));

        let mut expected_order = vec![1u32, 2, 3];
        for i in 0..2_000u32 {
            let id = 10 + i;
            if i.is_multiple_of(4) {
                // Missing parameter -> removed
                records.insert(id, EDGE, named(&[500, 501, 999_999, 2]));
            } else if i.is_multiple_of(2) {
                // Mismatched curves -> removed
                records.insert(id, EDGE, named(&[500, 501, 1, 3]));
            } else {
                // Valid 4-ref edge -> survives in insertion order
                records.insert(id, EDGE, named(&[500, 501, 1, 2]));
                expected_order.push(id);
            }
        }

        fix_edges(&mut records);

        assert_eq!(records.order, expected_order);
        assert_eq!(records.map.len(), expected_order.len());
    }
}
