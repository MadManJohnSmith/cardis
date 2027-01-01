//! The stored B-splines under the exact reader: evaluation, fillet and ruled
//! sweeps, curve, extrusion and revolution records.
//!
//! Twin of the parts of ``catpart/brep/spline_geometry.py``,
//! ``framed_sweeps.py`` and ``stored_profiles.py`` that
//! [`super::stored_solid`] calls.  Sums keep the Python order.

// The loops and the negated comparisons are the twin's (NaN fails a law as it
// does there).
#![allow(
    clippy::neg_cmp_op_on_partial_ord,
    clippy::needless_range_loop,
    clippy::type_complexity
)]

use crate::bytes::{f64_le, u16_le, u32_le};
use crate::geometry::e5_planar::{py_dist, py_hypot};
use crate::geometry::stored_math as math;

pub(crate) type P3 = [f64; 3];

const DEGREE: u64 = 5;
const LAW_TOL: f64 = 1e-6;
const MAX_ANGLE_DEG: f64 = 175.0;
const UNIT_TOL: f64 = 1e-9;
const MAX_DEGREE: u64 = 15;
const MAX_KNOTS: u64 = 4096;

pub(crate) fn sub(a: &P3, b: &P3) -> P3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

/// The plain three-term dot product (not Python's ``sum``).
pub(crate) fn dot(a: &P3, b: &P3) -> f64 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}

pub(crate) fn cross(a: &P3, b: &P3) -> P3 {
    [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ]
}

/// ``count`` f64 values at ``at``, or None when the payload is too short.
pub(crate) fn f64s(data: &[u8], at: usize, count: usize) -> Option<Vec<f64>> {
    let end = count.checked_mul(8)?.checked_add(at)?;
    (end <= data.len()).then(|| (0..count).map(|i| f64_le(data, at + 8 * i)).collect())
}

pub(crate) fn u32_at(data: &[u8], at: usize) -> Option<u32> {
    (at.checked_add(4)? <= data.len()).then(|| u32_le(data, at))
}

fn increasing(values: &[f64]) -> bool {
    values.windows(2).all(|w| w[0] < w[1])
}

fn all_finite(values: &[f64]) -> bool {
    values.iter().all(|v| v.is_finite())
}

/// ``bisect.bisect_right`` inside ``low..high``.
pub(crate) fn bisect_right(values: &[f64], x: f64, low: usize, high: usize) -> usize {
    let (mut low, mut high) = (low, high);
    while low < high {
        let middle = (low + high) / 2;
        if x < values[middle] {
            high = middle;
        } else {
            low = middle + 1;
        }
    }
    low
}

// -- B-spline evaluation ------------------------------------------------------

fn expand(knots: &[f64], multiplicities: &[u64]) -> Option<Vec<f64>> {
    let mut out = Vec::new();
    for (&knot, &multiplicity) in knots.iter().zip(multiplicities) {
        if multiplicity > 1 << 16 || out.len() > 1 << 20 {
            return None;
        }
        out.extend(std::iter::repeat_n(knot, multiplicity as usize));
    }
    Some(out)
}

/// One direction of a B-spline: degree, expanded knots and the number of poles.
struct Lane {
    degree: usize,
    knots: Vec<f64>,
    count: usize,
}

impl Lane {
    fn new(degree: usize, knots: &[f64], multiplicities: &[u64], count: usize) -> Option<Self> {
        let knots = expand(knots, multiplicities)?;
        (count > degree && knots.len() > count + degree).then_some(Self {
            degree,
            knots,
            count,
        })
    }

    /// The first pole and the non-zero basis values at ``parameter``.
    fn row(&self, parameter: f64) -> (usize, Vec<f64>) {
        let (degree, knots, last) = (self.degree, &self.knots, self.count - 1);
        let (low, high) = (knots[degree], knots[self.count]);
        let raised = if parameter > low { parameter } else { low };
        let t = if raised < high { raised } else { high };
        let span = if t >= knots[last + 1] {
            last
        } else if t <= knots[degree] {
            degree
        } else {
            let (mut low, mut high) = (degree, last + 1);
            let mut middle = (low + high) / 2;
            while t < knots[middle] || t >= knots[middle + 1] {
                if t < knots[middle] {
                    high = middle;
                } else {
                    low = middle;
                }
                let next = (low + high) / 2;
                if next == middle {
                    break;
                }
                middle = next;
            }
            middle
        };
        let mut values = vec![0.0; degree + 1];
        let mut left = vec![0.0; degree + 1];
        let mut right = vec![0.0; degree + 1];
        values[0] = 1.0;
        for order in 1..=degree {
            left[order] = t - knots[span + 1 - order];
            right[order] = knots[span + order] - t;
            let mut saved = 0.0;
            for index in 0..order {
                let denominator = right[index + 1] + left[order - index];
                let temporary = if denominator != 0.0 {
                    values[index] / denominator
                } else {
                    0.0
                };
                values[index] = saved + right[index + 1] * temporary;
                saved = left[order - index] * temporary;
            }
            values[order] = saved;
        }
        (span - degree, values)
    }
}

