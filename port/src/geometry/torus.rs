//! Class-``0xcc`` E5 torus surface records: decode and evaluate — the
//! port of ``_torus_basis`` / ``_torus_point`` in the Python reference
//! module ``catpart.geometry.e5_planar``
//! (``src/catpart/geometry/e5_planar.py``).
//!
//! Evidence: ``docs/evidence/2026-12-13-n251-torus-0xcc.md`` (N-251,
//! issue #821). A ``0xcc`` payload is 201 bytes: a ``0x80`` lead byte
//! and 25 little-endian f64 words. The consumed words are the centre,
//! the orthonormal U/V/W axes (W the torus axis, ``W = U x V``), the
//! major radius R and the minor radius r; the other eleven words are
//! not consumed. Both surface parameters are arc lengths:
//! ``theta = u / R`` around the axis from U toward V and
//! ``phi = v / r`` around the tube from the outward radial direction
//! toward W. A degenerate record fails closed.
//!
//! ``e5_planar`` reads a face on it through a kind-2 fillet (N-250), or
//! when the face names the torus itself (a cap around the pole, #1197).
//!
//! Numeric contract (spec §2.2): decode module — all arithmetic in f64,
//! verbatim expression shape and order with the Python twin (the
//! ``suboptimal_flops`` allow is the pinned carve-out). See the crate
//! docs in ``../lib.rs`` for the full policy.
#![allow(clippy::suboptimal_flops)]

/// Payload length of a class-``0xcc`` torus record (bytes).
pub const TORUS_PAYLOAD_BYTES: usize = 201;

/// A decoded class-``0xcc`` torus.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct TorusBasis {
    pub origin: [f64; 3],
    pub u_axis: [f64; 3],
    pub v_axis: [f64; 3],
    pub w_axis: [f64; 3],
    pub major: f64,
    pub minor: f64,
}

fn dot(a: &[f64; 3], b: &[f64; 3]) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

/// Parse a class-``0xcc`` torus payload, or ``None`` (fail closed).
#[must_use]
pub fn torus_basis(payload: &[u8]) -> Option<TorusBasis> {
    if payload.len() != TORUS_PAYLOAD_BYTES || payload[0] != 0x80 {
        return None;
    }
    let mut values = [0.0_f64; 25];
    for (index, value) in values.iter_mut().enumerate() {
        let start = 1 + 8 * index;
        let mut word = [0_u8; 8];
        word.copy_from_slice(&payload[start..start + 8]);
        *value = f64::from_le_bytes(word);
    }
    if !values.iter().all(|value| value.is_finite()) {
        return None;
    }
    let triple = |at: usize| [values[at], values[at + 1], values[at + 2]];
    let (origin, u_axis, v_axis, w_axis) = (triple(0), triple(3), triple(6), triple(9));
    let (major, minor) = (values[12], values[13]);
    for axis in [&u_axis, &v_axis, &w_axis] {
        if (dot(axis, axis) - 1.0).abs() > 1e-9 {
            return None;
        }
    }
    let dots = [
        dot(&u_axis, &v_axis),
        dot(&u_axis, &w_axis),
        dot(&v_axis, &w_axis),
    ];
    if dots.iter().any(|value| value.abs() > 1e-9) {
        return None;
    }
    let cross = [
        u_axis[1] * v_axis[2] - u_axis[2] * v_axis[1],
        u_axis[2] * v_axis[0] - u_axis[0] * v_axis[2],
        u_axis[0] * v_axis[1] - u_axis[1] * v_axis[0],
    ];
    if (0..3).any(|i| (cross[i] - w_axis[i]).abs() > 1e-9) {
        return None;
    }
    if major <= 0.0 || minor <= 0.0 {
        return None;
    }
    Some(TorusBasis {
        origin,
        u_axis,
        v_axis,
        w_axis,
        major,
        minor,
    })
}

