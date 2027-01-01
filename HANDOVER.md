# Graphy handover

Updated 1 January 2027 · Windows x64 only · 0.10.0 · Graphs of results

## Start here

Work in [laithsoub/Graphy](https://github.com/laithsoub/Graphy) on `main`. Read this file, [README.md](README.md), [the worker protocol](docs/architecture/worker.md) and [the acceptance checks](docs/architecture/review.md) before changing code. The Windows-only instruction supersedes the original two-platform plan. Do not start another platform build. The WebAssembly target is a browser test harness for the same Rust engine.

Graphy is an offline scientific workspace for schema-constrained experiments. The long-term goal is functional parity with Prism 10. Every project connects Data Tables, Info Sheets, Results, Graphs and Layouts through a directed acyclic graph. Keep selection, focus, scroll, zoom and dialogs out of the serialized project. Preserve the staged delivery order. Finish and verify one working workflow before starting the next.

## Checkpoint · Graphs of results · 0.10.0

**Graphs of results.** A Graph node's `points` input can now be a Result. [result_plots.rs](crates/engine/src/result_plots.rs) turns a stored results tab into a figure, always by column key. `getFigure` serves the same figure to the results page, so the preview and the graph cannot differ. `createGraph` with a result as its source makes the sheet. Add a figure by adding a match arm there, and a case in `phase7_live_worker_roundtrip`. The payload has `schemaKind: "result"`. The previews it replaced were separate drawings, and the volcano plot among them read the wrong columns.

**Graph options.** `rightAxis` on a data set, `guides` (reference lines), `pointLabels` and the `forest` plot type ([forest.ts](apps/desktop/src/graphs/forest.ts)). Brackets can join two data sets within one row through `seriesA` and `seriesB`, which is how P values land on Grouped graphs.

**Equations.** `perSet` and `needs` in [equations.json](sidecar/python/src/graphy_worker/stats/equations.json) describe a constant for each data set or for the whole fit.

**Editing.** Text and number fields commit once, on Enter or on leaving the field ([Fields.tsx](apps/desktop/src/Fields.tsx)). A change to a graph shows at once. Two quick changes used to overwrite each other.

**Known gaps against Prism.** Principal component regression, three-way tables, graphs that Prism itself can edit, and a custom equation with a constant for each data set.

**Verification.** `tests/desktop/result_graphs_ui.py` covers this release. The built app ran every analysis of the three sample tables and made a graph of every figure. Nothing was tested in PowerPoint, Word or Prism.

## Checkpoint · Toolbar, drawing and Office objects · 0.9.0

**Stray errors.** The window had no permission to listen for finished results ([capabilities](apps/desktop/src-tauri/capabilities/default.json)). Every start showed an error and results waited for the next click. Clipboard access through the embedded browser and PowerShell for Office were replaced with direct Windows calls.

**Office.** Graphs are OLE objects that open Graphy. See [office.md](docs/architecture/office.md).

**Toolbar.** [Ribbon.tsx](apps/desktop/src/Ribbon.tsx) has the parts, [Workbench.tsx](apps/desktop/src/Workbench.tsx) and [GraphRibbon.tsx](apps/desktop/src/graphs/GraphRibbon.tsx) the tools, [Flow.tsx](apps/desktop/src/Flow.tsx) the steps from data to slide. `tests/desktop/tools_ui.py` checks that everything fits from 910 to 1920 px. Every tool also has a menu entry.

**Graphs.** Area, before–after, heat map and donut. Drawings are stored in `GraphDefinition.drawings` as fractions of the figure ([drawings.ts](apps/desktop/src/graphs/drawings.ts)). Results name groups by ID, so match them with `placeOf`. The scene keeps overlapping brackets on separate levels.

**Tables.** Rows, data sets, find and replace are engine commands ([edit_table.rs](crates/engine/src/edit_table.rs)). Exclusions and row IDs move with their values.

**Analyses.** 47 operations and 48 equations. [curves.py](sidecar/python/src/graphy_worker/stats/curves.py) has interpolation, Deming, correlation, smoothing, simple logistic and McNemar.

**Verification.** See the commit. The Office objects ran against a test document on Windows, not in PowerPoint or Word.

## Phase 8 checkpoint · Profile-likelihood intervals · 0.8.1

**Reproduce.** Paste the [unfinished dose-response curve](docs/architecture/phase8.md#confidence-intervals) and fit a 4PL with **Already log10**. Top should be at least 44.12 with no upper limit.

**Implementation.** [profile.py](sidecar/python/src/graphy_worker/stats/profile.py) serves individual and global fits. The option `intervals` is `profile` for new fits and `symmetric` for projects saved before 0.8.1. A damped Gauss–Newton refit follows each parameter outward. Every limit is then checked from other starting points and by SciPy's trust-region method. A lower sum of squares found on the way replaces the fit.

**Job limit.** The supervisor now stops a job after 60 seconds without progress. It used to stop after 60 seconds in total.

**Verification.** [Tests](sidecar/python/tests/test_profile_limits.py) match R's `confint` for Puromycin and DNase, and confirm each limit by fixing the parameter there. In 720 simulated fits across six equations, over 97% of finite limits agreed with an independent optimizer. The rest came from nearly undetermined curves, curves with several valleys, or sudden jumps. In 1,500 simulated data sets each for a dose-response curve and a short decay, the 95% intervals held the true value 94.7 to 96.0% of the time. No Prism file with stored curve-fit intervals was available to compare.

**Next reproducible task.** Confidence and prediction bands around fitted curves, then interpolation of unknowns from a standard curve.

## Checkpoint · Checked settings and Prism files · 0.8.0

**One description of every setting.** [options.json](sidecar/python/src/graphy_worker/stats/options.json) lists each option of all 47 operations with its type, limits, choices and when it applies. The [worker](sidecar/python/src/graphy_worker/stats/validate.py) refuses to compute when a setting is missing, invalid or contradictory. [Rust](crates/document/src/options.rs) fills in projects saved before 0.8.0 with the values those versions used. The [Analyze dialog](apps/desktop/src/AnalyzeModal.tsx) is drawn from the same file and says beside **Run analysis** what is still missing. Change the JSON, not three copies.

**Corrected statistics.** Settled by comparing with results stored in openly licensed Prism projects. Those files are not in this repository.

- Mann–Whitney, Wilcoxon, Kruskal–Wallis and Friedman use exact P values with ties ([exact.py](sidecar/python/src/graphy_worker/stats/exact.py)). Dunnett uses quadrature.
- Repeated measures, mixed models and their comparisons follow Prism's error terms and degrees of freedom ([repeated.py](sidecar/python/src/graphy_worker/stats/repeated.py)). The Geisser–Greenhouse correction also covers the interaction, as in current Prism. Files from older Prism versions show an uncorrected interaction P.
- Comparison families, FDR methods, nested ANOVA, survival medians, risk intervals and correlation were rewritten or corrected.
- Results saved by earlier versions stay as they were until the analysis is run again.

**Known differences from Prism.** Far tail P values of Tukey and Dunnett differ in a few cases where independent integration agrees with Graphy. The Geisser–Greenhouse epsilon differs in two real files, for reasons not yet found.

**Prism files.** See [prism.md](docs/architecture/prism.md).

## Phase 8 checkpoint · Robust fitting · 0.7.4

**Reproduce.** Paste the [decay example with one outlier](docs/architecture/phase8.md#fit-data-with-outliers) into an XY table, choose **Nonlinear regression → One-phase decay to a plateau** and set **Fitting method** to **Robust (Lorentzian)**. K should be about 0.709 and Plateau about 2.04. On the Residuals sheet, the point at X = 4 has an Influence near zero.

**Implementation.** The version 1 operation accepts `objective`, either `leastSquares` (the default when missing) or `robust`. `_solve_robust` in the [solver](sidecar/python/src/graphy_worker/stats/nonlinear_regression.py) minimizes the sum of ln(1 + (residual / RSDR)²) and updates RSDR until it settles, following Motulsky & Brown (2006). Individual, global, weighted, fixed and custom fits support it. Robust results leave standard errors, intervals, R², sums of squares, Sy.x, AICc and lack of fit blank, and add an RSDR column and a per-point Influence column. Least-squares tables keep their existing columns. **Compare models** rejects the robust objective.

**Correction to 0.7.3.** Bounded fits in 0.7.3 could stop at their starting values when Y was very small (about 1e-9), because the optimizer's gradient tolerance is absolute. Residuals are now normalized by the size of Y. Use 0.7.4 instead of 0.7.3.

**Verification.** 151 Python tests passed with one Windows-only skip, along with 47 Rust workspace tests, nine frontend tests and the strict TypeScript build. [Robust tests](sidecar/python/tests/test_robust_fit.py) cover a clean control, a contaminated decay, agreement with an independent minimizer, units, weighting and global fits. In 150 simulated 4PL data sets with one outlier, the RMS error of LogEC50 was 0.050 for robust and 0.174 for least squares. Without outliers it was 0.049 and 0.041, so keep least squares for clean data. The Phase 7 and Phase 8 UI scripts passed against the native engine and live worker through a temporary bridge. The WebAssembly target could not be installed in this workspace, so the other Playwright suites were not rerun.

**Next reproducible task.** Add profile-likelihood confidence intervals for least-squares fits as an option beside the current symmetric ones. Start with Misra1a and one dose-response curve with an incomplete top plateau. Report an open limit when the profile never crosses the threshold. ROUT outlier removal for curves can build on the robust fit. Additional equations and publication graph work remain in the Phase 8 roadmap. Editable Prism OLE acceptance remains open separately.

## Phase 8 checkpoint · Fit reliability · 0.7.3

**What was wrong.** Two defects affected least-squares fits up to 0.7.2.

- 4PL fits returned Bottom and Top swapped, with the sign of HillSlope reversed, in 340 of 800 simulated ordinary dose-response curves. The solver also tries a mirrored start that reaches an identical curve, and rounding noise chose between them. The curve and EC50 were unaffected. The mirrored start now has to be measurably better.
- Fits depended on the units of X. SciPy's finite-difference step has an absolute floor near 1.5e-8, larger than a nanomolar EC50 entered in molar. Those fits were flagged ambiguous and lost their intervals, and picomolar potencies entered in molar were wrong by several fold. `_solve` now works in units of the starting values, and `_scaled_svd` checks conditioning with unit columns. Individual, global and shared-parameter comparison fits all use it.

Individual fits that stop at a parameter limit now omit standard errors and intervals and raise `activeBound`, matching global fits. Results saved by earlier versions keep their cached values until the analysis is run again.

**Verification.** [Unit and orientation tests](sidecar/python/tests/test_fit_units.py) compare the same data in several concentration units, individually and globally, and check 80 noisy dose-response curves for orientation.

## Phase 8 checkpoint · Global fits · 0.7.2

[Windows Build #19](https://github.com/laithsoub/Graphy/actions/runs/52952513952) passed for [f87ce6c](https://github.com/laithsoub/Graphy/commit/f87ce6caa31c85ae43f692d52fe694dea64a95f0).

**Reproduce.** In an XY sheet with at least two populated Y series, select **Nonlinear regression** and a built-in equation. Under **Global fit**, select the parameters to estimate jointly. For a test with known answers, see [the common decay example](docs/architecture/phase8.md#fit-multiple-curves-together). Save and reopen. Check both fitted lines, the Global fit diagnostics row and each series' residuals. The separate **Compare models** action retains its shared-vs-individual F test.

**Implementation.** The current version 1 nonlinear regression operation accepts an optional list named `sharedParameters`. An empty list fits independently. The [solver](sidecar/python/src/graphy_worker/stats/nonlinear_regression.py) uses one Jacobian across the observations and maps the covariance back to shared and local parameters. Fixed parameters are excluded from the free parameter count. [Global tests](sidecar/python/tests/test_global_curves.py) cover weights, analytic standard errors, exclusions, bounds and invalid inputs. [The live IPC test](crates/compute/tests/worker_roundtrip.rs) checks two curves after reopen. The solver uses dense arrays and rejects global jobs above 16 million Jacobian entries.

**Verification.** Locally 119 Python tests passed with one Windows-only skip. The production frontend, nine frontend tests and Phase 8 Playwright workflow passed. This restored workspace had an older WebAssembly engine, so native Rust tests and final startup verification run on Windows CI. Build #18 is the previous verified release.

## Phase 8 checkpoint · Curve fitting · 0.7.1

[Windows Build #18](https://github.com/laithsoub/Graphy/actions/runs/52948585594) passed for [49c82a3](https://github.com/laithsoub/Graphy/commit/49c82a320431d1a8692783e059eb93e57cc19822). The [Windows x64 archive](https://github.com/laithsoub/Graphy/actions/runs/52948585594/artifacts/18323057869) contains one unsigned installer. I checked the archive digest, ZIP integrity, installer name and PE header.

- Archive size 87,711,661 bytes · SHA-256 `8058e0f7a849e000f8adaa89e95d633e0af95d61f8ab44433e58aa84453974b7`
- `Graphy_0.7.1_x64-setup.exe` · 87,704,059 bytes · SHA-256 `9d1d2b17ecbd8842d7f1f9e600fc4da35f3aca167aaea725154bf8d7c6e6d0bd`

Windows CI passed 111 Python tests, 45 Rust workspace tests including live IPC, nine frontend tests, the bundled worker check, the Tauri build, six Windows host tests and the native populated-grid launch check. The installer wizard, an upgrade on an existing user machine and live interaction with Office or Prism were outside this CI run.

**Try the fit.** Open [Misra1a.graphy](examples/Misra1a.graphy) and click **Association curve**. Under **Results**, open **Association · Residuals**, then switch from X to fitted Y and export the SVG. **Configure** reopens the equation, weights, replicates and parameter settings. On a new XY table use the **Nonlinear regression** toolbar command. The [fit guide](docs/architecture/phase8.md) covers assumptions and reproduction.

**Implementation.** Eight additional fits bring the catalog to 11 built-in presets. Existing 4PL, 5PL, Michaelis–Menten and restricted custom projects remain supported. The operation count stays at 41. The [shared catalog](sidecar/python/src/graphy_worker/stats/equations.json) supplies both [the desktop picker](apps/desktop/src/EquationPicker.tsx) and [the numerical models](sidecar/python/src/graphy_worker/stats/equations.py). A log-space calculation keeps 5PL finite at extreme supported asymmetry values. The shared-parameter comparison dialog now offers valid names for the selected equation and X scale. The solver still uses least squares and covariance-based intervals.

**Local verification.** 110 Python tests passed with one Windows-only skip. The 45 Rust workspace tests, separate dense store test, nine frontend tests, production and web builds and all 13 Playwright suites passed. The [live transport test](crates/compute/tests/worker_roundtrip.rs) checks NIST Misra1a parameters, sum of squared residuals and 150 linked predictions after save and reopen. [Phase 8 UI](tests/desktop/phase8_ui.py) runs on the checked-in sample or one generated via `GRAPHY_TEST_EXPORT_DIR`. All 11 presets were also checked at 910 × 590.

## Phase 7 checkpoint · 0.7.0

[Windows Build #17](https://github.com/laithsoub/Graphy/actions/runs/52945289204) passed for [3531a14](https://github.com/laithsoub/Graphy/commit/3531a14ddac25c610c03925b97ce84a5522b75f7). The [x64 artifact](https://github.com/laithsoub/Graphy/actions/runs/52945289204/artifacts/18320959020) contains the unsigned installer `Graphy_0.7.0_x64-setup.exe` (87,704,780 bytes). The downloaded ZIP matched GitHub’s digest, passed CRC checks and contained a single PE installer.

- ZIP SHA-256 `da7d61c57b3c13e1bb8d713b738e07b84941c4b774bd51d181cb6f10463b41a1`
- Installer SHA-256 `a3f44db99465704fd1988bfdbd6d0f8908bfd5a2bd45e102381339b98a386ca3`

**Reproduce the workflow.** Open [Graphy-Sensor-Study.graphy](examples/Graphy-Sensor-Study.graphy). Select **Version B vs A** for the volcano plot. It should show 16 rejections among 32 tests with the original Benjamini–Hochberg threshold of 0.05. Try **Sensor agreement**, **Response over time** and **Component selection**. The project includes four synthetic source tables, eight analyses and nine result sheets. All nine opened with a current cache in the browser harness.

**What changed.** The worker and Rust registry now support 41 operations. The [method guide](docs/architecture/phase7.md) lists the 20 additions, supported options and limits. [Exploration](sidecar/python/src/graphy_worker/stats/explore.py), [comparisons](sidecar/python/src/graphy_worker/stats/comparisons.py) and [design](sidecar/python/src/graphy_worker/stats/design.py) share the existing version 1 Arrow roles. The new options and tab IDs travel through existing project fields. No file migration is required. The toolbar now includes an All methods picker for extended catalogs. Analyze includes search and [parameter fields](apps/desktop/src/ParameterFields.tsx). [Result plots](apps/desktop/src/ExplorationPlot.tsx) offer export to standalone SVG.

**Verification.** Locally, 85 Python tests passed with one Windows-only skip. The 44 Rust workspace tests, separate dense store test, nine frontend tests and all 12 Playwright suites passed. Commands included `cargo test --locked`, `cargo test -p store dense_capacity -- --ignored`, `cargo build -p engine --target wasm32-unknown-unknown --release`, `python -m pytest sidecar/python/tests` with the worker source on PYTHONPATH, `npm test`, `npm run build` and Vite web mode. The [live transport test](crates/compute/tests/worker_roundtrip.rs) ran all 20 new operations and verified a save/reopen cycle for each. Set `GRAPHY_TEST_EXPORT_DIR` for the [browser plot checks](tests/desktop/phase7_ui.py) as described in the README. Independent local comparisons matched statsmodels for 119 factorial terms across two to six factors and 60 paired and independent sample-size designs. Windows CI passed 86 Python tests, 44 Rust workspace tests, six native host tests and nine frontend tests. The packaged worker reported 41 operations and exported EMF, PDF, TIFF and Excel. The built executable opened a populated Rust grid and generated the feedback screenshot in WebView2.

**Scope.** The planning tools cover two-sided t designs, two independent binomial groups and seeded batches of pooled two-sample t tests. Factorial ANOVA covers independent, fully crossed designs. The result plots are attached to results. Editable graph-sheet versions belong to the next graphing stage. The Windows job tests launch and capture inside WebView2. Interactive NSIS installation, authenticated update, live Office and licensed Prism comparisons remain unverified. Keep the [Office acceptance matrix](docs/architecture/review.md#phase-5-acceptance--windows-office-and-prism) open.

## Phase 6 checkpoint · 0.6.0

**Verified Windows build** — [Build #16](https://github.com/laithsoub/Graphy/actions/runs/52940041863) succeeded in 14m 06s on [e56af03](https://github.com/laithsoub/Graphy/commit/e56af03e637cefb8b0d62df50545ac8a47e11a7b). The [Windows artifact](https://github.com/laithsoub/Graphy/actions/runs/52940041863/artifacts/18319942465) (`Graphy-Windows-x64`, 87,635,961 bytes) contains the unsigned installer `Graphy_0.6.0_x64-setup.exe` (87,628,382 bytes). The downloaded archive matched GitHub’s SHA-256 digest, passed ZIP CRC integrity checks, and contained one valid PE (`MZ` / `PE\0\0`) executable.

- Archive SHA-256 `8fb54179d86ab22ac68636587c3c5c19252bb5c156d4ae82bc482c021897caf3`
- Installer SHA-256 `b1694faa27b16d56ca585350f4295efd2b2772d3a487c4bb1ae1a43acab89fa7`
- Verification passed: 67 Python tests on Windows (66 passed, 1 Windows-only skipped on Linux), 43 Rust workspace + live Rust-to-Python worker tests, `dense_capacity` benchmark, `wasm32-unknown-unknown` check, `x86_64-pc-windows-msvc` desktop check, Windows updater/archive/feedback host tests, native `graphy.exe` WebView2 startup check, 9 frontend unit tests, and all **11** Playwright browser suites (`smoke`, `analysis_ui`, `graph_ui`, `phase4_ui`, `variables_ui`, `formulas_ui`, `phase4_complete_ui`, `phase5_ui`, `feedback_ui`, `phase6_ui`, `capacity`).

**New in 0.6.0**:
- **Pre-Aggregated Summary Subcolumns (`MeanSdN`, `MeanSemN`, `MeanUpperLower`)**: End-to-end support on `XY` and `Grouped` tables across Rust `document`/`engine`/`compute` Arrow IPC (`SeriesDescriptor.layout`), Python worker (`extract_xy_table` Mean extraction for linear/nonlinear/compare/AUC; exact deterministic sufficient-statistics expansion for ordinary Two-Way ANOVA on `MeanSdN`/`MeanSemN` with clean rejection of `MeanUpperLower` and REML), Grid subheaders (`Mean`/`SD`/`N`, `Mean`/`SEM`/`N`, `Mean`/`+Err`/`-Err`) with active subcolumn role chip, New Table `Subcolumns` picker, and true asymmetrical error bars (`errorLow`/`errorHigh`) in `graph_data.rs` and `graphs/scene.ts`.
- **Live Chainable Green-Grid Derived Tables (`DataTable.derivation`, `crates/engine/src/derived.rs`)**: Pure-Rust read-only numeric result tables wired into the DAG that recompute automatically in topological order whenever their source Data Table or linked Info sheet `{{Constant}}` changes, and can be plotted, analyzed, or chained into further Green-Grid transforms. Visual Prism-green theme, read-only edit guards, and clickable `Source:` jump button in `Grid.tsx`.
- **Group A Data Processing Completion (`processTable` & `DataToolsModal` Process tab)**:
  - `Transform` (live Green-Grid + Info `{{Constant}}` substitution)
  - `TransformConcentrations` (`M`/`mM`/`uM`/`nM`/`pM` → target unit or `log10M`)
  - `Normalize` (`0–100%` or `0–1`, `min`/`firstRow`/`value` & `max`/`lastRow`/`value`, plus Info `{{Constant}}` anchors)
  - `PruneRows` (`everyNth` and `averageBlocks`)
  - `Transpose` (rows ↔ columns preserving headers)
  - `FractionOfTotal` (`column`/`row`/`grand`, fraction or `%`)
  - `RowStatistics` (`mean`, `sd`, `sem`, `median`, `total`, plus `meanSdN`/`meanSemN` summary subcolumns)
  - `Filter` (live AND/OR row filtering)
- **Family Tree Navigator, Duplicate Family & Project Templates**:
  - `duplicateFamily` command atomically cloning a raw Data Table and its entire downstream Family (Green-Grid tables, Analyses, Results, Graphs, single-family Layouts) with `clearData: true` (default) or `false`.
  - `Open { asTemplate: true }` (including native Tauri `openFile` and **File → Open as template…**) clearing raw cells, resetting `projectId`, clearing caches, and recomputing empty derived sheets.
  - Collapsible **Sections | Families** Navigator view toggle (`Sections` default) with one-click **Duplicate family**.
- **Grid Smart Ergonomics**: Undoable **Sort ↑ / ↓** (`sortTable`) and live **Selection Quick-Stats** (`N`, `Mean`, `SD`, `SEM`, `Median`) in the Grid footer.

## Phase 5 checkpoint · 0.5.1

**Verified Windows build** — [Build #15](https://github.com/laithsoub/Graphy/actions/runs/52883231958) succeeded in 12m 51s on [621c113](https://github.com/laithsoub/Graphy/commit/621c1135b350386b8550b33c0a5a6d76e0d070e7). The [Windows artifact](https://github.com/laithsoub/Graphy/actions/runs/52883231958/artifacts/18296462538) (`Graphy-Windows-x64`, 87,556,921 bytes) contains the unsigned installer `Graphy_0.5.1_x64-setup.exe` (87,549,363 bytes). The downloaded archive matched GitHub’s SHA-256 digest, passed ZIP CRC integrity checks, and contained one valid PE (`MZ` / `PE\0\0`) executable.

- Archive SHA-256 `ffc0c84dd6a4a2dfe091b6cc8fa16162a057178b660b40f172fbf14ae99a5e31`
- Installer SHA-256 `4a57b2e55f91f98d104ae392ab6fd9a015c4cdede0d5643e03055fedb6aed0bf`
- Windows CI passed 62 Python tests, 40 Rust workspace + live Rust-to-Python worker tests, 6 desktop host tests (`updater`, `archive`, `feedback`), and 8 frontend tests. The packaged Python 3.12 worker verified EMF, PDF, TIFF and XLSX export. The packaged `graphy.exe` startup check (`GRAPHY_VERIFY_STARTUP=1`) verified the populated Rust-backed grid, two-row ribbon, opened the **Feedback** dialog, and captured a real screenshot of the populated grid inside WebView2.
- Local verification on `621c113` passed 61 Python tests (1 Windows-only Office test skipped on Linux), 40 Rust workspace tests, `cargo test -p store dense_capacity -- --ignored`, `npm test`, `npm run build`, `npm run build:web`, and all **10** Playwright browser suites in `tests/desktop/` (`smoke`, `analysis_ui`, `graph_ui`, `phase4_ui`, `variables_ui`, `formulas_ui`, `phase4_complete_ui`, `phase5_ui`, `feedback_ui`, `capacity`).
- **New in 0.5.1**:
  - **Contextual two-row toolbar & menu bar** (`Workbench.tsx`, `workbench.css`) with sheet navigation (`Previous`/`Next`/`Previous location`), quick sheet search, **Family** linked-sheets switcher, schema-aware Quick Analysis icons, **Paste special** / **Paste transpose** (`Grid.tsx`), and status bar.
  - **Contextual Graph Formatting Ribbon** (`GraphRibbon.tsx`) with live plot type, error bars, data-set symbol color/shape/size/connect-means, font family/size, legend/points/curve/grid toggles, and fit-to-window.
  - **Send to Word** vector picture transfer (`office.py`, `transfer.py`, `transfer.rs`) alongside **Send to PowerPoint** (EMF picture only — native editable Prism OLE remains open per [office.md](docs/architecture/office.md)).
  - **Offline Screenshot Feedback** (`Feedback.tsx`, `feedback.rs`, `feedback.css`, `tests/desktop/feedback_ui.py`): captures the active dialog, sheet, figure, inspector, or full window locally via `modern-screenshot` (excluding token/password fields), supports drag-to-redact with undo, stores reports privately in local IndexedDB (never inside `.graphy` files), and exports a validated `.zip` (`feedback.txt`, `report.json`, optional `screenshot.png`) via native Save dialog.
- The CI launch check runs the compiled executable. Manual NSIS installation, authenticated in-app upgrade (from `0.5.0+`), live Office paste and PowerPoint/Word automation, and opening in Prism 10 remain pending manual Windows desktop verification. See the acceptance matrix below.

**Outstanding Phase 5 task** is the [Office acceptance matrix](docs/architecture/review.md#phase-5-acceptance--windows-office-and-prism). Verify the picture paths (PowerPoint, Word, and clipboard EMF) on a Windows desktop with Office first. Use authorized synthetic Prism fixtures outside Git to test editable transfer independently.

## Phase 5 checkpoint · 0.5.0

**Verified Windows build** — [Build #14](https://github.com/laithsoub/Graphy/actions/runs/52876927888) succeeded on [43ee97e](https://github.com/laithsoub/Graphy/commit/43ee97e7397bc6677148aa1b28c685faab52463c). The [Windows artifact](https://github.com/laithsoub/Graphy/actions/runs/52876927888/artifacts/18293259085) contains the unsigned installer `Graphy_0.5.0_x64-setup.exe` (87,516,926 bytes). The downloaded archive matched GitHub’s SHA-256, passed ZIP integrity checks and contained one PE installer.

- Archive SHA-256 `4759b842a455a9db6e425f58a16d7db7557f9e0d36d1b8255dbc36422bbd9ae7`
- Installer SHA-256 `abc3569340c904221a78931d91053fe8c465dde52e16f8b57182ab76705a3704`
- Windows passed 62 Python tests, 40 Rust workspace tests, 5 desktop host tests and 8 frontend tests. The packaged interpreter exported EMF, PDF, TIFF and XLSX. The built executable opened a populated Rust-backed grid. The separate dense store capacity test passed locally.
- Local commands included `cargo test --locked`, `cargo test -p store dense_capacity -- --ignored`, `cargo check --tests --locked -p graphy --target x86_64-pc-windows-gnu`, `python -m pytest sidecar/python/tests` with the worker on PYTHONPATH, and `npm test`, `npm run build`, `npm run build:web` under apps/desktop. All nine Playwright scripts in tests/desktop passed against the browser harness. Additional checks covered 910, 950, 1100 and 1340 pixel windows, Magic and Wand on independent tables, two linked graphs exported to PDF and reimporting Graphy-generated XY, Column and Grouped XML with exclusions in Graphy.
- The CI launch check runs the compiled app. A manual NSIS install, authenticated in-app upgrade, live Office paste and PowerPoint automation, and opening in Prism 10 have not been verified. See the acceptance matrix below.

This work starts from Neon’s published 0.4.3, `fd57696`. The uncommitted changes in the phone screenshot were unavailable. The 0.4.3 statistical operations and worker calculation identity are unchanged.

- **Guided tours** appear on first launch. Press F1 or use the sidebar to replay. Try the data, graph, result, Info and layout guides on their respective sheets. The final buttons on interactive guides can create a graph or layout in the open project. Dismissing a guide performs no project edits. The welcome preference stays local.
- **Document v4** adds inline Info and Layout payloads. Graph and Info links are regenerated and validated on load. The Windows host saves these projects as a Graphy ZIP v1 with `manifest.json` and `document.json`. Recovery and browser tests use the same JSON content without the archive. Projects without these sheets keep v2 or v3 serialization. Avoid opening v4 projects in earlier builds.
- **Layouts** support labelled, draggable, resizable graph panels, page presets, multiple pages and captions linked to Info constants. Magic copies style. Wand copies analyses and graphs between matching tables. The engine stages both as undoable operations.
- **Table files** uses native dialogs and a separate one-shot bundled worker. Import first-sheet XLSX with cached values or UTF-8 CSV/TSV. Export the active table to Excel or text with exclusions blank, or XY, Column and Grouped data to Prism XML with exclusion flags. Date X and unequal replicate widths are unsupported in the XML writer. XML has no editable graph and has not been certified in Prism 10.
- **Publication** uses SVG, multipage PDF, EPS, EMF, PNG and LZW TIFF. Raster output accepts 300, 600 or 1200 DPI up to 110 million pixels. TIFF supports RGB and CMYK. Check symbols, font substitution, transparency and color before publication. SVG retains the original font requests. Other formats use Helvetica.
- **Office** offers vector picture transfer via Ctrl+C or Graph → Office → Send to PowerPoint. The read-only Prism registry check in Settings supports a local target CLSID. No native Prism object or Office editing claim. See [verification matrix](docs/architecture/office.md).
- **Build #12 updater** used a binary release header for Actions ZIPs, leading to HTTP 415. Install the new Windows installer manually once. Subsequent checks use the appropriate headers and require the exact configured artifact. The default channel compares run numbers and commit IDs.
- **Verification** includes `tests/desktop/phase5_ui.py`, `sidecar/python/tests/test_publication.py`, Rust engine and host tests, and an isolated bundle check for EMF, PDF, TIFF and Excel in Windows CI.

## Phase 4 complete · 0.4.3

- **Multiple Variables regression suite** in [variables.py](sidecar/python/src/graphy_worker/stats/variables.py):
  - **Binary logistic regression (`variables.logistic`)**: 0/1 outcomes (including live calculated threshold columns from 0.4.2), explicit categorical reference-level selection (`references`), log-odds & odds ratios with Wald CIs, McFadden & Tjur $R^2$, LRT $G^2$, case/event/non-event/excluded/missing counts, confusion matrix + classification metrics at configurable cutoff, complete/quasi-complete separation diagnostics, and empirical ROC curve with DeLong & Hanley–McNeil SE + interactive SVG [RocPlot](apps/desktop/src/RocPlot.tsx) with export.
  - **Poisson regression (`variables.poisson`)**: GLM Poisson log-link with incidence rate ratios (IRRs) & CIs, deviance, LRT, and Pearson overdispersion warning ($> 1.5$).
  - **Cox proportional hazards (`variables.cox`)**: Exact Breslow partial likelihood Newton–Raphson solver with hazard ratios & CIs, LRT/Wald/Score tests, Harrell's C-index, monotone-likelihood separation warning, and `removeFormula` delete protection for `time`/`event` selectors.
- **8th Prism schema (`Nested`) & specialized analyses**:
  - `TableSchema::Nested { groups: Vec<Series> }` with Arrow role `nested.v1`, cluster-colored graph rendering, native `.pzfx` import (also covering `Survival`, `Contingency`, `PartsOfWhole`), and **`nested.analyze`** (1D profiled REML hierarchical mixed model, Satterthwaite df, variance components, ICC, singular-boundary warning, Tukey/Šídák comparisons).
  - **`column.roc`** (empirical ROC, Hanley–McNeil & DeLong SE, Wilson CIs, Youden J, `RocPlot` SVG) and **`xy.area_under_curve`** (exact baseline-crossing trapezoidal positive/negative/net AUC, replicate SE, peak table).
  - **Vector `PlotType::Pie` & `PlotType::StackedBar`** in [scene.ts](apps/desktop/src/graphs/scene.ts) (defaulting `PartsOfWhole → Pie`, `Contingency → StackedBar`, `Nested → Bar`).
- **Pure-Rust data wrangling & simulation** in [wrangle.rs](crates/engine/src/wrangle.rs) & [DataToolsModal](apps/desktop/src/DataToolsModal.tsx):
  - `TransformTable` (14 math/scaling/baseline/custom-expression transforms, in-place or derived with live formula recalculation), `FilterTable` (multi-rule AND/OR), `ReshapeTable` (Wide↔Long across Column/Grouped/XY/Nested/Contingency/PartsOfWhole ↔ MultipleVariables), and deterministic SplitMix64 `SimulateData` (`xyCurve`, `columnSamples`, `nestedSamples`, `survivalCohort`) — all 100% `wasm32` compatible with full Undo/Redo while preserving live `FormulaEditor` **Calculate** columns.
- **Local verification (`0.4.3`)**: 49 Python `pytest` tests (including Gehan 1965 Cox PH, balanced REML == cluster-mean ANOVA, logistic OR inversion on explicit reference-level swap, separation diagnostics, ROC AUC, XY baseline-crossing AUC), 38 Rust workspace + live Rust↔Python Arrow IPC tests (including `variables.logistic` on a live calculated threshold column), 8 frontend `model.test.mjs` tests, all 8 Playwright UI suites (`smoke`, `analysis_ui`, `graph_ui`, `phase4_ui`, `variables_ui`, `formulas_ui`, `phase4_complete_ui`, `capacity`), `wasm32-unknown-unknown`, and `cargo check --tests -p graphy --target x86_64-pc-windows-msvc`.

## Phase 4 checkpoint · 0.4.2

- **Live calculated columns** are available under **Multiple Variables → Calculate**. See [the editor](apps/desktop/src/FormulaEditor.tsx), [formula graph](crates/document/src/formulas.rs), [evaluation](crates/engine/src/formulas.rs) and [file semantics](docs/architecture/model.md#live-calculated-columns). Nine operations support arithmetic, logs, normalization, sample z-scores and conditional values. Double-click calculated cells to edit. Remove unused columns from the editor. Source edits, exclusions, undo and redo recalculate dependent values.
- **Try it** with [Graphy-Calculated-Columns.graphy](examples/Graphy-Calculated-Columns.graphy). Edit D1 from 5 to 2. Expect E1 to become 20 and G1 to become 1. Check the linked scatter plot and Pearson results. Enter zero in D1 and expect a division warning, seven valid points and seven complete cases. Undo twice to recover the original eight.
- **Checks** cover [formula and project behavior](crates/engine/src/tests.rs), [real worker, graph and cache consistency](crates/compute/tests/worker_roundtrip.rs) and [UI workflows](tests/desktop/formulas_ui.py). The statistical worker stays at 0.4.1. Formulas run in Rust. Recheck the removal guard if new analysis families introduce other variable selectors.
- Formula projects require Graphy 0.4.2 or newer. The editor offers fixed operations on continuous variables. Free-form expressions, cross-table references and changing raw types after creation remain outside this increment.

## Phase 4 checkpoint · 0.4.1

- **Multiple Variables** is the seventh table type. Set up continuous, categorical and label columns in [VariableEditor](apps/desktop/src/VariableEditor.tsx). Header paste accepts one TSV row. Types are fixed at creation. Rename a header to change its title while retaining the ID. Scatter axes reference two distinct continuous IDs. Switching axes resets the displayed scale and range. Double-click a point to navigate to the correct Y cell.
- **Analysis** now supports Pearson and Spearman matrices with two-sided P values, PCA with selectable standardization and multiple linear regression with categorical predictors. Read the [selection and output contract](docs/architecture/worker.md) and [implementation](sidecar/python/src/graphy_worker/stats/variables.py). The shared complete-case mask only includes selected variables. The [PCA result figures](apps/desktop/src/PcaPlot.tsx) export to SVG. The biplot shows up to 2,000 cases, with full scores available via Copy TSV.
- **Remaining work at 0.4.1** included calculated variables, adding or changing column types after creation, more scatter aesthetics, additional regression families, Nested and the outstanding statistical and wrangling tasks. The file format remains v2. Earlier binaries cannot open projects containing the new schema.
- **Checks** — [Worker numerical references](sidecar/python/tests/test_variables.py), [live case workflow](crates/compute/tests/worker_roundtrip.rs), [UI coverage](tests/desktop/variables_ui.py). The optional `GRAPHY_VARIABLE_DEMO` environment variable points at the synthetic battery endurance demo to exercise cached results and PCA SVG export.

## Phase 4 checkpoint · 0.4.0

This increment follows [f2f5e76](https://github.com/laithsoub/Graphy/commit/f2f5e76) and [Windows build 52793655203](https://github.com/laithsoub/Graphy/actions/runs/52793655203). It adds three vertical workflows to the six available data table types. Save format remains v2. Earlier binaries cannot read the new schema variants.

- **Contingency** uses the Grouped physical layout with one value per outcome, whole counts from 0 to 2,147,483,647 and at least two outcomes. The worker rejects gaps, excluded counts and empty margins. Test with rows X (6, 2) and Y (1, 4). Expect a sample odds ratio of 12 and a two-sided Fisher P of 0.102564. Wilson intervals apply to diagnostic proportions only.
- **Survival** uses elapsed X with single status values per group. Zero means censored, one means event. Missing statuses are absent observations. Tied events use the risk set before any censoring at that time. The SVG view recomputes steps from included rows and links censor ticks to source cells. The worker independently emits the life table, medians and two overall group tests. Singular comparisons are flagged. Comparisons above 128 groups or one million groups × observations are skipped with a warning.
- **Parts of whole** uses one numeric column and row labels. Included positive and zero amounts yield fractions and percentages. Blank or excluded amounts are omitted. Graphs currently show raw values as bars.
- **Open at 0.4.0** — Contingency trend tests and ratio confidence intervals, survival trend tests, hazard ratios, Cox regression, pie/donut/stacked charts, Multiple Variables, Nested and wrangling. Phase 5 remains pending. Do not mark the entire phase complete.
- **Entry points** — [Frequency analyses](sidecar/python/src/graphy_worker/stats/frequencies.py), [survival](sidecar/python/src/graphy_worker/stats/survival.py), [reference tests](sidecar/python/tests/test_phase4.py), [live IPC](crates/compute/tests/worker_roundtrip.rs) and [desktop smoke test](tests/desktop/phase4_ui.py). The three new Arrow input roles are `contingency.v1`, `survival.v1` and `partsOfWhole.v1`. Larger result tables use Arrow attachments. The packaged worker checks all three operation IDs at startup verification.

## What exists

| Area | Entry point | What to know |
| --- | --- | --- |
| Window, commands & updater | [Tauri host](apps/desktop/src-tauri/src/main.rs), [Updater](apps/desktop/src-tauri/src/updater.rs) | Lock-free background compute coordinator claims ready analysis tickets and registers `CancelToken`s atomically under the session lock, releases the lock before Arrow IPC and Python compute, emits `session-updated` events on progress/completion and shuts down the worker cleanly on exit. Local settings (`app_config_dir()/settings.json`, never in `.graphy`) store GitHub repo/channel config and fine-grained PAT encrypted via Windows DPAPI (`CryptProtectData`/`CryptUnprotectData`), attach an explicit `native_tls::TlsConnector` (Windows Schannel) to `ureq`, check latest GitHub Actions Windows builds (`desktop.yml` → `Graphy-Windows-x64`) or Releases, verify SHA-256 + PE `MZ` header without forwarding `Authorization` on CDN redirects, and optionally launch the NSIS installer. Native Open dialog supports `.graphy` and `.pzfx`. |
| Contracts | [Shared types](contracts/types.ts), [fixtures](contracts/fixtures/worked_example_project.json) | Shared `ProjectDocument`, `GraphDefinition`, raw table and worker protocol JSON fixtures validated in both Rust (`document`, `compute`) and TypeScript (`apps/desktop/tests/model.test.mjs`). |
| Document | [Rust types](crates/document/src/lib.rs), [operations](crates/document/src/operations.rs), [results](crates/document/src/results.rs), [graphs](crates/document/src/graphs.rs) | Data, Info, Analysis, Result, Graph and Layout payloads, strict DAG role checks, versioned 15-operation registry, typed result tab validation, exact output-path resolution (`["scalars", "control", "mean"]`), and validated `GraphDefinition` (Office points `widthPt × heightPt`, `PlotType`, `ErrorBarMode`, `AxisScale`, `AxisBreak`, `SeriesStyle`, `ScalarHookSpec`, `SignificanceBracketSpec`). |
| Data | [Arrow store](crates/store/src/lib.rs) | Sparse 512-row Arrow chunks with number, date or UTF-8 data, separate exclusion bitmap, compact run-length `RowIndex` (immutable `r1..rN` IDs in O(1) memory for 16M rows) and shared-buffer memory accounting. |
| Commands & scheduling | [Session](crates/engine/src/lib.rs), [Prism XML importer](crates/engine/src/pzfx.rs), [Graph data](crates/engine/src/graph_data.rs), [Scheduler](crates/engine/src/scheduler.rs) | Atomic TSV paste, edits, exclusions, undo/redo (capped at 80 steps and 64 MiB unique Arrow blocks), `.graphy` v1→v2 migration (`definitions`, `graphDefinitions`, `rowIndices`, validated `caches`), pure-Rust GraphPad Prism `.pzfx` import (`OneWay`, `XY`, `TwoWay`, `<TableSequence>`, formatted titles, `<d Excluded="1">` and `*` exclusions), session-token rotation on open/new, delete protection with optional cascade, lock-free analysis job dispatch, and `createGraph` / `updateGraph` / `getGraphData`. |
| Rust worker transport | [Compute crate](crates/compute/src/lib.rs) | Wire Format v1 framing (`J`/`B`/`E` frames, 8 MiB frame cap, 128 MiB memory budget), strict JSON-RPC 2.0 validation, Arrow IPC encoding for seven table roles and `result_table.v1` decoding, SHA-256 input fingerprinting, stderr path/value redaction, `worker.hello` handshake, cancellation with grace-period reaping, timeouts and single-retry crash recovery. |
| Python 3.12 sidecar | [Worker server](sidecar/python/src/graphy_worker/server.py), [stats](sidecar/python/src/graphy_worker/stats/__init__.py) | Locked Python 3.12 (`numpy 2.6.0`, `scipy 1.18.1`, `pyarrow 27.0.0`, `statsmodels 0.15.0`), binary stdio (`msvcrt.setmode` on Windows, `sys.stdout` redirected to `stderr`), responsive control reader + compute thread covering all 9 Phase 2 statistical families plus 6 Phase 4 operations. |
| Phase 3 Vector Graphs | [Vector scene](apps/desktop/src/graphs/scene.ts), [GraphView](apps/desktop/src/graphs/GraphView.tsx), [GraphInspector](apps/desktop/src/graphs/GraphInspector.tsx) | Zero off-the-shelf chart libraries. Deterministic pure-TypeScript `buildVectorScene` emits Office-point vector primitives (`rect`, `line`, `circle`, `polygon`, `path`, `text`, clip rect) for Scatter, Bar, Box, Violin (KDE), and Bubble plots with Linear/Log10/Log2 scales, multi-segment axis breaks (`//`), error bars (`SD`, `SEM`, `95% CI`, `Range`), beeswarm point overlays, linked regression curves + 95% bands, DAG scalar hooks, significance brackets, zoomable SVG viewport (`50%–300%` + Fit + `Ctrl+Wheel`), object selection rings, point-to-row navigation (click Jump or double-click point → focuses exact cell in `Grid`), and standalone `.svg` export preserving exact EMF-ready geometry. |
| UI & Settings | [Main window](apps/desktop/src/main.tsx), [Grid](apps/desktop/src/Grid.tsx), [AnalyzeModal](apps/desktop/src/AnalyzeModal.tsx), [ResultView](apps/desktop/src/ResultView.tsx), [SettingsModal](apps/desktop/src/SettingsModal.tsx) | React 19, strict TypeScript and Canvas2D. Data tables, Results and Graphs families are active in the Navigator; Settings & Updates modal configures GitHub repo/channel/fine-grained PAT and downloads/runs updates. |
| Packaging & CI | [Windows workflow](.github/workflows/desktop.yml), [Worker bundler](scripts/bundle_windows_worker.py) | Runs `pytest`, live Rust↔Python `cargo test --locked`, `npm test`, bundles official embeddable Python 3.12 + locked `win_amd64` wheels into `apps/desktop/src-tauri/resources/worker/`, builds the Windows x64 NSIS installer and runs the `GRAPHY_VERIFY_STARTUP=1` launch check. |

Info sheets and Layouts remain empty for Phases 4–5. The `.graphy` format uses v3 when formulas exist and otherwise writes v2 (storing `definitions`, `graphDefinitions`, `rowIndices` and validated `caches`) while retaining full backward-compatible loading of Phase 1 (`fileVersion: 1`) files. Never rename a Graphy file to a Prism extension.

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

- **0.4.2 Windows x64 verified** — [f227903](https://github.com/laithsoub/Graphy/commit/f2279031e4a0f48b3bbca21af44c3f44322331c4) passed [Windows run 52833185969](https://github.com/laithsoub/Graphy/actions/runs/52833185969). All 85 tests passed across 41 Python, 35 Rust workspace, 7 frontend and 2 updater tests. The offline Python 3.12.10 worker reported 15 operations. Native launch and the populated grid check passed.
  - [Graphy-Windows-x64 archive](https://github.com/laithsoub/Graphy/actions/runs/52833185969/artifacts/18274259801) · 73,354,949 bytes · SHA-256 `38e7ca334eacc5b46e112da12baec2cb95bae180e7dc4159d4e7018a2b2ad66b` matched the download.
  - `Graphy_0.4.2_x64-setup.exe` · 73,351,745 bytes · SHA-256 `aabfec4785b872fd414ba68363371194bd93817f50d5ca4da9bf386ab9cc99b7`. Verified the archive contents and executable header. The installer is unsigned. Manual installation on a clean Windows desktop is pending.
- **0.4.2 local verification** — The separate dense capacity test and seven browser workflows passed, including `python tests/desktop/formulas_ui.py`. A separate comparison against Python math and statistics checked 108,000 results across 12,000 synthetic rows, including missing values, zeros and exclusions, with absolute and relative tolerances of 1e-12. Undo followed by redo and save followed by reopen produced identical TSV data. The formula dialog and toolbar fit the tested widths from 910 to 1,340 pixels at 590 pixels high.

- **0.4.1 Windows x64 verified** — [f159e98](https://github.com/laithsoub/Graphy/commit/f159e9877380a4963d3397bc4dbedef0d0c94f5b) passed [Windows run 52828968202](https://github.com/laithsoub/Graphy/actions/runs/52828968202). All 79 tests passed across 41 Python, 29 Rust workspace, 7 frontend and 2 updater tests. The offline worker reported 15 operations. Native startup with a populated grid passed.
  - [Graphy-Windows-x64 archive](https://github.com/laithsoub/Graphy/actions/runs/52828968202/artifacts/18273482356) · 73,281,418 bytes · SHA-256 `c16ff1f8b0a3ddb78ed8316edab76b9acac3105a744bc0b4ea6f10fbbb1feddd` matched the download.
  - `Graphy_0.4.1_x64-setup.exe` · 73,278,212 bytes · SHA-256 `dd6399deca624d6d02cfc35e45c78d7aa619f722c20bff90781589b5fae8eec8`. Archive integrity and PE signature bytes verified. The installer remains unsigned. Manual installation on a clean Windows desktop is pending.
- **0.4.1 local verification** — The separate dense capacity test and all six browser workflows passed, including validation of three exported PCA SVG files from cached worker results. Independent checks on 100 synthetic datasets matched the correlation matrices, PCA eigenvalues and reconstruction, regression coefficients and residuals. A 10,000-case PCA preserved the full sequence of row IDs in the Arrow score attachment.

- **0.4.0 Windows x64 verified** — [30de515](https://github.com/laithsoub/Graphy/commit/30de5154d69b19e8481cf342ddbc2336b65397eb) passed [Windows run 52824768446](https://github.com/laithsoub/Graphy/actions/runs/52824768446). The job passed 34 Python tests, 27 Rust workspace tests, 6 frontend tests and 2 updater tests. It bundled the offline worker and launched the native app with the populated-grid check.
  - [Graphy-Windows-x64 archive](https://github.com/laithsoub/Graphy/actions/runs/52824768446/artifacts/18272586126) · 73,240,623 bytes · SHA-256 `d587940d2d401ca20bcc273c739a6e6dadaaa3e3c3eea00ef30b05be19eadddc` matched the download.
  - `Graphy_0.4.0_x64-setup.exe` · 73,237,447 bytes · SHA-256 `e2f8494b86e863f90e698afd9843a8218f3d08495d4716bc11bf925c3cac14d7`. Verified archive integrity and PE header. The installer remains unsigned. Interactive installation on a clean Windows desktop is still pending.

- **0.4.0 local verification** — 34 Python tests, 27 Rust workspace tests including live worker transport, the separate dense capacity test and 6 frontend tests passed. Desktop and browser bundles built successfully. All five Playwright scripts passed, including the new clipboard, analysis selection, censor toggle and source-cell navigation checks. Independent checks against SciPy on 500 seeded datasets with ties and censoring matched the life table and log-rank results.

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
  - Install `Graphy_0.4.2_x64-setup.exe` from its Windows CI run on a Windows x64 PC without system Python and test calculated columns, case analyses and graph controls, PZFX import, offline Column/Grouped/XY analyses, vector graph zoom/inspector/point-to-row navigation, Settings → fine-grained PAT storage & GitHub Actions update check/download, native Save/Open dialogs, Excel clipboard and 100%/125%/150% DPI scaling.
- **Outstanding performance/model items carried forward**:
  - Recovery still passes a full JSON snapshot through the UI bridge; move recovery to background incremental journaling and record peak memory, scroll frame times and edit-to-paint p95 before claiming dense-project save performance.

## Delivery sequence

1. **Phase 1 (Complete)** — Native shell, schema rules, DAG and virtualized grid. Keep Phase 1 tests passing.
2. **Phase 2 (Complete; Windows CI run 52784589086 green)** — Private stdio worker protocol v1 (`J`/`B`/`E` + Arrow IPC), offline Python 3.12 packaging, lock-free immutable snapshots, session/generation/input/job rechecks, cancellation/timeout/restart/provenance, and all 9 statistical families with published-reference `pytest` suites.
3. **Phase 3 (Complete, Windows build 0.3.1 passed)** — Custom selectable SVG vector graph scene (zero chart libraries) with zoom, linear/log10/log2 axes, multi-segment axis breaks, error bars, scatter/bar/bubble/violin/box plots, point-to-row navigation, inspector, live DAG scalar hooks, significance brackets, EMF-preserving physical-point geometry, and Settings menu GitHub updater with Windows DPAPI-encrypted fine-grained PAT support.
4. **Phase 4 (Complete)** includes the eight table types, additional models, formulas, filtering, reshape, transforms and simulation.
5. **Phase 5 (In progress)** has the 0.5.0 and 0.5.1 features above. Editable [Windows Office interoperability](docs/architecture/office.md) remains open.
6. **Phase 6 (Complete · 0.6.0 · Windows Build #16 verified)** — Pre-aggregated summary subcolumns (`MeanSdN`, `MeanSemN`, `MeanUpperLower`) with asymmetrical error bars, live chainable Green-Grid derived tables, full Group A Data Processing (with Info `{{Constant}}` live hooks), Family Tree Navigator, one-click Duplicate Family, Open as Template, Grid Sort ↑/↓, and live Selection Quick-Stats.
7. **Phase 7 (0.7.0 · Windows Build #17 verified) · Expanded Biostatistics, Screening & Experimental Design** — Group B exploration & clustering (Frequency Distribution, Smooth/Differentiate/Integrate, Observed vs. Expected, Stack of P Values, PCA Parallel Analysis, QQ Plots, Hierarchical & K-Means Clustering); Group D comparisons & screening (row-by-row Multiple t Tests / Nonparametric + Volcano Plot, Three-Way & Multifactor N-Way ANOVA, Ratio paired t, Two-sample KS, Friedman, Games-Howell/Tamhane T2/Dunnett T3/Dunn's, effect sizes, Contingency χ² for trend); Group E/F clinical & survival extensions (Bland–Altman, Log-rank for trend, MH/log-rank Hazard Ratios, Number at Risk); Group G experimental design (Sample Size & Power Analysis, Simulate 2×2 Contingency, Monte Carlo Batch Simulation).
8. **Phase 8 (in progress since 0.7.1 · target 0.8.0) · 105+ Curve Fitting Library & Publication Graphing Engine** — Pharmacology/Biochemistry/Receptor Binding/Kinetics/General equation library, robust Lorentzian fitting, global parameter sharing, asymmetrical profile-likelihood CIs, residual diagnostics, Interpolate Standard Curve, Deming Model II regression, Spline/LOWESS, Plot a Function, Simple Logistic Regression, VIF/interactions; zero-dependency SVG Before–After, Estimation, Volcano, Heatmap+Dendrogram, Truncated Violin, Donut, Floating Bar, Area, QQ & Bland–Altman plots; `ln`/`probit` scales, 3-segment breaks, publication themes, and Layout image/callout drawing tools.
9. **Phase 9 (Planned · 0.9.0) · Open `.prism` FAIR Archive, Inbound Excel Linking & Batch Scripting CLI** — Read/write `.prism` CSV+JSON ZIP archives + `.pzfx` Info sheet import, live inbound `.xlsx`/`.csv`/`.txt` links with change detection & cascade refresh, and `.pzc`-inspired headless/GUI batch automation CLI.
10. **Phase 10 (Planned · 1.0.0) · Native Windows COM/OLE Server & Companion Web Viewer** — Local Windows COM/OLE server (`ole32.dll` `TYMED_ISTORAGE` + `CF_ENHMETAFILE`) for round-trip Word/PowerPoint editing plus a WASM-backed read-only web viewer for `.graphy`/`.prism` projects.

## Office dependencies still needed

Obtain synthetic, user-authorized Prism 10 reference projects and matching editable PPTX and DOCX examples. Keep them outside Git. Test with Windows Office and a second PC with Prism 10. The sender may lack Prism. Keep that case in the matrix and report it independently. The [Office addendum](docs/architecture/office.md) explains why XML validation, a CLSID, or a crisp preview alone cannot certify editability. There is no verified Prism ProgID, CLSID or compatible object storage fixture in this project yet.

## Before handing off again

Update this file with the tested commit, actual artifact, commands run, blockers, any changed schemas and the next reproducible task. Keep credentials, private research data, proprietary example projects and build outputs out of this public repository.
