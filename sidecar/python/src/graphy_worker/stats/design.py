"""Experimental design and ordered survival comparisons."""

import math
from itertools import combinations
import numpy as np
from scipy import stats
from .common import sample
from .explore import S, I, F, require, integer, output


def number(opts, key, default):
    x = opts.get(key, default)
    require(
        type(x) in (float, int) and math.isfinite(x),
        f"Enter a finite number for {key}.",
    )
    return x


def power(inputs, opts, ctx):
    sample(inputs, "column.v1")
    d = number(opts, "effect", 0.5)
    alpha = number(opts, "alpha", 0.05)
    target = number(opts, "power", 0.8)
    n = integer(opts, "n", 30, 2, 1000000)
    require(
        0 < d <= 20 and 0.0001 <= alpha <= 0.2 and alpha < target < 1,
        "Use positive standardized effect ≤20, alpha 0.0001–0.2 and target power between alpha and 1.",
    )
    design = opts.get("design", "independent")
    require(
        design in ("independent", "paired"),
        "Choose independent or paired measurements.",
    )
    m = 2 if design == "independent" else 1

    def achieved(size):
        df = m * (size - 1)
        cutoff = stats.t.isf(alpha / 2, df)
        nc = d * math.sqrt(size / m)
        # Squared noncentral t avoids cancellation in the tiny opposite tail.
        value = stats.ncf.sf(cutoff**2, 1, df, nc**2)
        require(np.isfinite(value), "Power calculation did not converge. Check inputs.")
        return float(np.clip(value, 0, 1))

    require(achieved(1000000) >= target, "Required size exceeds one million.")
    lo, hi = 2, 1000000
    while lo < hi:
        ctx.check_cancelled()
        mid = (lo + hi) // 2
        if achieved(mid) >= target:
            hi = mid
        else:
            lo = mid + 1
    current = float(achieved(n))
    return [
        output(
            ctx,
            "power",
            "Two-sided t test power",
            [
                ("n", "Planned N", I),
                ("power", "Planned power", F),
                ("required", "Required N", I),
                ("achieved", "Power at required N", F),
                ("effect", "Standardized effect", F),
                ("alpha", "α", F),
            ],
            [[n, current, lo, achieved(lo), d, alpha]],
            required=lo,
            power=current,
        )
    ]


def simulate(inputs, opts, ctx):
    sample(inputs, "contingency.v1")
    rng = np.random.default_rng(integer(opts, "seed", 42, 0, 2147483647))
    n1 = integer(opts, "nA", 50, 1, 1000000)
    n2 = integer(opts, "nB", 50, 1, 1000000)
    a = number(opts, "probA", 0.3)
    b = number(opts, "probB", 0.5)
    require(
        0 <= a <= 1 and 0 <= b <= 1, "Event probabilities must be between zero and one."
    )
    x = int(rng.binomial(n1, a))
    y = int(rng.binomial(n2, b))
    return [
        output(
            ctx,
            "simulated",
            "Simulated 2 × 2 table",
            [
                ("group", "Group", S),
                ("events", "Events", I),
                ("other", "No event", I),
                ("risk", "Proportion", F),
            ],
            [["A", x, n1 - x, x / n1], ["B", y, n2 - y, y / n2]],
            eventsA=x,
            eventsB=y,
        )
    ]


def monte_carlo(inputs, opts, ctx):
    sample(inputs, "column.v1")
    rng = np.random.default_rng(integer(opts, "seed", 42, 0, 2147483647))
    reps = integer(opts, "iterations", 1000, 100, 100000)
    n = integer(opts, "n", 30, 2, 1000000)
    alpha = number(opts, "alpha", 0.05)
    d = number(opts, "effect", 0.5)
    require(
        0.0001 <= alpha <= 0.2 and abs(d) <= 20,
        "Use alpha 0.0001–0.2 and a standardized effect between −20 and 20.",
    )
    # Exact sufficient statistics of two independent normal samples with unit SD.
    df = 2 * n - 2
    delta = rng.normal(d, math.sqrt(2 / n), reps)
    pooled = np.sqrt(rng.chisquare(df, reps) / df)
    p = 2 * stats.t.sf(np.abs(delta) / (pooled * math.sqrt(2 / n)), df)
    rate = float((p <= alpha).mean())
    se = math.sqrt(rate * (1 - rate) / reps)
    return [
        output(
            ctx,
            "simulation",
            "Monte Carlo summary",
            [
                ("runs", "Runs", I),
                ("n", "N per group", I),
                ("rate", "Rejection rate", F),
                ("se", "Monte Carlo SE", F),
                ("mean", "Mean difference", F),
            ],
            [[reps, n, rate, se, delta.mean()]],
            rate=rate,
            se=se,
        ),
        output(
            ctx,
            "runs",
            "Simulation runs",
            [
                ("run", "Run", I),
                ("difference", "B − A", F),
                ("sd", "Pooled SD", F),
                ("p", "Two-sided P", F),
            ],
            [[i + 1, x, y, z] for i, (x, y, z) in enumerate(zip(delta, pooled, p))],
        ),
    ]