/// Evaluate a decoded torus at surface ``(u, v)``; ``None`` if not finite.
#[must_use]
pub fn torus_point(basis: &TorusBasis, u: f64, v: f64) -> Option<[f64; 3]> {
    let theta = u / basis.major;
    let phi = v / basis.minor;
    let ring = basis.major + basis.minor * phi.cos();
    let axial = basis.minor * phi.sin();
    let (cos_theta, sin_theta) = (theta.cos(), theta.sin());
    let mut point = [0.0_f64; 3];
    for (i, coordinate) in point.iter_mut().enumerate() {
        *coordinate = basis.origin[i]
            + ring * (cos_theta * basis.u_axis[i] + sin_theta * basis.v_axis[i])
            + axial * basis.w_axis[i];
    }
    if point.iter().all(|value| value.is_finite()) {
        Some(point)
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The synthetic fixture shared with ``tests/test_e5_torus.py``:
    /// centre (1.5, -2, 3.25), U = (0.6, 0.8, 0), V = (0, 0, 1),
    /// W = U x V = (0.8, -0.6, 0), R = 38, r = 2, then the eleven
    /// unconsumed words.
    fn fixture_words() -> [f64; 25] {
        let pi = std::f64::consts::PI;
        [
            1.5,
            -2.0,
            3.25,
            0.6,
            0.8,
            0.0,
            0.0,
            0.0,
            1.0,
            0.8,
            -0.6,
            0.0,
            38.0,
            2.0,
            0.0,
            pi,
            -pi / 2.0,
            3.0 * pi / 2.0,
            0.0,
            pi,
            -pi / 2.0,
            3.0 * pi / 2.0,
            38.0,
            2.0,
            0.0,
        ]
    }

    fn payload(words: &[f64; 25]) -> Vec<u8> {
        let mut out = vec![0x80_u8];
        for word in words {
            out.extend_from_slice(&word.to_le_bytes());
        }
        out
    }

    fn close(a: [f64; 3], b: [f64; 3]) -> bool {
        (0..3).all(|i| (a[i] - b[i]).abs() <= 1e-12)
    }

    #[test]
    fn decodes_the_synthetic_fixture() {
        let basis = torus_basis(&payload(&fixture_words())).expect("fixture decodes");
        assert_eq!(basis.origin, [1.5, -2.0, 3.25]);
        assert_eq!(basis.w_axis, [0.8, -0.6, 0.0]);
        assert_eq!((basis.major, basis.minor), (38.0, 2.0));
    }

    #[test]
    fn evaluates_arc_length_parameters() {
        let basis = torus_basis(&payload(&fixture_words())).expect("fixture decodes");
        let half_pi = std::f64::consts::FRAC_PI_2;
        // (0, 0): outer equator on U.
        let p = torus_point(&basis, 0.0, 0.0).expect("finite");
        assert!(close(p, [1.5 + 40.0 * 0.6, -2.0 + 40.0 * 0.8, 3.25]));
        // u = R pi/2: a quarter turn toward V.
        let p = torus_point(&basis, 38.0 * half_pi, 0.0).expect("finite");
        assert!(close(p, [1.5, -2.0, 3.25 + 40.0]));
        // v = r pi/2: the tube top, toward W.
        let p = torus_point(&basis, 0.0, 2.0 * half_pi).expect("finite");
        assert!(close(
            p,
            [1.5 + 38.0 * 0.6 + 1.6, -2.0 + 38.0 * 0.8 - 1.2, 3.25]
        ));
        // A generic point lies on the tube: distance r from the core circle.
        let p = torus_point(&basis, 10.0, 1.3).expect("finite");
        let rel = [p[0] - 1.5, p[1] + 2.0, p[2] - 3.25];
        let x = dot(&rel, &basis.u_axis);
        let y = dot(&rel, &basis.v_axis);
        let w = dot(&rel, &basis.w_axis);
        let tube = ((x.hypot(y) - 38.0).powi(2) + w * w).sqrt();
        assert!((tube - 2.0).abs() <= 1e-12);
        assert!((y.atan2(x) - 10.0 / 38.0).abs() <= 1e-12);
        assert!((w.atan2(x.hypot(y) - 38.0) - 1.3 / 2.0).abs() <= 1e-12);
    }

    #[test]
    fn fails_closed() {
        let good = fixture_words();
        let mut short = payload(&good);
        short.pop();
        assert!(torus_basis(&short).is_none());
        let mut lead = payload(&good);
        lead[0] = 0x81;
        assert!(torus_basis(&lead).is_none());
        let mutate = |index: usize, value: f64| {
            let mut words = good;
            words[index] = value;
            torus_basis(&payload(&words))
        };
        assert!(mutate(0, f64::NAN).is_none());
        assert!(mutate(20, f64::INFINITY).is_none());
        assert!(mutate(3, 0.61).is_none()); // U not unit
        assert!(mutate(13, 0.0).is_none()); // r not positive
        assert!(mutate(12, -38.0).is_none()); // R not positive
        let mut left = good;
        left[9] = -0.8;
        left[10] = 0.6; // W = -(U x V)
        assert!(torus_basis(&payload(&left)).is_none());
        let mut tilted = good;
        tilted[6] = 0.8;
        tilted[7] = -0.6;
        tilted[8] = 0.0; // V not orthogonal to U
        assert!(torus_basis(&payload(&tilted)).is_none());
    }
}