/// A 3D B-spline curve, ready to evaluate.
pub(crate) struct Curve3 {
    lane: Lane,
    poles: Vec<P3>,
}

impl Curve3 {
    pub(crate) fn new(
        degree: usize,
        poles: Vec<P3>,
        knots: &[f64],
        multiplicities: &[u64],
    ) -> Option<Self> {
        let lane = Lane::new(degree, knots, multiplicities, poles.len())?;
        Some(Self { lane, poles })
    }

    pub(crate) fn evaluate(&self, parameter: f64) -> P3 {
        let (start, values) = self.lane.row(parameter);
        let mut point = [0.0; 3];
        for (offset, &value) in values.iter().enumerate() {
            if value == 0.0 {
                continue;
            }
            let pole = self.poles[start + offset];
            point = [
                point[0] + value * pole[0],
                point[1] + value * pole[1],
                point[2] + value * pole[2],
            ];
        }
        point
    }
}

/// The parameters of a B-spline surface, as the Python dict of the same name.
#[derive(Clone)]
pub(crate) struct Grid {
    pub u_degree: usize,
    pub v_degree: usize,
    pub control: Vec<Vec<P3>>,
    pub weights: Option<Vec<Vec<f64>>>,
    pub u_knots: Vec<f64>,
    pub u_multiplicities: Vec<u64>,
    pub v_knots: Vec<f64>,
    pub v_multiplicities: Vec<u64>,
}

/// A surface patch, ready to evaluate (``spline_geometry._Patch.combine``).
pub(crate) struct Patch {
    control: Vec<Vec<P3>>,
    weights: Option<Vec<Vec<f64>>>,
    u: Lane,
    v: Lane,
}

impl Patch {
    pub(crate) fn new(grid: &Grid) -> Option<Self> {
        let columns = grid.control.first()?.len();
        if grid.control.iter().any(|row| row.len() != columns)
            || grid.weights.as_ref().is_some_and(|w| {
                w.len() != grid.control.len() || w.iter().any(|row| row.len() != columns)
            })
        {
            return None;
        }
        Some(Self {
            u: Lane::new(
                grid.u_degree,
                &grid.u_knots,
                &grid.u_multiplicities,
                grid.control.len(),
            )?,
            v: Lane::new(
                grid.v_degree,
                &grid.v_knots,
                &grid.v_multiplicities,
                columns,
            )?,
            control: grid.control.clone(),
            weights: grid.weights.clone(),
        })
    }

    pub(crate) fn point(&self, u: f64, v: f64) -> P3 {
        let (u_start, u_values) = self.u.row(u);
        let (v_start, v_values) = self.v.row(v);
        let (mut x, mut y, mut z, mut denominator) = (0.0, 0.0, 0.0, 0.0);
        for (i, &u_value) in u_values.iter().enumerate() {
            if u_value == 0.0 {
                continue;
            }
            for (j, &v_value) in v_values.iter().enumerate() {
                if v_value == 0.0 {
                    continue;
                }
                let pole = self.control[u_start + i][v_start + j];
                let weight = match &self.weights {
                    None => u_value * v_value,
                    Some(weights) => {
                        let weight = u_value * v_value * weights[u_start + i][v_start + j];
                        denominator += weight;
                        weight
                    }
                };
                x += weight * pole[0];
                y += weight * pole[1];
                z += weight * pole[2];
            }
        }
        if denominator > 0.0 {
            [x / denominator, y / denominator, z / denominator]
        } else {
            [x, y, z]
        }
    }
}

// -- fillet and ruled sweeps --------------------------------------------------

/// A value and its first two derivatives.
type Jet = [f64; 3];

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum SweepKind {
    Fillet,
    Ruled,
}

/// One swept record: the values at the knots, ``jets[knot][column]``.
pub(crate) struct Sweep {
    pub kind: SweepKind,
    pub knots: Vec<f64>,
    jets: Vec<Vec<Jet>>,
    /// The ends of the lines of a ruled surface.
    limits: [f64; 2],
}

