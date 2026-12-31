"""Browser UI verification for Phase 2 Analyze modal, Results Navigator, and cached ResultView rendering."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def build_v2_project_with_live_python_result() -> dict:
    """Create a .graphy v2 project containing a genuine Python-computed column.describe result."""
    repo = Path(__file__).resolve().parents[2]
    py = repo / "sidecar" / "python" / ".venv" / "bin" / "python"
    env = dict(os.environ, PYTHONPATH=str(repo / "sidecar" / "python" / "src"))
    code = r"""
import json, platform, threading
import numpy as np, pyarrow as pa, scipy, statsmodels
from graphy_worker import BUILD_ID
from graphy_worker.stats.common import AnalysisContext
from graphy_worker.stats.describe import run_column_describe

tbl = pa.table({
    "rowId": pa.array(["r1", "r2", "r3"], type=pa.string()),
    "v0": pa.array([10.0, 30.0, 14.0], type=pa.float64()),
    "excluded0": pa.array([False, True, False], type=pa.bool_()),
    "v1": pa.array([15.0, 17.0, None], type=pa.float64()),
    "excluded1": pa.array([False, False, False], type=pa.bool_()),
})
desc = {"id": "a1", "role": "column.v1", "rows": 3, "columns": ["control", "treated"], "titles": ["Control", "Treated"]}
ctx = AnalysisContext("ui-test", threading.Event(), lambda _: None)
tabs = run_column_describe({"sample": (desc, tbl)}, {"confidenceLevel": 0.95}, ctx)
project = {
    "fileVersion": 2,
    "document": {
        "formatVersion": 1,
        "projectId": "phase2-ui",
        "title": "Phase 2 Result Preview",
        "revision": "3",
        "nodes": [
            {
                "id": "t1",
                "title": "Response",
                "inputs": [],
                "payload": {
                    "kind": "data",
                    "table": {
                        "storageId": "t1",
                        "rowCount": 3,
                        "schema": {
                            "kind": "column",
                            "columns": [
                                {"id": "control", "title": "Control"},
                                {"id": "treated", "title": "Treated"},
                            ],
                        },
                    },
                },
            },
            {
                "id": "a1",
                "title": "Descriptive statistics of Response",
                "inputs": [{"slot": "sample", "source": "t1", "output": []}],
                "payload": {"kind": "analysis", "definition": "def-a1"},
            },
            {
                "id": "r1",
                "title": "Descriptive statistics of Response",
                "inputs": [{"slot": "analysis", "source": "a1", "output": []}],
                "payload": {"kind": "result", "tab": "summary"},
            },
        ],
    },
    "cells": {
        "t1": [
            [0, 0, "10", False],
            [0, 1, "15", False],
            [1, 0, "30", True],
            [1, 1, "17", False],
            [2, 0, "14", False],
        ]
    },
    "definitions": {
        "def-a1": {
            "id": "def-a1",
            "operation": "column.describe",
            "operationVersion": 1,
            "configVersion": 1,
            "options": {"confidenceLevel": 0.95},
            "tabs": [{"id": "summary", "title": "Summary"}],
        }
    },
    "caches": {
        "a1": {
            "tabs": tabs,
            "warnings": ctx.warnings,
            "provenance": {
                "operation": "column.describe",
                "operationVersion": 1,
                "options": {"confidenceLevel": 0.95},
                "inputFingerprint": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
                "workerBuildId": BUILD_ID,
                "pythonVersion": platform.python_version(),
                "packages": {
                    "numpy": np.__version__,
                    "scipy": scipy.__version__,
                    "pyarrow": pa.__version__,
                    "statsmodels": statsmodels.__version__,
                },
            },
            "inputVersions": {"t1": "2"},
            "configVersion": 1,
        }
    },
}
print(json.dumps(project))
"""
    out = subprocess.check_output([str(py), "-c", code], env=env, text=True)
    return json.loads(out)


def main() -> None:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("CHROME_BIN"))
        page = browser.new_page(
            viewport={"width": 1360, "height": 820},
            permissions=["clipboard-read", "clipboard-write"],
        )
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_default_timeout(5000)
        page.goto(Path("apps/desktop/web-dist/index.html").resolve().as_uri())

        # 1. Open Analyze modal on Column table "Cell viability", create analysis, verify Navigator Results
        page.get_by_role("button", name="Cell viability", exact=True).click()
        page.get_by_role("button", name="Analyze", exact=True).click()
        expect(page.get_by_role("dialog")).to_be_visible()
        page.get_by_role("button", name="Run analysis", exact=True).click()
        expect(page.get_by_role("heading", name="Descriptive statistics of Cell viability")).to_be_visible()
        expect(page.get_by_text("Source: Cell viability")).to_be_visible()

        # 2. Load a v2 .graphy project with live Python-computed results & provenance
        v2_proj = build_v2_project_with_live_python_result()
        with tempfile.NamedTemporaryFile("w", suffix=".graphy", delete=False, encoding="utf-8") as tmp:
            json.dump(v2_proj, tmp)
            tmp_path = tmp.name

        try:
            page.locator("input[type=file]").set_input_files(tmp_path)
            page.get_by_role("button", name="Descriptive statistics of Response").click()
            expect(page.get_by_text("Up to date")).to_be_visible()
            expect(page.locator("table.resTable")).to_be_visible()
            expect(page.locator("table.resTable")).to_contain_text("Control")
            expect(page.locator("table.resTable")).to_contain_text("12")
            expect(page.locator("table.resTable")).to_contain_text("16")

            # Open provenance details and verify Python version & SHA-256 fingerprint render
            page.locator(".provToggle").click()
            expect(page.locator(".provDetails")).to_contain_text("0123456789abcdef")
            expect(page.locator(".provDetails")).to_contain_text("graphy-worker")

            # Jump back to source data table via Source chip
            page.get_by_role("button", name="Source: Response").click()
            expect(page.get_by_role("heading", name="Response")).to_be_visible()

            # Verify editing a cell marks the result stale!
            page.keyboard.type("20", delay=30)
            page.keyboard.press("Enter")
            page.get_by_role("button", name="Descriptive statistics of Response").click()
            expect(page.get_by_text("Updating", exact=True)).to_be_visible()
        finally:
            os.unlink(tmp_path)

        assert not errors, f"Page errors: {errors}"
        print("Phase 2 Analysis & ResultView UI checks passed")
        browser.close()


if __name__ == "__main__":
    main()
