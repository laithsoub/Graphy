"""Case-level analyses use a common complete-case sample across selected variables."""

from dataclasses import dataclass

import numpy as np
from scipy import stats
from statsmodels.regression.linear_model import OLS

from ..errors import InvalidInputError
from .common import sample, detail_tab, clean_scalars

MAX_TERMS = 128


@dataclass
class Cases:
    info: list
    values: list
    ids: list
    labels: list
    counts: dict


def _cases(inputs, options, ctx, regression=False):
    desc, t = sample(inputs, "variables.v1")
    variables = desc["variables"]
    indices = {v["id"]: i for i, v in enumerate(variables)}
    numeric = [v["id"] for v in variables if v["role"] == "continuous"]
    selected = options.get("columns", numeric)
    if regression:
        response = options.get("response")
        if response not in numeric:
            raise InvalidInputError("Choose a continuous response.")
        if "columns" not in options:
            selected = [key for key in numeric if key != response]
    if not isinstance(selected, list) or any(
        not isinstance(k, str) or k not in indices for k in selected
    ):
        raise InvalidInputError("Unknown variable selection.")
    keys = [response, *selected] if regression else selected
    if not 2 <= len(keys) <= MAX_TERMS or len(set(keys)) != len(keys):
        raise InvalidInputError(
            f"Use 2–{MAX_TERMS} distinct variables including the response."
        )
    info = [variables[indices[k]] for k in keys]
    if any(
        v["role"] == "label" or (not regression and v["role"] != "continuous")
        for v in info
    ):
        raise InvalidInputError(
            "Use continuous measures. Categories are valid as regression predictors only."
        )
    if t.num_rows * len(keys) > 3_000_000:
        raise InvalidInputError(
            "Selected data exceed the matrix analysis budget. Select fewer cases or variables."
        )
    excluded = np.zeros(t.num_rows, dtype=bool)
    missing = np.zeros_like(excluded)
    raw = []
    for key, v in zip(keys, info):
        ctx.check_cancelled()
        i = indices[key]
        excluded |= t[f"excluded{i}"].to_numpy()
        col = t[f"v{i}"]
        if v["role"] == "continuous":
            x = col.to_numpy()
            if np.isinf(x).any():
                raise InvalidInputError("Continuous variables must be finite.")
            missing |= np.isnan(x)
        else:
            x = col.to_numpy()
            missing |= col.is_null().to_numpy() | (x == "")
        raw.append(x)
    keep = ~(excluded | missing)
    n = int(keep.sum())
    counts = dict(
        n=n, excluded=int(excluded.sum()), missing=int((missing & ~excluded).sum())
    )
    if n < 3:
        raise InvalidInputError("At least three complete, included cases are required.")
    if n < t.num_rows:
        ctx.warn(
            "completeCases",
            f"Used {n} of {t.num_rows} populated rows. Excluded {counts['excluded']} and omitted {counts['missing']} incomplete cases.",
        )
    values = [x[keep] for x in raw]
    for v, x in zip(info, values):
        if np.all(x == x[0]):
            raise InvalidInputError(
                f"{v['title']} is constant in the included cases. Choose a variable that varies."
            )
    label = next((i for i, v in enumerate(variables) if v["role"] == "label"), None)
    ids = t["rowId"].to_numpy()[keep].tolist()
    labels = (
        t[f"v{label}"].to_numpy()[keep].tolist() if label is not None else [None] * n
    )
    ctx.report_progress(0.2)
    return Cases(info, values, ids, labels, counts)


