//! Early-V5 B-rep chain: frame it and hand it to ``e5_planar`` — port
//! of ``src/catpart/geometry/early_brep.py``.

use crate::bytes::u32_le;
use crate::geometry::e5_planar::{self, PlanarBodyMesh, Records};
use crate::geometry::store;
use std::collections::{HashMap, HashSet};

const CHAIN_MARK: [u8; 6] = [0xb3, 0x00, 0x00, 0x00, 0x00, 0x00];
/// Records that one file may walk over all its chain starts.
const MAX_RECORDS: usize = 200_000;
const MAX_PAYLOAD: usize = 1_000_000;
/// The widest E5 reference token has 3 bytes.
const MAX_ID: u32 = 1 << 24;
const VERTEX: u8 = 0xFE;

/// The E5 reference token for ``value``.
fn compact(value: u32) -> Vec<u8> {
    let bytes = value.to_le_bytes();
    match value {
        0..0x80 => vec![0x80 + bytes[0]],
        0x80..0x100 => vec![0x08, bytes[0]],
        0x100..0x10000 => vec![0x18, bytes[0], bytes[1]],
        _ => vec![0x38, bytes[0], bytes[1], bytes[2]],
    }
}

struct RawRecord {
    offset: usize,
    id: u32,
    class: u16,
    end: usize,
}

/// Records from ``start``, and if they are valid. A refused chain is still
/// walked to its end, so that the scan does not take a suffix for a chain.
fn walk(data: &[u8], start: usize) -> (Vec<RawRecord>, bool) {
    let mut out = Vec::new();
    let mut ids = HashSet::new();
    let mut valid = true;
    let mut pos = start;
    while data.len() - pos >= 16 && data[pos + 6..pos + 12] == CHAIN_MARK {
        let id = u32_le(data, pos);
        // At most MAX_PAYLOAD counts as valid, so a clamped length is refused
        // like the real one and the sum cannot wrap on wasm32.
        let length = (u32_le(data, pos + 12) as usize).min(MAX_PAYLOAD + 1);
        let end = pos + 21 + length;
        out.push(RawRecord {
            offset: pos,
            id,
            class: u16::from_le_bytes([data[pos + 4], data[pos + 5]]),
            end,
        });
        if length > MAX_PAYLOAD || end > data.len() {
            return (out, false);
        }
        if !ids.insert(id) || id >= MAX_ID {
            valid = false;
        }
        pos = end;
    }
    (out, valid)
}

/// The longest valid chain; empty when the file walks too many records.
fn longest_chain(data: &[u8]) -> Vec<RawRecord> {
    let mut best: Vec<RawRecord> = Vec::new();
    let mut seen: HashSet<usize> = HashSet::new();
    let mut walked = 0;
    let mut from = 0;
    while let Some(found) = store::find(data, &CHAIN_MARK, from, data.len()) {
        from = found + 1;
        let Some(start) = found.checked_sub(6) else {
            continue;
        };
        if seen.contains(&start) {
            continue;
        }
        let (records, valid) = walk(data, start);
        walked += records.len();
        if walked > MAX_RECORDS {
            return Vec::new();
        }
        seen.extend(records.iter().map(|record| record.offset));
        if valid && records.len() > best.len() {
            best = records;
        }
    }
    best
}

/// Class of a plane record; only a plane is known to carry flag byte 0x81.
const PLANE: u16 = 0x00C8;

/// ``(refs, tail)`` of an early body, or ``None`` when it is too short.
fn split(class: u16, body: &[u8]) -> Option<(Vec<u32>, &[u8])> {
    let flag_ok = |flag| matches!(flag, 0x00 | 0x80) || (class == PLANE && flag == 0x81);
    if body.len() < 9 || body[..4] != [0; 4] || !flag_ok(body[4]) {
        return None;
    }
    let count = u32_le(body, 5) as usize;
    if count > (body.len() - 9) / 4 {
        return None;
    }
    let refs: Vec<u32> = (0..count).map(|i| u32_le(body, 9 + 4 * i)).collect();
    if refs.iter().any(|&id| id >= MAX_ID) {
        return None;
    }
    Some((refs, &body[9 + 4 * count..]))
}

/// The compact token of the u32 count at ``off``.
fn compact_count(tail: &[u8], off: usize) -> Option<Vec<u8>> {
    let value = u32_le(tail, off);
    (value < MAX_ID).then(|| compact(value))
}

