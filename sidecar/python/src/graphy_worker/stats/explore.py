"""Exploration, paired comparisons and clustering on typed worker attachments."""

from __future__ import annotations

import numpy as np
from scipy import stats
from scipy.cluster.hierarchy import linkage, cut_tree, leaves_list
from scipy.spatial.distance import cdist

from ..errors import InvalidInputError
from . import multiple
from .common import sample, extract_column_table, detail_tab
from .linear_regression import extract_xy_table
from .variables import _cases

F, I, S, B = "float64", "int64", "string", "boolean"


def require(ok, message):
    if not ok:
        raise InvalidInputError(message)


def integer(opts, key, default, lo, hi):
    value = opts.get(key, default)
    require(
        type(value) is int and lo <= value <= hi,
        f"{key} must be an integer from {lo} to {hi}.",
    )
    return value


def output(ctx, key, title, fields, rows, **scalars):
    ctx.check_cancelled()
    require(
        len(rows) <= 200000, "Result exceeds 200,000 rows. Select a smaller sample."
    )
    require(
        all(
            v is None or np.isfinite(v)
            for row in rows
            for v, (_, _, kind) in zip(row, fields)
            if kind == F
        ),
        "Non-finite result. Check the scale of the input values.",
    )
    return detail_tab(ctx, key, title, fields, rows, scalars)


def columns(inputs):
    desc, t = sample(inputs, "column.v1")
    require(
        t.num_rows * len(desc["columns"]) <= 2000000,
        "Choose a smaller table for exploration.",
    )
    _, cols = extract_column_table(desc, t)
    require(any(c.values.size for c in cols), "No included measurements.")
    return cols


def two_columns(inputs, opts, paired=True):
    cols = {c.id: c for c in columns(inputs)}
    keys = opts.get("columns", list(cols)[:2])
    require(
        isinstance(keys, list)
        and len(keys) == 2
        and all(isinstance(k, str) and k in cols for k in keys)
        and keys[0] != keys[1],
        "Choose two distinct columns.",
    )
    a, b = [cols[k] for k in keys]
    if not paired:
        require(
            min(len(a.values), len(b.values)) >= 2,
            "Include two or more observations in each sample.",
        )
        return a.values, b.values, []
    right = dict(zip(b.included_row_ids, b.values))
    matched = [
        (r, y, right[r]) for r, y in zip(a.included_row_ids, a.values) if r in right
    ]
    require(len(matched) >= 2, "Include at least two complete paired rows.")
    ids, x, y = zip(*matched)
    return np.array(x), np.array(y), ids


def frequency(inputs, opts, ctx):
    cols = columns(inputs)
    bins = integer(opts, "bins", 10, 1, 500)
    require(bins * len(cols) <= 200000, "Choose fewer bins or columns.")
    edges = np.histogram_bin_edges(np.concatenate([c.values for c in cols]), bins=bins)
    require(np.all(np.diff(edges) > 0), "Rescale the sample or use fewer bins.")
    rows = []
    for c in cols:
        ctx.check_cancelled()
        if not len(c.values):
            continue
        counts = np.histogram(c.values, bins=edges)[0]
        rows.extend(
            [
                c.id,
                c.title,
                edges[i],
                edges[i + 1],
                int(counts[i]),
                100 * counts[i] / len(c.values),
                100 * n / len(c.values),
            ]
            for i, n in enumerate(counts.cumsum())
        )
    return [
        output(
            ctx,
            "frequency",
            "Frequency distribution",
            [
                ("id", "Column ID", S),
                ("series", "Sample", S),
                ("low", "Lower", F),
                ("high", "Upper", F),
                ("count", "Count", I),
                ("percent", "Percent", F),
                ("cumulative", "Cumulative %", F),
            ],
            rows,
            bins=bins,
            n=sum(len(c.values) for c in cols),
        )
    ]


