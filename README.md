# Graphy

Graphy is an offline scientific workspace for Windows x64 built with Tauri 2, React 19, TypeScript, Tailwind CSS, Rust and a bundled Python 3.12 statistical worker. Version 0.10.0 includes 47 offline analysis operations, 56 curve equations, 12 graph types, graphs of results such as volcano and forest plots, drawing tools, a toolbar for each kind of sheet and graphs in PowerPoint and Word that open Graphy on a double-click.

## Fit your first curve

Open [Misra1a.graphy](examples/Misra1a.graphy) and select **Association curve**. Under **Results**, open **Association · Residuals** to compare observed and fitted responses. Switch the horizontal axis between X and fitted Y, then choose **Make this a graph** to format, arrange or export it.

On your own XY sheet, choose **Nonlinear regression** from the toolbar. Pick an equation and expand **Starting values and constraints** to specify fixed values or bounds. For two or more Y series, use **Global fit** to share one or more fitted parameters across curves. If the data contain outliers, set **Fitting method** to **Robust (Lorentzian)**. Try the [two-curve example](docs/architecture/phase8.md#fit-multiple-curves-together). The [curve-fitting guide](docs/architecture/phase8.md) covers the equations, weighting, shared-parameter comparisons and limits.

## Explore the new tools

Open the [synthetic sensor study](examples/Graphy-Sensor-Study.graphy) in Graphy. It contains four source tables with eight analyses and nine result sheets. It uses generated measurements only.

- Choose **Version B vs A** under Results to inspect 32 row-wise Welch tests. The volcano plot shows the log₂ ratio of group means and the negative log₁₀ of the adjusted P value. Colored points meet the selected threshold. Choose **Change settings** to change the adjustment. **Make this a graph** adds the plot as a sheet.
- Choose **Sensor agreement** to see paired differences, or **Response over time** to switch between the smoothed curve, derivative and integral. **Copy** takes the full table.
- Choose **Paired readings → Analyze**. Search for **Sample size and power** or pick it from **All methods** on the toolbar. For a paired study with a standardized difference of 0.5, two-sided α of 0.05 and target power of 0.8, the required sample is 34 pairs.
- Under **Unit characteristics**, try **PCA parallel analysis**, **Hierarchical clustering** or **K-means clustering**. To run **Three-way and multifactor ANOVA** on a new Multiple Variables sheet, define a continuous response and categorical factors. Include observations in every combination of factor levels.

- Open [the synthetic inhibition study](examples/Graphy-Enzyme-Inhibition.graphy) to see one competitive inhibition model fitted to four curves. It was made with Vmax 100, Km 5 and Ki 4.

See the [method guide](docs/architecture/phase7.md) for assumptions, grouping, missing data and simulation limits.

## Try it

**First time here?** Select **Start tour** on the welcome card. Press **F1** or choose **Guided tours** at any time. The available walkthroughs follow the active sheet. On a table, try **Make your first graph**, then reopen the guides on the graph to explore the inspector.

The first launch opens a synthetic inhibition study. Switch between **Dose response**, **Cell viability** and **Time course** to see XY, Column and Grouped tables. Click **New table** to enter your own data (including `Mean, SD, N`, `Mean, SEM, N`, and `Mean, +Error, −Error` summary subcolumns on XY and Grouped tables), **Simulate data** to generate seeded synthetic datasets, the **Prepare** tools to transform, normalize, filter or reshape tables, **Analyze** to run offline statistical analyses across all 47 operations, **New graph** to create a selectable vector figure, toggle **Sections | Families** in the Navigator to browse or **Duplicate family**, or open **Settings & updates** to fetch the latest Windows build from GitHub using a fine-grained Personal Access Token.

- Paste a rectangle of tab-separated measurements from Excel, including empty cells. Invalid numeric fields reject the entire paste. Paste into existing columns, with up to 1,048,576 cells per operation. Rows expand as needed.
- Drag or Shift+arrow to select and view live **Selection Quick-Stats** (`N`, `Mean`, `SD`, `SEM`, `Median`) in the grid footer, or click **Sort up / Sort down** to sort rows by the active column (with full Undo/Redo). Press **Ctrl+E** to exclude or reinclude values without erasing them. Plain-text copy includes the raw values, without exclusion flags.
- Click **Analyze** on a Column, Grouped, Nested or XY table to run descriptive statistics, t tests, one-way ANOVA with multiple comparisons, normality & lognormality, ROUT outlier detection, empirical **ROC curve** analysis, **Nested t test / one-way ANOVA** (hierarchical REML mixed-effects model with ICC and Satterthwaite df), two-way ANOVA / REML mixed-effects models (including exact sufficient-statistics ordinary Two-Way ANOVA on `Mean, SD, N` and `Mean, SEM, N` tables), simple linear regression, nonlinear regression (dose response, enzyme kinetics, binding, kinetics, peaks, quadratic and restricted custom equations), Extra sum-of-squares F test / AICc model comparison, or trapezoidal **Area under curve (AUC)**. Results update reactively when data change and record full reproducible provenance.
- Choose **Contingency** to compare independent groups. Enter a row label and one count per outcome. For 2 × 2 tables, put the exposed or test-positive group first and the positive outcome in the first numeric column. **Analyze** reports Pearson χ², expected counts, two-sided Fisher, relative risk, sample odds ratio and four diagnostic proportions with Wilson intervals. **New graph** defaults to a stacked bar chart.
- Choose **Survival** for right-censored observations. Enter a nonnegative elapsed time followed by 1 for an event or 0 for censoring in the applicable group. Leave other groups blank. **Analyze** produces medians, a life table and log-rank and Gehan–Breslow comparisons when estimable. **New graph** draws Kaplan–Meier steps. Double-click a censor tick to jump to the original status cell.
- Choose **Parts of whole** for named nonnegative amounts. **Analyze** normalizes included values into fractions and percentages. **New graph** draws an interactive vector pie chart with clickable slices.
- Choose **Nested** for hierarchical observations with subcolumns (e.g. subjects or batches) nested inside treatment groups. **Analyze** fits a profiled REML hierarchical mixed model with variance components, ICC, singular-boundary warning, Satterthwaite df and Tukey/Šídák comparisons.
- Choose **Multiple Variables** for one case per row. Paste column names into the first name field and set each type before creating the table. Use **Label** for IDs, **Categorical** for groups and **Continuous** for measurements. **Analyze** offers Pearson and Spearman matrices, principal component analysis (PCA), multiple linear regression, **binary logistic regression** (0/1 outcomes including calculated thresholds, explicit categorical reference levels, odds ratios with CIs, classification matrix, separation diagnostics and interactive SVG ROC curve), **Poisson regression** (incidence rate ratios and overdispersion diagnostics) and **Cox proportional hazards regression** (Breslow partial likelihood, hazard ratios with CIs, LRT/Wald/Score tests and Harrell's C-index).
- In **Multiple Variables**, click **Formula** to add a live ratio, sum, difference, product, logarithm, normalized percentage, z-score or threshold rule. Choose a calculated cell and click **Edit formula** to change it or remove an unused column. Formulas can use earlier calculations and follow renamed inputs.
- Use the **Prepare** tools on any Data Table (or **Simulate data** in the sidebar) to apply pure-Rust deterministic mathematical transforms (`log10`, `ln`, `log2`, `10^Y`, `exp`, `sqrt`, `1/Y`, `logit`, `probit`, `0–100%`, `Z-score`, baseline subtract, `% of baseline`, or custom expression with live Info `{{Constant}}` hooks), live processing that follows its source (**Transform concentrations**, **Normalize** with Info constant anchors, **Prune rows**, **Transpose X & Y**, **Fraction of total**, **Row statistics** including `Mean, SD, N` / `Mean, SEM, N` summary output), live multi-rule row filtering (`AND`/`OR`), Wide↔Long table reshaping, or seeded Monte Carlo simulation with full Undo/Redo.
- Switch the Navigator to **Families** to inspect each Data Table alongside its linked Green-Grid tables, Results, Graphs and Layouts, click **Duplicate family** to clone an entire analysis/graph pipeline as a blank template for new measurements, or choose **File → Open as template…** to open any saved `.graphy` project with cleared raw cells and intact pipelines.
- Try [the synthetic energy study](examples/Graphy-Calculated-Columns.graphy). Change the first distance from 5 to 2 km. Energy use changes from 8 to 20 Wh/km, the normalized values and budget flags update, and the scatter plot and correlation follow. Press **Ctrl+Z** to restore the original data.
- On Multiple Variables tables, choose **New graph** and pick the X and Y variables in the inspector. Double-click a point to return to the Y cell. **Names on points** labels the cases that stand out.
- Click **New graph** on any Data Table or Result sheet to open the custom vector graph scene (no off-the-shelf chart libraries). Switch between **Bar**, **Stacked bar**, **Pie**, **Box & whisker**, **Violin (KDE)**, **Scatter / XY** and **Bubble** plots; configure Linear, Log10 or Log2 scales, multi-segment axis breaks, SD/SEM/95% CI/Range and asymmetrical `+Error / −Error` error bars, series styling, values linked to results and significance brackets; double-click any data point or slice (or click **Jump to cell**) to jump straight to its exact row and column in the source Data Table; and export standalone vector `.svg`.
- Open **Settings & updates** to configure the GitHub repository/channel (GitHub Actions Windows CI builds or Releases) and store your fine-grained PAT encrypted locally with Windows DPAPI (never written into `.graphy` files) to check, download, SHA-256 verify, and launch the latest Windows installer.
- Double-click a column header to rename it. Edit a cell by typing, double-clicking or pressing F2. Use **Ctrl+Z** and **Ctrl+Y** for undo and redo.
- **Ctrl+S** saves to the same `.graphy` file again. **Ctrl+Shift+S** asks for a new name. Projects with Info sheets, layouts, summary subcolumns, or live Green-Grid derived tables use a compressed v4 document on Windows. Older projects retain JSON v2 or v3, and v1 can still be opened. **Open** restores `.graphy` files (table schemas, data, exclusions, row IDs, analysis definitions, graph definitions and validated result caches) and opens **GraphPad Prism** files (`.prism`, `.prismt`, `.pzfx` and `.xml`). See [Prism files](docs/architecture/prism.md) for what carries over.

- The strip below the toolbar shows the way from **Data** to **Results**, **Graph**, **Layout** and **Office**. The outlined step is the usual next one.
- Insert or delete rows and data sets from the toolbar or the right-click menu. **Ctrl+F** finds and replaces. A replacement that does not fit a column changes nothing.
- **Interpolate unknowns** reads X from a standard curve for every row that has Y and a blank X. **Deming regression**, **Correlation**, **LOWESS and spline curves**, **Simple logistic regression** and **McNemar's test** are under **Analyze** too.
- **Plot a function** draws y = f(x) without data.

## Figures and data exchange

- **Draw** text, lines, arrows, boxes, ellipses and brackets on a graph. Drag to move them, use the handles to resize, press **Delete** to remove.
- **P values** adds brackets from the newest comparison on a Column, Nested or Grouped graph. They follow the result. **As numbers** shows P instead of stars.
- Results draw themselves where a picture helps: volcano, forest, ROC, residual, Q–Q, Bland–Altman, histogram, scree, loading and score plots. **Make this a graph** turns one into a sheet that follows the result and can go to a layout or Office.
- **Right axis** gives a data set its own scale. **Line at…** adds a reference line. **Forest** lays the groups of a Column or Grouped table on their side.

- Click **Import data** to read Excel (`.xlsx`, `.xlsm`, `.xltx`, `.xltm`, `.xls`) or text (`.csv`, `.tsv`, `.txt`, `.dat`, `.asc`, `.prn`). A preview shows the detected separator, decimal mark, titles, table type and replicates before anything is created.
- Click **Export…** on a table to save Excel, CSV, text or Prism `.pzfx` / `.xml`. Prism export can include every table in the project.
- Create an **Info sheet** and add a constant called `Batch`. Create a **Layout**, select one or more graphs, then link the Info sheet and enter `Batch {{Batch}}` as the caption. Drag a panel to move it or drag its corner to resize it.
- Use **Copy style…** on a graph to give other graphs the same look. Use **Change → Repeat this analysis on another table** to copy linked analyses and graphs to a compatible table.
- Choose **Export** for PDF, SVG, EPS, EMF, WMF, PNG, TIFF, JPG or BMP at 100 to 1200 DPI, in RGB, CMYK or grayscale. PNG and TIFF can have a transparent background. For multiple pages choose PDF. For large figures, reduce DPI if the image exceeds 110 million pixels.
- **PowerPoint**, **Word** and **Ctrl+C** place a graph or layout as an editable object. Double-click it in the document to edit it in Graphy. Changes go back into the document. People without Graphy see the picture. **More…** offers a Prism object with the source tables, when Prism is installed, or a plain picture. See [Office](docs/architecture/office.md).
- Click **Feedback** in the top bar to capture a local screenshot of the active dialog, sheet, figure, inspector, or window, redact sensitive regions by dragging, keep history privately on your machine, and export a self-contained `.zip` report.

If you are using Build #12 and see HTTP 415, run the newer Windows installer directly once. Version 0.5.0+ fixes the Actions download request for future updates.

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
python tests/desktop/phase4_complete_ui.py
python tests/desktop/phase5_ui.py
python tests/desktop/feedback_ui.py
python tests/desktop/phase6_ui.py
python tests/desktop/phase7_ui.py
python tests/desktop/phase8_ui.py
python tests/desktop/files_ui.py
python tests/desktop/capacity.py
```

The Python suite checks worked examples, edge cases and published references (NIST StRD, Student 1908, Dobson/PlantGrowth, Shapiro & Wilk 1965, Motulsky & Brown 2006, Crampton/ToothGrowth, Anscombe 1973, Bates & Watts/Puromycin). `cargo test --locked` runs Rust unit tests plus live Rust-to-Python Arrow IPC round-trip, cancellation, timeout, crash-retry and Phase 3 graph lifecycle integration tests. The browser tests exercise the UI against the WebAssembly build, including the last address of a maximum-size sparse table, a 100,000-cell paste, Phase 2 ResultView rendering, Phase 3 vector graphs / point-to-row navigation / DAG scalar hooks and the Settings modal. Packaging CI also bundles the offline Python 3.12 worker, builds the Windows x64 NSIS installer and checks native startup.

To exercise all six Phase 7 SVG views using real saved worker outputs, set `GRAPHY_TEST_EXPORT_DIR` to an empty temporary directory before running both `cargo test --locked -p compute phase7_live_worker_roundtrip` and `python tests/desktop/phase7_ui.py`. The Rust test writes 20 synthetic projects there. The UI test uses the same folder to load the cached results. The browser build alone cannot compute Python results.

## Architecture notes

- [Workspace and runtime](docs/architecture/workspace.md)
- [Data model](docs/architecture/model.md)
- [Python worker](docs/architecture/worker.md)
- [Design examples and acceptance checks](docs/architecture/review.md)

## Continue development

Start with [HANDOVER.md](HANDOVER.md) for the current state, verification evidence and next task. The [Phase 5 Office requirements](docs/architecture/office.md) cover editable Prism objects in Windows PowerPoint and Word.
