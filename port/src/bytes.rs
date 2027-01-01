//! Crate-internal low-level binary readers, header helpers, P1g count
//! decoders, Boyer-Moore-Horspool byte search, and ASCII predicates.
//!
//! Centralizes the shared byte utilities used across `port/src/` without
//! exporting any new public crate API. Checked and panicking readers are
//! named explicitly so call sites keep their exact bounds semantics and
//! numeric widening rules (spec §2.2).

/// Checked little-endian `u32` read at `at`, returning `None` if fewer than
/// 4 bytes remain (overflow-safe near `usize::MAX`).
#[inline]
pub(crate) fn try_u32_le(data: &[u8], at: usize) -> Option<u32> {
    let bytes = *data.get(at..)?.first_chunk::<4>()?;
    Some(u32::from_le_bytes(bytes))
}

/// Checked little-endian `f64` read at `at`, returning `None` if fewer than
/// 8 bytes remain (overflow-safe near `usize::MAX`).
#[inline]
pub(crate) fn try_f64_le(data: &[u8], at: usize) -> Option<f64> {
    let bytes = *data.get(at..)?.first_chunk::<8>()?;
    Some(f64::from_le_bytes(bytes))
}

/// Panicking little-endian `u16` read at `at`.
#[inline]
pub(crate) fn u16_le(data: &[u8], at: usize) -> u16 {
    u16::from_le_bytes([data[at], data[at + 1]])
}

/// Panicking little-endian `u32` read at `at`.
#[inline]
pub(crate) fn u32_le(data: &[u8], at: usize) -> u32 {
    u32::from_le_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]])
}

/// Panicking big-endian `u32` read at `at`.
#[inline]
pub(crate) fn u32_be(data: &[u8], at: usize) -> u32 {
    u32::from_be_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]])
}

/// Panicking little-endian `i16` read at `at`.
#[inline]
pub(crate) fn i16_le(data: &[u8], at: usize) -> i16 {
    i16::from_le_bytes([data[at], data[at + 1]])
}

/// Panicking little-endian `i32` read at `at`.
#[inline]
pub(crate) fn i32_le(data: &[u8], at: usize) -> i32 {
    i32::from_le_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]])
}

/// Panicking little-endian `f64` read at `at`.
#[inline]
pub(crate) fn f64_le(data: &[u8], at: usize) -> f64 {
    f64::from_le_bytes([
        data[at],
        data[at + 1],
        data[at + 2],
        data[at + 3],
        data[at + 4],
        data[at + 5],
        data[at + 6],
        data[at + 7],
    ])
}

/// Panicking little-endian `f32` read widened once to `f64` (spec §2.2).
#[inline]
pub(crate) fn f32_le_widen(data: &[u8], at: usize) -> f64 {
    f32::from_le_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]]) as f64
}

/// Panicking big-endian `f32` read at `at`.
#[inline]
pub(crate) fn f32_be(data: &[u8], at: usize) -> f32 {
    f32::from_be_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]])
}

/// Panicking big-endian `f32` read widened once to `f64` (spec §2.2).
#[inline]
pub(crate) fn f32_be_widen(data: &[u8], at: usize) -> f64 {
    f32::from_be_bytes([data[at], data[at + 1], data[at + 2], data[at + 3]]) as f64
}

/// Big-endian `u32` at header offset `8..12` cast to `usize`, or `0` when
/// `data.len() < 12`.
#[inline]
pub(crate) fn outer_dword8(data: &[u8]) -> usize {
    if data.len() < 12 {
        return 0;
    }
    u32::from_be_bytes([data[8], data[9], data[10], data[11]]) as usize
}

/// P1g count decoder (`u8`, or `0xFF` escaping to `u32le`) that panics when
/// `pos` is out of bounds or fewer than 4 bytes follow `0xFF`.
///
/// Backs `pub fn geometry::facets::read_count`.
#[inline]
pub(crate) fn read_p1g_panicking(data: &[u8], pos: usize) -> (u32, usize) {
    if data[pos] == 0xFF {
        (u32_le(data, pos + 1), pos + 5)
    } else {
        (u32::from(data[pos]), pos + 1)
    }
}

