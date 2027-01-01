//! The triangles of a solid that a store describes, from its own records.
//!
//! Twin of ``catpart/brep/stored_mesh.py``: each edge is one chain of points
//! that both of its faces use, and each face is cut in the (u, v) plane of its
//! surface by a Delaunay triangulation that keeps its loops.  Nothing is fitted
//! or welded, and one record that does not read means no mesh.
//!
//! Evidence: ``docs/evidence/2027-01-01-dyn-949-stored-solid-mesh.md``.

// The loops and the negated comparisons are the twin's (NaN fails a law as it
// does there).
#![allow(
    clippy::neg_cmp_op_on_partial_ord,
    clippy::needless_range_loop,
    clippy::type_complexity
)]

use std::collections::VecDeque;
use std::f64::consts::PI;
use std::rc::Rc;

use crate::geometry::e5_planar::{
    self, PlanarBodyMesh, fsum, py_dist, py_dist2, py_round_int, py_sum,
};
use crate::geometry::mesh;
use crate::geometry::stored_math as math;
use crate::geometry::stored_solid::{
    self as solid, Edge, Fail, Read, Records, Shell, Store, Surface, Table, VERTEX_TOL_MM, clamp,
    end_on, need, pack,
};
use crate::geometry::stored_sweeps::{P3, cross, hypot, norm, sub};
use crate::sort::SharedSort;

type P2 = [f64; 2];
/// A corner, a point of an edge or a point inside a face, as one number.  It
/// sorts as the twin's ``("e"|"f"|"v", id, index)``.
type Key = u64;

const EDGE_KEY: u64 = 0;
const FACE_KEY: u64 = 1;
const VERTEX_KEY: u64 = 2;

/// ``index`` is below [`e5_planar::MAX_MID_POINTS`] or a few thousand.
fn key_of(tag: u64, id: u32, index: usize) -> Key {
    tag << 62 | u64::from(id) << 30 | index as u64
}

const ARC_STEP_RAD: f64 = PI / 12.0;
/// ``tan(ARC_STEP_RAD / 4) / 2``: the chord of an arc of 15 degrees is this
/// part of its length from it.
const SAG: f64 = 0.03277173140761911;
const FLAT_MM: f64 = 1e-3;
const FINER: u32 = 4;
const MAX_ROUNDS: usize = 60;
const MAX_MOVES: usize = 2000;

// -- a Delaunay triangulation that keeps some sides ---------------------------

/// An exact number as a sum of floats that do not overlap.
type Exact = Vec<f64>;

fn two_sum(a: f64, b: f64) -> (f64, f64) {
    let sum = a + b;
    let b_part = sum - a;
    (sum, (a - (sum - b_part)) + (b - b_part))
}

fn add(a: &Exact, b: &Exact) -> Exact {
    let mut out = a.clone();
    for &term in b {
        let mut carry = term;
        let mut next = Vec::with_capacity(out.len() + 1);
        for &part in &out {
            let (sum, error) = two_sum(carry, part);
            if error != 0.0 {
                next.push(error);
            }
            carry = sum;
        }
        if carry != 0.0 {
            next.push(carry);
        }
        out = next;
    }
    out
}

fn negated(a: &Exact) -> Exact {
    a.iter().map(|x| -x).collect()
}

fn times(a: &Exact, b: &Exact) -> Exact {
    let mut out = Vec::new();
    for &x in a {
        for &y in b {
            let product = x * y;
            let error = x.mul_add(y, -product);
            out = add(&out, &vec![error, product]);
        }
    }
    out
}

fn difference(a: f64, b: f64) -> Exact {
    let (sum, error) = two_sum(a, -b);
    vec![error, sum]
}

fn sign(a: &Exact) -> f64 {
    match a.iter().rev().find(|x| **x != 0.0) {
        Some(x) if *x > 0.0 => 1.0,
        Some(_) => -1.0,
        None => 0.0,
    }
}

/// Above zero when ``c`` is on the left of ``a -> b``.  The sign is exact.
fn side(a: &P2, b: &P2, c: &P2) -> f64 {
    let left = (b[0] - a[0]) * (c[1] - a[1]);
    let right = (b[1] - a[1]) * (c[0] - a[0]);
    let found = left - right;
    if found.abs() > 1e-15 * (left.abs() + right.abs()) {
        return found;
    }
    let exact = add(
        &times(&difference(b[0], a[0]), &difference(c[1], a[1])),
        &negated(&times(&difference(b[1], a[1]), &difference(c[0], a[0]))),
    );
    sign(&exact)
}

/// Whether ``d`` is inside the circle of ``a, b, c``, in exact numbers if close.
fn in_circle(a: &P2, b: &P2, c: &P2, d: &P2) -> bool {
    let [ax, ay] = [a[0] - d[0], a[1] - d[1]];
    let [bx, by] = [b[0] - d[0], b[1] - d[1]];
    let [cx, cy] = [c[0] - d[0], c[1] - d[1]];
    let (aa, bb, cc) = (ax * ax + ay * ay, bx * bx + by * by, cx * cx + cy * cy);
    let parts = [
        aa * bx * cy,
        -aa * by * cx,
        bb * cx * ay,
        -bb * cy * ax,
        cc * ax * by,
        -cc * ay * bx,
    ];
    let found = py_sum(&parts);
    let size = py_sum(&parts.map(f64::abs));
    if found.abs() > 1e-14 * size {
        return found > 0.0;
    }
    let exact = [a, b, c].map(|p| [difference(p[0], d[0]), difference(p[1], d[1])]);
    let squares = exact
        .clone()
        .map(|[x, y]| add(&times(&x, &x), &times(&y, &y)));
    let mut total = Vec::new();
    for i in 0..3 {
        let (j, k) = ((i + 1) % 3, (i + 2) % 3);
        let minor = add(
            &times(&exact[j][0], &exact[k][1]),
            &negated(&times(&exact[j][1], &exact[k][0])),
        );
        total = add(&total, &times(&squares[i], &minor));
    }
    sign(&total) > 0.0
}

/// A side of the plane as one number, from ``a`` to ``b``.
fn way(a: usize, b: usize) -> u128 {
    u128::from(pack(a as u32, b as u32))
}

/// A side with no direction.
fn pair(a: usize, b: usize) -> (usize, usize) {
    (a.min(b), a.max(b))
}