def qq(inputs, opts, ctx):
    rows = []
    for c in columns(inputs):
        ctx.check_cancelled()
        n = len(c.values)
        if not n:
            continue
        require(
            n >= 3 and n + len(rows) <= 200000,
            "Q–Q plots require at least three observations per sample and at most 200,000 total.",
        )
        z = stats.norm.ppf((np.arange(n) + 0.5) / n)
        expected = c.values.mean() + c.values.std(ddof=1) * z
        rows.extend(
            [c.id, c.title, a, b, d] for a, b, d in zip(z, np.sort(c.values), expected)
        )
    return [
        output(
            ctx,
            "quantiles",
            "Normal Q–Q plot",
            [
                ("id", "Column ID", S),
                ("series", "Sample", S),
                ("z", "Normal quantile", F),
                ("value", "Observed", F),
                ("expected", "Fitted normal", F),
            ],
            rows,
            n=len(rows),
        )
    ]


def goodness(inputs, opts, ctx):
    observed, expected, ids = two_columns(inputs, opts)
    require(
        np.all(observed >= 0)
        and np.all(observed == np.floor(observed))
        and np.all(expected > 0),
        "Use nonnegative observed integer counts and positive expected counts.",
    )
    require(
        observed.sum() > 0
        and np.isclose(observed.sum(), expected.sum(), rtol=1e-10, atol=0),
        "Observed and expected totals must agree on complete rows.",
    )
    if np.any(expected < 5):
        ctx.warn(
            "sparse",
            "Some expected counts are below five. The chi-square approximation can be unreliable.",
        )
    terms = (observed - expected) ** 2 / expected
    chi = float(terms.sum())
    df = len(ids) - 1
    p = float(stats.chi2.sf(chi, df))
    return [
        output(
            ctx,
            "fit",
            "Pearson goodness of fit",
            [("chi2", "χ²", F), ("df", "df", I), ("p", "P value", F)],
            [[chi, df, p]],
            chi2=chi,
            df=df,
            p=p,
        ),
        output(
            ctx,
            "contributions",
            "Category contributions",
            [
                ("id", "Row ID", S),
                ("observed", "Observed", F),
                ("expected", "Expected", F),
                ("term", "Contribution", F),
            ],
            list(zip(ids, observed, expected, terms)),
        ),
    ]


def adjust(p, method, rate=0.05):
    """Adjusted P values, or q values for the FDR methods."""
    p = np.asarray(p, dtype=float)
    m = len(p)
    if method == "none":
        return p.copy()
    if method == "bonferroni":
        return np.minimum(1, p * m)
    if method == "sidak":
        return -np.expm1(m * np.log1p(-np.minimum(p, 1 - 1e-16)))
    if method == "holm":
        order = np.argsort(p, kind="stable")
        stepped = np.minimum(1, np.maximum.accumulate(p[order] * np.arange(m, 0, -1)))
        out = np.empty(m)
        out[order] = stepped
        return out
    if method == "holmSidak":
        return np.array(multiple.step_down_sidak(p.tolist()))
    if method in ("bh", "by", "bky"):
        return np.array(multiple.fdr(p.tolist(), method, rate))
    require(False, "Choose a valid correction for multiple tests.")


def stack(inputs, opts, ctx):
    alpha = opts.get("alpha", 0.05)
    require(
        type(alpha) in (float, int) and 0 < alpha < 1,
        "Threshold must be between zero and one.",
    )
    cols = columns(inputs)
    p = np.concatenate([c.values for c in cols])
    require(
        len(p) <= 200000 and np.all((0 <= p) & (p <= 1)),
        "Include up to 200,000 P values between zero and one.",
    )
    q = adjust(p, opts.get("correction", "bh"))
    labels = [(c.title, r) for c in cols for r in c.included_row_ids]
    rows = [
        [title, r, x, y, bool(y <= alpha)] for (title, r), x, y in zip(labels, p, q)
    ]
    return [
        output(
            ctx,
            "adjusted",
            "Adjusted P values",
            [
                ("series", "Sample", S),
                ("id", "Row ID", S),
                ("p", "Raw P", F),
                ("adjusted", "Adjusted P", F),
                ("reject", "Reject", B),
            ],
            rows,
            n=len(rows),
            rejected=int((q <= alpha).sum()),
        )
    ]


