# Graphy handover

Updated 30 December 2026 · Windows x64 only · Phase 2 build 0.2.0 (pending Windows CI run)

## Start here

Work in [laithsoub/Graphy](https://github.com/laithsoub/Graphy) on `main`. Read this file, [README.md](README.md), [the worker protocol](docs/architecture/worker.md) and [the acceptance checks](docs/architecture/review.md) before changing code. The Windows-only instruction supersedes the original two-platform plan. Do not start another platform build. The WebAssembly target is a browser test harness for the same Rust engine.

Graphy is an offline scientific workspace for schema-constrained experiments. The long-term goal is functional parity with Prism 10. Every project connects Data Tables, Info Sheets, Results, Graphs and Layouts through a directed acyclic graph. Keep selection, focus, scroll, zoom and dialogs out of the serialized project. Preserve the staged delivery order. Finish and verify one working workflow before starting the next.

**Next engineering task** — Push Phase 2 to trigger [the Windows x64 workflow](.github/workflows/desktop.yml), verify the Windows x64 NSIS installer with its bundled offline Python 3.12 worker (`apps/desktop/src-tauri/resources/worker`) on a real Windows desktop (including the Phase 1/2 native checklist below), then start **Phase 3** (custom SVG/Canvas vector graph scene, axes, error bars, scatter/bar/bubble/violin/box plots, point-to-row navigation, scalar hooks and EMF-preserving geometry without off-the-shelf chart libraries). Preserve [Phase 5 Office requirements](docs/architecture/office.md) when designing graph objects and result bindings.

## What exists

| Area | Entry point | What to know |
| --- | --- | --- |
| Window and commands | [Tauri host](apps/desktop/src-tauri/src/main.rs) | Lock-free background compute coordinator claims ready analysis tickets and registers `CancelToken`s atomically under the session lock, releases the lock before Arrow IPC and Python compute, emits `session-updated` events on progress/completion and shuts down the worker cleanly on exit. |
| Contracts | [Shared types](contracts/types.ts), [fixtures](contracts/fixtures/worked_example_project.json) | Shared `ProjectDocument`, raw table and worker protocol JSON fixtures validated in both Rust (`document`, `compute`) and TypeScript (`apps/desktop/tests/model.test.mjs`). |
| Document | [Rust types](crates/document/src/lib.rs), [operations](crates/document/src/operations.rs), [results](crates/document/src/results.rs) | Data, Info, Analysis, Result, Graph and Layout payloads, strict DAG role checks (Data has no inputs; Result requires one `analysis` parent), versioned 9-operation registry, typed result tab validation and exact output-path resolution (`["scalars", "control", "mean"]`). |
| Data | [Arrow store](crates/store/src/lib.rs) | Sparse 512-row Arrow chunks with number, date or UTF-8 data, separate exclusion bitmap, compact run-length `RowIndex` (immutable `r1..rN` IDs in O(1) memory for 16M rows) and shared-buffer memory accounting. |
| Commands & scheduling | [Session](crates/engine/src/lib.rs), [Scheduler](crates/engine/src/scheduler.rs) | Atomic TSV paste, edits, exclusions, undo/redo (capped at 80 steps and 64 MiB unique Arrow blocks), `.graphy` v1→v2 migration (`definitions`, `rowIndices`, validated `caches`), session-token rotation on open/new, delete protection with optional cascade, lock-free `claim_analysis_jobs` / `publish_job_success` / `publish_job_failure` and stale preview retention. |
| Rust worker transport | [Compute crate](crates/compute/src/lib.rs) | Wire Format v1 framing (`J`/`B`/`E` frames, 8 MiB frame cap, 128 MiB memory budget), strict JSON-RPC 2.0 validation, Arrow IPC `column.v1`/`xy.v1`/`grouped.v1` encoding and `result_table.v1` decoding, SHA-256 input fingerprinting, stderr path/value redaction, `worker.hello` handshake, cancellation with grace-period reaping, timeouts and single-retry crash recovery. |
| Python 3.12 sidecar | [Worker server](sidecar/python/src/graphy_worker/server.py), [stats](sidecar/python/src/graphy_worker/stats/__init__.py) | Locked Python 3.12 (`numpy 2.6.0`, `scipy 1.18.1`, `pyarrow 27.0.0`, `statsmodels 0.15.0`), binary stdio (`msvcrt.setmode` on Windows, `sys.stdout` redirected to `stderr`), responsive control reader + compute thread. Implements `column.describe`, `column.ttest`, `column.one_way_anova` (ordinary, Welch, Brown–Forsythe, RM Geisser–Greenhouse, Kruskal–Wallis + Tukey, Dunnett, Šídák, Bonferroni, Holm–Šídák, BH, Games–Howell, Dunn), `column.normality`, `column.rout` (ROUT + Grubbs), `grouped.two_way_anova` (Type III + exact 1D profiled Sherman–Morrison REML + simultaneous comparisons), `xy.linear_regression` (OLS, forced origin, bands, runs, lack-of-fit, ANCOVA), `xy.nonlinear_regression` (4PL, 5PL, Michaelis–Menten, restricted AST custom equations, ambiguity check) and `xy.compare_models` (Extra SS F test & AICc, two-model and shared-vs-individual). |
| UI | [Main window](apps/desktop/src/main.tsx), [Grid](apps/desktop/src/Grid.tsx), [AnalyzeModal](apps/desktop/src/AnalyzeModal.tsx), [ResultView](apps/desktop/src/ResultView.tsx) | React 19, strict TypeScript and Canvas2D. Data tables and Results families are active in the Navigator (analysis nodes stay hidden; read-only result tabs appear under Results with live status dots). ResultView renders multi-tab statistical tables, TSV copy, warnings/errors, stale indicators, source links and collapsible provenance. |
| Packaging & CI | [Windows workflow](.github/workflows/desktop.yml), [Worker bundler](scripts/bundle_windows_worker.py) | Runs `pytest`, live Rust↔Python `cargo test --locked`, `npm test`, bundles official embeddable Python 3.12 + locked `win_amd64` wheels into `apps/desktop/src-tauri/resources/worker/`, builds the Windows x64 NSIS installer and runs the `GRAPHY_VERIFY_STARTUP=1` launch check. |

Info sheets, Graphs and Layouts remain empty for Phases 3–5. The `.graphy` format is now `fileVersion: 2` while retaining full backward-compatible loading of Phase 1 (`fileVersion: 1`) files. Never rename a Graphy file to a Prism extension.

## Reproduce the build

Use Windows x64 with the MSVC C++ build tools, WebView2 Runtime, Python 3.12, stable Rust and Node 22.18 or newer. From a clean checkout in PowerShell run the following.

```powershell
python -m pip install --no-deps -r sidecar/python/requirements-lock.txt
python -m pip install pytest==9.2.0
$env:PYTHONPATH = "sidecar/python/src"
python -m pytest -v sidecar/python/tests
$env:GRAPHY_PYTHON = (Get-Command python).Source
cargo test --locked
cargo test -p store dense_capacity -- --ignored
python scripts/bundle_windows_worker.py
Set-Location apps/desktop
npm ci
npm test
npm run tauri -- build --target x86_64-pc-windows-msvc --bundles nsis
```

The installer lands under `target/x86_64-pc-windows-msvc/release/bundle/nsis/` at the repository root. Download the matching artifact from [Windows build history](https://github.com/laithsoub/Graphy/actions/workflows/desktop.yml) when using CI. Match the commit SHA.

## Evidence and outstanding checks

- **Phase 2 verification (30 December 2026, local Linux x64 devbox prior to Windows CI push)**:
  - `PYTHONPATH=sidecar/python/src sidecar/python/.venv/bin/pytest -v sidecar/python/tests`: **27 passed** across NIST StRD (`NumAcc1`, `Norris`, `Misra1a`), Student (1908) Cushny & Peebles sleep data, Dobson (1983) `PlantGrowth` (ANOVA, Tukey HSD, Dunnett, Welch, Brown–Forsythe, Kruskal–Wallis, RM-ANOVA), Shapiro & Wilk (1965) Table 2, Motulsky & Brown (2006) ROUT & Grubbs (1969), Crampton (1947) `ToothGrowth` & REML with missing values, Anscombe (1973), Bates & Watts (1988) `Puromycin` (Michaelis–Menten + global shared `Km` vs `Vmax` F test & AICc), 4PL/5PL (including `X=0`), restricted custom equation security checks and wire protocol tests.
  - `cargo test --locked`: **24 passed, 0 warnings** (`document`: 4, `store`: 1, `engine`: 8, `compute` unit: 7, `compute` live Rust↔Python integration: 4 — covering `worker.hello`, `column.describe`, exact `review.md` exclude → undo while running → reject late reply → redo sequence, `xy.nonlinear_regression` 4PL with `result_table.v1` Arrow IPC decoding, `grouped.two_way_anova` REML on boundary variance, single crash retry and blocked-solver timeout reaping).
  - `cargo check -p graphy --target x86_64-pc-windows-msvc`: **passed with 0 Rust errors/warnings**, verifying the Tauri v2 host and Windows-only `CREATE_NO_WINDOW` supervisor code against the Windows x64 MSVC target.
  - `cargo test -p store dense_capacity -- --ignored`: **1 passed** (16,777,216 populated Arrow cells).
  - `npm --prefix apps/desktop test` & `npm --prefix apps/desktop run build:web`: **3 passed**, clean TypeScript strict check, WASM `engine` build and single-file bundle.
  - Playwright browser tests (`tests/desktop/smoke.py`, `tests/desktop/analysis_ui.py`, `tests/desktop/capacity.py`): all passed with zero page errors (including 16,777,216-row sparse end cell `BGQCW16777216`, 100k-cell paste in `0.22s`, Analyze modal, Results Navigator, live Python-computed `.graphy` v2 project rendering, provenance inspection and stale invalidation on edit).
  - Dry-run wheel verification confirmed every locked dependency in `sidecar/python/requirements-lock.txt` has an official `win_amd64` `cp312` or `py3-none-any` wheel on PyPI.
- **Pending Windows x64 checks (requires Windows runner / real Windows PC)**:
  - Run [Windows CI](.github/workflows/desktop.yml) after pushing Phase 2 so `bundle_windows_worker.py` verifies the live `worker.hello` handshake of the offline embeddable Python 3.12 runtime on `windows-latest` and produces the Phase 2 NSIS installer artifact.
  - On a real Windows desktop without system Python, install the Phase 2 NSIS build and test: running Column, Grouped (REML) and XY (4PL/custom) analyses offline, excluding/undoing mid-analysis, saving & reopening `.graphy` v2 files, native Save/Open dialogs, Excel clipboard and 100%/125%/150% DPI scaling.
- **Prior Phase 1 Windows CI baseline**: commit [d42f87d](https://github.com/laithsoub/Graphy/commit/d42f87d8a3f42f2ec5d0cee2573a778b41dff735), [Windows CI run 52774567453](https://github.com/laithsoub/Graphy/actions/runs/52774567453), unsigned `Graphy_0.1.0_x64-setup.exe` SHA-256 `b07d12309a9c1af86595b26c868b9087c4ec617c5d59ce493d604d1649bf901c`.
- **Outstanding performance/model items carried forward**:
  - Recovery still passes a full JSON snapshot through the UI bridge; move recovery to background incremental journaling and record peak memory, scroll frame times and edit-to-paint p95 before claiming dense-project save performance.
  - Summary-entry table layouts (`meanSdN`, `meanSemN`, `meanUpperLower`) remain reserved for later phases.

## Delivery sequence

1. **Phase 1 (Complete)** — Native shell, schema rules, DAG and virtualized grid. Keep Phase 1 tests passing.
2. **Phase 2 (Implemented; awaiting Windows CI & desktop verification)** — Private stdio worker protocol v1 (`J`/`B`/`E` + Arrow IPC), offline Python 3.12 packaging, lock-free immutable snapshots, session/generation/input/job rechecks, cancellation/timeout/restart/provenance, and all 9 statistical families with published-reference `pytest` suites.
3. **Phase 3 (Next)** — Build a selectable SVG/Canvas scene with zoom, axes including breaks and logs, error bars, scatter, bar, bubble, violin and box plots. Add point-to-row navigation, an inspector, scalar hooks and significance brackets. Preserve vector geometry for EMF. Avoid off-the-shelf chart libraries.
4. **Phase 4** — Add Contingency, Survival, Parts of Whole, Multiple Variables and Nested schemas. Complete remaining tests, survival curves and models, multivariable regression, PCA, hierarchical models, computed columns, filtering, reshape, transforms and simulation.
5. **Phase 5** — Implement multi-graph layouts, style and pipeline copying, versioned project archives, XLSX and PZFX interchange, native vector clipboard, 1200 DPI publication outputs and [Windows Office interoperability](docs/architecture/office.md). Double-click editing in the supervisor's Prism is the success condition. A picture or an attached file alone does not pass.

## Office dependencies still needed

Obtain synthetic, user-authorized Prism 10 reference projects and matching editable PPTX and DOCX examples. Keep them outside Git. Test with Windows Office and a second PC with Prism 10. The sender may lack Prism. Keep that case in the matrix and report it independently. The [Office addendum](docs/architecture/office.md) explains why XML validation, a CLSID, or a crisp preview alone cannot certify editability. There is no verified Prism ProgID, CLSID or compatible object storage fixture in this project yet.

## Before handing off again

Update this file with the tested commit, actual artifact, commands run, blockers, any changed schemas and the next reproducible task. Keep credentials, private research data, proprietary example projects and build outputs out of this public repository.
