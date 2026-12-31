"""Reading unknowns off a curve, Deming regression, XY correlation, smooth curves and a logistic curve."""

from __future__ import annotations

import math

import numpy as np
from scipy import interpolate, special, stats

from ..errors import InvalidInputError, NumericalFailureError
from ..protocol import encode_result_table_arrow
from .common import clean_scalars, detail_tab, make_table, sample, significance_stars
from .correlation import spearman
from .linear_regression import XySeriesData, extract_xy_table
from .nonlinear_regression import build_model_definition, curve_bands, fit_single_series, run_xy_nonlinear_regression

F, S, I = "float64", "string", "int64"


def _series(inputs, opts=None, need=3):
    mode = (opts or {}).get("replicatesMode", "individual")
    found = [s for s in extract_xy_table(*sample(inputs, "xy.v1"), replicates_mode=mode) if s.x.size]
    if not found:
        raise InvalidInputError("Enter X and Y values first.", {"reason": "emptySample"})
    for s in found:
        if s.x.size < need:
            raise InvalidInputError(f"{s.title} needs at least {need} points (it has {s.x.size}).", {"column": s.id})
    return found


def _level(opts):
    level = float(opts.get("confidenceLevel", 0.95))
    if not 0.5 <= level < 1.0:
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    return level


def _curve(ctx, title, rows, extra=()):
    """The tab graphs draw from: series, X, Y and an optional band."""
    columns = [("series", "Series", S), ("x", "X", F), ("yFit", "Y", F), *extra]
    fields = [dict(key=k, title=t, type=kind) for k, t, kind in columns]
    ctx.attachments.append(encode_result_table_arrow("curve_att", "curve", "fitted_curve", title, fields, rows))
    return {"id": "curve", "title": title, "scalars": {}, "tables": [], "attachment": "curve_att"}


def _grid(x, points=150):
    low, high = float(x.min()), float(x.max())
    if low > 0 and high / low > 100:
        return np.geomspace(low, high, points)
    return np.linspace(low, high, points)


# --- Interpolation -----------------------------------------------------------------------------


def _unknowns(inputs):
    """Rows with Y but no X, per data set, as (row number, row id, values)."""
    desc, table = sample(inputs, "xy.v1")
    x = table["x"].to_pylist()
    left_out = table["xExcluded"].to_pylist()
    ids = table["rowId"].to_pylist()
    found = {}
    for i, s in enumerate(desc["series"]):
        reps = 1 if s.get("layout", "").startswith("mean") else int(s.get("replicates", 1))
        rows = []
        cells = [(table[f"y{i}_r{j}"].to_pylist(), table[f"y{i}_r{j}_excluded"].to_pylist()) for j in range(reps)]
        for r in range(table.num_rows):
            if x[r] is None and not left_out[r]:
                values = [v[r] for v, off in cells if v[r] is not None and not off[r]]
                if values:
                    rows.append((r + 1, ids[r], values))
        found[s["id"]] = rows
    return found


def _crossings(f, grid):
    """X values where ``f`` changes sign on the grid, refined by bisection."""
    values = f(grid)
    out = []
    for i in range(grid.size - 1):
        a, b, fa, fb = grid[i], grid[i + 1], values[i], values[i + 1]
        if not (math.isfinite(fa) and math.isfinite(fb)):
            continue
        if fa == 0.0:
            out.append(float(a))
        elif fa * fb < 0.0:
            for _ in range(80):
                middle = (a + b) / 2
                fm = float(f(np.array([middle]))[0])
                if fm * fa > 0:
                    a = middle
                else:
                    b = middle
            out.append(float((a + b) / 2))
    if values.size and values[-1] == 0.0:
        out.append(float(grid[-1]))
    return out