/// ``(id, class & 0xff, E5 payload)`` of the longest early chain in file
/// order, or ``None``.
fn frame_records(data: &[u8]) -> Option<Vec<(u32, u8, Vec<u8>)>> {
    let chain = longest_chain(data);
    if !chain.iter().any(|record| record.class == 0x208) {
        return None;
    }
    let mut parsed = Vec::with_capacity(chain.len());
    for record in &chain {
        let (refs, tail) = split(record.class, &data[record.offset + 16..record.end])?;
        parsed.push((record.id, record.class, refs, tail));
    }

    let ids: HashSet<u32> = parsed.iter().map(|record| record.0).collect();
    let mut records = Vec::with_capacity(parsed.len());
    for (id, class, refs, tail) in parsed {
        let tail = match class {
            0x208 | 0x209 => {
                if tail.len() < 4 {
                    return None;
                }
                [&compact_count(tail, 0)?, &tail[4..]].concat()
            }
            0x1FF => {
                let (pairs, rest) = tail.as_chunks::<6>();
                let mut out = Vec::new();
                for pair in pairs {
                    out.extend_from_slice(&pair[..2]);
                    out.extend(compact_count(pair, 2)?);
                }
                out.extend_from_slice(rest);
                out
            }
            0x200 => {
                if tail.len() == 3 && matches!(tail[2], 0x00 | 0x01) {
                    tail[..2].to_vec()
                } else if tail == [0x01, 0x00] || tail == [0xFF, 0xFF] {
                    tail.to_vec()
                } else {
                    return None;
                }
            }
            _ => tail.to_vec(),
        };
        if refs.iter().any(|reference| !ids.contains(reference)) {
            return None;
        }
        let mut payload = compact(u32::try_from(refs.len()).ok()?);
        for reference in refs {
            payload.extend(compact(reference));
        }
        payload.extend(tail);
        records.push((id, (class & 0xFF) as u8, payload));
    }
    Some(records)
}

/// An E5 payload of ``refs`` and ``tail``.
fn pack(refs: &[u32], tail: &[u8]) -> Option<Vec<u8>> {
    let mut out = compact(u32::try_from(refs.len()).ok()?);
    for &reference in refs {
        out.extend(compact(reference));
    }
    out.extend_from_slice(tail);
    Some(out)
}

/// The usual records of a chain that stores back-references, else ``None``
/// (``_unfold_back_references`` of the Python twin).
fn unfold_back_references(framed: &[(u32, u8, Vec<u8>)]) -> Option<Vec<(u32, u8, Vec<u8>)>> {
    let parsed: HashMap<u32, (u8, Vec<u32>, &[u8])> = framed
        .iter()
        .map(|(id, class, payload)| {
            let (refs, tail) = match e5_planar::references(payload) {
                Some((refs, end)) => (refs, &payload[end..]),
                None => (Vec::new(), payload.as_slice()),
            };
            (*id, (*class, refs, tail))
        })
        .collect();
    let is_class = |id: u32, class: u8| parsed.get(&id).is_some_and(|record| record.0 == class);

    let mut out = framed.to_vec();
    let mut bodies = 0;
    let mut ends_of: HashMap<u32, [u32; 4]> = HashMap::new();
    for (at, (id, class, _)) in framed.iter().enumerate() {
        let (id, class) = (*id, *class);
        let (_, refs, tail) = &parsed[&id];
        if class == e5_planar::BODY && refs.last() == Some(&id) {
            out[at].2 = pack(&refs[..refs.len() - 1], tail)?;
            bodies += 1;
        } else if class == e5_planar::FACE && refs.len() > 1 && is_class(refs[0], e5_planar::LOOP) {
            let mut turned = refs.clone();
            turned.rotate_right(1);
            out[at].2 = pack(&turned, tail)?;
        } else if class == e5_planar::LOOP {
            if refs.len() < 8 || (refs.len() - 2) % 6 != 0 || refs[refs.len() - 2] != id {
                return None;
            }
            let mut pairs = Vec::new();
            for &[pcurve, edge_use, par0, vertex0, par1, vertex1] in
                refs[..refs.len() - 2].as_chunks::<6>().0
            {
                let ends = [vertex0, vertex1, par0, par1];
                let (_, curve, use_tail) = parsed.get(&edge_use)?;
                if !(is_class(edge_use, e5_planar::EDGE_USE)
                    && curve.len() == 1
                    && *use_tail == [0x01, 0x00]
                    && is_class(par0, e5_planar::PARAMETER)
                    && is_class(par1, e5_planar::PARAMETER)
                    && is_class(vertex0, VERTEX)
                    && is_class(vertex1, VERTEX))
                {
                    return None;
                }
                if *ends_of.entry(edge_use).or_insert(ends) != ends {
                    return None;
                }
                pairs.extend([pcurve, edge_use]);
            }
            out[at].2 = pack(&pairs, tail)?;
        }
    }
    if bodies == 0 || ends_of.is_empty() {
        return None;
    }
    for record in &mut out {
        let Some(ends) = ends_of.get(&record.0) else {
            continue;
        };
        let mut refs = vec![parsed[&record.0].1[0]];
        refs.extend(ends);
        record.2 = pack(&refs, &[0x01, 0x00, 0x80])?;
    }
    Some(out)
}

