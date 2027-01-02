"""The U4 twin and encoding checks (dyn-990) on hand-made element spaces.

Long-lived: they pin what counts as independent evidence for a skip slot.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts/triage"))

import u4_skip_slot_truth as u4  # noqa: E402

POINTS = [(float(i), float(i % 3), 1.0) for i in range(12)]


def _store(points, refs):
    elements = tuple((1 if p is None else 0, p) for p in points)
    return elements, ((0x42, False, (len(refs),), tuple(refs)),)


def _moved(point, dx=50.0):
    return (point[0] + dx, point[1], point[2])


def _twins(written_in_twin):
    """``a`` skips slot 5; its translated twin writes ``written_in_twin``."""
    refs = range(len(POINTS))
    a = _store([None if i == 5 else p for i, p in enumerate(POINTS)], refs)
    b = _store(
        [_moved(written_in_twin if i == 5 else p) for i, p in enumerate(POINTS)], refs
    )
    return a, b


def test_a_twin_write_scores_only_the_law_that_names_the_point():
    a, b = _twins(written_in_twin=POINTS[4])
    (row,) = u4.score([("a" * 64, 0, *a), ("b" * 64, 0, *b)]).values()
    assert (row["slot"], row["prev"], row["next"], row["prev2"]) == (5, 1, 0, 0)


def test_a_twin_write_that_differs_from_the_previous_point_counts_against_it():
    a, b = _twins(written_in_twin=POINTS[6])
    (row,) = u4.score([("a" * 64, 0, *a), ("b" * 64, 0, *b)]).values()
    assert (row["twins"], row["prev"], row["next"]) == (1, 0, 1)


def test_stores_that_differ_at_a_shared_position_are_not_twins():
    a, b = _twins(written_in_twin=POINTS[4])
    elements = list(b[0])
    elements[9] = (0, (999.0, 0.0, 0.0))
    assert u4.twin_truth(a, (tuple(elements), b[1])) is None


def test_encoding_counts_flag_a_write_that_repeats_its_first_word():
    region = (
        (0, (1.0, 2.0, 3.0)),
        (1, None),
        (2, (1.0, 2.0, 4.0)),  # [z] changed: shortest form
        (3, (1.0, 2.0, 5.0)),  # [y][z] with y unchanged: not shortest
    )
    counts = u4.encoding_counts([region])
    assert (counts["writes"], counts["repeated_first_word"], counts["skips"]) == (2, 1, 1)