def interpolate_unknowns(inputs, opts, ctx):
    """Fit the standards, then find X for every row that has Y but no X."""
    level = _level(opts)
    unknown = _unknowns(inputs)
    if not any(unknown.values()):
        raise InvalidInputError(
            "There is nothing to read off the curve yet. Add rows with Y values and leave their X blank.",
            {"reason": "noUnknowns"},
        )
    fitted = run_xy_nonlinear_regression(inputs, {**opts, "band": "confidence", "intervals": "symmetric"}, ctx)
    model = build_model_definition(opts)
    logged = opts.get("xScale") == "log"
    standards = [s for s in extract_xy_table(*sample(inputs, "xy.v1")) if s.x.size]
    rows, scalars = [], {}
    outside = several = 0
    weighted = str(opts.get("weighting", "none")) != "none"
    if weighted:
        ctx.warn("noInterval", "Weighted fits give X without a confidence interval, because the scatter depends on Y.")
    for s in standards:
        ctx.check_cancelled()
        if not unknown.get(s.id):
            continue
        quiet = type(ctx)(ctx.job_id, ctx.cancel_event, lambda _: None)
        fit = fit_single_series(s, model, {**opts, "intervals": "symmetric"}, 1 - level, quiet)
        params = fit["params"]
        low, high = float(s.x.min()), float(s.x.max())
        grid = _grid(s.x, 4001)
        curve = lambda x: model.evaluate(np.asarray(x, dtype=float), params)
        answers = []
        for number, row_id, values in unknown[s.id]:
            y, m = float(np.mean(values)), len(values)
            hits = _crossings(lambda x: curve(x) - y, grid)
            x = lower = upper = None
            status = "Read from the curve"
            if not hits:
                spread = curve(grid)
                spread = spread[np.isfinite(spread)]
                status = "Above the curve" if spread.size and y > spread.max() else "Below the curve" if spread.size and y < spread.min() else "Outside the standards"
                outside += 1
            else:
                x = hits[0]
                if len(hits) > 1:
                    status = f"{len(hits)} X values fit, lowest shown"
                    several += 1
                elif fit["cov"] is not None and not weighted:
                    def edge(sign):
                        return lambda v: curve(v) + sign * curve_bands(
                            model, params, fit["freeNames"], fit["cov"], np.asarray(v, dtype=float), fit["tCrit"], fit["sigma"], 1.0 / m
                        ) - y

                    ends = _crossings(edge(1), grid) + _crossings(edge(-1), grid)
                    below, above = [e for e in ends if e <= x], [e for e in ends if e >= x]
                    lower, upper = max(below, default=None), min(above, default=None)
                    if lower is None or upper is None:
                        status = "Read from the curve, limit beyond the standards"
            row = [s.title, number, m, y, x, lower, upper, status]
            if logged:
                row[7:7] = [None if v is None or abs(v) > 300 else 10.0**v for v in (x, lower, upper)]
            rows.append(row)
            answers.append(dict(row=row_id, y=y, x=x, lower=lower, upper=upper))
        scalars[s.id] = dict(unknowns=answers, rangeLow=low, rangeHigh=high)
    if outside:
        ctx.warn("outsideCurve", f"{outside} of {len(rows)} unknowns lie outside the standards, so no X is given for them.")
    if several:
        ctx.warn("severalX", f"{several} unknowns match more than one X, because the curve turns back.")
    pct = f"{100 * level:g}%"
    columns = [("series", "Series", S), ("row", "Row", I), ("n", "Replicates", I), ("y", "Y (mean)", F),
               ("x", "Log X" if logged else "X", F), ("low", f"{pct} CI lower", F), ("high", f"{pct} CI upper", F)]
    if logged:
        columns += [("tx", "X", F), ("tlow", "X CI lower", F), ("thigh", "X CI upper", F)]
    columns.append(("status", "Status", S))
    table = make_table("interpolated", f"Unknowns · {model.name}", columns, rows)
    return [
        {"id": "summary", "title": "Interpolated X values", "scalars": clean_scalars(scalars), "tables": [table]},
        {**fitted[0], "id": "parameters", "title": "Standard curve"},
        fitted[2],
    ]


# --- Deming regression -------------------------------------------------------------------------


def _deming_line(x, y, ratio):
    """Slope and intercept when both axes carry error. ``ratio`` is SDy² / SDx²."""
    mx, my = x.mean(), y.mean()
    sxx, syy, sxy = ((x - mx) ** 2).sum(), ((y - my) ** 2).sum(), ((x - mx) * (y - my)).sum()
    if sxy == 0.0:
        raise NumericalFailureError("X and Y do not vary together, so no line can be fitted.")
    gap = syy - ratio * sxx
    root = math.sqrt(gap * gap + 4 * ratio * sxy * sxy)
    # Two forms of the same root. Each avoids subtracting nearly equal numbers.
    slope = (gap + root) / (2 * sxy) if gap >= 0 else 2 * ratio * sxy / (root - gap)
    return slope, my - slope * mx


