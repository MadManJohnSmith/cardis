"""``is_manifold`` answers exactly ``mesh_stats(...).manifold``; the PLY writer's bytes."""

from __future__ import annotations

import io
import random
import struct

from catpart.geometry.mesh import is_manifold, mesh_stats
from catpart.geometry.ply import write_binary_little_endian_ply


def test_is_manifold_matches_mesh_stats() -> None:
    rng = random.Random(8)
    seen = set()
    for _ in range(2000):
        # Small index ranges make third uses, repeated vertices and both
        # edge directions common.
        top = rng.randint(3, 30)
        tris = [
            (rng.randrange(top), rng.randrange(top), rng.randrange(top))
            for _ in range(rng.randint(0, 12))
        ]
        expected = mesh_stats(tris).manifold
        assert is_manifold(tris) is expected, tris
        seen.add(expected)
    assert seen == {True, False}


def test_is_manifold_keys_do_not_collide_at_the_index_limit() -> None:
    top = 2**32 - 1
    tris = [(0, top, 1), (1, top, 2)]
    assert is_manifold(tris) is mesh_stats(tris).manifold is True


def test_ply_body_bytes() -> None:
    vertices = [(0.0, 1.5, -2.0), (3.0, 0.1, 0.0)]
    faces = [(0, 1, 0)]
    out = io.BytesIO()
    write_binary_little_endian_ply(out, vertices, faces)
    body = out.getvalue().split(b"end_header\n", 1)[1]
    assert body == b"".join(struct.pack("<fff", *v) for v in vertices) + struct.pack(
        "<Biii", 3, 0, 1, 0
    )