def factorial(inputs, opts, ctx):
    desc, t = sample(inputs, "variables.v1")
    variables = desc["variables"]
    indices = {v["id"]: i for i, v in enumerate(variables)}
    response = opts.get("response")
    factors = opts.get("columns")
    require(
        isinstance(response, str)
        and response in indices
        and variables[indices[response]]["role"] == "continuous",
        "Choose a continuous response.",
    )
    require(
        isinstance(factors, list)
        and 2 <= len(factors) <= 6
        and all(
            isinstance(k, str)
            and k in indices
            and variables[indices[k]]["role"] == "categorical"
            for k in factors
        )
        and len(set(factors)) == len(factors),
        "Choose two to six distinct categorical factors.",
    )
    require(t.num_rows <= 100000, "Use at most 100,000 rows.")
    keep = np.ones(t.num_rows, dtype=bool)
    values = []
    for key in [response, *factors]:
        i = indices[key]
        col = t[f"v{i}"].to_numpy()
        keep &= ~t[f"excluded{i}"].to_numpy() & ~t[f"v{i}"].is_null().to_numpy()
        if key != response:
            keep &= col != ""
        values.append(col)
    y = values[0][keep]
    n = len(y)
    require(n > 0 and np.all(np.isfinite(y)), "Include finite complete cases.")
    codes = []
    width = 1
    for v in values[1:]:
        levels, ids = np.unique(v[keep], return_inverse=True)
        width *= len(levels)
        require(
            len(levels) > 1 and width <= 128 and width * n <= 3000000,
            "Each factor needs at least two levels. Use up to 128 cells and three million design entries.",
        )
        # Sum-to-zero contrasts make main effects unweighted marginal contrasts.
        codes.append(
            np.vstack([np.eye(len(levels) - 1), -np.ones(len(levels) - 1)])[ids]
        )
    require(n > width, "Provide replication for error degrees of freedom.")
    terms = []
    blocks = [np.ones((n, 1))]
    start = 1
    for degree in range(1, len(factors) + 1):
        for subset in combinations(range(len(factors)), degree):
            block = np.ones((n, 1))
            for i in subset:
                block = (block[:, :, None] * codes[i][:, None, :]).reshape(n, -1)
            blocks.append(block)
            title = " × ".join(variables[indices[factors[i]]]["title"] for i in subset)
            terms.append((title, slice(start, start + block.shape[1])))
            start += block.shape[1]
    ctx.check_cancelled()
    x = np.column_stack(blocks)
    q, r = np.linalg.qr(x, mode="reduced")
    require(
        np.linalg.matrix_rank(r) == width,
        "Every combination of factor levels needs observations.",
    )
    inv = np.linalg.inv(r)
    cov = inv @ inv.T
    beta = inv @ (q.T @ y)
    res = y - x @ beta
    sse = float(res @ res)
    df = n - width
    require(sse > 1e-25 * float(y @ y), "No measurable within-cell variance.")
    rows = []
    for title, sl in terms:
        ctx.check_cancelled()
        d = sl.stop - sl.start
        ss = float(beta[sl] @ np.linalg.solve(cov[sl, sl], beta[sl]))
        f = (ss / d) / (sse / df)
        rows.append([title, ss, d, ss / d, f, stats.f.sf(f, d, df), ss / (ss + sse)])
    rows.append(["Residual", sse, df, sse / df, None, None, None])
    return [
        output(
            ctx,
            "factorial",
            "Type III factorial ANOVA",
            [
                ("term", "Source", S),
                ("ss", "SS", F),
                ("df", "df", I),
                ("ms", "MS", F),
                ("f", "F", F),
                ("p", "P value", F),
                ("eta", "Partial η²", F),
            ],
            rows,
            n=n,
            omitted=t.num_rows - n,
            dfError=df,
        )
    ]


