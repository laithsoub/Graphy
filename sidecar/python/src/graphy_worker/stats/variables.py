"""Case-level analyses use a common complete-case sample across selected variables."""

from dataclasses import dataclass
import math
import warnings

import numpy as np
from scipy import stats
import statsmodels.api as sm
from statsmodels.regression.linear_model import OLS
from statsmodels.tools.sm_exceptions import ConvergenceWarning, PerfectSeparationError

from ..errors import InvalidInputError, NumericalFailureError
from .common import sample, detail_tab, clean_scalars, make_table
from .roc_and_auc import _delong_se, _hanley_mcneil_se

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


def _safe_exp(val: float | None) -> float | None:
    if val is None or not math.isfinite(val) or abs(val) > 500.0:
        return None
    out = math.exp(val)
    return out if math.isfinite(out) else None


def _design(info, values, n, options, ctx, include_intercept=True):
    references = options.get("references") or {}
    if not isinstance(references, dict):
        raise InvalidInputError("Reference levels must be a mapping from variable ID to level.")
    predictors = [np.ones(n, dtype=np.float64)] if include_intercept else []
    terms = ["Intercept"] if include_intercept else []
    ref_map: dict[str, str] = {}
    for v, x in zip(info, values):
        ctx.check_cancelled()
        if v["role"] == "continuous":
            predictors.append(np.asarray(x, dtype=np.float64))
            terms.append(v["title"])
        else:
            levels = [str(lv) for lv in np.unique(x)]
            expanded = len(terms) + len(levels) - 1
            if expanded > MAX_TERMS or expanded * n > 2_000_000:
                raise InvalidInputError(
                    "Too many category levels. Reduce the number of predictors or levels."
                )
            ref = references.get(v["id"])
            if ref is not None:
                if not isinstance(ref, str) or ref not in levels:
                    raise InvalidInputError(
                        f"Reference level '{ref}' is not present in included cases of {v['title']}."
                    )
            else:
                ref = levels[0]
            ref_map[v["id"]] = ref
            ctx.warn(
                "reference", f"{v['title']} uses {ref} as the reference level."
            )
            for level in levels:
                if level == ref:
                    continue
                predictors.append((x == level).astype(np.float64))
                terms.append(f"{v['title']} [{level}]")
        if len(terms) > MAX_TERMS or n * len(terms) > 2_000_000:
            raise InvalidInputError(
                "The expanded design is too large. Select fewer predictors."
            )
    if not predictors:
        raise InvalidInputError("Select at least one predictor variable.")
    if len(terms) >= n:
        raise InvalidInputError(
            "Include more cases than fitted coefficients, including the intercept."
        )
    design = np.column_stack(predictors)
    if np.linalg.matrix_rank(design) < len(terms):
        raise InvalidInputError(
            "Predictors are linearly dependent. Remove redundant variables."
        )
    return design, terms, ref_map