def deming(inputs, opts, ctx):
    level = _level(opts)
    sd_x, sd_y = 1.0, 1.0
    if opts.get("errorModel", "equal") == "known":
        sd_x, sd_y = float(opts["sdX"]), float(opts["sdY"])
        if not (sd_x > 0 and sd_y > 0):
            raise InvalidInputError("Enter the measurement SD of X and of Y, both above zero.", {"field": "sdX"})
    ratio = (sd_y / sd_x) ** 2
    rows, curve, scalars = [], [], {}
    for s in _series(inputs, opts):
        ctx.check_cancelled()
        x, y, n = s.x, s.y, s.x.size
        if np.ptp(x) == 0:
            raise InvalidInputError(f"Every X in {s.title} is the same.", {"column": s.id})
        # Scale both axes so units cannot cost precision.
        ux, uy = np.abs(x).max(), np.abs(y).max() or 1.0
        slope, intercept = _deming_line(x / ux, y / uy, ratio * (ux / uy) ** 2)
        left_out = np.array([
            _deming_line(np.delete(x, i) / ux, np.delete(y, i) / uy, ratio * (ux / uy) ** 2) for i in range(n)
        ])
        pseudo = n * np.array([slope, intercept]) - (n - 1) * left_out
        se = pseudo.std(axis=0, ddof=1) / math.sqrt(n) * [uy / ux, uy]
        slope, intercept = slope * uy / ux, intercept * uy
        df = n - 2
        t = float(stats.t.ppf((1 + level) / 2, df))
        p = float(2 * stats.t.sf(abs(slope / se[0]), df)) if se[0] > 0 else 0.0
        same = float(2 * stats.t.sf(abs((slope - 1) / se[0]), df)) if se[0] > 0 else None
        zero = float(2 * stats.t.sf(abs(intercept / se[1]), df)) if se[1] > 0 else None
        rows.append([s.title, int(n), slope, se[0], slope - t * se[0], slope + t * se[0],
                     intercept, se[1], intercept - t * se[1], intercept + t * se[1], p, significance_stars(p), same, zero])
        scalars[s.id] = dict(n=int(n), slope=slope, seSlope=se[0], yIntercept=intercept, seIntercept=se[1],
                             xIntercept=-intercept / slope, pSlope=p, pSlopeIsOne=same, pInterceptIsZero=zero)
        curve += [[s.title, float(v), float(slope * v + intercept)] for v in np.linspace(x.min(), x.max(), 100)]
    pct = f"{100 * level:g}%"
    table = make_table("deming", f"Deming (Model II) regression · SDx : SDy = {sd_x:g} : {sd_y:g}", [
        ("series", "Series", S), ("n", "N", I), ("slope", "Slope", F), ("seSlope", "SE slope", F),
        ("slopeLow", f"{pct} CI lower", F), ("slopeHigh", f"{pct} CI upper", F), ("intercept", "Y-intercept", F),
        ("seIntercept", "SE intercept", F), ("intLow", f"{pct} CI lower", F), ("intHigh", f"{pct} CI upper", F),
        ("p", "P (slope is 0)", F), ("stars", "Summary", S), ("pOne", "P (slope is 1)", F), ("pZero", "P (intercept is 0)", F),
    ], rows)
    return [{"id": "summary", "title": "Best-fit line", "scalars": clean_scalars(scalars), "tables": [table]},
            _curve(ctx, "Fitted line", curve)]


# --- Correlation -------------------------------------------------------------------------------


