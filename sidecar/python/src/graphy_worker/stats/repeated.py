"""Repeated-measures ANOVA with one or two factors.

Complete data uses the classic partition of the sums of squares. Data with missing
values uses a mixed model fitted by REML, so subjects with gaps still contribute.
Both routes give the same answer when nothing is missing and variances are positive.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy import linalg, optimize, stats as sp_stats

from ..errors import InvalidInputError, NumericalFailureError


@dataclass
class Effect:
    key: str
    ss: float | None
    df: float
    ms: float | None
    f: float | None
    dfn: float
    dfd: float
    p: float | None
    epsilon: float | None = None


@dataclass
class Fit:
    """Result of `fit`. `cube` is subjects x rows x columns, NaN where missing."""

    method: str
    repeated: str
    sphericity: bool
    effects: dict[str, Effect]
    subject_terms: list[Effect]
    residual_ss: float | None
    residual_df: float
    residual_ms: float
    total_ss: float
    total_df: int
    variances: dict[str, float]
    n_subjects: int
    n_values: int
    cube: np.ndarray
    group: np.ndarray
    strata: dict[str, tuple[float, float]] = field(default_factory=dict)
    beta: np.ndarray | None = None
    cov: np.ndarray | None = None
    comparison_df: float = 0.0
    on_boundary: bool = False
    cells: np.ndarray | None = None


def gg_epsilon(residuals: np.ndarray) -> float:
    """Geisser-Greenhouse epsilon from subject residuals, pairwise where values are missing."""
    k = residuals.shape[1]
    if k <= 2:
        return 1.0
    seen = ~np.isnan(residuals)
    filled = np.where(seen, residuals, 0.0)
    counts = seen.astype(float).T @ seen.astype(float)
    cov = np.divide(filled.T @ filled, counts, out=np.zeros((k, k)), where=counts > 0)
    centred = cov - cov.mean(0) - cov.mean(1)[:, None] + cov.mean()
    bottom = float((centred * centred).sum())
    if bottom <= 0.0:
        return 1.0
    return float(min(1.0, max(1.0 / (k - 1), np.trace(centred) ** 2 / ((k - 1) * bottom))))


def _test(key: str, ss: float, df: float, error_ms: float, error_df: float, epsilon: float | None = None) -> Effect:
    ms = ss / df
    e = 1.0 if epsilon is None else epsilon
    if error_ms <= 0.0 or error_df <= 0:
        return Effect(key, ss, df, ms, None, df * e, error_df * e, None, epsilon)
    f = ms / error_ms
    return Effect(key, ss, df, ms, f, df * e, error_df * e, float(sp_stats.f.sf(f, df * e, error_df * e)), epsilon)


def _nan_mean(a: np.ndarray, axis: Any) -> np.ndarray:
    seen = ~np.isnan(a)
    count = seen.sum(axis)
    return np.divide(np.where(seen, a, 0.0).sum(axis), count, out=np.full(np.shape(count), np.nan), where=count > 0)


def _contrasts(levels: int) -> np.ndarray:
    return np.vstack([np.eye(levels - 1), -np.ones(levels - 1)]) if levels > 1 else np.zeros((1, 0))


def fit(
    cube: np.ndarray, group: np.ndarray, repeated: str, sphericity: bool,
    mixed: bool = False, interaction: bool = True,
) -> Fit:
    """Fit y ~ row * column with matching.

    cube[s, r, c] holds subject s. When only rows are matched, each subject sits in one
    column, `group[s]`. Matching within columns is the same analysis with rows and columns swapped.
    """
    if repeated == "columns":
        turned = fit(cube.transpose(0, 2, 1), group, "rows", sphericity, mixed, interaction)
        swap = {"row": "column", "column": "row", "interaction": "interaction"}
        turned.effects = {swap[k]: e for k, e in turned.effects.items()}
        for k, e in turned.effects.items():
            e.key = k
        turned.cells = turned.cells.T
        turned.repeated = "columns"
        return turned
    if repeated not in ("rows", "both"):
        raise InvalidInputError("Choose which factor is matched: rows, columns or both.", {"field": "repeatedFactor"})

    n, rows, cols = cube.shape
    seen = ~np.isnan(cube)
    y = cube[seen]
    if repeated == "both":
        group = np.zeros(n, dtype=int)
        full = bool(seen.all())
        if n < 2:
            raise InvalidInputError("Repeated measures needs at least two subjects.")
    else:
        full = all(bool(seen[s, :, group[s]].all()) for s in range(n))
        per = np.bincount(group, minlength=cols)
        if n - cols < 1:
            raise InvalidInputError("Repeated measures needs at least two subjects in one of the groups.")
        if (per == 0).any():
            raise InvalidInputError("Every group needs at least one subject.")
    cells = _nan_mean(cube, 0)
    if np.isnan(cells).any():
        raise InvalidInputError("Every combination of the two factors needs at least one value.", {"reason": "emptyCells"})
    if cols == 1 or rows == 1:
        interaction = True
    total_ss = float(((y - y.mean()) ** 2).sum())
    classic = full and not mixed
    model = None if classic else _reml_model(cube, group, repeated == "both", interaction)
    fitted = cells
    if not interaction:
        # Without an interaction term the residuals are deviations from the parallel fit.
        fitted = _parallel(cube)
    residuals = cube - fitted
    eps: dict[str, float | None] = {"row": None, "column": None, "interaction": None}
    if not sphericity:
        if repeated == "rows":
            eps["row"] = eps["interaction"] = gg_epsilon(np.array([residuals[s, :, group[s]] for s in range(n)]))
        else:
            eps["row"] = gg_epsilon(_nan_mean(residuals, 2))
            eps["column"] = gg_epsilon(_nan_mean(residuals, 1))
            row_part, col_part = _contrasts(rows), _contrasts(cols)
            if rows > 2 or cols > 2:
                eps["interaction"] = _interaction_epsilon(residuals, row_part, col_part)
            else:
                eps["interaction"] = 1.0
    base = dict(
        repeated=repeated, sphericity=sphericity, total_ss=total_ss, total_df=y.size - 1,
        n_subjects=n, n_values=int(y.size), cube=cube, group=group, cells=model["cells"] if model else cells,
    )
    if classic:
        return _classic(cube, group, cells, eps, base, interaction)
    return _reml(model, eps, base)


def _parallel(cube: np.ndarray) -> np.ndarray:
    """Least-squares cell means without an interaction."""
    _, rows, cols = cube.shape
    _, r, c = np.nonzero(~np.isnan(cube))
    X = np.hstack([np.eye(rows)[r], np.eye(cols)[c][:, 1:]])
    beta = np.linalg.lstsq(X, cube[~np.isnan(cube)], rcond=None)[0]
    return beta[:rows, None] + np.concatenate([[0.0], beta[rows:]])


def _interaction_epsilon(residuals: np.ndarray, row_part: np.ndarray, col_part: np.ndarray) -> float:
    n, rows, cols = residuals.shape
    flat = residuals.reshape(n, rows * cols)
    seen = ~np.isnan(flat)
    filled = np.where(seen, flat, 0.0)
    counts = seen.astype(float).T @ seen.astype(float)
    cov = np.divide(filled.T @ filled, counts, out=np.zeros((rows * cols,) * 2), where=counts > 0)
    basis = np.kron(np.linalg.qr(row_part)[0], np.linalg.qr(col_part)[0])
    m = basis.T @ cov @ basis
    d = m.shape[0]
    bottom = float((m * m).sum())
    return float(min(1.0, max(1.0 / d, np.trace(m) ** 2 / (d * bottom)))) if bottom > 0 else 1.0


def _classic(cube: np.ndarray, group: np.ndarray, cells: np.ndarray, eps: dict[str, float | None], base: dict[str, Any], interaction: bool) -> Fit:
    n, rows, cols = cube.shape
    if base["repeated"] == "rows":
        table = np.array([cube[s, :, group[s]] for s in range(n)])
        per = np.bincount(group, minlength=cols).astype(float)
        subject = table.mean(1)
        col_mean = cells.mean(0)
        grand = float((per * col_mean).sum() / per.sum())
        ss_col = rows * float((per * (col_mean - grand) ** 2).sum())
        ss_subj = rows * float(((subject - col_mean[group]) ** 2).sum())
        df_subj = n - cols
        inner = cells - col_mean
        weighted = (inner * per).sum(1) / per.sum()
        ss_int = float((per * (inner - weighted[:, None]) ** 2).sum())
        # Type III: every column counts equally, whatever its number of subjects.
        ss_row = float((inner.mean(1) ** 2).sum() / ((1.0 / per).sum() / cols**2))
        resid = table - subject[:, None] - inner[:, group].T
        ss_res = float((resid**2).sum())
        df_res = (rows - 1) * (n - cols)
        if not interaction:
            ss_row = float(n * (weighted**2).sum())
            ss_res, df_res = ss_res + ss_int, df_res + (rows - 1) * (cols - 1)
        ms_subj, ms_res = ss_subj / df_subj, ss_res / df_res if df_res else 0.0
        _need_error(ss_res, base["total_ss"])
        effects = {"row": _test("row", ss_row, rows - 1, ms_res, df_res, eps["row"])}
        if cols > 1:
            if interaction:
                effects["interaction"] = _test("interaction", ss_int, (rows - 1) * (cols - 1), ms_res, df_res, eps["interaction"])
            effects["column"] = _test("column", ss_col, cols - 1, ms_subj, df_subj)
        return Fit(
            method="classic", effects=effects, subject_terms=[_test("subject", ss_subj, df_subj, ms_res, df_res)],
            residual_ss=ss_res, residual_df=df_res, residual_ms=ms_res,
            variances={}, strata={"subject": (ss_subj, df_subj), "residual": (ss_res, df_res)}, comparison_df=df_res, **base,
        )
    grand = cube.mean()
    rm, cm, sm = cells.mean(1), cells.mean(0), cube.mean((1, 2))
    sr, sc = cube.mean(2), cube.mean(1)
    ss_row = n * cols * float(((rm - grand) ** 2).sum())
    ss_col = n * rows * float(((cm - grand) ** 2).sum())
    ss_int = n * float(((cells - rm[:, None] - cm + grand) ** 2).sum())
    ss_subj = rows * cols * float(((sm - grand) ** 2).sum())
    ss_sr = cols * float(((sr - sm[:, None] - rm + grand) ** 2).sum())
    ss_sc = rows * float(((sc - sm[:, None] - cm + grand) ** 2).sum())
    resid = (
        cube - cells - sr[:, :, None] - sc[:, None, :] + rm[:, None] + cm + sm[:, None, None] - grand
    )
    ss_res = float((resid**2).sum())
    a, b, s = rows - 1, cols - 1, n - 1
    df_res = a * b * s
    if not interaction:
        ss_res, df_res = ss_res + ss_int, df_res + a * b
    ms = {"subject": ss_subj / s, "row": ss_sr / (a * s), "column": ss_sc / (b * s), "residual": ss_res / df_res}
    _need_error(ss_res + ss_sr + ss_sc, base["total_ss"])
    effects = {
        "interaction": _test("interaction", ss_int, a * b, ms["residual"], df_res, eps["interaction"]),
        "row": _test("row", ss_row, a, ms["row"], a * s, eps["row"]),
        "column": _test("column", ss_col, b, ms["column"], b * s, eps["column"]),
    }
    if not interaction:
        del effects["interaction"]
    # The subject effect has no single exact error term here, so it is reported without a test.
    subject = Effect("subject", ss_subj, s, ms["subject"], None, s, 0, None)
    return Fit(
        method="classic", effects=effects,
        subject_terms=[
            subject,
            Effect("rowBySubject", ss_sr, a * s, ms["row"], None, a * s, 0, None),
            Effect("columnBySubject", ss_sc, b * s, ms["column"], None, b * s, 0, None),
        ],
        residual_ss=ss_res, residual_df=df_res, residual_ms=ms["residual"], variances={},
        strata={"subject": (ss_subj, s), "row": (ss_sr, a * s), "column": (ss_sc, b * s), "residual": (ss_res, df_res)},
        comparison_df=df_res, **base,
    )


def _need_error(error_ss: float, total_ss: float) -> None:
    if error_ss <= 1e-24 * max(total_ss, 1e-300):
        raise NumericalFailureError(
            "Every subject responds identically, so there is no residual variation to test against.",
            {"reason": "zeroResidualVariance"},
        )


def _reml_model(cube: np.ndarray, group: np.ndarray, both: bool, interaction: bool) -> dict[str, Any]:
    n, rows, cols = cube.shape
    seen = ~np.isnan(cube)
    row_part, col_part = _contrasts(rows), _contrasts(cols)
    a, b = rows - 1, cols - 1
    design = np.zeros((rows, cols, 1 + a + b + a * b))
    design[:, :, 0] = 1.0
    design[:, :, 1 : 1 + a] = row_part[:, None, :]
    design[:, :, 1 + a : 1 + a + b] = col_part[None, :, :]
    design[:, :, 1 + a + b :] = np.einsum("ri,cj->rcij", row_part, col_part).reshape(rows, cols, a * b)
    if not interaction:
        design = design[:, :, : 1 + a + b]
    p = design.shape[2]
    N = int(seen.sum())
    if N <= p:
        raise InvalidInputError("There are too few values to fit this model.")
    scale = float(np.nanstd(cube)) or 1.0
    centre = float(np.nanmean(cube))
    # Subjects with the same missing pattern share one covariance block.
    patterns: dict[bytes, tuple[np.ndarray, list[int]]] = {}
    for s in range(n):
        patterns.setdefault(seen[s].tobytes(), (seen[s], []))[1].append(s)
    blocks = []
    for mask, members in patterns.values():
        if not mask.any():
            continue
        r_idx, c_idx = np.nonzero(mask)
        terms = [np.ones((r_idx.size, r_idx.size))]
        if both:
            terms += [(r_idx[:, None] == r_idx).astype(float), (c_idx[:, None] == c_idx).astype(float)]
        Y = np.array([(cube[s][mask] - centre) / scale for s in members]).T
        blocks.append((design[mask], terms, Y))
    q = 3 if both else 1
    names = ["subject", "rowBySubject", "columnBySubject"][:q]
    nu = N - p

    def evaluate(lam: np.ndarray, need: str = "value"):
        xtx = np.zeros((p, p))
        xty = np.zeros(p)
        logdet = 0.0
        kept = []
        for X, terms, Y in blocks:
            V = np.eye(X.shape[0]) + sum(l * t for l, t in zip(lam, terms))
            chol = linalg.cho_factor(V, lower=True)
            Vi = linalg.cho_solve(chol, np.eye(X.shape[0]))
            m = Y.shape[1]
            logdet += 2.0 * m * float(np.log(np.diag(chol[0])).sum())
            VX = Vi @ X
            xtx += m * X.T @ VX
            xty += VX.T @ Y.sum(1)
            kept.append((X, terms, Y, Vi, VX, m))
        inv = np.linalg.inv(xtx)
        beta = inv @ xty
        rss = 0.0
        for X, _, Y, Vi, _, _ in kept:
            e = Y - (X @ beta)[:, None]
            rss += float((e * (Vi @ e)).sum())
        value = 0.5 * (logdet + np.linalg.slogdet(xtx)[1] + nu * math.log(max(rss, 1e-300)))
        if need == "fit":
            return beta, inv, rss / nu
        grad = np.zeros(q)
        for X, terms, Y, Vi, VX, m in kept:
            e = Vi @ (Y - (X @ beta)[:, None])
            for i, t in enumerate(terms):
                tr = m * float((Vi * t).sum()) - m * float(np.trace(inv @ (VX.T @ t @ VX)))
                grad[i] += 0.5 * (tr - nu * float((e * (t @ e)).sum()) / rss)
        return value, grad

    best = None
    starts = [np.zeros(q), np.full(q, 0.5), np.full(q, 5.0)] + ([np.eye(3)[i] * 2.0 for i in range(3)] if both else [])
    for start in starts:
        res = optimize.minimize(
            evaluate, start, jac=True, method="L-BFGS-B", bounds=[(0.0, 1e8)] * q,
            options={"ftol": 1e-15, "gtol": 1e-11, "maxiter": 500},
        )
        if best is None or res.fun < best.fun - 1e-13:
            best = res
    lam = np.where(best.x < 1e-9, 0.0, best.x)
    active = np.flatnonzero(lam)
    if active.size:
        # Polish so P values keep their digits: solve the score equations for nonzero variances.
        def score(u: np.ndarray) -> np.ndarray:
            full = lam.copy()
            full[active] = np.exp(u)
            return evaluate(full)[1][active] * np.exp(u)

        sol = optimize.root(score, np.log(lam[active]), method="hybr", options={"xtol": 1e-13})
        if np.all(np.abs(sol.x - np.log(lam[active])) < 0.05):
            lam[active] = np.exp(sol.x)
    if (lam >= 9e7).any():
        raise NumericalFailureError(
            "There is almost no variation left after matching, so the mixed model cannot be estimated.",
            {"reason": "zeroResidualVariance"},
        )
    beta, inv, sigma2 = evaluate(lam, "fit")
    beta = beta * scale
    beta[0] += centre
    return dict(
        beta=beta, cov=inv * sigma2 * scale**2, sigma2=sigma2 * scale**2, lam=lam, active=active, names=names,
        design=design, seen=seen, cells=design @ beta, both=both, nu=nu, interaction=interaction, group=group,
    )


def _reml(model: dict[str, Any], eps: dict[str, float | None], base: dict[str, Any]) -> Fit:
    beta, cov, lam, active, both, nu = (model[k] for k in ("beta", "cov", "lam", "active", "both", "nu"))
    design, N, n = model["design"], base["n_values"], base["n_subjects"]
    rows, cols, p = design.shape
    a, b = rows - 1, cols - 1
    ab = a * b if model["interaction"] else 0
    q = lam.size
    spans = {"row": slice(1, 1 + a), "column": slice(1 + a, 1 + a + b), "interaction": slice(1 + a + b, p)}
    residual = model["sigma2"]
    variances = {k: float(v * residual) for k, v in zip(model["names"], lam)}

    if not active.size:
        error = {"row": nu, "column": nu, "interaction": nu}
    elif both:
        s = n - 1
        error = {"row": a * s, "column": b * s, "interaction": max(1, N - 1 - a - b - ab - s * (1 + a + b))}
    else:
        within = max(1, N - n - a - ab)
        error = {"row": within, "interaction": within, "column": n - cols}
    effects = {}
    for key, span in spans.items():
        size = span.stop - span.start
        if size == 0:
            continue
        w = beta[span]
        f = max(0.0, float(w @ np.linalg.solve(cov[span, span], w)) / size)
        e = eps[key]
        k = 1.0 if e is None else e
        effects[key] = Effect(key, None, size, None, f, size * k, error[key] * k, float(sp_stats.f.sf(f, size * k, error[key] * k)), e)

    # Cell comparisons use what is left after the fixed effects and the subject terms in use.
    used = nu
    if active.size:
        used = N - _rank(design, model["seen"], active)
    return Fit(
        method="mixed", effects=effects, subject_terms=[], residual_ss=None, residual_df=error["interaction" if "interaction" in error else "row"],
        residual_ms=residual, variances=variances, beta=beta, cov=cov, comparison_df=float(max(1, used)),
        on_boundary=active.size < q, **base,
    )


def _rank(design: np.ndarray, seen: np.ndarray, active: np.ndarray) -> int:
    s_idx, r_idx, c_idx = np.nonzero(seen)
    parts = [design[r_idx, c_idx]]
    codes = [s_idx, s_idx * seen.shape[1] + r_idx, s_idx * seen.shape[2] + c_idx]
    for i in active:
        _, code = np.unique(codes[i], return_inverse=True)
        parts.append(np.eye(int(code.max()) + 1)[code])
    return int(np.linalg.matrix_rank(np.hstack(parts)))


def welch(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    vx, vy = x.var(ddof=1) / x.size, y.var(ddof=1) / y.size
    if vx + vy <= 0:
        return 0.0, float(x.size + y.size - 2)
    return math.sqrt(vx + vy), float((vx + vy) ** 2 / (vx**2 / (x.size - 1) + vy**2 / (y.size - 1)))


def individual_error(x: np.ndarray, y: np.ndarray, matched: bool) -> tuple[float, float, float] | None:
    """Difference, SE and df from just these two sets of values, without assuming equal variances."""
    if matched:
        d = (x - y)[~np.isnan(x - y)]
        if d.size < 2:
            return None
        return float(d.mean()), float(d.std(ddof=1)) / math.sqrt(d.size), float(d.size - 1)
    x, y = x[~np.isnan(x)], y[~np.isnan(y)]
    if x.size < 2 or y.size < 2:
        return None
    return float(x.mean() - y.mean()), *welch(x, y)


def weights_error(model: Fit, weights: np.ndarray) -> tuple[float, float]:
    """SE and df of a contrast of cell means (rows x columns) with one shared error estimate."""
    w = weights.T if model.repeated == "columns" else weights
    if model.method == "mixed":
        rows, cols = w.shape
        a, b = _contrasts(rows), _contrasts(cols)
        load = np.concatenate([[w.sum()], w.sum(1) @ a, w.sum(0) @ b, np.einsum("rc,ri,cj->ij", w, a, b).ravel()])[: model.beta.size]
        return math.sqrt(max(0.0, float(load @ model.cov @ load))), model.comparison_df
    n, rows, cols = model.cube.shape
    ss_res, df_res = model.strata["residual"]
    if model.repeated == "both":
        # Prism compares cells against the residual once both factors are matched.
        return math.sqrt(ss_res / df_res * float((w**2).sum()) / n), float(df_res)
    per = np.bincount(model.group, minlength=cols).astype(float)
    ss_subj, df_subj = model.strata["subject"]
    between = float((w.sum(0) ** 2 / (rows * per)).sum())
    within = float((w**2 / per).sum()) - between
    if between < 1e-12:
        return math.sqrt(ss_res / df_res * within), float(df_res)
    if within < 1e-12:
        return math.sqrt(ss_subj / df_subj * between), float(df_subj)
    pooled = (ss_subj + ss_res) / (df_subj + df_res)
    return math.sqrt(pooled * float((w**2 / per).sum())), float(df_subj + df_res)
