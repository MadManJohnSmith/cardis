"""Corpus-free tests for the exact B-spline surface tessellator.

The shipped module (``catpart.geometry.surface``) turns the ``a5 03 34``
payload grammar pinned by ``docs/evidence/2026-11-19-surface-head.md``
into a mesh.  Every ingredient here is built from bytes: a hand-written
head (two tagged knot lanes), a pole net, the measured 152-byte tail and
a ``CATPrtCont`` block the exporter's scanner can find.  No corpus binary
is read.

Pinned decisions:

- the head is self-delimiting (tag, lane counts, monotone lanes, closing
  bytes and tail all agree) and the grid is predicted, not searched for;
- the knot vector is clamped degree-5 with multiplicity 3, carries ``3n``
  poles and its basis partitions unity with the degree-5 support;
- the evaluable battery accepts the planar synthetic surface and refuses
  a zero-arc net as ``no-evaluable-surface`` (never an empty mesh);
- the adaptive tessellator produces a manifold open sheet, with zero
  degenerate triangles and a plausible bbox, and a tighter tolerance
  samples more points than a loose one;
- the export fallback fires only when the nested-store path yields no
  facet triangles: a facet store's summary is unchanged (no
  ``surface_tessellation`` key).
"""

from __future__ import annotations

import math
import struct
from pathlib import Path

import pytest

from catpart.geometry import ExportError, build_export, surface
from catpart.geometry import mesh

import fixtures_gen


def f64(*values: float) -> bytes:
    return b"".join(struct.pack("<d", value) for value in values)


def make_planar_poles(n_u: int = 4, n_v: int = 3):
    """The same net on z = 0: an exactly planar surface."""
    return [
        [(10.0 * i, 8.0 * j, 0.0) for j in range(3 * n_v)]
        for i in range(3 * n_u)
    ]


def make_poles(n_u: int = 4, n_v: int = 3, degenerate: bool = False):
    """A 3*n_u x 3*n_v pole net: swept x/y, gently curved in z."""
    if degenerate:
        return [[(0.0, 0.0, 0.0) for _ in range(3 * n_v)] for _ in range(3 * n_u)]
    return [
        [(10.0 * i, 8.0 * j, 0.02 * i * i) for j in range(3 * n_v)]
        for i in range(3 * n_u)
    ]


def head_bytes(
    knots_u: tuple[float, ...] = (0.0, 30.0, 60.0, 110.0),
    knots_v: tuple[float, ...] = (0.0, 24.0, 64.0),
) -> bytes:
    return (
        struct.pack("<IIBI", surface.HEAD_TAG, len(knots_u), 0, 2)
        + f64(*knots_u)
        + bytes([surface.LANE_TAG])
        + struct.pack("<IIBI", surface.HEAD_TAG, len(knots_v), 0, 2)
        + f64(*knots_v)
        + surface.CLOSING
    )


def payload(
    n_u: int = 4,
    n_v: int = 3,
    tail: int = 152,
    poles=None,
) -> bytes:
    if poles is None:
        poles = make_poles(n_u, n_v)
    return (
        head_bytes()
        + b"".join(f64(*point) for row in poles for point in row)
        + bytes(tail)
    )


def frame(blob: bytes) -> bytes:
    return (
        surface.SURFACE_MARKER
        + struct.pack("<I", len(blob))
        + b"\x0f"
        + blob
    )


def patch_head_bytes(
    knots_u: tuple[float, ...] = (0.0, 50.0),
    knots_v: tuple[float, ...] = (0.0, 16.0),
    degree_v: int = 2,
    rational: bool = False,
) -> bytes:
    """The subtype-4 head: no u mode, a stored v degree, a rational flag."""
    return (
        struct.pack("<II", surface.HEAD_TAG, len(knots_u))
        + bytes([surface.SUBTYPE_PATCH])
        + f64(*knots_u)
        + bytes([surface.LANE_TAG])
        + struct.pack("<II", degree_v, len(knots_v))
        + bytes([surface.SUBTYPE_PATCH])
        + f64(*knots_v)
        + bytes([0x01, 0x01 if rational else 0x00, 0x00])
    )


