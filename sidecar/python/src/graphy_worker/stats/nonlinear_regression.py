"""Nonlinear regression: built-in catalog and restricted custom equations (xy.nonlinear_regression v1)."""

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
from .equations import ALIASES, CATALOG, CURVES, constants_for, set_values, starting_sets, starting_values
from .expression import compile_custom_equation
from .linear_regression import (
    XySeriesData,
    extract_xy_table,
    replicates_lack_of_fit,
    runs_test_residuals,
)
from .profile import open_side, profile_fit


@dataclass
class ModelDefinition:
    name: str
    param_names: tuple[str, ...]
    evaluate: Callable[[np.ndarray, dict[str, float]], np.ndarray]
    initial_guess: Callable[[np.ndarray, np.ndarray], dict[str, float]]
    default_bounds: dict[str, tuple[float, float]]
    # For an equation with a constant that differs between data sets.
    per_set: str | None = None
    set_values: Callable[[list], dict[str, float]] | None = None
    set_guesses: Callable[[list, dict[str, float]], list[dict[str, float]]] | None = None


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
    bottom, top = p["Bottom"], p["Top"]
    hill, s = p["HillSlope"], p["S"]
    if s <= 0.0 or hill == 0.0:
        return np.full_like(x, np.nan, dtype=np.float64)
    # log(2**(1/S) - 1) without overflow or cancellation across the full
    # allowed asymmetry range. X = LogEC50 must always be the midpoint.
    a = math.log(2.0) / s
    log_factor = a + math.log(-math.expm1(-a))
    u = log_factor + math.log(10.0) * (p["LogEC50"] - x) * hill
    return bottom + (top - bottom) * np.exp(-s * np.logaddexp(0.0, u))


def _eval_5pl_linear(x: np.ndarray, p: dict[str, float]) -> np.ndarray:
    out = np.full_like(x, np.nan, dtype=np.float64)
    if p["EC50"] <= 0.0 or p["S"] <= 0.0 or p["HillSlope"] == 0.0:
        return out
    pos = x > 0.0
    out[pos] = _eval_5pl_log(np.log10(x[pos]), {**p, "LogEC50": math.log10(p["EC50"])})
    out[x == 0.0] = p["Bottom"] if p["HillSlope"] > 0 else p["Top"]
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

    model = ALIASES.get(model, model)
    if model in CATALOG:
        spec = CATALOG[model]
        names = spec.names(x_scale)
        bounds = {p: (1e-15, float("inf")) for p in spec.positive if p in names}
        if model in ("fourPL", "fivePL"):
            log = x_scale == "log"
            if model == "fourPL":
                label = "4PL"
                evaluate = _eval_4pl_log if log else _eval_4pl_linear
                guess = _guess_4pl
            else:
                label = "5PL asymmetric"
                evaluate = _eval_5pl_log if log else _eval_5pl_linear
                guess = _guess_5pl
                bounds["S"] = (1e-4, 1e4)
            return ModelDefinition(f"{label} ({x_scale} X)", names, evaluate,
                                   lambda x, y: guess(x, y, log), bounds)
        if model == "michaelisMenten":
            return ModelDefinition("Michaelis–Menten", names, _eval_mm, _guess_mm, bounds)
        curve = CURVES[model]
        known = constants_for(model, options)
        if spec.perSet:
            return ModelDefinition(
                spec.label, names, curve, lambda x, y: {}, bounds, spec.perSet["name"],
                lambda series: set_values(model, options, series),
                lambda series, values: starting_sets(model, series, values, x_scale),
            )
        return ModelDefinition(spec.label, names, (lambda x, p: curve(x, {**p, **known})) if known else curve,
                               lambda x, y: starting_values(model, x, y, x_scale), bounds)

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
        f"Unsupported nonlinear model '{model}'."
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


# Relative finite-difference step used by least_squares (2-point rule).
_FD_STEP = float(np.finfo(np.float64).eps ** 0.5)
_P6827 = 100.0 * math.erf(1.0 / math.sqrt(2.0))


def _parameter_scales(residuals, x0: np.ndarray, size: float) -> np.ndarray:
    """Pick a unit for each parameter so one finite-difference step moves the fit measurably.

    The starting value is the natural unit. A start that is only rounding noise away
    from zero is a useless one, so widen it until the residuals respond (at most to 1).
    """
    base = residuals(x0)
    scale = np.where(x0 != 0.0, np.maximum(np.abs(x0), 1e-30), 1.0)
    for i in range(x0.size):
        while scale[i] < 1.0:
            probe = x0.copy()
            probe[i] += _FD_STEP * scale[i]
            if np.linalg.norm(residuals(probe) - base) > 1e-11 * size:
                break
            scale[i] = min(1.0, scale[i] * 100.0)
    return scale


