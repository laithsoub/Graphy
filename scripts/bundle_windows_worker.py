"""Build a self-contained offline Python 3.12 Windows x64 worker bundle for Tauri NSIS packaging.

Downloads the official Windows x64 Python 3.12 embeddable package, installs exact locked wheels
from `sidecar/python/requirements-lock.txt`, copies `graphy_worker`, writes an isolated
`python312._pth`, and verifies a live `worker.hello` handshake when executed on Windows.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

PYTHON_EMBED_VERSION = "3.12.10"
PYTHON_EMBED_URL = (
    f"https://www.python.org/ftp/python/{PYTHON_EMBED_VERSION}/"
    f"python-{PYTHON_EMBED_VERSION}-embed-amd64.zip"
)


def download_embeddable(dest_zip: Path) -> None:
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    if dest_zip.is_file():
        print(f"Using cached {dest_zip.name}")
        return
    print(f"Downloading {PYTHON_EMBED_URL} ...")
    urllib.request.urlretrieve(PYTHON_EMBED_URL, dest_zip)
    sha = hashlib.sha256(dest_zip.read_bytes()).hexdigest()
    print(f"Downloaded {dest_zip.name} (SHA-256: {sha})")


def verify_windows_handshake(python_exe: Path) -> None:
    proc = subprocess.Popen(
        [str(python_exe), "-I", "-u", "-m", "graphy_worker"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(python_exe.parent),
    )
    assert proc.stdin and proc.stdout
    try:
        req = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": "bundle-check",
                "method": "worker.hello",
                "params": {"protocolVersions": [1]},
            }
        ).encode("utf-8")
        proc.stdin.write(b"J" + struct.pack(">I", len(req)) + req)
        proc.stdin.flush()

        hdr = proc.stdout.read(5)
        if len(hdr) != 5 or hdr[:1] != b"J":
            stderr_txt = proc.stderr.read().decode("utf-8", "replace") if proc.stderr else ""
            raise RuntimeError(f"Unexpected bundle handshake header {hdr!r}; stderr={stderr_txt}")
        (length,) = struct.unpack(">I", hdr[1:5])
        reply = json.loads(proc.stdout.read(length).decode("utf-8"))
        res = reply["result"]
        assert res["protocolVersion"] == 1
        assert "column.describe" in res["operations"]
        assert "xy.nonlinear_regression" in res["operations"]
        for operation in (
            "contingency.independence",
            "survival.kaplan_meier",
            "partsOfWhole.shares",
            "variables.correlation",
            "variables.pca",
            "variables.linear",
            "variables.logistic",
            "variables.poisson",
            "variables.cox",
            "nested.analyze",
            "column.roc",
            "xy.area_under_curve",
            "column.frequency",
            "column.qq",
            "column.goodness",
            "column.stack",
            "xy.calculus",
            "variables.parallel",
            "variables.hierarchical",
            "variables.kmeans",
            "column.ratio",
            "column.agreement",
            "column.ks",
            "column.friedman",
            "column.pairwise",
            "grouped.screen",
            "contingency.trend",
            "survival.comparison",
            "variables.factorial",
            "column.power",
            "column.monte_carlo",
            "contingency.simulate",
        ):
            assert res["operations"].get(operation) == 1
        print(
            f"Verified offline worker bundle: Python {res['pythonVersion']}, "
            f"packages={res['packages']}, operations={len(res['operations'])}"
        )

        shut = json.dumps(
            {"jsonrpc": "2.0", "id": "bundle-stop", "method": "worker.shutdown", "params": {}}
        ).encode("utf-8")
        proc.stdin.write(b"J" + struct.pack(">I", len(shut)) + shut)
        proc.stdin.flush()
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description="Package offline Windows x64 Python 3.12 worker")
    parser.add_argument(
        "--out",
        default="apps/desktop/src-tauri/resources/worker",
        help="Destination directory for bundled worker resources",
    )
    parser.add_argument(
        "--skip-verify",
        action="store_true",
        help="Skip live handshake check (used when cross-staging on non-Windows)",
    )
    args = parser.parse_args()

    repo = Path(__file__).resolve().parent.parent
    out_dir = (repo / args.out).resolve()
    lock_file = repo / "sidecar" / "python" / "requirements-lock.txt"
    worker_src = repo / "sidecar" / "python" / "src" / "graphy_worker"
    cache_zip = repo / "target" / "worker-cache" / f"python-{PYTHON_EMBED_VERSION}-embed-amd64.zip"

    download_embeddable(cache_zip)

    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(cache_zip, "r") as zf:
        zf.extractall(out_dir)

    # Configure isolated search paths (no host site-packages or PYTHONPATH bleed)
    pth_files = list(out_dir.glob("python*._pth"))
    if not pth_files:
        raise RuntimeError("Missing python*._pth in embeddable zip.")
    pth_files[0].write_text("python312.zip\n.\nsite-packages\nsrc\nimport site\n", encoding="utf-8")

    site_packages = out_dir / "site-packages"
    site_packages.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--no-deps",
        "--only-binary=:all:",
        "--platform",
        "win_amd64",
        "--python-version",
        "312",
        "--implementation",
        "cp",
        "--target",
        str(site_packages),
        "-r",
        str(lock_file),
    ]
    print("Installing locked Windows x64 wheels:", " ".join(cmd))
    subprocess.run(cmd, check=True)

    dest_pkg = out_dir / "src" / "graphy_worker"
    shutil.copytree(worker_src, dest_pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

    # Prune large test/doc directories inside site-packages to keep installer size trim
    for pattern in ("**/tests", "**/test", "**/__pycache__"):
        for d in site_packages.glob(pattern):
            if d.is_dir():
                shutil.rmtree(d, ignore_errors=True)

    if sys.platform == "win32" and not args.skip_verify:
        verify_windows_handshake(out_dir / "python.exe")
        # Use the pruned, isolated runtime, including native DLL dependencies.
        with tempfile.TemporaryDirectory() as work:
            for fmt in ("emf", "pdf", "tiff", "xlsx"):
                dest = Path(work) / ("test." + fmt)
                request = {
                    "path": str(dest),
                    "task": "export" if fmt == "xlsx" else "figure",
                    "format": fmt,
                    "sheet": {"schema": {"columns": [{"title": "X"}]}, "excluded": [], "values": [[1]]},
                    "pages": ['<svg xmlns="http://www.w3.org/2000/svg" width="72pt" height="36pt" viewBox="0 0 72 36"><text x="1" y="12">Trial</text></svg>'],
                }
                check = subprocess.run(
                    [str(out_dir / "python.exe"), "-I", "-u", "-m", "graphy_worker.transfer"],
                    input=json.dumps(request).encode(), capture_output=True, timeout=60, check=True,
                )
                if json.loads(check.stdout).get("value") is not True or not dest.stat().st_size:
                    raise RuntimeError(f"Bundled {fmt} export failed: {check.stdout!r} {check.stderr!r}")
                print(f"Verified bundled {fmt} export")

    print(f"Offline Python 3.12 worker bundle ready at {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
