"""One private JSON request per offline file or preparation job."""

from pathlib import Path
import json
import sys
import os
import tempfile
from .data_tools import inspect, read_sheet, write_sheet


def run(q):
    task = q["task"]
    if task == "inspect":
        return inspect(q, Path(q["path"]))
    if task == "import":
        return read_sheet(q, Path(q["path"]))
    if task == "detect":
        from .office import prism_registration

        return prism_registration(q.get("clsid", ""))
    if task in ("copy", "powerpoint", "word"):
        from .office import office

        return office(q)
    dest = Path(q["path"])
    with tempfile.NamedTemporaryFile(
        dir=dest.parent, suffix="." + q["format"], delete=False
    ) as f:
        out = Path(f.name)
    try:
        if task == "export":
            write_sheet(q["sheet"], out, q["format"])
        elif task == "figure":
            from .publication import publish

            publish(q, out)
        else:
            raise ValueError("Unsupported operation.")
        os.replace(out, dest)
        return True
    finally:
        out.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        reply = {"value": run(json.loads(sys.stdin.buffer.read()))}
    except Exception as exc:
        reply = {"error": str(exc) or type(exc).__name__}
    sys.stdout.buffer.write(json.dumps(reply, allow_nan=False).encode())