fn both(a: usize, b: usize) -> u128 {
    let (low, high) = pair(a, b);
    way(low, high)
}

/// Triangles in the plane, counterclockwise.  ``apex[a, b]`` is the corner left
/// of a -> b.
struct Plane {
    points: Vec<P2>,
    /// The corner, and the place of the side in ``order``.
    apex: Table<(usize, usize)>,
    /// The sides of ``apex`` in the order of a Python dict, None when dropped.
    order: Vec<Option<(usize, usize)>>,
    /// No side of ``order`` before this one is left.
    head: usize,
    /// How many sides ``apex`` has.
    live: usize,
    /// Each fixed side once, and how many loops go along it.
    fixed: Vec<(usize, usize)>,
    times_fixed: Table<u32>,
    last: (usize, usize),
}

impl Plane {
    fn new(points: &[P2]) -> Read<Self> {
        need(!points.is_empty(), "mesh-no-points")?;
        let mut low = points[0];
        let mut high = points[0];
        for p in points {
            for i in 0..2 {
                if p[i] < low[i] {
                    low[i] = p[i];
                }
                if p[i] > high[i] {
                    high[i] = p[i];
                }
            }
        }
        let (dx, dy) = (high[0] - low[0], high[1] - low[1]);
        let widest = if dy > dx { dy } else { dx };
        let size = 64.0 * if widest != 0.0 { widest } else { 1.0 };
        let (x, y) = ((low[0] + high[0]) / 2.0, (low[1] + high[1]) / 2.0);
        let mut plane = Self {
            points: vec![[x - size, y - size], [x + size, y - size], [x, y + size]],
            apex: Table::new(),
            order: Vec::new(),
            head: 0,
            live: 0,
            fixed: Vec::new(),
            times_fixed: Table::new(),
            last: (0, 1),
        };
        plane.add(0, 1, 2);
        Ok(plane)
    }

    fn set(&mut self, (a, b): (usize, usize), corner: usize) {
        if let Some(entry) = self.apex.get_mut(way(a, b)) {
            entry.0 = corner;
        } else {
            self.apex.insert(way(a, b), (corner, self.order.len()));
            self.order.push(Some((a, b)));
            self.live += 1;
        }
    }

    fn add(&mut self, a: usize, b: usize, c: usize) {
        self.set((a, b), c);
        self.set((b, c), a);
        self.set((c, a), b);
        self.last = (a, b);
    }

    fn drop(&mut self, a: usize, b: usize, c: usize) {
        for (a, b) in [(a, b), (b, c), (c, a)] {
            if let Some((_, place)) = self.apex.remove(way(a, b)) {
                self.order[place] = None;
                self.live -= 1;
            }
        }
        while self.order.get(self.head).is_some_and(Option::is_none) {
            self.head += 1;
        }
    }

    fn has(&self, a: usize, b: usize) -> bool {
        self.apex.contains(way(a, b))
    }

    fn corner(&self, a: usize, b: usize) -> Read<usize> {
        self.apex.get(way(a, b)).map(|e| e.0).ok_or(Fail::Broken)
    }

    fn is_fixed(&self, a: usize, b: usize) -> bool {
        self.times_fixed.contains(both(a, b))
    }

    /// A triangle that has the point inside or on its border.
    fn around(&self, point: &P2) -> Read<(usize, usize, usize)> {
        let (mut a, mut b) = if self.has(self.last.0, self.last.1) {
            self.last
        } else {
            self.order
                .get(self.head)
                .copied()
                .flatten()
                .ok_or(Fail::Broken)?
        };
        for _ in 0..4 * self.live + 8 {
            let c = self.corner(a, b)?;
            let mut found = None;
            for (start, end) in [(a, b), (b, c), (c, a)] {
                if side(&self.points[start], &self.points[end], point) < 0.0 {
                    found = Some((start, end));
                    break;
                }
            }
            let Some((start, end)) = found else {
                return Ok((a, b, c));
            };
            need(self.has(end, start), "mesh-point-outside")?;
            (a, b) = (end, start);
        }
        Err(Fail::Unread("mesh-walk"))
    }

    /// The index of a new point, or None when it is on a fixed side or a corner.
    fn insert(&mut self, point: P2) -> Read<Option<usize>> {
        let (a, b, c) = self.around(&point)?;
        if [a, b, c].iter().any(|&i| self.points[i] == point) {
            return Ok(None);
        }
        let index = self.points.len();
        let mut on = None;
        for (start, end, other) in [(a, b, c), (b, c, a), (c, a, b)] {
            if side(&self.points[start], &self.points[end], &point) == 0.0 {
                on = Some((start, end, other));
                break;
            }
        }
        let ring = match on {
            Some((start, end, other)) => {
                if self.is_fixed(start, end) || !self.has(end, start) {
                    return Ok(None);
                }
                let far = self.corner(end, start)?;
                self.points.push(point);
                self.drop(start, end, other);
                self.drop(end, start, far);
                vec![(start, far), (far, end), (end, other), (other, start)]
            }
            None => {
                self.points.push(point);
                self.drop(a, b, c);
                vec![(a, b), (b, c), (c, a)]
            }
        };
        for &(start, end) in &ring {
            self.add(start, end, index);
        }
        self.relax(ring)?;
        Ok(Some(index))
    }

    /// Whether a fixed side is seen from a point at an angle over 150 degrees.
    fn beside_a_fixed_side(&self, point: &P2) -> bool {
        let [x, y] = *point;
        self.fixed.iter().any(|&(a, b)| {
            let [ax, ay] = self.points[a];
            let [bx, by] = self.points[b];
            let (ax, ay, bx, by) = (ax - x, ay - y, bx - x, by - y);
            let dot = ax * bx + ay * by;
            dot < 0.0 && 4.0 * dot * dot > 3.0 * (ax * ax + ay * ay) * (bx * bx + by * by)
        })
    }

    /// Turn sides until no free one has a closer point across.
    fn relax(&mut self, mut waiting: Vec<(usize, usize)>) -> Read<()> {
        // A turn that the float test and the exact one both take cannot repeat;
        // the count only guards a damaged input.
        let mut left = 64 * self.points.len() * self.points.len() + 1024;
        while let Some((a, b)) = waiting.pop() {
            if !self.has(a, b) || !self.has(b, a) || self.is_fixed(a, b) {
                continue;
            }
            let (c, d) = (self.corner(a, b)?, self.corner(b, a)?);
            let p = &self.points;
            if in_circle(&p[a], &p[b], &p[c], &p[d]) && self.crosses(a, b, c, d) {
                left = left.checked_sub(1).ok_or(Fail::Broken)?;
                self.flip(a, b, c, d);
                waiting.extend([(a, d), (d, b), (b, c), (c, a)]);
            }
        }
        Ok(())
    }

