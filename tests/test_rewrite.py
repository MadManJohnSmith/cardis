"""Round-trip writer v0 (N-520, #889): ``catpart.rewrite`` / ``catpart-rewrite``.

The fixture is assembled from the documented structures only (the corpus
never reaches CI): header.md 1.1, a container-name table (container-table.md
3.1), two CATStorageProperty blocks (payload-blocks.md 5.1) the second of
which carries an ``OSMX`` stream boundary, the writer registration block and
trailer (trailer.md 4.1-4.2) and a tail catalog whose entries name the body
regions (tail-catalog.md 2.2-2.3).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fixtures_gen import (
    KIND_RECORDS,
    build_catpart,
    container_record,
    extent_catalog,
    registration_block,
    storage_property_block,
)
from catpart import containers, header, rewrite, tail_catalog, trailer
from catpart.cli import main_rewrite

CB0001 = b"CATIA_V5 CB0001\x00"
FILL = b"\x11"


def _name_field(text: str) -> bytes:
    raw = text.encode("utf-16-le") + b"\x00\x00"
    return len(raw).to_bytes(2, "little") + raw


def _entry(seq: int, x: int, y: int, name: str) -> bytes:
    hdr84 = bytearray(84)
    hdr84[2] = 0x6A
    hdr84[6:8] = seq.to_bytes(2, "little")
    hdr84[8:12] = (2).to_bytes(4, "little")
    hdr84[12] = 2
    hdr84[13:17] = y.to_bytes(4, "big")
    hdr84[48] = 0x12
    xrec = b"\x01" + x.to_bytes(4, "big") + y.to_bytes(4, "big") + y.to_bytes(4, "big")
    fil87 = bytearray(87)
    fil87[64] = 0x12
    return bytes(hdr84) + xrec + bytes(fil87) + _name_field(name)


def build_document(
    drop: tuple[str, ...] = (), break_entry: str | None = None, stream: bytes = b""
) -> bytes:
    """A CATIA V5-shaped document whose tail catalog tiles [64, dword8).

    ``drop`` leaves the named catalog entries out; ``break_entry`` clears
    that entry's xrec flag so the primary walk stops there. ``stream`` is
    appended to the stream territory after ``OSMX``.
    """
    head = b"V5_CFV2\x00" + bytes(8) + b"\xff" * 8 + bytes(8) + bytes(32)
    ges = FILL * 24
    idx = FILL * 40
    block1 = storage_property_block(b"CATPrtCont") + FILL * 16
    for i, (name, parent) in enumerate(KIND_RECORDS["part"]):
        block1 += container_record(name, parent, stream_id=1 + 5 * i, index=i + 1,
                                   guid=bytes(15) + bytes([i + 1]))
    block1 += FILL * 24
    block2 = storage_property_block(b"CGMGeom") + FILL * 32 + b"OSMX" + FILL * 64 + stream
    reg = registration_block() + FILL * 8
    body = head + ges + idx + block1 + block2 + reg
    d8 = len(body)
    p1 = 64 + len(ges) + len(idx)
    p2 = p1 + len(block1)
    b_reg = p2 + len(block2)
    regions = [
        ("GesToler", 64, len(ges)),
        ("Indexe", 88, len(idx)),
        ("CATStorageProperty", p1, len(block1)),
        ("Cont_0_1ae0_6991af79_dba", p2, len(block2)),
    ]
    entries = b""
    seq = 2
    for name, x, y in regions:
        if name in drop:
            continue
        entry = bytearray(_entry(seq, x, y, name))
        if name == break_entry:
            entry[84] = 0x00
        entries += bytes(entry)
        seq += 1
    entry0 = bytearray(86 + 87)
    entry0[0:4] = (86).to_bytes(4, "big")
    entry0[4:8] = (1).to_bytes(4, "big")
    entry0[len(entry0) - 72] = 0x01
    entry0[len(entry0) - 71 : len(entry0) - 67] = (94).to_bytes(4, "big")
    tail_header = (
        bytes([0x4E]) + (1000).to_bytes(2, "big") + (64).to_bytes(2, "big")
        + (12).to_bytes(2, "big") + bytes(13)
    )
    tail = CB0001 + tail_header + bytes(28) + bytes(entry0) + _name_field(".0e01a0000acb")
    tail += entries + b"\x00\x00\x6a" + bytes(78)
    c = d8 - b_reg
    d12 = len(tail) + 36
    tail += b"".join(v.to_bytes(4, "big") for v in (1, b_reg, c, c, 0, 0, d12)) + trailer.MARKER
    data = body + tail
    return data[:8] + d8.to_bytes(4, "big") + d12.to_bytes(4, "big") + data[16:]


@pytest.fixture()
def document(tmp_path: Path) -> Path:
    path = tmp_path / "doc.CATPart"
    path.write_bytes(build_document())
    return path


def test_round_trip_is_byte_identical(document: Path, tmp_path: Path) -> None:
    out = tmp_path / "out.CATPart"
    summary = rewrite.rewrite_file(document, out)
    assert out.read_bytes() == document.read_bytes()
    assert summary["identical"] is True
    assert summary["uncovered_bytes"] == 0
    assert summary["catalog"] == {"walk_complete": True, "entries_primary": 4, "entries_resync": 0}
    kinds = set(summary["bytes_by_kind"])
    assert {"header", "container_record", "registration_block", "trailer"} <= kinds
    assert {"header_reserved", "header_area", "container_record_f7"} <= kinds
    assert {"catalog_region", "storage_block", "tail_catalog"} <= kinds


def test_plan_is_an_exact_partition_and_payloads_match(document: Path) -> None:
    data = document.read_bytes()
    plan = rewrite.plan_rewrite(data)
    assert plan.covered
    position = 0
    for span in plan.spans:
        assert span.start == position and span.end > span.start
        assert span.page.startswith("docs/format/")
        if span.mode == rewrite.MODE_RESERIALISED:
            assert span.payload == data[span.start : span.end]
        else:
            assert span.payload is None
        position = span.end
    assert position == len(data)
    assert rewrite.first_difference(plan, data) is None


def test_serialisers_invert_the_parsers() -> None:
    for data in (build_catpart(), build_catpart(dual_region=True)):
        info = header.parse_header(data[:32])
        assert rewrite.serialise_header(info) == data[:24]
        tail = trailer.parse_trailer(data)
        assert rewrite.serialise_trailer(tail) == data[-36:]
        at = tail.registration_offset
        assert rewrite.serialise_registration(tail.registration) == data[at : at + 41]
    record_bytes = container_record("CATPrtCont", "CATFeatCont", stream_id=7, guid=bytes(range(16)))
    record, end = containers._parse_record(record_bytes, 0)  # noqa: SLF001
    head, rest = rewrite.record_layout(record)
    assert head + record_bytes[24:28] + rest == record_bytes[:end]


def test_missing_catalog_region_is_a_tail_catalog_gap(tmp_path: Path) -> None:
    source = tmp_path / "doc.CATPart"
    source.write_bytes(build_document(drop=("GesToler",)))
    out = tmp_path / "out.CATPart"
    with pytest.raises(rewrite.RewriteError) as caught:
        rewrite.rewrite_file(source, out)
    assert caught.value.error_class == rewrite.ERROR_UNCOVERED
    assert caught.value.structure == rewrite.STRUCT_TAIL
    assert caught.value.summary["uncovered_by_structure"] == {rewrite.STRUCT_TAIL: 24}
    assert not out.exists()


def test_unnamed_stream_territory_is_a_geometry_stream_gap(tmp_path: Path) -> None:
    data = build_document(drop=("Cont_0_1ae0_6991af79_dba",))
    plan = rewrite.plan_rewrite(data)
    osmx = data.find(b"OSMX")
    assert [(g.start, g.structure) for g in plan.gaps] == [(osmx, rewrite.STRUCT_GEOMETRY)]
    assert plan.gaps[0].end == data.find(registration_block())


def test_broken_walk_resyncs_with_candidate_entries() -> None:
    data = build_document(break_entry="Indexe")
    d8 = int.from_bytes(data[8:12], "big")
    entries, complete = rewrite.walk_catalog(data[d8:])
    assert not complete
    assert [(e.name, e.resync) for e in entries] == [
        ("GesToler", False),
        ("CATStorageProperty", True),
        ("Cont_0_1ae0_6991af79_dba", True),
    ]
    primary, _ = rewrite.walk_catalog(data[d8:], resync=False)
    assert [e.name for e in primary] == ["GesToler"]
    assert rewrite.plan_rewrite(data).gaps[0].structure == rewrite.STRUCT_TAIL


def _embedded_outer(stream: bytes) -> tuple[bytes, int]:
    """An outer document whose only unnamed bytes are its stream territory."""
    data = build_document(drop=("Cont_0_1ae0_6991af79_dba",), stream=stream)
    return data, data.find(b"OSMX") + 4 + 64


def test_nested_document_catalog_and_regions_are_claimed_from_its_header() -> None:
    inner = build_document()
    data, at = _embedded_outer(inner)
    start = at + int.from_bytes(inner[8:12], "big")
    (found,) = tail_catalog.find_embedded_catalogs(data, int.from_bytes(data[8:12], "big"))
    assert (found.start, found.end, found.base, found.nested) == (start, at + len(inner), at, True)
    plan = rewrite.plan_rewrite(data)
    named = [s for s in plan.spans if s.kind == "embedded_catalog_region"]
    assert named and {s.claim for s in named} == {"TL-emb-nested"}
    assert min(s.start for s in named) == at + 64
    # OSMX, the filler and the nested 64-byte header are all that stays unnamed.
    assert [(g.start, g.end) for g in plan.gaps] == [(data.find(b"OSMX"), at + 64)]


def test_bare_embedded_catalog_and_zero_run_are_claimed(tmp_path: Path) -> None:
    inner = build_document()
    catalog = inner[int.from_bytes(inner[8:12], "big") :]
    data, at = _embedded_outer(catalog + bytes(100))
    plan = rewrite.plan_rewrite(data)
    spans = {s.kind: s for s in plan.spans if s.kind.startswith("embedded_catalog")}
    assert (spans["embedded_catalog"].start, spans["embedded_catalog"].end) == (at, at + len(catalog))
    assert spans["embedded_catalog_padding"].length == 100
    assert spans["embedded_catalog_padding"].confidence == rewrite.CONFIDENCE_CANDIDATE
    assert spans["embedded_catalog_region"].claim == "TL-emb-before"
    assert spans["embedded_catalog_region"].confidence == rewrite.CONFIDENCE_CANDIDATE


def _extent_document(catalog: bytes, body: int, *, previous: tuple[int, int] | None = None) -> bytes:
    """Header + ``body`` filler bytes + ``catalog``; ``previous`` fills dword16/20."""
    head = b"V5_CFV2\x00" + (64 + body).to_bytes(4, "big") + len(catalog).to_bytes(4, "big")
    head += b"\xff" * 8 if previous is None else b"".join(v.to_bytes(4, "big") for v in previous)
    return head.ljust(64, b"\x00") + FILL * body + catalog


def test_split_stream_and_free_extents_cover_the_body(tmp_path: Path) -> None:
    streams = [("Data", [(200, 60), (64, 100)]), ("Format", [(260, 40)])]
    source = tmp_path / "doc.CATPart"
    source.write_bytes(_extent_document(extent_catalog([(164, 36)], streams, padding=9), 236))
    out = tmp_path / "out.CATPart"
    assert rewrite.rewrite_file(source, out)["identical"] is True
    plan = rewrite.plan_rewrite(source.read_bytes())
    found = [(s.start, s.end, s.kind, s.label) for s in plan.spans if 64 <= s.start < 300]
    assert found == [
        (64, 164, "catalog_region", "Data"),
        (164, 200, "free_extent", None),
        (200, 260, "catalog_region", "Data"),
        (260, 300, "catalog_region", "Format"),
    ]


def test_bytes_that_no_extent_lists_stay_a_gap() -> None:
    catalog = extent_catalog([(164, 35)], [("Data", [(200, 100), (64, 100)])])
    plan = rewrite.plan_rewrite(_extent_document(catalog, 236))
    assert [(g.start, g.end) for g in plan.gaps] == [(199, 200)]


def test_previous_catalog_and_its_streams_are_claimed_on_the_dual_generation() -> None:
    previous = extent_catalog([], [("Format", [(64, 30)])], padding=20)
    at = 94
    body = 30 + len(previous)
    catalog = extent_catalog([], [("Data", [(70, 24)])])
    data = bytearray(_extent_document(catalog, body, previous=(at, len(previous))))
    data[at : at + len(previous)] = previous
    plan = rewrite.plan_rewrite(bytes(data))
    assert plan.covered
    kinds = {s.kind: (s.start, s.end) for s in plan.spans}
    assert kinds["previous_catalog_region"] == (64, 70)
    assert kinds["catalog_region"] == (70, 94)
    # The catalog's own bytes are also a self-delimiting embedded catalog.
    assert kinds["embedded_catalog"][0] == at and kinds["previous_catalog"][1] == at + len(previous)


def test_embedded_magic_without_a_matching_trailer_is_not_claimed() -> None:
    inner = build_document()
    catalog = bytearray(inner[int.from_bytes(inner[8:12], "big") :])
    catalog[-12:-8] = (len(catalog) + 1).to_bytes(4, "big")  # G off by one
    data, _ = _embedded_outer(bytes(catalog))
    assert tail_catalog.find_embedded_catalogs(data, int.from_bytes(data[8:12], "big")) == []


def test_many_magics_and_markers_are_searched_in_one_pass() -> None:
    """A damaged body repeating both markers must not cost a search per magic."""
    data = (CB0001 + b"CB__END\x00") * 20_000
    calls = []

    class Counted(bytes):
        def find(self, *args):  # type: ignore[override]
            calls.append(args[0])
            return super().find(*args)

    assert tail_catalog.find_embedded_catalogs(Counted(data), len(data)) == []
    assert len(calls) < 3 * 20_000


def test_not_a_catia_container_is_refused(tmp_path: Path) -> None:
    source = tmp_path / "junk.CATPart"
    source.write_bytes(b"# CATIA placeholder\n" * 8)
    with pytest.raises(rewrite.RewriteError) as caught:
        rewrite.rewrite_file(source, tmp_path / "out")
    assert caught.value.error_class == rewrite.ERROR_NOT_CATIA
    assert caught.value.structure == rewrite.STRUCT_HEADER


def test_lossy_model_is_a_classified_mismatch(
    document: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = rewrite.serialise_trailer
    monkeypatch.setattr(rewrite, "serialise_trailer", lambda info: real(info)[:3] + b"\x02" + real(info)[4:])
    out = tmp_path / "out.CATPart"
    with pytest.raises(rewrite.RewriteError) as caught:
        rewrite.rewrite_file(document, out)
    assert caught.value.error_class == rewrite.ERROR_MISMATCH
    assert caught.value.structure == rewrite.STRUCT_TRAILER
    assert caught.value.summary["identical"] is False
    assert out.exists()


def test_refuses_to_write_over_its_input(document: Path) -> None:
    before = document.read_bytes()
    with pytest.raises(rewrite.RewriteError) as caught:
        rewrite.rewrite_file(document, document)
    assert caught.value.error_class == rewrite.ERROR_SAME_PATH
    assert document.read_bytes() == before


def test_cli_exit_codes(
    document: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out.CATPart"
    assert main_rewrite([str(document), "-o", str(out)]) == 0
    assert json.loads(capsys.readouterr().out)["identical"] is True

    gap = tmp_path / "gap.CATPart"
    gap.write_bytes(build_document(drop=("Indexe",)))
    assert main_rewrite([str(gap), "-o", str(tmp_path / "gap.out")]) == 1
    error = json.loads(capsys.readouterr().err)
    assert error["error_class"] == rewrite.ERROR_UNCOVERED
    assert error["structure"] == rewrite.STRUCT_TAIL

    with pytest.raises(SystemExit) as usage:
        main_rewrite([str(document)])
    assert usage.value.code == 2


def test_a_write_that_fails_leaves_no_partial_output(
    document: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def full_disk(plan, data, fh):
        fh.write(b"half")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(rewrite, "_write", full_disk)
    out = tmp_path / "out.CATPart"
    with pytest.raises(rewrite.RewriteError, match="io-error"):
        rewrite.rewrite_file(document, out)
    assert not out.exists()


@pytest.mark.parametrize("through_link", [False, True])
def test_a_failed_write_keeps_the_file_that_was_there(
    document: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, through_link: bool
) -> None:
    def full_disk(plan, data, fh):
        fh.write(b"half")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(rewrite, "_write", full_disk)
    earlier = tmp_path / "earlier.CATPart"
    earlier.write_bytes(b"earlier result")
    out = earlier
    if through_link:
        out = tmp_path / "link.CATPart"
        out.symlink_to(earlier)
    before = sorted(tmp_path.iterdir())
    with pytest.raises(rewrite.RewriteError, match="io-error"):
        rewrite.rewrite_file(document, out)
    assert earlier.read_bytes() == b"earlier result"
    assert out.is_symlink() == through_link
    assert sorted(tmp_path.iterdir()) == before


@pytest.mark.parametrize("target_exists", [False, True])
def test_a_link_named_as_output_is_written_through(
    document: Path, tmp_path: Path, target_exists: bool
) -> None:
    target, link = tmp_path / "target.CATPart", tmp_path / "link.CATPart"
    if target_exists:
        target.write_bytes(b"earlier result")
    link.symlink_to(target)
    rewrite.rewrite_file(document, link)
    assert link.is_symlink()
    assert target.read_bytes() == document.read_bytes()
