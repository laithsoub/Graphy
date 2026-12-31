"""Profile-likelihood confidence limits for least-squares curve fits.

One parameter is held at a trial value while all the others are fitted again. The interval
holds every value whose sum of squares stays below SSE * (1 + t² / df), the same F test that
compares a fit with and without the parameter fixed. Unlike value ± t * SE it can be lopsided,
does not depend on how the equation is written, and shows when the data set no limit at all.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Sequence

import numpy as np
from scipy import optimize, stats as sp_stats

_STEP = float(np.finfo(np.float64).eps ** 0.5)
_BAD = 1e11  # Residual functions return 1e12 where the curve is undefined.


class BetterFit(Exception):
    """Profiling reached a lower sum of squares than the fit it started from."""

    def __init__(self, theta: np.ndarray):
        super().__init__("a better fit exists")
        self.theta = theta


class Profiler:
    """Refits the other parameters around a finished least-squares fit.

    ``rows`` lists the residuals each parameter can move (all of them when omitted).
    Parameters that share no residuals are differentiated together, which keeps global
    fits with many curves affordable.
    """

    def __init__(
        self,
        residuals: Callable[[np.ndarray], np.ndarray],
        res: Any,
        lb: np.ndarray,
        ub: np.ndarray,
        check: Callable[[], None],
        rows: Sequence[slice] | None = None,
        starts: Sequence[np.ndarray] = (),
    ):
        self.residuals, self.lb, self.ub, self.check = residuals, lb, ub, check
        self.starts = [np.asarray(s, dtype=np.float64) for s in starts]
        self.best = np.asarray(res.x, dtype=np.float64)
        self.scale = np.asarray(res.scale, dtype=np.float64)
        base = residuals(self.best)
        self.n, self.k = base.size, self.best.size
        self.sse = float(base @ base)
        self.rows = list(rows) if rows else [slice(0, self.n)] * self.k
        # The smallest standard error a parameter could have: the others held still.
        norms = np.linalg.norm(res.jac / self.scale, axis=0)
        noise = math.sqrt(self.sse / max(1, self.n - self.k))
        with np.errstate(divide="ignore"):
            self.unit = np.where(norms > 0.0, noise / np.where(norms > 0.0, norms, 1.0), self.scale)
        self.unit = np.minimum(self.unit, 1e3 * np.maximum(np.abs(self.best), self.scale))
        self.groups = self._groups()

    def _groups(self) -> list[list[int]]:
        groups: list[list[int]] = []
        for i, span in enumerate(self.rows):
            for group in groups:
                if all(span.start >= self.rows[j].stop or span.stop <= self.rows[j].start for j in group):
                    group.append(i)
                    break
            else:
                groups.append([i])
        return groups

    def _jacobian(self, theta: np.ndarray, base: np.ndarray, held: int) -> np.ndarray:
        size = np.maximum(np.abs(theta), np.minimum(self.unit, self.scale))
        step = _STEP * size
        step = np.where(theta + step > self.ub, -step, step)
        out = np.zeros((self.n, self.k))
        for group in self.groups:
            moved = [i for i in group if i != held]
            if not moved:
                continue
            probe = theta.copy()
            probe[moved] += step[moved]
            real = probe - theta
            shifted = self.residuals(probe)
            if np.max(np.abs(shifted)) >= _BAD:
                probe[moved] = theta[moved] - step[moved]
                real = probe - theta
                shifted = self.residuals(probe)
            for i in moved:
                if real[i] != 0.0:
                    out[self.rows[i], i] = (shifted[self.rows[i]] - base[self.rows[i]]) / real[i]
        return out

    def refit(self, held: int, value: float, start: np.ndarray, excess: float) -> tuple[float, np.ndarray]:
        """Lowest sum of squares with one parameter held, by damped Gauss-Newton within bounds."""
        self.check()
        theta = np.clip(start, self.lb, self.ub)
        theta[held] = value
        r = self.residuals(theta)
        cost = float(r @ r)
        if self.k == 1 or np.max(np.abs(r)) >= _BAD:
            return cost, theta
        damping, small = 1e-6, 0
        for _ in range(100):
            jac = self._jacobian(theta, r, held)
            grad = jac.T @ r
            free = np.ones(self.k, dtype=bool)
            free[held] = False
            free &= ~((theta <= self.lb) & (grad > 0.0)) & ~((theta >= self.ub) & (grad < 0.0))
            norms = np.linalg.norm(jac, axis=0)
            free &= norms > 0.0
            if not np.any(free):
                break
            unit_jac = jac[:, free] / norms[free]
            normal = unit_jac.T @ unit_jac
            slope = grad[free] / norms[free]
            gained = None
            while damping <= 1e12:
                try:
                    move = np.linalg.solve(normal + damping * np.eye(slope.size), -slope)
                except np.linalg.LinAlgError:
                    damping = max(damping, 1e-10) * 10.0
                    continue
                trial = theta.copy()
                trial[free] += move / norms[free]
                trial = np.clip(trial, self.lb, self.ub)
                tr = self.residuals(trial)
                tc = float(tr @ tr)
                if tc < cost:
                    gained, theta, r, cost = cost - tc, trial, tr, tc
                    damping = max(damping * 0.1, 1e-12)
                    break
                damping *= 10.0
            if gained is None:
                break
            # Three gains in a row too small to move the limit.
            small = small + 1 if gained <= 1e-7 * excess else 0
            if small >= 3:
                break
        return cost, theta

    def _second_opinion(self, held: int, value: float) -> tuple[float, np.ndarray]:
        """The same refit by SciPy's trust-region method, which takes different steps."""
        keep = np.arange(self.k) != held
        theta = np.clip(self.best, self.lb, self.ub)
        theta[held] = value
        if self.k == 1:
            return math.inf, theta
        unit = np.maximum(np.abs(theta), np.minimum(self.unit, self.scale))[keep]

        def fun(u: np.ndarray) -> np.ndarray:
            full = theta.copy()
            full[keep] = np.clip(u * unit, self.lb[keep], self.ub[keep])
            return self.residuals(full) / norm

        norm = math.sqrt(self.sse) or 1.0
        try:
            res = optimize.least_squares(
                fun, theta[keep] / unit, bounds=(self.lb[keep] / unit, self.ub[keep] / unit),
                x_scale="jac", max_nfev=100, ftol=1e-9, xtol=1e-9, gtol=1e-9,
            )
        except (ValueError, np.linalg.LinAlgError):
            return math.inf, theta
        theta[keep] = np.clip(res.x * unit, self.lb[keep], self.ub[keep])
        return 2.0 * float(res.cost) * norm * norm, theta

    def _starts(self, held: int, value: float, known: list) -> list[np.ndarray]:
        """Where to begin a refit: the nearest solution, and the path of the last two carried on.

        Parameters that trade off against each other often grow by a constant factor, so the
        path is continued both by adding and by multiplying.
        """
        near = sorted(known, key=lambda k: abs(k[0] - value))[:2]
        starts = [near[0][2]]
        if len(near) == 2 and near[0][0] != near[1][0]:
            (a, _, one), (b, _, two) = near
            part = min(max((value - a) / (a - b), -1.0), 8.0)
            starts.append(one + part * (one - two))
            with np.errstate(all="ignore"):
                grown = one * np.abs(one / two) ** part
            usable = (one * two > 0.0) & np.isfinite(grown)
            starts.append(np.where(usable, grown, one + part * (one - two)))
        return starts

    def _begin(self, held: int, value: float, starts: list[np.ndarray]) -> np.ndarray:
        def cost(theta: np.ndarray) -> float:
            theta = np.clip(theta, self.lb, self.ub)
            theta[held] = value
            r = self.residuals(theta)
            return float(r @ r)

        return min(starts, key=cost) if len(starts) > 1 else starts[0]

    def limit(self, held: int, direction: int, excess: float, width: float) -> float | None:
        """Where the sum of squares first rises by ``excess``, or None if it never does."""
        best = float(self.best[held])
        edge = float(self.lb[held] if direction < 0 else self.ub[held])
        known: list[tuple[float, float, np.ndarray]] = [(best, 0.0, self.best)]

        def rise(value: float) -> float:
            cost, theta = self.refit(held, value, self._begin(held, value, self._starts(held, value, known)), excess)
            if cost < self.sse - 1e-3 * excess and cost < self.sse * (1.0 - 1e-6):
                raise BetterFit(theta)
            known.append((value, cost - self.sse, theta))
            return cost - self.sse

        far = 1e9 * max(abs(best), self.scale[held], width)
        usual = max([abs(float(s[held])) for s in self.starts] or [abs(best)])
        inside, step, gains, last = best, width, [], 0.0
        for attempt in range(4):
            outside = None
            for _ in range(200):
                value = inside + direction * step
                # Coming down from a runaway estimate, halve it instead of leaping past the answer.
                if inside * direction < 0.0 and abs(inside) > 2.0 * usual and abs(value - inside) > 0.5 * abs(inside):
                    value = 0.5 * inside
                # Approach a bound, or a place where the curve is undefined, without touching it.
                if math.isfinite(edge) and abs(value - inside) > 0.5 * abs(edge - inside):
                    value = inside + 0.5 * (edge - inside)
                at_edge = math.isfinite(edge) and abs(value - edge) <= 1e-9 * abs(edge - best)
                if value == inside or at_edge or abs(value - best) > far:
                    return None
                d = rise(value)
                if d >= _BAD:
                    known.pop()
                    edge = value
                    continue
                if d >= excess:
                    outside = value
                    break
                # Gains that shrink towards nothing mean the curve has stopped responding.
                gains.append(d - last)
                last, inside, step = d, value, step * 1.6
                tail = gains[-4:]
                if len(tail) == 4 and tail[0] > tail[1] > tail[2] > tail[3] and 20.0 * tail[3] < 1e-2 * (excess - d):
                    return None
            if outside is None:
                return None
            goal = math.sqrt(excess)
            seen = {v: math.sqrt(max(0.0, d)) - goal for v, d, _ in known}

            def gap(v: float) -> float:
                if v not in seen:
                    seen[v] = math.sqrt(max(0.0, rise(v))) - goal
                return seen[v]

            found = float(optimize.brentq(gap, inside, outside, xtol=1e-7 * abs(outside - best), rtol=1e-14, maxiter=60))
            # Following one path can end in the wrong valley, so look for a lower one from elsewhere.
            others = [self.refit(held, found, start, excess) for start in [self.best, *self.starts]]
            cost, theta = min([*others, self._second_opinion(held, found)], key=lambda o: o[0])
            if cost - self.sse >= (1.0 - 1e-3) * excess:
                return found
            known = [(best, 0.0, self.best), (found, cost - self.sse, theta)]
            inside, step, gains, last = found, max(0.1 * abs(found - best), width), [], cost - self.sse
        return found

    def interval(self, held: int, alpha: float, df: int) -> tuple[float | None, float | None]:
        with np.errstate(all="ignore"):
            return self._interval(held, alpha, df)

    def _interval(self, held: int, alpha: float, df: int) -> tuple[float | None, float | None]:
        t = float(sp_stats.t.ppf(1.0 - alpha / 2.0, df))
        excess = self.sse / df * t * t
        width = 0.5 * t * float(self.unit[held])
        return self.limit(held, -1, excess, width), self.limit(held, 1, excess, width)


