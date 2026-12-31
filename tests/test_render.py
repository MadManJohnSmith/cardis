"""Tests for the stdlib-only software rasterizer and ``cardis render`` CLI.

Covers:
- Single-file rendering with schema-versioned ``render-summary-v1`` JSON output
  and deterministic PNG bytes;
- Transparent background (``--no-background`` -> alpha == 0 on empty pixels)
  and background presets (``dark``, ``light``, ``white``, 6-digit hex);
- All seven CATIA camera presets (``iso``, ``front``, ``back``, ``top``,
  ``bottom``, ``left``, ``right``) plus custom ``--camera-direction`` / ``--up``
  without clipping the model;
- Perspective and orthographic projections;
- Resolution validation (default 1280x720, capped at 4096x4096);
- Vertices-only fallback (projected points) and empty-mesh fallback
  (background-only PNG + ``empty-mesh`` warning);
- Classified error handling (``unreadable-file``, ``missing-geometry-store``,
  ``output-is-input``) leaving no partial PNG files;
- Batch directory rendering with ``--output-dir``, ``-r``, and ``-j`` parallel
  workers, partial-failure continuation, and classified stderr JSON lines.
"""

from __future__ import annotations

import json
import struct
import tomllib
import zlib
from pathlib import Path

import pytest

from catpart._cli_contract import ERROR_SAME_PATH, ERROR_UNREADABLE, package_version
from catpart.cli import main as cardis_main
from catpart.cli import main_render
from catpart.render import (
    PNG_SIGNATURE,
    VIEW_NAMES,
    CameraBasis,
    parse_background,
    parse_resolution,
    parse_vec3,
    rasterize_mesh,
    render_mesh_to_png,
    resolve_camera_vectors,
)
from catpart.schema import load_schema
from catpart.schema.validate import validate
from fixtures_gen import build_fixture

ROOT = Path(__file__).resolve().parents[1]


# --- stdlib-only PNG decoder for test assertions ---------------------------


def decode_rgba_png(raw: bytes) -> tuple[int, int, bytes]:
    """Decode and validate an 8-bit RGBA PNG, returning ``(width, height, rgba)``."""
    assert raw[:8] == PNG_SIGNATURE
    pos = 8
    width = height = 0
    idat_parts: list[bytes] = []
    saw_ihdr = False
    saw_iend = False

    while pos < len(raw):
        assert pos + 8 <= len(raw)
        length, chunk_type = struct.unpack(">I4s", raw[pos : pos + 8])
        pos += 8
        assert pos + length + 4 <= len(raw)
        payload = raw[pos : pos + length]
        pos += length
        (stored_crc,) = struct.unpack(">I", raw[pos : pos + 4])
        pos += 4
        calc_crc = zlib.crc32(payload, zlib.crc32(chunk_type)) & 0xFFFFFFFF
        assert stored_crc == calc_crc, f"CRC mismatch on chunk {chunk_type!r}"

        if chunk_type == b"IHDR":
            assert not saw_ihdr
            saw_ihdr = True
            width, height, bit_depth, color_type, comp, flt, interlace = struct.unpack(
                ">IIBBBBB", payload
            )
            assert bit_depth == 8
            assert color_type == 6  # RGBA
            assert comp == 0 and flt == 0 and interlace == 0
        elif chunk_type == b"IDAT":
            idat_parts.append(payload)
        elif chunk_type == b"IEND":
            assert length == 0
            saw_iend = True
            break

    assert saw_ihdr and saw_iend
    assert pos == len(raw)
    decompressed = zlib.decompress(b"".join(idat_parts))
    stride = width * 4 + 1
    assert len(decompressed) == stride * height
    rgba = bytearray(width * height * 4)
    row_bytes = width * 4
    for y in range(height):
        assert decompressed[y * stride] == 0  # filter type None
        rgba[y * row_bytes : (y + 1) * row_bytes] = decompressed[
            y * stride + 1 : (y + 1) * stride
        ]
    return width, height, bytes(rgba)


def pixel_at(rgba: bytes, width: int, x: int, y: int) -> tuple[int, int, int, int]:
    off = (y * width + x) * 4
    return (rgba[off], rgba[off + 1], rgba[off + 2], rgba[off + 3])