def _solve(residuals, x0, lb, ub, max_nfev, size, loss_scale=None):
    """Bounded least squares that gives the same answer whatever units X and Y use.

    SciPy's finite-difference step has an absolute floor near 1.5e-8, which is larger
    than a nanomolar EC50 expressed in molar. Solving for theta / scale keeps every
    parameter near 1. Residuals are divided by ``size``, the norm of the weighted Y,
    because the gradient tolerance is absolute too. ``x`` comes back in original units, ``jac`` in scaled units,
    with ``scale`` and ``at_limit`` attached.
    ``loss_scale`` switches from squares to the Lorentzian sum of ln(1 + (r / loss_scale)^2).
    """
    bounded = bool(np.any(np.isfinite(lb)) or np.any(np.isfinite(ub)))
    start = np.asarray(x0, dtype=np.float64)
    size = size or 1.0
    best = None
    for _ in range(3):
        scale = _parameter_scales(residuals, start, size)
        res = optimize.least_squares(
            lambda u: residuals(u * scale) / size,
            start / scale,
            bounds=(lb / scale, ub / scale) if bounded else (-np.inf, np.inf),
            method="trf" if bounded or loss_scale else "lm",
            loss="cauchy" if loss_scale else "linear",
            f_scale=loss_scale / size if loss_scale else 1.0,
            x_scale="jac",
            max_nfev=max_nfev,
            ftol=1e-12,
            xtol=1e-12,
            gtol=1e-12,
        )
        res.x = np.clip(res.x * scale, lb, ub)
        res.scale = scale
        res.fun, res.jac, res.cost = res.fun * size, res.jac * size, res.cost * size**2
        if best is None or res.cost <= best.cost:
            best = res
        # A start far larger than the solution leaves the steps too coarse. Go again from there.
        if not np.all(np.isfinite(res.x)) or np.all((res.x == 0.0) | (np.abs(res.x) >= 1e-3 * scale)):
            break
        start = res.x
    margin = 1e-7 * np.maximum(np.abs(best.x), best.scale)
    best.at_limit = bool(np.any((best.x - lb <= margin) | (ub - best.x <= margin)))
    return best


def robust_sd(residuals: np.ndarray, k_free: int) -> float:
    """RSDR of Motulsky & Brown (2006): 68.27th percentile of |r| with the N / (N - K) correction."""
    n = residuals.size
    return float(np.percentile(np.abs(residuals), _P6827)) * n / (n - k_free)


def _solve_robust(residuals, starts, lb, ub, max_nfev, size, ctx):
    """Minimize the Lorentzian objective with an adaptive scale (Motulsky & Brown 2006).

    The scale is the RSDR of the current residuals, so it starts wide and tightens as the
    curve settles on the bulk of the data. Each start is tried directly and through its
    least-squares solution. The Lorentzian likelihood picks between the end points.
    """
    k = len(starts[0])
    n = residuals(starts[0]).size
    # With fewer points the curve can pass through 68% of them exactly and ignore the rest.
    if math.ceil(_P6827 / 100.0 * (n - 1)) + 1 <= k:
        raise InvalidInputError(
            f"Robust fitting needs more observations: {n} points cannot determine {k} parameters and a robust scale.",
            {"reason": "insufficientN"},
        )
    floor = 1e-10 * size / math.sqrt(n)
    seeds = [np.asarray(x, dtype=np.float64) for x in starts]
    for x in list(seeds):
        try:
            seeds.append(_solve(residuals, x, lb, ub, max_nfev, size).x)
        except (ValueError, np.linalg.LinAlgError):
            continue
    best = None
    for theta in seeds:
        rsdr = robust_sd(residuals(theta), k)
        res, settled = None, False
        for step in range(100):
            ctx.check_cancelled()
            try:
                res = _solve(residuals, theta, lb, ub, max_nfev, size, max(rsdr, floor))
            except (ValueError, np.linalg.LinAlgError):
                res = None
                break
            theta = res.x
            new = robust_sd(residuals(theta), k)
            settled = new <= floor or abs(new - rsdr) <= 1e-8 * rsdr
            # The percentile is not smooth, so damp late steps that could cycle.
            rsdr = new if settled or step < 20 else math.sqrt(new * rsdr)
            if settled:
                break
        if res is None or not np.all(np.isfinite(theta)):
            continue
        scale = max(rsdr, floor)
        merit = n * math.log(scale) + float(np.sum(np.log1p((residuals(theta) / scale) ** 2)))
        # Mirrored curves tie, so keep the earlier start unless the gain is real.
        if best is None or (settled, -merit) > (best.success, -best.merit + 1e-6):
            res.success, res.merit, res.rsdr = settled, merit, scale
            res.message = "the robust scale did not settle" if not settled else res.message
            best = res
    return best