impl Sweep {
    /// The polynomial of one column in the span of ``parameter``.
    fn span(&self, parameter: f64) -> (usize, f64, f64) {
        let last = self.knots.len() - 2;
        let index = bisect_right(&self.knots, parameter, 0, self.knots.len())
            .saturating_sub(1)
            .min(last);
        let width = self.knots[index + 1] - self.knots[index];
        (index, (parameter - self.knots[index]) / width, width)
    }

    /// The value of one column at ``parameter``.
    pub(crate) fn value(&self, parameter: f64, column: usize) -> f64 {
        let (index, t, width) = self.span(parameter);
        let [f0, d0, s0] = self.jets[index][column];
        let [f1, d1, s1] = self.jets[index + 1][column];
        let (b0, b1, b2) = (f0, d0 * width, 0.5 * s0 * width * width);
        let (rise, slope) = (f1 - b0 - b1 - b2, d1 * width - b1 - 2.0 * b2);
        let bend = 0.5 * s1 * width * width - b2;
        let b3 = 10.0 * rise - 4.0 * slope + bend;
        let b4 = -15.0 * rise + 7.0 * slope - 2.0 * bend;
        let b5 = 6.0 * rise - 3.0 * slope + bend;
        b0 + t * (b1 + t * (b2 + t * (b3 + t * (b4 + t * b5))))
    }

    /// The B-spline whose rows of poles follow some homogeneous jets.
    fn spline(&self, rows: &[Vec<[Jet; 4]>]) -> Grid {
        let mut control = Vec::new();
        let mut weights = Vec::new();
        let count = self.knots.len();
        for row in rows {
            let mut row_points = Vec::new();
            let mut row_weights = Vec::new();
            for (index, jets) in row.iter().enumerate() {
                let here = self.knots[index];
                let before = self.knots[index.saturating_sub(1)] - here;
                let after = self.knots[(index + 1).min(count - 1)] - here;
                for (a, b) in [(before, before), (before, after), (after, after)] {
                    let [x, y, z, w] =
                        jets.map(|[f, d, s]| f + d * (a + b) / 5.0 + s * a * b / 20.0);
                    row_points.push([x / w, y / w, z / w]);
                    row_weights.push(w);
                }
            }
            control.push(row_points);
            weights.push(row_weights);
        }
        let mut v_multiplicities = vec![3; count];
        v_multiplicities[0] = 6;
        v_multiplicities[count - 1] = 6;
        Grid {
            u_degree: rows.len() - 1,
            v_degree: DEGREE as usize,
            control,
            weights: (rows.len() > 2).then_some(weights),
            u_knots: vec![0.0, 1.0],
            u_multiplicities: vec![rows.len() as u64; 2],
            v_knots: self.knots.clone(),
            v_multiplicities,
        }
    }

    /// The B-spline surface, in the parameters of its STEP entity.
    pub(crate) fn params(&self) -> Grid {
        let one = [1.0, 0.0, 0.0];
        if self.kind == SweepKind::Ruled {
            let rows: Vec<Vec<[Jet; 4]>> = self
                .limits
                .iter()
                .map(|&s| {
                    self.jets
                        .iter()
                        .map(|knot| {
                            let column = |k: usize| -> Jet {
                                std::array::from_fn(|o| {
                                    knot[k][o] + s * (knot[3 + k][o] - knot[k][o])
                                })
                            };
                            [column(0), column(1), column(2), one]
                        })
                        .collect()
                })
                .collect();
            return self.spline(&rows);
        }
        let mut rows: [Vec<[Jet; 4]>; 3] = Default::default();
        for knot in &self.jets {
            let [half, half1, half2] = knot[9].map(|value| 0.5 * value);
            let w = math::cos(half);
            let w1 = -math::sin(half) * half1;
            let w2 = -w * half1 * half1 - math::sin(half) * half2;
            let weight = [w, w1, w2];
            let g = [
                0.5 / w,
                -0.5 * w1 / (w * w),
                -0.5 * w2 / (w * w) + w1 * w1 / math::cube(w),
            ];
            let corner: [Jet; 3] = std::array::from_fn(|k| {
                let (p, q, c) = (knot[k], knot[3 + k], knot[6 + k]);
                let chord: Jet = std::array::from_fn(|d| p[d] + q[d] - 2.0 * c[d]);
                let (a, b) = (product(&weight, &c), product(&g, &chord));
                std::array::from_fn(|d| a[d] + b[d])
            });
            rows[0].push([knot[0], knot[1], knot[2], one]);
            rows[1].push([corner[0], corner[1], corner[2], weight]);
            rows[2].push([knot[3], knot[4], knot[5], one]);
        }
        self.spline(&rows)
    }
}