def correlation(inputs, options, ctx):
    cases = _cases(inputs, options, ctx)
    method = options.get("method", "pearson")
    if method not in ("pearson", "spearman"):
        raise InvalidInputError("Select Pearson or Spearman correlation.")
    n = cases.counts["n"]
    m = len(cases.info)
    names = [v["title"] for v in cases.info]
    columns = [("name", "Variable", "string")] + [
        (f"v{i}", name, "float64") for i, name in enumerate(names)
    ]
    coefficient = np.eye(m)
    probabilities = np.full((m, m), np.nan)
    if method == "spearman":
        ctx.warn(
            "asymptotic",
            "Spearman P values use the large-sample approximation. Interpret small samples with care.",
        )
    for i, x in enumerate(cases.values):
        ctx.check_cancelled()
        for j in range(i):
            y = cases.values[j]
            result = (stats.pearsonr if method == "pearson" else stats.spearmanr)(x, y)
            if not np.isfinite(result.statistic):
                raise InvalidInputError(
                    "Correlation could not be estimated. Check variable scales."
                )
            coefficient[i, j] = coefficient[j, i] = result.statistic
            probabilities[i, j] = probabilities[j, i] = result.pvalue
        if i % 4 == 0:
            ctx.report_progress(0.2 + 0.75 * (i + 1) / m)
    tabs = []
    for key, title, matrix in [
        ("matrix", f"{method.title()} correlation · N = {n}", coefficient),
        ("pValues", f"Two-sided P values · unadjusted · N = {n}", probabilities),
    ]:
        rows = [[name, *matrix[i]] for i, name in enumerate(names)]
        scalars = dict(cases.counts)
        scalars["pairs"] = {
            v["id"]: {cases.info[j]["id"]: float(matrix[i, j]) for j in range(i)}
            for i, v in enumerate(cases.info)
        }
        tabs.append(detail_tab(ctx, key, title, columns, rows, scalars))
    return tabs


def pca(inputs, options, ctx):
    cases = _cases(inputs, options, ctx)
    standardize = options.get("standardize", True)
    if not isinstance(standardize, bool):
        raise InvalidInputError("Standardize must be true or false.")
    x = np.column_stack(cases.values)
    x -= x.mean(axis=0)
    if standardize:
        std = x.std(axis=0, ddof=1)
        if not np.all(np.isfinite(std) & (std > 0)):
            raise InvalidInputError("Rescale the selected variables before PCA.")
        x /= std
    if not np.isfinite(x).all():
        raise InvalidInputError("Rescale the selected variables before PCA.")
    ctx.check_cancelled()
    try:
        u, s, vt = np.linalg.svd(x, full_matrices=False)
    except np.linalg.LinAlgError as exc:
        raise InvalidInputError(
            "PCA could not converge. Check variable scales."
        ) from exc
    # Centering removes one degree of freedom. Make signs reproducible for isolated components.
    k = min(len(x) - 1, len(s))
    weights = vt[:k].T
    signs = np.sign(weights[np.abs(weights).argmax(axis=0), np.arange(k)])
    weights = weights * signs
    scores = u[:, :k] * (s[:k] * signs)
    variance = s[:k] ** 2 / (len(x) - 1)
    total = variance.sum()
    if not np.isfinite(total) or total <= 0:
        raise InvalidInputError(
            "PCA needs finite, nonzero variance. Try standardization."
        )
    percent = variance / total * 100
    cumulative = np.cumsum(percent)
    ctx.report_progress(0.7)
    components = [(f"pc{i+1}", f"PC{i+1}", "float64") for i in range(k)]
    meta = {
        **cases.counts,
        "standardized": standardize,
        "pc1Percent": float(percent[0]),
    }
    summary = detail_tab(
        ctx,
        "variance",
        f"{'Standardized' if standardize else 'Centered'} PCA · N = {len(x)}",
        [
            ("component", "Component", "string"),
            ("variance", "Eigenvalue", "float64"),
            ("percent", "Variance (%)", "float64"),
            ("cumulative", "Cumulative (%)", "float64"),
        ],
        [
            [key, variance[i], percent[i], cumulative[i]]
            for i, (_, key, _) in enumerate(components)
        ],
        meta,
    )
    loadings = detail_tab(
        ctx,
        "loadings",
        "Component weights · unit eigenvectors",
        [("name", "Variable", "string"), *components],
        [[v["title"], *weights[i]] for i, v in enumerate(cases.info)],
    )
    ctx.check_cancelled()
    projections = detail_tab(
        ctx,
        "scores",
        "Case scores",
        [("rowId", "Row ID", "string"), ("label", "Case", "string"), *components],
        [[rid, cases.labels[i], *scores[i]] for i, rid in enumerate(cases.ids)],
    )
    return [summary, loadings, projections]