def calculus(inputs, opts, ctx):
    series = extract_xy_table(*sample(inputs, "xy.v1"), replicates_mode="means")
    window = integer(opts, "window", 3, 1, 101)
    require(window % 2 == 1, "Choose an odd smoothing window.")
    rows = []
    for c in series:
        ctx.check_cancelled()
        if not c.x.size:
            continue
        order = np.argsort(c.x)
        x, y = c.x[order], c.y[order]
        require(
            len(x) >= 2 and np.all(np.diff(x) > 0),
            "Each populated series needs at least two distinct X values. Use replicate subcolumns for repeated X.",
        )
        require(len(rows) + len(x) <= 200000, "Use at most 200,000 XY pairs.")
        i = np.arange(len(y))
        lo = np.maximum(0, i - window // 2)
        hi = np.minimum(len(y), i + window // 2 + 1)
        prefix = np.r_[0.0, y.cumsum()]
        smooth = (prefix[hi] - prefix[lo]) / (hi - lo)
        grad = np.gradient(y, x, edge_order=2 if len(x) > 2 else 1)
        area = np.r_[0.0, np.cumsum(np.diff(x) * (y[:-1] + y[1:]) / 2)]
        rows.extend(
            [c.id, c.title, c.row_ids[j], a, b, d, e, f]
            for j, a, b, d, e, f in zip(order, x, y, smooth, grad, area)
        )
    require(rows, "Include XY observations.")
    return [
        output(
            ctx,
            "calculus",
            "Smooth, differentiate and integrate",
            [
                ("id", "Series ID", S),
                ("series", "Series", S),
                ("row", "Row ID", S),
                ("x", "X", F),
                ("y", "Mean Y", F),
                ("smooth", "Moving mean", F),
                ("derivative", "dY/dX", F),
                ("area", "Cumulative integral", F),
            ],
            rows,
            window=window,
        )
    ]


def matrix(inputs, opts, ctx):
    cases = _cases(inputs, opts, ctx)
    x = np.column_stack(cases.values)
    standardize = opts.get("standardize", True)
    require(isinstance(standardize, bool), "Standardize must be true or false.")
    if standardize:
        x = (x - x.mean(axis=0)) / x.std(axis=0, ddof=1)
    require(
        np.all(np.isfinite(x)) and np.max(np.abs(x)) < 1e140, "Rescale extreme values."
    )
    return cases, x


def parallel(inputs, opts, ctx):
    cases, x = matrix(inputs, opts, ctx)
    iterations = integer(opts, "iterations", 100, 20, 1000)
    seed = integer(opts, "seed", 42, 0, 2147483647)
    n, p = x.shape
    require(
        n * p * p * iterations <= 500000000,
        "Use fewer permutations, variables or observations.",
    )
    x = x - x.mean(axis=0)
    rng = np.random.default_rng(seed)

    def eigen(a):
        return np.linalg.eigvalsh(a.T @ a / (n - 1))[::-1][: min(n - 1, p)]

    observed = eigen(x)
    null = []
    for i in range(iterations):
        ctx.check_cancelled()
        null.append(eigen(rng.permuted(x, axis=0)))
        if i % 10 == 0:
            ctx.report_progress(0.2 + 0.75 * (i + 1) / iterations)
    threshold = np.percentile(null, 95, axis=0)
    keep = np.logical_and.accumulate(observed > threshold)
    rows = [
        [i + 1, v, m, t, bool(k)]
        for i, (v, m, t, k) in enumerate(
            zip(observed, np.mean(null, axis=0), threshold, keep)
        )
    ]
    return [
        output(
            ctx,
            "parallel",
            "Parallel analysis",
            [
                ("pc", "Component", I),
                ("eigenvalue", "Eigenvalue", F),
                ("mean", "Null mean", F),
                ("threshold", "Null 95th percentile", F),
                ("retain", "Retain", B),
            ],
            rows,
            retained=int(keep.sum()),
            seed=seed,
            iterations=iterations,
            **cases.counts,
        )
    ]


def clustering(inputs, opts, ctx, hierarchical=False):
    cases, x = matrix(inputs, opts, ctx)
    n, p = x.shape
    k = integer(opts, "clusters", 2, 2, min(50, n - 1))
    require(
        n <= (3000 if hierarchical else 100000),
        "Too many complete cases for clustering.",
    )
    require(
        len(np.unique(x, axis=0)) >= k, "Choose no more clusters than distinct cases."
    )
    if hierarchical:
        method = opts.get("linkage", "ward")
        require(
            method in ("ward", "average", "complete", "single"),
            "Choose Ward, average, complete or single linkage.",
        )
        z = linkage(x, method=method, metric="euclidean")
        ctx.check_cancelled()
        labels = cut_tree(z, n_clusters=[k]).ravel()
        order = leaves_list(z)
        merges = [
            [n + i + 1, int(a) + 1, int(b) + 1, d, int(size)]
            for i, (a, b, d, size) in enumerate(z)
        ]
        extra = output(
            ctx,
            "merges",
            "Linkage tree",
            [
                ("node", "Node", I),
                ("left", "Left", I),
                ("right", "Right", I),
                ("distance", "Distance", F),
                ("size", "Cases", I),
            ],
            merges,
        )
    else:
        seed = integer(opts, "seed", 42, 0, 2147483647)
        starts = integer(opts, "starts", 10, 1, 50)
        require(
            n <= 100000 and n * k * p * starts <= 30000000,
            "Reduce cases, starts, variables or clusters.",
        )
        rng = np.random.default_rng(seed)
        best = np.inf
        labels = None
        for run in range(starts):
            ctx.check_cancelled()
            centers = [x[rng.integers(n)]]
            distances = np.full(n, np.inf)
            for _ in range(1, k):
                distances = np.minimum(
                    distances, cdist(x, centers[-1:], "sqeuclidean")[:, 0]
                )
                require(distances.sum() > 0, "Rescale very small distances.")
                centers.append(x[rng.choice(n, p=distances / distances.sum())])
            previous = None
            for _ in range(100):
                ctx.check_cancelled()
                dist = cdist(x, centers, "sqeuclidean")
                trial = dist.argmin(axis=1)
                if np.array_equal(previous, trial):
                    loss = dist.min(axis=1).sum()
                    if loss < best:
                        best, labels = loss, trial
                    break
                if len(np.unique(trial)) != k:
                    break
                previous = trial
                centers = [x[trial == j].mean(axis=0) for j in range(k)]
            ctx.report_progress(0.2 + 0.75 * (run + 1) / starts)
        require(
            labels is not None,
            "No start converged with nonempty clusters. Reduce the cluster count.",
        )
        order = np.argsort(labels, kind="stable")
        raw = np.column_stack(cases.values)
        centers = [
            [j + 1, int((labels == j).sum()), *raw[labels == j].mean(axis=0)]
            for j in range(k)
        ]
        extra = output(
            ctx,
            "centers",
            "Centers in original units",
            [("cluster", "Cluster", I), ("n", "Cases", I)]
            + [(f"v{i}", v["title"], F) for i, v in enumerate(cases.info)],
            centers,
            inertia=float(best),
        )
    rows = [
        [int(i) + 1, cases.ids[i], cases.labels[i], int(labels[i]) + 1] for i in order
    ]
    return [
        output(
            ctx,
            "clusters",
            "Cluster membership",
            [
                ("case", "Case", I),
                ("row", "Row ID", S),
                ("label", "Label", S),
                ("cluster", "Cluster", I),
            ],
            rows,
            clusters=k,
            **cases.counts,
        ),
        extra,
    ]


def hierarchical(inputs, opts, ctx):
    return clustering(inputs, opts, ctx, True)