    /// Whether the diagonal c-d can take the place of a-b.
    fn crosses(&self, a: usize, b: usize, c: usize, d: usize) -> bool {
        let p = &self.points;
        side(&p[d], &p[c], &p[a]) * side(&p[d], &p[c], &p[b]) < 0.0
    }

    fn flip(&mut self, a: usize, b: usize, c: usize, d: usize) {
        self.drop(a, b, c);
        self.drop(b, a, d);
        self.add(a, d, c);
        self.add(d, b, c);
    }

    /// Make a-b a side.  A point or a fixed side in its way is a refusal.
    fn fix(&mut self, a: usize, b: usize) -> Read<()> {
        let mut crossing: VecDeque<(usize, usize)> = VecDeque::new();
        if !self.has(a, b) && !self.has(b, a) {
            // Turn around a until the triangle that a -> b leaves through.
            let mut c = self
                .order
                .iter()
                .flatten()
                .find(|key| key.0 == a)
                .map(|key| key.1)
                .ok_or(Fail::Broken)?;
            let first = c;
            let mut d;
            loop {
                d = self.corner(a, c)?;
                let p = &self.points;
                let left = side(&p[a], &p[b], &p[d]);
                let right = side(&p[a], &p[b], &p[c]);
                if left > 0.0 && 0.0 > right && side(&p[c], &p[d], &p[b]) < 0.0 {
                    break;
                }
                c = d;
                need(c != first, "mesh-side")?;
            }
            loop {
                need(!self.is_fixed(c, d), "mesh-sides-cross")?;
                crossing.push_back((c, d));
                need(crossing.len() <= 4 * self.points.len(), "mesh-side")?;
                let far = self.corner(d, c)?;
                if far == b {
                    break;
                }
                let p = &self.points;
                let position = side(&p[a], &p[b], &p[far]);
                need(position != 0.0, "mesh-point-on-side")?;
                (c, d) = if position > 0.0 { (c, far) } else { (far, d) };
            }
        }
        let mut made = Vec::new();
        for _ in 0..16 * crossing.len() * crossing.len() + 16 {
            let Some((c, d)) = crossing.pop_front() else {
                break;
            };
            let (e, f) = (self.corner(c, d)?, self.corner(d, c)?);
            let p = &self.points;
            if !self.crosses(c, d, e, f) || side(&p[e], &p[f], &p[c]) == 0.0 {
                crossing.push_back((c, d));
                continue;
            }
            self.flip(c, d, e, f);
            let p = &self.points;
            let ends = (e == a && f == b) || (e == b && f == a);
            if !ends && side(&p[a], &p[b], &p[e]) * side(&p[a], &p[b], &p[f]) < 0.0 {
                crossing.push_back((f, e));
            } else {
                made.push((f, e));
            }
        }
        need(crossing.is_empty(), "mesh-side")?;
        match self.times_fixed.get_mut(both(a, b)) {
            Some(count) => *count += 1,
            None => {
                self.fixed.push(pair(a, b));
                self.times_fixed.insert(both(a, b), 1);
            }
        }
        self.relax(made)
    }

    /// The triangles that an odd number of sides of the loops goes around.
    fn inside(&self) -> Vec<[usize; 3]> {
        let mut around = vec![(0usize, 1usize, false)];
        let mut seen: Table<()> = Table::new();
        let mut found = Vec::new();
        while let Some((a, b, within)) = around.pop() {
            if seen.contains(way(a, b)) {
                continue;
            }
            let Some(&(c, _)) = self.apex.get(way(a, b)) else {
                continue;
            };
            for (start, end) in [(a, b), (b, c), (c, a)] {
                seen.insert(way(start, end), ());
            }
            if within {
                found.push([a, b, c]);
            }
            for (start, end) in [(a, b), (b, c), (c, a)] {
                let sides = self.times_fixed.get(both(start, end)).copied().unwrap_or(0);
                around.push((end, start, within ^ (sides & 1 == 1)));
            }
        }
        found
    }
}

// -- searches and the closed forms --------------------------------------------

/// From a point to the line between two others.
fn off(point: &P3, start: &P3, end: &P3) -> f64 {
    let along = sub(end, start);
    let offset = sub(point, start);
    let size = py_sum(&along.map(|x| x * x));
    let share = if size != 0.0 {
        let dot = py_sum(&[
            along[0] * offset[0],
            along[1] * offset[1],
            along[2] * offset[2],
        ]);
        clamp(dot / size, 0.0, 1.0)
    } else {
        0.0
    };
    py_dist(&offset, &along.map(|x| share * x))
}

/// Whether the curve stays close to the chord between two parameters.
fn flat_chord(edge: &Edge, low: f64, high: f64, ends: &[P3; 2], sag: f64) -> bool {
    let length = py_dist(&ends[0], &ends[1]);
    [0.25, 0.5, 0.75].iter().all(|share| {
        let bound = sag * length;
        off(&edge.point(low + (high - low) * share), &ends[0], &ends[1])
            <= if 1e-9 > bound { 1e-9 } else { bound }
    })
}

/// The lowest place of a distance that is close to a first guess.
fn lowest(value: impl Fn(f64) -> f64, start: f64, mut step: f64) -> f64 {
    let mut best = (value(start), start);
    let smallest = 1e-9 * step;
    for _ in 0..MAX_MOVES {
        if !(best.0 > 1e-7 && step > smallest) {
            break;
        }
        let one = (value(best.1 - step), best.1 - step);
        let two = (value(best.1 + step), best.1 + step);
        let near = if two.0 < one.0 || (two.0 == one.0 && two.1 < one.1) {
            two
        } else {
            one
        };
        if near.0 < best.0 {
            best = near;
        } else {
            step /= 2.0;
        }
    }
    best.1
}

/// From ``near`` to ``far``, where a distance is already the one of ``far``.
fn first_there(value: impl Fn(f64) -> f64, mut far: f64, mut near: f64) -> f64 {
    let enough = value(far) + 1e-7;
    for _ in 0..60 {
        let middle = (far + near) / 2.0;
        if value(middle) <= enough {
            far = middle;
        } else {
            near = middle;
        }
    }
    far
}

