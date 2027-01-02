"""A coordinate at infinity is ``null`` in the summary, as in the native port."""

import json

from catpart.geometry import export


def test_a_nonfinite_bounding_box_is_null_and_stays_json():
    inf, nan = float("inf"), float("nan")
    box = export._json_bbox([-inf, 0.0, -1.5], [2.0, inf, nan])
    assert box == {"min": [None, 0.0, -1.5], "max": [2.0, None, None]}
    json.dumps(box, allow_nan=False)


def test_a_nonfinite_centroid_is_null():
    inf, nan = float("inf"), float("nan")
    point = export._json_point((inf, nan, 2.5))
    assert point == [None, None, 2.5]
    json.dumps(point, allow_nan=False)