def count_non_bg(rgba: bytes, bg: tuple[int, int, int, int]) -> int:
    br, bg_g, bb, ba = bg
    count = 0
    for i in range(0, len(rgba), 4):
        if (
            rgba[i] != br
            or rgba[i + 1] != bg_g
            or rgba[i + 2] != bb
            or rgba[i + 3] != ba
        ):
            count += 1
    return count


def border_is_pure_bg(
    rgba: bytes, width: int, height: int, bg: tuple[int, int, int, int]
) -> bool:
    for x in range(width):
        if pixel_at(rgba, width, x, 0) != bg:
            return False
        if pixel_at(rgba, width, x, height - 1) != bg:
            return False
    for y in range(height):
        if pixel_at(rgba, width, 0, y) != bg:
            return False
        if pixel_at(rgba, width, width - 1, y) != bg:
            return False
    return True


# --- CLI registration & metadata -------------------------------------------


def test_pyproject_registers_cardis_render_with_zero_dependencies() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = pyproject["project"]
    assert project["scripts"]["cardis-render"] == "catpart.cli:main_render"
    assert project["scripts"]["catpart-render"] == "catpart.cli:main_render"
    assert not project.get("dependencies")


def test_cardis_help_and_version_include_render(capsys) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["--help"])
    assert excinfo.value.code == 0
    assert "render" in capsys.readouterr().out

    with pytest.raises(SystemExit) as excinfo:
        cardis_main(["render", "--version"])
    assert excinfo.value.code == 0
    assert capsys.readouterr().out.strip() == f"cardis render {package_version()}"


# --- argument parsing helpers ----------------------------------------------


def test_resolution_background_and_vec3_parsing() -> None:
    assert parse_resolution("1280x720") == (1280, 720)
    assert parse_resolution("640X480") == (640, 480)
    assert parse_resolution("4096x4096") == (4096, 4096)
    for bad in ("0x100", "100x0", "4097x720", "1280x4097", "1280", "axb"):
        with pytest.raises(ValueError):
            parse_resolution(bad)

    assert parse_background("dark") == ("#111214", (17, 18, 20, 255))
    assert parse_background("light") == ("#f2efe8", (242, 239, 232, 255))
    assert parse_background("white") == ("#ffffff", (255, 255, 255, 255))
    assert parse_background("#1A2b3C") == ("#1a2b3c", (26, 43, 60, 255))
    assert parse_background("dark", transparent=True) == (None, (0, 0, 0, 0))
    with pytest.raises(ValueError):
        parse_background("not-a-color")

    assert parse_vec3("1, 2, -3") == (1.0, 2.0, -3.0)
    for bad_vec in ("0,0,0", "1,2", "1,2,a", "nan,0,1"):
        with pytest.raises(ValueError):
            parse_vec3(bad_vec)


# --- single-file render, schema, determinism, backgrounds ------------------


def test_single_file_render_schema_and_determinism(tmp_path: Path, capsys) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out1 = tmp_path / "out1.png"
    out2 = tmp_path / "out2.png"
    schema = load_schema("render-summary-v1")

    code1 = cardis_main(
        ["render", str(part), "-o", str(out1), "--resolution", "320x240"]
    )
    assert code1 == 0
    summary1 = json.loads(capsys.readouterr().out)
    validate(summary1, schema)
    assert summary1["schema_version"] == 1
    assert summary1["schema"] == "render-summary-v1"
    assert summary1["width"] == 320
    assert summary1["height"] == 240
    assert summary1["view"] == "iso"
    assert summary1["projection"] == "perspective"
    assert summary1["background"] == "#111214"
    assert summary1["transparent"] is False
    assert summary1["render_mode"] == "triangles"
    assert summary1["vertex_count"] == 8
    assert summary1["triangle_count"] == 12

    code2 = cardis_main(
        ["render", str(part), "-o", str(out2), "--resolution", "320x240"]
    )
    assert code2 == 0
    summary2 = json.loads(capsys.readouterr().out)
    assert summary1 == summary2

    raw1 = out1.read_bytes()
    raw2 = out2.read_bytes()
    assert raw1 == raw2, "render output must be deterministic"

    w, h, rgba = decode_rgba_png(raw1)
    assert (w, h) == (320, 240)
    bg = (17, 18, 20, 255)
    assert border_is_pure_bg(rgba, w, h, bg)
    assert count_non_bg(rgba, bg) > 5000