fn local(surface: &Surface, point: &P3) -> Read<P3> {
    let a = surface.axes().ok_or(Fail::Broken)?;
    let offset = sub(point, &a.origin);
    Ok([&a.u, &a.v, &a.w].map(|axis| solid::dot(&offset, axis)))
}

fn on_plane(surface: &Surface, point: &P3) -> Read<P2> {
    let found = local(surface, point)?;
    Ok([found[0], found[1]])
}

fn closed_form(kind: i32) -> bool {
    matches!(
        kind,
        solid::PLANE | solid::CYLINDER | solid::SPHERE | solid::TORUS
    )
}

/// (u, v) of a point with no search, or None at a pole.
fn on_surface(surface: &Surface, point: &P3) -> Read<Option<P2>> {
    let [x, y, z] = local(surface, point)?;
    let numbers = surface.axes().ok_or(Fail::Broken)?.numbers;
    let scale = |i: usize| surface.scales[i].ok_or(Fail::Broken);
    Ok(match surface.kind {
        solid::PLANE => Some([x, y]),
        solid::CYLINDER => Some([math::atan2(y, x) * scale(0)?, z]),
        solid::SPHERE => {
            if hypot(x, y) <= 1e-3 * numbers[0] {
                None
            } else {
                Some([
                    math::atan2(y, x) * scale(0)?,
                    math::atan2(z, hypot(x, y)) * scale(1)?,
                ])
            }
        }
        _ => {
            let [major, minor] = numbers;
            if major <= minor {
                None
            } else {
                let tube = math::atan2(z, hypot(x, y) - major);
                Some([math::atan2(y, x) * scale(0)?, tube * scale(1)?])
            }
        }
    })
}

/// The two numbers of a place as one; -0.0 and 0.0 are one place.
fn both_bits(place: P2) -> u128 {
    let [u, v] = place.map(|x| (x + 0.0).to_bits());
    u128::from(u) << 64 | u128::from(v)
}

fn set_key(keys: &mut Vec<Option<Key>>, index: usize, key: Key) {
    if keys.len() <= index {
        keys.resize(index + 1, None);
    }
    keys[index] = Some(key);
}

fn get_key(keys: &[Option<Key>], index: usize) -> Result<Key, ()> {
    keys.get(index).copied().flatten().ok_or(())
}

// -- the shell ------------------------------------------------------------------

/// An edge: the keys of its points, and their parameters.
struct Chain {
    keys: Vec<Key>,
    parameters: Vec<f64>,
}

/// One closed shell and the points that its faces share.
struct Made<'a> {
    store: Store<'a>,
    points: Table<P3>,
    finer: Table<u32>,
    chains: Table<Rc<Chain>>,
}

impl<'a> Made<'a> {
    fn new(store: Store<'a>, shell: &Shell) -> Read<Self> {
        let mut made = Self {
            store,
            points: Table::new(),
            finer: Table::new(),
            chains: Table::new(),
        };
        // Each vertex goes to the middle of the ends of its edges.
        let mut vertices: Vec<u32> = Vec::new();
        let mut found: Table<Vec<P3>> = Table::new();
        for &edge_id in &shell.edges {
            let edge = made.store.edge(edge_id)?;
            for (vertex, point) in [edge.start, edge.end].into_iter().zip(edge.ends()) {
                need(point.iter().all(|x| x.is_finite()), "edge-not-finite")?;
                match found.get_mut(u128::from(vertex)) {
                    Some(points) => points.push(point),
                    None => {
                        vertices.push(vertex);
                        found.insert(u128::from(vertex), vec![point]);
                    }
                }
            }
        }
        for vertex in vertices {
            let points = found.get(u128::from(vertex)).ok_or(Fail::Broken)?;
            let middle: P3 = std::array::from_fn(|i| {
                fsum(&points.iter().map(|p| p[i]).collect::<Vec<_>>()) / points.len() as f64
            });
            need(
                points.iter().all(|p| py_dist(&middle, p) <= VERTEX_TOL_MM),
                "vertex-apart",
            )?;
            made.add(key_of(VERTEX_KEY, vertex, 0), middle)?;
        }
        Ok(made)
    }

    fn add(&mut self, key: Key, point: P3) -> Read<()> {
        need(
            self.points.len() < e5_planar::MAX_MID_POINTS,
            "too-many-points",
        )?;
        self.points.insert(u128::from(key), point);
        Ok(())
    }

    fn point(&self, key: Key) -> Read<P3> {
        self.points
            .get(u128::from(key))
            .copied()
            .ok_or(Fail::Broken)
    }

    fn finer(&self, edge_id: u32) -> u32 {
        self.finer.get(u128::from(edge_id)).copied().unwrap_or(0)
    }

    /// The points of an edge, the same ones for both of its faces.
    fn chain(&mut self, edge_id: u32) -> Read<Rc<Chain>> {
        if let Some(found) = self.chains.get(u128::from(edge_id)) {
            return Ok(found.clone());
        }
        let edge = self.store.edge(edge_id)?;
        let finer = self.finer(edge_id);
        let sag = SAG / f64::from(1u32 << finer);
        let mut done = vec![edge.t_start];
        let mut waiting = vec![edge.t_end];
        while let Some(&high) = waiting.last() {
            let low = done[done.len() - 1];
            let ends = [edge.point(low), edge.point(high)];
            if flat_chord(&edge, low, high, &ends, sag) {
                done.push(high);
                waiting.pop();
                continue;
            }
            need(
                done.len() + waiting.len() < e5_planar::MAX_FACE_VERTICES,
                "mesh-edge-too-long",
            )?;
            let middle = (low + high) / 2.0;
            need(
                low.min(high) < middle && middle < low.max(high),
                "mesh-edge",
            )?;
            waiting.push(middle);
        }
        let mut keys = vec![key_of(VERTEX_KEY, edge.start, 0)];
        for (index, &t) in done[1..done.len() - 1].iter().enumerate() {
            let key = key_of(EDGE_KEY, edge_id, index);
            keys.push(key);
            self.add(key, edge.point(t))?;
        }
        keys.push(key_of(VERTEX_KEY, edge.end, 0));
        let found = Rc::new(Chain {
            keys,
            parameters: done,
        });
        self.chains.insert(u128::from(edge_id), found.clone());
        Ok(found)
    }
}