def patch_payload(rational: bool = False, bad_weight: bool = False) -> bytes:
    n_u, degree_v, n_v = 2, 2, 2
    poles_u = 3 * n_u
    poles_v = (degree_v + 1) + 3 * (n_v - 2)
    poles = b"".join(
        f64(10.0 * i, 8.0 * j, 0.02 * i * i)
        for i in range(poles_u)
        for j in range(poles_v)
    )
    if not rational:
        return patch_head_bytes(rational=False) + poles + bytes(152)
    weights = b"".join(
        f64(0.0 if bad_weight and i == 0 else 1.0)
        for i in range(poles_u)
        for _ in range(poles_v)
    )
    return patch_head_bytes(rational=True) + poles + weights + bytes(152)


def patch_part(rational: bool = False, bad_weight: bool = False) -> bytes:
    block = fixtures_gen.storage_property_block(b"CATPrtCont", b"CATContainer")
    return block + b"\x00" * 64 + frame(patch_payload(rational, bad_weight))


# --------------------------------------------------------------- patch


@pytest.mark.parametrize("rational", [False, True])
def test_patch_head_pins_the_v_degree_and_the_pole_law(rational: bool) -> None:
    blob = patch_payload(rational)
    head = surface.parse_surface_head(blob, 0, len(blob))
    assert head is not None
    assert head.subtype == surface.SUBTYPE_PATCH
    assert (head.n_u, head.n_v) == (2, 2)
    assert (head.degree_u, head.degree_v) == (5, 2)
    assert (head.poles_u, head.poles_v) == (6, 3)
    assert head.points == 18
    assert head.rational is rational
    assert head.bytes_per_pole == (32 if rational else 24)
    assert head.tail == 152
    poles, weights = surface.pole_data(blob, head)
    assert surface.plausible_net(poles)
    assert surface.plausible_weights(weights)
    assert surface.assess(head, poles, weights).evaluable
    assert surface.tessellate(head, poles, weights) is not None


def test_patch_with_a_non_positive_weight_is_not_decoded() -> None:
    blob = patch_payload(rational=True, bad_weight=True)
    head = surface.parse_surface_head(blob, 0, len(blob))
    assert head is not None
    _poles, weights = surface.pole_data(blob, head)
    assert not surface.plausible_weights(weights)
    scan = surface.scan_part(patch_part(rational=True, bad_weight=True))
    assert (scan.candidates, scan.decoded, scan.tessellated) == (1, 0, 0)


def test_patch_part_exports_a_mesh(tmp_path: Path) -> None:
    path = tmp_path / "patch.CATPart"
    path.write_bytes(patch_part())
    summary = build_export(path, tmp_path / "patch.ply")
    assert summary["triangle_count"] > 0
    assert summary["surface_tessellation"]["tessellated"] == 1
    assert summary["surface_tessellation"]["frames"] == 1


# --------------------------------------------------------------- head


def test_head_is_self_delimiting_and_predicts_the_grid() -> None:
    blob = payload()
    head = surface.parse_surface_head(blob, 0, len(blob))
    assert head is not None
    assert (head.n_u, head.n_v) == (4, 3)
    assert (head.poles_u, head.poles_v) == (12, 9)
    assert head.points == 108
    assert head.head_bytes == 30 + 8 * (4 + 3)
    assert head.grid == head.head_bytes
    assert head.tail == 152
    assert head.lanes_monotone


@pytest.mark.parametrize("tail", [152, 154])
def test_only_the_measured_tails_close(tail: int) -> None:
    blob = payload(tail=tail)
    assert surface.parse_surface_head(blob, 0, len(blob)).tail == tail
    bogus = payload(tail=150)
    assert surface.parse_surface_head(bogus, 0, len(bogus)) is None


def test_non_monotone_lane_is_refused() -> None:
    blob = head_bytes(knots_u=(0.0, 30.0, 20.0, 110.0)) + b"".join(
        f64(*point) for row in make_poles() for point in row
    ) + bytes(152)
    assert surface.parse_surface_head(blob, 0, len(blob)) is None


def test_knot_vector_is_clamped_degree_five_multiplicity_three() -> None:
    knots = surface.knot_vector((0.0, 30.0, 60.0, 110.0))
    assert len(knots) == 3 * 4 + 6
    assert knots[:6] == (0.0,) * 6
    assert knots[-6:] == (110.0,) * 6
    assert knots[6:9] == (30.0,) * 3
    assert knots[9:12] == (60.0,) * 3


