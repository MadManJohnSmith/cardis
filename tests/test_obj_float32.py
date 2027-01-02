"""OBJ coordinates read back as the float32 values that PLY, STL and GLB store."""

import io
import struct

from catpart.export import write_ascii_obj


def _f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def test_obj_coordinates_match_the_binary_formats():
    # 9 digits of this double read back one float32 step above float32(double).
    vertex = (6.5110859794706535, 15.980247963160132, 1.88284271247462)
    out = io.BytesIO()
    write_ascii_obj(out, [vertex], [])
    line = out.getvalue().decode("ascii").splitlines()[-1]
    assert [_f32(float(x)) for x in line.split()[1:]] == [_f32(x) for x in vertex]