// -- one face ---------------------------------------------------------------------

/// One face of a shell, in the plane of its surface.
struct Cut {
    face_id: u32,
    surface: Rc<Surface>,
    loops: Vec<u32>,
    edge_ids: Vec<u32>,
    /// Sides that another face has too, so they need a point of their own.
    split: Table<()>,
}

fn side_key(a: Key, b: Key) -> u128 {
    u128::from(a.min(b)) << 64 | u128::from(a.max(b))
}

impl Cut {
    fn new(made: &mut Made<'_>, face_id: u32) -> Read<Self> {
        let parts = made
            .store
            .topology
            .parts(face_id, 0x200)
            .ok_or(Fail::Broken)?;
        let surface = made.store.surface(parts.0[0])?;
        let loops = parts.0[1..].to_vec();
        let mut edge_ids = Vec::new();
        for &loop_id in &loops {
            let uses = made.store.topology.edge_uses(loop_id).ok_or(Fail::Broken)?;
            edge_ids.extend(uses.iter().map(|u| u.0));
        }
        edge_ids.shared_sort();
        edge_ids.dedup();
        Ok(Self {
            face_id,
            surface,
            loops,
            edge_ids,
            split: Table::new(),
        })
    }

    fn at(&self, uv: P2) -> P3 {
        self.surface.at(uv[0], uv[1])
    }