def _match_orientation(residuals, theta, start, names, lb, ub, size):
    """Report a 4PL with the slope direction of its start: swapping Bottom and Top gives the same curve."""
    if not {"Bottom", "Top", "HillSlope"} <= set(names):
        return theta
    bottom, top, hill = (names.index(p) for p in ("Bottom", "Top", "HillSlope"))
    if theta[hill] * start[hill] >= 0.0:
        return theta
    flipped = theta.copy()
    flipped[[bottom, top]] = theta[[top, bottom]]
    flipped[hill] = -theta[hill]
    if np.any(flipped < lb) or np.any(flipped > ub):
        return theta
    same = np.linalg.norm(residuals(flipped) - residuals(theta)) <= 1e-9 * size
    return flipped if same else theta


def curve_bands(model, params, free, cov, x, t_crit, syx=0.0, new=0.0):
    """Half-width of the band around a curve: t * sqrt(g' C g + new * Sy.x²).

    ``cov`` belongs to the ``free`` parameters. ``new`` is 0 for the curve itself and 1 / m for
    the mean of m further measurements.
    """
    size = np.sqrt(np.clip(np.diag(cov), 0.0, None))
    grad = np.empty((x.size, len(free)))
    for i, name in enumerate(free):
        step = 1e-3 * size[i] or 1e-6 * max(abs(params[name]), 1e-30)
        up, down = ({**params, name: params[name] + d} for d in (step, -step))
        high, low = model.evaluate(x, up), model.evaluate(x, down)
        grad[:, i] = (high - low) / (2.0 * step)
    variance = np.einsum("ij,jk,ik->i", grad, cov, grad)
    return t_crit * np.sqrt(np.clip(variance, 0.0, None) + new * syx * syx)


def _influence(weighted_residuals: np.ndarray, rsdr: float) -> np.ndarray:
    """Weight of each observation relative to least squares: 1 on the curve, near 0 far away."""
    return 1.0 / (1.0 + (weighted_residuals / rsdr) ** 2)


def is_robust(options: dict[str, Any]) -> bool:
    objective = options.get("objective", "leastSquares")
    if objective not in ("leastSquares", "robust"):
        raise InvalidInputError("objective must be 'leastSquares' or 'robust'.")
    return objective == "robust"


def wants_profile(options: dict[str, Any]) -> bool:
    """Whether limits come from the profile likelihood. Robust fits have no intervals at all."""
    intervals = options.get("intervals", "symmetric")
    if intervals not in ("profile", "symmetric"):
        raise InvalidInputError("intervals must be 'profile' or 'symmetric'.")
    return intervals == "profile" and not is_robust(options)


def _exact(res, size: float) -> bool:
    """The curve passes through every point, so there is no scatter to build an interval from."""
    return float(np.linalg.norm(res.fun)) <= 1e-10 * size


def _report_open(ctx, limits: dict[str, tuple[float | None, float | None]], title: str, column=None) -> None:
    sides = [f"{name} ({side})" for name, pair in limits.items() if (side := open_side(pair))]
    if sides:
        ctx.warn(
            "openInterval",
            f"The data for {title} do not set every limit: {', '.join(sides)}. "
            "More points along the curve, or a wider range of X, would help.",
            column=column,
        )


def _scaled_svd(res):
    """SVD of the Jacobian with unit columns, plus factors that restore parameter units."""
    col = np.linalg.norm(res.jac, axis=0)
    col[col == 0.0] = 1.0
    _, sv, vt = np.linalg.svd(res.jac / col, full_matrices=False)
    return sv, vt, res.scale / col


