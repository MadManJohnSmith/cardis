"""``catpart.edit`` and the typed-real slots of ``catpart.patch``."""

from __future__ import annotations

import json

import pytest
from test_typed_values import DOUBLE, INT, MAGNITUDE, Stream, integer, real

from catpart import edit, patch
from catpart.parametric import scan_typed_values
from fixtures_gen import build_catpart


def _part() -> bytes:
    stream = Stream()
    stream.add("Part1", "MechanicalPart")
    stream.add("Pad", "Pad", number=1, owner=1)
    stream.literal("Height", "LENGTH", MAGNITUDE, real(15.0), owner=2)
    stream.literal("Ratio", "Real", DOUBLE, real(1.0))
    stream.literal("Count", "Integer", INT, integer(3))
    return build_catpart(payload=stream.build())


def _typed(data: bytes):
    return [
        s for s in patch.list_editable_slots(data, typed=True)
        if s.kind == patch.KIND_TYPED_REAL
    ]


def test_only_full_width_reals_are_slots_and_carry_their_owners():
    (slot,) = _typed(_part())
    assert slot.name == "Part1 > Pad.1 > Height"
    assert slot.current_value == 15.0
    assert (slot.stored_type, slot.is_set) == ("LENGTH", True)
    assert slot.to_dict()["stored_type"] == "LENGTH"
    assert not [
        s for s in patch.list_editable_slots(_part()) if s.kind == patch.KIND_TYPED_REAL
    ]


def test_edit_changes_that_value_and_nothing_else():
    data = _part()
    (slot,) = _typed(data)
    result = patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, 22.5)])
    assert len(result.data) == len(data)
    before = scan_typed_values(data).values
    after = scan_typed_values(result.data).values
    assert [(a.name, b.value) for a, b in zip(before, after) if a != b] == [("Height", 22.5)]


def test_non_finite_value_is_refused():
    data = _part()
    (slot,) = _typed(data)
    with pytest.raises(patch.PatchError):
        patch.apply_patches(data, [patch.PatchEdit(slot.slot_id, float("nan"))])


def test_command_lists_then_writes_a_new_copy(tmp_path, capsys):
    source, out = tmp_path / "p.CATPart", tmp_path / "q.CATPart"
    source.write_bytes(_part())
    assert edit.main([str(source)]) == 0
    (slot,) = json.loads(capsys.readouterr().out)["slots"]
    args = [str(source), "--set", f"{slot['slot_id']}=8", "-o", str(out)]
    assert edit.main(args) == 0
    assert _typed(out.read_bytes())[0].current_value == 8.0
    assert source.read_bytes() == _part()
    # Neither the input nor an existing file is ever written over.
    assert edit.main(args) == 1
    assert edit.main([*args[:-1], str(source)]) == 1
    assert source.read_bytes() == _part()


def test_command_reports_a_refusal_without_writing(tmp_path, capsys):
    source, out = tmp_path / "p.CATPart", tmp_path / "q.CATPart"
    source.write_bytes(_part())
    for args in (
        [str(tmp_path / "absent.CATPart")],
        [str(source), "--set", "typed_real@0#Nothing=1", "-o", str(out)],
    ):
        assert edit.main(args) == 1
        error = json.loads(capsys.readouterr().err)
        assert error["error_class"] == "edit-refused"
        assert error["detail"]
    assert not out.exists()


@pytest.mark.parametrize("item", ["noseparator", "slot=abc", "slot="])
def test_command_rejects_a_malformed_set_as_usage(tmp_path, item):
    source, out = tmp_path / "p.CATPart", tmp_path / "q.CATPart"
    source.write_bytes(_part())
    with pytest.raises(SystemExit) as caught:
        edit.main([str(source), "--set", item, "-o", str(out)])
    assert caught.value.code == 2
    assert not out.exists()


@pytest.mark.parametrize("extra", [["--set", "a=1"], ["-o", "q.CATPart"]])
def test_command_needs_set_and_output_together(tmp_path, extra):
    with pytest.raises(SystemExit) as caught:
        edit.main([str(tmp_path / "p.CATPart"), *extra])
    assert caught.value.code == 2


@pytest.mark.parametrize("hard_links", [True, False])
def test_a_write_that_fails_leaves_no_partial_copy(
    tmp_path, capsys, monkeypatch, hard_links
):
    source, out = tmp_path / "part.CATPart", tmp_path / "out.CATPart"
    source.write_bytes(_part())
    (slot,) = _typed(_part())

    def full_disk(path, write):
        path.write_bytes(b"half")
        raise OSError(28, "No space left on device")

    if not hard_links:
        monkeypatch.setattr(edit.os, "link", _no_hard_links)
    monkeypatch.setattr(edit, "write_atomically", full_disk)
    argv = [str(source), "--set", f"{slot.slot_id}=2.0", "-o", str(out)]
    assert edit.main(argv) == 1
    assert "edit-refused" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == [source]


def _no_hard_links(src, dst):
    raise OSError(95, "Operation not supported")


@pytest.mark.parametrize("hard_links", [True, False])
def test_the_copy_is_complete_and_leaves_nothing_else(
    tmp_path, monkeypatch, hard_links
):
    source, out = tmp_path / "part.CATPart", tmp_path / "out.CATPart"
    source.write_bytes(_part())
    (slot,) = _typed(_part())
    if not hard_links:
        monkeypatch.setattr(edit.os, "link", _no_hard_links)
    assert edit.main([str(source), "--set", f"{slot.slot_id}=2.0", "-o", str(out)]) == 0
    assert out.stat().st_size == source.stat().st_size
    assert sorted(tmp_path.iterdir()) == [out, source]


def test_a_file_that_appears_during_the_write_is_not_overwritten(
    tmp_path, capsys, monkeypatch
):
    source, out = tmp_path / "part.CATPart", tmp_path / "out.CATPart"
    source.write_bytes(_part())
    (slot,) = _typed(_part())
    real_write = edit.write_atomically

    def write_while_someone_else_creates_out(path, write):
        real_write(path, write)
        out.write_bytes(b"theirs")

    monkeypatch.setattr(edit, "write_atomically", write_while_someone_else_creates_out)
    argv = [str(source), "--set", f"{slot.slot_id}=2.0", "-o", str(out)]
    assert edit.main(argv) == 1
    assert out.read_bytes() == b"theirs"
    assert sorted(tmp_path.iterdir()) == [out, source]