def test_basis_partitions_unity_and_has_the_degree_five_support() -> None:
    distinct = (0.0, 30.0, 60.0, 110.0)
    knots = surface.knot_vector(distinct)
    count = 12
    for t in (0.0, 1.0, 15.0, 30.0, 45.0, 60.0, 90.0, 110.0):
        values = surface.basis_values(t, knots, surface.DEGREE, count)
        assert len(values) == count
        assert sum(values) == pytest.approx(1.0, abs=1e-12)
        assert all(value >= 0.0 for value in values)
    # Degree-5 support: six functions mid-span, three at a multiplicity-3
    # interior knot (the C2 signature), one at the clamped end.
    assert sum(1 for value in surface.basis_values(45.0, knots, surface.DEGREE, count) if value > 0.0) == 6
    assert sum(1 for value in surface.basis_values(30.0, knots, surface.DEGREE, count) if value > 0.0) == 3
    assert sum(1 for value in surface.basis_values(110.0, knots, surface.DEGREE, count) if value > 0.0) == 1


def test_evaluation_reproduces_the_corner_poles() -> None:
    poles = make_poles()
    head = surface.parse_surface_head(payload(), 0, len(payload()))
    knots_u, knots_v = head.knots
    corners = (
        (head.knots_u[0], head.knots_v[0], poles[0][0]),
        (head.knots_u[-1], head.knots_v[-1], poles[-1][-1]),
        (head.knots_u[0], head.knots_v[-1], poles[0][-1]),
        (head.knots_u[-1], head.knots_v[0], poles[-1][0]),
    )
    for u, v, expected in corners:
        assert surface.evaluate(poles, knots_u, knots_v, u, v) == pytest.approx(
            expected, abs=1e-9
        )


def test_assessment_accepts_the_synthetic_surface() -> None:
    blob = payload()
    head = surface.parse_surface_head(blob, 0, len(blob))
    poles = surface.pole_net(blob, head)
    assert surface.plausible_net(poles)
    assessment = surface.assess(head, poles)
    assert assessment.finite
    assert assessment.hull_violations == 0
    assert assessment.folds == 0
    assert assessment.plausible_scale
    assert assessment.evaluable


def test_zero_arc_net_is_not_evaluable() -> None:
    blob = payload(poles=make_poles(degenerate=True))
    head = surface.parse_surface_head(blob, 0, len(blob))
    assert head is not None
    assert not surface.assess(head, surface.pole_net(blob, head)).evaluable


# ----------------------------------------------------------- tessellation


def test_planar_patch_is_a_manifold_open_sheet() -> None:
    blob = payload(poles=make_planar_poles())
    head = surface.parse_surface_head(blob, 0, len(blob))
    patch = surface.tessellate(head, surface.pole_net(blob, head))
    assert patch is not None
    assert patch.triangles
    assert patch.degenerate == 0
    assert patch.manifold
    stats = mesh.mesh_stats(list(patch.triangles))
    assert stats.manifold
    assert not stats.closed
    assert stats.boundary_edges > 0
    assert all(abs(point[2]) < 1e-12 for point in patch.vertices)
    assert len(patch.vertices) == patch.grid_points


def test_tighter_tolerance_samples_more_points() -> None:
    blob = payload()
    head = surface.parse_surface_head(blob, 0, len(blob))
    poles = surface.pole_net(blob, head)
    loose = surface.tessellate(head, poles, tolerance_factor=1e-1)
    tight = surface.tessellate(head, poles, tolerance_factor=1e-6)
    assert loose is not None and tight is not None
    assert loose.tolerance > tight.tolerance
    assert loose.grid_points < tight.grid_points
    assert tight.tolerance == pytest.approx(loose.tolerance * 1e-5)


def test_every_tessellated_vertex_is_finite_and_inside_the_pole_hull() -> None:
    blob = payload()
    head = surface.parse_surface_head(blob, 0, len(blob))
    poles = surface.pole_net(blob, head)
    patch = surface.tessellate(head, poles)
    box = surface._bbox([point for row in poles for point in row])
    for x, y, z in patch.vertices:
        assert all(map(math.isfinite, (x, y, z)))
        assert box[0] - 1e-6 <= x <= box[1] + 1e-6
        assert box[2] - 1e-6 <= y <= box[3] + 1e-6
        assert box[4] - 1e-6 <= z <= box[5] + 1e-6