def test_transparent_no_background_alpha_zero(tmp_path: Path, capsys) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "transparent.png"

    code = main_render(
        [str(part), "-o", str(out), "--resolution", "240x180", "--no-background"]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    validate(summary, load_schema("render-summary-v1"))
    assert summary["transparent"] is True
    assert summary["background"] is None

    w, h, rgba = decode_rgba_png(out.read_bytes())
    assert (w, h) == (240, 180)
    # Corners are empty background -> alpha == 0
    assert pixel_at(rgba, w, 0, 0) == (0, 0, 0, 0)
    assert pixel_at(rgba, w, w - 1, h - 1) == (0, 0, 0, 0)
    assert border_is_pure_bg(rgba, w, h, (0, 0, 0, 0))
    # Center has opaque geometry -> alpha == 255
    center_px = pixel_at(rgba, w, w // 2, h // 2)
    assert center_px[3] == 255


@pytest.mark.parametrize(
    ("bg_flag", "expected_hex", "expected_rgba"),
    [
        ("dark", "#111214", (17, 18, 20, 255)),
        ("light", "#f2efe8", (242, 239, 232, 255)),
        ("white", "#ffffff", (255, 255, 255, 255)),
        ("#224466", "#224466", (0x22, 0x44, 0x66, 255)),
    ],
)
def test_background_presets_and_hex(
    tmp_path: Path,
    capsys,
    bg_flag: str,
    expected_hex: str,
    expected_rgba: tuple[int, int, int, int],
) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / f"bg_{bg_flag.lstrip('#')}.png"

    code = main_render(
        [str(part), "-o", str(out), "--resolution", "160x120", "--background", bg_flag]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["background"] == expected_hex
    w, h, rgba = decode_rgba_png(out.read_bytes())
    assert pixel_at(rgba, w, 0, 0) == expected_rgba


# --- camera presets, custom vectors, and projection modes ------------------


def test_all_seven_catia_views_and_custom_camera_no_clipping(
    tmp_path: Path, capsys
) -> None:
    # Use an asymmetric box (20x100x60 from the standard fixture) so different
    # views produce distinct silhouettes and shading.
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    bg = (17, 18, 20, 255)
    rendered_buffers: dict[str, bytes] = {}

    for view in VIEW_NAMES:
        out = tmp_path / f"view_{view}.png"
        code = main_render(
            [str(part), "-o", str(out), "--resolution", "200x150", "--view", view]
        )
        assert code == 0
        summary = json.loads(capsys.readouterr().out)
        assert summary["view"] == view
        w, h, rgba = decode_rgba_png(out.read_bytes())
        assert border_is_pure_bg(rgba, w, h, bg), f"view {view} clipped the model"
        assert count_non_bg(rgba, bg) > 1000
        rendered_buffers[view] = rgba

    # Isometric vs front vs top vs right must all produce distinct images.
    assert rendered_buffers["iso"] != rendered_buffers["front"]
    assert rendered_buffers["front"] != rendered_buffers["top"]
    assert rendered_buffers["top"] != rendered_buffers["right"]
    assert rendered_buffers["front"] != rendered_buffers["right"]

    # Custom --camera-direction and --up
    custom_out = tmp_path / "custom.png"
    code = main_render(
        [
            str(part),
            "-o",
            str(custom_out),
            "--resolution",
            "200x150",
            "--camera-direction=2,1,0.5",
            "--up=0,0,1",
        ]
    )
    assert code == 0
    custom_summary = json.loads(capsys.readouterr().out)
    assert custom_summary["view"] is None
    w, h, custom_rgba = decode_rgba_png(custom_out.read_bytes())
    assert border_is_pure_bg(custom_rgba, w, h, bg)
    assert count_non_bg(custom_rgba, bg) > 1000
    assert custom_rgba != rendered_buffers["iso"]


def test_perspective_vs_ortho_projection(tmp_path: Path, capsys) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    persp_out = tmp_path / "persp.png"
    ortho_out = tmp_path / "ortho.png"
    bg = (17, 18, 20, 255)

    assert (
        main_render(
            [
                str(part),
                "-o",
                str(persp_out),
                "--resolution",
                "240x180",
                "--view",
                "iso",
                "--projection",
                "perspective",
            ]
        )
        == 0
    )
    persp_summary = json.loads(capsys.readouterr().out)
    assert persp_summary["projection"] == "perspective"

    assert (
        main_render(
            [
                str(part),
                "-o",
                str(ortho_out),
                "--resolution",
                "240x180",
                "--view",
                "iso",
                "--projection",
                "ortho",
            ]
        )
        == 0
    )
    ortho_summary = json.loads(capsys.readouterr().out)
    assert ortho_summary["projection"] == "ortho"

    w, h, p_rgba = decode_rgba_png(persp_out.read_bytes())
    _, _, o_rgba = decode_rgba_png(ortho_out.read_bytes())
    assert border_is_pure_bg(p_rgba, w, h, bg)
    assert border_is_pure_bg(o_rgba, w, h, bg)
    assert count_non_bg(p_rgba, bg) > 2000
    assert count_non_bg(o_rgba, bg) > 2000
    assert p_rgba != o_rgba


# --- vertices-only and empty mesh fallbacks --------------------------------


def test_vertices_only_fallback_plots_points(tmp_path: Path, capsys) -> None:
    part = tmp_path / "pts.CATPart"
    part.write_bytes(
        build_fixture("part", seed=1, variant="geometry-composite-law-e0b-unpinnable")
    )
    out = tmp_path / "pts.png"

    code = main_render([str(part), "-o", str(out), "--resolution", "200x150"])
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    validate(summary, load_schema("render-summary-v1"))
    assert summary["render_mode"] == "points"
    assert summary["vertex_count"] > 0
    assert summary["triangle_count"] == 0

    w, h, rgba = decode_rgba_png(out.read_bytes())
    bg = (17, 18, 20, 255)
    assert count_non_bg(rgba, bg) >= summary["vertex_count"]


def test_empty_mesh_fallback_writes_background_png_with_warning(
    tmp_path: Path, capsys
) -> None:
    part = tmp_path / "empty_mesh.CATPart"
    part.write_bytes(build_fixture("part", seed=1, variant="geometry-no-surface-points"))
    out = tmp_path / "empty.png"

    code = main_render(
        [str(part), "-o", str(out), "--resolution", "160x120", "--no-background"]
    )
    assert code == 0
    summary = json.loads(capsys.readouterr().out)
    validate(summary, load_schema("render-summary-v1"))
    assert summary["render_mode"] == "empty"
    assert summary["vertex_count"] == 0
    assert summary["triangle_count"] == 0
    assert summary["bounding_box"] is None
    warning_classes = {w["class"] for w in summary["warnings"]}
    assert "empty-mesh" in warning_classes

    w, h, rgba = decode_rgba_png(out.read_bytes())
    assert (w, h) == (160, 120)
    assert count_non_bg(rgba, (0, 0, 0, 0)) == 0

    # Also test direct API empty mesh call
    out_api = tmp_path / "empty_api.png"
    api_summary = render_mesh_to_png([], [], out_api, width=64, height=64)
    assert api_summary["render_mode"] == "empty"
    assert any(w["class"] == "empty-mesh" for w in api_summary["warnings"])


# --- error handling, same-path guard, usage errors -------------------------


@pytest.mark.parametrize(
    ("name", "payload"),
    [
        ("empty.CATPart", b""),
        ("short.CATPart", b"V5_CFV2\x00short"),
        ("plain.txt", b"Definitely not a CATIA V5 container file at all!\n"),
    ],
)
def test_render_rejects_invalid_inputs_without_partial_png(
    tmp_path: Path, capsys, name: str, payload: bytes
) -> None:
    src = tmp_path / name
    src.write_bytes(payload)
    out = tmp_path / "out.png"

    code = main_render([str(src), "-o", str(out), "--resolution", "160x120"])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert not out.exists()
    err = json.loads(captured.err)
    assert err["error_class"] == "missing-geometry-store"
    assert err["detail"]


def test_render_rejects_missing_file_and_same_path_overwrite(
    tmp_path: Path, capsys, monkeypatch
) -> None:
    missing = tmp_path / "missing.CATPart"
    code = main_render([str(missing), "-o", str(tmp_path / "out.png")])
    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.err)["error_class"] == ERROR_UNREADABLE

    src = tmp_path / "box.CATPart"
    original = build_fixture("part", seed=3, variant="geometry")
    src.write_bytes(original)

    # Direct same path
    code = main_render([str(src), "-o", str(src)])
    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.err)["error_class"] == ERROR_SAME_PATH
    assert src.read_bytes() == original

    # Symlink same path
    link = tmp_path / "alias.png"
    link.symlink_to(src)
    code = main_render([str(src), "-o", str(link)])
    captured = capsys.readouterr()
    assert code == 1
    assert json.loads(captured.err)["error_class"] == ERROR_SAME_PATH
    assert src.read_bytes() == original

    # Collinear camera-direction and up -> exit 2
    with pytest.raises(SystemExit) as excinfo:
        main_render(
            [str(src), "--camera-direction=0,0,1", "--up=0,0,1"]
        )
    assert excinfo.value.code == 2


# --- batch directory rendering with -r and -j ------------------------------


def test_batch_render_recursive_parallel_and_partial_failure(
    tmp_path: Path, capsys
) -> None:
    in_dir = tmp_path / "parts"
    sub_dir = in_dir / "nested"
    sub_dir.mkdir(parents=True)

    p1 = in_dir / "a.CATPart"
    p2 = sub_dir / "b.CATPart"
    bad = sub_dir / "broken.CATPart"
    p1.write_bytes(build_fixture("part", seed=1, variant="geometry"))
    p2.write_bytes(build_fixture("part", seed=2, variant="geometry"))
    bad.write_bytes(b"not a valid catpart payload at all" * 4)

    out_dir = tmp_path / "thumbs"
    code = cardis_main(
        [
            "render",
            str(in_dir),
            "--output-dir",
            str(out_dir),
            "--recursive",
            "--jobs",
            "2",
            "--resolution",
            "160x120",
        ]
    )
    captured = capsys.readouterr()
    assert code == 1

    records = json.loads(captured.out)
    assert isinstance(records, list)
    assert len(records) == 2
    schema = load_schema("render-summary-v1")
    for rec in records:
        validate(rec, schema)
        assert Path(rec["output_path"]).is_file()

    assert (out_dir / "a.png").is_file()
    assert (out_dir / "nested" / "b.png").is_file()
    assert not (out_dir / "nested" / "broken.png").exists()

    err_lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(err_lines) == 1
    err_obj = json.loads(err_lines[0])
    assert err_obj["path"] == str(bad)
    assert err_obj["error_class"] == "missing-geometry-store"

    # All-valid batch exits 0
    bad.unlink()
    out_dir_ok = tmp_path / "thumbs_ok"
    code_ok = cardis_main(
        [
            "render",
            str(in_dir),
            "--output-dir",
            str(out_dir_ok),
            "-r",
            "-j",
            "2",
            "--resolution",
            "160x120",
        ]
    )
    captured_ok = capsys.readouterr()
    assert code_ok == 0
    assert captured_ok.err == ""
    assert len(json.loads(captured_ok.out)) == 2


# --- review regressions ----------------------------------------------------


@pytest.mark.parametrize("jobs", [[], ["--jobs", "2"]])
def test_render_refuses_catproduct(tmp_path: Path, capsys, jobs: list[str]) -> None:
    product = tmp_path / "asm.CATProduct"
    product.write_bytes(build_fixture("part", seed=7, variant="geometry"))

    assert main_render([str(product), "--resolution", "64x48", *jobs]) == 1
    err = json.loads(capsys.readouterr().err)
    assert err["error_class"] == "unsupported-product-file"
    assert not product.with_suffix(".png").exists()


def test_render_jobs_one_is_a_single_file_run(tmp_path: Path, capsys) -> None:
    part = tmp_path / "box.CATPart"
    part.write_bytes(build_fixture("part", seed=7, variant="geometry"))
    out = tmp_path / "out.png"

    code = main_render(
        [str(part), "-o", str(out), "--jobs", "1", "--resolution", "64x48"]
    )
    assert code == 0
    assert json.loads(capsys.readouterr().out)["render_mode"] == "triangles"


def test_perspective_depth_test_follows_true_occlusion(tmp_path: Path) -> None:
    camera = CameraBasis(
        center=(0.0, 0.0, 0.0),
        direction=(0.0, 0.0, 1.0),
        right=(1.0, 0.0, 0.0),
        up=(0.0, 1.0, 0.0),
        projection="perspective",
        distance=10.0,
        tan_half_fovy=1.0,
        tan_half_fovx=1.0,
        ortho_half_w=1.0,
        ortho_half_h=1.0,
    )
    # At the image centre the slanted triangle is 3.9 units away and the wall
    # 10 units; interpolating depth linearly on screen would put it at 51.
    slanted = [(-1.6, -1.6, 8.0), (-1.6, 1.6, 8.0), (80.0, 0.0, -90.0)]
    wall = [(-20.0, -20.0, 0.0), (20.0, -20.0, 0.0), (0.0, 20.0, 0.0)]
    bg = (0, 0, 0, 0)
    alone, _ = rasterize_mesh(slanted, [(0, 1, 2)], camera, 65, 65, bg)
    both, _ = rasterize_mesh(
        slanted + wall, [(0, 1, 2), (3, 4, 5)], camera, 65, 65, bg
    )
    assert pixel_at(both, 65, 32, 32) == pixel_at(alone, 65, 32, 32)


_CUBE = [(x, y, z) for x in (0.0, 1.0) for y in (0.0, 1.0) for z in (0.0, 1.0)]
_CUBE_FACES = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1)]


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_vertices_are_dropped_with_a_warning(
    tmp_path: Path, bad: float
) -> None:
    out = tmp_path / "bad.png"
    clean = tmp_path / "clean.png"
    render_mesh_to_png(_CUBE, _CUBE_FACES, clean, width=64, height=48)
    summary = render_mesh_to_png(
        [*_CUBE, (bad, 0.0, 0.0)],
        [*_CUBE_FACES, (0, 1, 8)],
        out,
        width=64,
        height=48,
    )
    validate(summary, load_schema("render-summary-v1"))
    json.dumps(summary, allow_nan=False)
    assert [w["class"] for w in summary["warnings"]] == ["non-finite-vertex"]
    assert summary["vertex_count"] == 8
    assert out.read_bytes() == clean.read_bytes()


@pytest.mark.parametrize(
    ("scale", "offset"),
    [(1e-12, 0.0), (1e160, 0.0), (1e308, 0.0), (1e300, 1e308)],
)
def test_extreme_coordinates_render_like_the_unit_cube(
    tmp_path: Path, scale: float, offset: float
) -> None:
    unit = tmp_path / "unit.png"
    extreme = tmp_path / "extreme.png"
    render_mesh_to_png(_CUBE, _CUBE_FACES, unit, width=64, height=48)
    moved = [(offset + x * scale, y * scale, z * scale) for x, y, z in _CUBE]
    render_mesh_to_png(moved, _CUBE_FACES, extreme, width=64, height=48)

    _, _, a = decode_rgba_png(unit.read_bytes())
    _, _, b = decode_rgba_png(extreme.read_bytes())
    differing = sum(a[i : i + 4] != b[i : i + 4] for i in range(0, len(a), 4))
    assert count_non_bg(b, (17, 18, 20, 255)) > 200
    assert differing < 40


def test_huge_camera_direction_is_accepted() -> None:
    _, direction, _ = resolve_camera_vectors(camera_direction=(1e308, 1e308, 0.0))
    assert direction == pytest.approx((0.5**0.5, 0.5**0.5, 0.0))