def linear(inputs, options, ctx):
    cases = _cases(inputs, options, ctx, True)
    y = cases.values[0]
    design, terms, _ = _design(
        cases.info[1:], cases.values[1:], len(y), options, ctx, include_intercept=True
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


def logistic(inputs, options, ctx):
    cases = _cases(inputs, options, ctx, True)
    y = np.asarray(cases.values[0], dtype=np.float64)
    if not np.all((y == 0.0) | (y == 1.0)):
        raise InvalidInputError(
            "Binary logistic regression requires a 0/1 response. Use a Threshold formula to binarize a continuous variable."
        )
    cutoff = float(options.get("cutoff", 0.5))
    if not (0.0 < cutoff < 1.0):
        raise InvalidInputError("Classification cutoff must be strictly between 0 and 1.")
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("Confidence level must be between 0.50 and 0.999.")
    alpha = 1.0 - confidence
    z_crit = float(stats.norm.ppf(1.0 - alpha / 2.0))
    ci_pct = int(round(confidence * 100))

    n = len(y)
    n_events = int(np.sum(y == 1.0))
    n_non_events = int(n - n_events)
    design, terms, ref_map = _design(
        cases.info[1:], cases.values[1:], n, options, ctx, include_intercept=True
    )

    separated = False
    converged = True
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            fit = sm.Logit(y, design).fit(disp=False, maxiter=200)
        converged = bool(fit.mle_retvals.get("converged", True))
        if any(issubclass(w.category, ConvergenceWarning) for w in caught):
            converged = False
    except (PerfectSeparationError, np.linalg.LinAlgError):
        separated = True
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                fit = sm.Logit(y, design).fit(method="bfgs", disp=False, maxiter=300)
            converged = bool(fit.mle_retvals.get("converged", False))
        except Exception as exc:
            raise InvalidInputError(
                "Complete separation detected: predictors perfectly separate the 0/1 outcomes, so finite maximum likelihood estimates do not exist."
            ) from exc

    ctx.check_cancelled()
    params = np.asarray(fit.params, dtype=np.float64)
    bse = np.asarray(fit.bse, dtype=np.float64)
    zvals = np.asarray(fit.tvalues, dtype=np.float64)
    pvals = np.asarray(fit.pvalues, dtype=np.float64)
    ci = np.asarray(fit.conf_int(alpha=alpha), dtype=np.float64)
    probs = np.clip(np.asarray(fit.predict(design), dtype=np.float64), 0.0, 1.0)

    if not np.all(np.isfinite(params)):
        raise InvalidInputError(
            "Complete separation detected: logistic regression produced non-finite log-odds estimates."
        )

    pos_p = probs[y == 1.0]
    neg_p = probs[y == 0.0]
    perfect_split = bool(neg_p.size and pos_p.size and float(np.max(neg_p)) < float(np.min(pos_p)) - 1e-6)
    huge_beta = bool(params.size > 1 and np.any(np.abs(params[1:]) > 15.0))
    huge_se = bool(bse.size > 1 and np.any((~np.isfinite(bse[1:])) | (bse[1:] > 50.0)))
    if separated or perfect_split or huge_beta or huge_se:
        separated = True
        ctx.warn(
            "separation",
            "Complete or quasi-complete separation detected. Odds ratios and confidence intervals for separated predictors may be inflated or unstable.",
        )
    elif not converged:
        ctx.warn(
            "convergence",
            "Logistic regression did not fully converge within the iteration limit. Check predictor scaling or separation.",
        )

    ll_fit = float(fit.llf)
    ll_null = float(fit.llnull)
    df_model = len(terms) - 1
    lrt_chi2 = max(0.0, 2.0 * (ll_fit - ll_null))
    lrt_p = float(stats.chi2.sf(lrt_chi2, df_model))
    mcfadden = (1.0 - ll_fit / ll_null) if ll_null != 0.0 else 0.0
    tjur = float(np.mean(pos_p) - np.mean(neg_p))
    aic = float(fit.aic)
    bic = float(fit.bic)

    # Classification at requested cutoff
    pred_bin = (probs >= cutoff).astype(np.int64)
    tp = int(np.sum((pred_bin == 1) & (y == 1.0)))
    fp = int(np.sum((pred_bin == 1) & (y == 0.0)))
    tn = int(np.sum((pred_bin == 0) & (y == 0.0)))
    fn = int(np.sum((pred_bin == 0) & (y == 1.0)))
    sensitivity = tp / n_events if n_events > 0 else 0.0
    specificity = tn / n_non_events if n_non_events > 0 else 0.0
    ppv = tp / (tp + fp) if (tp + fp) > 0 else None
    npv = tn / (tn + fn) if (tn + fn) > 0 else None
    accuracy = (tp + tn) / n
    bal_acc = 0.5 * (sensitivity + specificity)

    # Exact ROC AUC via Mann-Whitney U + DeLong / Hanley-McNeil SE
    mw = stats.mannwhitneyu(pos_p, neg_p, alternative="two-sided", method="auto")
    auc = float(mw.statistic) / float(n_events * n_non_events)
    auc_p = float(mw.pvalue)
    se_dl = _delong_se(neg_p, pos_p, auc)
    se_hm = _hanley_mcneil_se(auc, n_non_events, n_events)
    auc_se = se_dl if se_dl > 0.0 else se_hm
    auc_lo = max(0.0, auc - z_crit * auc_se)
    auc_hi = min(1.0, auc + z_crit * auc_se)

    uniq_p = np.sort(np.unique(probs))
    if uniq_p.size > 1500:
        idx = np.unique(np.linspace(0, uniq_p.size - 1, 1500, dtype=int))
        uniq_p = uniq_p[idx]
    mids = [
        0.5 * (float(uniq_p[i]) + float(uniq_p[i + 1])) for i in range(len(uniq_p) - 1)
    ]
    roc_cutoffs = [1.0 + 1e-6, *reversed(mids), -1e-6]
    roc_rows = []
    best_j = -1.0
    best_cut = cutoff
    best_sens = sensitivity
    best_spec = specificity
    for c in roc_cutoffs:
        s_val = float(np.sum(pos_p >= c)) / n_events
        sp_val = float(np.sum(neg_p < c)) / n_non_events
        j_val = s_val + sp_val - 1.0
        if j_val > best_j:
            best_j = j_val
            best_cut = min(1.0, max(0.0, c))
            best_sens = s_val
            best_spec = sp_val
        roc_rows.append(
            [
                min(1.0, max(0.0, c)),
                (1.0 - sp_val) * 100.0,
                s_val * 100.0,
                sp_val * 100.0,
                j_val,
            ]
        )

    model_scalars = clean_scalars(
        dict(
            **cases.counts,
            events=n_events,
            nonEvents=n_non_events,
            logLikelihood=ll_fit,
            nullLogLikelihood=ll_null,
            lrtChi2=lrt_chi2,
            df=df_model,
            lrtP=lrt_p,
            mcFaddenR2=mcfadden,
            tjurR2=tjur,
            auc=auc,
            aucSe=auc_se,
            aucLower=auc_lo,
            aucUpper=auc_hi,
            aucP=auc_p,
            aic=aic,
            bic=bic,
            cutoff=cutoff,
            accuracy=accuracy,
            sensitivity=sensitivity,
            specificity=specificity,
            separated=separated,
            references=ref_map,
        )
    )
    model_metrics = [
        ("n", "Cases", "int64"),
        ("events", "Events (1)", "int64"),
        ("nonEvents", "Non-events (0)", "int64"),
        ("lrtChi2", "Likelihood ratio G²", "float64"),
        ("df", "df", "int64"),
        ("lrtP", "P value", "float64"),
        ("mcFaddenR2", "McFadden R²", "float64"),
        ("tjurR2", "Tjur R²", "float64"),
        ("auc", "ROC AUC", "float64"),
        ("aic", "AIC", "float64"),
    ]
    model_tab = detail_tab(
        ctx,
        "model",
        "Binary logistic regression · " + cases.info[0]["title"],
        model_metrics,
        [[model_scalars[k] for k, _, _ in model_metrics]],
        model_scalars,
    )

    coef_rows = []
    coef_scalars = {}
    for i, term in enumerate(terms):
        or_val = _safe_exp(float(params[i]))
        or_lo = _safe_exp(float(ci[i, 0]))
        or_hi = _safe_exp(float(ci[i, 1]))
        coef_rows.append(
            [
                term,
                float(params[i]),
                float(bse[i]),
                float(zvals[i]),
                float(pvals[i]),
                or_val,
                or_lo,
                or_hi,
            ]
        )
        coef_scalars[term] = {
            "estimate": float(params[i]),
            "se": float(bse[i]),
            "z": float(zvals[i]),
            "pValue": float(pvals[i]),
            "oddsRatio": or_val,
            "orLower": or_lo,
            "orUpper": or_hi,
        }
    coef_tab = detail_tab(
        ctx,
        "coefficients",
        "Log-odds & odds ratios",
        [
            ("term", "Term", "string"),
            ("estimate", "Log-odds (β)", "float64"),
            ("se", "SE", "float64"),
            ("z", "z", "float64"),
            ("pValue", "P value", "float64"),
            ("oddsRatio", "Odds ratio", "float64"),
            ("orLower", f"OR {ci_pct}% low", "float64"),
            ("orUpper", f"OR {ci_pct}% high", "float64"),
        ],
        coef_rows,
        clean_scalars({"terms": coef_scalars, "references": ref_map}),
    )

    class_scalars = clean_scalars(
        dict(
            cutoff=cutoff,
            tp=tp,
            fp=fp,
            tn=tn,
            fn=fn,
            sensitivity=sensitivity,
            specificity=specificity,
            ppv=ppv,
            npv=npv,
            accuracy=accuracy,
            balancedAccuracy=bal_acc,
        )
    )
    cm_tbl = make_table(
        "confusion_matrix",
        f"Classification matrix (cutoff = {cutoff:.3g})",
        [
            ("observed", "Observed", "string"),
            ("pred0", "Predicted 0", "int64"),
            ("pred1", "Predicted 1", "int64"),
            ("percentCorrect", "% correct", "float64"),
        ],
        [
            ["Observed 0 (non-event)", tn, fp, specificity * 100.0],
            ["Observed 1 (event)", fn, tp, sensitivity * 100.0],
            ["Overall", tn + fn, fp + tp, accuracy * 100.0],
        ],
    )
    cm_metrics_tbl = make_table(
        "classification_metrics",
        "Classification performance",
        [
            ("metric", "Metric", "string"),
            ("value", "Value (%)", "float64"),
            ("detail", "Counts", "string"),
        ],
        [
            ["Sensitivity (TPR)", sensitivity * 100.0, f"{tp} / {n_events}"],
            ["Specificity (TNR)", specificity * 100.0, f"{tn} / {n_non_events}"],
            ["Positive predictive value (PPV)", None if ppv is None else ppv * 100.0, f"{tp} / {tp + fp}"],
            ["Negative predictive value (NPV)", None if npv is None else npv * 100.0, f"{tn} / {tn + fn}"],
            ["Overall accuracy", accuracy * 100.0, f"{tp + tn} / {n}"],
            ["Balanced accuracy", bal_acc * 100.0, "0.5 × (Sens + Spec)"],
        ],
    )
    class_tab = {
        "id": "classification",
        "title": "Classification table",
        "scalars": class_scalars,
        "tables": [cm_tbl, cm_metrics_tbl],
    }

    roc_scalars = clean_scalars(
        dict(
            auc=auc,
            aucSe=auc_se,
            aucSeDeLong=se_dl,
            aucSeHanleyMcNeil=se_hm,
            aucLower=auc_lo,
            aucUpper=auc_hi,
            aucP=auc_p,
            optimalCutoff=best_cut,
            youdenJ=best_j,
            optimalSensitivity=best_sens,
            optimalSpecificity=best_spec,
            cutoff=cutoff,
            responseTitle=cases.info[0]["title"],
            events=n_events,
            nonEvents=n_non_events,
        )
    )
    roc_tab = detail_tab(
        ctx,
        "roc",
        f"ROC curve · AUC = {auc:.4f} ({ci_pct}% CI {auc_lo:.4f}–{auc_hi:.4f})",
        [
            ("cutoff", "Cutoff", "float64"),
            ("fpr", "100% - Specificity (%)", "float64"),
            ("tpr", "Sensitivity (%)", "float64"),
            ("specificity", "Specificity (%)", "float64"),
            ("youdenJ", "Youden's J", "float64"),
        ],
        roc_rows,
        roc_scalars,
    )

    pred_tab = detail_tab(
        ctx,
        "predictions",
        "Predicted probabilities",
        [
            ("rowId", "Row ID", "string"),
            ("label", "Case", "string"),
            ("observed", "Observed", "float64"),
            ("probability", "P(Y = 1)", "float64"),
            ("predicted", "Predicted", "int64"),
            ("residual", "Residual", "float64"),
        ],
        [
            [
                rid,
                cases.labels[i],
                float(y[i]),
                float(probs[i]),
                int(pred_bin[i]),
                float(y[i] - probs[i]),
            ]
            for i, rid in enumerate(cases.ids)
        ],
    )
    return [model_tab, coef_tab, class_tab, roc_tab, pred_tab]


def poisson(inputs, options, ctx):
    cases = _cases(inputs, options, ctx, True)
    y = np.asarray(cases.values[0], dtype=np.float64)
    if np.any(y < 0.0):
        raise InvalidInputError("Poisson regression requires a nonnegative count response.")
    if not np.all(np.isclose(y, np.round(y), atol=1e-9)):
        ctx.warn(
            "nonIntegerCount",
            "Response contains non-integer values; Poisson GLM evaluates the log-link quasi-likelihood.",
        )
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("Confidence level must be between 0.50 and 0.999.")
    alpha = 1.0 - confidence
    ci_pct = int(round(confidence * 100))

    n = len(y)
    design, terms, ref_map = _design(
        cases.info[1:], cases.values[1:], n, options, ctx, include_intercept=True
    )
    try:
        fit = sm.GLM(y, design, family=sm.families.Poisson()).fit()
        null_fit = sm.GLM(y, np.ones((n, 1), dtype=np.float64), family=sm.families.Poisson()).fit()
    except Exception as exc:
        raise NumericalFailureError(f"Poisson regression failed to converge: {exc}") from exc

    ctx.check_cancelled()
    params = np.asarray(fit.params, dtype=np.float64)
    bse = np.asarray(fit.bse, dtype=np.float64)
    zvals = np.asarray(fit.tvalues, dtype=np.float64)
    pvals = np.asarray(fit.pvalues, dtype=np.float64)
    ci = np.asarray(fit.conf_int(alpha=alpha), dtype=np.float64)
    mu_hat = np.asarray(fit.mu, dtype=np.float64)
    resid = np.asarray(fit.resid_deviance, dtype=np.float64)

    ll_fit = float(fit.llf)
    ll_null = float(null_fit.llf)
    df_model = len(terms) - 1
    lrt_chi2 = max(0.0, 2.0 * (ll_fit - ll_null))
    lrt_p = float(stats.chi2.sf(lrt_chi2, df_model))
    pearson_disp = float(fit.pearson_chi2 / fit.df_resid) if fit.df_resid > 0 else None
    if pearson_disp is not None and pearson_disp > 1.5:
        ctx.warn(
            "overdispersion",
            f"Pearson dispersion is {pearson_disp:.2f} (> 1.5), suggesting overdispersion. Standard errors may be underestimated.",
        )

    model_scalars = clean_scalars(
        dict(
            **cases.counts,
            logLikelihood=ll_fit,
            deviance=float(fit.deviance),
            dfResid=int(fit.df_resid),
            lrtChi2=lrt_chi2,
            df=df_model,
            lrtP=lrt_p,
            dispersion=pearson_disp,
            aic=float(fit.aic),
            references=ref_map,
        )
    )
    metrics = [
        ("n", "Cases", "int64"),
        ("lrtChi2", "Likelihood ratio G²", "float64"),
        ("df", "df", "int64"),
        ("lrtP", "P value", "float64"),
        ("deviance", "Deviance", "float64"),
        ("dispersion", "Pearson dispersion", "float64"),
        ("aic", "AIC", "float64"),
    ]
    model_tab = detail_tab(
        ctx,
        "model",
        "Poisson regression · " + cases.info[0]["title"],
        metrics,
        [[model_scalars[k] for k, _, _ in metrics]],
        model_scalars,
    )

    coef_rows = []
    coef_scalars = {}
    for i, term in enumerate(terms):
        irr = _safe_exp(float(params[i]))
        irr_lo = _safe_exp(float(ci[i, 0]))
        irr_hi = _safe_exp(float(ci[i, 1]))
        coef_rows.append(
            [
                term,
                float(params[i]),
                float(bse[i]),
                float(zvals[i]),
                float(pvals[i]),
                irr,
                irr_lo,
                irr_hi,
            ]
        )
        coef_scalars[term] = {
            "estimate": float(params[i]),
            "se": float(bse[i]),
            "z": float(zvals[i]),
            "pValue": float(pvals[i]),
            "irr": irr,
            "irrLower": irr_lo,
            "irrUpper": irr_hi,
        }
    coef_tab = detail_tab(
        ctx,
        "coefficients",
        "Log-rate & incidence rate ratios",
        [
            ("term", "Term", "string"),
            ("estimate", "Estimate (β)", "float64"),
            ("se", "SE", "float64"),
            ("z", "z", "float64"),
            ("pValue", "P value", "float64"),
            ("irr", "Rate ratio (IRR)", "float64"),
            ("irrLower", f"IRR {ci_pct}% low", "float64"),
            ("irrUpper", f"IRR {ci_pct}% high", "float64"),
        ],
        coef_rows,
        clean_scalars({"terms": coef_scalars, "references": ref_map}),
    )

    pred_tab = detail_tab(
        ctx,
        "predictions",
        "Fitted counts & deviance residuals",
        [
            ("rowId", "Row ID", "string"),
            ("label", "Case", "string"),
            ("observed", "Observed", "float64"),
            ("fitted", "Fitted count", "float64"),
            ("residual", "Deviance residual", "float64"),
        ],
        [
            [rid, cases.labels[i], float(y[i]), float(mu_hat[i]), float(resid[i])]
            for i, rid in enumerate(cases.ids)
        ],
    )
    return [model_tab, coef_tab, pred_tab]


def _fit_cox_breslow(
    x: np.ndarray,
    times: np.ndarray,
    events: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, float, float, float, bool]:
    """Exact Breslow partial log-likelihood Newton–Raphson Cox proportional hazards solver."""
    n, p = x.shape
    order = np.argsort(times, kind="mergesort")
    t_s = times[order]
    e_s = events[order]
    x_s = x[order]
    means = np.mean(x_s, axis=0)
    stds = np.std(x_s, axis=0)
    stds = np.where(stds > 1e-12, stds, 1.0)
    z_s = (x_s - means) / stds

    unique_ev_t = np.unique(t_s[e_s == 1])
    if unique_ev_t.size == 0:
        raise InvalidInputError("Cox proportional hazards model requires at least one observed event.")

    def eval_ll_grad_hess(beta: np.ndarray) -> tuple[float, np.ndarray, np.ndarray]:
        eta = np.clip(z_s @ beta, -30.0, 30.0)
        w = np.exp(eta)
        ll = 0.0
        grad = np.zeros(p, dtype=np.float64)
        hess = np.zeros((p, p), dtype=np.float64)
        for t in unique_ev_t:
            ev_mask = (t_s == t) & (e_s == 1)
            d = int(np.sum(ev_mask))
            if d == 0:
                continue
            risk_mask = t_s >= t
            w_r = w[risk_mask]
            z_r = z_s[risk_mask]
            s0 = float(np.sum(w_r))
            if s0 <= 0.0:
                continue
            s1 = w_r @ z_r
            s2 = (z_r.T * w_r) @ z_r
            z_bar = s1 / s0
            ll += float(np.sum(eta[ev_mask])) - d * math.log(s0)
            grad += np.sum(z_s[ev_mask], axis=0) - d * z_bar
            hess += d * (s2 / s0 - np.outer(z_bar, z_bar))
        return ll, grad, hess

    beta = np.zeros(p, dtype=np.float64)
    ll0, grad0, hess0 = eval_ll_grad_hess(beta)
    score_stat = float(grad0 @ np.linalg.pinv(hess0) @ grad0) if not np.allclose(hess0, 0.0) else 0.0

    converged = False
    for _ in range(60):
        ll, grad, hess = eval_ll_grad_hess(beta)
        if np.max(np.abs(grad)) < 1e-8:
            converged = True
            break
        reg_hess = hess + np.eye(p) * 1e-9
        try:
            step = np.linalg.solve(reg_hess, grad)
        except np.linalg.LinAlgError:
            step = np.linalg.pinv(reg_hess) @ grad
        step_scale = 1.0
        for _ in range(20):
            cand = beta + step_scale * step
            ll_cand, _, _ = eval_ll_grad_hess(cand)
            if math.isfinite(ll_cand) and ll_cand >= ll - 1e-12:
                beta = cand
                break
            step_scale *= 0.5
        if np.max(np.abs(step_scale * step)) < 1e-8:
            converged = True
            break

    ll_final, _, hess_final = eval_ll_grad_hess(beta)
    if not converged and not math.isfinite(ll_final):
        raise NumericalFailureError(
            "Cox proportional hazards model failed to converge (possible monotone likelihood)."
        )

    cov_z = np.linalg.pinv(hess_final)
    beta_orig = beta / stds
    scale_mat = np.diag(1.0 / stds)
    cov_orig = scale_mat @ cov_z @ scale_mat
    monotone = bool(np.any(np.abs(beta) > 15.0))
    return beta_orig, cov_orig, ll_final, ll0, score_stat, monotone


def _harrell_c_index(times: np.ndarray, events: np.ndarray, risk_score: np.ndarray) -> float | None:
    """Harrell's concordance index (C-index) for survival predictions."""
    n = len(times)
    concordant = 0.0
    comparable = 0.0
    for i in range(n):
        if events[i] != 1:
            continue
        ti = times[i]
        ri = risk_score[i]
        later = times > ti
        if not np.any(later):
            continue
        rj = risk_score[later]
        comparable += float(rj.size)
        concordant += float(np.sum(ri > rj)) + 0.5 * float(np.sum(ri == rj))
    if comparable <= 0.0:
        return None
    return concordant / comparable


def cox(inputs, options, ctx):
    desc, t = sample(inputs, "variables.v1")
    variables = desc["variables"]
    indices = {v["id"]: i for i, v in enumerate(variables)}
    numeric = [v["id"] for v in variables if v["role"] == "continuous"]
    time_id = options.get("time")
    event_id = options.get("event")
    if time_id not in numeric or event_id not in numeric or time_id == event_id:
        raise InvalidInputError("Cox regression requires distinct continuous Time and 0/1 Event variables.")
    selected = options.get("columns")
    if selected is None:
        selected = [k for k in numeric if k not in (time_id, event_id)]
    if (
        not isinstance(selected, list)
        or not selected
        or any(not isinstance(k, str) or k not in indices or k in (time_id, event_id) for k in selected)
        or len(set(selected)) != len(selected)
    ):
        raise InvalidInputError("Select at least one distinct predictor variable for Cox regression.")
    keys = [time_id, event_id, *selected]
    if len(keys) > MAX_TERMS:
        raise InvalidInputError(f"Use at most {MAX_TERMS} variables in a Cox model.")
    info = [variables[indices[k]] for k in keys]
    if any(v["role"] == "label" for v in info):
        raise InvalidInputError("Label columns cannot be used as Cox predictors.")
    if t.num_rows * len(keys) > 3_000_000:
        raise InvalidInputError("Selected data exceed the matrix analysis budget.")

    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("Confidence level must be between 0.50 and 0.999.")
    alpha = 1.0 - confidence
    z_crit = float(stats.norm.ppf(1.0 - alpha / 2.0))
    ci_pct = int(round(confidence * 100))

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
    times = np.asarray(values[0], dtype=np.float64)
    events_f = np.asarray(values[1], dtype=np.float64)
    if np.any(times < 0.0):
        raise InvalidInputError("Survival times must be nonnegative.")
    if not np.all((events_f == 0.0) | (events_f == 1.0)):
        raise InvalidInputError("Event indicator must be 1 (event) or 0 (censored).")
    events = events_f.astype(np.int64)
    n_events = int(np.sum(events == 1))
    n_censored = int(n - n_events)
    if n_events == 0:
        raise InvalidInputError("Cox proportional hazards regression requires at least one observed event.")
    for v, x in zip(info[2:], values[2:]):
        if np.all(x == x[0]):
            raise InvalidInputError(
                f"{v['title']} is constant in the included cases. Choose a predictor that varies."
            )
    label_idx = next((i for i, v in enumerate(variables) if v["role"] == "label"), None)
    ids = t["rowId"].to_numpy()[keep].tolist()
    labels = (
        t[f"v{label_idx}"].to_numpy()[keep].tolist() if label_idx is not None else [None] * n
    )

    design, terms, ref_map = _design(
        info[2:], values[2:], n, options, ctx, include_intercept=False
    )
    beta, cov, ll_fit, ll_null, score_chi2, monotone = _fit_cox_breslow(design, times, events)
    ctx.check_cancelled()

    se = np.sqrt(np.maximum(0.0, np.diag(cov)))
    if monotone or bool(np.any((~np.isfinite(se)) | (se > 50.0))):
        ctx.warn(
            "separation",
            "Monotone likelihood or near-separation detected. Hazard ratios and confidence intervals may be unstable.",
        )

    p_dim = len(beta)
    lrt_chi2 = max(0.0, 2.0 * (ll_fit - ll_null))
    lrt_p = float(stats.chi2.sf(lrt_chi2, p_dim))
    wald_chi2 = float(beta @ np.linalg.pinv(cov) @ beta) if p_dim > 0 else 0.0
    wald_p = float(stats.chi2.sf(max(0.0, wald_chi2), p_dim))
    score_p = float(stats.chi2.sf(max(0.0, score_chi2), p_dim))
    aic = -2.0 * ll_fit + 2.0 * p_dim
    bic = -2.0 * ll_fit + p_dim * math.log(max(1, n_events))

    eta = design @ beta
    rel_hazard = np.array([_safe_exp(float(e)) for e in eta], dtype=object)
    c_index = _harrell_c_index(times, events, eta)

    model_scalars = clean_scalars(
        dict(
            **counts,
            events=n_events,
            censored=n_censored,
            logLikelihood=ll_fit,
            nullLogLikelihood=ll_null,
            lrtChi2=lrt_chi2,
            df=p_dim,
            lrtP=lrt_p,
            waldChi2=wald_chi2,
            waldP=wald_p,
            scoreChi2=score_chi2,
            scoreP=score_p,
            concordance=c_index,
            aic=aic,
            bic=bic,
            references=ref_map,
        )
    )
    metrics = [
        ("n", "Cases", "int64"),
        ("events", "Events", "int64"),
        ("censored", "Censored", "int64"),
        ("lrtChi2", "Likelihood ratio χ²", "float64"),
        ("df", "df", "int64"),
        ("lrtP", "LRT P value", "float64"),
        ("waldChi2", "Wald χ²", "float64"),
        ("scoreChi2", "Score χ²", "float64"),
        ("concordance", "Harrell's C", "float64"),
        ("aic", "AIC", "float64"),
    ]
    model_tab = detail_tab(
        ctx,
        "model",
        f"Cox PH regression · {info[0]['title']} ({info[1]['title']})",
        metrics,
        [[model_scalars[k] for k, _, _ in metrics]],
        model_scalars,
    )

    coef_rows = []
    coef_scalars = {}
    for i, term in enumerate(terms):
        b = float(beta[i])
        s = float(se[i])
        z = b / s if s > 0.0 else 0.0
        pv = float(2.0 * stats.norm.sf(abs(z)))
        hr = _safe_exp(b)
        hr_lo = _safe_exp(b - z_crit * s)
        hr_hi = _safe_exp(b + z_crit * s)
        coef_rows.append([term, b, s, z, pv, hr, hr_lo, hr_hi])
        coef_scalars[term] = {
            "estimate": b,
            "se": s,
            "z": z,
            "pValue": pv,
            "hazardRatio": hr,
            "hrLower": hr_lo,
            "hrUpper": hr_hi,
        }
    coef_tab = detail_tab(
        ctx,
        "coefficients",
        "Log-hazard & hazard ratios (Breslow)",
        [
            ("term", "Term", "string"),
            ("estimate", "Log-HR (β)", "float64"),
            ("se", "SE", "float64"),
            ("z", "z", "float64"),
            ("pValue", "P value", "float64"),
            ("hazardRatio", "Hazard ratio", "float64"),
            ("hrLower", f"HR {ci_pct}% low", "float64"),
            ("hrUpper", f"HR {ci_pct}% high", "float64"),
        ],
        coef_rows,
        clean_scalars({"terms": coef_scalars, "references": ref_map}),
    )

    pred_tab = detail_tab(
        ctx,
        "predictions",
        "Linear predictor & relative hazard",
        [
            ("rowId", "Row ID", "string"),
            ("label", "Case", "string"),
            ("time", "Time", "float64"),
            ("event", "Event", "int64"),
            ("linearPredictor", "Linear predictor (Xβ)", "float64"),
            ("relativeHazard", "Relative hazard exp(Xβ)", "float64"),
        ],
        [
            [rid, labels[i], float(times[i]), int(events[i]), float(eta[i]), rel_hazard[i]]
            for i, rid in enumerate(ids)
        ],
    )
    return [model_tab, coef_tab, pred_tab]
