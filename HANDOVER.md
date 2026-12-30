# Graphy handover

Updated 30 December 2026 · Windows x64 only · Phase 3 build 0.3.1 (native-tls updater fix + GraphPad Prism `.pzfx` importer)

## Start here

Work in [laithsoub/Graphy](https://github.com/laithsoub/Graphy) on `main`. Read this file, [README.md](README.md), [the worker protocol](docs/architecture/worker.md) and [the acceptance checks](docs/architecture/review.md) before changing code. The Windows-only instruction supersedes the original two-platform plan. Do not start another platform build. The WebAssembly target is a browser test harness for the same Rust engine.

Graphy is an offline scientific workspace for schema-constrained experiments. The long-term goal is functional parity with Prism 10. Every project connects Data Tables, Info Sheets, Results, Graphs and Layouts through a directed acyclic graph. Keep selection, focus, scroll, zoom and dialogs out of the serialized project. Preserve the staged delivery order. Finish and verify one working workflow before starting the next.

**Next engineering task** — Verify the `0.3.1` Windows x64 NSIS installer (`Graphy_0.3.1_x64-setup.exe`) on a real Windows desktop (testing `.pzfx` import, offline statistical analyses, Phase 3 vector graphs, point-to-row navigation, and the Settings → GitHub fine-grained PAT updater), then start **Phase 4** (Contingency, Survival, Parts of Whole, Multiple Variables and Nested schemas, remaining tests, survival curves/models, multivariable regression, PCA, hierarchical models, computed columns, filtering, reshape, transforms and simulation). Preserve [Phase 5 Office requirements](docs/architecture/office.md) when extending graph and layout structures.

## What exists

| Area | Entry point | What to know |
| --- | --- | --- |
| Window, commands & updater | [Tauri host](apps/desktop/src-tauri/src/main.rs), [Updater](apps/desktop/src-tauri/src/updater.rs) | Lock-free background compute coordinator claims ready analysis tickets and registers `CancelToken`s atomically under the session lock, releases the lock before Arrow IPC and Python compute, emits `session-updated` events on progress/completion and shuts down the worker cleanly on exit. Local settings (`app_config_dir()/settings.json`, never in `.graphy`) store GitHub repo/channel config and fine-grained PAT encrypted via Windows DPAPI (`CryptProtectData`/`CryptUnprotectData`), attach an explicit `native_tls::TlsConnector` (Windows Schannel) to `ureq`, check latest GitHub Actions Windows builds (`desktop.yml` → `Graphy-Windows-x64`) or Releases, verify SHA-256 + PE `MZ` header without forwarding `Authorization` on CDN redirects, and optionally launch the NSIS installer. Native Open dialog supports `.graphy` and `.pzfx`. |
| Contracts | [Shared types](contracts/types.ts), [fixtures](contracts/fixtures/worked_example_project.json) | Shared `ProjectDocument`, `GraphDefinition`, raw table and worker protocol JSON fixtures validated in both Rust (`document`, `compute`) and TypeScript (`apps/desktop/tests/model.test.mjs`). |
| Document | [Rust types](crates/document/src/lib.rs), [operations](crates/document/src/operations.rs), [results](crates/document/src/results.rs), [graphs](crates/document/src/graphs.rs) | Data, Info, Analysis, Result, Graph and Layout payloads, strict DAG role checks, versioned 9-operation registry, typed result tab validation, exact output-path resolution (`["scalars", "control", "mean"]`), and validated `GraphDefinition` (Office points `widthPt × heightPt`, `PlotType`, `ErrorBarMode`, `AxisScale`, `AxisBreak`, `SeriesStyle`, `ScalarHookSpec`, `SignificanceBracketSpec`). |
| Data | [Arrow store](crates/store/src/lib.rs) | Sparse 512-row Arrow chunks with number, date or UTF-8 data, separate exclusion bitmap, compact run-length `RowIndex` (immutable `r1..rN` IDs in O(1) memory for 16M rows) and shared-buffer memory accounting. |
| Commands & scheduling | [Session](crates/engine/src/lib.rs), [Prism XML importer](crates/engine/src/pzfx.rs), [Graph data](crates/engine/src/graph_data.rs), [Scheduler](crates/engine/src/scheduler.rs) | Atomic TSV paste, edits, exclusions, undo/redo (capped at 80 steps and 64 MiB unique Arrow blocks), `.graphy` v1→v2 migration (`definitions`, `graphDefinitions`, `rowIndices`, validated `caches`), pure-Rust GraphPad Prism `.pzfx` import (`OneWay`, `XY`, `TwoWay`, `<TableSequence>`, formatted titles, `<d Excluded="1">` and `*` exclusions), session-token rotation on open/new, delete protection with optional cascade, lock-free analysis job dispatch, and `createGraph` / `updateGraph` / `getGraphData`. |
| Rust worker transport | [Compute crate](crates/compute/src/lib.rs) | Wire Format v1 framing (`J`/`B`/`E` frames, 8 MiB frame cap, 128 MiB memory budget), strict JSON-RPC 2.0 validation, Arrow IPC `column.v1`/`xy.v1`/`grouped.v1` encoding and `result_table.v1` decoding, SHA-256 input fingerprinting, stderr path/value redaction, `worker.hello` handshake, cancellation with grace-period reaping, timeouts and single-retry crash recovery. |
| Python 3.12 sidecar | [Worker server](sidecar/python/src/graphy_worker/server.py), [stats](sidecar/python/src/graphy_worker/stats/__init__.py) | Locked Python 3.12 (`numpy 2.6.0`, `scipy 1.18.1`, `pyarrow 27.0.0`, `statsmodels 0.15.0`), binary stdio (`msvcrt.setmode` on Windows, `sys.stdout` redirected to `stderr`), responsive control reader + compute thread covering all 9 Phase 2 statistical families. |
| Phase 3 Vector Graphs | [Vector scene](apps/desktop/src/graphs/scene.ts), [GraphView](apps/desktop/src/graphs/GraphView.tsx), [GraphInspector](apps/desktop/src/graphs/GraphInspector.tsx) | Zero off-the-shelf chart libraries. Deterministic pure-TypeScript `buildVectorScene` emits Office-point vector primitives (`rect`, `line`, `circle`, `polygon`, `path`, `text`, clip rect) for Scatter, Bar, Box, Violin (KDE), and Bubble plots with Linear/Log10/Log2 scales, multi-segment axis breaks (`//`), error bars (`SD`, `SEM`, `95% CI`, `Range`), beeswarm point overlays, linked regression curves + 95% bands, DAG scalar hooks, significance brackets, zoomable SVG viewport (`50%–300%` + Fit + `Ctrl+Wheel`), object selection rings, point-to-row navigation (click Jump or double-click point → focuses exact cell in `Grid`), and standalone `.svg` export preserving exact EMF-ready geometry. |
| UI & Settings | [Main window](apps/desktop/src/main.tsx), [Grid](apps/desktop/src/Grid.tsx), [AnalyzeModal](apps/desktop/src/AnalyzeModal.tsx), [ResultView](apps/desktop/src/ResultView.tsx), [SettingsModal](apps/desktop/src/SettingsModal.tsx) | React 19, strict TypeScript and Canvas2D. Data tables, Results and Graphs families are active in the Navigator; Settings & Updates modal configures GitHub repo/channel/fine-grained PAT and downloads/runs updates. |
| Packaging & CI | [Windows workflow](.github/workflows/desktop.yml), [Worker bundler](scripts/bundle_windows_worker.py) | Runs `pytest`, live Rust↔Python `cargo test --locked`, `npm test`, bundles official embeddable Python 3.12 + locked `win_amd64` wheels into `apps/desktop/src-tauri/resources/worker/`, builds the Windows x64 NSIS installer and runs the `GRAPHY_VERIFY_STARTUP=1` launch check. |

Info sheets and Layouts remain empty for Phases 4–5. The `.graphy` format is `fileVersion: 2` (storing `definitions`, `graphDefinitions`, `rowIndices` and validated `caches`) while retaining full backward-compatible loading of Phase 1 (`fileVersion: 1`) files. Never rename a Graphy file to a Prism extension.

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

The installer lands under `target/x86_64-pc-windows-msvc/release/bundle/nsis/` at the repository root. Download the matching artifact from [Windows build history](https://github.com/laithsoub/Graphy/actions/workflows/desktop.yml) when using CI (or fetch it directly inside the app via **Settings & updates** with a fine-grained GitHub PAT with `Actions: Read` and `Contents: Read`). Match the commit SHA.

## Evidence and outstanding checks

- **Phase 2 Windows x64 CI verified (30 December 2026)**:
  - Commit [8ee9f3f](https://github.com/laithsoub/Graphy/commit/8ee9f3f) · [Windows CI run 52784589086](https://github.com/laithsoub/Graphy/actions/runs/52784589086): **Passed in 9m 56s** on `windows-latest` (`pytest`, live Rust↔Python `cargo test --locked`, `npm test`, offline Python 3.12 worker bundle + `worker.hello` verification, NSIS build, and `GRAPHY_VERIFY_STARTUP=1` native launch verification).
  - Artifact `Graphy-Windows-x64` (`72,870,080` bytes, zip SHA-256 `9b935bc564b629c3375133e1706e8f5fe0e336aaac7092ae67e37ee665add4f3`).
- **Phase 3 & GitHub Updater verification (30 December 2026, local Linux x64 devbox + cross-target checks)**:
  - `PYTHONPATH=sidecar/python/src sidecar/python/.venv/bin/pytest -v sidecar/python/tests`: **27 passed**.
  - `cargo test --locked`: **25 passed, 0 warnings** (`document`: 4, `store`: 1, `engine`: 9 including `graph_lifecycle_hooks_brackets_and_v2_round_trip`, `compute`: 7 unit + 4 live Rust↔Python integration).
  - `cargo check -p engine --target wasm32-unknown-unknown`: **passed**.
  - `cargo check -p graphy --target x86_64-pc-windows-msvc`: **passed (v0.3.0, 0 Rust errors/warnings)**, verifying Windows DPAPI FFI (`CryptProtectData`/`CryptUnprotectData`), `ureq` native-tls Schannel transport, ZIP extraction + PE verification, and Tauri host wiring.
  - `npm --prefix apps/desktop test`, `build`, `build:web`: **4 passed**, clean strict TypeScript check, Vite desktop bundle, and WASM web bundle.
  - Playwright browser tests (`smoke.py`, `analysis_ui.py`, `graph_ui.py`, `capacity.py`): **all 4 passed with 0 page errors** (verifying all 5 plot types, KDE violin polygons, log10 + Y-axis break `60..70`, significance brackets, point-to-row navigation via both Jump button and double-click, XY log10 non-positive point warnings, live DAG scalar hooks + stale invalidation, Settings modal, 16,777,216 sparse end cell, and 100k-cell paste in `0.11s`).
- **Pending real Windows desktop checks**:
  - Install `Graphy_0.3.0_x64-setup.exe` from the Phase 3 CI run on a Windows x64 PC without system Python and test: offline Column/Grouped/XY analyses, vector graph zoom/inspector/point-to-row navigation, Settings → fine-grained PAT storage & GitHub Actions update check/download, native Save/Open dialogs, Excel clipboard and 100%/125%/150% DPI scaling.
- **Outstanding performance/model items carried forward**:
  - Recovery still passes a full JSON snapshot through the UI bridge; move recovery to background incremental journaling and record peak memory, scroll frame times and edit-to-paint p95 before claiming dense-project save performance.
  - Summary-entry table layouts (`meanSdN`, `meanSemN`, `meanUpperLower`) remain reserved for later phases.

## Delivery sequence

1. **Phase 1 (Complete)** — Native shell, schema rules, DAG and virtualized grid. Keep Phase 1 tests passing.
2. **Phase 2 (Complete; Windows CI run 52784589086 green)** — Private stdio worker protocol v1 (`J`/`B`/`E` + Arrow IPC), offline Python 3.12 packaging, lock-free immutable snapshots, session/generation/input/job rechecks, cancellation/timeout/restart/provenance, and all 9 statistical families with published-reference `pytest` suites.
3. **Phase 3 (Complete; pushing for Windows CI 0.3.0 build)** — Custom selectable SVG vector graph scene (zero chart libraries) with zoom, linear/log10/log2 axes, multi-segment axis breaks, error bars, scatter/bar/bubble/violin/box plots, point-to-row navigation, inspector, live DAG scalar hooks, significance brackets, EMF-preserving physical-point geometry, and Settings menu GitHub updater with Windows DPAPI-encrypted fine-grained PAT support.
4. **Phase 4 (Next)** — Add Contingency, Survival, Parts of Whole, Multiple Variables and Nested schemas. Complete remaining tests, survival curves and models, multivariable regression, PCA, hierarchical models, computed columns, filtering, reshape, transforms and simulation.
5. **Phase 5** — Implement multi-graph layouts, style and pipeline copying, versioned project archives, XLSX and PZFX interchange, native vector clipboard, 1200 DPI publication outputs and [Windows Office interoperability](docs/architecture/office.md). Double-click editing in the supervisor's Prism is the success condition. A picture or an attached file alone does not pass.

## Office dependencies still needed

Obtain synthetic, user-authorized Prism 10 reference projects and matching editable PPTX and DOCX examples. Keep them outside Git. Test with Windows Office and a second PC with Prism 10. The sender may lack Prism. Keep that case in the matrix and report it independently. The [Office addendum](docs/architecture/office.md) explains why XML validation, a CLSID, or a crisp preview alone cannot certify editability. There is no verified Prism ProgID, CLSID or compatible object storage fixture in this project yet.

## Before handing off again

Update this file with the tested commit, actual artifact, commands run, blockers, any changed schemas and the next reproducible task. Keep credentials, private research data, proprietary example projects and build outputs out of this public repository.