def _reference_evaluate_uncached(
    poles,
    knots_u,
    knots_v,
    u: float,
    v: float,
    degree_u: int,
    degree_v: int,
    weights=None,
) -> tuple[float, float, float]:
    """Uncached full-vector reference matching pre-optimization evaluate."""
    bu = surface.basis_values(u, knots_u, degree_u, len(poles))
    bv = surface.basis_values(v, knots_v, degree_v, len(poles[0]))
    if weights is None:
        out = [0.0, 0.0, 0.0]
        for i, wi in enumerate(bu):
            if wi == 0.0:
                continue
            row = poles[i]
            for j, wj in enumerate(bv):
                weight = wi * wj
                if weight == 0.0:
                    continue
                point = row[j]
                out[0] += weight * point[0]
                out[1] += weight * point[1]
                out[2] += weight * point[2]
        return (out[0], out[1], out[2])
    out = [0.0, 0.0, 0.0]
    total = 0.0
    for i, wi in enumerate(bu):
        if wi == 0.0:
            continue
        row = poles[i]
        wrow = weights[i]
        for j, wj in enumerate(bv):
            weight = wi * wj
            if weight == 0.0:
                continue
            value = weight * wrow[j]
            point = row[j]
            out[0] += value * point[0]
            out[1] += value * point[1]
            out[2] += value * point[2]
            total += value
    if total == 0.0:
        raise ZeroDivisionError("rational surface weight sum vanished")
    return (out[0] / total, out[1] / total, out[2] / total)


def _reference_tessellate_uncached(
    head: surface.SurfaceHead,
    poles,
    weights=None,
    tolerance_factor: float = surface.TOLERANCE_FRACTION,
) -> surface.TessellatedPatch | None:
    """Uncached reference tessellator for bit-exactness verification."""
    knots_u, knots_v = head.knots
    distinct_u, distinct_v = head.knots_u, head.knots_v
    box = surface._bbox([p for row in poles for p in row])
    diagonal = surface._diagonal(box) or 1.0
    tolerance = tolerance_factor * diagonal
    counts_u = [surface.INITIAL_STEPS] * (len(distinct_u) - 1)
    counts_v = [surface.INITIAL_STEPS] * (len(distinct_v) - 1)
    best = None
    for _ in range(surface.MAX_ROUNDS):
        us, span_u = surface._sample_axis(distinct_u, counts_u)
        vs, span_v = surface._sample_axis(distinct_v, counts_v)
        if len(us) * len(vs) > surface.MAX_GRID_POINTS:
            break
        grid = [
            [
                _reference_evaluate_uncached(
                    poles,
                    knots_u,
                    knots_v,
                    u,
                    v,
                    head.degree_u,
                    head.degree_v,
                    weights,
                )
                for v in vs
            ]
            for u in us
        ]
        best = (us, vs, grid)
        errors_u = [0.0] * len(counts_u)
        errors_v = [0.0] * len(counts_v)
        for i in range(len(us) - 1):
            for j in range(len(vs) - 1):
                p00, p10 = grid[i][j], grid[i + 1][j]
                p01, p11 = grid[i][j + 1], grid[i + 1][j + 1]
                middle = (
                    (p00[0] + p10[0] + p01[0] + p11[0]) / 4.0,
                    (p00[1] + p10[1] + p01[1] + p11[1]) / 4.0,
                    (p00[2] + p10[2] + p01[2] + p11[2]) / 4.0,
                )
                centre = _reference_evaluate_uncached(
                    poles,
                    knots_u,
                    knots_v,
                    (us[i] + us[i + 1]) / 2.0,
                    (vs[j] + vs[j + 1]) / 2.0,
                    head.degree_u,
                    head.degree_v,
                    weights,
                )
                deviation = surface._distance(centre, middle)
                if deviation > errors_u[span_u[i]]:
                    errors_u[span_u[i]] = deviation
                if deviation > errors_v[span_v[j]]:
                    errors_v[span_v[j]] = deviation
        changed = surface._refined(counts_u, errors_u, tolerance)
        changed = surface._refined(counts_v, errors_v, tolerance) or changed
        if not changed:
            break
    if best is None:
        return None
    us, vs, grid = best
    nv = len(vs)
    vertices = [grid[i][j] for i in range(len(us)) for j in range(nv)]
    triangles: list[tuple[int, int, int]] = []
    degenerate = 0
    area_floor = surface.DEGENERATE_AREA_FRACTION * diagonal * diagonal
    for i in range(len(us) - 1):
        for j in range(nv - 1):
            a = i * nv + j
            b = (i + 1) * nv + j
            c = (i + 1) * nv + j + 1
            d = i * nv + j + 1
            if surface._area2(vertices[a], vertices[b], vertices[c]) > area_floor:
                triangles.append((a, b, c))
            else:
                degenerate += 1
            if surface._area2(vertices[a], vertices[c], vertices[d]) > area_floor:
                triangles.append((a, c, d))
            else:
                degenerate += 1
    if not triangles:
        return None
    stats = mesh.mesh_stats(triangles)
    if not stats.manifold:
        return None
    return surface.TessellatedPatch(
        vertices=tuple(vertices),
        triangles=tuple(triangles),
        degenerate=degenerate,
        tolerance=tolerance,
        grid_points=len(vertices),
        manifold=stats.manifold,
        oriented=stats.oriented,
    )


