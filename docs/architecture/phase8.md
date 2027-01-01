# Phase 8 · Curve fitting in Graphy 0.10.0

## Fit a curve

Open an XY table and choose **Nonlinear regression** on the toolbar. Select an equation and check the formula. For 4PL or 5PL, choose **Log10 X** only when the table already contains log₁₀ concentrations. Changing the graph axis does not transform the data sent to the solver.

Expand **Starting values and constraints** to set an initial estimate, a lower or upper limit, or a fixed value. Blank fields use the automatic estimates and model defaults. A fixed parameter stays constant throughout the fit. Leave at least one free parameter. Changing the equation or X scale in the dialog resets the parameter fields.

Choose whether to fit individual observations or the mean at each row. With unequal numbers of replicates, those choices can give different results. The default objective gives each included point equal weight. The 1/Y option requires positive observations. The 1/Y² option requires nonzero observations.

## Built-in equations

| Family | Saved ID | Parameters | Interpretation |
| --- | --- | --- | --- |
| Dose response | `fourPL` | Bottom, Top, EC50, HillSlope | Symmetric response about the half-response concentration on a log concentration axis |
| Dose response | `fivePL` | Bottom, Top, EC50, HillSlope, S | Asymmetry controlled by S. The response at EC50 stays halfway between Bottom and Top |
| Enzyme kinetics | `michaelisMenten` | Vmax, Km | Rate approaches Vmax and reaches half the maximum at Km |
| Kinetics | `associationZero` | Plateau, K | Starts at zero and approaches Plateau |
| Kinetics | `onePhaseDecay` | Y0, Plateau, K | Starts at Y0 and approaches a fitted plateau |
| Kinetics | `decayZero` | Y0, K | Starts at Y0 and decays toward zero |
| Receptor binding | `oneSiteBinding` | Bmax, Kd | Saturable specific binding |
| Receptor binding | `oneSiteTotal` | Bmax, Kd, NS | Specific binding plus a linear nonspecific component NS × X |
| Peaks | `gaussianPeak` | Baseline, Amplitude, Center, Sigma | Gaussian with a fitted constant baseline and signed height |
| Peaks | `lorentzianPeak` | Baseline, Amplitude, Center, HWHM | Lorentzian with a fitted half-width at half-maximum |
| Polynomial | `quadratic` | A, B, C | A + B × X + C × X² |

Both dose-response equations use LogEC50 with logged X. Existing IDs `4pl` and `5pl` remain readable. The restricted custom expression parser remains separate. All kinetics and receptor binding presets expect nonnegative X. The peak and polynomial equations accept signed X. The solver allows signed amplitudes and plateaus, so check that fitted values are physically meaningful for the experiment.

## Review a result

Open [Misra1a.graphy](../../examples/Misra1a.graphy). This project contains the 14 observations used in the repository's NIST StRD Misra1a reference test. The results are cached with a link to the source table.

1. Select **Association · Best-fit parameters**. Plateau should be approximately 238.942129 and K approximately 0.00055015643. The unweighted residual sum of squares is about 0.12455139.
2. Select **Association curve**. Its 150 fitted points span the measured X range. The fitted plateau lies beyond the observed responses.
3. Select **Association · Residuals**. Positive residuals mean the observation exceeded the prediction. Inspect the pattern relative to zero, then change the horizontal axis from X to **Fitted Y**. **SVG** saves the displayed plot. The numerical table still includes all residuals when a sample exceeds the 10,000-point interactive plot limit.
4. Choose **Configure** to change the fit. On Windows, fix Plateau to 239 and choose **Save & recompute**. The parameter status changes to Fixed. Clear the fixed value and recompute to restore the unconstrained fit.

## Fit multiple curves together

Paste these three numeric columns into an XY table with two single-value Y series.

| Time | A | B |
| --- | --- | --- |
| 0 | 10 | 18 |
| 1 | 6 | 10 |
| 2 | 4 | 6 |
| 3 | 3 | 4 |
| 4 | 2.5 | 3 |
| 5 | 2.25 | 2.5 |

Choose **Nonlinear regression → One-phase decay to a plateau**. Under **Global fit**, select **K** and **Plateau**. Leave **Y0** unchecked so each series can start at its own value. Choose **Run analysis**. The parameter sheet shows the shared rate of approximately 0.693147 and plateau of 2. The two starting values are 10 and 18. The graph displays two curves, each over its own observed X range.

The 12 observations determine four free parameters, leaving eight residual degrees of freedom. The **Global fit** diagnostics row reports the pooled sum of squares, residual degrees of freedom, Sy.x and AICc. Individual rows report each series' contribution to the objective. Standard errors use the joint Jacobian with global residual variance and are omitted when the fit is ill-conditioned or hits a bound. Profile intervals refit all the curves together, so 50 curves take about half a minute.

Sharing is available for built-in equations. Give each Y series a distinct title. Fixing a parameter removes it from the sharing controls. Leave all boxes unchecked to fit independent curves. Changes to the equation or X scale reset sharing. An observation excluded in one series still contributes to the other series if it is included there.

For two or more Y series, **Compare models → Shared parameter vs. individual curves** offers the parameter names for the selected equation. The dialog tests one shared parameter at a time. This is a model comparison.