fn product(a: &Jet, b: &Jet) -> Jet {
    [
        a[0] * b[0],
        a[1] * b[0] + a[0] * b[1],
        a[2] * b[0] + 2.0 * a[1] * b[1] + a[0] * b[2],
    ]
}

#[derive(Clone, Copy)]
enum Integer {
    Packed,
    Long,
}

fn integer(kind: Integer, payload: &[u8], at: usize) -> Option<(u64, usize)> {
    if let Integer::Long = kind {
        return Some((u64::from(u32_at(payload, at)?), at + 4));
    }
    let tag = *payload.get(at)?;
    if tag & 3 == 1 {
        return Some((u64::from(tag >> 2), at + 1));
    }
    let size = match tag {
        0x08 => 1,
        0x18 => 2,
        0x38 => 3,
        _ => return None,
    };
    let end = at + 1 + size;
    let bytes = payload.get(at + 1..end)?;
    let value = bytes
        .iter()
        .rev()
        .fold(0u64, |v, &b| (v << 8) | u64::from(b));
    Some((value, end))
}

fn knots_at(payload: &[u8], at: usize, count: u64) -> Option<(Vec<f64>, usize)> {
    let count = usize::try_from(count).ok()?;
    let knots = f64s(payload, at, count)?;
    Some((knots, at + 8 * count))
}

fn plain_head(payload: &[u8]) -> Option<(Vec<f64>, usize)> {
    let count = u64::from(u32_at(payload, 0)?);
    let degree = u64::from(u32_at(payload, 4)?);
    let again = u64::from(u32_at(payload, 8)?);
    let base: u64 = match *payload.get(12)? {
        4 => 13,
        0 => 17,
        _ => return None,
    };
    let after = usize::try_from(base + 8 * count).ok()?;
    let listed = *payload.get(after)?;
    if degree != DEGREE || again != count || listed > 1 {
        return None;
    }
    let (knots, _) = knots_at(payload, base as usize, count)?;
    let skip = if listed == 0 { 4 * count as usize } else { 0 };
    Some((knots, after + 1 + skip))
}

fn short_head(payload: &[u8]) -> Option<(Vec<f64>, usize)> {
    let (count, at) = integer(Integer::Packed, payload, 0)?;
    let (degree, at) = integer(Integer::Packed, payload, at)?;
    let (again, at) = integer(Integer::Packed, payload, at)?;
    let listed = match *payload.get(at)? {
        0x0C => false,
        0 => true,
        _ => return None,
    };
    if degree != DEGREE || again != count {
        return None;
    }
    let at = if listed {
        integer(Integer::Packed, payload, at + 1)?.1
    } else {
        at + 1
    };
    let (knots, mut at) = knots_at(payload, at, count)?;
    if listed {
        for _ in 0..count {
            at = integer(Integer::Packed, payload, at)?.1;
        }
    }
    Some((knots, at))
}

fn lane_head(payload: &[u8], kind: Integer) -> Option<(Vec<f64>, usize)> {
    let mut fields = [0u64; 6];
    let mut at = 1;
    for field in &mut fields {
        (*field, at) = integer(kind, payload, at)?;
    }
    let count = fields[0];
    if *payload.first()? != 0x80 || fields[1] != DEGREE || fields[4] != count {
        return None;
    }
    let (knots, mut at) = knots_at(payload, at, count)?;
    for _ in 0..count {
        at = integer(kind, payload, at)?.1;
    }
    Some((knots, at))
}

fn head(payload: &[u8]) -> Option<(Vec<f64>, usize)> {
    plain_head(payload)
        .or_else(|| short_head(payload))
        .or_else(|| lane_head(payload, Integer::Packed))
        .or_else(|| lane_head(payload, Integer::Long))
}

fn jets_of(values: &[f64], count: usize, columns: usize) -> Vec<Vec<Jet>> {
    (0..count)
        .map(|index| {
            (0..columns)
                .map(|column| {
                    std::array::from_fn(|order| values[columns * (order * count + index) + column])
                })
                .collect()
        })
        .collect()
}

fn point_of(knot: &[Jet], at: usize) -> P3 {
    [knot[at][0], knot[at + 1][0], knot[at + 2][0]]
}