def linear(inputs, options, ctx):
    cases = _cases(inputs, options, ctx, True)
    y = cases.values[0]
    predictors = [np.ones(len(y))]
    terms = ["Intercept"]
    for v, x in zip(cases.info[1:], cases.values[1:]):
        ctx.check_cancelled()
        if v["role"] == "continuous":
            predictors.append(x)
            terms.append(v["title"])
        else:
            levels = np.unique(x)
            expanded = len(terms) + len(levels) - 1
            if expanded > MAX_TERMS or expanded * len(y) > 2_000_000:
                raise InvalidInputError(
                    "Too many category levels. Reduce the number of predictors or levels."
                )
            ctx.warn(
                "reference", f"{v['title']} uses {levels[0]} as the reference level."
            )
            for level in levels[1:]:
                predictors.append((x == level).astype(float))
                terms.append(f"{v['title']} [{level}]")
        if len(terms) > MAX_TERMS or len(y) * len(terms) > 2_000_000:
            raise InvalidInputError(
                "The expanded design is too large. Select fewer predictors."
            )
    if len(terms) >= len(y):
        raise InvalidInputError(
            "Include more cases than fitted coefficients, including the intercept."
        )
    design = np.column_stack(predictors)
    if np.linalg.matrix_rank(design) < len(terms):
        raise InvalidInputError(
            "Predictors are linearly dependent. Remove redundant variables."
        )
    fit = OLS(y, design, hasconst=True).fit()
    ctx.check_cancelled()
    ci = fit.conf_int()
    scalars = clean_scalars(
        dict(
            **cases.counts,
            rSquared=fit.rsquared,
            adjustedR2=fit.rsquared_adj,
            residualSD=np.sqrt(fit.mse_resid),
            df=fit.df_resid,
            f=fit.fvalue,
            pValue=fit.f_pvalue,
        )
    )
    metrics = [
        ("n", "Cases", "int64"),
        ("rSquared", "R²", "float64"),
        ("adjustedR2", "Adjusted R²", "float64"),
        ("residualSD", "Residual SD", "float64"),
        ("df", "Residual df", "int64"),
        ("f", "F", "float64"),
        ("pValue", "P value", "float64"),
    ]
    model = detail_tab(
        ctx,
        "model",
        "Response · " + cases.info[0]["title"],
        metrics,
        [[scalars[k] for k, _, _ in metrics]],
        scalars,
    )
    coefficients = detail_tab(
        ctx,
        "coefficients",
        "Least squares estimates",
        [
            ("term", "Term", "string"),
            ("estimate", "Estimate", "float64"),
            ("se", "SE", "float64"),
            ("t", "t", "float64"),
            ("pValue", "P value", "float64"),
            ("lower", "95% low", "float64"),
            ("upper", "95% high", "float64"),
        ],
        [
            [name, fit.params[i], fit.bse[i], fit.tvalues[i], fit.pvalues[i], *ci[i]]
            for i, name in enumerate(terms)
        ],
    )
    residuals = detail_tab(
        ctx,
        "residuals",
        "Fitted values and residuals",
        [
            ("rowId", "Row ID", "string"),
            ("label", "Case", "string"),
            ("observed", "Observed", "float64"),
            ("fitted", "Fitted", "float64"),
            ("residual", "Residual", "float64"),
        ],
        [
            [rid, cases.labels[i], y[i], fit.fittedvalues[i], fit.resid[i]]
            for i, rid in enumerate(cases.ids)
        ],
    )
    return [model, coefficients, residuals]