## Confidence intervals

New fits use **profile likelihood** intervals, set under **More options → Confidence intervals**. Graphy holds one parameter at a trial value, fits all the others again, and keeps every value whose sum of squares stays below SSE × (1 + t² / df). This is the F test for fixing that parameter.

- The two sides can have different lengths, which is normal for EC50, rate constants and plateaus.
- EC50 and LogEC50 give the same interval. The symmetric method gives two different ones.
- When the data cannot set a limit, the cell is blank and **Status** says so, for example *Fitted, no upper limit*. This usually means the curve needs points where it levels off.
- If the search finds a curve with a lower sum of squares, that curve becomes the fit.

Try it with these log doses. The curve stops before it levels off, so Top and LogEC50 have no upper limit.

| Log dose | A:1 | A:2 |
| --- | --- | --- |
| -9 | 2 | 1 |
| -8.5 | 3 | 5 |
| -8 | 9 | 8 |
| -7.5 | 20 | 22 |
| -7 | 42 | 38 |

**Symmetric** is value ± t × standard error. It is quicker and suits large batches of curves. Projects saved before 0.8.1 keep it until you change the setting. Standard errors are the same under both. Intervals are left out when a parameter stops at one of its limits. A limit marks the first place the threshold is crossed, so a parameter with several separate plausible ranges shows the one around the best fit.

## Fit data with outliers

Least squares lets one bad reading pull the whole curve. **Fitting method → Robust (Lorentzian)** keeps the same equation but gives distant points little influence. Use least squares for clean data, where it is slightly more precise.

| Time | A |
| --- | --- |
| 0 | 18.1 |
| 1 | 9.9 |
| 2 | 6.1 |
| 3 | 3.9 |
| 4 | 15 |
| 5 | 2.6 |
| 6 | 2.2 |
| 7 | 2.2 |
| 8 | 2 |
| 9 | 2.1 |

The value at time 4 is an outlier. A robust one-phase decay gives K of about 0.709 and Plateau of about 2.04, close to the underlying 0.693 and 2.

The fit minimizes the sum of ln(1 + (residual / RSDR)²). RSDR, the robust standard deviation of the residuals, is the 68.27th percentile of the absolute residuals multiplied by N / (N − K). It is updated as the curve settles. The method follows [Motulsky & Brown (2006)](https://doi.org/10.1186/1471-2105-7-123). The **Influence** column on the Residuals sheet is 1 / (1 + (residual / RSDR)²), so 1 means the point lies on the curve and values near 0 mean it was effectively ignored. With weighting, both use weighted residuals.

A robust fit reports no standard errors, confidence intervals, R², sums of squares or AICc, and **Compare models** does not accept it. Those statistics assume least squares. Graphy asks for more observations when there are too few to tell the curve from its outliers. No points are removed.

## Implementation and limits

[The catalog](../../sidecar/python/src/graphy_worker/stats/equations.json) supplies the Windows dialog and the Python worker with IDs, display formulas, aliases and parameter metadata. Display formulas are plain text. The worker runs explicit numerical functions in [equations.py](../../sidecar/python/src/graphy_worker/stats/equations.py) and [nonlinear_regression.py](../../sidecar/python/src/graphy_worker/stats/nonlinear_regression.py). Keep the existing `xy.nonlinear_regression` version 1 operation, XY input and four output tabs compatible. No schema migration is required.

Fits use least squares unless the robust method is selected. The Lorentzian peak is an equation for the shape of the curve and is unrelated to the robust Lorentzian method. Confidence and prediction bands around the curve remain open. [profile.py](../../sidecar/python/src/graphy_worker/stats/profile.py) finds the profile limits. Fits give the same answer whichever concentration unit X uses. Graphy omits standard errors and intervals when a parameter stops at one of its limits, because the approximation does not hold there. Review the convergence and ambiguity flags before interpreting the estimates. Closely spaced X values, a narrow observed range and strongly correlated parameters can lead to poorly determined estimates. Use distinct series titles because existing curve and residual rows identify series by title.

The reference suite in [test_equations.py](../../sidecar/python/tests/test_equations.py) checks dispatch, aliases, parameter recovery, domain errors, fixed values, exclusion handling, 5PL behavior at extreme S and a comparison with shared K. The Rust test `phase8_misra_fit_reopens_with_linked_curve` checks the real Python worker, published results and all 150 linked predictions after reopening. [The desktop test](../../tests/desktop/phase8_ui.py) checks settings, validation, curve rendering, residuals and SVG export.

## Equations with a number for each data set

Competitive, noncompetitive, uncompetitive and mixed inhibition need the inhibitor concentration of each curve. Gaddum/Schild needs the antagonist concentration, and association kinetics the ligand concentration. Graphy reads these from names such as `10 µM inhibitor` and asks for any it cannot read. All parameters are shared between the curves unless you untick one. The Morrison and one-site Ki equations need constants of the experiment, such as the enzyme concentration, instead.

The tests in [test_set_constants.py](../../sidecar/python/tests/test_set_constants.py) recover known parameters and compare estimates and standard errors with an independent SciPy fit.