def _validate_bounds(model: ModelDefinition, constraints: dict[str, Any]) -> None:
    for pname, (minimum, maximum) in model.default_bounds.items():
        constraint = constraints.get(pname)
        if not isinstance(constraint, dict) or model.name.startswith("Custom:"):
            continue
        for field in ("fixed", "lower", "upper"):
            if constraint.get(field) is not None and not minimum <= float(constraint[field]) <= maximum:
                raise InvalidInputError(f"{field} for {pname} is outside the equation's valid range.")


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

    _validate_bounds(model, constraints)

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

    robust = is_robust(options)
    size = float(np.linalg.norm(w_sqrt * y))
    if size == 0.0:
        raise InvalidInputError(
            f"Every Y value in {series.title} is zero, so there is no curve to fit.", {"column": series.id}
        )
    tie = 1e-10 * size * size
    best_res = None
    if robust:
        best_res = _solve_robust(_residuals, starts, lb, ub, max_nfev, size, ctx)
        if best_res is not None:
            best_res.x = _match_orientation(_residuals, best_res.x, x0, free_names, lb, ub, size)
    for st in [] if robust else starts:
        ctx.check_cancelled()
        try:
            res = _solve(_residuals, st, lb, ub, max_nfev, size)
            # The mirrored start reaches the same curve with Bottom/Top swapped, so
            # only take it when it is really better, not on rounding noise.
            if best_res is None or (res.cost < best_res.cost - tie and np.all(np.isfinite(res.fun))):
                best_res = res
        except Exception:
            continue

    if best_res is None or not np.all(np.isfinite(best_res.x)):
        raise NumericalFailureError(
            f"Nonlinear regression failed to converge for {series.title}.",
            {"column": series.id, "reason": "nonConvergence"},
        )

    limits = None
    if wants_profile(options) and not best_res.at_limit and not _exact(best_res, size):
        best_res, limits = profile_fit(
            _residuals, best_res, lambda theta: _solve(_residuals, theta, lb, ub, max_nfev, size),
            lb, ub, alpha, ctx.check_cancelled, starts=starts,
        )
        if limits is None and not best_res.at_limit:
            ctx.warn("unstableFit", f"Several curves fit {series.title} about equally well, so intervals are omitted.",
                     column=series.id)
        elif limits is not None:
            _report_open(ctx, dict(zip(free_names, limits)), series.title, series.id)
    no_interval = wants_profile(options) and limits is None and not _exact(best_res, size)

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
    sv, vt, to_units = _scaled_svd(best_res)
    ambiguous = False
    if sv.size == 0 or sv[0] == 0.0 or (sv[-1] / sv[0] < 1e-8):
        ambiguous = True
        ctx.warn(
            "ambiguousFit",
            f"Fit for {series.title} is ambiguous (ill-conditioned Jacobian); "
            + ("standard errors are omitted." if limits else "confidence intervals may be unreliable."),
            column=series.id,
        )
    at_limit = best_res.at_limit
    if at_limit and not ambiguous:
        ctx.warn(
            "activeBound",
            f"Fit for {series.title} reached a parameter limit."
            + ("" if robust else " Standard errors and intervals are omitted."),
            column=series.id,
        )
    if not best_res.success:
        ctx.warn(
            "nonConvergence",
            f"Optimizer stopped before strict convergence for {series.title}: {best_res.message}",
            column=series.id,
        )

    threshold = np.finfo(float).eps * max(best_res.jac.shape) * (sv[0] if sv.size > 0 else 1.0)
    mask = sv > threshold
    vt_good = vt[mask]
    sv_good = sv[mask]
    if sv_good.size > 0:
        jtj_inv = (vt_good.T / (sv_good ** 2)) @ vt_good
        cov = jtj_inv * s2 * np.outer(to_units, to_units)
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
            se_i = math.sqrt(var_i) if (var_i is not None and not ambiguous and not at_limit and not robust) else None
            ci_lo = val - t_crit * se_i if se_i is not None else None
            ci_hi = val + t_crit * se_i if se_i is not None else None
            if limits is not None:
                ci_lo, ci_hi = limits[idx]
            elif no_interval:
                ci_lo = ci_hi = None
            param_results[pname] = {
                "value": val,
                "se": se_i,
                "ciLower": ci_lo,
                "ciUpper": ci_hi,
                "fixed": False,
                **({"open": open_side(limits[idx])} if limits is not None else {}),
            }

    runs_n, runs_p = runs_test_residuals(x, raw_resid)
    lof_f, lof_p = replicates_lack_of_fit(x, y, y_pred, k_free)
    if robust:
        # These all assume the curve minimizes the sum of squares.
        sse_weighted = sse_raw = syx = r2 = adj_r2 = aicc = lof_f = lof_p = None

    return {
        "rsdr": best_res.rsdr if robust else None,
        "influence": _influence(weighted_resid, best_res.rsdr) if robust else None,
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
        "cov": None if robust or ambiguous or at_limit else cov,
        "tCrit": t_crit,
        "sigma": None if robust else math.sqrt(s2),
    }


