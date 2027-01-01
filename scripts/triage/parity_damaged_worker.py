import sys, json, struct, hashlib, io, traceback
import os

sys.path.insert(
    0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "src")
)
from catpart.cli import build_inspect_report_from_bytes
from catpart.geometry.export import _export_data
from catpart.geometry.errors import ExportError
from catpart.geometry.ply import write_binary_little_endian_ply
from catpart.header import NotACatiaContainerError


def crash(e):
    f = traceback.extract_tb(e.__traceback__)[-1]
    return {
        "ok": False,
        "cls": "CRASH",
        "raw": f"{type(e).__name__} {f.filename.split('catpart/')[-1]}:{f.lineno} {str(e)[:120]}",
    }


sha = lambda fmt, x: hashlib.sha256(struct.pack(f"<{len(x)}{fmt}", *x)).hexdigest()
out = sys.stdout
for line in sys.stdin:
    p = line.strip()
    row = {}
    data = open(p, "rb").read()
    try:
        row["inspect"] = {
            "ok": True,
            "doc": json.loads(
                json.dumps(build_inspect_report_from_bytes(data, file_size=len(data)))
            ),
        }
    except NotACatiaContainerError:
        row["inspect"] = {"ok": False, "cls": "not-catia-container"}
    except BaseException as e:
        row["inspect"] = crash(e)
    try:
        s, v, t = _export_data(data)
        b = io.BytesIO()
        write_binary_little_endian_ply(b, v, t)
        row["export"] = {
            "ok": True,
            "doc": json.loads(json.dumps(s)),
            "v": sha("f", [c for q in v for c in q]),
            "t": sha("I", [c for q in t for c in q]),
            "ply": hashlib.sha256(b.getvalue()).hexdigest(),
        }
    except ExportError as e:
        row["export"] = {"ok": False, "cls": e.error_class}
    except BaseException as e:
        row["export"] = crash(e)
    out.write(json.dumps(row) + "\n")
    out.flush()
