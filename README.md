# Graphy

Graphy is an offline scientific workspace for Windows x64 built with Tauri 2, React 19, TypeScript, Tailwind CSS, Rust and a bundled Python 3.12 statistical worker. Version 0.4.3 completes Phase 4 of the [architecture plan](docs/architecture/workspace.md).

## Try it

The first launch opens a synthetic inhibition study. Switch between **Dose response**, **Cell viability** and **Time course** to see XY, Column and Grouped tables. Click **New table** to enter your own data, **Simulate data** to generate seeded synthetic datasets, **Data tools** to transform, filter or reshape tables, **Analyze** to run offline statistical analyses across all 21 operations, **New graph** to create a selectable vector figure, or open **Settings & updates** to fetch the latest Windows build from GitHub using a fine-grained Personal Access Token.

- Paste a rectangle of tab-separated measurements from Excel, including empty cells. Invalid numeric fields reject the entire paste. Paste into existing columns, with up to 1,048,576 cells per operation. Rows expand as needed.
- Drag or Shift+arrow to select. Press **Ctrl+E** to exclude or reinclude values without erasing them. Plain-text copy includes the raw values, without exclusion flags.
- Click **Analyze** on a Column, Grouped, Nested or XY table to run descriptive statistics, t tests, one-way ANOVA with multiple comparisons, normality & lognormality, ROUT outlier detection, empirical **ROC curve** analysis, **Nested t test / one-way ANOVA** (hierarchical REML mixed-effects model with ICC and Satterthwaite df), two-way ANOVA / REML mixed-effects models, simple linear regression, nonlinear regression (4PL, 5PL, Michaelis–Menten, restricted custom equations), Extra sum-of-squares F test / AICc model comparison, or trapezoidal **Area under curve (AUC)**. Results update reactively when data change and record full reproducible provenance.
- Choose **Contingency** to compare independent groups. Enter a row label and one count per outcome. For 2 × 2 tables, put the exposed or test-positive group first and the positive outcome in the first numeric column. **Analyze** reports Pearson χ², expected counts, two-sided Fisher, relative risk, sample odds ratio and four diagnostic proportions with Wilson intervals. **New graph** defaults to a stacked bar chart.
- Choose **Survival** for right-censored observations. Enter a nonnegative elapsed time followed by 1 for an event or 0 for censoring in the applicable group. Leave other groups blank. **Analyze** produces medians, a life table and log-rank and Gehan–Breslow comparisons when estimable. **New graph** draws Kaplan–Meier steps. Double-click a censor tick to jump to the original status cell.
- Choose **Parts of whole** for named nonnegative amounts. **Analyze** normalizes included values into fractions and percentages. **New graph** draws an interactive vector pie chart with clickable slices.
- Choose **Nested** for hierarchical observations with subcolumns (e.g. subjects or batches) nested inside treatment groups. **Analyze** fits a profiled REML hierarchical mixed model with variance components, ICC, singular-boundary warning, Satterthwaite df and Tukey/Šídák comparisons.
- Choose **Multiple Variables** for one case per row. Paste column names into the first name field and set each type before creating the table. Use **Label** for IDs, **Categorical** for groups and **Continuous** for measurements. **Analyze** offers Pearson and Spearman matrices, principal component analysis (PCA), multiple linear regression, **binary logistic regression** (0/1 outcomes including calculated thresholds, explicit categorical reference levels, odds ratios with CIs, classification matrix, separation diagnostics and interactive SVG ROC curve), **Poisson regression** (incidence rate ratios and overdispersion diagnostics) and **Cox proportional hazards regression** (Breslow partial likelihood, hazard ratios with CIs, LRT/Wald/Score tests and Harrell's C-index).
- In **Multiple Variables**, click **Calculate** to add a live ratio, sum, difference, product, logarithm, normalized percentage, z-score or threshold rule. Choose a calculated cell and click **Edit formula** to change it or remove an unused column. Formulas can use earlier calculations and follow renamed inputs.
- Click **Data tools** on any Data Table (or **Simulate data** in the sidebar) to apply pure-Rust deterministic mathematical transforms (`log10`, `ln`, `log2`, `10^Y`, `exp`, `sqrt`, `1/Y`, `logit`, `probit`, `0–100%`, `Z-score`, baseline subtract, `% of baseline`, or custom expression), multi-rule row filtering (`AND`/`OR`), Wide↔Long table reshaping, or seeded Monte Carlo simulation (XY curves, Gaussian columns, nested clusters, Weibull survival cohorts) with full Undo/Redo.
- Try [the synthetic energy study](examples/Graphy-Calculated-Columns.graphy). Change the first distance from 5 to 2 km. Energy use changes from 8 to 20 Wh/km, the normalized values and budget flags update, and the scatter plot and correlation follow. Press **Ctrl+Z** to restore the original data.
- On Multiple Variables tables, choose **New graph** and pick the X and Y variables in the inspector. Double-click a point to return to the Y cell. PCA and ROC figures appear directly on their result tabs with standalone SVG export.
- Click **New graph** on any Data Table or Result sheet to open the custom vector graph scene (no off-the-shelf chart libraries). Switch between **Bar**, **Stacked bar**, **Pie**, **Box & whisker**, **Violin (KDE)**, **Scatter / XY** and **Bubble** plots; configure Linear, Log10 or Log2 scales, multi-segment axis breaks, SD/SEM/95% CI/Range error bars, series styling, live DAG scalar hooks and significance brackets; double-click any data point or slice (or click **Jump to cell**) to jump straight to its exact row and column in the source Data Table; and export standalone vector `.svg`.
- Open **Settings & updates** to configure the GitHub repository/channel (GitHub Actions Windows CI builds or Releases) and store your fine-grained PAT encrypted locally with Windows DPAPI (never written into `.graphy` files) to check, download, SHA-256 verify, and launch the latest Windows installer.
- Double-click a column header to rename it. Edit a cell by typing, double-clicking or pressing F2. Use **Ctrl+Z** and **Ctrl+Y** for undo and redo.
- **Save project** writes a versioned Graphy JSON file (v3 with calculated columns, v2 otherwise, with support for opening v1 files) with the extension `.graphy`. **Open** restores `.graphy` files (table schemas, data, exclusions, row IDs, analysis definitions, graph definitions and validated result caches) and imports **GraphPad Prism `.pzfx` XML** projects (OneWay, XY, TwoWay, Nested, Survival, Contingency and PartsOfWhole tables with titles and exclusion flags).

This build completes Phase 4 (all 8 Prism table schemas, 21 offline statistical operations, live calculated columns, pure-Rust data wrangling & simulation, and interactive vector graphs). Multi-graph Layouts, Info sheets, Prism/Office OLE/EMF interoperability and publication exports are planned for Phase 5.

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

From `apps/desktop`, run `rustup target add wasm32-unknown-unknown` then `npm run build:web`. Open `web-dist/index.html` in a recent desktop browser. This single file embeds the same Rust engine in a Web Worker. Live Python computation and the native Windows GitHub updater require the Windows desktop app; the browser harness previews cached results and renders interactive Phase 3 vector graphs directly from the WASM engine.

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
python tests/desktop/graph_ui.py
python tests/desktop/phase4_ui.py
python tests/desktop/variables_ui.py
python tests/desktop/formulas_ui.py
python tests/desktop/capacity.py
```

The Python suite verifies all statistical algorithms against published references (NIST StRD, Student 1908, Dobson/PlantGrowth, Shapiro & Wilk 1965, Motulsky & Brown 2006, Crampton/ToothGrowth, Anscombe 1973, Bates & Watts/Puromycin). `cargo test --locked` runs Rust unit tests plus live Rust-to-Python Arrow IPC round-trip, cancellation, timeout, crash-retry and Phase 3 graph lifecycle integration tests. The browser tests exercise the UI against the WebAssembly build, including the last address of a maximum-size sparse table, a 100,000-cell paste, Phase 2 ResultView rendering, Phase 3 vector graphs / point-to-row navigation / DAG scalar hooks and the Settings modal. Packaging CI also bundles the offline Python 3.12 worker, builds the Windows x64 NSIS installer and checks native startup.

## Architecture notes

- [Workspace and runtime](docs/architecture/workspace.md)
- [Data model](docs/architecture/model.md)
- [Planned Python worker](docs/architecture/worker.md)
- [Design examples and acceptance checks](docs/architecture/review.md)

## Continue development

Start with [HANDOVER.md](HANDOVER.md) for the current state, verification evidence and next task. The [Phase 5 Office requirements](docs/architecture/office.md) cover editable Prism objects in Windows PowerPoint and Word.
