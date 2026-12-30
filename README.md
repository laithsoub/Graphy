# Graphy

Graphy is an offline scientific workspace for Windows x64 built with Tauri 2, React 19, TypeScript, Tailwind CSS, Rust and a bundled Python 3.12 statistical worker. The current build covers Phases 1 and 2 of the [architecture plan](docs/architecture/workspace.md).

## Try it

The first launch opens a synthetic inhibition study. Switch between **Dose response**, **Cell viability** and **Time course** to see XY, Column and Grouped tables. Click **New table** to enter your own data, **Analyze** to run offline statistical analyses, or use the new project icon next to **Open** to start with a blank workspace.

- Paste a rectangle of tab-separated measurements from Excel, including empty cells. Invalid numeric fields reject the entire paste. Paste into existing columns, with up to 1,048,576 cells per operation. Rows expand as needed.
- Drag or Shift+arrow to select. Press **Ctrl+E** to exclude or reinclude values without erasing them. Plain-text copy includes the raw values, without exclusion flags.
- Click **Analyze** on a Column, Grouped or XY table to run descriptive statistics, t tests, one-way ANOVA with multiple comparisons, normality & lognormality, ROUT outlier detection, two-way ANOVA / REML mixed-effects models, simple linear regression, nonlinear regression (4PL, 5PL, Michaelis–Menten, restricted custom equations) or Extra sum-of-squares F test / AICc model comparison. Results update reactively when data change and record full reproducible provenance.
- Double-click a column header to rename it. Edit a cell by typing, double-clicking or pressing F2. Use **Ctrl+Z** and **Ctrl+Y** for undo and redo.
- **Save project** writes a versioned Graphy JSON file (`fileVersion: 2`, backward-compatible with v1) with the extension `.graphy`. **Open** restores table schemas, data, exclusions, row IDs, analysis definitions and validated result caches.

This build supports raw observations, replicate subcolumns and offline statistical Result sheets. Info sheets, interactive vector graphs, multi-graph layouts and Prism/Office exports are planned for Phases 3–5.

## Run the desktop app

Install stable Rust, Python 3.12, Node.js 22.18+ and the [Tauri platform prerequisites](https://v2.tauri.app/start/prerequisites/). From the repository root run the following.

```sh
python -m pip install --no-deps -r sidecar/python/requirements-lock.txt
python scripts/bundle_windows_worker.py   # Windows x64 offline worker bundle (for installer builds)
cd apps/desktop
npm ci
npm run tauri -- dev
```

The npm pre-script generates icons from the repository SVG. Use `npm run tauri -- build --bundles nsis` on Windows. Builds are unsigned unless you supply signing credentials.

## Offline browser build

From `apps/desktop`, run `rustup target add wasm32-unknown-unknown` then `npm run build:web`. Open `web-dist/index.html` in a recent desktop browser. This single file embeds the same Rust engine in a Web Worker. Live Python computation requires the native Windows desktop app; the browser harness previews cached results in `.graphy` files.

## Tests

Run from the repository root after installing Python 3.12 and frontend dependencies.

```sh
PYTHONPATH=sidecar/python/src python -m pytest -v sidecar/python/tests
cargo test --locked
cargo test -p store dense_capacity -- --ignored
npm --prefix apps/desktop test
npm --prefix apps/desktop run build:web
python -m pip install playwright
python -m playwright install chromium
python tests/desktop/smoke.py
python tests/desktop/analysis_ui.py
python tests/desktop/capacity.py
```

The Python suite verifies all statistical algorithms against published references (NIST StRD, Student 1908, Dobson/PlantGrowth, Shapiro & Wilk 1965, Motulsky & Brown 2006, Crampton/ToothGrowth, Anscombe 1973, Bates & Watts/Puromycin). `cargo test --locked` runs Rust unit tests plus live Rust-to-Python Arrow IPC round-trip, cancellation, timeout and crash-retry integration tests. The browser tests exercise the UI against the WebAssembly build, including the last address of a maximum-size sparse table, a 100,000-cell paste and Phase 2 ResultView rendering. Packaging CI also bundles the offline Python 3.12 worker, builds the Windows x64 NSIS installer and checks native startup.

## Architecture notes

- [Workspace and runtime](docs/architecture/workspace.md)
- [Data model](docs/architecture/model.md)
- [Planned Python worker](docs/architecture/worker.md)
- [Design examples and acceptance checks](docs/architecture/review.md)

## Continue development

Start with [HANDOVER.md](HANDOVER.md) for the current state, verification evidence and next task. The [Phase 5 Office requirements](docs/architecture/office.md) cover editable Prism objects in Windows PowerPoint and Word.