def survival_comparison(inputs, opts, ctx):
    desc, t = sample(inputs, "survival.v1")
    groups = desc["series"]
    k = len(groups)
    require(
        2 <= k <= 64 and t.num_rows * k <= 1000000,
        "Use 2–64 groups and up to one million status cells.",
    )
    times = t["x"].to_numpy()
    valid = ~t["xExcluded"].to_numpy()
    samples = []
    for i, g in enumerate(groups):
        y = t[f"y{i}_r0"].to_numpy()
        mask = valid & ~np.isnan(y) & ~t[f"y{i}_r0_excluded"].to_numpy()
        x = times[mask]
        event = y[mask]
        require(
            len(x)
            and np.all(np.isfinite(x) & (x >= 0))
            and np.all((event == 0) | (event == 1)),
            "Use populated groups with nonnegative elapsed times and status 0 or 1.",
        )
        samples.append((np.sort(x), np.sort(x[event == 1])))
    grid = np.unique(np.concatenate([x for x, _ in samples]))
    require(len(grid) * k <= 200000, "Use fewer groups or distinct time points.")
    risk = []
    events = []
    for x, e in samples:
        ctx.check_cancelled()
        risk.append(len(x) - np.searchsorted(x, grid))
        events.append(np.searchsorted(e, grid, side="right") - np.searchsorted(e, grid))
    risk = np.array(risk, dtype=float)
    events = np.array(events)
    total = risk.sum(axis=0)
    deaths = events.sum(axis=0)
    expected = risk / total * deaths
    scores = np.arange(k, dtype=float)
    u = float(scores @ (events - expected).sum(axis=1))
    mean = scores @ risk / total
    v = float(
        np.sum(
            (risk / total * (scores[:, None] - mean) ** 2).sum(axis=0)
            * deaths
            * (total - deaths)
            / np.maximum(1, total - 1)
        )
    )
    require(v > 0, "There are no comparable event times.")
    p = float(stats.chi2.sf(u * u / v, 1))
    rows = [["Log-rank trend", u * u / v, None, None, None, p]]
    if k == 2:
        observed = events.sum(axis=1)
        exp = expected.sum(axis=1)
        log_mh = float((observed[0] - exp[0]) / v)

        def hr(name, log_ratio, se):
            estimates = np.exp(
                [
                    log_ratio,
                    log_ratio - 1.95996398454 * se,
                    log_ratio + 1.95996398454 * se,
                ]
            )
            require(
                np.isfinite(estimates).all() and estimates.min() > 0,
                "The hazard ratio is outside the numerical range.",
            )
            rows.append([name, None, *estimates, None])

        hr("Mantel–Haenszel A/B", log_mh, 1 / math.sqrt(v))
        if min(observed) > 0:
            hr(
                "Log-rank A/B",
                math.log((observed[0] / exp[0]) / (observed[1] / exp[1])),
                math.sqrt(1 / exp[0] + 1 / exp[1]),
            )
        else:
            ctx.warn(
                "zeroEvents",
                "Log-rank hazard ratio omitted because a group had no events.",
            )
    at_risk = [
        [time, g["title"], risk[i, j], events[i, j]]
        for j, time in enumerate(grid)
        for i, g in enumerate(groups)
    ]
    return [
        output(
            ctx,
            "trend",
            "Survival trend and hazard ratios",
            [
                ("method", "Method", S),
                ("chi2", "χ² (1 df)", F),
                ("ratio", "Hazard ratio", F),
                ("low", "Lower 95%", F),
                ("high", "Upper 95%", F),
                ("p", "P value", F),
            ],
            rows,
            p=p,
        ),
        output(
            ctx,
            "risk",
            "Number at risk",
            [
                ("time", "Time", F),
                ("group", "Group", S),
                ("risk", "At risk", I),
                ("events", "Events", I),
            ],
            at_risk,
        ),
    ]
