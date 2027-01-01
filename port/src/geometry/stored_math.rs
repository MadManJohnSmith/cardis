//! ``sin``, ``cos``, ``atan2`` and the cube of the exact reader.
//!
//! The reference calls the platform ``libm``, and so does the native build.
//! The one of ``wasm32`` differs from ``glibc`` by an ulp often enough that
//! the exact tests of [`super::stored_mesh`] make other triangles, so the
//! browser works the values out in two-float arithmetic and rounds once:
//! the correctly rounded values, which ``glibc`` gives in all but rare cases.

const BROWSER: bool = cfg!(target_arch = "wasm32");

/// A number as a float and what it leaves out.
#[derive(Clone, Copy)]
struct Two(f64, f64);

fn quick(a: f64, b: f64) -> Two {
    let s = a + b;
    Two(s, b - (s - a))
}

fn sum(a: f64, b: f64) -> Two {
    let s = a + b;
    let v = s - a;
    Two(s, (a - (s - v)) + (b - v))
}

/// The error of ``a * b``, by halves of each factor (``fma`` is slow in wasm).
fn product(a: f64, b: f64) -> Two {
    let split = |x: f64| {
        let t = 134_217_729.0 * x;
        let high = t - (t - x);
        (high, x - high)
    };
    let p = a * b;
    let ((ah, al), (bh, bl)) = (split(a), split(b));
    Two(p, ((ah * bh - p) + ah * bl + al * bh) + al * bl)
}

#[inline(never)]
fn add(a: Two, b: Two) -> Two {
    let s = sum(a.0, b.0);
    let t = sum(a.1, b.1);
    let u = quick(s.0, s.1 + t.0);
    quick(u.0, u.1 + t.1)
}

#[inline(never)]
fn mul(a: Two, b: Two) -> Two {
    let p = product(a.0, b.0);
    quick(p.0, p.1 + a.0 * b.1 + a.1 * b.0)
}

/// ``pi / 2`` in three parts.
const HALF_PI: [f64; 3] = [
    std::f64::consts::FRAC_PI_2,
    6.123_233_995_736_766e-17,
    -1.497_384_904_859_169_3e-33,
];

/// The series of ``sin`` (``first`` 1) or ``cos`` (``first`` 0) near zero.
fn series(r: Two, first: u32) -> Two {
    let square = mul(r, r);
    let mut term = if first == 1 { r } else { Two(1.0, 0.0) };
    let mut total = term;
    let mut n = first;
    while n < 27 {
        let divisor = f64::from((n + 1) * (n + 2));
        term = mul(term, square);
        // Divide by the whole number, with one step of correction.
        let q = term.0 / divisor;
        let p = product(q, divisor);
        term = quick(-q, -(((term.0 - p.0) - p.1 + term.1) / divisor));
        total = add(total, term);
        n += 2;
    }
    total
}

/// ``(sin x, cos x)``.
fn both(x: f64) -> (Two, Two) {
    let turns = (x / HALF_PI[0]).round_ties_even();
    let mut r = Two(x, 0.0);
    for part in HALF_PI {
        let p = product(turns, part);
        r = add(r, Two(-p.0, -p.1));
    }
    let (s, c) = (series(r, 1), series(r, 0));
    let minus = |a: Two| Two(-a.0, -a.1);
    // ``turns`` is whole; its place in a turn.
    match turns.rem_euclid(4.0) as u32 {
        0 => (s, c),
        1 => (c, minus(s)),
        2 => (minus(s), minus(c)),
        _ => (minus(c), s),
    }
}

/// Beyond this a parameter is of a damaged record, and the platform is asked.
const FAR: f64 = 1e9;

pub(crate) fn sin(x: f64) -> f64 {
    if BROWSER { rounded_sin(x) } else { x.sin() }
}

#[inline(never)]
fn rounded_sin(x: f64) -> f64 {
    if x == 0.0 || x.is_nan() || x.abs() >= FAR {
        return x.sin();
    }
    both(x).0.0
}

pub(crate) fn cos(x: f64) -> f64 {
    if BROWSER { rounded_cos(x) } else { x.cos() }
}

#[inline(never)]
fn rounded_cos(x: f64) -> f64 {
    if x == 0.0 || x.is_nan() || x.abs() >= FAR {
        return x.cos();
    }
    both(x).1.0
}

pub(crate) fn atan2(y: f64, x: f64) -> f64 {
    if BROWSER {
        rounded_atan2(y, x)
    } else {
        y.atan2(x)
    }
}

#[inline(never)]
fn rounded_atan2(y: f64, x: f64) -> f64 {
    let near = y.atan2(x);
    // With a zero or an infinity every libm gives the same constant.
    if y == 0.0 || x == 0.0 || !y.is_finite() || !x.is_finite() {
        return near;
    }
    // One Newton step from the platform value.
    let (s, c) = both(near);
    let across = add(mul(Two(y, 0.0), c), mul(Two(-x, 0.0), s));
    let along = x * c.0 + y * s.0;
    near + across.0 / along
}

/// ``x ** 3``, rounded once.
pub(crate) fn cube(x: f64) -> f64 {
    if BROWSER {
        rounded_cube(x)
    } else {
        x.powf(3.0)
    }
}

#[inline(never)]
fn rounded_cube(x: f64) -> f64 {
    mul(product(x, x), Two(x, 0.0)).0
}

#[cfg(test)]
mod tests {
    use super::{
        rounded_atan2 as atan2, rounded_cos as cos, rounded_cube as cube, rounded_sin as sin,
    };

    #[test]
    fn the_values_are_the_rounded_ones() {
        use std::f64::consts::{FRAC_1_SQRT_2, FRAC_PI_4, PI};
        assert_eq!(sin(PI / 6.0), 0.499_999_999_999_999_94);
        assert_eq!(cos(FRAC_PI_4), FRAC_1_SQRT_2);
        assert_eq!(sin(FRAC_PI_4), FRAC_1_SQRT_2 - 1.110_223_024_625_156_5e-16);
        assert_eq!(sin(PI), 1.224_646_799_147_353_2e-16);
        assert_eq!(cos(PI), -1.0);
        assert_eq!(atan2(1.0, 1.0), FRAC_PI_4);
        assert_eq!(atan2(-1.0, -1.0), -3.0 * FRAC_PI_4);
        assert_eq!(cube(3.0), 27.0);
    }
}