def xy_correlation(inputs, opts, ctx):
    level = _level(opts)
    method = opts.get("method", "pearson")
    if method not in ("pearson", "spearman"):
        raise InvalidInputError("Select Pearson or Spearman correlation.", {"field": "method"})
    z = float(stats.norm.ppf((1 + level) / 2))
    rows, scalars = [], {}
    for s in _series(inputs, {"replicatesMode": "means"}):
        ctx.check_cancelled()
        n = int(s.x.size)
        if np.ptp(s.x) == 0 or np.ptp(s.y) == 0:
            raise InvalidInputError(f"X or Y never changes in {s.title}, so there is nothing to correlate.", {"column": s.id})
        if method == "pearson":
            found = stats.pearsonr(s.x, s.y)
            r, p, kind = float(found.statistic), float(found.pvalue), "exact"
        else:
            r, p, kind = spearman(s.x, s.y)
        low = high = None
        if abs(r) >= 1 - 1e-15:
            low = high = r
        elif n > 3:
            spread = 1 / math.sqrt(n - 3) if method == "pearson" else math.sqrt((1 + r * r / 2) / (n - 3))
            low, high = (math.tanh(math.atanh(r) + d * z * spread) for d in (-1, 1))
        if kind == "approximate":
            ctx.warn("asymptotic", "Spearman P values are approximate for more than 12 pairs of values.")
        squared = r * r if method == "pearson" else None
        rows.append([s.title, n, r, low, high, squared, p, significance_stars(p)])
        scalars[s.id] = dict(n=n, r=r, ciLower=low, ciUpper=high, rSquared=squared, pValue=p)
    pct = f"{100 * level:g}%"
    return [detail_tab(ctx, "summary", f"{method.title()} correlation with X", [
        ("series", "Series", S), ("n", "N", I), ("r", "r", F), ("low", f"{pct} CI lower", F), ("high", f"{pct} CI upper", F),
        ("r2", "R squared", F), ("p", "Two-sided P", F), ("stars", "Summary", S)], rows, clean_scalars(scalars))]


# --- Curves without a model --------------------------------------------------------------------


def lowess(x, y, share, grid):
    """Local straight lines with tricube weights and two robustness passes (Cleveland 1979)."""
    n = x.size
    k = min(n, max(3, math.ceil(share * n)))
    robust = np.ones(n)

    def at(points):
        out = np.empty(points.size)
        for i, p in enumerate(points):
            distance = np.abs(x - p)
            reach = np.partition(distance, k - 1)[k - 1]
            reach = reach if reach > 0 else (distance[distance > 0].min() if np.any(distance > 0) else 1.0)
            w = np.clip(1 - (distance / (reach * (1 + 1e-9))) ** 3, 0, None) ** 3 * robust
            total = w.sum()
            if total <= 0:
                w, total = np.ones(n), float(n)
            mx, my = w @ x / total, w @ y / total
            sxx = w @ (x - mx) ** 2
            slope = w @ ((x - mx) * (y - my)) / sxx if sxx > 1e-12 * total * reach * reach else 0.0
            out[i] = my + slope * (p - mx)
        return out

    for _ in range(2):
        miss = np.abs(y - at(x))
        middle = np.median(miss)
        if middle <= 1e-12 * (np.abs(y).max() or 1.0):
            break
        robust = np.clip(1 - (miss / (6 * middle)) ** 2, 0, None) ** 2
    return at(grid)


def smooth_curve(inputs, opts, ctx):
    method = opts.get("method", "lowess")
    points = int(opts.get("curvePoints", 200))
    rows, summary, scalars = [], [], {}
    for s in _series(inputs, {"replicatesMode": "individual"}):
        ctx.check_cancelled()
        order = np.argsort(s.x, kind="stable")
        x, y = s.x[order], s.y[order]
        grid = _grid(x, points)
        places, at = np.unique(x, return_inverse=True)
        counts = np.bincount(at)
        means = np.bincount(at, y) / counts
        if places.size < 3:
            raise InvalidInputError(f"{s.title} needs at least three different X values.", {"column": s.id})
        if method == "lowess":
            if x.size > 20000:
                raise InvalidInputError("LOWESS handles up to 20,000 points per data set. Use a spline instead.")
            share = float(opts.get("span", 0.5))
            curve = lowess(x, y, share, grid)
            fitted = np.interp(x, grid, curve)
        elif method == "smoothing":
            if places.size < 5:
                raise InvalidInputError(f"A smoothing spline needs five different X values in {s.title}.", {"column": s.id})
            scale = float(np.ptp(places))
            line = interpolate.make_smoothing_spline((places - places[0]) / scale, means, w=counts.astype(float))
            curve, fitted = line((grid - places[0]) / scale), line((x - places[0]) / scale)
        elif method == "spline":
            line = interpolate.CubicSpline(places, means, bc_type="natural")
            curve, fitted = line(grid), line(x)
        else:
            raise InvalidInputError("Choose LOWESS, a smoothing spline or a cubic spline.", {"field": "method"})
        rows += [[s.title, float(a), float(b)] for a, b in zip(grid, curve)]
        typical = float(np.sqrt(np.mean((y - fitted) ** 2)))
        summary.append([s.title, int(x.size), float(x[0]), float(x[-1]), typical])
        scalars[s.id] = dict(n=int(x.size), typicalMiss=typical)
    title = {"lowess": "LOWESS curve", "smoothing": "Smoothing spline", "spline": "Cubic spline"}[method]
    table = make_table("smooth", title, [("series", "Series", S), ("n", "N", I), ("low", "From X", F), ("high", "To X", F),
                                         ("miss", "Typical distance from the curve", F)], summary)
    return [{"id": "summary", "title": "Summary", "scalars": clean_scalars(scalars), "tables": [table]}, _curve(ctx, title, rows)]