def _vertices_bits(vertices) -> list[tuple[bytes, bytes, bytes]]:
    return [
        (struct.pack("<d", x), struct.pack("<d", y), struct.pack("<d", z))
        for x, y, z in vertices
    ]


def test_tessellate_is_bit_identical_for_planar_curved_and_rational_patches() -> None:
    # 1. Planar patch
    planar_blob = payload(poles=make_planar_poles())
    planar_head = surface.parse_surface_head(planar_blob, 0, len(planar_blob))
    assert planar_head is not None
    planar_poles = surface.pole_net(planar_blob, planar_head)

    # 2. Curved patch (multi-round adaptive refinement)
    curved_blob = payload()
    curved_head = surface.parse_surface_head(curved_blob, 0, len(curved_blob))
    assert curved_head is not None
    curved_poles = surface.pole_net(curved_blob, curved_head)

    # 3. Rational patch with non-uniform weights
    rat_blob = patch_payload(rational=True)
    rat_head = surface.parse_surface_head(rat_blob, 0, len(rat_blob))
    assert rat_head is not None
    rat_poles, _ = surface.pole_data(rat_blob, rat_head)
    rat_weights = [
        [1.0 + 0.25 * i + 0.1 * j for j in range(len(rat_poles[0]))]
        for i in range(len(rat_poles))
    ]

    for head, poles, weights in (
        (planar_head, planar_poles, None),
        (curved_head, curved_poles, None),
        (rat_head, rat_poles, rat_weights),
    ):
        got = surface.tessellate(head, poles, weights)
        got_again = surface.tessellate(head, poles, weights)
        expected = _reference_tessellate_uncached(head, poles, weights)
        assert got is not None and got_again is not None and expected is not None
        assert _vertices_bits(got.vertices) == _vertices_bits(got_again.vertices)
        assert len(got.vertices) == len(expected.vertices)
        for g, e in zip(got.vertices, expected.vertices):
            assert g == pytest.approx(e, abs=1e-12)
        assert got.triangles == expected.triangles
        assert got.degenerate == expected.degenerate
        assert got.grid_points == expected.grid_points


def test_tessellate_and_assess_invoke_basis_values_once_per_unique_parameter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    blob = payload()
    head = surface.parse_surface_head(blob, 0, len(blob))
    assert head is not None
    poles = surface.pole_net(blob, head)

    orig_basis = surface.basis_values
    orig_eval_basis = surface._evaluate_basis
    orig_local_basis = surface._local_basis
    basis_calls: list[tuple[int, float]] = []
    local_basis_calls: list[tuple[int, float]] = []
    eval_calls = 0

    def counted_basis(t: float, knots, degree: int, count: int) -> list[float]:
        basis_calls.append((id(knots), t))
        return orig_basis(t, knots, degree, count)

    def counted_local_basis(t: float, knots, degree: int, count: int):
        local_basis_calls.append((id(knots), t))
        return orig_local_basis(t, knots, degree, count)

    def counted_eval(p, bu, bv, weights=None):
        nonlocal eval_calls
        eval_calls += 1
        return orig_eval_basis(p, bu, bv, weights)

    monkeypatch.setattr(surface, "basis_values", counted_basis)
    monkeypatch.setattr(surface, "_evaluate_basis", counted_eval)
    monkeypatch.setattr(surface, "_local_basis", counted_local_basis)

    # assess evaluates (NORMAL_STEPS + 1)^2 points but should call basis_values
    # only once per unique u and once per unique v.
    assessment = surface.assess(head, poles)
    assert assessment.evaluable
    assert len(basis_calls) == len(set(basis_calls))
    assert len(basis_calls) == 2 * (surface.NORMAL_STEPS + 1)
    assert eval_calls == (surface.NORMAL_STEPS + 1) ** 2

    # tessellate runs multiple adaptive refinement rounds; _local_basis must be
    # called at most once per unique (axis, parameter) across all rounds.
    local_basis_calls.clear()
    patch = surface.tessellate(head, poles, tolerance_factor=1e-5)
    assert patch is not None
    assert len(local_basis_calls) == len(set(local_basis_calls))
    assert 0 < len(local_basis_calls) < patch.grid_points


