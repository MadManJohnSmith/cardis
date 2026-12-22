//! Early-V5 B-rep chain: frame it and hand it to ``e5_planar`` — port
//! of ``src/catpart/geometry/early_brep.py``.

use crate::geometry::e5_planar::{self, PlanarBodyMesh, Records};
use crate::geometry::store;
use std::collections::{HashMap, HashSet};

const CHAIN_MARK: [u8; 6] = [0xb3, 0x00, 0x00, 0x00, 0x00, 0x00];
/// Records that one file may walk over all its chain starts.
const MAX_RECORDS: usize = 200_000;
const MAX_PAYLOAD: usize = 1_000_000;
/// The widest E5 reference token has 3 bytes.
const MAX_ID: u32 = 1 << 24;

fn u32_at(data: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
}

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

/// Records from ``start``, and if they are valid. A refused chain keeps the
/// offsets it walked, so that the scan does not try each of its suffixes.
fn walk(data: &[u8], start: usize) -> (Vec<RawRecord>, bool) {
    let mut out = Vec::new();
    let mut ids = HashSet::new();
    let mut pos = start;
    while data.len() - pos >= 16 && data[pos + 6..pos + 12] == CHAIN_MARK {
        let id = u32_at(data, pos);
        // At most MAX_PAYLOAD counts as valid, so a clamped length is refused
        // like the real one and the sum cannot wrap on wasm32.
        let length = (u32_at(data, pos + 12) as usize).min(MAX_PAYLOAD + 1);
        let end = pos + 21 + length;
        out.push(RawRecord {
            offset: pos,
            id,
            class: u16::from_le_bytes([data[pos + 4], data[pos + 5]]),
            end,
        });
        if !ids.insert(id) || id >= MAX_ID || length > MAX_PAYLOAD || end > data.len() {
            return (out, false);
        }
        pos = end;
    }
    (out, true)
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

/// ``(refs, tail)`` of an early body, or ``None`` when it is too short.
fn split(body: &[u8]) -> Option<(Vec<u32>, &[u8])> {
    if body.len() < 9 || body[..4] != [0; 4] || !matches!(body[4], 0x00 | 0x80) {
        return None;
    }
    let count = u32_at(body, 5) as usize;
    if count > (body.len() - 9) / 4 {
        return None;
    }
    let refs: Vec<u32> = (0..count).map(|i| u32_at(body, 9 + 4 * i)).collect();
    if refs.iter().any(|&id| id >= MAX_ID) {
        return None;
    }
    Some((refs, &body[9 + 4 * count..]))
}

/// The compact token of the u32 count at ``off``.
fn compact_count(tail: &[u8], off: usize) -> Option<Vec<u8>> {
    let value = u32_at(tail, off);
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
    let mut owner: HashMap<u32, u32> = HashMap::new();
    for record in &chain {
        let (refs, tail) = split(&data[record.offset + 16..record.end])?;
        if record.class == 0x200 && !refs.is_empty() {
            for &loop_id in &refs[1..] {
                owner.insert(loop_id, refs[0]);
            }
        }
        parsed.push((record.id, record.class, refs, tail));
    }

    let ids: HashSet<u32> = parsed.iter().map(|record| record.0).collect();
    let mut records = Vec::with_capacity(parsed.len());
    for (id, class, mut refs, tail) in parsed {
        let tail = match class {
            0x209 => {
                if tail.len() < 4 {
                    return None;
                }
                refs.extend(owner.get(&id));
                [&compact_count(tail, 0)?, &tail[4..], &[0, 0]].concat()
            }
            0x208 => {
                if tail.len() < 4 {
                    return None;
                }
                [&compact_count(tail, 0)?, &tail[4..]].concat()
            }
            0x0D | 0x1FE if tail.len() == 4 => compact_count(tail, 0)?,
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
                if tail.len() < 3 || !matches!(tail[2], 0x00 | 0x01) {
                    return None;
                }
                tail[..2].to_vec()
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

/// The mesh of the longest early chain, or ``None``.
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
                // The loop gets the surface id of its face.
                (4, 0x09, vec![0x82, 0x18, 44, 1, 0x81, 0x82, 7, 0, 0]),
                (1, 0x0D, vec![0x80, 0x85]),
                (5, 0xFF, vec![0x80, 1, 0, 0x08, 200, 8]),
            ]
        );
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
        // An id over 24 bits, a repeated id, a reference outside the chain.
        assert!(frame_records(&record(1 << 24, 0x208, &[], &[0; 4])).is_none());
        assert!(frame_records(&[body.clone(), body].concat()).is_none());
        assert!(frame_records(&record(2, 0x208, &[9], &[0; 4])).is_none());
    }
}
