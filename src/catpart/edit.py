"""``python -m catpart.edit``: change a stored value in a copy of a part.

Without ``--set`` it lists the typed real values of the framed streams, with
the features that own them.  With ``--set SLOT=VALUE -o OUT`` it writes an
edited copy through :func:`catpart.patch.apply_patches`, which refuses any
change it cannot verify.

Each listed slot has its ``stored_type`` and ``is_set``; an unset literal
holds a stored default.  The value is written as the file stores it, with no
unit conversion.  Two slots may have the same ``name``; the byte offset in
``slot_id`` tells them apart.

The edit changes the stored literal only.  It does not update the geometry,
and no CATIA release has opened a file edited this way.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

from catpart import patch
from catpart._cli_contract import (
    InputValidationError,
    is_same_path,
    quiet_broken_pipe_json,
    validate_catia_file,
)
from catpart.export.atomic import write_atomically


def _fail(detail: str) -> int:
    print(json.dumps({"error_class": "edit-refused", "detail": detail}), file=sys.stderr)
    return 1


def _write_new(output: Path, data: bytes) -> None:
    """Create ``output`` with all of ``data``, or not at all; never overwrite."""
    staged = output.parent / f".edit.{secrets.token_hex(8)}.new"
    try:
        write_atomically(staged, lambda handle: handle.write(data))
        try:
            os.link(staged, output)
        except FileExistsError:
            raise
        except OSError:  # a file system without hard links
            with output.open("xb"):
                pass
            try:
                os.replace(staged, output)
            except OSError:
                output.unlink(missing_ok=True)
                raise
    finally:
        staged.unlink(missing_ok=True)


@quiet_broken_pipe_json
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m catpart.edit", description=__doc__.splitlines()[0]
    )
    parser.add_argument("file", type=Path)
    parser.add_argument(
        "--set", dest="edits", action="append", default=[], metavar="SLOT=VALUE"
    )
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args(argv)
    if bool(args.edits) != (args.output is not None):
        parser.error("--set and -o go together")

    try:
        validate_catia_file(args.file)
        data = args.file.read_bytes()
    except (InputValidationError, OSError) as error:
        return _fail(str(error))

    if not args.edits:
        slots = patch.list_editable_slots(data, typed=True)
        listed = [s.to_dict() for s in slots if s.kind == patch.KIND_TYPED_REAL]
        print(json.dumps({"schema_version": patch.PATCH_SCHEMA_VERSION, "slots": listed}))
        return 0

    if is_same_path(args.file, args.output) or args.output.exists():
        return _fail(f"{args.output} exists; the edit is written to a new file only")
    edits = []
    for item in args.edits:
        # A slot id holds the value's name, which may itself contain "=".
        slot_id, separator, text = item.rpartition("=")
        try:
            if not separator:
                raise ValueError
            edits.append(patch.PatchEdit(slot_id, float(text)))
        except ValueError:
            parser.error(f"--set needs SLOT=NUMBER, got {item!r}")
    try:
        result = patch.apply_patches(data, edits)
        _write_new(args.output, result.data)
    except (patch.PatchError, OSError) as error:
        return _fail(str(error))
    print(
        json.dumps(
            {
                "schema_version": patch.PATCH_SCHEMA_VERSION,
                "output": str(args.output),
                "edits_applied": result.edits_applied,
                "changed_bytes": result.changed_bytes,
                "caveat": "stored value only; geometry not updated; not opened in CATIA",
            }
        )
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