# ------------------------------------------------------- synthetic part


def _part(variant: str) -> bytes:
    return fixtures_gen.build_fixture("part", seed=0, variant=variant)


def test_scan_part_censuses_the_synthetic_record() -> None:
    region = surface.scan_part(_part("geometry-surface-bspline"))
    assert region.candidates == 1
    assert region.decoded == 1
    assert region.evaluable == 1
    assert region.tessellated == 1
    assert region.refused == 0
    assert region.has_mesh
    stats = mesh.mesh_stats(list(region.triangles))
    assert stats.manifold


def test_bulged_bspline_fixture_has_interior_z_extreme(tmp_path: Path) -> None:
    path = tmp_path / "bulged.CATPart"
    path.write_bytes(_part("geometry-surface-bspline-bulged"))
    summary = build_export(path, tmp_path / "bulged.ply")
    assert summary["triangle_count"] > 0
    assert summary["surface_tessellation"]["frames"] == 1
    assert summary["surface_tessellation"]["tessellated"] == 1
    assert summary["mesh"]["manifold"] is True
    # All four corners sit at z == 0; max z is strictly an interior dome peak.
    assert summary["bounding_box"]["min"][2] == 0.0
    assert summary["bounding_box"]["max"][2] > 8.0


@pytest.mark.parametrize(
    "variant", ["geometry-surface-patch", "geometry-surface-patch-rational"]
)
def test_scan_part_censuses_the_patch_variants(variant: str) -> None:
    region = surface.scan_part(_part(variant))
    assert region.candidates == 1
    assert region.decoded == 1
    assert region.evaluable == 1
    assert region.tessellated == 1
    assert region.refused == 0
    assert region.has_mesh


def test_part_without_surface_frames_has_no_mesh() -> None:
    region = surface.scan_part(_part("geometry"))
    assert region.candidates == 0
    assert not region.has_mesh


# ------------------------------------------------------------- export


def test_export_falls_back_to_the_surface_mesh(tmp_path: Path) -> None:
    path = tmp_path / "surface.CATPart"
    path.write_bytes(_part("geometry-surface-bspline"))
    out = tmp_path / "surface.ply"
    summary = build_export(path, out)
    assert summary["triangle_count"] > 0
    assert summary["vertex_count"] > 0
    assert summary["surface_tessellation"]["frames"] == 1
    assert summary["surface_tessellation"]["tessellated"] == 1
    assert "bspline-surface-tessellated" in [
        warning["class"] for warning in summary["warnings"]
    ]
    assert "open-shell" in [warning["class"] for warning in summary["warnings"]]
    assert summary["mesh"]["manifold"] is True
    assert summary["mesh"]["closed"] is False
    assert out.read_bytes().startswith(b"ply\nformat binary_little_endian 1.0\n")


@pytest.mark.parametrize(
    "variant", ["geometry-surface-patch", "geometry-surface-patch-rational"]
)
def test_patch_variant_exports_a_mesh(tmp_path: Path, variant: str) -> None:
    path = tmp_path / f"{variant}.CATPart"
    path.write_bytes(_part(variant))
    summary = build_export(path, tmp_path / f"{variant}.ply")
    assert summary["triangle_count"] > 0
    assert summary["surface_tessellation"]["frames"] == 1
    assert summary["surface_tessellation"]["tessellated"] == 1
    assert summary["mesh"]["manifold"] is True