/// The surface of a payload, or None when the law of its class fails.
pub(crate) fn read_sweep(kind: SweepKind, payload: &[u8], max_angle_deg: f64) -> Option<Sweep> {
    let (knots, start) = head(payload)?;
    let count = knots.len();
    let columns = if kind == SweepKind::Fillet { 10 } else { 6 };
    let tail = start + 24 * columns * count;
    if count < 2 || tail + 48 > payload.len() {
        return None;
    }
    let values = f64s(payload, start, 3 * columns * count)?;
    let end = f64s(payload, tail, 6)?;
    if !all_finite(&knots) || !all_finite(&values) || !all_finite(&end) || !increasing(&knots) {
        return None;
    }
    let jets = jets_of(&values, count, columns);
    let mut limits = [0.0; 2];
    if kind == SweepKind::Ruled {
        let [low, high, first, second] = [end[2], end[3], end[4], end[5]];
        if !(low < high && first < second) {
            return None;
        }
        let size = second - first;
        if (low != first || high != second)
            && jets.iter().any(|knot| {
                (py_dist(&point_of(knot, 0), &point_of(knot, 3)) - size).abs() > LAW_TOL
            })
        {
            return None;
        }
        limits = [(low - first) / size, (high - first) / size];
    } else {
        let radius = end[3];
        if radius <= 0.0 {
            return None;
        }
        let max_angle = max_angle_deg.to_radians();
        for (index, knot) in jets.iter().enumerate() {
            let centre = point_of(knot, 6);
            let (u, v) = (
                sub(&point_of(knot, 0), &centre),
                sub(&point_of(knot, 3), &centre),
            );
            let angle = knot[9][0];
            let c = cross(&u, &v);
            if (norm(&u) - radius).abs() > LAW_TOL
                || (norm(&v) - radius).abs() > LAW_TOL
                || !(angle > 0.0 || (angle > -LAW_TOL && (index == 0 || index == jets.len() - 1)))
                || angle >= max_angle
                || (math::atan2(norm(&c), dot(&u, &v)) - angle).abs() > LAW_TOL
            {
                return None;
            }
        }
    }
    Some(Sweep {
        kind,
        knots,
        jets,
        limits,
    })
}

/// ``math.hypot`` of three numbers.
pub(crate) fn norm(a: &P3) -> f64 {
    py_dist(a, &[0.0; 3])
}

pub(crate) fn read_plain_sweep(kind: SweepKind, payload: &[u8]) -> Option<Sweep> {
    read_sweep(kind, payload, MAX_ANGLE_DEG)
}

/// A fillet whose radius changes, or whose last number is not set.
pub(crate) fn open_fillet(payload: &[u8]) -> Option<Sweep> {
    let (knots, start) = head(payload)?;
    let count = knots.len();
    if count < 2 || start + 240 * count + 40 > payload.len() {
        return None;
    }
    let values = f64s(payload, start, 30 * count)?;
    let end = f64s(payload, start + 240 * count, 5)?;
    let (first, last) = (end[2], end[3]);
    if !all_finite(&knots)
        || !all_finite(&values)
        || !last.is_finite()
        || !increasing(&knots)
        || first != 0.0
        || last <= 0.0
    {
        return None;
    }
    let jets = jets_of(&values, count, 10);
    for knot in &jets {
        let (a, b, centre) = (point_of(knot, 0), point_of(knot, 3), point_of(knot, 6));
        let (size, angle) = (norm(&sub(&a, &centre)), knot[9][0]);
        if (norm(&sub(&b, &centre)) - size).abs() > LAW_TOL
            || !(angle >= 0.0 && angle < MAX_ANGLE_DEG.to_radians())
        {
            return None;
        }
        if (py_dist(&a, &b) - 2.0 * size * math::sin(0.5 * angle)).abs() > LAW_TOL {
            return None;
        }
    }
    Some(Sweep {
        kind: SweepKind::Fillet,
        knots,
        jets,
        limits: [0.0; 2],
    })
}

/// The second parameter of a sweep at the two ends of its section.
pub(crate) fn sweep_section(kind: SweepKind, body: &[u8]) -> Option<[f64; 2]> {
    let (knots, start) = head(body)?;
    let columns = if kind == SweepKind::Fillet { 10 } else { 6 };
    let tail = start + 24 * columns * knots.len();
    if tail + 40 > body.len() {
        return None;
    }
    let end = f64s(body, tail, 5)?;
    Some(if kind == SweepKind::Fillet {
        [0.0, end[4]]
    } else {
        [end[2], end[3]]
    })
}

// -- curve, extrusion and revolution records ------------------------------------

/// A signed number of the framed records, and the offset after it.
fn read_step(data: &[u8], offset: usize) -> Option<(i64, usize)> {
    let first = *data.get(offset)?;
    let (kind, mut value) = (first & 3, i64::from(first >> 2));
    let mut offset = offset + 1;
    if kind == 0 || kind == 2 {
        let size = value as usize;
        if !(1..=3).contains(&size) || offset + size > data.len() {
            return None;
        }
        value = data[offset..offset + size]
            .iter()
            .rev()
            .fold(0, |v, &b| (v << 8) | i64::from(b));
        offset += size;
    }
    Some((if kind < 2 { value } else { -value - 1 }, offset))
}

