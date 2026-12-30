"""Nonlinear regression: 4PL, 5PL, Michaelis-Menten, and restricted custom equations (xy.nonlinear_regression v1)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable

import numpy as np
import pyarrow as pa
from scipy import optimize, special, stats as sp_stats

from ..errors import InvalidInputError, NumericalFailureError
from ..protocol import encode_result_table_arrow, sanitize_float
from .common import AnalysisContext, clean_scalars, make_table
from .expression import compile_custom_equation
from .linear_regression import (
    XySeriesData,
    extract_xy_table,
    replicates_lack_of_fit,
    runs_test_residuals,
)


@dataclass
class ModelDefinition:
    name: str
    param_names: tuple[str, ...]
    evaluate: Callable[[np.ndarray, dict[str, float]], np.ndarray]
    initial_guess: Callable[[np.ndarray, np.ndarray], dict[str, float]]
    default_bounds: dict[str, tuple[float, float]]


def _eval_4pl_log(x: np.ndarray, p: dict[str, float]) -> np.ndarray:
    bottom = p["Bottom"]
    top = p["Top"]
    log_ec50 = p["LogEC50"]
    hill = p["HillSlope"]
    z = np.clip(math.log(10.0) * hill * (x - log_ec50), -500.0, 500.0)
    return bottom + (top - bottom) * special.expit(z)


def _eval_4pl_linear(x: np.ndarray, p: dict[str, float]) -> np.ndarray:
    bottom = p["Bottom"]
    top = p["Top"]
    ec50 = p["EC50"]
    hill = p["HillSlope"]
    if ec50 <= 0.0:
        return np.full_like(x, np.nan, dtype=np.float64)
    out = np.empty_like(x, dtype=np.float64)
    pos = x > 0.0
    if np.any(pos):
        z = np.clip(hill * (np.log(x[pos]) - math.log(ec50)), -500.0, 500.0)
        out[pos] = bottom + (top - bottom) * special.expit(z)
    zero = x == 0.0
    if np.any(zero):
        out[zero] = bottom if hill >= 0.0 else top
    neg = x < 0.0
    if np.any(neg):
        out[neg] = np.nan
    return out


def _eval_5pl_log(x: np.ndarray, p: dict[str, float]) -> np.ndarray:
    bottom = p["Bottom"]
    top = p["Top"]
    log_ec50 = p["LogEC50"]
    hill = p["HillSlope"]
    s = p["S"]
    if s <= 0.0 or hill == 0.0:
        return np.full_like(x, np.nan, dtype=np.float64)
    pow_term = 2.0 ** (1.0 / s) - 1.0
    if pow_term <= 0.0:
        return np.full_like(x, np.nan, dtype=np.float64)
    log_xb = log_ec50 + math.log10(pow_term) / hill
    # 1 / (1 + 10^((log_xb - x)*hill))^s = exp(-s * log1p(exp(ln(10)*(log_xb - x)*hill)))
    u = np.clip(math.log(10.0) * (log_xb - x) * hill, -500.0, 500.0)
    log_denom = s * np.logaddexp(0.0, u)
    return bottom + (top - bottom) * np.exp(-np.clip(log_denom, -500.0, 500.0))


def _eval_5pl_linear(x: np.ndarray, p: dict[str, float]) -> np.ndarray:
    bottom = p["Bottom"]
    top = p["Top"]
    ec50 = p["EC50"]
    hill = p["HillSlope"]
    s = p["S"]
    if ec50 <= 0.0 or s <= 0.0 or hill == 0.0:
        return np.full_like(x, np.nan, dtype=np.float64)
    pow_term = 2.0 ** (1.0 / s) - 1.0
    if pow_term <= 0.0:
        return np.full_like(x, np.nan, dtype=np.float64)
    log_xb = math.log10(ec50) + math.log10(pow_term) / hill
    out = np.empty_like(x, dtype=np.float64)
    pos = x > 0.0
    if np.any(pos):
        u = np.clip(math.log(10.0) * (log_xb - np.log10(x[pos])) * hill, -500.0, 500.0)
        log_denom = s * np.logaddexp(0.0, u)
        out[pos] = bottom + (top - bottom) * np.exp(-np.clip(log_denom, -500.0, 500.0))
    zero = x == 0.0
    if np.any(zero):
        out[zero] = bottom if hill >= 0.0 else top
    neg = x < 0.0
    if np.any(neg):
        out[neg] = np.nan
    return out


def _eval_mm(x: np.ndarray, p: dict[str, float]) -> np.ndarray:
    vmax = p["Vmax"]
    km = p["Km"]
    denom = km + x
    with np.errstate(all="ignore"):
        return np.where(denom != 0.0, (vmax * x) / denom, np.nan)


def _guess_4pl(x: np.ndarray, y: np.ndarray, log_x: bool) -> dict[str, float]:
    order = np.argsort(x)
    xs, ys = x[order], y[order]
    y_min = float(np.min(ys))
    y_max = float(np.max(ys))
    # Infer direction (agonist vs antagonist) from first vs last quartile means
    q = max(1, xs.size // 4)
    increasing = float(np.mean(ys[-q:])) >= float(np.mean(ys[:q]))
    hill = 1.0 if increasing else -1.0
    mid_y = 0.5 * (y_min + y_max)
    if log_x:
        idx = int(np.argmin(np.abs(ys - mid_y)))
        mid_x = float(xs[idx])
        return {"Bottom": y_min, "Top": y_max, "LogEC50": mid_x, "HillSlope": hill}
    pos_mask = xs > 0.0
    if np.any(pos_mask):
        px, py = xs[pos_mask], ys[pos_mask]
        idx = int(np.argmin(np.abs(py - mid_y)))
        ec50 = max(1e-12, float(px[idx]))
    else:
        ec50 = 1.0
    return {"Bottom": y_min, "Top": y_max, "EC50": ec50, "HillSlope": hill}


def _guess_5pl(x: np.ndarray, y: np.ndarray, log_x: bool) -> dict[str, float]:
    g = _guess_4pl(x, y, log_x)
    g["S"] = 1.0
    return g


def _guess_mm(x: np.ndarray, y: np.ndarray) -> dict[str, float]:
    vmax = float(np.max(y))
    if vmax <= 0.0:
        vmax = float(np.max(np.abs(y))) or 1.0
    half = 0.5 * vmax
    pos = x > 0.0
    if np.any(pos):
        px, py = x[pos], y[pos]
        idx = int(np.argmin(np.abs(py - half)))
        km = max(1e-12, float(px[idx]))
    else:
        km = 1.0
    return {"Vmax": vmax, "Km": km}


def build_model_definition(options: dict[str, Any]) -> ModelDefinition:
    model = str(options.get("model", "fourPL"))
    x_scale = str(options.get("xScale", "linear"))
    if x_scale not in ("linear", "log"):
        raise InvalidInputError("xScale must be 'linear' or 'log'.")

    if model in ("fourPL", "4pl"):
        if x_scale == "log":
            return ModelDefinition(
                name="4PL (log X)",
                param_names=("Bottom", "Top", "LogEC50", "HillSlope"),
                evaluate=_eval_4pl_log,
                initial_guess=lambda x, y: _guess_4pl(x, y, True),
                default_bounds={},
            )
        return ModelDefinition(
            name="4PL (linear X)",
            param_names=("Bottom", "Top", "EC50", "HillSlope"),
            evaluate=_eval_4pl_linear,
            initial_guess=lambda x, y: _guess_4pl(x, y, False),
            default_bounds={"EC50": (1e-15, float("inf"))},
        )

    if model in ("fivePL", "5pl"):
        if x_scale == "log":
            return ModelDefinition(
                name="5PL asymmetric (log X)",
                param_names=("Bottom", "Top", "LogEC50", "HillSlope", "S"),
                evaluate=_eval_5pl_log,
                initial_guess=lambda x, y: _guess_5pl(x, y, True),
                default_bounds={"S": (1e-4, 1e4)},
            )
        return ModelDefinition(
            name="5PL asymmetric (linear X)",
            param_names=("Bottom", "Top", "EC50", "HillSlope", "S"),
            evaluate=_eval_5pl_linear,
            initial_guess=lambda x, y: _guess_5pl(x, y, False),
            default_bounds={"EC50": (1e-15, float("inf")), "S": (1e-4, 1e4)},
        )

    if model == "michaelisMenten":
        return ModelDefinition(
            name="Michaelis–Menten",
            param_names=("Vmax", "Km"),
            evaluate=_eval_mm,
            initial_guess=_guess_mm,
            default_bounds={"Km": (1e-15, float("inf"))},
        )

    if model == "custom":
        equation = options.get("equation")
        raw_params = options.get("parameters")
        raw_consts = options.get("constants") or {}
        if not isinstance(equation, str):
            raise InvalidInputError("Custom model requires string 'equation'.")
        if not isinstance(raw_params, list) or not raw_params:
            raise InvalidInputError("Custom model requires non-empty list 'parameters'.")
        param_names: list[str] = []
        custom_inits: dict[str, float] = {}
        custom_bounds: dict[str, tuple[float, float]] = {}
        for item in raw_params:
            if isinstance(item, str):
                param_names.append(item)
                custom_inits[item] = 1.0
            elif isinstance(item, dict) and isinstance(item.get("name"), str):
                nm = item["name"]
                param_names.append(nm)
                custom_inits[nm] = float(item.get("initial", 1.0))
                lo = float(item["lower"]) if item.get("lower") is not None else -float("inf")
                hi = float(item["upper"]) if item.get("upper") is not None else float("inf")
                if lo != -float("inf") or hi != float("inf"):
                    custom_bounds[nm] = (lo, hi)
            else:
                raise InvalidInputError("Each custom parameter must be a name string or {name, initial, lower, upper}.")
        compiled = compile_custom_equation(equation, param_names, raw_consts)
        return ModelDefinition(
            name=f"Custom: {equation}",
            param_names=compiled.allowed_params,
            evaluate=compiled.evaluate,
            initial_guess=lambda _x, _y: dict(custom_inits),
            default_bounds=custom_bounds,
        )

    raise InvalidInputError(
        f"Unsupported nonlinear model '{model}'. Expected fourPL, fivePL, michaelisMenten, or custom."
    )


def _weights_for(y: np.ndarray, weighting: str) -> np.ndarray:
    if weighting == "none":
        return np.ones_like(y, dtype=np.float64)
    if weighting == "1/Y^2":
        if np.any(y == 0.0):
            raise InvalidInputError("1/Y^2 weighting cannot be used when any Y value equals 0.")
        return 1.0 / np.abs(y)
    if weighting == "1/Y":
        if np.any(y <= 0.0):
            raise InvalidInputError("1/Y weighting requires all Y values to be strictly positive.")
        return 1.0 / np.sqrt(y)
    raise InvalidInputError(f"Unsupported weighting '{weighting}'. Expected 'none', '1/Y', or '1/Y^2'.")


def compute_aicc(n: int, sse: float, k_free: int) -> float | None:
    """Prism exact corrected Akaike Information Criterion (K = k_free + 1 including sigma^2)."""
    k = k_free + 1
    if n <= k + 1 or sse <= 0.0:
        return None
    return float(n * math.log(sse / n) + 2.0 * k + (2.0 * k * (k + 1.0)) / (n - k - 1.0))


def fit_single_series(
    series: XySeriesData,
    model: ModelDefinition,
    options: dict[str, Any],
    alpha: float,
    ctx: AnalysisContext,
) -> dict[str, Any]:
    x, y = series.x, series.y
    n = int(x.size)
    constraints = options.get("constraints") or {}
    if not isinstance(constraints, dict):
        raise InvalidInputError("options.constraints must be an object keyed by parameter name.")
    weighting = str(options.get("weighting", "none"))
    max_nfev = int(options.get("maxIterations", 4000))
    max_nfev = max(100, min(50_000, max_nfev))
    w_sqrt = _weights_for(y, weighting)

    fixed: dict[str, float] = {}
    free_names: list[str] = []
    init_map = model.initial_guess(x, y)
    lower_list: list[float] = []
    upper_list: list[float] = []
    x0_list: list[float] = []

    for pname in model.param_names:
        c = constraints.get(pname, {})
        if not isinstance(c, dict):
            raise InvalidInputError(f"Constraint for parameter '{pname}' must be an object.")
        if c.get("fixed") is not None:
            fv = float(c["fixed"])
            if not math.isfinite(fv):
                raise InvalidInputError(f"Fixed value for '{pname}' must be finite.")
            fixed[pname] = fv
            continue
        free_names.append(pname)
        def_lo, def_hi = model.default_bounds.get(pname, (-float("inf"), float("inf")))
        lo = float(c["lower"]) if c.get("lower") is not None else def_lo
        hi = float(c["upper"]) if c.get("upper") is not None else def_hi
        if lo >= hi:
            raise InvalidInputError(f"Lower bound must be strictly less than upper bound for '{pname}'.")
        guess = float(c["initial"]) if c.get("initial") is not None else float(init_map.get(pname, 1.0))
        if math.isfinite(lo) and guess <= lo:
            guess = lo + (0.1 * (hi - lo) if math.isfinite(hi) else max(1e-6, abs(lo) * 0.1 + 1e-6))
        if math.isfinite(hi) and guess >= hi:
            guess = hi - (0.1 * (hi - lo) if math.isfinite(lo) else max(1e-6, abs(hi) * 0.1 + 1e-6))
        x0_list.append(guess)
        lower_list.append(lo)
        upper_list.append(hi)

    k_free = len(free_names)
    if k_free == 0:
        raise InvalidInputError("At least one parameter must be free (unfixed) to perform a fit.")
    if n <= k_free:
        raise InvalidInputError(
            f"Model '{model.name}' has {k_free} free parameters, requiring at least {k_free + 1} points in {series.title} (found {n}).",
            {"column": series.id, "reason": "insufficientN"},
        )

    def _unpack(theta: np.ndarray) -> dict[str, float]:
        p = dict(fixed)
        for nm, val in zip(free_names, theta):
            p[nm] = float(val)
        return p

    def _residuals(theta: np.ndarray) -> np.ndarray:
        pred = model.evaluate(x, _unpack(theta))
        if not np.all(np.isfinite(pred)):
            return np.full(n, 1e12, dtype=np.float64)
        return w_sqrt * (y - pred)

    has_bounds = any(math.isfinite(v) for v in lower_list) or any(math.isfinite(v) for v in upper_list)
    x0 = np.asarray(x0_list, dtype=np.float64)
    lb = np.asarray(lower_list, dtype=np.float64)
    ub = np.asarray(upper_list, dtype=np.float64)

    # Try primary start, plus alternate HillSlope sign / shifted starts if needed for 4PL/5PL.
    starts = [x0]
    if "HillSlope" in free_names:
        hi_idx = free_names.index("HillSlope")
        alt = x0.copy()
        alt[hi_idx] = -alt[hi_idx]
        if lb[hi_idx] < alt[hi_idx] < ub[hi_idx]:
            starts.append(alt)

    best_res = None
    for st in starts:
        ctx.check_cancelled()
        try:
            res = optimize.least_squares(
                _residuals,
                st,
                bounds=(lb, ub) if has_bounds else (-np.inf, np.inf),
                method="trf" if has_bounds else "lm",
                max_nfev=max_nfev,
                ftol=1e-12,
                xtol=1e-12,
                gtol=1e-12,
            )
            if best_res is None or (res.cost < best_res.cost and np.all(np.isfinite(res.fun))):
                best_res = res
        except Exception:
            continue

    if best_res is None or not np.all(np.isfinite(best_res.x)):
        raise NumericalFailureError(
            f"Nonlinear regression failed to converge for {series.title}.",
            {"column": series.id, "reason": "nonConvergence"},
        )

    best_params = _unpack(best_res.x)
    y_pred = model.evaluate(x, best_params)
    if not np.all(np.isfinite(y_pred)):
        raise NumericalFailureError(
            f"Model produced non-finite predictions at optimum for {series.title}.",
            {"column": series.id, "reason": "nonFinitePrediction"},
        )

    raw_resid = y - y_pred
    weighted_resid = w_sqrt * raw_resid
    sse_weighted = float(np.sum(weighted_resid ** 2))
    sse_raw = float(np.sum(raw_resid ** 2))
    sst_raw = float(np.sum((y - float(np.mean(y))) ** 2))
    df = n - k_free
    s2 = sse_weighted / df
    syx = math.sqrt(s2)
    rmse = math.sqrt(sse_raw / n)
    r2 = (1.0 - sse_raw / sst_raw) if sst_raw > 0 else (1.0 if sse_raw == 0 else 0.0)
    adj_r2 = 1.0 - (1.0 - r2) * (n - 1) / df if df > 0 else None
    aicc = compute_aicc(n, sse_weighted, k_free)

    # Covariance & rank-deficiency / ambiguity check via SVD of Jacobian
    jac = np.asarray(best_res.jac, dtype=np.float64)
    _, sv, vt = np.linalg.svd(jac, full_matrices=False)
    ambiguous = False
    if sv.size == 0 or sv[0] == 0.0 or (sv[-1] / sv[0] < 1e-8):
        ambiguous = True
        ctx.warn(
            "ambiguousFit",
            f"Fit for {series.title} is ambiguous (ill-conditioned Jacobian); confidence intervals may be unreliable.",
            column=series.id,
        )
    if not best_res.success:
        ctx.warn(
            "nonConvergence",
            f"Optimizer stopped before strict convergence for {series.title}: {best_res.message}",
            column=series.id,
        )

    threshold = np.finfo(float).eps * max(jac.shape) * (sv[0] if sv.size > 0 else 1.0)
    mask = sv > threshold
    vt_good = vt[mask]
    sv_good = sv[mask]
    if sv_good.size > 0:
        jtj_inv = (vt_good.T / (sv_good ** 2)) @ vt_good
        cov = jtj_inv * s2
    else:
        cov = np.full((k_free, k_free), np.nan)

    t_crit = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df))
    param_results: dict[str, dict[str, Any]] = {}
    free_idx_map = {nm: i for i, nm in enumerate(free_names)}

    for pname in model.param_names:
        val = best_params[pname]
        if pname in fixed:
            param_results[pname] = {
                "value": val,
                "se": None,
                "ciLower": None,
                "ciUpper": None,
                "fixed": True,
            }
        else:
            idx = free_idx_map[pname]
            var_i = float(cov[idx, idx]) if np.isfinite(cov[idx, idx]) and cov[idx, idx] >= 0 else None
            se_i = math.sqrt(var_i) if (var_i is not None and not ambiguous) else None
            ci_lo = val - t_crit * se_i if se_i is not None else None
            ci_hi = val + t_crit * se_i if se_i is not None else None
            param_results[pname] = {
                "value": val,
                "se": se_i,
                "ciLower": ci_lo,
                "ciUpper": ci_hi,
                "fixed": False,
            }

    runs_n, runs_p = runs_test_residuals(x, raw_resid)
    lof_f, lof_p = replicates_lack_of_fit(x, y, y_pred, k_free)

    return {
        "series": series,
        "params": best_params,
        "paramResults": param_results,
        "freeNames": free_names,
        "n": n,
        "k": k_free,
        "df": df,
        "sse": sse_weighted,
        "sseRaw": sse_raw,
        "syx": syx,
        "rmse": rmse,
        "rSquared": r2,
        "adjustedRSquared": adj_r2,
        "aicc": aicc,
        "converged": bool(best_res.success),
        "ambiguous": ambiguous,
        "iterations": int(best_res.nfev),
        "runsCount": runs_n,
        "runsTestP": runs_p,
        "lackOfFitF": lof_f,
        "lackOfFitP": lof_p,
        "yPred": y_pred,
        "residuals": raw_resid,
    }


def fit_global_shared(
    series_list: list[XySeriesData],
    model: ModelDefinition,
    shared_params: list[str],
    options: dict[str, Any],
    alpha: float,
    ctx: AnalysisContext,
) -> dict[str, Any]:
    """Simultaneously fit multiple XY series with a declared subset of shared global parameters."""
    shared_set = set(shared_params)
    for sp in shared_set:
        if sp not in model.param_names:
            raise InvalidInputError(f"Unknown shared parameter '{sp}' for model '{model.name}'.")

    constraints = options.get("constraints") or {}
    weighting = str(options.get("weighting", "none"))
    max_nfev = max(100, min(50_000, int(options.get("maxIterations", 6000))))

    fixed: dict[str, float] = {}
    for pname in model.param_names:
        c = constraints.get(pname, {})
        if isinstance(c, dict) and c.get("fixed") is not None:
            fixed[pname] = float(c["fixed"])

    free_shared = [p for p in model.param_names if p in shared_set and p not in fixed]
    free_local = [p for p in model.param_names if p not in shared_set and p not in fixed]

    all_x = np.concatenate([s.x for s in series_list])
    all_y = np.concatenate([s.y for s in series_list])
    global_guess = model.initial_guess(all_x, all_y)

    x0: list[float] = []
    lb: list[float] = []
    ub: list[float] = []
    slot_names: list[str] = []

    def _append_param(pname: str, label: str, guess_map: dict[str, float]) -> None:
        c = constraints.get(pname, {})
        def_lo, def_hi = model.default_bounds.get(pname, (-float("inf"), float("inf")))
        lo = float(c["lower"]) if isinstance(c, dict) and c.get("lower") is not None else def_lo
        hi = float(c["upper"]) if isinstance(c, dict) and c.get("upper") is not None else def_hi
        g = float(c["initial"]) if isinstance(c, dict) and c.get("initial") is not None else float(guess_map.get(pname, 1.0))
        if math.isfinite(lo) and g <= lo:
            g = lo + 1e-4
        if math.isfinite(hi) and g >= hi:
            g = hi - 1e-4
        slot_names.append(label)
        x0.append(g)
        lb.append(lo)
        ub.append(hi)

    for p in free_shared:
        _append_param(p, f"shared:{p}", global_guess)
    for s in series_list:
        local_guess = model.initial_guess(s.x, s.y)
        for p in free_local:
            _append_param(p, f"{s.id}:{p}", local_guess)

    k_free = len(x0)
    total_n = int(all_x.size)
    if k_free == 0 or total_n <= k_free:
        raise InvalidInputError("Insufficient data points for global shared-parameter fit.")

    w_list = [_weights_for(s.y, weighting) for s in series_list]

    def _unpack_all(theta: np.ndarray) -> list[dict[str, float]]:
        shared_vals = {p: float(theta[i]) for i, p in enumerate(free_shared)}
        out = []
        offset = len(free_shared)
        for _ in series_list:
            pm = dict(fixed)
            pm.update(shared_vals)
            for j, p in enumerate(free_local):
                pm[p] = float(theta[offset + j])
            offset += len(free_local)
            out.append(pm)
        return out

    def _residuals(theta: np.ndarray) -> np.ndarray:
        pms = _unpack_all(theta)
        chunks = []
        for s, w, pm in zip(series_list, w_list, pms):
            pred = model.evaluate(s.x, pm)
            if not np.all(np.isfinite(pred)):
                chunks.append(np.full(s.x.size, 1e12, dtype=np.float64))
            else:
                chunks.append(w * (s.y - pred))
        return np.concatenate(chunks)

    has_bounds = any(math.isfinite(v) for v in lb) or any(math.isfinite(v) for v in ub)
    res = optimize.least_squares(
        _residuals,
        np.asarray(x0, dtype=np.float64),
        bounds=(np.asarray(lb), np.asarray(ub)) if has_bounds else (-np.inf, np.inf),
        method="trf" if has_bounds else "lm",
        max_nfev=max_nfev,
        ftol=1e-12,
        xtol=1e-12,
        gtol=1e-12,
    )
    if not np.all(np.isfinite(res.x)):
        raise NumericalFailureError("Global shared-parameter fit failed to converge.")

    sse = float(np.sum(res.fun ** 2))
    df = total_n - k_free
    aicc = compute_aicc(total_n, sse, k_free)
    param_maps = _unpack_all(res.x)
    return {
        "n": total_n,
        "k": k_free,
        "df": df,
        "sse": sse,
        "syx": math.sqrt(sse / df) if df > 0 else None,
        "aicc": aicc,
        "converged": bool(res.success),
        "perSeriesParams": {s.id: pm for s, pm in zip(series_list, param_maps)},
        "sharedParameters": free_shared,
    }


def run_xy_nonlinear_regression(
    inputs: dict[str, tuple[dict[str, Any], pa.Table]],
    options: dict[str, Any],
    ctx: AnalysisContext,
) -> list[dict[str, Any]]:
    if "sample" not in inputs:
        raise InvalidInputError("Missing required input slot 'sample'.", {"slot": "sample"})
    descriptor, table = inputs["sample"]
    replicates_mode = str(options.get("replicatesMode", "individual"))
    confidence = float(options.get("confidenceLevel", 0.95))
    if not (0.5 <= confidence < 1.0):
        raise InvalidInputError("confidenceLevel must be in [0.5, 1.0).")
    alpha = 1.0 - confidence
    curve_points = max(20, min(500, int(options.get("curvePoints", 150))))

    model = build_model_definition(options)
    series_list = extract_xy_table(descriptor, table, replicates_mode=replicates_mode)
    active = [s for s in series_list if s.x.size > 0]
    if not active:
        raise InvalidInputError("No valid (X, Y) pairs remain in any series.", {"reason": "emptySample"})

    selected_ids = options.get("series")
    if selected_ids is not None:
        if not isinstance(selected_ids, list):
            raise InvalidInputError("options.series must be a list of series IDs.")
        id_set = set(selected_ids)
        active = [s for s in active if s.id in id_set]
        if not active:
            raise InvalidInputError("None of the selected series have valid observations.")

    scalars: dict[str, Any] = {}
    param_rows: list[list[Any]] = []
    diag_rows: list[list[Any]] = []
    curve_rows: list[list[Any]] = []
    residual_rows: list[list[Any]] = []

    for idx, s in enumerate(active):
        ctx.check_cancelled()
        fit = fit_single_series(s, model, options, alpha, ctx)
        scalars[s.id] = clean_scalars(
            {
                "model": model.name,
                "parameters": fit["paramResults"],
                "bestFit": fit["params"],
                "n": fit["n"],
                "k": fit["k"],
                "df": fit["df"],
                "sse": fit["sse"],
                "syx": fit["syx"],
                "rmse": fit["rmse"],
                "rSquared": fit["rSquared"],
                "adjustedRSquared": fit["adjustedRSquared"],
                "aicc": fit["aicc"],
                "converged": fit["converged"],
                "ambiguous": fit["ambiguous"],
                "runsTestP": fit["runsTestP"],
                "lackOfFitP": fit["lackOfFitP"],
            }
        )
        for pname, pinfo in fit["paramResults"].items():
            param_rows.append(
                [
                    s.title,
                    pname,
                    pinfo["value"],
                    pinfo["se"],
                    pinfo["ciLower"],
                    pinfo["ciUpper"],
                    "Fixed" if pinfo["fixed"] else ("Ambiguous" if fit["ambiguous"] else "Fitted"),
                ]
            )
        diag_rows.append(
            [
                s.title,
                fit["n"],
                fit["df"],
                fit["rSquared"],
                fit["adjustedRSquared"],
                fit["sse"],
                fit["syx"],
                fit["aicc"],
                fit["runsTestP"],
                fit["lackOfFitP"],
                fit["converged"],
                fit["ambiguous"],
            ]
        )

        # Build smooth curve points (log-spaced if strictly positive linear-X spans >2 decades)
        x_min, x_max = float(np.min(s.x)), float(np.max(s.x))
        if x_min > 0.0 and x_max / x_min > 100.0 and options.get("xScale", "linear") == "linear":
            x_grid = np.geomspace(x_min, x_max, curve_points)
        else:
            x_grid = np.linspace(x_min, x_max, curve_points)
        y_grid = model.evaluate(x_grid, fit["params"])
        for xg, yg in zip(x_grid, y_grid):
            curve_rows.append([s.title, float(xg), sanitize_float(float(yg))])

        for rid, xv, yv, yp, rv in zip(s.row_ids, s.x, s.y, fit["yPred"], fit["residuals"]):
            residual_rows.append([s.title, rid, float(xv), float(yv), float(yp), float(rv)])

        ctx.report_progress((idx + 1) / len(active))

    ci_pct = int(round(confidence * 100))
    summary_tbl = make_table(
        "nonlinear_params",
        f"Nonlinear regression · {model.name}",
        [
            ("series", "Series", "string"),
            ("parameter", "Parameter", "string"),
            ("value", "Best-fit", "float64"),
            ("se", "Std. Error", "float64"),
            ("ciLower", f"{ci_pct}% CI lower", "float64"),
            ("ciUpper", f"{ci_pct}% CI upper", "float64"),
            ("status", "Status", "string"),
        ],
        param_rows,
    )
    diag_tbl = make_table(
        "nonlinear_diagnostics",
        "Goodness of fit & diagnostics",
        [
            ("series", "Series", "string"),
            ("n", "N", "int64"),
            ("df", "df", "int64"),
            ("rSquared", "R²", "float64"),
            ("adjRSquared", "Adjusted R²", "float64"),
            ("sse", "Sum of squares", "float64"),
            ("syx", "Sy.x", "float64"),
            ("aicc", "AICc", "float64"),
            ("runsP", "Runs test P", "float64"),
            ("lofP", "Lack-of-fit P", "float64"),
            ("converged", "Converged", "boolean"),
            ("ambiguous", "Ambiguous", "boolean"),
        ],
        diag_rows,
    )
    curve_cols = [
        {"key": "series", "title": "Series", "type": "string"},
        {"key": "x", "title": "X", "type": "float64"},
        {"key": "yFit", "title": "Fitted Y", "type": "float64"},
    ]
    curve_desc, curve_ipc = encode_result_table_arrow(
        "curve_att", "curve", "fitted_curve", "Fitted nonlinear curve", curve_cols, curve_rows
    )
    ctx.attachments.append((curve_desc, curve_ipc))

    resid_tbl = make_table(
        "residuals_table",
        "Residuals",
        [
            ("series", "Series", "string"),
            ("rowId", "Row ID", "string"),
            ("x", "X", "float64"),
            ("y", "Observed Y", "float64"),
            ("yPred", "Predicted Y", "float64"),
            ("residual", "Residual", "float64"),
        ],
        residual_rows,
    )

    return [
        {"id": "summary", "title": "Best-fit parameters", "scalars": scalars, "tables": [summary_tbl]},
        {"id": "diagnostics", "title": "Goodness of fit & covariance", "scalars": {}, "tables": [diag_tbl]},
        {"id": "curve", "title": "Fitted curve", "scalars": {}, "tables": [], "attachment": "curve_att"},
        {"id": "residuals", "title": "Residuals", "scalars": {}, "tables": [resid_tbl]},
    ]