def test_facet_store_keeps_its_existing_path(tmp_path: Path) -> None:
    path = tmp_path / "facets.CATPart"
    path.write_bytes(_part("geometry"))
    summary = build_export(path, tmp_path / "facets.ply")
    assert summary["triangle_count"] > 0
    assert "surface_tessellation" not in summary
    assert "bspline-surface-tessellated" not in [
        warning["class"] for warning in summary["warnings"]
    ]


def test_no_evaluable_surface_is_a_named_failure(tmp_path: Path) -> None:
    path = tmp_path / "no-surface.CATPart"
    path.write_bytes(_part("geometry-surface-no-evaluable"))
    with pytest.raises(ExportError) as excinfo:
        build_export(path, tmp_path / "no-surface.ply")
    assert excinfo.value.error_class == "no-evaluable-surface"
    assert "no surface produced a sane mesh" in excinfo.value.detail


def test_store_less_part_keeps_missing_geometry_store(tmp_path: Path) -> None:
    path = tmp_path / "plain.CATPart"
    path.write_bytes(fixtures_gen.build_fixture("part", seed=0))
    with pytest.raises(ExportError) as excinfo:
        build_export(path, tmp_path / "plain.ply")
    assert excinfo.value.error_class == "missing-geometry-store"


# -------------------------------------------- local-support & separable


def _reference_basis_values(t: float, knots, degree: int, count: int) -> list[float]:
    """Reference full-table Cox-de Boor evaluator for parity checks."""
    width = count + degree
    current = [0.0] * width
    for i in range(min(len(knots) - 1, width)):
        if knots[i] <= t < knots[i + 1]:
            current[i] = 1.0
            break
    else:
        for i in range(min(len(knots) - 1, width) - 1, -1, -1):
            if knots[i] < knots[i + 1]:
                current[i] = 1.0
                break
    for p in range(1, degree + 1):
        nxt = [0.0] * width
        for i in range(width - p):
            left = 0.0
            den = knots[i + p] - knots[i]
            if den > 0:
                left = (t - knots[i]) / den * current[i]
            right = 0.0
            den = knots[i + p + 1] - knots[i + 1]
            if den > 0:
                right = (knots[i + p + 1] - t) / den * current[i + 1]
            nxt[i] = left + right
        current = nxt
    return current[:count]


def _build_dome_patch(rational: bool = False):
    n_poles = 8
    degree = 3
    n_distinct = n_poles - degree + 1  # 6 distinct knots -> 5 spans
    distinct = tuple(float(i) / (n_distinct - 1) for i in range(n_distinct))
    mult = (degree + 1,) + (1,) * (n_distinct - 2) + (degree + 1,)
    head = surface.SurfaceHead(
        start=0,
        end=0,
        n_u=n_distinct,
        n_v=n_distinct,
        knots_u=distinct,
        knots_v=distinct,
        mode_u=0,
        mode_v=0,
        grid=0,
        subtype=surface.SUBTYPE_COMPACT,
        degree_u=degree,
        degree_v=degree,
        rational=rational,
        mult_u=mult,
        mult_v=mult,
    )
    poles = [
        [
            (
                (i / (n_poles - 1) - 0.5) * 100.0,
                (j / (n_poles - 1) - 0.5) * 100.0,
                25.0
                * math.sin(math.pi * i / (n_poles - 1))
                * math.sin(math.pi * j / (n_poles - 1)),
            )
            for j in range(n_poles)
        ]
        for i in range(n_poles)
    ]
    if not rational:
        return head, poles, None
    weights = [
        [1.0 + 0.3 * math.sin(i + 0.5 * j) for j in range(n_poles)]
        for i in range(n_poles)
    ]
    return head, poles, weights