# --- Simple logistic regression ----------------------------------------------------------------


def simple_logistic(inputs, opts, ctx):
    level = _level(opts)
    z = float(stats.norm.ppf((1 + level) / 2))
    rows, curve, scalars = [], [], {}
    for s in _series(inputs, need=4):
        ctx.check_cancelled()
        x, y, n = s.x, s.y, int(s.x.size)
        if not np.all((y == 0) | (y == 1)):
            raise InvalidInputError(f"Logistic regression needs Y values of 0 or 1. Check {s.title}.", {"column": s.id})
        if y.min() == y.max():
            raise InvalidInputError(f"{s.title} holds only one outcome. Both 0 and 1 are needed.", {"column": s.id})
        if np.ptp(x) == 0:
            raise InvalidInputError(f"Every X in {s.title} is the same.", {"column": s.id})
        zero, one = x[y == 0], x[y == 1]
        if zero.max() <= one.min() or one.max() <= zero.min():
            raise InvalidInputError(
                f"X separates the two outcomes in {s.title} completely, so the curve would be infinitely steep.", {"column": s.id}
            )
        centre, unit = x.mean(), x.std()
        basis = np.column_stack((np.ones(n), (x - centre) / unit))
        beta = np.array([special.logit(y.mean()), 0.0])
        for _ in range(100):
            p = special.expit(basis @ beta)
            info = (basis * (p * (1 - p))[:, None]).T @ basis
            step = np.linalg.solve(info, basis.T @ (y - p))
            beta = beta + step / max(1.0, np.abs(step).max() / 5)
            if np.abs(step).max() < 1e-12:
                break
        p = special.expit(basis @ beta)
        cov = np.linalg.inv((basis * (p * (1 - p))[:, None]).T @ basis)
        back = np.array([[1.0, -centre / unit], [0.0, 1.0 / unit]])
        (b0, b1), cov = back @ beta, back @ cov @ back.T
        se0, se1 = np.sqrt(np.diag(cov))
        likelihood = float(np.sum(np.where(y == 1, special.log_expit(basis @ beta), special.log_expit(-(basis @ beta)))))
        share = y.mean()
        null = n * float(share * math.log(share) + (1 - share) * math.log(1 - share))
        g = 2 * (likelihood - null)
        pg = float(stats.chi2.sf(g, 1))
        half = -b0 / b1
        # Fieller's limits for X at 50%: where b0 + b1 X could be zero.
        a = b1 * b1 - z * z * cov[1, 1]
        b = b0 * b1 - z * z * cov[0, 1]
        c = b0 * b0 - z * z * cov[0, 0]
        ends = (None, None)
        if a > 0 and b * b - a * c >= 0:
            root = math.sqrt(b * b - a * c)
            ends = tuple(sorted(((-b - root) / a, (-b + root) / a)))
        ranks = stats.rankdata(p)
        ones = int(y.sum())
        auc = (ranks[y == 1].sum() - ones * (ones + 1) / 2) / (ones * (n - ones))
        odds = [math.exp(min(700.0, b1 + d * z * se1)) for d in (0, -1, 1)]
        rows.append([s.title, n, ones, b0, se0, b1, se1, *odds, half, *ends, g, pg, significance_stars(pg), 1 - likelihood / null, auc])
        scalars[s.id] = dict(n=n, events=ones, intercept=b0, slope=b1, seIntercept=se0, seSlope=se1, oddsRatio=odds[0],
                             oddsRatioLower=odds[1], oddsRatioUpper=odds[2], x50=half, x50Lower=ends[0], x50Upper=ends[1],
                             likelihoodRatio=g, pValue=pg, mcFadden=1 - likelihood / null, auc=auc)
        grid = np.linspace(x.min(), x.max(), 150)
        line = b0 + b1 * grid
        wide = z * np.sqrt(cov[0, 0] + 2 * grid * cov[0, 1] + grid * grid * cov[1, 1])
        curve += [[s.title, float(v), *map(float, special.expit([m, m - w, m + w]))] for v, m, w in zip(grid, line, wide)]
    pct = f"{100 * level:g}%"
    table = make_table("logistic", "Simple logistic regression", [
        ("series", "Series", S), ("n", "N", I), ("events", "Ones", I), ("b0", "Intercept", F), ("se0", "SE", F),
        ("b1", "Slope", F), ("se1", "SE", F), ("or", "Odds ratio per unit X", F), ("orLow", f"{pct} CI lower", F),
        ("orHigh", f"{pct} CI upper", F), ("x50", "X at 50%", F), ("x50Low", f"{pct} CI lower", F), ("x50High", f"{pct} CI upper", F),
        ("g", "Likelihood ratio", F), ("p", "P value", F), ("stars", "Summary", S), ("mcf", "McFadden R²", F), ("auc", "ROC area", F),
    ], rows)
    band = [("low", f"{pct} band lower", F), ("high", f"{pct} band upper", F)]
    return [{"id": "summary", "title": "Best-fit & tests", "scalars": clean_scalars(scalars), "tables": [table]},
            _curve(ctx, "Fitted probability", curve, band)]