#[derive(Clone, Copy)]
enum Wide {
    Four,
    Two,
}

struct Reader<'a> {
    data: &'a [u8],
    compact: bool,
    offset: usize,
}

impl<'a> Reader<'a> {
    fn new(data: &'a [u8], compact: bool) -> Self {
        Self {
            data,
            compact,
            offset: 0,
        }
    }

    fn floats(&mut self, count: usize) -> Option<Vec<f64>> {
        let values = f64s(self.data, self.offset, count)?;
        self.offset += 8 * count;
        all_finite(&values).then_some(values)
    }

    fn points(&mut self, count: usize) -> Option<Vec<P3>> {
        let flat = self.floats(count.checked_mul(3)?)?;
        Some(flat.as_chunks::<3>().0.to_vec())
    }

    fn integers(&mut self, count: u64, wide: Wide) -> Option<Vec<u64>> {
        let mut out = Vec::new();
        for _ in 0..count {
            if self.compact {
                let (value, next) = read_step(self.data, self.offset)?;
                out.push(u64::try_from(value).ok()?);
                self.offset = next;
            } else {
                let size = match wide {
                    Wide::Four => 4,
                    Wide::Two => 2,
                };
                if self.offset + size > self.data.len() {
                    return None;
                }
                out.push(match wide {
                    Wide::Four => u64::from(u32_le(self.data, self.offset)),
                    Wide::Two => u64::from(u16_le(self.data, self.offset)),
                });
                self.offset += size;
            }
        }
        Some(out)
    }

    fn want(&mut self, choice: &[u8]) -> Option<()> {
        self.data.get(self.offset..)?.starts_with(choice).then(|| {
            self.offset += choice.len();
        })
    }

    fn end(&self) -> Option<()> {
        (self.offset == self.data.len()).then_some(())
    }
}

/// A non-rational 3D B-spline curve record.
pub(crate) struct StoredCurve {
    pub degree: usize,
    pub knots: Vec<f64>,
    pub multiplicities: Vec<u64>,
    pub poles: Vec<P3>,
}

fn law(condition: bool) -> Option<()> {
    condition.then_some(())
}

fn profile_range(limits: [f64; 2], first: u64, last: u64) -> Option<()> {
    law(1 <= first && first <= last && last <= MAX_KNOTS)?;
    law(first < last || limits[0] < limits[1])
}

fn curve_record(
    degree: usize,
    knots: Vec<f64>,
    multiplicities: Vec<u64>,
    poles: Vec<P3>,
    used: [f64; 2],
) -> Option<StoredCurve> {
    law(poles.iter().all(|p| all_finite(p)))?;
    let (first, last) = (knots[0], knots[knots.len() - 1]);
    let slack = 1e-9 * 1.0_f64.max(first.abs()).max(last.abs());
    law(first - slack <= used[0] && used[0] < used[1] && used[1] <= last + slack)?;
    Some(StoredCurve {
        degree,
        knots,
        multiplicities,
        poles,
    })
}

/// Knots that grow.
fn growing_knots(reader: &mut Reader<'_>, count: u64) -> Option<Vec<f64>> {
    law((2..=MAX_KNOTS).contains(&count))?;
    let mut knots = reader.floats(1)?;
    for _ in 1..count {
        knots.extend(reader.floats(1)?);
        law(knots[knots.len() - 2] < knots[knots.len() - 1])?;
    }
    Some(knots)
}

struct RecordLane {
    degree: u64,
    flag: u64,
    knots: Vec<f64>,
    multiplicities: Vec<u64>,
    base: u64,
}

fn record_lane(reader: &mut Reader<'_>) -> Option<RecordLane> {
    let head = reader.integers(5, Wide::Four)?;
    let [degree, zero, flag, count, base] = [head[0], head[1], head[2], head[3], head[4]];
    law((1..=MAX_DEGREE).contains(&degree) && zero == 0 && flag <= 1)?;
    let knots = growing_knots(reader, count)?;
    law(base < count - 1)?;
    let multiplicities = reader.integers(count, Wide::Four)?;
    law(multiplicities[0] == degree + 1 && multiplicities[multiplicities.len() - 1] == degree + 1)?;
    law(multiplicities[1..multiplicities.len() - 1]
        .iter()
        .all(|&m| 1 <= m && m <= degree))?;
    Some(RecordLane {
        degree,
        flag,
        knots,
        multiplicities,
        base,
    })
}