    /// The form of an edge on this face, by the share of the edge that is behind.
    fn on_face(
        &self,
        made: &mut Made<'_>,
        loop_id: u32,
        place: usize,
        edge_id: u32,
        corners: &[P3; 2],
        look: bool,
    ) -> Read<Option<Box<dyn Fn(f64) -> P2>>> {
        let store = &mut made.store;
        let parts = store.topology.parts(loop_id, 0x209).ok_or(Fail::Broken)?;
        let named = *parts.0.get(2 * place).ok_or(Fail::Broken)?;
        let [curve, _, _, low_id, high_id] = store.edge_ids(edge_id)?;
        let at_ends = [store.parameters(low_id)?, store.parameters(high_id)?];
        let forms = (|store: &mut Store<'_>| -> Read<_> {
            let form = store.form(named)?;
            let first = store.forms(curve)?;
            let first = store.form(*first.first().ok_or(Fail::Broken)?)?;
            Ok((form, first))
        })(store);
        let (form, first) = match forms {
            Ok(found) => found,
            Err(Fail::Unread(_)) => return Ok(None),
            Err(broken) => return Err(broken),
        };
        let uv = form.uv.clone();
        let gap = |t: f64, corner: &P3| py_dist(&self.at(uv(t)), corner);
        let mut ends = [(0.0, false); 2];
        for (i, (at_end, corner)) in at_ends.iter().zip(corners).enumerate() {
            // An end can give the curve alone, whose parameter is the one of the
            // first form.  Most of the other forms have the same one.
            let (mut t, mut own) = if let Some(found) = end_on(at_end, named) {
                (form.parameter(found)?, true)
            } else if let Some(found) = end_on(at_end, curve) {
                (first.parameter(found)?, false)
            } else {
                return Ok(None);
            };
            if gap(t, corner) > VERTEX_TOL_MM {
                if !look {
                    return Ok(None);
                }
                let edge = store.edge(edge_id)?;
                let step = (edge.t_end - edge.t_start).abs() / 32.0;
                let mut near = t + step * -128.0;
                let mut smallest = gap(near, corner);
                for k in -127..129 {
                    let candidate = t + step * f64::from(k);
                    let found = gap(candidate, corner);
                    if found < smallest {
                        (near, smallest) = (candidate, found);
                    }
                }
                (t, own) = (lowest(|t| gap(t, corner), near, step), false);
                if gap(t, corner) > VERTEX_TOL_MM {
                    return Ok(None);
                }
            }
            ends[i] = (t, own);
        }
        let [(mut low, low_own), (mut high, high_own)] = ends;
        if low == high {
            return Ok(None);
        }
        if py_dist(&corners[0], &corners[1]) > 4.0 * VERTEX_TOL_MM {
            // A swept surface stays at its border for a parameter past the end.
            let (from, to) = (low, high);
            if !low_own {
                low = first_there(|t| gap(t, &corners[0]), from, to);
            }
            if !high_own {
                high = first_there(|t| gap(t, &corners[1]), to, from);
            }
        }
        Ok(Some(Box::new(move |share| uv(low + (high - low) * share))))
    }

    /// The (u, v) of each point of an edge.
    fn uv(&self, made: &mut Made<'_>, loop_id: u32, place: usize, edge_id: u32) -> Read<Vec<P2>> {
        let chain = made.chain(edge_id)?;
        let points: Vec<P3> = chain
            .keys
            .iter()
            .map(|&key| made.point(key))
            .collect::<Read<_>>()?;
        let first = chain.parameters[0];
        let last = chain.parameters[chain.parameters.len() - 1];
        need(last != first, "edge-of-no-length")?;
        let shares: Vec<f64> = chain
            .parameters
            .iter()
            .map(|t| (t - first) / (last - first))
            .collect();
        let corners = [points[0], points[points.len() - 1]];
        let form = match self.on_face(made, loop_id, place, edge_id, &corners, false)? {
            Some(form) => form,
            None => {
                if let Some(found) = self.feet(&points)? {
                    return Ok(found);
                }
                self.on_face(made, loop_id, place, edge_id, &corners, true)?
                    .ok_or(Fail::Unread("edge-without-form"))?
            }
        };
        need(
            shares.len() >= 2 && points.len() == shares.len(),
            "mesh-edge",
        )?;
        let mut found = vec![form(shares[0])];
        for i in 1..shares.len() - 1 {
            // The two forms of an edge can go at another speed.
            found.push(form(self.share(&form, shares[i], &points[i])));
        }
        found.push(form(shares[shares.len() - 1]));
        for (&uv, point) in found.iter().zip(&points) {
            need(
                py_dist(&self.at(uv), point) <= VERTEX_TOL_MM,
                "edge-off-its-face",
            )?;
        }
        Ok(found)
    }

    /// Where the form is closest to a point, from a first guess.
    fn share(&self, form: &dyn Fn(f64) -> P2, share: f64, point: &P3) -> f64 {
        let gap = |s: f64| py_dist(&self.at(form(clamp(s, 0.0, 1.0))), point);
        clamp(lowest(gap, share, 1.0 / 16.0), 0.0, 1.0)
    }

    /// The (u, v) of a chain of points of a plane or a round surface away from a pole.
    fn feet(&self, points: &[P3]) -> Read<Option<Vec<P2>>> {
        if !closed_form(self.surface.kind) {
            return Ok(None);
        }
        let mut found: Vec<P2> = Vec::new();
        for point in points {
            let Some(mut uv) = on_surface(&self.surface, point)? else {
                return Ok(None);
            };
            if let Some(&last) = found.last() {
                for i in 0..2 {
                    if let Some(scale) = self.surface.scales[i].filter(|s| *s != 0.0) {
                        uv[i] +=
                            2.0 * PI * scale * py_round_int((last[i] - uv[i]) / (2.0 * PI * scale));
                    }
                }
            }
            need(
                py_dist(&self.at(uv), point) <= VERTEX_TOL_MM,
                "edge-off-its-face",
            )?;
            found.push(uv);
        }
        Ok(Some(found))
    }

    fn turns(&self) -> [Option<f64>; 2] {
        self.surface
            .scales
            .map(|s| s.filter(|s| *s != 0.0).map(|s| 2.0 * PI * s))
    }

    fn boundary(&self, made: &mut Made<'_>, loop_id: u32) -> Read<(Vec<Key>, Vec<P2>)> {
        let uses = made.store.topology.edge_uses(loop_id).ok_or(Fail::Broken)?;
        let mut sides: Vec<(Vec<Key>, Vec<P2>)> = Vec::new();
        let mut total = 0;
        for (place, &(edge_id, sense)) in uses.iter().enumerate() {
            let mut keys = made.chain(edge_id)?.keys.clone();
            // A loop that long cannot pass the limit of a face.
            total += keys.len();
            need(
                total <= 4 * e5_planar::MAX_FACE_VERTICES,
                "mesh-face-too-long",
            )?;
            let mut uv = self.uv(made, loop_id, place, edge_id)?;
            if sense != 1 {
                keys.reverse();
                uv.reverse();
            }
            sides.push((keys, uv));
        }
        let meets = |sides: &[(Vec<Key>, Vec<P2>)]| {
            (0..sides.len()).all(|i| sides[i].0.last() == sides[(i + 1) % sides.len()].0.first())
        };
        if !meets(&sides) {
            sides.reverse();
        }
        need(meets(&sides), "loop-not-in-order")?;
        let turns = self.turns();
        let mut keys: Vec<Key> = Vec::new();
        let mut points: Vec<P2> = Vec::new();
        for (mut side_keys, mut uv) in sides {
            if let Some(&last) = points.last() {
                // An angle goes on from where the last side left it.
                let moves: P2 = std::array::from_fn(|i| {
                    turns[i].map_or(0.0, |turn| turn * py_round_int((last[i] - uv[0][i]) / turn))
                });
                for p in &mut uv {
                    *p = [p[0] + moves[0], p[1] + moves[1]];
                }
                if py_dist(&self.at(last), &self.at(uv[0])) <= 2.0 * VERTEX_TOL_MM
                    && py_dist2(&last, &uv[0]) <= self.near(uv[0])
                {
                    side_keys.remove(0);
                    uv.remove(0);
                }
            }
            keys.extend(side_keys);
            points.extend(uv);
        }
        if points.len() > 1
            && py_dist2(&points[0], &points[points.len() - 1]) <= self.near(points[0])
        {
            keys.pop();
            points.pop();
        } else {
            need(!points.is_empty(), "loop-not-in-order")?;
            let end = points[points.len() - 1];
            let around = (0..2)
                .any(|i| turns[i].is_some_and(|turn| (points[0][i] - end[i]).abs() > 0.5 * turn));
            need(!around, "loop-around-a-surface")?;
        }
        Ok((keys, points))
    }

    /// How far two (u, v) of one vertex can be from each other.
    fn near(&self, uv: P2) -> f64 {
        let speeds = self.speeds(uv);
        let scale = if speeds[1] < speeds[0] {
            speeds[1]
        } else {
            speeds[0]
        };
        if scale > 1e-3 {
            2.0 * VERTEX_TOL_MM / scale
        } else {
            0.0
        }
    }

    /// The two derivatives of the surface, by differences.
    fn steps(&self, uv: P2) -> [P3; 2] {
        std::array::from_fn(|axis| {
            let size = 1e-5 * 1.0_f64.max(uv[axis].abs());
            let (mut ahead, mut back) = (uv, uv);
            ahead[axis] += size;
            back[axis] -= size;
            let (a, b) = (self.at(back), self.at(ahead));
            std::array::from_fn(|k| (b[k] - a[k]) / (2.0 * size))
        })
    }

    fn speeds(&self, uv: P2) -> P2 {
        self.steps(uv).map(|d| norm(&d))
    }

    fn normal(&self, uv: P2) -> Option<P3> {
        let [along, across] = self.steps(uv);
        let normal = cross(&along, &across);
        let size = norm(&normal);
        (size > 1e-9).then(|| normal.map(|x| x / size))
    }

    fn triangles(&self, made: &mut Made<'_>) -> Read<Vec<[Key; 3]>> {
        let flat = self.surface.kind == solid::PLANE;
        let mut loops = Vec::new();
        let mut count = 0;
        for &loop_id in &self.loops {
            let (keys, mut uv) = self.boundary(made, loop_id)?;
            if flat {
                // The corners moved to the middle of their edges, so ask the points.
                uv = keys
                    .iter()
                    .map(|&key| on_plane(&self.surface, &made.point(key)?))
                    .collect::<Read<_>>()?;
            }
            count += uv.len();
            need(count <= e5_planar::MAX_FACE_VERTICES, "mesh-face-too-long")?;
            loops.push((keys, uv));
        }
        let every: Vec<P2> = loops.iter().flat_map(|l| l.1.iter().copied()).collect();
        need(!every.is_empty(), "mesh-no-points")?;
        // A length in the plane is about the one on the surface.
        let speeds: Vec<P2> = if flat {
            vec![[1.0, 1.0]]
        } else {
            every.iter().map(|&uv| self.speeds(uv)).collect()
        };
        let scale: P2 = std::array::from_fn(|i| {
            let mean = solid::mean(&speeds.iter().map(|s| s[i]).collect::<Vec<_>>());
            if 1e-6 > mean { 1e-6 } else { mean }
        });
        let scaled: Vec<P2> = every
            .iter()
            .map(|p| [p[0] * scale[0], p[1] * scale[1]])
            .collect();
        let mut plane = Plane::new(&scaled)?;
        // The key of each point of the plane, by its index.
        let mut keys_of: Vec<Option<Key>> = vec![None; 3];
        let mut places: Table<usize> = Table::new();
        for (keys, ring) in &loops {
            let mut indices = Vec::new();
            for (&key, uv) in keys.iter().zip(ring) {
                let place = [uv[0] * scale[0], uv[1] * scale[1]];
                // -0.0 and 0.0 are one place.
                let bits = both_bits(place);
                let index = match places.get(bits) {
                    Some(&index) => index,
                    None => {
                        let index = plane.insert(place)?.ok_or(Fail::Unread("mesh-point"))?;
                        places.insert(bits, index);
                        set_key(&mut keys_of, index, key);
                        index
                    }
                };
                need(
                    get_key(&keys_of, index) == Ok(key),
                    "mesh-two-points-in-one",
                )?;
                indices.push(index);
            }
            for i in 0..indices.len() {
                let (a, b) = (indices[i], indices[(i + 1) % indices.len()]);
                if a != b {
                    plane.fix(a, b)?;
                }
            }
        }
        self.fill(made, &mut plane, &mut keys_of, scale, flat)?;
        let mut found = Vec::new();
        for triangle in plane.inside() {
            let mut keys = [0; 3];
            for (key, index) in keys.iter_mut().zip(triangle) {
                *key = get_key(&keys_of, index).map_err(|()| Fail::Broken)?;
            }
            // At a pole, two places of the plane are one point.
            if keys[0] != keys[1] && keys[1] != keys[2] && keys[2] != keys[0] {
                found.push(keys);
            }
        }
        Ok(found)
    }

    /// More points inside, until the triangles follow the surface.
    fn fill(
        &self,
        made: &mut Made<'_>,
        plane: &mut Plane,
        keys_of: &mut Vec<Option<Key>>,
        scale: P2,
        flat: bool,
    ) -> Read<()> {
        let mut normals: Table<Option<P3>> = Table::new();
        let mut good: Table<()> = Table::new();
        // The three points of the triangle around all the others have no key.
        let mut keyed = keys_of.iter().flatten().count();
        for _ in 0..MAX_ROUNDS {
            let mut sides = Vec::new();
            for t in plane.inside() {
                for i in 0..3 {
                    let (low, high) = pair(t[i], t[(i + 1) % 3]);
                    sides.push(pack(low as u32, high as u32));
                }
            }
            sides.shared_sort();
            sides.dedup();
            sides.retain(|&s| !good.contains(u128::from(s)));
            let mut added = false;
            for side in sides {
                let (a, b) = ((side >> 32) as usize, side as u32 as usize);
                if plane.is_fixed(a, b) || (!plane.has(a, b) && !plane.has(b, a)) {
                    continue;
                }
                let first = get_key(keys_of, a).map_err(|()| Fail::Broken)?;
                let last = get_key(keys_of, b).map_err(|()| Fail::Broken)?;
                let twice = self.split.contains(side_key(first, last));
                let uv = |p: P2| [p[0] / scale[0], p[1] / scale[1]];
                let (start, end) = (uv(plane.points[a]), uv(plane.points[b]));
                if !twice
                    && (flat
                        || self.follows(
                            start,
                            end,
                            &made.point(first)?,
                            &made.point(last)?,
                            &mut normals,
                        ))
                {
                    good.insert(u128::from(side), ());
                    continue;
                }
                let middle: P2 =
                    std::array::from_fn(|i| (plane.points[a][i] + plane.points[b][i]) / 2.0);
                let index = if plane.beside_a_fixed_side(&middle) {
                    None
                } else {
                    plane.insert(middle)?
                };
                let Some(index) = index else {
                    good.insert(u128::from(side), ());
                    continue;
                };
                let key = key_of(FACE_KEY, self.face_id, index);
                set_key(keys_of, index, key);
                keyed += 1;
                let place = uv(plane.points[index]);
                made.add(key, self.at(place))?;
                need(
                    keyed <= e5_planar::MAX_FACE_VERTICES * 8,
                    "mesh-face-too-large",
                )?;
                added = true;
            }
            if !added {
                return Ok(());
            }
        }
        Err(Fail::Unread("mesh-face-not-smooth"))
    }

    /// Whether the straight side between two points is close to the surface.
    fn follows(
        &self,
        start: P2,
        end: P2,
        first: &P3,
        last: &P3,
        normals: &mut Table<Option<P3>>,
    ) -> bool {
        let middles: [P2; 3] = [0.25, 0.5, 0.75]
            .map(|share| std::array::from_fn(|i| start[i] + (end[i] - start[i]) * share));
        let mut gap = off(&self.at(middles[0]), first, last);
        for &uv in &middles[1..] {
            let found = off(&self.at(uv), first, last);
            if found > gap {
                gap = found;
            }
        }
        if gap <= FLAT_MM {
            return true;
        }
        let across: Vec<P3> = [start, middles[1], end]
            .iter()
            .filter_map(|&uv| {
                let bits = both_bits(uv);
                if let Some(&found) = normals.get(bits) {
                    return found;
                }
                let found = self.normal(uv);
                normals.insert(bits, found);
                found
            })
            .collect();
        let sag = SAG;
        let turn = math::cos(1.5 * ARC_STEP_RAD);
        gap <= sag * py_dist(first, last)
            && across
                .iter()
                .all(|a| across.iter().all(|b| solid::dot(a, b) >= turn))
    }
}

