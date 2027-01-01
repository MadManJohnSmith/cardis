"""A 0-byte input is a classified ExportError, not mmap's bare ValueError (#1175)."""

import pytest

from catpart.geometry.export import ExportError, build_export, build_export_with_faces


@pytest.mark.parametrize("export", [build_export, build_export_with_faces])
def test_empty_file_is_an_export_error_and_writes_nothing(tmp_path, export) -> None:
    source = tmp_path / "empty.CATPart"
    source.write_bytes(b"")
    out = tmp_path / "out.ply"

    with pytest.raises(ExportError, match="empty file") as caught:
        export(source, out)

    assert caught.value.error_class == "missing-geometry-store"
    assert not out.exists()