/// A B-spline curve record (``0x82``), after its empty reference list.
pub(crate) fn read_bspline(body: &[u8]) -> Option<StoredCurve> {
    let read = |compact: bool, short: bool| -> Option<StoredCurve> {
        let mut reader = Reader::new(body, compact);
        let (degree, flag, knots, multiplicities) = if short {
            let head = reader.integers(2, Wide::Four)?;
            let (degree, count) = (head[0], head[1]);
            law((1..=MAX_DEGREE).contains(&degree) && count == 2)?;
            reader.want(b"\x0c")?;
            let knots = growing_knots(&mut reader, count)?;
            (degree, 0, knots, vec![degree + 1, degree + 1])
        } else {
            let lane = record_lane(&mut reader)?;
            law(lane.base == 0)?;
            (lane.degree, lane.flag, lane.knots, lane.multiplicities)
        };
        reader.want(if compact { b"\x01" } else { b"\x00\x00" })?;
        let total: u64 = multiplicities.iter().sum();
        let count = usize::try_from(total.checked_sub(degree + 1)?).ok()?;
        let poles = reader.points(count)?;
        let segments = reader.integers(2, Wide::Two)?;
        let numbers = reader.floats(4)?;
        let (limits, number, zero) = ([numbers[0], numbers[1]], numbers[2], numbers[3]);
        reader.want(if compact { b"\x00\x07" } else { b"\x00" })?;
        reader.end()?;
        law(zero == 0.0 && (number == 1.0 || flag == 1 && number > 0.0))?;
        let (first, last) = (segments[0], segments[1]);
        profile_range(limits, first, last)?;
        law((last as usize) < knots.len())?;
        let used = [
            knots[first as usize - 1] + limits[0],
            knots[last as usize - 1] + limits[1],
        ];
        curve_record(degree as usize, knots, multiplicities, poles, used)
    };
    read(false, false)
        .or_else(|| read(true, false))
        .or_else(|| read(true, true))
}

/// The poles of the quintic with these points and derivatives.
pub(crate) fn hermite_poles(
    knots: &[f64],
    points: &[P3],
    firsts: &[P3],
    seconds: &[P3],
) -> Vec<P3> {
    let mut poles = Vec::new();
    for (index, &knot) in knots.iter().enumerate() {
        let back = knots[index.saturating_sub(1)] - knot;
        let ahead = knots[(index + 1).min(knots.len() - 1)] - knot;
        for (a, b) in [(back, back), (back, ahead), (ahead, ahead)] {
            poles.push(std::array::from_fn(|k| {
                points[index][k]
                    + firsts[index][k] * (a + b) / 5.0
                    + seconds[index][k] * a * b / 20.0
            }));
        }
    }
    poles
}

/// The multiplicities of a quintic with triple inner knots.
pub(crate) fn quintic_multiplicities(count: usize) -> Vec<u64> {
    let mut multiplicities = vec![3; count];
    multiplicities[0] = 6;
    multiplicities[count - 1] = 6;
    multiplicities
}

/// A Hermite curve record (``0x78``), after its empty reference list.
pub(crate) fn read_hermite(body: &[u8]) -> Option<StoredCurve> {
    let read = |compact: bool, short: bool| -> Option<StoredCurve> {
        let mut reader = Reader::new(body, compact);
        let (knots, count) = if short {
            let head = reader.integers(2, Wide::Four)?;
            let (degree, count) = (head[0], head[1]);
            let mut base = 0;
            if compact {
                reader.want(b"\x0c")?;
            } else if reader.data.get(reader.offset) == Some(&0) {
                reader.offset += 1;
                base = u64::from(u32_at(reader.data, reader.offset)?);
                reader.offset += 4;
            } else {
                reader.want(b"\x04")?;
            }
            law(degree == 5)?;
            let knots = growing_knots(&mut reader, count)?;
            law(base < count - 1)?;
            if !compact {
                reader.want(b"\x01")?;
            }
            (knots, count)
        } else {
            let lane = record_lane(&mut reader)?;
            let count = lane.knots.len();
            law(lane.degree == 5
                && lane.flag == 0
                && lane.multiplicities[1..count - 1].iter().all(|&m| m == 3))?;
            (lane.knots, count as u64)
        };
        law(reader.integers(1, Wide::Two)? == [count])?;
        let size = knots.len();
        let mut values = Vec::new();
        for _ in 0..6 {
            values.push(reader.floats(size)?);
        }
        law(reader.integers(1, Wide::Two)? == [1])?;
        for _ in 0..3 {
            values.push(reader.floats(size)?);
        }
        let used = reader.floats(2)?;
        if compact {
            reader.want(b"\x07")?;
        } else if short {
            reader.want(b"\xfe\xff")?;
        }
        reader.end()?;
        let zipped = |i: usize| -> Vec<P3> {
            (0..size)
                .map(|k| [values[i][k], values[i + 1][k], values[i + 2][k]])
                .collect()
        };
        let poles = hermite_poles(&knots, &zipped(0), &zipped(3), &zipped(6));
        let multiplicities = quintic_multiplicities(size);
        curve_record(5, knots, multiplicities, poles, [used[0], used[1]])
    };
    read(false, false)
        .or_else(|| read(false, true))
        .or_else(|| read(true, false))
        .or_else(|| read(true, true))
}