Limits = list[tuple[float | None, float | None]]


def profile_fit(
    residuals: Callable[[np.ndarray], np.ndarray],
    res: Any,
    solve: Callable[[np.ndarray], Any],
    lb: np.ndarray,
    ub: np.ndarray,
    alpha: float,
    check: Callable[[], None],
    *,
    rows: Sequence[slice] | None = None,
    starts: Sequence[np.ndarray] = (),
    progress: Callable[[float], None] = lambda _: None,
) -> tuple[Any, Limits | None]:
    """The fit and the limits of each parameter, or None when no stable fit was found.

    When profiling finds a better curve than the fit it was given, that curve replaces it.
    """
    for _ in range(5):
        profiler = Profiler(residuals, res, lb, ub, check, rows, starts)
        limits: Limits = []
        try:
            for i in range(profiler.k):
                limits.append(profiler.interval(i, alpha, profiler.n - profiler.k))
                progress((i + 1) / profiler.k)
            return res, limits
        except BetterFit as better:
            res = solve(better.theta)
            if res.at_limit:
                return res, None
    return res, None


def open_side(limits: tuple[float | None, float | None]) -> str | None:
    """Words for a limit the data do not set."""
    low, high = limits
    if low is None and high is None:
        return "no limits"
    return "no lower limit" if low is None else "no upper limit" if high is None else None
