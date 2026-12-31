//! Shared scalar binary readers for geometry decoders.
//!
//! Centralizes the little-endian and big-endian primitive reads used across
//! `port/src/geometry/`. Panicking helpers index directly into the slice and
//! match the unchecked slice-indexing semantics of the decoders that validate
//! bounds ahead of time; `try_*` helpers return `Option` using checked offset
//! arithmetic and `slice::get`.
//!
//! Float widening helpers (`f32_le_f64`, `f32_be_f64`) perform the single
//! exact `f32 as f64` widening required by the numeric contract
//! (`port/src/lib.rs`, spec §2.2).

#[inline]
pub(crate) fn u16_le(data: &[u8], off: usize) -> u16 {
    u16::from_le_bytes([data[off], data[off + 1]])
}

#[inline]
pub(crate) fn u32_le(data: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
}

#[inline]
pub(crate) fn u32_be(data: &[u8], off: usize) -> u32 {
    u32::from_be_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
}

#[inline]
pub(crate) fn i16_le(data: &[u8], off: usize) -> i16 {
    i16::from_le_bytes([data[off], data[off + 1]])
}

#[inline]
pub(crate) fn i32_le(data: &[u8], off: usize) -> i32 {
    i32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
}

#[inline]
pub(crate) fn f64_le(data: &[u8], off: usize) -> f64 {
    f64::from_le_bytes([
        data[off],
        data[off + 1],
        data[off + 2],
        data[off + 3],
        data[off + 4],
        data[off + 5],
        data[off + 6],
        data[off + 7],
    ])
}

#[inline]
pub(crate) fn f32_le_f64(data: &[u8], off: usize) -> f64 {
    f32::from_le_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]]) as f64
}

#[inline]
pub(crate) fn f32_be(data: &[u8], off: usize) -> f32 {
    f32::from_be_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]])
}

#[inline]
pub(crate) fn f32_be_f64(data: &[u8], off: usize) -> f64 {
    f32::from_be_bytes([data[off], data[off + 1], data[off + 2], data[off + 3]]) as f64
}

#[inline]
pub(crate) fn try_u32_le(data: &[u8], off: usize) -> Option<u32> {
    let end = off.checked_add(4)?;
    let bytes = data.get(off..end)?;
    Some(u32::from_le_bytes([bytes[0], bytes[1], bytes[2], bytes[3]]))
}

#[inline]
pub(crate) fn try_f64_le(data: &[u8], off: usize) -> Option<f64> {
    let end = off.checked_add(8)?;
    let bytes = data.get(off..end)?;
    Some(f64::from_le_bytes([
        bytes[0], bytes[1], bytes[2], bytes[3], bytes[4], bytes[5], bytes[6], bytes[7],
    ]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn integer_endianness_and_signedness() {
        let buf = [
            0xAA, 0x34, 0x12, 0x78, 0x56, 0x34, 0x12, 0xFE, 0xFF, 0x80, 0x00, 0x00, 0x80,
        ];
        assert_eq!(u16_le(&buf, 1), 0x1234);
        assert_eq!(u32_le(&buf, 3), 0x1234_5678);
        assert_eq!(u32_be(&buf, 3), 0x7856_3412);
        assert_eq!(i16_le(&buf, 7), -2);
        assert_eq!(
            i32_le(&buf, 9),
            i32::from_le_bytes([0x80, 0x00, 0x00, 0x80])
        );
        assert_eq!(try_u32_le(&buf, 3), Some(0x1234_5678));
    }

    #[test]
    fn float_endianness_and_exact_f32_to_f64_widening() {
        let val_f64: f64 = -1234.567890123456;
        let mut buf_f64 = vec![0xFF];
        buf_f64.extend_from_slice(&val_f64.to_le_bytes());
        assert_eq!(f64_le(&buf_f64, 1).to_bits(), val_f64.to_bits());
        assert_eq!(
            try_f64_le(&buf_f64, 1).map(f64::to_bits),
            Some(val_f64.to_bits())
        );

        // Exact f32 -> f64 widening: 0.1_f32 widened to f64 preserves the f32 representation,
        // NOT the f64 literal 0.1_f64.
        let samples: [f32; 6] = [
            0.1_f32,
            -0.0_f32,
            f32::MIN_POSITIVE,
            f32::from_bits(1), // smallest positive subnormal
            f32::INFINITY,
            -42.75_f32,
        ];
        for sample in samples {
            let mut le = vec![0x00, 0x01];
            le.extend_from_slice(&sample.to_le_bytes());
            let mut be = vec![0x00, 0x01];
            be.extend_from_slice(&sample.to_be_bytes());

            let expected_f64 = sample as f64;
            assert_eq!(f32_le_f64(&le, 2).to_bits(), expected_f64.to_bits());
            assert_eq!(f32_be(&be, 2).to_bits(), sample.to_bits());
            assert_eq!(f32_be_f64(&be, 2).to_bits(), expected_f64.to_bits());
        }
        assert_ne!(
            f32_le_f64(&0.1_f32.to_le_bytes(), 0).to_bits(),
            0.1_f64.to_bits()
        );
    }

    #[test]
    fn checked_helpers_return_none_on_short_slices_and_overflow() {
        assert_eq!(try_u32_le(&[], 0), None);
        assert_eq!(try_u32_le(&[1, 2, 3], 0), None);
        assert_eq!(try_u32_le(&[1, 2, 3, 4], 1), None);
        assert_eq!(try_u32_le(&[1, 2, 3, 4], 4), None);
        assert_eq!(try_u32_le(&[1, 2, 3, 4], usize::MAX), None);
        assert_eq!(try_u32_le(&[1, 2, 3, 4], usize::MAX - 3), None);

        assert_eq!(try_f64_le(&[], 0), None);
        assert_eq!(try_f64_le(&[0; 7], 0), None);
        assert_eq!(try_f64_le(&[0; 8], 1), None);
        assert_eq!(try_f64_le(&[0; 8], 8), None);
        assert_eq!(try_f64_le(&[0; 8], usize::MAX), None);
        assert_eq!(try_f64_le(&[0; 8], usize::MAX - 7), None);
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
    fn f64_le_panics_out_of_bounds() {
        let _ = f64_le(&[0; 7], 0);
    }

    #[test]
    #[should_panic]
    fn f32_le_f64_panics_out_of_bounds() {
        let _ = f32_le_f64(&[0; 3], 0);
    }

    #[test]
    #[should_panic]
    fn f32_be_panics_out_of_bounds() {
        let _ = f32_be(&[0; 3], 0);
    }

    #[test]
    #[should_panic]
    fn f32_be_f64_panics_out_of_bounds() {
        let _ = f32_be_f64(&[0; 4], 1);
    }
}