def fit_global_shared(
    series_list: list[XySeriesData],
    model: ModelDefinition,
    shared_params: list[str],
    options: dict[str, Any],
    alpha: float,
    ctx: AnalysisContext,
    *,
    include_series: bool = False,
) -> dict[str, Any]:
    """Simultaneously fit multiple XY series with a declared subset of shared global parameters."""
    if not isinstance(shared_params, list) or not shared_params or not all(isinstance(p, str) for p in shared_params):
        raise InvalidInputError("Select one or more parameter names to share.")
    shared_set = set(shared_params)
    for sp in shared_set:
        if sp not in model.param_names:
            raise InvalidInputError(f"Unknown shared parameter '{sp}' for model '{model.name}'.")

    constraints = options.get("constraints") or {}
    weighting = str(options.get("weighting", "none"))
    max_nfev = max(100, min(50_000, int(options.get("maxIterations", 6000))))

    if not isinstance(constraints, dict):
        raise InvalidInputError("Constraints must be keyed by parameter name.")
    _validate_bounds(model, constraints)
    fixed: dict[str, float] = {}
    for pname in model.param_names:
        c = constraints.get(pname, {})
        if not isinstance(c, dict):
            raise InvalidInputError(f"Invalid constraint for {pname}.")
        if c.get("fixed") is not None:
            fixed[pname] = float(c["fixed"])
            if not math.isfinite(fixed[pname]):
                raise InvalidInputError(f"Fixed value for {pname} must be finite.")

    free_shared = [p for p in model.param_names if p in shared_set and p not in fixed]
    free_local = [p for p in model.param_names if p not in shared_set and p not in fixed]

    all_x = np.concatenate([s.x for s in series_list])
    values = model.set_values(series_list) if model.per_set else {}
    guesses = model.set_guesses(series_list, values) if model.per_set else None
    global_guess = guesses[0] if guesses else model.initial_guess(all_x, np.concatenate([s.y for s in series_list]))

    x0: list[float] = []
    lb: list[float] = []
    ub: list[float] = []


    def _append_param(pname: str, guess_map: dict[str, float]) -> None:
        c = constraints.get(pname, {})
        def_lo, def_hi = model.default_bounds.get(pname, (-float("inf"), float("inf")))
        lo = float(c["lower"]) if isinstance(c, dict) and c.get("lower") is not None else def_lo
        hi = float(c["upper"]) if isinstance(c, dict) and c.get("upper") is not None else def_hi
        g = float(c["initial"]) if isinstance(c, dict) and c.get("initial") is not None else float(guess_map.get(pname, 1.0))
        if not lo < hi or not math.isfinite(g):
            raise InvalidInputError(f"Check the start and bounds for {pname}.")
        if not lo <= g <= hi:
            if math.isfinite(lo) and math.isfinite(hi):
                g = lo / 2 + hi / 2
            else:
                g = max(lo, min(g, hi))
        x0.append(g)
        lb.append(lo)
        ub.append(hi)

    for p in free_shared:
        _append_param(p, global_guess)
    for s in series_list:
        local_guess = global_guess if guesses else model.initial_guess(s.x, s.y)
        for p in free_local:
            _append_param(p, local_guess)

    k_free = len(x0)
    total_n = int(all_x.size)
    if k_free == 0 or total_n <= k_free:
        raise InvalidInputError("Insufficient data points for global shared-parameter fit.")

    if include_series and shared_set.intersection(fixed):
        raise InvalidInputError("A fixed parameter cannot also be shared.")
    if not free_shared:
        raise InvalidInputError("Select a free parameter to share.")
    if any(s.x.size < len(free_local) for s in series_list):
        raise InvalidInputError("Each series needs at least as many observations as local parameters.")
    # Dense least_squares allocates a Jacobian and several factorizations.
    if total_n * k_free > 16_000_000:
        raise InvalidInputError("Global fit is too large. Reduce the number of series or fit replicate means.")
    w_list = [_weights_for(s.y, weighting) for s in series_list]

    def _unpack_all(theta: np.ndarray) -> list[dict[str, float]]:
        shared_vals = {p: float(theta[i]) for i, p in enumerate(free_shared)}
        out = []
        offset = len(free_shared)
        for s in series_list:
            pm = dict(fixed)
            if model.per_set:
                pm[model.per_set] = values[s.id]
            pm.update(shared_vals)
            for j, p in enumerate(free_local):
                pm[p] = float(theta[offset + j])
            offset += len(free_local)
            out.append(pm)
        return out

    def _residuals(theta: np.ndarray) -> np.ndarray:
        ctx.check_cancelled()
        pms = _unpack_all(theta)
        chunks = []
        for s, w, pm in zip(series_list, w_list, pms):
            pred = model.evaluate(s.x, pm)
            if not np.all(np.isfinite(pred)):
                chunks.append(np.full(s.x.size, 1e12, dtype=np.float64))
            else:
                chunks.append(w * (s.y - pred))
        return np.concatenate(chunks)

    size = float(np.linalg.norm(np.concatenate([w * s.y for s, w in zip(series_list, w_list)])))
    start, lower, upper = (np.asarray(v, dtype=np.float64) for v in (x0, lb, ub))
    starts = [start]
    for guess in (guesses or [])[1:]:
        order = free_shared + free_local * len(series_list)
        tried = [constraints.get(p, {}).get("initial") for p in order]
        other = [guess[p] if t is None else float(t) for p, t in zip(order, tried)]
        starts.append(np.clip(other, lower, upper))
    robust = is_robust(options)
    if robust:
        res = _solve_robust(_residuals, starts, lower, upper, max_nfev, size, ctx)
    else:
        res = None
        for first in starts:
            try:
                found = _solve(_residuals, first, lower, upper, max_nfev, size)
            except (ValueError, np.linalg.LinAlgError):
                if len(starts) == 1:
                    raise
                continue
            if res is None or found.cost < res.cost - 1e-10 * size * size:
                res = found
    if res is None or not res.success or not np.all(np.isfinite(res.x)):
        raise NumericalFailureError("Global shared-parameter fit failed to converge.")

    limits = None
    if include_series and wants_profile(options) and not res.at_limit and not _exact(res, size):
        ends = np.cumsum([s.x.size for s in series_list])
        spans = [slice(int(end) - s.x.size, int(end)) for s, end in zip(series_list, ends)]
        res, limits = profile_fit(
            _residuals, res, lambda theta: _solve(_residuals, theta, lower, upper, max_nfev, size),
            lower, upper, alpha, ctx.check_cancelled, starts=starts,
            rows=[slice(0, total_n)] * len(free_shared) + [span for span in spans for _ in free_local],
            progress=lambda part: ctx.report_progress(0.95 * part),
        )
        if limits is None and not res.at_limit:
            ctx.warn("unstableFit", "Several global fits are about equally good, so intervals are omitted.")
    no_interval = wants_profile(options) and limits is None and not _exact(res, size)

    sse = None if robust else float(np.sum(res.fun ** 2))
    df = total_n - k_free
    aicc = None if robust else compute_aicc(total_n, sse, k_free)
    param_maps = _unpack_all(res.x)
    if any(not np.all(np.isfinite(model.evaluate(s.x, pm))) for s, pm in zip(series_list, param_maps)):
        raise NumericalFailureError("Non-finite predictions in the global fit.")
    result = {
        "n": total_n,
        "k": k_free,
        "df": df,
        "sse": sse,
        "syx": math.sqrt(sse / df) if df > 0 and not robust else None,
        "aicc": aicc,
        "converged": bool(res.success),
        "perSeriesParams": {s.id: pm for s, pm in zip(series_list, param_maps)},
        "sharedParameters": free_shared,
        "rsdr": res.rsdr if robust else None,
    }
    # The comparison operation consumes only the pooled fit and parameter maps.
    if include_series:
        result["seriesFits"] = _global_series_fits(
            series_list, model, result, free_local, fixed, res, w_list, alpha, ctx, limits, no_interval
        )
    return result