/// P1g count decoder (`u8`, or `0xFF` escaping to `u32le`) that zero-pads a
/// truncated `0xFF` escape payload and still returns `pos + 5` (mirroring
/// Python's `int.from_bytes(data[pos + 1 : pos + 5], "little")`). Panics if
/// `pos >= data.len()`.
#[inline]
pub(crate) fn read_p1g_zeropad(data: &[u8], pos: usize) -> (u32, usize) {
    if data[pos] == 0xFF {
        let end = (pos + 5).min(data.len());
        let mut value: u32 = 0;
        for (i, b) in data[pos + 1..end].iter().enumerate() {
            value |= u32::from(*b) << (8 * i);
        }
        (value, pos + 5)
    } else {
        (u32::from(data[pos]), pos + 1)
    }
}

/// Checked variant of [`read_p1g_zeropad`]: returns `None` when
/// `pos >= data.len()`, and otherwise preserves zero-padding on short `0xFF`
/// escapes with a `pos + 5` next offset.
#[inline]
pub(crate) fn read_p1g_zeropad_checked(data: &[u8], pos: usize) -> Option<(u32, usize)> {
    if pos >= data.len() {
        None
    } else {
        Some(read_p1g_zeropad(data, pos))
    }
}

/// Strict checked P1g count decoder: returns `None` when `pos >= data.len()`
/// or when fewer than 4 bytes follow `0xFF` (overflow-safe near `usize::MAX`).
#[inline]
pub(crate) fn read_p1g_strict(data: &[u8], pos: usize) -> Option<(u32, usize)> {
    match *data.get(pos)? {
        0xFF => Some((try_u32_le(data, pos.checked_add(1)?)?, pos.checked_add(5)?)),
        value => Some((u32::from(value), pos.checked_add(1)?)),
    }
}

/// First occurrence of `needle` in `data[start..end]`, with `end` clamped to
/// `data.len()` and `start >= end` checked before `needle.is_empty()`.
///
/// Uses Boyer-Moore-Horspool with a 256-entry byte shift table.
pub(crate) fn find(data: &[u8], needle: &[u8], start: usize, end: usize) -> Option<usize> {
    let end = end.min(data.len());
    if start >= end {
        return None;
    }
    let n = needle.len();
    if n == 0 {
        return Some(start);
    }
    if end - start < n {
        return None;
    }
    let mut shift = [n; 256];
    for (i, &byte) in needle[..n - 1].iter().enumerate() {
        shift[byte as usize] = n - 1 - i;
    }
    let mut pos = start + n - 1; // the window's last byte position
    loop {
        let window = pos + 1 - n;
        if &data[window..window + n] == needle {
            return Some(window);
        }
        let step = shift[data[pos] as usize];
        if pos + step >= end {
            return None;
        }
        pos += step;
    }
}

/// First occurrence of `needle` at or after `from` inside `haystack`.
///
/// Matches Python's `haystack.find(needle, from)` for empty needles
/// (`Some(from.min(haystack.len()))`) and delegates non-empty searches to
/// Boyer-Moore-Horspool [`find`].
#[inline]
pub(crate) fn find_from(haystack: &[u8], needle: &[u8], from: usize) -> Option<usize> {
    if needle.is_empty() {
        return Some(from.min(haystack.len()));
    }
    find(haystack, needle, from, haystack.len())
}

/// First occurrence of `needle` strictly inside `haystack[start..end]`,
/// returning `None` when `end > haystack.len()` (no silent clamping).
///
/// Preserves empty-needle behavior (`Some(start.min(end))`) and delegates
/// non-empty searches to Boyer-Moore-Horspool [`find`].
#[inline]
pub(crate) fn find_strict_end(
    haystack: &[u8],
    needle: &[u8],
    start: usize,
    end: usize,
) -> Option<usize> {
    if needle.is_empty() {
        return Some(start.min(end));
    }
    if end > haystack.len() {
        return None;
    }
    find(haystack, needle, start, end)
}

