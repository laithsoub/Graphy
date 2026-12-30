# Graphy handover for Neon

Updated 30 December 2026 · Windows x64 only · Phase 1 build 0.1.0

## Start here

Work in [laithsoub/Graphy](https://github.com/laithsoub/Graphy) on the current `main`. Read this file, [README.md](README.md) and [the acceptance checks](docs/architecture/review.md) before changing code. The owner approved implementation after the architecture review. The later Windows-only instruction supersedes the original two-platform plan. Do not start another platform build. The WebAssembly target is a test harness for the same Rust engine.

Graphy is an offline scientific workspace for schema-constrained experiments. The long-term goal is functional parity with Prism 10. Every project should connect Data Tables, Info Sheets, Results, Graphs and Layouts through a directed acyclic graph. Keep selection, focus, scroll, zoom and dialogs out of the serialized project. Preserve the staged delivery order. Finish and verify one working workflow before starting the next.

**Next engineering task** — Run the native Windows checklist below, then connect a Python 3.12 worker for the first Column analysis. Use the existing scheduler. Start with one reproducible descriptive statistics result, including exclusions and missing values, before expanding the analysis catalog. The [Office addendum](docs/architecture/office.md) belongs to Phase 5. Preserve its requirements when designing graph objects and result bindings.

## What exists

| Area | Entry point | What to know |
| --- | --- | --- |
| Window and commands | [Tauri host](apps/desktop/src-tauri/src/main.rs) | One session behind a mutex. The request command runs off the main thread. Native file dialogs use rfd and saves use a temporary file. |
| Document | [Rust types](crates/document/src/lib.rs) | Data, Info, Analysis, Result, Graph and Layout payloads. Graph validation checks identifiers, input slots, missing references and cycles. |
| Data | [Arrow store](crates/store/src/lib.rs) | Sparse 512-row chunks with number, date or UTF-8 data and a separate exclusion bitmap. Snapshots share unmodified buffers. |
| Commands | [Session](crates/engine/src/lib.rs) | Atomic rectangular TSV paste, tile retrieval, edit, exclusion, row extension, rename, delete, undo/redo and project file validation. The history limit is 80 transactions. |
| Dependencies | [Scheduler](crates/engine/src/scheduler.rs) | Generation tickets, readiness, joining parents, failure and stale completion handling. Tests simulate delayed work. No live statistical executor yet. |
| UI | [Main window](apps/desktop/src/main.tsx), [grid](apps/desktop/src/Grid.tsx) | React, strict TypeScript and Canvas2D. Editing supports raw XY, Column and Grouped tables with replicates where applicable. Double-click headers to rename. Scroll offsets are scaled for large tables. |
| Bridge | [Transport](apps/desktop/src/bridge.ts), [types and synthetic project](apps/desktop/src/model.ts) | Native Tauri command or the same Rust logic compiled to WebAssembly in a Web Worker. IndexedDB keeps a debounced snapshot of the last session. |
| Build | [Windows workflow](.github/workflows/desktop.yml) | Node 22, stable Rust, tests, Windows MSVC NSIS packaging, native startup check, then artifact upload. No signing configured. |

Only Data Tables are editable. The other Navigator families are empty. The startup data are synthetic. The current `.graphy` format is JSON with document metadata and a sparse coordinate list. It supports raw tables only. `Snapshot::open` will reject other payloads. The file format needs a versioned migration before adding derived sheets. Never rename a Graphy file to a Prism extension.

## Reproduce the build

Use Windows x64 with the MSVC C++ build tools, WebView2 Runtime, stable Rust and Node 22.18 or newer. From a clean checkout in PowerShell run the following.

```powershell
cargo test --locked
cargo test -p store dense_capacity -- --ignored
Set-Location apps/desktop
npm ci
npm test
npm run tauri -- dev
```

Close the development window. From the same frontend directory build the installer with the command below. The npm pre-script creates icons from the SVG.

```powershell
npm run tauri -- build --target x86_64-pc-windows-msvc --bundles nsis
```

The installer lands under `target/x86_64-pc-windows-msvc/release/bundle/nsis/` at the repository root. Download the matching artifact from [Windows build history](https://github.com/laithsoub/Graphy/actions/workflows/desktop.yml) when using CI. Match the commit SHA. Older workflows may list obsolete targets. The portable GNU build also needs its matching WebView2Loader.dll beside Graphy.exe.

## Evidence and outstanding checks

- The Windows-only build configuration starts at [d42f87d](https://github.com/laithsoub/Graphy/commit/d42f87d8a3f42f2ec5d0cee2573a778b41dff735). [Windows CI run](https://github.com/laithsoub/Graphy/actions/runs/52774567453) tracks that revision. This Windows-only run passed Rust tests, frontend tests, NSIS packaging, native app launch with a populated grid and artifact upload. The installer itself has not been run interactively. The check uses `GRAPHY_VERIFY_STARTUP=1` on a fresh runner. Leave that environment variable unset for normal use.
- [Windows installer artifact](https://github.com/laithsoub/Graphy/actions/runs/52774567453/artifacts/18251156900) contains `Graphy_0.1.0_x64-setup.exe`. The downloaded artifact matched GitHub’s SHA-256 digest. The extracted unsigned installer SHA-256 is `b07d12309a9c1af86595b26c868b9087c4ec617c5d59ce493d604d1649bf901c`. If GitHub expires the artifact, rebuild from the tested revision.
- Seven engine tests and two TypeScript model tests passed locally. The separate dense test populated 16,777,216 cells in the Arrow store. This is a storage test only.
- [Browser smoke test](tests/desktop/smoke.py) covers edit, copy, paste, invalid paste rollback, exclusion, history, file round trips and recovery. [Capacity test](tests/desktop/capacity.py) exercises the final cell at 16,777,216 rows and 2,048 groups × 512 replicates plus one label column. It also pastes and recovers 100,000 values. Four repeated capacity runs passed after correcting rapid Home/End scrolling. Run both using the README instructions.
- On a real Windows desktop, install the signed or unsigned build matching the commit under test. Exercise native Save, cancel, overwrite, reopen, file permissions, Excel clipboard and close/relaunch. Verify behavior at 100%, 125% and 150% display scaling. The CI launch check alone does not test these interactions.
- A full project snapshot currently passes through the UI bridge for recovery. Large saves may use substantial memory. Move recovery to background incremental journaling before claiming dense project performance. Record peak memory, scroll frame times and edit-to-paint p95.
- The [architecture model](docs/architecture/model.md) describes the target. Current TS declarations are hand-maintained and restricted to raw tables. Establish shared fixtures, immutable row identity, bounded history memory, schema migrations and typed output validation before adding persisted result nodes. Summary-entry modes are pending.

## Delivery sequence

1. **Phase 1** — Keep the current native shell, schema rules, DAG and virtualized grid working. Fix regressions against the native checklist. No freeform spreadsheet or notebook interface.
2. **Phase 2** — Implement [the worker protocol](docs/architecture/worker.md) over private stdio with JSON-RPC controls and Arrow IPC data. Package Python 3.12 offline. Pass immutable snapshots and release the session lock before compute. Recheck session, inputs, generation and job identity before publishing all tabs. Include timeouts, worker restart, cancellation and reproducible provenance. Implement t-tests, one-way ANOVA, multiple comparisons, normality and ROUT, two-way ANOVA with simultaneous comparisons and REML, linear regression, 4PL/5PL, Michaelis–Menten, restricted custom equations and AICc/F tests. Every algorithm needs pytest references to published data with at least four significant figures and explicit tolerances.
3. **Phase 3** — Build a selectable SVG/Canvas scene with zoom, axes including breaks and logs, error bars, scatter, bar, bubble, violin and box plots. Add point-to-row navigation, an inspector, scalar hooks and significance brackets. Preserve vector geometry for EMF. Avoid off-the-shelf chart libraries.
4. **Phase 4** — Add Contingency, Survival, Parts of Whole, Multiple Variables and Nested schemas. Complete remaining tests, survival curves and models, multivariable regression, PCA, hierarchical models, computed columns, filtering, reshape, transforms and simulation.
5. **Phase 5** — Implement multi-graph layouts, style and pipeline copying, versioned project archives, XLSX and PZFX interchange, native vector clipboard, 1200 DPI publication outputs and [Windows Office interoperability](docs/architecture/office.md). Double-click editing in the supervisor's Prism is the success condition. A picture or an attached file alone does not pass.

## Office dependencies still needed

Obtain synthetic, user-authorized Prism 10 reference projects and matching editable PPTX and DOCX examples. Keep them outside Git. Test with Windows Office and a second PC with Prism 10. The sender may lack Prism. Keep that case in the matrix and report it independently. The [Office addendum](docs/architecture/office.md) explains why XML validation, a CLSID, or a crisp preview alone cannot certify editability. There is no verified Prism ProgID, CLSID or compatible object storage fixture in this project yet.

## Before handing off again

Update this file with the tested commit, actual artifact, commands run, blockers, any changed schemas and the next reproducible task. Keep credentials, private research data, proprietary example projects and build outputs out of this public repository.