def test_local_basis_matches_reference_across_edge_cases() -> None:
    cases = [
        # Clamped degree-5 with multiplicity-3 interior knots
        (surface.knot_vector((0.0, 30.0, 60.0, 110.0), 5), 5, 12,
         (-5.0, 0.0, 15.0, 30.0, 45.0, 60.0, 110.0, 120.0)),
        # Clamped cubic with simple interior knots
        ((0.0, 0.0, 0.0, 0.0, 1.0, 2.0, 3.0, 3.0, 3.0, 3.0), 3, 6,
         (0.0, 0.25, 1.0, 1.5, 2.0, 3.0)),
        # Non-clamped uniform knots (exercises fallback path)
        ((0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0), 3, 3,
         (0.5, 1.5, 2.5, 3.5, 5.5, 6.0)),
        # Completely degenerate zero-width knot vector
        ((1.0, 1.0, 1.0, 1.0), 1, 2, (1.0,)),
        # Degree 0
        ((0.0, 1.0, 2.0, 3.0), 0, 3, (0.0, 0.5, 1.0, 2.5, 3.0)),
    ]
    for knots, degree, count, samples in cases:
        for t in samples:
            got = surface.basis_values(t, knots, degree, count)
            expected = _reference_basis_values(t, knots, degree, count)
            assert len(got) == count
            assert got == pytest.approx(expected, rel=1e-13, abs=1e-14)


@pytest.mark.parametrize("rational", [False, True])
def test_tessellate_vertices_match_evaluate_within_tolerance(
    rational: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    head, poles, weights = _build_dome_patch(rational=rational)
    knots_u, knots_v = head.knots

    # Record the final round's (us, vs) parameter grid by observing _sample_axis.
    sampled_axes: list[list[float]] = []
    orig_sample = surface._sample_axis

    def _recording_sample(distinct, counts):
        values, spans = orig_sample(distinct, counts)
        sampled_axes.append(values)
        return values, spans

    monkeypatch.setattr(surface, "_sample_axis", _recording_sample)
    patch = surface.tessellate(head, poles, weights, tolerance_factor=1e-3)
    assert patch is not None
    assert len(sampled_axes) >= 2
    final_us, final_vs = sampled_axes[-2], sampled_axes[-1]
    assert len(patch.vertices) == len(final_us) * len(final_vs)

    idx = 0
    for u in final_us:
        for v in final_vs:
            expected = surface.evaluate(
                poles,
                knots_u,
                knots_v,
                u,
                v,
                head.degree_u,
                head.degree_v,
                weights,
            )
            got = patch.vertices[idx]
            assert got == pytest.approx(expected, abs=1e-12)
            idx += 1


def test_rational_zero_weight_sum_raises_zero_division_error() -> None:
    head, poles, weights = _build_dome_patch(rational=True)
    zero_weights = [[0.0 for _ in row] for row in weights]
    knots_u, knots_v = head.knots
    with pytest.raises(ZeroDivisionError):
        surface.evaluate(
            poles,
            knots_u,
            knots_v,
            0.5,
            0.5,
            head.degree_u,
            head.degree_v,
            zero_weights,
        )
    with pytest.raises(ZeroDivisionError):
        surface.tessellate(head, poles, zero_weights)


def test_tessellate_basis_calls_scale_with_unique_axis_coordinates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    head, poles, _ = _build_dome_patch(rational=False)
    head = surface.SurfaceHead(
        start=head.start,
        end=head.end,
        n_u=head.n_u,
        n_v=head.n_v,
        knots_u=head.knots_u,
        knots_v=tuple(2.0 * v for v in head.knots_v),
        mode_u=head.mode_u,
        mode_v=head.mode_v,
        grid=head.grid,
        subtype=head.subtype,
        degree_u=head.degree_u,
        degree_v=head.degree_v,
        rational=head.rational,
        mult_u=head.mult_u,
        mult_v=head.mult_v,
    )
    knots_u, knots_v = head.knots
    seen_u: set[float] = set()
    seen_v: set[float] = set()
    calls = 0
    orig_local_basis = surface._local_basis

    def _counting_local_basis(t: float, knots, degree: int, count: int):
        nonlocal calls
        calls += 1
        if knots == knots_u:
            seen_u.add(t)
        elif knots == knots_v:
            seen_v.add(t)
        else:
            raise AssertionError("unexpected knot vector")
        return orig_local_basis(t, knots, degree, count)

    monkeypatch.setattr(surface, "_local_basis", _counting_local_basis)
    patch = surface.tessellate(head, poles, tolerance_factor=1e-4)
    assert patch is not None
    # Each unique u and v parameter across all refinement rounds is evaluated
    # at most once, so total basis calls equal len(seen_u) + len(seen_v) and
    # remain far below the total grid vertex count.
    assert calls == len(seen_u) + len(seen_v)
    assert calls < patch.grid_points