/// Printable ASCII predicate (`0x20..=0x7E`, matching Python `str.isprintable`
/// on an ASCII-decoded string).
#[inline]
pub(crate) fn ascii_printable(bytes: &[u8]) -> bool {
    bytes.iter().all(|&b| (0x20..=0x7e).contains(&b))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn checked_readers_handle_bounds_and_usize_max_overflow() {
        let buf = [
            0x78, 0x56, 0x34, 0x12, // u32le = 0x12345678
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xF0, 0x3F, // f64le = 1.0
        ];
        assert_eq!(try_u32_le(&buf, 0), Some(0x1234_5678));
        assert_eq!(try_f64_le(&buf, 4), Some(1.0));

        // Short tail.
        assert_eq!(try_u32_le(&buf, 9), None);
        assert_eq!(try_f64_le(&buf, 5), None);

        // Near usize::MAX must return None without arithmetic overflow.
        for at in [usize::MAX, usize::MAX - 1, usize::MAX - 3, usize::MAX - 7] {
            assert_eq!(try_u32_le(&buf, at), None);
            assert_eq!(try_f64_le(&buf, at), None);
        }
    }

    #[test]
    fn panicking_readers_decode_expected_values() {
        let mut buf = Vec::new();
        buf.extend_from_slice(&0x1234_u16.to_le_bytes());
        buf.extend_from_slice(&0xDEAD_BEEF_u32.to_le_bytes());
        buf.extend_from_slice(&3.5_f64.to_le_bytes());
        buf.extend_from_slice(&1.25_f32.to_le_bytes());

        assert_eq!(u16_le(&buf, 0), 0x1234);
        assert_eq!(u32_le(&buf, 2), 0xDEAD_BEEF);
        assert_eq!(f64_le(&buf, 6), 3.5);
        assert_eq!(f32_le_widen(&buf, 14), f64::from(1.25_f32));
    }

    #[test]
    #[should_panic]
    fn u16_le_panics_out_of_bounds() {
        let _ = u16_le(&[0x01], 0);
    }

    #[test]
    #[should_panic]
    fn u32_le_panics_out_of_bounds() {
        let _ = u32_le(&[0x01, 0x02, 0x03], 0);
    }

    #[test]
    #[should_panic]
    fn f64_le_panics_out_of_bounds() {
        let _ = f64_le(&[0u8; 7], 0);
    }

    #[test]
    #[should_panic]
    fn f32_le_widen_panics_out_of_bounds() {
        let _ = f32_le_widen(&[0u8; 3], 0);
    }

    #[test]
    fn signed_and_big_endian_readers_decode_expected_values() {
        let buf = [
            0xAA, 0x78, 0x56, 0x34, 0x12, 0xFE, 0xFF, 0x80, 0x00, 0x00, 0x80,
        ];
        assert_eq!(u32_be(&buf, 1), 0x7856_3412);
        assert_eq!(i16_le(&buf, 5), -2);
        assert_eq!(
            i32_le(&buf, 7),
            i32::from_le_bytes([0x80, 0x00, 0x00, 0x80])
        );

        let samples: [f32; 6] = [
            0.1_f32,
            -0.0_f32,
            f32::MIN_POSITIVE,
            f32::from_bits(1),
            f32::INFINITY,
            -42.75_f32,
        ];
        for sample in samples {
            let mut be = vec![0x00, 0x01];
            be.extend_from_slice(&sample.to_be_bytes());
            let expected_f64 = sample as f64;
            assert_eq!(f32_be(&be, 2).to_bits(), sample.to_bits());
            assert_eq!(f32_be_widen(&be, 2).to_bits(), expected_f64.to_bits());
        }
        assert_ne!(
            f32_be_widen(&0.1_f32.to_be_bytes(), 0).to_bits(),
            0.1_f64.to_bits()
        );
    }

    #[test]
    #[should_panic]
    fn u32_be_panics_out_of_bounds() {
        let _ = u32_be(&[0x01, 0x02, 0x03, 0x04], 1);
    }

    #[test]
    #[should_panic]
    fn i16_le_panics_out_of_bounds() {
        let _ = i16_le(&[0x01, 0x02], 1);
    }

    #[test]
    #[should_panic]
    fn i32_le_panics_out_of_bounds() {
        let _ = i32_le(&[0x01, 0x02, 0x03], 0);
    }

    #[test]
    #[should_panic]
    fn f32_be_panics_out_of_bounds() {
        let _ = f32_be(&[0u8; 3], 0);
    }

    #[test]
    #[should_panic]
    fn f32_be_widen_panics_out_of_bounds() {
        let _ = f32_be_widen(&[0u8; 4], 1);
    }

    #[test]
    fn outer_dword8_handles_short_and_valid_buffers() {
        assert_eq!(outer_dword8(&[]), 0);
        assert_eq!(outer_dword8(&[0xFF; 11]), 0);

        let mut hdr = [0u8; 12];
        hdr[8..12].copy_from_slice(&0x0001_0203_u32.to_be_bytes());
        assert_eq!(outer_dword8(&hdr), 0x0001_0203);
    }

    #[test]
    fn p1g_variants_agree_on_normal_and_full_escape() {
        let buf = [0x07, 0xFF, 0x78, 0x56, 0x34, 0x12];
        assert_eq!(read_p1g_panicking(&buf, 0), (7, 1));
        assert_eq!(read_p1g_zeropad(&buf, 0), (7, 1));
        assert_eq!(read_p1g_zeropad_checked(&buf, 0), Some((7, 1)));
        assert_eq!(read_p1g_strict(&buf, 0), Some((7, 1)));

        assert_eq!(read_p1g_panicking(&buf, 1), (0x1234_5678, 6));
        assert_eq!(read_p1g_zeropad(&buf, 1), (0x1234_5678, 6));
        assert_eq!(read_p1g_zeropad_checked(&buf, 1), Some((0x1234_5678, 6)));
        assert_eq!(read_p1g_strict(&buf, 1), Some((0x1234_5678, 6)));
    }

    #[test]
    fn p1g_short_escape_contracts_preserved() {
        // Only 2 bytes after 0xFF instead of 4.
        let short = [0xFF, 0x34, 0x12];

        // zeropad zero-pads missing high bytes and still advances by 5.
        assert_eq!(read_p1g_zeropad(&short, 0), (0x0000_1234, 5));
        assert_eq!(read_p1g_zeropad_checked(&short, 0), Some((0x0000_1234, 5)));
        assert_eq!(read_p1g_zeropad_checked(&short, 3), None);

        // strict rejects truncated 0xFF payloads and usize::MAX cleanly.
        assert_eq!(read_p1g_strict(&short, 0), None);
        assert_eq!(read_p1g_strict(&short, 3), None);
        assert_eq!(read_p1g_strict(&short, usize::MAX), None);
    }

    #[test]
    #[should_panic]
    fn read_p1g_panicking_panics_on_short_escape() {
        let _ = read_p1g_panicking(&[0xFF, 0x34, 0x12], 0);
    }

    #[test]
    fn byte_search_clamping_vs_strict_end_and_empty_needle() {
        let hay = b"abcCATUnicodeStringxyz";

        // find clamps end past hay.len().
        assert_eq!(find(hay, b"CATUnicodeString", 0, 100), Some(3));
        assert_eq!(find(hay, b"CATUnicodeString", 3, 19), Some(3));
        assert_eq!(find(hay, b"CATUnicodeString", 3, 18), None);
        // find checks start >= end before needle.is_empty().
        assert_eq!(find(hay, b"", hay.len(), hay.len()), None);
        assert_eq!(find(hay, b"", 5, 5), None);
        assert_eq!(find(hay, b"", 5, 10), Some(5));

        // find_from handles empty needle and multi-byte BMH search.
        assert_eq!(find_from(hay, b"xyz", 0), Some(19));
        assert_eq!(find_from(hay, b"xyz", 20), None);
        assert_eq!(find_from(hay, b"", 100), Some(hay.len()));

        // find_strict_end rejects end > hay.len() without clamping.
        assert_eq!(find_strict_end(hay, b"CATUnicodeString", 0, 100), None);
        assert_eq!(
            find_strict_end(hay, b"CATUnicodeString", 0, hay.len()),
            Some(3)
        );
        assert_eq!(find_strict_end(hay, b"", 10, 5), Some(5));
        assert_eq!(find_strict_end(hay, b"", 2, 100), Some(2));
    }

    #[test]
    fn ascii_printable_boundaries() {
        assert!(ascii_printable(b""));
        assert!(ascii_printable(b" ~AZaz09!"));
        assert!(!ascii_printable(&[0x1F]));
        assert!(ascii_printable(&[0x20]));
        assert!(ascii_printable(&[0x7E]));
        assert!(!ascii_printable(&[0x7F]));
        assert!(!ascii_printable(b"hello\x00world"));
    }
}