/// The points of a shell and the triangles of each of its faces.
fn mesh_of(store: Store<'_>, shell: &Shell) -> Read<(Vec<P3>, Vec<Vec<(u32, u32, u32)>>)> {
    let mut made = Made::new(store, shell)?;
    let mut faces = Vec::new();
    for &face_id in &shell.faces {
        faces.push(Cut::new(&mut made, face_id)?);
    }
    // The faces of each edge.
    let mut users: Table<Vec<usize>> = Table::new();
    for (index, face) in faces.iter().enumerate() {
        for &edge_id in &face.edge_ids {
            match users.get_mut(u128::from(edge_id)) {
                Some(found) => found.push(index),
                None => users.insert(u128::from(edge_id), vec![index]),
            }
        }
    }
    let mut cut: Vec<Option<Vec<[Key; 3]>>> = vec![None; faces.len()];
    let mut waiting = vec![true; faces.len()];
    // A bound on the work of a damaged store, far over what a part needs.
    let mut cuts_left = 16 * faces.len() + 64;
    for _ in 0..MAX_ROUNDS {
        while let Some(index) = waiting.iter().position(|&w| w) {
            cuts_left = cuts_left.checked_sub(1).ok_or(Fail::Broken)?;
            match faces[index].triangles(&mut made) {
                Ok(found) => {
                    cut[index] = Some(found);
                    waiting[index] = false;
                }
                // Two chains can cross where their curves are close.  Finer ones may not.
                Err(Fail::Unread(reason)) if reason.starts_with("mesh-") => {
                    let edges = &faces[index].edge_ids;
                    need(!edges.iter().any(|&e| made.finer(e) >= FINER), "mesh-face")?;
                    for &edge_id in edges {
                        let key = u128::from(edge_id);
                        made.finer.insert(key, made.finer(edge_id) + 1);
                        made.chains.remove(key);
                        for &other in users.get(key).ok_or(Fail::Broken)? {
                            waiting[other] = true;
                        }
                    }
                }
                Err(other) => return Err(other),
            }
        }
        // Two faces can join the same two points by a side inside each of them.
        let mut owners: Table<(u128, Vec<usize>)> = Table::new();
        for (index, triangles) in cut.iter().enumerate() {
            for t in triangles.iter().flatten() {
                for i in 0..3 {
                    let side = side_key(t[i], t[(i + 1) % 3]);
                    match owners.get_mut(side) {
                        Some(found) => found.1.push(index),
                        None => owners.insert(side, (side, vec![index])),
                    }
                }
            }
        }
        for (side, found) in owners.values() {
            if found.len() > 2 {
                for &index in found {
                    if found.iter().filter(|&&o| o == index).count() == 2 {
                        faces[index].split.insert(*side, ());
                        waiting[index] = true;
                    }
                }
            }
        }
        if !waiting.contains(&true) {
            break;
        }
    }
    need(!waiting.contains(&true), "mesh-side-of-four-faces")?;
    let mut used: Vec<Key> = cut.iter().flatten().flatten().flatten().copied().collect();
    used.shared_sort();
    used.dedup();
    let mut vertices = Vec::with_capacity(used.len());
    for &key in &used {
        vertices.push(made.point(key)?);
    }
    let number = |key: &Key| used.binary_search(key).map_or(0, |i| i as u32);
    let mut triangles = Vec::with_capacity(faces.len());
    for found in &cut {
        let found = found.as_ref().ok_or(Fail::Broken)?;
        triangles.push(
            found
                .iter()
                .map(|t| (number(&t[0]), number(&t[1]), number(&t[2])))
                .collect(),
        );
    }
    Ok((vertices, triangles))
}