/// The profile moved along ``direction`` by ``v_min`` to ``v_max``.
pub(crate) struct Extrusion {
    pub direction: P3,
    pub v_min: f64,
    pub v_max: f64,
}

pub(crate) fn read_extrusion(body: &[u8]) -> Option<Extrusion> {
    let read = |compact: bool| -> Option<Extrusion> {
        let mut reader = Reader::new(body, compact);
        let direction = reader.points(1)?[0];
        let n = reader.floats(6)?;
        let segments = reader.integers(2, Wide::Four)?;
        reader.end()?;
        law((dot(&direction, &direction) - 1.0).abs() <= UNIT_TOL)?;
        law(n[0] < n[1] && n[2] == 1.0 && n[3] == 0.0)?;
        profile_range([n[4], n[5]], segments[0], segments[1])?;
        Some(Extrusion {
            direction,
            v_min: n[0],
            v_max: n[1],
        })
    };
    read(false).or_else(|| read(true))
}

/// The profile turned about the line through ``origin`` along ``axis``.
#[derive(Clone, Copy)]
pub(crate) struct Revolution {
    pub origin: P3,
    pub u_axis: P3,
    pub v_axis: P3,
    pub axis: P3,
    pub u_min: f64,
    pub u_max: f64,
    pub scale: f64,
}

impl Revolution {
    pub(crate) fn point(&self, profile: P3, u: f64) -> P3 {
        let offset = sub(&profile, &self.origin);
        let (x, y, height) = (
            dot(&offset, &self.u_axis),
            dot(&offset, &self.v_axis),
            dot(&offset, &self.axis),
        );
        let (cos, sin) = (math::cos(u / self.scale), math::sin(u / self.scale));
        let (x, y) = (x * cos - y * sin, x * sin + y * cos);
        std::array::from_fn(|k| {
            self.origin[k] + x * self.u_axis[k] + y * self.v_axis[k] + height * self.axis[k]
        })
    }
}

pub(crate) fn read_revolution(body: &[u8]) -> Option<Revolution> {
    let read = |compact: bool| -> Option<Revolution> {
        let mut reader = Reader::new(body, compact);
        let p = reader.points(4)?;
        let (origin, u_axis, v_axis, axis) = (p[0], p[1], p[2], p[3]);
        let n = reader.floats(4)?;
        let segments = reader.integers(2, Wide::Four)?;
        let marks = reader.floats(4)?;
        let base = reader.integers(1, Wide::Four)?[0];
        law(base <= MAX_KNOTS)?;
        reader.floats(1)?;
        reader.end()?;
        for (a, b) in [(u_axis, v_axis), (u_axis, axis), (v_axis, axis)] {
            law(dot(&a, &b).abs() <= UNIT_TOL)?;
        }
        for unit in [u_axis, v_axis, axis] {
            law((dot(&unit, &unit) - 1.0).abs() <= UNIT_TOL)?;
        }
        law(py_dist(&cross(&u_axis, &v_axis), &axis) <= UNIT_TOL)?;
        let (u_min, u_max, scale) = (n[0], n[1], marks[0]);
        law(scale > 0.0 && marks[1..] == [1.0, 1.0, 0.0])?;
        let turn = (u_max - u_min) / scale;
        law(0.0 < turn && turn <= 2.0 * std::f64::consts::PI * (1.0 + 1e-7))?;
        profile_range([n[2], n[3]], segments[0], segments[1])?;
        Some(Revolution {
            origin,
            u_axis,
            v_axis,
            axis,
            u_min,
            u_max,
            scale,
        })
    };
    read(false).or_else(|| read(true))
}

/// ``math.hypot`` of two numbers.
pub(crate) fn hypot(x: f64, y: f64) -> f64 {
    py_hypot(x, y)
}