def _global_series_fits(
    series_list, model, result, local, fixed, res, weights, alpha, ctx, limits=None, no_interval=False
):
    """Project one joint covariance matrix into the parameter rows for each series."""
    shared = result["sharedParameters"]
    df = result["df"]
    sv, vt, to_units = _scaled_svd(res)
    ambiguous = bool(sv[0] == 0 or sv[-1] < sv[0] * 1e-8)
    result["ambiguous"] = ambiguous
    boundary = res.at_limit
    rsdr = result["rsdr"]
    robust = rsdr is not None
    if ambiguous or boundary:
        ctx.warn("ambiguousFit" if ambiguous else "activeBound",
                 "The global fit is ill-conditioned or reached a parameter limit."
                 + ("" if robust else " Standard errors are omitted." if limits else " Intervals are omitted."))
    elif not robust:
        errors = result["syx"] * np.linalg.norm(vt / sv[:, None], axis=0) * to_units
        critical = float(sp_stats.t.ppf(1 - alpha / 2, df))
    if limits:
        _report_open(ctx, dict(zip(shared, limits)), "the shared parameters")
    fits = {}
    for i, (s, weight) in enumerate(zip(series_list, weights)):
        ctx.check_cancelled()
        params = result["perSeriesParams"][s.id]
        pred = model.evaluate(s.x, params)
        resid = s.y - pred
        raw_ss = float(resid @ resid)
        total_ss = float(np.sum((s.y - s.y.mean()) ** 2))
        rows = {}
        for name in model.param_names:
            value = params[name]
            se = lo = hi = side = None
            slot = None if name in fixed else (
                shared.index(name) if name in shared else len(shared) + i * len(local) + local.index(name)
            )
            if slot is not None and not ambiguous and not boundary and not robust:
                se = float(errors[slot])
                if not no_interval:
                    lo, hi = value - critical * se, value + critical * se
            if slot is not None and limits:
                lo, hi = limits[slot]
                side = open_side(limits[slot])
            rows[name] = dict(value=value, se=se, ciLower=lo, ciUpper=hi,
                              fixed=name in fixed, shared=name in shared,
                              **({"open": side} if limits else {}))
        if limits:
            _report_open(ctx, {n: limits[len(shared) + i * len(local) + j] for j, n in enumerate(local)}, s.title, s.id)
        fits[s.id] = dict(
            params=params, paramResults=rows, yPred=pred, residuals=resid,
            n=int(s.x.size), sse=None if robust else float(np.sum((weight * resid) ** 2)),
            rmse=math.sqrt(raw_ss / s.x.size),
            rSquared=1 - raw_ss / total_ss if total_ss and not robust else None,
            rsdr=None, influence=_influence(weight * resid, rsdr) if robust else None,
            runsTestP=runs_test_residuals(s.x, resid)[1],
            converged=True, ambiguous=ambiguous,
            # Degrees of freedom and model-selection statistics belong to the joint fit.
            k=None, df=None, syx=None, adjustedRSquared=None, aicc=None, lackOfFitP=None,
            freeNames=[p for p in model.param_names if p not in fixed], cov=None, tCrit=None, sigma=result["syx"],
        )
        if not robust and not ambiguous and not boundary:
            slots = [shared.index(p) if p in shared else len(shared) + i * len(local) + local.index(p)
                     for p in fits[s.id]["freeNames"]]
            half = (vt / sv[:, None])[:, slots] * to_units[slots]
            fits[s.id].update(cov=result["syx"] ** 2 * half.T @ half, tCrit=critical)
    return fits