# --- McNemar -----------------------------------------------------------------------------------


def mcnemar(inputs, opts, ctx):
    level = _level(opts)
    desc, table = sample(inputs, "contingency.v1")
    if len(desc["groups"]) != 2 or table.num_rows != 2:
        raise InvalidInputError("McNemar's test needs a table with two rows and two columns.")
    cells = []
    for j in range(2):
        values = table[f"g{j}_r0"].to_numpy(zero_copy_only=False)
        if table[f"g{j}_r0_excluded"].to_numpy(zero_copy_only=False).any() or np.isnan(values).any():
            raise InvalidInputError("Fill in all four counts. Enter 0 only for an observed zero.")
        if np.any(values < 0) or np.any(values != np.floor(values)) or np.any(values > 2147483647):
            raise InvalidInputError("Use whole counts of 0 or more.")
        cells.append(values.astype(int))
    b, c = int(cells[1][0]), int(cells[0][1])
    changed = b + c
    if not changed:
        raise InvalidInputError("No pair changed (both off-diagonal counts are 0), so there is nothing to test.")
    exact = min(1.0, 2 * float(stats.binom.cdf(min(b, c), changed, 0.5)))
    chi = (abs(b - c) - 1) ** 2 / changed if b != c else 0.0
    p = float(stats.chi2.sf(chi, 1))
    # Exact limits for the odds ratio b / c come from the share b / (b + c).
    tail = (1 - level) / 2
    low = float(stats.beta.ppf(tail, b, c + 1)) if b else 0.0
    high = float(stats.beta.ppf(1 - tail, b + 1, c)) if c else 1.0
    odds = lambda q: q / (1 - q) if q < 1 else None
    pairs = int(sum(v.sum() for v in cells))
    ratio = b / c if c else None
    pct = f"{100 * level:g}%"
    rows = [["Exact (binomial)", None, None, exact, significance_stars(exact)],
            ["McNemar χ² (continuity corrected)", chi, 1, p, significance_stars(p)]]
    sizes = [["Pairs", pairs, None, None], ["Pairs that changed", changed, None, None],
             ["Odds ratio", ratio, odds(low), odds(high)], ["Difference in proportions", (b - c) / pairs, None, None]]
    return [{"id": "summary", "title": "McNemar's test", "scalars": clean_scalars(dict(
        pairs=pairs, changed=changed, exactP=exact, chiSquare=chi, pValue=p, oddsRatio=ratio, oddsRatioLower=odds(low), oddsRatioUpper=odds(high))),
        "tables": [
            make_table("mcnemar", "Did the paired outcomes change?", [("test", "Test", S), ("chi", "χ²", F), ("df", "df", I), ("p", "Two-sided P", F), ("stars", "Summary", S)], rows),
            make_table("mcnemar_size", "Size of the change", [("name", "Measure", S), ("value", "Value", F), ("low", f"{pct} CI lower", F), ("high", f"{pct} CI upper", F)], sizes),
        ]}]
