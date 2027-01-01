//! An E5 B-rep stream written big-endian: swap its numbers for `e5_planar` —
//! the twin's `geometry/big_endian_brep.py`.

use super::e5_planar::{self, PlanarBodyMesh, Records};
use super::{grid, store};

const HEADER_BYTES: usize = grid::E5_HEADER_BYTES;
const MARK: [u8; 2] = [0xE5, 0x0D];

fn u32_be(data: &[u8], off: usize) -> u32 {
    u32::from_be_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
}

/// Each group of `width` bytes reversed, `None` when bytes are left over.
fn swap(data: &[u8], width: usize) -> Option<Vec<u8>> {
    data.len().is_multiple_of(width).then(|| {
        data.chunks(width)
            .flat_map(|group| group.iter().rev())
            .copied()
            .collect()
    })
}

/// The little-endian payload of one record.
fn translate(cls: u16, payload: &[u8]) -> Option<Vec<u8>> {
    if matches!(cls, 0x00C8..=0x00CC) {
        let mut out = payload[..payload.len().min(1)].to_vec();
        out.extend(swap(payload.get(1..).unwrap_or_default(), 8)?);
        return Some(out);
    }
    if !matches!(cls, 0x96 | 0x97 | 0x0E | 0x200 | 0x1FF | 0x208 | 0x209) {
        return Some(payload.to_vec());
    }
    let (_, refs_end) = e5_planar::references(payload)?;
    let (head, tail) = payload.split_at(refs_end);
    let mut out = head.to_vec();
    match cls {
        0x96 | 0x97 => out.extend(swap(tail, 8)?),
        0x0E => {
            if tail.len() < 4 || tail.len() as u64 != 4 + 12 * u64::from(u32_be(tail, 0)) {
                return None;
            }
            out.extend(tail[..4].iter().rev());
            for entry in tail[4..].chunks(12) {
                out.extend(entry[..8].iter().rev());
                out.extend(entry[8..].iter().rev());
            }
        }
        0x200 | 0x1FF => {
            if tail.len() != 3 {
                return None;
            }
            out.extend([tail[1], tail[0]]);
            if cls == 0x1FF {
                out.push(tail[2]);
            }
        }
        // A loop and a body: a compact count, then u16 words.
        _ => {
            let (_, words) = e5_planar::reference_token(tail, 0)?;
            out.extend(&tail[..words]);
            out.extend(swap(&tail[words..], 2)?);
        }
    }
    Some(out)
}

/// `(id, class, payload)` of every run of three records or more.
fn region_records<'a>(data: &'a [u8], lo: usize, hi: usize, out: &mut Vec<(u32, u16, &'a [u8])>) {
    let mut pos = lo;
    while pos + 2 <= hi {
        if data[pos..pos + 2] != MARK {
            pos += 1;
            continue;
        }
        let mut run = Vec::new();
        let mut walk = pos;
        while walk + HEADER_BYTES <= hi && data[walk..walk + 2] == MARK {
            let cls = u16::from_be_bytes([data[walk + 3], data[walk + 4]]);
            let length = u32_be(data, walk + 5) as usize;
            let record_id = u32_be(data, walk + 9);
            let start = walk + HEADER_BYTES;
            let Some(end) = start.checked_add(length) else {
                break;
            };
            if length > grid::E5_MAX_PAYLOAD || end > hi {
                break;
            }
            run.push((record_id, cls, &data[start..end]));
            walk = end;
        }
        if run.len() >= grid::E5_MIN_CHAIN {
            out.extend(run);
            pos = walk;
        } else {
            pos += 1;
        }
    }
}

/// The mesh of the largest body of a big-endian stream, or `None`.
pub fn decode(data: &[u8]) -> Option<PlanarBodyMesh> {
    decode_with_blocks(data, &store::valid_blocks(data))
}

/// [`decode`] over blocks that the caller has already scanned.
pub(crate) fn decode_with_blocks(
    data: &[u8],
    blocks: &[(usize, String)],
) -> Option<PlanarBodyMesh> {
    let mut framed = Vec::new();
    for container in ["CATPrtCont", "CATTTRSCont"] {
        for (lo, hi) in grid::regions_in_with_blocks(data, container, blocks) {
            region_records(data, lo, hi, &mut framed);
        }
        if !framed.is_empty() {
            break;
        }
    }
    let mut payloads = Vec::with_capacity(framed.len());
    for (record_id, cls, payload) in framed {
        payloads.push((record_id, (cls & 0xFF) as u8, translate(cls, payload)?));
    }
    let records = Records {
        order: payloads.iter().map(|record| record.0).collect(),
        map: payloads
            .iter()
            .map(|(id, cls, payload)| (*id, (*cls, payload.as_slice())))
            .collect(),
    };
    // A repeated id refuses the whole stream.
    if records.map.len() != records.order.len() {
        return None;
    }
    e5_planar::decode_records(&records)
}
