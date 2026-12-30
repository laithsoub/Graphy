# Graphy

Graphy is an offline scientific table editor for Windows x64 built with Tauri 2, React 19, TypeScript, Tailwind CSS and Rust. The first release covers Phase 1 of the [architecture plan](docs/architecture/workspace.md).

## Try it

The first launch opens a synthetic inhibition study. Switch between **Dose response**, **Cell viability** and **Time course** to see XY, Column and Grouped tables. Click **New table** to enter your own data or use the new project icon next to **Open** to start with a blank workspace.

- Paste a rectangle of tab-separated measurements from Excel, including empty cells. Invalid numeric fields reject the entire paste. Paste into existing columns, with up to 1,048,576 cells per operation. Rows expand as needed.
- Drag or Shift+arrow to select. Press **Ctrl+E** to exclude or reinclude values without erasing them. Plain-text copy includes the raw values, without exclusion flags.
- Double-click a column header to rename it. Edit a cell by typing, double-clicking or pressing F2. Use **Ctrl+Z** and **Ctrl+Y** for undo and redo.
- **Save project** writes a versioned Graphy JSON file with the extension `.graphy`. **Open** restores the table schemas, data and exclusions. The local recovery snapshot is a convenience for the last workspace. Save a separate project file for durable storage.

This build supports raw observations and replicate subcolumns. Info sheets, statistical results, graphs and layouts are reserved in the Navigator for later stages. Prism files, Python statistics and publication exports are outside this build.

## Run the desktop app

Install stable Rust, Node.js 22.18+ and the [Tauri platform prerequisites](https://v2.tauri.app/start/prerequisites/). From the repository root run the following.

```sh
cd apps/desktop
npm ci
npm run tauri -- dev
```

The npm pre-script generates icons from the repository SVG. Use `npm run tauri -- build --bundles nsis` on Windows. Builds are unsigned unless you supply signing credentials.

## Offline browser build

From `apps/desktop`, run `rustup target add wasm32-unknown-unknown` then `npm run build:web`. Open `web-dist/index.html` in a recent desktop browser. This single file embeds the same Rust engine in a Web Worker. Clipboard and recovery availability depend on browser permissions. Standard keyboard paste works without granting programmatic clipboard access.

## Tests

Run from the repository root after installing the frontend dependencies.

```sh
cargo test --locked
cargo test -p store dense_capacity -- --ignored
npm --prefix apps/desktop test
npm --prefix apps/desktop run build:web
python -m pip install playwright
python -m playwright install chromium
python tests/desktop/smoke.py
python tests/desktop/capacity.py
```

The capacity test exercises 16,777,216 populated cells in the store. A separate sparse test checks the last cell at 2,048 groups × 512 replicates. These tests do not measure end-to-end rendering or save times. The browser tests exercise the UI against the WebAssembly build, including the last address of a maximum-size sparse table and a 100,000-cell paste. Packaging CI also launches the native app and checks that the grid displays a value. Native file dialogs need separate manual testing.

## Architecture notes

- [Workspace and runtime](docs/architecture/workspace.md)
- [Data model](docs/architecture/model.md)
- [Planned Python worker](docs/architecture/worker.md)
- [Design examples and acceptance checks](docs/architecture/review.md)

## Continue development

Start with [HANDOVER.md](HANDOVER.md) for the current state, verification evidence and next task. The [Phase 5 Office requirements](docs/architecture/office.md) cover editable Prism objects in Windows PowerPoint and Word.