/// A mesh of the one solid of a store, or None.  ``records`` have the whole
/// class of each record.
pub(crate) fn decode(records: Records<'_>) -> Option<PlanarBodyMesh> {
    let mut store = Store::new(records);
    let shell = store.topology.largest()?;
    if shell.faces.len() > e5_planar::MAX_FACES || shell.edges.len() > e5_planar::MAX_EDGES {
        return None;
    }
    let (points, faces) = mesh_of(store, &shell).ok()?;
    if !points
        .iter()
        .flatten()
        .all(|x| x.is_finite() && x.abs() <= e5_planar::MAX_MODEL_COORDINATE)
    {
        return None;
    }
    let mut triangles = e5_planar::orient_shell(&faces)?;
    let stats = mesh::mesh_stats(&triangles);
    if !(stats.closed && stats.manifold && stats.oriented)
        || !e5_planar::one_triangle_component(&triangles)
    {
        return None;
    }
    let vertices: Vec<(f64, f64, f64)> = points.iter().map(|p| (p[0], p[1], p[2])).collect();
    if !triangles
        .iter()
        .all(|&t| mesh::triangle_area(t, &vertices) > 0.0)
    {
        return None;
    }
    let volume = e5_planar::signed_volume(&vertices, &triangles);
    if !volume.is_finite() || volume == 0.0 {
        return None;
    }
    if volume < 0.0 {
        for t in &mut triangles {
            *t = (t.0, t.2, t.1);
        }
    }
    let triangle_face_ids = shell
        .faces
        .iter()
        .zip(&faces)
        .flat_map(|(&face_id, found)| std::iter::repeat_n(face_id, found.len()))
        .collect();
    Some(PlanarBodyMesh {
        body_id: shell.record_id,
        face_ids: shell.faces.clone(),
        vertices,
        triangles,
        triangle_face_ids,
        planar_faces_convex: false,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn side_sign_is_exact_when_the_float_difference_is_lost() {
        let a = [0.0, 0.0];
        let b = [1e16, 1e16];
        assert_eq!(side(&a, &b, &[1.0, 1.0]), 0.0);
        assert!(side(&a, &b, &[1.0, 1.0 + f64::EPSILON]) > 0.0);
        assert!(side(&a, &b, &[1.0 + f64::EPSILON, 1.0]) < 0.0);
    }

    #[test]
    fn a_point_on_the_circle_is_not_inside_it() {
        let [a, b, c] = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0]];
        assert!(!in_circle(&a, &b, &c, &[0.0, 1.0]));
        assert!(in_circle(&a, &b, &c, &[0.0, 1.0 - f64::EPSILON]));
        assert!(!in_circle(&a, &b, &c, &[0.0, 1.0 + f64::EPSILON]));
    }

    #[test]
    fn a_square_with_its_sides_fixed_has_two_triangles_inside() {
        let square = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]];
        let mut plane = Plane::new(&square).unwrap();
        let indices: Vec<usize> = square
            .iter()
            .map(|&p| plane.insert(p).unwrap().unwrap())
            .collect();
        for i in 0..4 {
            plane.fix(indices[i], indices[(i + 1) % 4]).unwrap();
        }
        assert_eq!(plane.inside().len(), 2);
    }

    #[test]
    fn an_empty_store_has_no_mesh() {
        assert!(decode(Records::new(Vec::new())).is_none());
    }
}