def _status(info: dict[str, Any], ambiguous: bool) -> str:
    kind = "Fixed" if info["fixed"] else "Shared" if info.get("shared") else "Ambiguous" if ambiguous else "Fitted"
    return f"{kind}, {info['open']}" if info.get("open") else kind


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

    robust = is_robust(options)
    profiled = wants_profile(options)
    band = "none" if robust else str(options.get("band", "none"))
    if band not in ("none", "confidence", "prediction"):
        raise InvalidInputError("band must be 'none', 'confidence' or 'prediction'.")
    if band == "prediction" and str(options.get("weighting", "none")) != "none":
        raise InvalidInputError(
            "A prediction band needs an unweighted fit, because the scatter changes along a weighted one.", {"field": "band"}
        )
    shared = options.get("sharedParameters", [])
    if not isinstance(shared, list):
        raise InvalidInputError("sharedParameters must be a list.")
    if model.per_set:
        if len(active) < 2:
            raise InvalidInputError(f"{model.name} needs at least two data sets.")
        # One data set alone cannot tell the constant's effect from the other parameters.
        held = options.get("constraints") or {}
        shared = shared or [p for p in model.param_names if (held.get(p) or {}).get("fixed") is None]
    joint = None
    if shared:
        if len(active) < 2:
            raise InvalidInputError("Global fitting needs at least two populated Y series.")
        if len({s.title for s in active}) != len(active):
            raise InvalidInputError("Give each Y series a distinct title before fitting globally.")
        joint = fit_global_shared(active, model, shared, options, alpha, ctx, include_series=True)
        diag_rows.append([
            "Global fit", joint["n"], joint["df"], None, None, joint["sse"],
            joint["syx"], joint["aicc"], None, None, joint["converged"], joint["ambiguous"],
        ] + ([joint["rsdr"]] if robust else []))

    for idx, s in enumerate(active):
        ctx.check_cancelled()
        fit = joint["seriesFits"][s.id] if joint else fit_single_series(s, model, options, alpha, ctx)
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
                **({"objective": "robust", "rsdr": fit["rsdr"]} if robust else {}),
                **({"intervals": "profile"} if profiled else {}),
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
                    _status(pinfo, fit["ambiguous"]),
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
            + ([fit["rsdr"]] if robust else [])
        )

        # Build smooth curve points (log-spaced if strictly positive linear-X spans >2 decades)
        x_min, x_max = float(np.min(s.x)), float(np.max(s.x))
        if x_min > 0.0 and x_max / x_min > 100.0 and options.get("xScale", "linear") == "linear":
            x_grid = np.geomspace(x_min, x_max, curve_points)
        else:
            x_grid = np.linspace(x_min, x_max, curve_points)
        y_grid = model.evaluate(x_grid, fit["params"])
        half = None
        if band != "none":
            if fit["cov"] is None:
                ctx.warn("noBand", f"No band can be drawn for {s.title}, because this fit has no standard errors.", column=s.id)
            else:
                half = curve_bands(model, fit["params"], fit["freeNames"], fit["cov"], x_grid, fit["tCrit"],
                                   fit["sigma"], 1.0 if band == "prediction" else 0.0)
        for i, (xg, yg) in enumerate(zip(x_grid, y_grid)):
            row = [s.title, float(xg), sanitize_float(float(yg))]
            if band != "none":
                row += [None, None] if half is None else [sanitize_float(float(yg - half[i])), sanitize_float(float(yg + half[i]))]
            curve_rows.append(row)

        for i, (rid, xv, yv, yp, rv) in enumerate(zip(s.row_ids, s.x, s.y, fit["yPred"], fit["residuals"])):
            row = [s.title, rid, float(xv), float(yv), float(yp), float(rv)]
            residual_rows.append(row + ([float(fit["influence"][i])] if robust else []))

        ctx.report_progress((idx + 1) / len(active))

    diagnostics = {}
    if robust:
        ctx.warn(
            "robustFit",
            "Robust fits do not report standard errors, confidence intervals, R², sums of squares or AICc. "
            "Compare models with least squares.",
        )
    if joint:
        diagnostics = clean_scalars({
            key: joint[key] for key in ("n", "k", "df", "sse", "syx", "aicc", "converged", "ambiguous")
        })
        diagnostics["sharedEstimates"] = {
            name: joint["perSeriesParams"][active[0].id][name] for name in joint["sharedParameters"]
        }
        if robust:
            diagnostics.update(objective="robust", rsdr=joint["rsdr"])
    ci_pct = int(round(confidence * 100))
    summary_tbl = make_table(
        "nonlinear_params",
        ("Global fit" if joint else "Nonlinear regression") + f" · {model.name}" + (" · robust" if robust else " · profile likelihood intervals" if profiled else ""),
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
        ]
        + ([("rsdr", "Robust SD (RSDR)", "float64")] if robust else []),
        diag_rows,
    )
    curve_cols = [
        {"key": "series", "title": "Series", "type": "string"},
        {"key": "x", "title": "X", "type": "float64"},
        {"key": "yFit", "title": "Fitted Y", "type": "float64"},
    ]
    if band != "none":
        curve_cols += [
            {"key": "bandLower", "title": f"{ci_pct}% {band} band lower", "type": "float64"},
            {"key": "bandUpper", "title": f"{ci_pct}% {band} band upper", "type": "float64"},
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
        ]
        + ([("influence", "Influence", "float64")] if robust else []),
        residual_rows,
    )

    return [
        {"id": "summary", "title": "Best-fit parameters", "scalars": scalars, "tables": [summary_tbl]},
        {"id": "diagnostics", "title": "Goodness of fit & covariance", "scalars": diagnostics, "tables": [diag_tbl]},
        {"id": "curve", "title": "Fitted curve", "scalars": {}, "tables": [], "attachment": "curve_att"},
        {"id": "residuals", "title": "Residuals", "scalars": {}, "tables": [resid_tbl]},
    ]