fn decode_framed(framed: &[(u32, u8, Vec<u8>)]) -> Option<PlanarBodyMesh> {
    e5_planar::decode_records(&Records {
        order: framed.iter().map(|record| record.0).collect(),
        map: framed
            .iter()
            .map(|(id, class, payload)| (*id, (*class, payload.as_slice())))
            .collect(),
    })
}

/// The mesh of the longest early chain, or ``None``.
pub(crate) fn decode(data: &[u8]) -> Option<PlanarBodyMesh> {
    let framed = frame_records(data)?;
    decode_framed(&framed).or_else(|| decode_framed(&unfold_back_references(&framed)?))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One early record; the length field does not count 5 body bytes.
    fn record(id: u32, class: u16, refs: &[u32], tail: &[u8]) -> Vec<u8> {
        let mut out = id.to_le_bytes().to_vec();
        out.extend(class.to_le_bytes());
        out.extend(CHAIN_MARK);
        out.extend(((4 + 4 * refs.len() + tail.len()) as u32).to_le_bytes());
        out.extend([0; 5]);
        out.extend((refs.len() as u32).to_le_bytes());
        out.extend(refs.iter().flat_map(|id| id.to_le_bytes()));
        out.extend(tail);
        out
    }

    #[test]
    fn a_chain_becomes_e5_payloads() {
        let chain = [
            record(300, 0x208, &[3], &[1, 0, 0, 0, 9]),
            record(3, 0x200, &[1, 4], &[0x82, 1, 0]),
            record(4, 0x209, &[300], &[2, 0, 0, 0, 7]),
            record(1, 0x0D, &[], &[5, 0, 0, 0]),
            record(5, 0x1FF, &[], &[1, 0, 200, 0, 0, 0, 8]),
        ]
        .concat();
        let framed = frame_records(&chain).unwrap();
        assert_eq!(
            framed,
            [
                (300, 0x08, vec![0x81, 0x83, 0x81, 9]),
                (3, 0x00, vec![0x82, 0x81, 0x84, 0x82, 1]),
                (4, 0x09, vec![0x81, 0x18, 44, 1, 0x82, 7]),
                (1, 0x0D, vec![0x80, 5, 0, 0, 0]),
                (5, 0xFF, vec![0x80, 1, 0, 0x08, 200, 8]),
            ]
        );
    }

    #[test]
    fn only_a_plane_may_carry_flag_0x81() {
        let body = record(2, 0x208, &[], &[0; 4]);
        let flagged = |class| {
            let mut first = record(1, class, &[], &[0; 24]);
            first[20] = 0x81;
            [first, body.clone()].concat()
        };
        assert!(frame_records(&flagged(PLANE)).is_some());
        assert!(frame_records(&flagged(0x00C9)).is_none());
    }

    #[test]
    fn malformed_chains_fail_closed() {
        let body = record(2, 0x208, &[], &[0; 4]);
        assert!(frame_records(&body).is_some());
        assert!(frame_records(&body[..5]).is_none());
        // A length or a count that would wrap a 32-bit usize.
        let mut long = body.clone();
        long[12..16].copy_from_slice(&u32::MAX.to_le_bytes());
        assert!(frame_records(&long).is_none());
        let mut count = body.clone();
        count[21..25].copy_from_slice(&0x4000_0001_u32.to_le_bytes());
        assert!(frame_records(&count).is_none());
        // An id over 24 bits or a repeated id refuses the good suffix too.
        let wide = record(1 << 24, 0x0D, &[], &[]);
        let twice = record(1, 0x0D, &[], &[]).repeat(2);
        assert!(frame_records(&[wide, body.clone()].concat()).is_none());
        assert!(frame_records(&[twice, body].concat()).is_none());
        // A reference outside the chain, a face tail that is not 3 bytes.
        assert!(frame_records(&record(2, 0x208, &[9], &[0; 4])).is_none());
        let face = |tail| [record(1, 0x200, &[], tail), record(2, 0x208, &[], &[0; 4])].concat();
        assert!(frame_records(&face(&[1, 0, 0])).is_some());
        assert!(frame_records(&face(&[1, 0, 0, 0])).is_none());
    }
}
