//! Shared E5 compact unsigned token and reference-list decoder — the 1:1 Rust
//! twin of ``src/catpart/geometry/e5_tokens.py``.
//!
//! CATIA V5 E5 records encode unsigned integers (counts and record IDs) as
//! compact tokens:
//!
//! * ``0x80..=0xFF``: inline value ``tag - 0x80`` (0..=127), 1 byte total.
//! * ``0x08..=0x78`` with low 3 bits zero (``tag & 0x07 == 0``): a 4-bit mask
//!   in bits 3..=6 selecting which of the four little-endian payload bytes
//!   follow.
//!
//! Two explicit tag-validation modes are supported:
//!
//! * [`TagMode::All`]: all 15 non-zero 4-bit masks (``0x08`` through ``0x78``).
//! * [`TagMode::E5Planar`]: only the 6 measured ``e5_planar`` masks
//!   (``0x08``, ``0x10``, ``0x18``, ``0x30``, ``0x38``, ``0x78``), failing
//!   closed with ``None`` on unmeasured masks.

/// Explicit tag-mask validation policy for E5 compact tokens.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum TagMode {
    /// All 15 non-zero 4-bit tag masks (`0x08..=0x78` with low 3 bits zero).
    All,
    /// Only the 6 measured `e5_planar` tag masks (`0x08`, `0x10`, `0x18`,
    /// `0x30`, `0x38`, `0x78`), failing closed on all other non-inline tags.
    E5Planar,
}

/// Decode one E5 compact unsigned token and the offset after it.
///
/// Returns `Some((value, next_offset))`, or `None` when `offset` is out of
/// bounds, the tag byte is invalid for `mode`, or the payload is truncated.
pub fn compact(payload: &[u8], mut offset: usize, mode: TagMode) -> Option<(u32, usize)> {
    if offset >= payload.len() {
        return None;
    }
    let tag = payload[offset];
    offset += 1;
    if tag >= 0x80 {
        return Some((u32::from(tag - 0x80), offset));
    }
    let valid = match mode {
        TagMode::All => tag != 0 && (tag & 0x07) == 0,
        TagMode::E5Planar => matches!(tag, 0x08 | 0x10 | 0x18 | 0x30 | 0x38 | 0x78),
    };
    if !valid {
        return None;
    }
    let mut value = 0u32;
    for index in 0..4 {
        if (tag >> (3 + index)) & 1 != 0 {
            if offset >= payload.len() {
                return None;
            }
            value |= u32::from(payload[offset]) << (8 * index);
            offset += 1;
        }
    }
    Some((value, offset))
}

/// Decode the counted reference list at the start of an E5 record.
///
/// Returns `Some((ids, next_offset))`, or `None` when the count or any entry
/// fails to decode or `count` exceeds the remaining payload bytes.
pub fn references(payload: &[u8], mode: TagMode) -> Option<(Vec<u32>, usize)> {
    let (count_u32, mut offset) = compact(payload, 0, mode)?;
    let count = count_u32 as usize;
    if count > payload.len() - offset {
        return None;
    }
    let mut ids = Vec::with_capacity(count);
    for _ in 0..count {
        let (value, next) = compact(payload, offset, mode)?;
        offset = next;
        ids.push(value);
    }
    Some((ids, offset))
}

#[cfg(test)]
mod tests {
    use super::*;

    const TRAILING: [u8; 5] = [0x11, 0x22, 0x33, 0x44, 0x55];
    const MEASURED_PLANAR_TAGS: [u8; 6] = [0x08, 0x10, 0x18, 0x30, 0x38, 0x78];
    const UNMEASURED_4BIT_TAGS: [u8; 9] = [0x20, 0x28, 0x40, 0x48, 0x50, 0x58, 0x60, 0x68, 0x70];

    fn reference_expected(tag: u8, trail: &[u8], mode: TagMode) -> Option<(u32, usize)> {
        if tag >= 0x80 {
            return Some((u32::from(tag - 0x80), 1));
        }
        if tag == 0 || (tag & 0x07) != 0 {
            return None;
        }
        if mode == TagMode::E5Planar && !MEASURED_PLANAR_TAGS.contains(&tag) {
            return None;
        }
        let mut value = 0u32;
        let mut used = 0usize;
        for byte_idx in 0..4 {
            if (tag & (0x08 << byte_idx)) != 0 {
                let b = *trail.get(used)?;
                value |= u32::from(b) << (8 * byte_idx);
                used += 1;
            }
        }
        Some((value, 1 + used))
    }

    #[test]
    fn compact_matches_reference_across_all_1536_cases_and_both_modes() {
        for mode in [TagMode::All, TagMode::E5Planar] {
            for tag in 0u8..=u8::MAX {
                for trail_len in 0..=5 {
                    let mut payload = Vec::with_capacity(1 + trail_len);
                    payload.push(tag);
                    payload.extend_from_slice(&TRAILING[..trail_len]);
                    let expected = reference_expected(tag, &TRAILING[..trail_len], mode);
                    assert_eq!(
                        compact(&payload, 0, mode),
                        expected,
                        "mismatch for mode={mode:?}, tag=0x{tag:02x}, trail_len={trail_len}"
                    );
                }
            }
        }
    }

    #[test]
    fn e5_planar_fails_closed_on_all_nine_unmeasured_masks() {
        for tag in UNMEASURED_4BIT_TAGS {
            let payload = [tag, 0x11, 0x22, 0x33, 0x44];
            assert!(
                compact(&payload, 0, TagMode::All).is_some(),
                "TagMode::All should decode 0x{tag:02x}"
            );
            assert_eq!(
                compact(&payload, 0, TagMode::E5Planar),
                None,
                "TagMode::E5Planar must fail closed on 0x{tag:02x}"
            );
            let refs_payload = [0x81, tag, 0x11, 0x22, 0x33, 0x44];
            assert!(references(&refs_payload, TagMode::All).is_some());
            assert_eq!(references(&refs_payload, TagMode::E5Planar), None);
        }
    }

    #[test]
    fn compact_and_references_handle_bounds_and_truncation() {
        for mode in [TagMode::All, TagMode::E5Planar] {
            assert_eq!(compact(&[], 0, mode), None);
            assert_eq!(compact(&[0x80], 1, mode), None);
            assert_eq!(references(&[], mode), None);
            assert_eq!(references(&[0x80], mode), Some((vec![], 1)));
            // Oversized count rejected by early remaining-length check.
            assert_eq!(references(&[0x78, 0xff, 0xff, 0xff, 0x7f], mode), None);
            // Truncated entry.
            assert_eq!(references(&[0x81, 0x18, 0x34], mode), None);
            // Non-zero offset.
            assert_eq!(
                compact(&[0x00, 0x18, 0x34, 0x12], 1, mode),
                Some((0x1234, 4))
            );
        }
    }
}
